"""Selection and field publication on a long managed caption revision."""
from types import SimpleNamespace

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_revisions import RenderCueDTO
from twobyteasr.timeline.caption_interval_tree import CaptionTree
from twobyteasr.timeline.caption_revision import CaptionRevision
from twobyteasr.studio import studio_finish_flow as finish


def test_text_edits_carry_the_scheme_preset_but_style_changes_recount(monkeypatch):
    rows = [StudioCue(str(i), 1200*i, 1200*i+900, 'text') for i in range(120)]
    def revision(parent=None):
        node = CaptionRevision()
        node.parent = parent
        node.same_captions = parent is not None
        node.tree = CaptionTree.capture(RenderCueDTO.capture(c) for c in rows)
        node.splice_ids = {'1'}
        return node
    root = revision()
    page = SimpleNamespace(_caption_revision=root)
    rows[1].text = 'new'
    page._caption_revision = revision(root)
    assert finish.current_style_visual(page) == {}
    original = finish._most_used_preset
    counts = []
    def count(records):
        counts.append(len(records))
        return original(records)
    monkeypatch.setattr(finish, '_most_used_preset', count)
    rows[1].text = 'new text'
    edited = page._caption_revision = revision(page._caption_revision)
    assert finish.current_style_visual(page) == {}
    assert counts == []
    rows[1].appearance_override = {'original': {'preset_id': 'dialogue'}}
    page._caption_revision = revision(edited)
    assert finish.current_style_visual(page)['subtitle_style_preset'] == 'dialogue'
    assert counts == [120]
    page._caption_revision = edited
    assert finish.current_style_visual(page) == {}


def test_matching_style_keeps_controls_but_moves_edit_target(tmp_path, monkeypatch):
    from tests.test_studio_style_controller import _page, _finish
    app, page = _page(tmp_path, monkeypatch)
    try:
        controller = page.cue_controller
        controller._load_selected_style()
        first = page.style_controller._control_baseline
        assert first['cue_id'] == 'a' and first['selection_inputs'] is not None
        page.select_cue('c')
        controller._load_selected_style()
        assert page.style_controller._control_baseline is first
        assert first['cue_id'] == 'c'
        assert page.style_font_size.value() == 48
        page.select_cue('b')
        controller._load_selected_style()
        assert page.style_controller._control_baseline is not first
        assert page.style_font_size.value() == 72
        assert page.style_bold.isChecked()
        page.select_cue('a')
        controller._load_selected_style()
        assert page.style_font_size.value() == 48
    finally:
        _finish(page)


def test_timeline_commit_binds_final_text_once_and_undo_keeps_target(tmp_path, monkeypatch):
    from tests.test_studio_cue_controller import _page, _finish, _app
    from twobyteasr.studio import caption_text_tools
    page = _page(tmp_path, monkeypatch)
    bound = []
    original = caption_text_tools.hydrate_editor
    def remember(editor, cue, text):
        if editor is page.cue_text:
            bound.append((cue.id, text))
        return original(editor, cue, text)
    monkeypatch.setattr(caption_text_tools, 'hydrate_editor', remember)
    try:
        page._preview_timer.setInterval(0)  # the initial media load requests an immediate ASS
        page.timeline.text_edit_committed.emit('b', False, 'modified')
        assert page._preview_timer.isActive() and page._preview_timer.interval() == 80
        assert page._caption_presentation_timer.isActive()
        _app().processEvents()
        assert bound == [('b', 'modified')]
        assert page.selected_cue_id == 'b' and page.undo_stack.count() == 1
        assert page.cue_text.toPlainText() == 'modified'
        page.undo_stack.undo()
        _app().processEvents()
        assert page.cue_text.toPlainText() == '第二句'
        page.timeline.text_edit_committed.emit('a', False, '第一句')
        _app().processEvents()
        assert page.selected_cue_id == 'a' and page.cue_text.toPlainText() == '第一句'
    finally:
        _finish(page)


def test_offscreen_selection_binds_geometry_when_playhead_arrives(monkeypatch):
    from twobyteasr.studio.studio_cue_controller import StudioCueController
    from twobyteasr.studio.studio_advanced_flow import StudioAdvancedFlowMixin
    from twobyteasr.studio import canvas_visibility
    shown = []
    cue = StudioCue('a', 300, 900, 'visible later')
    session = SimpleNamespace(_cue_lookup={'a': cue}, selected_cue_id='a')
    panel = SimpleNamespace(language=SimpleNamespace(currentData=lambda: 'original'),
                            sync_overlay=lambda: shown.append('layer'))
    no_op = lambda *args: None
    overlay = SimpleNamespace(isHidden=lambda: True, isVisible=lambda: False, setVisible=no_op, sync_to_video=no_op,
                              raise_=no_op, _schedule_compositor_publish=no_op)
    page = SimpleNamespace(_caption_scene=SimpleNamespace(active=True), _close_requested=False,
                           _cue_lookup=session._cue_lookup, selected_cue_id='a',
                           project=SimpleNamespace(style_recipes={}), isVisible=lambda: True,
                           video=SimpleNamespace(_paused=True), caption_transform_panel=panel,
                           position_edit_button=SimpleNamespace(isChecked=lambda: True),
                           position_overlay=overlay, _selection_geometry=SimpleNamespace(key=None, sync=no_op))
    monkeypatch.setattr(canvas_visibility, 'layer_is_shown', lambda *args: False)
    StudioCueController._sync_selection_overlay(SimpleNamespace(page=page, session=session))
    StudioAdvancedFlowMixin._sync_canvas_selection(page)
    assert shown == []
    monkeypatch.setattr(canvas_visibility, 'layer_is_shown', lambda *args: True)
    StudioAdvancedFlowMixin._sync_canvas_selection(page)
    StudioAdvancedFlowMixin._sync_canvas_selection(page)
    assert shown == ['layer']


def test_first_text_change_reuses_legacy_translation_epochs(monkeypatch):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_revisions import freeze_json
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.managed_caption_fields import ensure_records
    cues = [StudioCue(str(i), i * 1200, i * 1200 + 900, 'original') for i in range(120)]
    project = SubtitleProject(StudioMedia('', duration_ms=150000), cues=cues)
    project.generation_metadata['translations'] = {c.id: 'text' for c in cues}
    project.generation_metadata['translations']['0'] = '  '
    project.validate()
    ensure_independent_captions(project)
    root = CaptionRevision.capture(project)
    monkeypatch.setattr(CaptionRevision, 'translation_at',
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError('unpacked captions')))
    step = ensure_records(project, root)
    assert step.manual_epochs() == freeze_json({str(i): 0 for i in range(1, 120)})
    assert step.translation_record_header()['history'][-1]['records'] == 119


def test_hidden_checklist_batches_but_never_loses_an_offer_or_crosses_projects(monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([])
    panel = QWidget()
    offers, refresh = [], []
    page = SimpleNamespace(project=object(), finish_checklist_panel=panel,
                           micro_upgrade_pill=SimpleNamespace(show_offer=offers.append))
    monkeypatch.setattr(finish, 'ensure_tracker', lambda _: SimpleNamespace(note_text_diff=lambda a, b: b))
    monkeypatch.setattr(finish, 'refresh_finish_checklist', lambda p: refresh.append(p.project))
    for value in ('A', 'B', 'C'):
        finish.on_manual_text_edited(page, 'before', value)
    assert offers == ['A', 'B', 'C'] and not refresh
    timer = page._finish_edit_timer
    assert timer.isActive() and timer.isSingleShot()
    timer.stop()
    timer.timeout.emit()
    assert refresh == [page.project]
    finish.on_manual_text_edited(page, 'before', 'D')
    page.project = object()
    assert timer.isActive()
    timer.stop()
    timer.timeout.emit()
    assert len(refresh) == 1
    panel.show()
    app.processEvents()
    finish.on_manual_text_edited(page, 'before', 'E')
    assert refresh[-1] is page.project
    panel.close()


def test_offscreen_commit_never_delays_playhead_or_visible_caption():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_cue_controller import StudioCueController
    from twobyteasr.projects.studio_runtime_state import DirtyDomain
    app = QApplication.instance() or QApplication([])
    timer = QTimer()
    timer.setSingleShot(True)
    delta = SimpleNamespace(dirty=DirtyDomain.CUE_CONTENT, local_caption_state=True, affected_cue_ids={'b'})
    controller = SimpleNamespace(session=SimpleNamespace(runtime=SimpleNamespace(last_delta=delta),
                                 _cue_lookup={'b': StudioCue('b', 4000, 5000, 'word')}))
    hits = []
    page = controller.page = SimpleNamespace(project=object(), video=SimpleNamespace(_paused=True),
                _caption_presentation_timer=timer, _preview_timer=QTimer(),
                _caption_scene=SimpleNamespace(active=True, token=(0,0,0,0,('a',))),
                _selected_cue_is_at_playhead=lambda cue: False, _sync_canvas_selection=lambda: hits.append(True))
    timer.start(0)
    StudioCueController._coalesce_offscreen_frame(controller, 'b')
    assert hits == [True] and timer.interval() == 80
    SubtitleStudioPage._queue_caption_presentation(page, owner_reason='seek')
    assert timer.isActive() and timer.interval() == 0
    page._selected_cue_is_at_playhead = lambda cue: True
    StudioCueController._coalesce_offscreen_frame(controller, 'b')
    assert timer.interval() == 0
    page._selected_cue_is_at_playhead = lambda cue: False
    page.video._paused = False
    StudioCueController._coalesce_offscreen_frame(controller, 'b')
    assert timer.interval() == 0
    timer.stop()


def test_timeline_translation_undo_restores_empty_layer(tmp_path, monkeypatch):
    from tests.test_studio_cue_controller import _page, _finish, _app
    page = _page(tmp_path, monkeypatch)
    try:
        page.timeline.text_edit_committed.emit('b', True, 'new translation')
        _app().processEvents()
        assert page.project.generation_metadata['translations']['b'] == 'new translation'
        assert page.selected_cue_id == 'b' and page.undo_stack.count() == 1
        page.undo_stack.undo()
        _app().processEvents()
        assert not page.project.generation_metadata.get('translations', {}).get('b')
        assert page.project.cues[1].text == '第二句'
        page.undo_stack.redo()
        _app().processEvents()
        assert page.project.generation_metadata['translations']['b'] == 'new translation'
    finally:
        _finish(page)
