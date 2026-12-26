"""Small real encodes: the right file passes, broken files are caught, and every reader works."""
from dataclasses import replace
from fractions import Fraction as F
import json

import pytest

from mtlab import dataset, faults, ff, footage, probe, subtitles
from mtlab.analyze import analyse
from mtlab.engines import filtergraph, prepare, reference
from mtlab.project_io import read_project
from mtlab.scenes import all_scenes, plain, source
from mtlab.timebase import NEAR_AWAY
from mtlab.timeline import START, Cue, sequence, stored


@pytest.fixture(scope='module')
def two(media):
    return prepare({'A': plain('30'), 'B': plain('29.97')}, media)


@pytest.fixture(scope='module')
def plan():
    cut = sequence([('A', F(12, 30), F(27, 30)), ('B', '0.6', '1.1'), ('A', '1.5', '2.1')], 30, name='test')
    return replace(cut, cues=(Cue('0.2', '0.5', 0), Cue('0.9', '1.3', 1)))


def test_the_right_export_passes(two, plan, media):
    report = analyse(plan, two, reference(plan, two, media / 'right.mp4'))
    assert report.verdict == 'pass', report.text()


@pytest.mark.parametrize('name', ['missing_frame', 'extra_frame', 'repeated_frame', 'wrong_source', 'deleted_after_out', 'black_tail',
                                  'residue_after', 'sound_gap', 'silence', 'sound_drift', 'cue_early', 'cue_late'])
def test_broken_exports_are_caught(two, plan, media, name):
    fault = next(f for f in faults.FAULTS if f.name == name)
    path = media / f'{name}.mp4'
    faults.build(fault, plan, two, path)
    report = analyse(plan, two, path)
    assert fault.expect <= report.symptoms() and report.verdict != 'pass', report.text()


def test_a_deleted_frame_from_rounding_is_named_as_rounding(two, media):
    saved = stored(sequence([('A', 1, '1.2'), ('A', F(10, 30), F(16, 30))], 30))
    report = analyse(saved, two, reference(saved, two, media / 'ms.mp4', rule=START))
    found = {f.symptom: f.cause for f in report.findings}
    assert found.get('SEAM_DELETED_PICTURE') == 'quantization' and report.verdict == 'fail'


def test_ordinary_footage_is_compared_by_its_pictures(two, plan, media):
    quiet = replace(plan, cues=())
    right = footage.analyse(quiet, two, reference(quiet, two, media / 'plain.mp4'))
    assert right.verdict == 'pass' and right.stats['可判定'] > 40, right.text()
    fault = next(f for f in faults.FAULTS if f.name == 'wrong_frame')
    faults.build(fault, quiet, two, media / 'plain-wrong.mp4')
    assert footage.analyse(quiet, two, media / 'plain-wrong.mp4').verdict == 'fail'


def _moving(media, name, look):
    path = media / f'{name}.mp4'
    ff.ffmpeg('-f', 'lavfi', '-i', look, '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-pix_fmt', 'yuv420p', path)
    return probe.read(path, sound=False).source()


@pytest.mark.parametrize('caption', [False, True])
def test_footage_without_marks_shows_a_cut_one_frame_off(media, caption):
    source = _moving(media, 'moving', 'testsrc2=s=640x360:r=30:d=3')
    plan, late = (sequence([('A', F(9 + d, 30), F(24 + d, 30)), ('A', F(45 + d, 30), F(66 + d, 30))], 30) for d in (0, 1))
    right, wrong = (filtergraph(p, {'A': source}, media / f'cut-{i}.mp4') for i, p in enumerate((plan, late)))
    if caption:
        for path in (right, wrong):
            ff.ffmpeg('-i', path, '-vf', 'drawbox=x=0:y=300:w=640:h=50:color=white:t=fill', '-c:v', 'libx264', '-crf', '14', path.with_suffix('.box.mp4'))
        right, wrong = right.with_suffix('.box.mp4'), wrong.with_suffix('.box.mp4')
    good, bad = (footage.analyse(plan, {'A': source}, path) for path in (right, wrong))
    assert good.verdict == 'pass' and good.stats['可判定'] >= 30, good.text()
    assert bad.verdict == 'fail' and set(bad.stats['位移分布（格：次數）']) == {'+1'}, bad.text()


def test_a_still_scene_is_never_called_right(media):
    source = _moving(media, 'still', 'color=c=gray:s=320x180:r=30:d=2')
    plan = sequence([('A', '0.5', '1.2')], 30)
    report = footage.analyse(plan, {'A': source}, filtergraph(plan, {'A': source}, media / 'still-cut.mp4'))
    assert report.verdict == 'review' and report.stats['可判定'] == 0


def test_late_sound_and_late_start_are_read_from_the_file(media):
    recipe = source('late', 80, seconds='1', audio_start='0.25', audio_seconds='0.5')
    found = prepare({'A': recipe}, media)['A']
    assert abs(found.audio[0].start - F(1, 4)) <= F(1, 1000)
    assert probe.read(found.path).pictures.frames.tolist() == list(range(30))


def test_a_saved_project_is_read_without_the_product(tmp_path):
    clip = dict(asset_id='a', timeline_in_ms=0, timeline_out_ms=1000, source_in_ms=500, source_out_ms=2500, playback_rate=2.0, enabled=True)
    data = dict(media_pool=[dict(asset_id='a', canonical_source='clip.mp4', video_metadata=dict(fps=59.94006))],
                video_tracks=[dict(id='V1', z_index=0, enabled=True, clips=[clip, dict(clip, timeline_in_ms=1000, timeline_out_ms=2000, enabled=False)])],
                audio_tracks=[dict(id='A1', enabled=True, muted=True, clips=[clip]), dict(id='A2', enabled=True, muted=False, clips=[dict(clip, stream_index=1)])],
                cues=[dict(start_ms=100, end_ms=400, text='x')])
    (tmp_path / 'p.2byteproj').write_text(json.dumps(data), 'utf8')
    plan, media = read_project(tmp_path / 'p.2byteproj')
    assert plan.fps == F(60000, 1001) and plan.duration == 1 and len(plan.clips) == 1
    assert (plan.clips[0].src_in, plan.clips[0].rate, plan.sound[0].stream) == (F(1, 2), 2, 1)
    assert media['a'] == str(tmp_path / 'clip.mp4')


def test_caption_files_round_trip(plan, tmp_path):
    subtitles.write_srt(plan, tmp_path / 'a.srt', NEAR_AWAY)
    cues, _ = subtitles.read(tmp_path / 'a.srt')
    assert [(c.begin, c.end) for c in cues] == [(c.begin, c.end) for c in plan.cues]


def test_the_answers_on_disk_belong_to_the_scenes_in_code():
    index = json.loads((dataset.HOME / 'index.json').read_text('utf8'))
    assert {s['id'] for s in index['scenes']} == {s.id for s in all_scenes()}


def test_mpv_plays_a_guarded_edl(two, media):
    from mtlab import mpv
    try:
        ff.tool('mpv')
    except FileNotFoundError as error:
        pytest.skip(f'未執行：{error}')
    cut = stored(sequence([('A', F(10, 30), F(20, 30)), ('A', F(40, 30), F(50, 30))], 30))
    path = mpv.record(cut, two, media / 'edl.mkv', guard=F(1, 500))
    assert [int(f) for f in mpv.on_lattice(cut, path).pictures.frames] == [*range(10, 20), *range(40, 50)]


def test_captions_that_cannot_be_seen_are_never_called_right(two, plan, media):
    path = reference(replace(plan, cues=()), two, media / 'no-captions.mp4')
    unasked = analyse(plan, two, path)                       # nobody said whether captions were burnt in
    assert unasked.verdict == 'review' and unasked.inconclusive, unasked.text()
    asked = analyse(plan, two, path, captions=True)
    assert asked.verdict == 'fail' and 'CUE_MISSING' in asked.symptoms(), asked.text()
