"""「专名与方案」面板：已启用词库、存为方案、统一入库、套用回执（2026-12-09 用户反馈）。"""
from __future__ import annotations

import json
import os
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTabWidget, QWidget

import subtitle_core as legacy
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
from twobyteasr.projects.auto_pipeline import AutoPipelineConfig, run_auto_pipeline
from twobyteasr.projects.series_store import (CastMember, SeriesRecord, SeriesStore, last_useful_series,
                                               series_has_assets)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path))
    # Inside the data root, as installed: the scheme pipeline reads glossaries only from there.
    (tmp_path / "2ByteASR").mkdir()
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "2ByteASR" / "learned_game_terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    roco = legacy.create_learned_content("洛克王国", create_new=True)
    legacy.add_learned_mapping(roco, "迪摩", "迪莫", category="角色", origin="手动")
    return SimpleNamespace(tmp=tmp_path, roco=roco)


def _project(name, glossary_ids=(), *, named=True, texts=("这个蒙西技能很强", "蒙西技能再来", "迪摩出场了")):
    speakers = [StudioSpeaker(id="S00", name="小K" if named else "S00", color="#4f8557"),
                StudioSpeaker(id="S01", name="阿七" if named else "S01", color="#e0809f")]
    cues = [StudioCue(id=f"c{i}", start_ms=i * 1500, end_ms=i * 1500 + 1000, speaker_id=f"S0{i % 2}", text=text,
                      style_id="game" if named else "default")
            for i, text in enumerate(texts)]
    return SubtitleProject(media=StudioMedia(path=f"{name}.mp4", display_name=name), speakers=speakers,
                           cues=cues, glossary_ids=list(glossary_ids))


def test_style_prefill_reads_only_preset_inputs_including_overrides(monkeypatch):
    from twobyteasr.studio import studio_finish_flow as finish
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    project = _project("长工程")
    for cue in project.cues[:2]:
        cue.appearance_override = {'original': {'preset_id': 'dialogue'}}
    expected = finish.current_style_visual(project)
    assert expected['subtitle_style_preset'] == 'dialogue'
    rows = tuple(RenderCueDTO.capture(cue) for cue in project.cues)
    monkeypatch.setattr(finish, 'read_records_only', lambda p: rows)
    monkeypatch.setattr(RenderCueDTO, 'to_dict', lambda *a: pytest.fail('whole caption expanded'))
    assert finish.current_style_visual(project) == expected


def _page(env, project, *, harvest_cards=()):
    from twobyteasr.studio.mission_strip_ui import FinishChecklistPanel
    from twobyteasr.studio.studio_finish_flow import install_studio_finish_wiring
    tabs = QTabWidget()
    tabs.addTab(QWidget(), "字幕列表")
    panel = FinishChecklistPanel(tabs)
    tabs.addTab(panel, "专名与方案")
    opened = []
    page = SimpleNamespace(project=project, source_tabs=tabs, finish_checklist_panel=panel, undo_stack=QUndoStack(),
                           _changed=lambda: None, _speaker_structure_changed=lambda: None,
                           _learning_store=GlossaryLearningStore(env.tmp / "learning.json"),
                           _term_harvest=SimpleNamespace(result=SimpleNamespace(cards=tuple(harvest_cards)),
                                                         open_panel=lambda: opened.append(1)),
                           opened=opened)
    install_studio_finish_wiring(page)
    return page


def _texts(widget):
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # drop cards replaced by a re-render
    return [label.text() for label in widget.findChildren(QLabel)] + [b.text() for b in widget.findChildren(QPushButton)]


def _button(widget, name):
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    found = widget.findChildren(QPushButton, name)
    return found[0] if found else None


def _picker_items(panel):
    """The schemes offered (2026-12-10): chips on 「给这个系列建一份方案」, or the folder card's 「换」 menu."""
    from twobyteasr.studio.series_folder_card import SchemeFolderCard
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    chips = panel.findChildren(QPushButton, "finishSchemeChip")
    if chips:
        return [chip.property("seriesName") for chip in chips]
    card = panel.findChild(SchemeFolderCard)
    return [action.text() for action in card.switch_menu().actions() if action.data()] if card is not None else []


def _profile_copy(store, name, profile_id):
    """A scheme as the 12-09 builds' migration copied it from a home-page recognition profile."""
    return store.save(SeriesRecord(
        id=f"ser_{uuid.uuid4().hex[:10]}", name=name, language="zh",
        recognition={"recognition_plan": "custom", "primary_asr": "qwen3-asr-api", "timestamp_model": "",
                     "evidence_model": "", "asr_config": {}, "llm_config": {}, "subtitle_mode": "monolingual"},
        visual={"subtitle_style_preset": "default"}, export={"render_preset": "default", "export_format": "srt"},
        source_profile_id=profile_id, episode_count=2,
        provenance=[{"at": "2026-12-09T00:20:00+00:00", "kind": "migrated_profile", "source_id": profile_id}]))


def _write_profiles(env, *names):
    (env.tmp / "2ByteASR" / "profiles.json").write_text(json.dumps(
        {"profiles": [{"id": f"p{i}", "name": name, "primary_asr": "qwen3-asr-api"} for i, name in enumerate(names)]},
        ensure_ascii=False), "utf-8")


# ------------------------------------------------------------------ store
def test_settle_writes_term_entries_through_the_given_writer(tmp_path):
    store = SeriesStore(tmp_path / "series")
    rec = store.create("洛克", glossary_ids=["g1"])
    calls = []
    store.settle(rec.id, [{"kind": "term_entry", "checked": True,
                           "payload": {"from": "蒙西", "to": "萌系", "category": "技能名"}}],
                 add_term=lambda glossary, source, target, category: calls.append((glossary, source, target, category)) or True)
    assert calls == [("g1", "蒙西", "萌系", "技能名")]
    assert "term:蒙西->萌系" in store.get(rec.id).provenance[-1]["items"]


def test_settle_reports_terms_it_could_not_write(tmp_path):
    store = SeriesStore(tmp_path / "series")
    rec = store.create("没有词库的方案")
    store.settle(rec.id, [{"kind": "term_entry", "payload": {"from": "蒙西", "to": "萌系"}}], add_term=lambda *a: True)
    assert store.last_settle_report["skipped"] == [("蒙西", "萌系", "方案还没有词库")]


def test_unbound_delta_lists_glossaries_cast_and_style(tmp_path):
    store = SeriesStore(tmp_path / "series")
    items = store.compute_delta("", glossary_ids=["g1"], speakers=[{"name": "小K", "color": "#fff"}],
                                visual={"subtitle_style_preset": "game"})
    assert {item["kind"] for item in items} == {"glossary_link", "cast_add", "visual"}


def test_bound_delta_compares_only_the_style_preset_and_settle_keeps_overrides(tmp_path):
    store = SeriesStore(tmp_path / "series")
    rec = store.create("实况", visual={"subtitle_style_preset": "game", "style_overrides": {"font_size": 42}})
    assert store.compute_delta(rec.id, visual={"subtitle_style_preset": "game"}) == []
    items = store.compute_delta(rec.id, visual={"subtitle_style_preset": "candy"})
    store.settle(rec.id, items)
    assert store.get(rec.id).visual == {"subtitle_style_preset": "candy", "style_overrides": {"font_size": 42}}


def test_pipeline_keeps_glossary_suggestions_and_says_when_there_is_no_glossary(tmp_path):
    project = _project("一集", named=False)
    store = SeriesStore(tmp_path / "series")
    rec = store.create("洛克", glossary_ids=["g1"])
    hit = {"cue_id": "c0", "source": "蒙西", "target": "萌系", "reason": "alias"}
    receipt = run_auto_pipeline(project, rec, config=AutoPipelineConfig(run_speakers=False, run_style_preset=False),
                                glossary_matcher=lambda _p, _ids: {"proposals": 1, "matched_cues": 1, "hits": [hit]})
    assert receipt.stages[0].details["hits"] == [hit]
    bare = store.create("空方案")
    receipt = run_auto_pipeline(project, bare, config=AutoPipelineConfig(run_speakers=False, run_style_preset=False),
                                glossary_matcher=lambda _p, _ids: {"proposals": 0, "hits": []})
    assert "没有词库" in receipt.stages[0].summary


# ------------------------------------------------------------------ panel and flow
def test_unbound_project_shows_enabled_glossary_and_a_real_save_button(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    page = _page(env, _project("洛克王国 第1集", [env.roco]))
    refresh_finish_checklist(page)
    panel = page.finish_checklist_panel
    texts = _texts(panel)
    assert any("洛克王国" == text for text in texts)
    for name in ("finishCheckWithGlossary", "finishSwitchGlossary", "finishManageGlossary", "finishSaveAsScheme"):
        assert _button(panel, name) is not None, name
    assert not any("「收进方案卡」" in text for text in texts)
    # The unbound project's changes are listed, so 收进方案卡 is reachable too.
    assert any(b.text() == "收进方案卡" for b in panel.findChildren(QPushButton))


def test_save_as_scheme_carries_glossary_cast_style_and_binds(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist, save_project_as_scheme
    project = _project("洛克王国 第1集", [env.roco])
    page = _page(env, project)
    rec = save_project_as_scheme(page, "洛克王国直播")
    assert rec.glossary_ids == [env.roco]
    assert [member.name for member in rec.cast] == ["小K", "阿七"]
    assert rec.visual.get("subtitle_style_preset") == "game"
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    refresh_finish_checklist(page)
    assert "洛克王国直播" in _texts(page.finish_checklist_panel)


def test_second_project_picks_the_scheme_and_apply_reports_what_happened(env):
    from twobyteasr.studio.studio_finish_flow import (bind_scheme, refresh_finish_checklist, run_scheme_now,
                                                      save_project_as_scheme)
    first = _page(env, _project("洛克王国 第1集", [env.roco]))
    rec = save_project_as_scheme(first, "洛克王国直播")
    project = _project("洛克王国 第2集", named=False)
    page = _page(env, project)
    project.studio_state.pop("series_binding", None)
    refresh_finish_checklist(page)
    chips = page.finish_checklist_panel.findChildren(QPushButton, "finishSchemeChip")
    assert any(chip.property("seriesId") == rec.id for chip in chips)
    bind_scheme(page, rec.id)
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    summary = run_scheme_now(page)
    assert env.roco in project.glossary_ids
    assert [sp.name for sp in project.speakers] == ["小K", "阿七"]
    assert "说话人" in summary
    texts = _texts(page.finish_checklist_panel)
    assert any("迪摩" in text and "迪莫" in text for text in texts), texts
    apply = [b for b in page.finish_checklist_panel.findChildren(QPushButton, "finishHitApply")]
    assert apply
    apply[0].click()
    assert project.cues[2].text == "迪莫出场了"
    page.undo_stack.undo()
    assert project.cues[2].text == "迪摩出场了"


def test_fix_n_places_goes_through_the_learning_store_and_names_the_glossary(env):
    from twobyteasr.studio.studio_finish_flow import handle_checklist_action, refresh_finish_checklist
    from twobyteasr.projects.mission_plan import load_from_project
    project = _project("洛克王国 第1集", [env.roco])
    page = _page(env, project)
    store = page._learning_store
    for token in ("ev-1", "ev-2"):
        store.record_manual_edit("我们的蒙西技能", "我们的萌系技能", origin="user_edit", token=token,
                                 glossary_id=env.roco, glossary_ids=[env.roco],
                                 evidence_details={"project_id": project.project_id,
                                                   "contexts": [{"cue": "c9", "text": "我们的萌系技能"}]})
    refresh_finish_checklist(page)
    buttons = [b for b in page.finish_checklist_panel.findChildren(QPushButton) if b.text().startswith("改 ")]
    assert buttons and "洛克王国" in buttons[0].toolTip()
    item = next(it for it in load_from_project(project).station("terms").items)
    handle_checklist_action(page, "apply", item)
    assert project.cues[0].text == "这个萌系技能很强"
    row = store.load()["candidates"][0]
    assert row["status"] == "accepted" and row["accepted_glossary"] == env.roco
    mappings = [(m["from"], m["to"]) for m in legacy.load_learned_term_payload()["games"][env.roco]["mappings"]]
    assert ("蒙西", "萌系") in mappings


def test_saving_changes_writes_terms_and_binds_the_project(env):
    from twobyteasr.studio.studio_finish_flow import handle_save_to_plan, save_project_as_scheme
    project = _project("洛克王国 第1集", [env.roco])
    page = _page(env, project)
    rec = save_project_as_scheme(page, "洛克王国直播")
    project.studio_state.pop("series_binding")
    handle_save_to_plan(page, [{"kind": "term_entry", "checked": True,
                                "payload": {"from": "蒙西", "to": "萌系", "category": "技能名"}}])
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    mappings = [(m["from"], m["to"]) for m in legacy.load_learned_term_payload()["games"][env.roco]["mappings"]]
    assert ("蒙西", "萌系") in mappings


def test_new_terms_link_uses_the_harvest_count_and_opens_it(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    page = _page(env, _project("洛克王国 第1集", [env.roco]), harvest_cards=("a", "b"))
    refresh_finish_checklist(page)
    link = _button(page.finish_checklist_panel, "finishHarvestLink")
    assert link is not None and "2" in link.text()
    link.click()
    assert page.opened == [1]


# 2026-12-10: this used to assert the opposite (a recognition profile became a scheme when the panel first
# refreshed, the 12-09 plan's acceptance item 6). The home page's recognition profiles hold models, ASR and AI
# settings this panel never reads, so the copies showed up as empty schemes named 「Qwen api」 (user screenshot
# 12-10). 兔白 recipes carry styles and speakers and still move over.
def test_recognition_profiles_are_not_turned_into_schemes_but_bunny_recipes_are(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    _write_profiles(env, "Qwen api", "Mai")
    bunny = env.tmp / "2ByteASR" / "bunny" / "memory.json"
    bunny.parent.mkdir(parents=True)
    bunny.write_text(json.dumps({"entries": [{"kind": "recipe", "text": "原神", "data": {"speakers": ["派蒙"]}}]},
                                ensure_ascii=False), "utf-8")
    refresh_finish_checklist(_page(env, _project("洛克王国 第1集")))
    store = SeriesStore()
    assert [rec.name for rec in store.list()] == ["原神"]
    assert [member.name for member in store.find_by_name("原神").cast] == ["派蒙"]
    assert (env.tmp / "2ByteASR" / "profiles.json").is_file()


def test_picker_leaves_out_untouched_profile_copies_and_keeps_the_bound_one(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    store = SeriesStore()
    store.create("洛克王国直播", glossary_ids=[env.roco])
    qwen = _profile_copy(store, "Qwen api", "p0")
    mai = _profile_copy(store, "Mai", "p1")
    kept = _profile_copy(store, "本地 Paraformer", "p2")
    store.settle(kept.id, [{"kind": "cast_add", "payload": {"name": "阿七"}}])  # the user saved into this copy
    index = json.loads(store.index_path.read_text("utf-8"))
    index.update(last_selected_id="", migrated_from={"profiles_done": True, "bunny_recipes_done": True})
    store.index_path.write_text(json.dumps(index, ensure_ascii=False), "utf-8")
    _write_profiles(env, "Qwen api", "Mai", "本地 Paraformer", "Cohere 日语")

    unbound = _page(env, _project("洛克王国 第2集", named=False))
    refresh_finish_checklist(unbound)
    assert _picker_items(unbound.finish_checklist_panel) == ["洛克王国直播", "本地 Paraformer"]

    project = _project("洛克王国 第3集", named=False)
    project.studio_state["series_binding"] = {"series_id": mai.id, "series_name": "Mai"}
    bound = _page(env, project)
    refresh_finish_checklist(bound)
    # The bound copy is the folder card's own name; 「换」 offers the others.
    assert "Mai" in _texts(bound.finish_checklist_panel)
    assert _picker_items(bound.finish_checklist_panel) == ["洛克王国直播", "本地 Paraformer"]
    # Hidden, not deleted: the copy's file and its place in the index stay.
    assert store.get(qwen.id) is not None
    assert qwen.id in json.loads(store.index_path.read_text("utf-8"))["series_ids"]
    assert len(store.list()) == 4


def test_a_bound_profile_copy_does_not_count_the_default_style(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    store = SeriesStore()
    mai = _profile_copy(store, "Mai", "p1")
    project = _project("洛克王国 第3集", named=False)
    project.studio_state["series_binding"] = {"series_id": mai.id, "series_name": "Mai"}
    page = _page(env, project)
    refresh_finish_checklist(page)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # 2026-12-10: the folder card's pages replaced the stamps.
    tabs = {tab.property("folderTab"): tab for tab in page.finish_checklist_panel.findChildren(QPushButton, "folderTab")}
    assert [tabs[key].text() for key in ("terms", "cast", "style")] == ["术语 0", "人名 0", "样式"]
    tabs["style"].click()
    assert any(text.startswith("还没存字幕样式") for text in _texts(page.finish_checklist_panel))


def test_only_untouched_profile_copies_count_as_unused(tmp_path):
    from twobyteasr.projects.series_store import is_unused_profile_copy
    store = SeriesStore(tmp_path / "series")
    assert is_unused_profile_copy(_profile_copy(store, "Qwen api", "p0"))
    assert not is_unused_profile_copy(store.create("没有来源记录的方案"))
    settled = _profile_copy(store, "Mai", "p1")
    store.settle(settled.id, [{"kind": "glossary_link", "payload": {"glossary_id": "g1"}}])
    assert not is_unused_profile_copy(store.get(settled.id))
    switched = _profile_copy(store, "Cohere", "p2")
    switched.pipeline["enabled"] = True
    assert not is_unused_profile_copy(store.save(switched))
    ruled = _profile_copy(store, "SenseVoice", "p3")
    ruled.break_rules["zh"] = "每条不超过12字"
    assert not is_unused_profile_copy(store.save(ruled))


def test_the_default_style_alone_is_not_something_a_scheme_holds(tmp_path):
    store = SeriesStore(tmp_path / "series")
    copy = _profile_copy(store, "Qwen api", "p0")
    store.set_last_selected(copy.id)
    assert not series_has_assets(copy)
    assert last_useful_series(store) is None
    assert series_has_assets(store.create("实况", visual={"subtitle_style_preset": "game"}))


def test_applying_a_profile_copy_does_not_apply_the_default_style(tmp_path):
    store = SeriesStore(tmp_path / "series")
    copy = _profile_copy(store, "Qwen api", "p0")
    calls = []
    receipt = run_auto_pipeline(_project("一集", named=False), copy,
                                config=AutoPipelineConfig(run_glossary=False, run_speakers=False),
                                style_applier=lambda _project, visual: calls.append(visual) or {"found": True, "applied": 3})
    assert calls == []
    assert next(stage for stage in receipt.stages if stage.stage == "style").status == "skipped"


def test_no_text_promises_unwired_graduation():
    from twobyteasr.studio import auto_pipeline_ui, mission_strip_ui
    import inspect
    for module in (auto_pipeline_ui, mission_strip_ui):
        assert "连续 3 期" not in inspect.getsource(module)


def test_harvest_badge_count_updates_the_panel_link(env):
    from twobyteasr.glossary.glossary_harvest_ui import HarvestService
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    page = _page(env, _project("洛克王国 第1集", [env.roco]))
    refresh_finish_checklist(page)
    assert _button(page.finish_checklist_panel, "finishHarvestLink") is None
    # The 「本片术语」 badge repaints when its background read finishes; the panel follows it.
    HarvestService.paint_badge(SimpleNamespace(badge=None, page=page, result=SimpleNamespace(cards=("a", "b", "c"))))
    link = _button(page.finish_checklist_panel, "finishHarvestLink")
    assert link is not None and "3" in link.text()


def test_binding_and_glossary_switch_are_undoable_project_edits(env):
    from twobyteasr.studio.studio_finish_flow import save_project_as_scheme, toggle_project_glossary
    project = _project("洛克王国 第1集")
    page = _page(env, project)
    toggle_project_glossary(page, env.roco, True)
    assert project.glossary_ids == [env.roco] and page.undo_stack.canUndo()
    rec = save_project_as_scheme(page, "洛克王国直播")
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    page.undo_stack.undo()
    assert "series_binding" not in project.studio_state
    page.undo_stack.undo()
    assert project.glossary_ids == []


def test_save_card_names_glossaries_and_the_scheme_name_drops_the_extension(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist, scheme_name_hint
    project = _project("洛克王国 第1集.mp4", [env.roco])
    page = _page(env, project)
    refresh_finish_checklist(page)
    texts = _texts(page.finish_checklist_panel)
    assert "下次自动启用词库「洛克王国」" in texts
    assert not any("library:" in text for text in texts)
    assert scheme_name_hint(project) == "洛克王国 第1集"


def test_switching_projects_clears_the_last_status_and_receipt(env):
    from twobyteasr.studio.studio_finish_flow import (refresh_finish_checklist, run_scheme_now,
                                                      save_project_as_scheme)
    page = _page(env, _project("洛克王国 第1集", [env.roco]))
    save_project_as_scheme(page, "洛克王国直播")
    run_scheme_now(page)
    assert page.finish_checklist_panel.status_label.text()
    page.project = _project("洛克王国 第2集", named=False)
    refresh_finish_checklist(page)
    assert page.finish_checklist_panel.status_label.text() == ""
    assert "刚才套用了" not in _texts(page.finish_checklist_panel)
