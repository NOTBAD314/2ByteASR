"""A saved preset on a whole bilingual project (2026-12-20, a user's 564 subtitles: the preset «中文译文» seemed to do nothing)."""
import copy
from dataclasses import asdict

import pytest

from tests.test_presentation_scope_contract import page  # noqa: F401 - the fixture
from tests.test_studio_interaction_bulk import settled
from twobyteasr.caption_style.scoped_style import effective_layer_style
from twobyteasr.projects.studio_project import StudioCue, load_project, save_project
from twobyteasr.projects.studio_revisions import StudioRevisionStore

COUNT = 564


def _look(project, layer):
    return [(style.font_family, style.font_size, style.outline_width) for cue in project.cues
            for style in [effective_layer_style(project, cue, layer)]]


def _state(project):
    return copy.deepcopy([(c.id, c.text, c.style_id, c.base_preset_id, c.effect_id, c.appearance_override, c.transform)
                          for c in project.cues])


@pytest.fixture
def whole(page, monkeypatch):  # noqa: F811
    from twobyteasr.system import resident_worker
    monkeypatch.setattr(resident_worker, 'shared_worker', lambda: None)
    project = page.project
    for i in range(len(project.cues), COUNT):
        project.cues.append(StudioCue(f'more-{i}', i * 3000, i * 3000 + 2400, f'字幕{i}', speaker_id='A'))
        project.generation_metadata['translations'][f'more-{i}'] = f'Translation {i}'
    project.validate()
    page._cue_lookup = {c.id: c for c in project.cues}
    page._revision_store = StudioRevisionStore(project)
    page.cue_model.set_project(project)
    page.timeline.set_project(project)
    page.style_scope.setCurrentIndex(page.style_scope.findData('all'))
    page.undo_stack.clear()
    return page


def _use(page, monkeypatch, layer, **values):
    from twobyteasr.caption_style import studio_style_controller as controller
    source = asdict(page._selected_style_source(use_cue_style=False))
    patch = {**source, 'id': f'user-{layer}', 'name': '中文译文', **values}
    monkeypatch.setattr(controller.StylePresetStore, 'load_patch', lambda _self, _id: copy.deepcopy(patch))
    page.style_layer.setCurrentIndex(page.style_layer.findData(layer))
    page._apply_style(replace_preset=True)


def test_a_preset_reaches_every_line_of_the_chosen_language_and_undoes(whole, monkeypatch, tmp_path):
    project = whole.project
    before, original = _state(project), _look(project, 'original')
    _use(whole, monkeypatch, 'translation', font_family='SimHei', font_size=44., outline_width=6.)
    settled(whole)
    assert _look(project, 'translation') == [('SimHei', 44., 6.)] * COUNT
    assert _look(project, 'original') == original, 'the other language keeps its look'
    _use(whole, monkeypatch, 'original', font_family='Arial', font_size=71., outline_width=3.)
    settled(whole)
    assert _look(project, 'original') == [('Arial', 71., 3.)] * COUNT
    assert _look(project, 'translation') == [('SimHei', 44., 6.)] * COUNT
    target = tmp_path / 'presets.2byteproj'
    save_project(project, target)
    again = load_project(target)
    assert _look(again, 'translation') == [('SimHei', 44., 6.)] * COUNT and _look(again, 'original')[0] == ('Arial', 71., 3.)
    whole.undo_stack.undo()
    whole.undo_stack.undo()
    assert _state(project) == before


def test_a_batch_that_fails_says_so_and_changes_nothing(whole, monkeypatch):
    from twobyteasr.caption_style.prepared_presentation import PreparedPresentationCommand
    project, before, hints = whole.project, _state(whole.project), []
    monkeypatch.setattr(whole, '_show_studio_hint', hints.append)

    def broken(_self, _undo):
        raise AttributeError("'PreparedPresentationCommand' object has no attribute 'saved_generations'")
    monkeypatch.setattr(PreparedPresentationCommand, '_combined', broken)
    _use(whole, monkeypatch, 'translation', font_size=44.)
    with pytest.raises(AssertionError):
        settled(whole)                  # it ends with an error, not with silence
    assert not whole._style_application_busy
    monkeypatch.undo()
    assert hints[-1].startswith('样式应用失败') and whole.save_state.text() == hints[-1]
    assert _state(project) == before and whole.undo_stack.count() == 0
