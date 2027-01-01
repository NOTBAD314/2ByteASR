"""Picture review uses the same interval, layer and adoption commands as Studio."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_w11_multimodal_context import make_clip
from tests.test_w11_visual_glossary import Replay
from twobyteasr.caption_style.caption_layer_transform import GeometryBatch
from twobyteasr.glossary import scheme_glossary
from twobyteasr.projects.series_store import SeriesStore
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                                load_project, save_project)
from twobyteasr.recognition.nextgen_picture import picture_suggestions
from twobyteasr.recognition.visual_glossary_bridge import VisualGlossary, VisualTerm, analyze_with_glossary
from twobyteasr.studio.director_agent import compile_dossier
from twobyteasr.studio.director_picture_ui import PicturePanel
from twobyteasr.studio.director_scan import DirectorScan, project_key
from twobyteasr.subtitle_rules.multimodal_context import SafeZone, VisualContext


@pytest.fixture
def panel(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    monkeypatch.setattr("twobyteasr.runtime_paths.user_data_root", lambda: tmp_path)
    project = SubtitleProject(media=StudioMedia(str(tmp_path/"input.mp4"), duration_ms=3000),
                              cues=[StudioCue("a", 0, 920, "拿到月影箭了"),
                                    StudioCue("b", 920, 1840, "走吧"),
                                    StudioCue("guest", 550, 1500, "这边", speaker_id="S01")],
                              speakers=[StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "搭档")],
                              render_settings={"_cue_domain": "timeline", "play_res_y": 1080, "play_res_x": 1920})
    project.validate()
    page = SimpleNamespace(project=project, timeline=SimpleNamespace(locked_speakers=set()),
                           undo_stack=QUndoStack(), _changed=lambda *args, **kwargs: None)
    widget = PicturePanel(page)
    widget.resize(900, 540)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()
    page.undo_stack.clear()
    app.processEvents()


def scan(project, *, encoded=False):
    if encoded:
        context, glossary = analyze_with_glossary(make_clip(project.media.path), backend=Replay())
    else:
        context = VisualContext(3000, (1000,), safe_zones=(SafeZone(400, 800, .30),),
                                pts_ms=tuple(range(0, 3000, 40)))
        glossary = VisualGlossary((VisualTerm("月影剑", 400, 920, .95, "装备"),))
    key = project_key(project)
    picture = picture_suggestions(project, context, glossary)
    dossier = compile_dossier(project.cues, [], context, project_id=project.project_id, duration_ms=3000,
                              revision=key, terms_by_cue={item.cue_id: item.terms for item in picture})
    return DirectorScan(key, dossier, context, glossary, picture, {}, False)


def check(panel, *keys):
    found = set()
    for i in range(panel.table.topLevelItemCount()):
        item = panel.table.topLevelItem(i)
        row = item.data(0, Qt.UserRole)
        if (row.cue_id, row.kind) in keys:
            found.add((row.cue_id, row.kind))
            item.setCheckState(0, Qt.Checked)
    assert found == set(keys)
    assert panel.apply_button.isEnabled()


def click(button):
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.LeftButton)


def rendered_y(project):
    return round(GeometryBatch(project).values(next(c for c in project.cues if c.id == "a"), "original")["position_y"])


def test_encoded_suggestions_apply_real_commands_once_persist_and_undo(panel, tmp_path):
    project = panel.page.project
    stack = panel.page.undo_stack
    project.cues[0].appearance_override = {"primary_color": "#113388"}
    panel.set_scan(scan(project, encoded=True))
    before = deepcopy(project.cues)
    assert not panel.apply_button.isEnabled() and not list(panel._checked())
    assert not panel.save_term.isEnabled()
    check(panel, ("a", "timing"), ("a", "position"), ("a", "text"), ("b", "timing"))
    click(panel.apply_button)
    assert stack.count() == stack.index() == 1, panel.status.text()
    a, b, guest = project.cues
    assert (a.end_ms, b.start_ms, a.text) == (1000, 1000, "拿到月影剑了")
    assert rendered_y(project) == int(1080 * (1-.297))
    assert guest == before[2] and a.appearance_override["primary_color"] == "#113388"
    path = tmp_path/"verified.2byteproj"
    save_project(project, path)
    restored = load_project(path)
    assert restored.cues[0].text == a.text and rendered_y(restored) == rendered_y(project)
    stack.undo()
    assert project.cues == before
    stack.redo()
    assert project.cues[0].text == "拿到月影剑了" and project.cues[1].start_ms == 1000


def test_unchecked_text_and_partial_edge_are_not_silent_edits(panel):
    project = panel.page.project
    panel.set_scan(scan(project))
    before = deepcopy(project.cues)
    check(panel, ("a", "timing"), ("a", "position"))
    click(panel.apply_button)
    assert not panel.page.undo_stack.count() and before == project.cues
    check(panel, ("b", "timing"))
    click(panel.apply_button)
    assert panel.page.undo_stack.index() == 1, panel.status.text()
    assert project.cues[0].text == "拿到月影箭了" and rendered_y(project) == 756
    assert project.cues[2] == before[2]


@pytest.mark.parametrize("change", ("speaker", "track", "manual", "status", "confirmed", "translation",
                                    "blank", "edited", "timing", "switched", "disabled"))
def test_protection_rechecked_even_when_scan_key_omits_a_field(panel, change, monkeypatch):
    page = panel.page
    project = page.project
    panel.set_scan(scan(project))
    check(panel, ("a", "text"), ("a", "position"))
    if change == "speaker":
        page.timeline.locked_speakers.add("S00")
    elif change == "track":
        project.studio_state["subtitle_track_locks"] = ["S00"]
    elif change == "manual":
        project.studio_state["manual_caption_text"] = {"a": "拿到月影箭了"}
    elif change == "status":
        project.studio_state["cue_statuses"] = {"a": "done"}
    elif change == "confirmed":
        project.studio_state["review_confirmations"] = {"a": True}
    elif change == "translation":
        project.generation_metadata["translations"] = {"a": "A sword"}
    elif change == "blank":
        project.generation_metadata["translation_records"] = {"records": {"a": {"text": ""}}}
    elif change == "edited":
        project.cues[0].text = "手改"
    elif change == "timing":
        project.cues[0].end_ms -= 10
    elif change == "switched":
        page.project = deepcopy(project)
    elif change == "disabled":
        monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "0")
    before = deepcopy(project.cues)
    click(panel.apply_button)
    assert not page.undo_stack.count()
    assert project.cues == page.project.cues == before


def test_series_click_only_saves_spelling_and_rechecks_destination(panel, tmp_path, monkeypatch):
    import subtitle_core as legacy
    path = tmp_path/"terms"/"confirmed.json"
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    own, other = (scheme_glossary.create_library(name) for name in ("甲", "乙"))
    store = SeriesStore()
    series = store.create("游戏录播", glossary_ids=[own])
    project = panel.page.project
    project.studio_state["series_binding"] = {"series_id": series.id}
    original = deepcopy(project.cues)
    before = path.read_bytes()
    report = scan(project)
    panel.set_scan(report)
    assert panel.terms.currentData().text == "月影剑"
    series.glossary_ids = [other]
    store.save(series)
    click(panel.save_term)
    assert path.read_bytes() == before
    series.glossary_ids = [own]
    store.save(series)
    click(panel.save_term)
    assert [(x["from"], x["to"]) for x in legacy.learned_mappings_for_game(own)] == [("月影剑", "月影剑")]
    assert not legacy.learned_mappings_for_game(other)
    assert not panel.page.undo_stack.count() and project.cues == original
    check(panel, ("a", "text"))
    saved = path.read_bytes()
    click(panel.apply_button)
    assert panel.page.undo_stack.count() == 1
    panel.page.undo_stack.undo()
    assert project.cues == original and path.read_bytes() == saved


def test_real_history_stack_and_batch_undo(panel, tmp_path):
    from tests.writer_desk import Desk
    from twobyteasr.projects.document_read import read_cues
    desk = Desk(panel.page.project.to_dict(), tmp_path/"history.2byteproj", rust=False)
    desk.page._changed = lambda *args, **kwargs: None
    widget = PicturePanel(desk.page)
    widget.show()
    try:
        report = scan(desk.project)
        widget.set_scan(report)
        before = [(c.id, c.text, c.start_ms, c.end_ms) for c in read_cues(desk.project)]
        check(widget, ("a", "timing"), ("b", "timing"), ("a", "position"), ("a", "text"))
        click(widget.apply_button)
        assert desk.stack.count() == 1, widget.status.text()
        assert next(c for c in read_cues(desk.project) if c.id == "a").text == "拿到月影剑了"
        desk.stack.undo()
        assert before == [(c.id, c.text, c.start_ms, c.end_ms) for c in read_cues(desk.project)]
    finally:
        widget.close()
        desk.close()


def test_filled_undo_limit_still_reports_success(panel):
    from PySide6.QtGui import QUndoCommand
    stack = panel.page.undo_stack
    stack.setUndoLimit(1)
    stack.push(QUndoCommand("unrelated older edit"))
    project = panel.page.project
    panel.set_scan(scan(project))
    check(panel, ("a", "text"))
    click(panel.apply_button)
    assert stack.index() == 1 and "1" in panel.status.text()
    assert project.cues[0].text == "拿到月影剑了"
    stack.undo()
    assert project.cues[0].text == "拿到月影箭了"


def test_manual_position_and_animation_are_retained(panel):
    project = panel.page.project
    project.cues[0].transform = {"language_layers": {"original": {"position_y": 912}}}
    panel.set_scan(scan(project))
    kinds = {panel.table.topLevelItem(i).data(0, Qt.UserRole).kind for i in range(panel.table.topLevelItemCount())
             if panel.table.topLevelItem(i).data(0, Qt.UserRole).cue_id == "a"}
    assert kinds == {"text", "timing"}
    check(panel, ("a", "text"))
    click(panel.apply_button)
    assert rendered_y(project) == 912


@pytest.mark.parametrize("segments", (((0, 1000, 0, 1000), (0, 1000, 1000, 2000)), ((200, 1000, 0, 800),)))
def test_repeated_and_clipped_source_is_never_a_shared_text_target(panel, segments):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, projected_cues
    project = panel.page.project
    project.render_settings.pop("_cue_domain")
    path = project.media.path
    project.edit_sequence = EditSequence(source_path=path, source_duration_ms=3000, segments=[
        VideoSegment(str(i), path, *times) for i, times in enumerate(segments)]).to_dict()
    assert len([c for c in projected_cues(project) if c.text == "拿到月影箭了"]) == len(segments)
    report = scan(project)
    assert any(item.spelling for item in report.picture)
    panel.set_scan(report)
    assert not [panel.table.topLevelItem(i) for i in range(panel.table.topLevelItemCount())
                if panel.table.topLevelItem(i).data(0, Qt.UserRole).owner_id == "a"]


def test_picture_button_only_undoes_its_own_topmost_entry(panel):
    from PySide6.QtGui import QUndoCommand
    project = panel.page.project
    initial = deepcopy(project.cues)
    panel.set_scan(scan(project))
    check(panel, ("a", "position"), ("a", "text"))
    click(panel.apply_button)
    click(panel.undo_button)
    assert project.cues == initial and panel.page.undo_stack.index() == 0
    panel.set_scan(scan(project))
    check(panel, ("a", "text"))
    click(panel.apply_button)
    panel.page.undo_stack.push(QUndoCommand("subsequent manual command"))
    assert not panel.undo_button.isEnabled()
    panel._undo()
    assert panel.page.undo_stack.index() == 2 and project.cues[0].text == "拿到月影剑了"


def test_lock_added_after_adoption_blocks_dedicated_undo(panel):
    project = panel.page.project
    panel.set_scan(scan(project))
    check(panel, ("a", "text"))
    click(panel.apply_button)
    panel.page.timeline.locked_speakers.add("S00")
    click(panel.undo_button)
    assert panel.page.undo_stack.index() == 1 and project.cues[0].text == "拿到月影剑了"

def test_ai_spelling_vote_is_time_scoped_and_cannot_select_or_edit(panel, monkeypatch):
    import json
    from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
    from twobyteasr.studio.director_proofread import review_spellings

    project = panel.page.project
    panel.set_scan(scan(project, encoded=True))
    held = project_key(project)
    request = panel.spelling_review()
    assert request.cue_ids == ("a",)
    captured = []

    def reply(messages, **kwargs):
        captured.append(messages[-1]["content"])
        return json.dumps({"votes": [{"id": 0, "choice": "screen", "reason": "画面提示了装备名"}]})

    provider = OpenAICompatibleProvider(dict(provider="custom", url="https://offline.invalid/v1/chat/completions",
                                             model="replay", api_key="fixture"), sender=reply)
    with pytest.raises(PermissionError):
        review_spellings(request, provider)
    assert not captured
    votes = review_spellings(request, provider, allow_remote=True)
    assert votes["a"][0] == "screen"
    assert len(captured) == 1 and "白雪港" not in captured[0] and "走吧" not in captured[0]
    row, = json.loads(captured[0])
    assert row["range_ms"] == [0, 920] and row["screen"] == "拿到月影剑了"
    assert row["original"] == "拿到月影箭了"
    panel.show_votes(votes)
    assert not tuple(panel._checked()) and not panel.apply_button.isEnabled()
    assert project_key(project) == held and not panel.page.undo_stack.count()
    check(panel, ("a", "text"))
    click(panel.apply_button)
    assert project.cues[0].text == "拿到月影剑了"
    click(panel.undo_button)
    assert project.cues[0].text == "拿到月影箭了"


@pytest.mark.parametrize("response", [
    {"votes": []}, {"votes": [{"id": False, "choice": "screen", "reason": "bad"}]},
    {"votes": [{"id": 0, "choice": "replace", "reason": "bad"}]},
    {"votes": [{"id": 0, "choice": "screen", "text": "不要替换", "reason": "bad"}]},
    {"votes": [{"id": 0, "choice": "uncertain", "reason": "https://unwanted.invalid"}]},
])
def test_bad_visual_review_cannot_change_the_local_offer(panel, response):
    from twobyteasr.studio.director_proofread import review_spellings, InvalidPlan
    panel.set_scan(scan(panel.page.project))
    request = panel.spelling_review()
    provider = SimpleNamespace(structured_complete=lambda *_a, **_kw: response)
    with pytest.raises(InvalidPlan):
        review_spellings(request, provider, allow_remote=True)
    assert not tuple(panel._checked())
    assert not panel.page.undo_stack.count() and panel.page.project.cues[0].text == "拿到月影箭了"
