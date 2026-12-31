"""Reduced offscreen replays from fb89c88c8. The Rust writer and project files are real.

F38 preserves the three tracks, captions and gestures in silent-38-drag-past-then-cut-undo.
F42 repeats N-09 on one bilingual timeline rather than resetting between commands.
"""
import json

import numpy as np
from PySide6.QtWidgets import QApplication

from tests.layer_parity import write_movie
from tests.studio_layers import opened, select
from tests.test_everyday_actions import Visit, pump
from tests.writer_desk import needs_writer
from twobyteasr.projects.studio_project import load_project
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.timeline.timeline_cue_gesture import CueInterval


def _fixture(folder, monkeypatch, *, colour):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TUBAI_JOURNAL_MODE', 'native')
    QApplication.instance() or QApplication([])
    length = 60000 if colour else 21000
    picture = np.full((90, 160, 3), 100, dtype=np.uint8)
    movie = write_movie(folder / 'film.mkv', frames=length // 40, picture=lambda i: picture)
    pool = []

    def source(key, path, duration):
        pool.append(dict(asset_id=key, canonical_source=str(path), duration_ms=duration,
                         video_metadata=dict(width=160, height=90, fps=25, has_video=True),
                         audio_metadata=dict(has_audio=False)))

    def clip(key, asset, at, start, end):
        return dict(id=key, asset_id=asset, timeline_in_ms=at, timeline_out_ms=at+end-start,
                    source_in_ms=start, source_out_ms=end)

    source('film', movie, length)
    tracks = []
    if colour:
        clips = [clip(f'v{i}', 'film', at, at, at+20000) for i, at in enumerate((0, 20000, 40000))]
        rows = [(f'c{i}', 400+2980*i, 2400+2980*i, f'雙語字幕 {i}') for i in range(20)]
        meta = dict(translations={c[0]: f'line {i}' for i, c in enumerate(rows)}, target_language='en')
    else:
        clips = [clip('V1-0', 'film', 0, 0, 3793), clip('V1-1', 'film', 3793, 3793, 18244)]
        for i, source_at, start, end in ((2, 4239, 858, 1854), (3, 1117, 3295, 5933)):
            other = folder / f'BV{i}.mkv'
            other.write_bytes(movie.read_bytes())
            source(f'BV{i}', other, 20000)
            tracks.append(dict(id=f'V{i}', name=f'V{i}', z_index=i-1,
                               clips=[clip(f'V{i}-0', f'BV{i}', start, source_at, source_at+end-start)]))
        rows = [('c0', 776, 1411, '说趣多海继'), ('c1', 2188, 3285, '趣事看事落我情了来')]
        meta = dict(display_overlap_audit={'status': 'user_undone'})
    segments = [{k: v for k, v in c.items() if k != 'asset_id'} | dict(source_path=str(movie)) for c in clips]
    data = dict(schema_version=1, project_id='qa42' if colour else 'qa38',
                media=dict(path=str(movie), width=160, height=90, duration_ms=length),
                media_pool=pool, render_settings={'_cue_domain': 'timeline'}, generation_metadata=meta,
                speakers=[dict(id=s, name=s) for s in ('S0', 'S1')],
                cues=[dict(id=k, speaker_id=f'S{i%2}', start_ms=a, end_ms=b, text=t)
                      for i, (k, a, b, t) in enumerate(rows)],
                studio_state=dict(primary_video_track_id='V1'),
                edit_sequence=dict(version=1, source_path=str(movie), source_duration_ms=length, segments=segments),
                video_tracks=[dict(id='V1', name='V1', clips=clips), *tracks])
    if not colour:
        data['asr_evidence'] = {}
        for c in data['cues']:
            key = 'segment:' + c['id']
            data['asr_evidence'][key] = dict(c, id=key, provider='moss', words=[])
            c['evidence_refs'] = [key]
    path = folder / 'test.2byteproj'
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf-8')
    return path


def _key(page, sequence):
    page.timeline.setFocus()
    assert page._dispatch_shortcut_key(sequence), sequence


def test_f38_drag_across_then_q_can_undo_both(tmp_path, monkeypatch):
    path = _fixture(tmp_path, monkeypatch, colour=False)
    with opened(path, monkeypatch, seconds=15) as page:
        visit = Visit(page)
        timeline = page.timeline
        before = visit.agree('before drag')
        timeline.selected_id = 'c0'
        timeline.cue_selected.emit('c0')
        # qa/core/ops.py indexes the two speakers modulo two, so speaker 2 is S0.
        timeline.timing_edit_committed.emit({'c0': CueInterval(2276, 2326, 'S0')})
        dragged = visit.agree('after drag')
        # qa/core/state.py compares captions in time order, independently of storage order.
        def timeline_rows(project):
            return [(c.id, c.start_ms, c.end_ms) for c in sorted(project.cues, key=lambda c: c.start_ms)]

        assert timeline_rows(page.project) == [
            ('c1', 2188, 3285), ('c0', 2276, 2326)]
        timeline._publish_clip_selection(ClipSelection())
        timeline.selected_video_clip_id = timeline.selected_segment_id = ''
        timeline.selected_track_header = timeline.selected_gap = None
        timeline.set_playhead(3285)
        _key(page, 'Q')
        assert not page.project.cues
        assert sorted((c.timeline_in_ms, c.timeline_out_ms) for t in page.project.video_tracks for c in t.clips) == [
            (0, 508), (10, 2648), (508, 14959)]
        _key(page, 'Ctrl+Z')
        assert visit.agree('undo Q') == dragged
        _key(page, 'Ctrl+Z')
        assert visit.agree('undo drag') == before
        _key(page, 'Ctrl+Y')
        assert visit.save('redo drag') == dragged
        assert path.read_bytes()[:8] == b'2BYTES01'
        assert timeline_rows(load_project(path)) == [('c1', 2188, 3285), ('c0', 2276, 2326)]


def _grades(project):
    return [(c.source_in_ms, c.source_out_ms, c.transform.rotation,
             ((c.effects or {}).get('colorGradeV1') or {}).get('exposure', 0))
            for c in project.video_tracks[0].clips]


def test_f42_rotate_then_grade_undo_redo_save_cut(tmp_path, monkeypatch):
    from twobyteasr.studio.color_grading_ui import open_color_panel

    path = _fixture(tmp_path, monkeypatch, colour=True)
    with opened(path, monkeypatch, seconds=15) as page:
        visit = Visit(page)
        page._seek(25.)
        track = page.project.video_tracks[0]
        select(page, track, track.clips[1])
        pump(.3)
        page.video_rotation.setValue(15)
        page.video_rotation.editingFinished.emit()
        assert pump(3, lambda: _grades(page.project)[1][2] == 15)
        open_color_panel(page)
        pump(.4)
        panel = page._color_panel
        slider, spin = panel.basic['exposure']

        def grade(fraction, key):
            assert panel.identity[-1] == 'v1'
            slider.setSliderDown(True)
            slider.setValue(round(slider.minimum() + fraction*(slider.maximum()-slider.minimum())))
            slider.setSliderDown(False)
            value = spin.value()
            assert value > 0 and panel.commit_timer.isActive()
            _key(page, key)
            assert not panel.commit_timer.isActive()
            return value

        initial = _grades(page.project)
        first = grade(.8, 'Ctrl+Z')
        pump(.4)
        assert _grades(page.project) == initial
        _key(page, 'Ctrl+Y')
        pump(.4)
        assert _grades(page.project)[1] == (20000, 40000, 15, first)
        second = grade(.7, 'Ctrl+S')
        assert pump(15, page.undo_stack.isClean), page.save_state.text()
        assert path.read_bytes()[:8] == b'2BYTES01'
        saved = _grades(load_project(path))
        assert saved == _grades(page.project)
        assert saved[1] == (20000, 40000, 15, second)
        third = grade(.9, 'Q')
        pump(.4)
        assert _grades(page.project) == [initial[0], (25000, 40000, 15, third), initial[2]]
        visit.agree('immediate Q')
        _key(page, 'Ctrl+Z')
        assert _grades(page.project)[1] == (20000, 40000, 15, third)
        _key(page, 'Ctrl+Z')
        assert _grades(page.project) == saved
