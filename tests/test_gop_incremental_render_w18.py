"""Real MP4, Studio snapshot, content-address and worker contract checks for W18."""
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import shutil

import av
from PIL import Image
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import gop_incremental_render as g
from twobyteasr.exports.delta_export import fingerprint
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.system.processes import run_hidden_subprocess

FONT = Path(__file__).resolve().parents[1]/'assets/fonts/Cubic11.ttf'
SETTINGS = g.GopSettings(gop=8, crf=18, preset='veryfast')


def _media(folder, *, fps=24, duration=4, tracks=1, name='master.mp4'):
    source = folder/name
    ffmpeg = shutil.which('ffmpeg')
    assert ffmpeg, 'FFmpeg is needed for the real GOP regression'
    inputs = []
    for index in range(tracks):
        inputs.extend(['-f', 'lavfi', '-i', f'sine=frequency={440+index*220}:sample_rate=48000:duration={duration}'])
    run_hidden_subprocess(
        [ffmpeg, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
         f'testsrc2=size=256x144:rate={fps}:duration={duration}', *inputs,
         '-map', '0:v:0', *(x for i in range(tracks) for x in ('-map', f'{i+1}:a:0')),
         '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-threads', '1', '-g', '23', '-bf', '2',
         '-color_primaries', 'bt709', '-colorspace', 'bt709', '-color_trc', 'bt709',
         '-c:a', 'aac', str(source)],
        purpose='GOP regression recording', timeout=30, check=True, capture_output=True)
    return source


def _read(path):
    with av.open(str(path)) as film:
        video = film.streams.video[0]
        pictures, keyframes = [], []
        audio = [[] for _ in film.streams.audio]
        packets = [[] for _ in film.streams]
        for packet in film.demux():
            assert not packet.is_corrupt
            if packet.size:
                packets[packet.stream.index].append(
                    (packet.pts*packet.time_base, packet.dts*packet.time_base, packet.duration*packet.time_base,
                     sha256(packet).digest()))
            for frame in packet.decode():
                assert not frame.is_corrupt
                item = frame.pts*frame.time_base, sha256(frame.to_ndarray().tobytes()).digest()
                if packet.stream.type == 'video':
                    if frame.key_frame:
                        keyframes.append(len(pictures))
                    assert item[0] == len(pictures)/video.average_rate
                    pictures.append(item)
                else:
                    audio[packet.stream.index-1].append((*item, frame.samples))
        assert len(pictures) == video.frames and all(audio)
        return pictures, audio, packets, keyframes


def _export(source, name, *, cache='cache', settings=SETTINGS, **kwargs):
    return g.render_incremental(source, source.parent/(name+'.mp4'), source.parent/cache, settings=settings, **kwargs)


def _title(text, start=24, stop=31, **kwargs):
    return g.caption_overlay(start, stop, text, FONT, size=15, **kwargs)


def test_bilingual_multiline_title_bounds():
    stamp = g.caption_overlay(0, 24, '中英\nHello', FONT, size=19)
    assert stamp.height > 19 and len(stamp.rgba()) == stamp.width*stamp.height*4
    with pytest.raises(ValueError):
        _title('  ')


@pytest.mark.parametrize('kind,before,after,radius,expected', [
    ('caption', 0, 0, 0, [900]), ('clip', 0, 0, 0, [900]), ('font', 0, 0, 0, [900]),
    ('effect', 0, 0, 0, [900]), ('glow', 5, 0, 0, [899, 900]), ('temporal', 0, 0, 6, [899, 900, 901]),
    ('transition', 6, 8, 0, [899, 900, 901]), ('audio_fade', 0, 9, 0, [900, 901]),
])
def test_one_hour_frame_dependencies(kind, before, after, radius, expected):
    def keys(value):
        dep = g.Dependency(kind, 54004, 54055, value, before, after, radius)
        return g.plan_gops(108000, '1'*64, dependencies=[dep])
    a, b = keys('old'), keys('new')
    assert len(a) == 1800 and a[-1][:2] == (107940, 108000)
    assert [i for i, (x, y) in enumerate(zip(a, b)) if x != y] == expected


def test_delete_move_and_global_scope():
    def keys(*rows):
        return g.plan_gops(100, '0'*64, settings=SETTINGS, overlays=rows)
    title = _title('Text')
    assert [i for i, pair in enumerate(zip(keys(title), keys())) if pair[0] != pair[1]] == [3]
    other = replace(title, start=40, stop=47)
    assert [i for i, pair in enumerate(zip(keys(title), keys(other))) if pair[0] != pair[1]] == [3, 5]
    for dep in (g.Dependency('color', 0, 20, 'grade'), g.Dependency('audio_mix', 20, 25, 'm'),
                g.Dependency('effect', 30, None, 'unknown')):
        unscoped = g.plan_gops(100, '0'*64, settings=SETTINGS, dependencies=[dep])
        assert all(a != b for a, b in zip(keys(), unscoped))
    with pytest.raises(ValueError):
        g.GopSettings(gop=0)
    with pytest.raises(ValueError):
        g.Dependency('effect', 9, 9, 'x')


def test_neighboring_input_is_part_of_temporal_filter_key():
    def split(text):
        around = g.Dependency('temporal', 18, 31, 'unchanged-blur', radius=4)
        return g.plan_gops(96, '1'*64, settings=SETTINGS, dependencies=[around],
                           overlays=[_title(text, 24, 26)])
    assert [i for i, (a, b) in enumerate(zip(split('A'), split('B'))) if a != b] == [2, 3]


def test_unordered_temporal_chain_propagates_both_directions_once():
    settings = g.GopSettings(gop=10)
    glow = g.Dependency('glow', 24, 25, 'glow', radius=4)
    temporal = g.Dependency('temporal', 19, 20, 'temporal', radius=3)
    transition = g.Dependency('transition', 29, 30, 'cut', radius=2)

    def keys(effects, text, start=24):
        caption = g.Dependency('caption', start, start+1, text)
        return g.plan_gops(120, '0'*64, settings=settings, dependencies=(*effects, caption))

    for effects, expected in [((glow, temporal), [10, 20]), ((glow, temporal, transition), [10, 20, 30])]:
        before = keys(effects, 'before')
        for order in permutations(effects):
            assert keys(order, 'before') == before
            after = keys(order, 'after')
            assert [x[0] for x, y in zip(before, after) if x != y] == expected

    wide = (g.Dependency('temporal', 0, 120, 'same-filter', radius=4),) * 10
    assert [x[0] for x, y in zip(keys(wide, 'old', 54), keys(wide, 'new', 54)) if x != y] == [50]


def test_segment_receipt_before_persisting(tmp_path):
    master = _media(tmp_path, duration=1)

    def dispatch(tasks):
        first, second, *_ = tasks
        for task in tasks:
            g.encode_gop(task.source, task.recipe, task.output)
            assert g.validate_segment(task, task.output) == sha256(task.output.read_bytes()).hexdigest()
        for bad in (replace(first, key='0'*64), replace(first, start=1), replace(first, stop=1),
                    replace(first, recipe=second.recipe), replace(first, source=second.output)):
            with pytest.raises(ValueError):
                g.validate_segment(bad, first.output)
        broken = tmp_path/'damaged.mp4'
        broken.write_bytes(first.output.read_bytes()[:64])
        for name in (broken, tmp_path/'missing.mp4', second.output):
            with pytest.raises(ValueError):
                g.validate_segment(first, name)

    result = _export(master, 'checked', dispatch=dispatch)
    assert len(result.encoded) == 3


def test_studio_edit_and_multitrack_equivalence(tmp_path):
    app = QApplication.instance() or QApplication([])
    master = _media(tmp_path, tracks=2)
    project = SubtitleProject(StudioMedia(str(master), duration_ms=4000, width=256, height=144),
                              speakers=[StudioSpeaker('S00', 'Test')],
                              cues=[StudioCue(str(i), i*1000, i*1000+300, f'原名 {i}') for i in range(4)])
    project.validate()
    old = _export(master, 'old', project=project)
    project.project_id = 'delivery-copy-2'
    project.cues[1].text = '校正人名'
    edit = _export(master, 'edit', project=project)
    assert edit.encoded == ((24, 32),) and len(edit.reused) == 11 and edit.audio_tracks == 2
    assert edit.mux == 'copy' and edit.reason == 'local-change'
    assert not _export(master, 'repeat', project=project).encoded
    ref = _export(master, 'ref', project=project, cache='ref', full=True)
    a, b = _read(old.output), _read(edit.output)
    assert b == _read(ref.output) == _read(tmp_path/'repeat.mp4')
    assert a[1] == b[1] == _read(master)[1] and a[2][1:] == b[2][1:] == _read(master)[2][1:]
    assert b[3] == list(range(0, 96, 8))
    changed = [i for i in range(96) if a[0][i] != b[0][i]]
    assert changed and min(changed) >= 24 and max(changed) < 32
    assert all(a[2][0][i] == b[2][0][i] for i in range(96) if not 24 <= i < 32)
    assert app and project.cues[1].text == '校正人名'


def test_highlight_repetition_and_unsupported_caption(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = _media(tmp_path)
    project = SubtitleProject(StudioMedia(str(source), duration_ms=6000, width=256, height=144),
                              speakers=[StudioSpeaker('S00', 'Test')],
                              cues=[StudioCue('c', 3000, 3300, 'A')])
    project.validate()
    ranges = [(2000, 4000), (2000, 4000)]
    _export(source, 'seed', project=project, ranges_ms=ranges)
    project.cues[0].text = 'B'
    result = _export(source, 'new', project=project, ranges_ms=ranges)
    assert result.encoded == ((24, 32), (72, 80))
    with pytest.raises(ValueError, match='duration'):
        _export(source, 'bad', project=project)
    project.cues[0].raw_ass_override = r'{\fad(50,50)}'
    with pytest.raises(ValueError, match='ASS'):
        _export(source, 'unsupported', project=project, ranges_ms=ranges)
    assert app and not (tmp_path/'unsupported.mp4').exists()


def test_fractional_clock_and_worker_equivalence(tmp_path):
    source = _media(tmp_path, fps='30000/1001', duration='3.37', tracks=0)
    settings = replace(SETTINGS, gop=30)
    received = []

    def worker(tasks):
        for task in reversed(tasks):
            d = sha256(task.source.read_bytes()).hexdigest()
            assert g.validate_recipe(task.recipe, source_sha256=d) == task.key
            assert g.encode_gop(task.source, task.recipe, task.output) == task.key
            received.append(task.start)

    _export(source, 'seed', settings=settings)
    title = _title('Boundary', start=59, stop=63, fade_in=2, fade_out=3)
    edit = _export(source, 'worker', settings=settings, overlays=[title], dispatch=worker)
    local = _export(source, 'local', settings=settings, overlays=[title], cache='other', full=True)
    assert received == [60, 30] and edit.encoded == ((30, 60), (60, 90))
    assert edit.audio_tracks == 0
    data = _read(edit.output)
    assert data == _read(local.output)
    assert data[0][-1][0] == Fraction((len(data[0])-1)*1001, 30000)
    assert data[3] == [0, 30, 60, 90] and len(data[0]) % 30 != 0


def test_logo_fade_and_generation_repair(tmp_path):
    source = _media(tmp_path, name='中文 主片.mp4')

    def tail(color):
        return [g.Overlay.from_image(89, 96, Image.new('RGBA', (11, 9), color), x=15, y=11, fade_in=3)]

    old = _export(source, 'old', overlays=tail('blue'))
    new = _export(source, 'new', overlays=tail('red'))
    assert new.encoded == ((80, 88), (88, 96))
    assert _read(old.output)[0][86] != _read(new.output)[0][86]
    index, = (tmp_path/'cache').glob('*/index.json')
    body, checksum = json.loads(index.read_text())
    assert fingerprint(body) == checksum
    key = list(body['entries'])[3]
    (index.parent/(key+'.mp4')).write_bytes(b'broken')
    repaired = _export(source, 'repaired', overlays=tail('red'))
    assert repaired.reason == 'cache-integrity-repair' and repaired.encoded == ((24, 32),)
    assert _read(repaired.output) == _read(new.output)
    index.write_text('{')
    fallback = _export(source, 'again', overlays=tail('red'))
    assert not fallback.reused and fallback.reason == 'invalid-cache-index'


def test_global_changes_are_real_full_renders(tmp_path):
    source = _media(tmp_path)
    original = _export(source, 'old')
    settings = replace(SETTINGS, grade='monochrome')
    graded = _export(source, 'gray', settings=settings)
    assert not graded.reused and graded.reason == 'global-color-changed'
    assert _read(original.output)[0] != _read(graded.output)[0]
    settings = replace(settings, crf=24)
    changed = _export(source, 'encoder', settings=settings)
    assert not changed.reused and changed.reason == 'encoder-settings-changed'
    remix = _media(tmp_path, tracks=2, name='mix.mp4')
    mixed = _export(source, 'audio', audio_source=remix, settings=settings)
    assert mixed.reason == 'global-audio-mix-changed' and not mixed.reused and mixed.audio_tracks == 2
    index, = (tmp_path/'cache').glob('*/index.json')
    body, _ = json.loads(index.read_text())
    assert body['reason'] == mixed.reason and body['reused'] == 0 and body['encoded'] == len(mixed.encoded)
    assert _read(mixed.output)[1] == _read(remix)[1]
    assert _read(mixed.output)[0] == _read(changed.output)[0]


def test_bad_recipes_and_wrong_returned_identity_do_not_publish(tmp_path):
    source = _media(tmp_path, duration=1)
    target = tmp_path/'out.mp4'
    target.write_bytes(b'previous')

    def worker(tasks):
        task = tasks[0]
        original = json.loads(task.recipe.read_bytes())
        with pytest.raises(ValueError, match='Incompatible'):
            g.validate_recipe(task.recipe, source_sha256='0'*64)
        for fields in [dict(start=1), dict(engine='0'*64), dict(settings=dict(original['settings'], crf=True)),
                       dict(extra=1), dict(layers=[dict(original['layers'][0], pixels='AA==')])]:
            row = dict(original, **fields)
            row.pop('key')
            task.recipe.write_text(json.dumps(dict(row, key=fingerprint(row))))
            with pytest.raises(ValueError):
                g.validate_recipe(task.recipe)
        task.recipe.write_text(json.dumps(original))
        for t in tasks:
            g.encode_gop(t.source, t.recipe, t.output)
        shutil.copyfile(tasks[1].output, tasks[0].output)

    with pytest.raises(ValueError, match='identity'):
        _export(source, 'out', overlays=[_title('A', 1, 3)], dispatch=worker, overwrite=True)
    assert target.read_bytes() == b'previous' and not list((tmp_path/'cache').glob('*/index.json'))


def test_cancellation_input_change_and_no_overwrite(tmp_path):
    source = _media(tmp_path, duration=1)
    existing = tmp_path/'target.mp4'
    existing.write_bytes(b'preserve')
    with pytest.raises(FileExistsError):
        _export(source, 'target')
    with pytest.raises(ValueError):
        _export(source, 'master', overwrite=True)
    marker = []
    with pytest.raises(InterruptedError):
        _export(source, 'target', cancelled=lambda: bool(marker), overwrite=True,
                progress=lambda *info: marker.append(info))
    assert marker and existing.read_bytes() == b'preserve'

    def change(stage, done, total):
        if stage == 'mux' and done == total:
            source.write_bytes(source.read_bytes()+b'changed')

    with pytest.raises(ValueError, match='source changed'):
        _export(source, 'target', overwrite=True, progress=change)
    assert existing.read_bytes() == b'preserve'


def test_publication_rechecks_fresh_bytes_and_ignores_unrelated_files(tmp_path):
    master = _media(tmp_path, duration=1)
    keep = tmp_path/'cache'/'my-own-note.txt'
    keep.parent.mkdir()
    keep.write_text('retained')
    paths = []

    def dispatch(tasks):
        for task in tasks:
            g.encode_gop(task.source, task.recipe, task.output)
            paths.append(task.output)

    def disturb(stage, done, total):
        if stage == 'mux' and done == total:
            paths[0].write_bytes(b'not the bytes just muxed')

    with pytest.raises(ValueError, match='GOP changed'):
        _export(master, 'unpublished', dispatch=dispatch, progress=disturb)
    assert not (tmp_path/'unpublished.mp4').exists()
    assert not list(keep.parent.glob('*/index.json'))
    assert keep.read_text() == 'retained'


def test_forced_reference_and_different_source(tmp_path):
    a = _media(tmp_path, duration=1)
    b = _media(tmp_path, duration=1, name='other.mp4', tracks=0)
    _export(a, 'initial')
    result = _export(b, 'different')
    assert result.reason == 'source-changed' and not result.reused and not result.audio_tracks
    reference = _export(b, 'reference', full=True, dispatch=lambda tasks: pytest.fail('node cache used'))
    assert reference.reason == 'forced-full-render' and not reference.reused
    assert _read(reference.output) == _read(result.output)


def test_recipe_resource_limits_and_png_free_payload(tmp_path):
    master = _media(tmp_path, duration=1)

    def dispatch(tasks):
        task = tasks[0]
        saved = task.recipe.read_bytes()
        data = json.loads(saved)
        assert str(tmp_path) not in str(data) and 'text' not in str(data['layers'][0])
        data.pop('key')
        stamp, = data['layers']
        for fields in (dict(width=1, height=1), dict(width=8000, height=8000), dict(x=2000), dict(start=10, stop=11)):
            row = dict(data, layers=[dict(stamp, **fields)])
            task.recipe.write_text(json.dumps(dict(row, key=fingerprint(row))))
            with pytest.raises(ValueError):
                g.validate_recipe(task.recipe)
        task.recipe.write_bytes(b'{"key":"duplicate",'+saved[1:])
        with pytest.raises(ValueError, match='Duplicate'):
            g.validate_recipe(task.recipe)
        with task.recipe.open('wb') as stream:
            stream.truncate((16 << 20)+1)
        with pytest.raises(ValueError, match='Oversized'):
            g.validate_recipe(task.recipe)
        raise InterruptedError()

    with pytest.raises(InterruptedError):
        _export(master, 'no-film', dispatch=dispatch, overlays=[_title('A', 1, 3)])
    assert not (tmp_path/'no-film.mp4').exists()

def test_warm_stamps_verify_visual_font_and_reference_is_independent(tmp_path, monkeypatch):
    from twobyteasr.rendering import advanced_live_renderer as renderer
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    app = QApplication.instance() or QApplication([])
    master = _media(tmp_path, duration=2)
    project = SubtitleProject(StudioMedia(str(master), width=256, height=144, duration_ms=2000),
                              cues=[StudioCue('first', 50, 280, 'First'), StudioCue('second', 1000, 1300, 'Last')])
    project.validate()
    painted = []
    draw = renderer.render_live_snapshot

    def tracked(snapshot, **kwargs):
        painted.append(snapshot.cue_id)
        return draw(snapshot, **kwargs)

    monkeypatch.delenv("TWOBYTEASR_NATIVE_CAPTION_FX", raising=False)
    monkeypatch.setattr(renderer, 'render_live_snapshot', tracked)
    _export(master, 'stamp_first', project=project)
    assert painted == ['first', 'second']
    painted.clear()
    SetCueFieldsCommand(project, 'second', {'text': 'Edited'}, 'Edit').redo()
    edited = _export(master, 'stamp_edited', project=project)
    assert painted == ['second']
    painted.clear()
    ref = _export(master, 'stamp_full', cache='independent', project=project, full=True)
    assert painted == ['first', 'second'] and _read(edited.output) == _read(ref.output)
    painted.clear()
    app.fontDatabaseChanged.emit()
    assert not _export(master, 'stamp_fonts', project=project).encoded
    assert painted == ['first', 'second']
    painted.clear()
    project.styles[0].primary_color = '#EEAA11'
    color = _export(master, 'stamp_style', project=project)
    assert painted == ['first', 'second'] and color.encoded
    assert _read(color.output) == _read(_export(master, 'stamp_color_ref', full=True, project=project).output)

def test_tail_logo_reuses_48_of_50_segments_including_a_cross_gop_fade(tmp_path):
    master = _media(tmp_path, duration=50)
    settings = g.GopSettings(gop=24, preset="veryfast")

    def render(name, color, full=False):
        logo = Image.new("RGBA", (38, 28), color)
        layer = g.Overlay.from_image(1177, 1200, logo, x=205, y=12, fade_in=3)
        return _export(master, name, settings=settings, overlays=[layer],
                       cache="reference" if full else "logo", full=full)
    previous = render("before", "#2255AA")
    changed = render("after", "#FF9944")
    reference = render("full", "#FF9944", full=True)
    assert changed.encoded == ((1152, 1176), (1176, 1200)) and len(changed.reused) == 48
    assert changed.reuse_ratio == .96
    assert _read(changed.output) == _read(reference.output)
    left, right = _read(previous.output), _read(changed.output)
    assert left[0][:1152] == right[0][:1152] and left[0][1199] != right[0][1199]
    assert left[1] == right[1] and left[2][0][:1152] == right[2][0][:1152]
