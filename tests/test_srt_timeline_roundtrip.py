"""Studio export → .srt alone → Studio import transaction → playback and export."""
from types import SimpleNamespace
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, load_project)
from twobyteasr.projects.subtitle_import import prepare_import, read_subtitles
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, projected_cues
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.rendering.caption_scene import active_cues


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def legacy(parts):
    segments = []
    cursor = 0
    for i, (path, a, b) in enumerate(parts):
        segments.append(VideoSegment(str(i), path, a, b, cursor, cursor+b-a))
        cursor += b-a
    sequence = EditSequence(source_path='a.mp4', source_duration_ms=43200000, segments=segments)
    return SubtitleProject(StudioMedia('a.mp4', duration_ms=43200000),
                           speakers=[StudioSpeaker('s', '甲'), StudioSpeaker('t', '乙')],
                           edit_sequence=sequence.to_dict())


def export(project, folder):
    return export_subtitle_artifacts(project, folder, 'movie', SubtitleExportOptions())[0].path


def rows(cues):
    return [(c.start_ms, c.end_ms, c.text) for c in cues]


def test_import_into_unmounted_legacy_sequence(tmp_path):
    p = legacy([('a.mp4', 1200000, 3600000)])
    p.cues = [StudioCue('old', 1210000, 1211000, 'old', speaker_id='s')]
    file = tmp_path / 'bare.srt'
    file.write_text('1\n00:35:20,500 --> 00:35:21,500\nnew\n', 'utf8')
    command = ImportSubtitlesCommand(p, prepare_import(p, [file]))
    command.redo()
    assert rows(projected_cues(p)) == [(10000, 11000, 'old'), (2120500, 2121500, 'new')]
    command.undo()
    assert rows(p.cues) == [(1210000, 1211000, 'old')]
    assert '_cue_domain' not in p.render_settings
    command.redo()
    assert rows(read_subtitles(export(p, tmp_path)).rows) == rows(projected_cues(p))


def test_simultaneous_order(tmp_path):
    p = legacy([('a.mp4', 0, 60000)])
    p.cues = [StudioCue(f'id{i:02}', 120, 122, str(i), speaker_id='st'[i%2]) for i in range(20)]
    roundtrip(p, tmp_path)


def roundtrip(p, tmp_path):
    file = export(p, tmp_path/'first')
    expected = rows(read_subtitles(file).rows)
    assert expected
    for i in range(3):
        bare = tmp_path/f'bare{i}.srt'
        bare.write_bytes(file.read_bytes())
        target = SubtitleProject(StudioMedia(str(tmp_path/'movie.mp4'), duration_ms=p.media.duration_ms),
                                 render_settings={'_cue_domain': 'timeline'})
        page = SimpleNamespace(project=target, timeline=SimpleNamespace(playhead_ms=1800000),
                               session=SimpleNamespace(runtime=state_for(target)))
        stack = QUndoStack()
        stack.push(ImportSubtitlesCommand(target, prepare_import(target, [bare])))
        stack.undo()
        assert not target.cues
        stack.redo()
        assert rows(target.cues) == expected
        for start, end, body in expected[:3]:
            assert body in {c.text for c in active_cues(page, start)}
            assert body not in {c.text for c in active_cues(page, end)}
        saved = tmp_path/f'{i}.2byteproj'
        save_project(target, saved)
        target = load_project(saved)
        file = export(target, tmp_path/str(i))
        assert file.read_bytes() == bare.read_bytes()
    return expected

@pytest.mark.parametrize('parts,expected', [
    ([('a.mp4', 0, 43200000)], [100, 1200100, 2400100, 21600100, 43199100]),
    ([('a.mp4', 1200000, 3600000)], [100, 1200100]),
    ([('a.mp4', 0, 1200000), ('a.mp4', 2400000, 3600000)], [100, 1200100]),
    ([('a.mp4', 0, 1200000), ('a.mp4', 1500000, 1800000),
      ('a.mp4', 1200000, 1500000), ('a.mp4', 1800000, 3600000)], [100, 1500100, 2400100]),
    ([('a.mp4', 0, 1200000), ('b.mp4', 0, 1200000)], [100]),
    ([('b.mp4', 0, 1200000), ('a.mp4', 0, 1200000)], [1200100]),
    ([('a.mp4', 0, 1200000)] * 3, [100, 1200100, 2400100]),
    ([('a.mp4', i, i+250) for i in range(0, 150000, 500)], [100]),
])
def test_source_edits(tmp_path, parts, expected):
    p = legacy(parts)
    p.cues = [StudioCue(str(t), t, t+120, f'line {t}', speaker_id='s')
              for t in (100, 1200100, 2400100, 21600100, 43199100)]
    assert [a for a, b, text in roundtrip(p, tmp_path)] == expected


def test_cropped_deleted_and_local_edit(tmp_path):
    p = legacy([('a.mp4', 0, 1200000), ('a.mp4', 2400000, 3600000)])
    p.cues = [StudioCue('first', 1199000, 1200100, 'before', speaker_id='s'),
              StudioCue('removed', 1200000, 2400000, 'gone', speaker_id='s'),
              StudioCue('next', 2399000, 2400200, 'after', speaker_id='s')]
    assert roundtrip(p, tmp_path) == [(1199000, 1200000, 'before'), (1200000, 1200200, 'after')]
    p.cues[-1].end_ms += 7
    assert roundtrip(p, tmp_path)[-1] == (1200000, 1200207, 'after')


def test_project_time_across_second_asset(tmp_path):
    p = legacy([('a.mp4', 0, 1200000), ('b.mp4', 0, 1200000)])
    p.render_settings['_cue_domain'] = 'timeline'
    p.cues = [StudioCue('a', 1199900, 1200099, '字幕\nCaption', speaker_id='s'),
              StudioCue('b', 1200000, 1200001, '乙', speaker_id='t')]
    assert roundtrip(p, tmp_path) == rows(p.cues)


@pytest.mark.parametrize('rate', ['24000/1001', '25', '30000/1001', '30', '60000/1001', '60', 'vfr', 'offset'])
def test_matched_movie(tmp_path, rate):
    import shutil
    import subprocess
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg required')
    movie = tmp_path / 'movie.mp4'
    fps = '30' if rate in ('vfr', 'offset') else rate
    opts = (['-vf', 'select=not(eq(mod(n\\,3)\\,1))', '-fps_mode', 'vfr'] if rate == 'vfr'
            else ['-output_ts_offset', '90'] if rate == 'offset' else [])
    subprocess.run([ffmpeg, '-loglevel', 'error', '-f', 'lavfi', '-i', f'testsrc2=s=128x72:r={fps}:d=5',
                    *opts, '-c:v', 'libx264', '-preset', 'ultrafast', str(movie)], check=True, timeout=12)
    import av
    with av.open(str(movie)) as stream:
        frames = list(stream.decode(video=0))
        assert (frames[0].time > 0) == (rate == 'offset')
        if rate == 'vfr':
            assert len({b.pts-a.pts for a,b in zip(frames, frames[1:])}) > 1
        stamps = [round((f.pts-frames[0].pts)*f.time_base*1000) for f in frames]
    p = SubtitleProject(StudioMedia(str(movie), duration_ms=5000), speakers=[StudioSpeaker('s', '甲')],
                        render_settings={'_cue_domain': 'timeline'})
    p.cues = [StudioCue(str(i), stamps[i], stamps[i+1], str(i), speaker_id='s')
              for i in (0, len(stamps)//2, len(stamps)-2)]
    assert roundtrip(p, tmp_path) == rows(p.cues)


def test_diagnose_jump(tmp_path):
    from twobyteasr.projects.srt_diagnostics import compare_srt
    p = legacy([('a.mp4', 0, 1200000), ('b.mp4', 0, 1200000)])
    left, right = tmp_path/'before.srt', tmp_path/'after.srt'
    text = '1\n00:00:00,010 --> 00:00:00,012\nprivate\n\n2\n00:35:20,500 --> 00:35:21,500\nprivate\n'
    left.write_text(text, 'utf8')
    right.write_text(text.replace('00:35:', '00:15:'), 'utf8')
    report = compare_srt(left, right, p)
    assert report['first_difference'] == 2
    assert report['by_row_changes'][-1]['offset_ms'] == [-1200000, -1200000]
    assert report['source_count'] == 2
    assert all(term not in str(report) for term in ('private', '.mp4', '.srt'))
