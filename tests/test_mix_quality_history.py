"""The Studio document owns adoption. A rejected writer must not leave half of an edit."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_mix_quality_scan import add_bed, project_for
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import save_project, load_project
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.highlight_mix import commit
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.mix_quality_scan import freeze
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, track_curve


@pytest.fixture
def studio(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = project_for(tmp_path)
    add_bed(source, tmp_path, 0, 2400)
    source.studio_state['audio_keyframes'] = {'A1': {'manual': [[100, -2., 'smooth'], [1700, 0., 'linear']]}}
    path = save_project(source, tmp_path/'original.2byteproj')
    page = QWidget()
    p = page.project = load_project(path, apply_annotations=False)
    bind_studio_reader(p)
    page.save_state = SimpleNamespace(setText=lambda _: None, setToolTip=lambda _: None)
    page.undo_stack = HistoryStack(page)
    session = bind(p)
    try:
        yield page, session
    finally:
        release(p)
        page.close()
        app.processEvents()


def pair():
    return {'A1': GainCurve((Keyframe(0, 3.),)),
            'BGM': GainCurve((Keyframe(0, 0.), Keyframe(80, -6.), Keyframe(950, -6.), Keyframe(1420, 0.)))}


def test_studio_one_atomic_edit_retains_manual_curve(studio):
    page, session = studio
    p, stack = page.project, page.undo_stack
    first = freeze(p)
    manual = track_curve(p, 'A1')
    commit(p, stack, pair())
    assert stack.count() == stack.index() == 1
    for lane, curve in pair().items():
        assert track_curve(p, lane, 'duck') == curve
    if session:
        state = session.client.request('studio_snapshot')['studio_state']['audio_keyframes']
        assert state['A1']['manual'] == manual.rows()
        assert state['BGM']['duck'] == pair()['BGM'].rows()
    stack.undo()
    assert stack.index() == 0 and freeze(p).identity == first.identity
    stack.redo()
    assert track_curve(p, 'A1') == manual and track_curve(p, 'A1', 'duck') == pair()['A1']
    if session:
        assert not session.broken


def test_reject_protected_curve_before_any_live_change(studio):
    page, session = studio
    p, stack = page.project, page.undo_stack
    commit(p, stack, {'BGM':pair()['BGM']})
    before = freeze(p)
    with pytest.raises(ValueError):
        commit(p, stack, pair())
    assert stack.index() == 1 and freeze(p).identity == before.identity


def test_rejected_writer_does_not_modify_curves(studio, monkeypatch):
    page, session = studio
    p, stack = page.project, page.undo_stack
    before = freeze(p)
    if session is None:
        # In the ordinary Python-only profile the same preflight has to cover the linked owner.
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        sequence_of(p).video_track_locked = p.video_tracks[0].locked = True
        with pytest.raises(ValueError):
            commit(p, stack, pair())
        assert stack.count() == 0
        return

    def fail(*args, **kwargs):
        raise RuntimeError('test refused write')
    monkeypatch.setattr(session, 'commit', fail)
    with pytest.raises(RuntimeError, match='refused write'):
        commit(p, stack, pair())
    assert stack.count() == 0 and freeze(p).identity == before.identity
    assert 'BGM' not in session.client.request('studio_snapshot')['studio_state']['audio_keyframes']


def test_real_loudness_destination_requires_the_project_writer(tmp_path):
    """A 2.0 page cannot save destinations through a plain, unbound QUndoStack."""
    import os
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from tests.test_volume_windows_redesign import _page, _project
    from twobyteasr.playback.project_loudness import baseline_identity, project_gain_db
    from twobyteasr.studio.project_loudness_panel import show_project_loudness
    app = QApplication.instance() or QApplication([])
    p = _project(tmp_path)
    page = _page(p)
    page._loudness_cache = {baseline_identity(p): dict(integrated=-12.4, true_peak=-.8, duration=60.,
                                                      elapsed=1., sample_rate=48000, channels=2)}
    managed = os.getenv('TWOBYTE_UNIFIED_STUDIO') == '1'
    if managed:
        show_project_loudness(page)
        panel = page._project_loudness_panel
        QTest.mouseClick(next(d for d in panel.destinations if d.key=='podcast'), Qt.LeftButton)
        assert '尚未就绪' in page.save_state.text() and panel.target.value()==-14.
        assert 'loudness_target' not in p.studio_state
        panel.reject()
        app.processEvents()
        bind_studio_reader(p)
        page.undo_stack = HistoryStack(page)
    core = bind(p)
    try:
        show_project_loudness(page)
        panel = page._project_loudness_panel
        for _ in range(3):
            QTest.mouseClick(panel.match, Qt.LeftButton)
        assert project_gain_db(p)==-1.6 and page.undo_stack.count()==1
        podcast = next(d for d in panel.destinations if d.key=='podcast')
        QTest.mouseClick(podcast, Qt.LeftButton)
        assert podcast.isChecked() and panel.target.value()==-16.
        assert p.studio_state['loudness_target']==-16.
        if managed:
            assert core.client.request('studio_snapshot')['studio_state']['loudness_target']==-16.
            assert page.undo_stack.count()==2
            page.undo_stack.undo()
            assert 'loudness_target' not in p.studio_state
            page.undo_stack.redo()
            assert p.studio_state['loudness_destination']=='podcast'
        panel.target.setValue(-10.)
        panel.apply_match()
        assert project_gain_db(p)==-.2 and '−12.6' in panel.outcome.text()
        panel.monitor.setValue(25)
        assert page.volume_slider.value()==25 and project_gain_db(p)==-.2
        panel.reject()
    finally:
        release(p)
        page.close()
        app.processEvents()
