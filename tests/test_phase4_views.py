"""Single-caption propagation boundaries, including the views that stay asleep."""
from types import SimpleNamespace

from PySide6.QtTest import QSignalSpy

from tests.test_studio_style_controller import _page, _finish
from twobyteasr.caption_style.caption_transform_panel import CaptionTransformPanel
from twobyteasr.projects.studio_runtime_state import DirtyDomain
from twobyteasr.timeline.selection_scope import SelectionScope


def test_text_edits_rebind_only_the_manuscript_and_caption_consumers(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch)
    try:
        stack = page.undo_stack
        model = page.cue_model
        inspectors = QSignalSpy(stack.inspectorIndexChanged)
        documents = QSignalSpy(stack.documentIndexChanged)
        captions = QSignalSpy(stack.captionsIndexChanged)
        changed = QSignalSpy(model.dataChanged)
        resets = QSignalSpy(model.modelReset)
        count = QSignalSpy(page.timeline.selection_count_changed)
        assert page.cue_controller.set_text('a', '改字')
        app.processEvents()
        assert page.cue_text.toPlainText() == '改字'
        stack.undo()
        app.processEvents()
        assert page.cue_text.toPlainText() == 'First'
        stack.redo()
        app.processEvents()
        assert page.cue_text.toPlainText() == '改字'
        assert page.session.runtime.subscriber_errors == []
        assert captions.count() == 3
        assert inspectors.count() == documents.count() == resets.count() == count.count() == 0
        assert changed.count() and all(changed.at(i)[0].row() == changed.at(i)[1].row() == 0
                                       for i in range(changed.count()))
        # A pending broad notification must survive the next typed edit.
        page.cue_controller.set_speaker('a', 'S02')
        page.cue_controller.set_text('a', '再改')
        app.processEvents()
        assert documents.count() and inspectors.count() and captions.count() >= 4
        assert stack.index() == 3
    finally:
        _finish(page)


def test_repeated_selection_keeps_mixed_summary_and_changes_the_edit_target(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch)
    try:
        panel = page.caption_transform_panel
        page.style_scope.setCurrentIndex(page.style_scope.findData('all'))
        page.select_cue('a')
        page._style_selection_refresh.settle()
        before = page.style_scope_summary.text()
        assert '混合' in before
        inspect = page.style_controller._control_baseline
        page.select_cue('c')
        page._style_selection_refresh.settle()
        assert inspect is page.style_controller._control_baseline
        assert inspect['cue_id'] == 'c' and page.style_scope_summary.text() == before
        assert page.undo_stack.count() == 0
        page.style_scope.setCurrentIndex(page.style_scope.findData('current'))
        page.style_font_size.setValue(63)
        page._commit_style_now()
        from twobyteasr.caption_style.scoped_style import effective_layer_style
        assert [effective_layer_style(page.project, c).font_size for c in page.project.cues] == [48, 72, 63]
        # One read supplies the editor, every button and the four motion tracks.
        reads = []
        original = panel.key_editor.target
        monkeypatch.setattr(panel.key_editor, 'target', lambda: reads.append(1) or original())
        panel.refresh()
        assert len(reads) == 1
        assert panel.motion_list.cue.id == 'c'
        assert all(keys.clock_owner is panel.key_editor for keys in panel.key_buttons.values())
        # The unfiltered review list contains both anchors already.
        resets = QSignalSpy(page.cue_model.modelReset)
        page.cue_model.move_review_anchor('a')
        page.cue_model.move_review_anchor('b')
        page.cue_model.release_review_anchor('c')
        assert not resets.count()
    finally:
        _finish(page)


def test_only_unpaired_words_can_reuse_a_geometry_measurement():
    project = SimpleNamespace(studio_state={}, generation_metadata={})
    before = SimpleNamespace(visual_revision=4, mapping_revision=2)
    after = SimpleNamespace(visual_revision=5, mapping_revision=2)
    delta = SimpleNamespace(dirty=DirtyDomain.CUE_CONTENT, affected_cue_ids={'a'})
    scope = SelectionScope.all(1500)
    prior = ((id(project), 4, 2, scope, 'original'), 'pending', None)
    panel = SimpleNamespace(page=SimpleNamespace(project=project), _geometry_summary=prior)
    CaptionTransformPanel.note_caption_edit(panel, delta, before, after)
    assert panel._geometry_summary[0][1] == 5
    panel._geometry_summary = prior
    project.generation_metadata['translations'] = {'a': 'the translated words'}
    CaptionTransformPanel.note_caption_edit(panel, delta, before, after)
    assert panel._geometry_summary == prior
    project.generation_metadata.clear()
    delta.dirty |= DirtyDomain.CUE_STYLE
    CaptionTransformPanel.note_caption_edit(panel, delta, before, after)
    assert panel._geometry_summary == prior


def test_mixed_inputs_ignore_receipts_but_preserve_language_faces_and_alignment():
    from twobyteasr.caption_style.studio_style_controller import _appearance_inputs
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import RenderCueDTO

    cue = StudioCue('a', 0, 1000, 'test', appearance_override={'original': {'font_size': 44}})

    def inputs(language='original', text=''):
        return _appearance_inputs(RenderCueDTO.capture(cue), language, text)

    before = inputs()
    cue.transform = {'display_timing_receipt': {'samples': [1, 2, 3]}, 'position_x': 10}
    cue.appearance_override['text_alignment'] = {'before': 'foo'}
    assert inputs() == before
    cue.transform['language_layers'] = {'translation': {'font_size': 33}}
    assert inputs() == before
    assert inputs('translation', '日本語の文章') != inputs('translation', 'Test')
    translated = inputs('translation', 'Test')
    cue.appearance_override['translation'] = {'style': {'font_family': 'Arial'}}
    assert inputs('translation', 'Test') != translated
    assert inputs() == before
    cue.transform['alignment'] = 8
    assert inputs() != before
    cue.transform.pop('alignment')
    cue.transform['language_layers']['original'] = {'font_size': 69}
    assert inputs() != before
