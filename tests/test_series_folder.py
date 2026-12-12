"""系列档案夹（2026-12-10 用户选的草稿 2）：收割窗口、方案卡四页、建方案卡、「新一集」提醒。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

import subtitle_core as legacy
from twobyteasr.glossary.ai_term_distiller import local_harvest
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
from twobyteasr.projects.series_store import SeriesStore
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path))
    (tmp_path / "2ByteASR").mkdir()
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "2ByteASR" / "learned_game_terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    roco = legacy.create_learned_content("洛克王国", create_new=True)
    legacy.add_learned_mapping(roco, "迪摩", "迪莫", category="角色名", origin="手动")
    return SimpleNamespace(tmp=tmp_path, roco=roco)


def _project(name, glossary_ids=(), *, folder="D:/直播录像/洛克王国"):
    speakers = [StudioSpeaker(id="S00", name="小K", color="#4f8557"), StudioSpeaker(id="S01", name="阿七", color="#e0809f")]
    texts = ("这里是那维莱特第一段", "那维莱特又来了", "迪摩出场了")
    cues = [StudioCue(id=f"c{i}", start_ms=60_000 + i * 1500, end_ms=60_000 + i * 1500 + 1000, speaker_id=f"S0{i % 2}",
                      text=text, style_id="game") for i, text in enumerate(texts)]
    return SubtitleProject(media=StudioMedia(path=f"{folder}/{name}.mp4", display_name=name), speakers=speakers,
                           cues=cues, glossary_ids=list(glossary_ids))


class SyncHarvest:
    """``HarvestService`` with the evidence writes run at once (the real one queues them)."""

    allow_ai = False
    panel = None

    def __init__(self, page, store):
        self.page, self.store, self.messages, self.written_listeners = page, store, [], []
        self.result = SimpleNamespace(cards=())

    def set_ai(self, _enabled):
        pass

    def submit(self, action, *args):
        message = action(self.store, self.page.project.project_id, *args)
        self.messages.append(message)
        self.read()
        for listener in tuple(self.written_listeners):
            listener(message)
        return True

    def read(self):
        self.result = local_harvest(self.store.load()["candidates"], self.page.project.project_id)
        return self.result

    def open_panel(self, focus=None):
        self.opened = focus


def _page(env, project, *, panel=True):
    from twobyteasr.studio.mission_strip_ui import FinishChecklistPanel
    from twobyteasr.studio.studio_finish_flow import install_studio_finish_wiring
    tabs = QTabWidget()
    tabs.addTab(QWidget(), "字幕列表")
    page = SimpleNamespace(project=project, source_tabs=tabs, undo_stack=QUndoStack(), _changed=lambda: None,
                           _speaker_structure_changed=lambda: None,
                           _learning_store=GlossaryLearningStore(env.tmp / "learning.json"),
                           selected=[], seeks=[])
    page.select_cue = page.selected.append
    page._seek = page.seeks.append
    page._term_harvest = SyncHarvest(page, page._learning_store)
    if panel:
        page.finish_checklist_panel = FinishChecklistPanel(tabs)
        tabs.addTab(page.finish_checklist_panel, "专名与方案")
        install_studio_finish_wiring(page)
    return page


def _learn(page, before, after, glossary_id="", cue="c1", times=2):
    for index in range(times):
        page._learning_store.record_manual_edit(
            before, after, origin="user_edit", token=f"{before}-{index}", glossary_id=glossary_id,
            glossary_ids=[glossary_id] if glossary_id else [],
            evidence_details={"project_id": page.project.project_id, "contexts": [{"cue": cue, "text": after}]})
    return page._term_harvest.read()


def _flush():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _texts(widget):
    _flush()
    return [label.text() for label in widget.findChildren(QLabel)] + [b.text() for b in widget.findChildren(QPushButton)]


def _button(widget, name, text=None):
    _flush()
    found = [b for b in widget.findChildren(QPushButton, name) if text is None or text in b.text()]
    return found[0] if found else None


def _mappings(gid):
    entry = legacy.load_learned_term_payload()["games"].get(gid) or {}
    return [(row["from"], row["to"]) for row in entry.get("mappings", ())]


def _bind_new_scheme(env, page, name="洛克王国直播"):
    from twobyteasr.studio.series_folder_flow import create_scheme
    return create_scheme(page, {"name": name, "glossary": "new", "use_glossary": True, "cast": True, "style": True,
                                "prompt": True})


def _window(page):
    from twobyteasr.studio.term_harvest_window import TermHarvestWindow
    window = TermHarvestWindow(page._term_harvest)
    window.render(page._term_harvest.result, dict(legacy_catalog()))
    return window


def legacy_catalog():
    return {row["id"]: row["name"] for row in legacy.glossary_catalog()}


# ------------------------------------------------------------------ the harvest window
def test_window_accepts_into_the_schemes_own_library_by_default(env):
    page = _page(env, _project("洛克王国 第7集", [env.roco]))
    rec = _bind_new_scheme(env, page)
    own = rec.glossary_ids[0]
    assert legacy.glossary_display_name(own) == "洛克王国直播 · 专名" and rec.glossary_ids[1:] == [env.roco]
    _learn(page, "这里是那维来特第一段", "这里是那维莱特第一段", glossary_id=env.roco)
    window = _window(page)
    assert window.shell.chip.text() == "收进 · 洛克王国直播"
    assert window.findChild(QWidget, "roundedDialogRoot") is not None
    card = window.current
    radios = dict(window.destination_buttons)
    assert list(radios) == [own, env.roco] and radios[own].isChecked()
    assert "方案的术语库" in _texts(window)
    # The episode's sentence with its time code; a click jumps there.
    stamp = next(label for label in window.findChildren(QLabel, "harvestTime"))
    assert stamp.text() == "01:01"
    cue, row = window.context_rows[0]
    row.on_click()
    assert page.selected == [cue] and page.seeks == [61.5]
    window.accept_button.click()
    assert "已收进「洛克王国直播 · 专名」1 个" in page._term_harvest.messages[-1]
    assert ("那维来特", "那维莱特") in _mappings(own) and ("那维来特", "那维莱特") not in _mappings(env.roco)
    assert not page._term_harvest.result.cards and card.term == "那维莱特"
    window.close()


def test_window_makes_a_library_when_there_is_none(env):
    from twobyteasr.studio import series_folder_flow as flow
    project = _project("原神 第3集")
    page = _page(env, project)
    _learn(page, "这里是那维来特第一段", "这里是那维莱特第一段")
    choices = flow.harvest_destinations(page, page._term_harvest.result.cards[0])
    assert [row["kind"] for row in choices] == ["new"] and choices[0]["name"] == "原神 · 专名"
    window = _window(page)
    assert window.shell.chip.text() == "收进 · 原神 · 专名"
    window.accept_button.click()
    gid = project.glossary_ids[0]
    assert legacy.glossary_display_name(gid) == "原神 · 专名"
    assert ("那维来特", "那维莱特") in _mappings(gid)
    page.undo_stack.undo()  # adding the new library to the episode is an ordinary undo step
    assert project.glossary_ids == []
    window.close()


def test_window_skips_checked_and_accepts_typed_words(env):
    page = _page(env, _project("洛克王国 第7集", [env.roco]))
    _learn(page, "这里是那维来特第一段", "这里是那维莱特第一段", glossary_id=env.roco)
    _learn(page, "芙宁哪登场", "芙宁娜登场", glossary_id=env.roco, cue="c2")
    window = _window(page)
    assert len(window.rows) == 2
    furina = next(row for row in window.rows if row.card.term == "芙宁娜")
    for row in window.rows:
        row.check.setChecked(row is furina)
    assert window.accept_button.text() == "✓ 收下 1 个"
    window.skip_button.click()
    assert "已从本片略过 1 个" in page._term_harvest.messages[-1]
    window.render(page._term_harvest.result, legacy_catalog())
    assert [row.card.term for row in window.rows] == ["那维莱特"]
    # Type over both spellings and pick a category; that is what is accepted.
    window.select_card(window.rows[0].card)
    _flush()  # the detail pane's earlier fields are deleted later; find the current ones
    alias = window.findChild(QLineEdit, "harvestAliasEdit")
    term = window.findChild(QLineEdit, "harvestTermEdit")
    alias.setText("纳维来特")
    alias.textEdited.emit("纳维来特")
    term.setText("那维莱特大人")
    term.textEdited.emit("那维莱特大人")
    window.category_buttons["角色名"].click()
    window.rows[0].check.setChecked(True)
    window.accept_button.click()
    assert ("纳维来特", "那维莱特大人") in _mappings(env.roco)
    accepted = next(row for row in page._learning_store.load()["candidates"] if row["status"] == "accepted")
    assert accepted["accepted_category"] == "角色名"
    window.close()


def test_empty_window_shows_the_bunny_and_what_will_appear(env):
    page = _page(env, _project("洛克王国 第7集", [env.roco]))
    window = _window(page)
    assert window.pages.currentIndex() == 1
    texts = _texts(window)
    assert "会出现" in texts and "不会出现" in texts and "先用术语库检查本片" in texts
    assert "把认错的名字改对试试" in window.bubble.text() and "洛克王国" in window.bubble.text()
    assert window.accept_button.isHidden() and not window.findChild(QLabel, "harvestBunny").pixmap().isNull()
    window.close()


# ------------------------------------------------------------------ the folder card
def test_bound_scheme_card_has_four_pages_and_accepts_new_words(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    page = _page(env, _project("洛克王国 第7集", [env.roco]))
    rec = _bind_new_scheme(env, page)
    _learn(page, "这里是那维来特第一段", "这里是那维莱特第一段", glossary_id=env.roco)
    refresh_finish_checklist(page)
    panel = page.finish_checklist_panel
    _flush()
    tabs = {tab.property("folderTab"): tab for tab in panel.findChildren(QPushButton, "folderTab")}
    assert [tabs[key].text() for key in ("new", "terms", "cast", "style")] == ["本片新词 1", "术语 0", "人名 2", "样式"]
    assert "系列方案 · 第 7 集" in _texts(panel) and rec.name in _texts(panel)
    assert _button(panel, "finishHarvestLink") is None  # the 本片新词 page replaces the link
    texts = _texts(panel)
    assert "▤ 收进本方案的术语库「洛克王国直播 · 专名」" in texts and "✓ 全部收下 1 个" in texts
    _button(panel, "folderMore").click()
    assert page._term_harvest.opened is None
    _button(panel, "folderAccept").click()
    assert ("那维来特", "那维莱特") in _mappings(rec.glossary_ids[0])
    _flush()
    tabs = {tab.property("folderTab"): tab for tab in panel.findChildren(QPushButton, "folderTab")}
    assert tabs["new"].text() == "本片新词 0" and tabs["terms"].text() == "术语 1"
    tabs["cast"].click()
    assert {"小K", "阿七"} <= set(_texts(panel))
    _flush()
    {tab.property("folderTab"): tab for tab in panel.findChildren(QPushButton, "folderTab")}["style"].click()
    assert any(text.startswith("字幕样式「") for text in _texts(panel))


def test_term_page_adds_deletes_and_undoes_one_word(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    page = _page(env, _project("洛克王国 第7集", [env.roco]))
    rec = _bind_new_scheme(env, page)
    own = rec.glossary_ids[0]
    panel = page.finish_checklist_panel
    panel._folder_tab = "terms"
    refresh_finish_checklist(page)
    _flush()
    panel.findChild(QLineEdit, "finishTermAddWrong").setText("冰双新星")
    panel.findChild(QLineEdit, "finishTermAddRight").setText("冰霜新星")
    _button(panel, "finishTermAdd").click()
    assert ("冰双新星", "冰霜新星") in _mappings(own)
    assert panel.status_label.text() == "已把「冰双新星 → 冰霜新星」加进「洛克王国直播 · 专名」。"
    texts = _texts(panel)
    assert "冰霜新星" in texts and "本片新收" in texts and "冰双新星" in texts
    _button(panel, "finishTermDelete").click()
    assert ("冰双新星", "冰霜新星") not in _mappings(own)
    assert "冰霜新星" not in _texts(panel)
    _button(panel, "finishTermUndo").click()
    assert ("冰双新星", "冰霜新星") in _mappings(own) and panel.status_label.text() == "已放回「冰霜新星」。"
    _flush()
    search = panel.findChild(QLineEdit, "finishTermSearch")
    search.setText("没有这个词")
    assert "没有找到。" in _texts(panel)


def test_auto_switch_and_apply_now_live_in_the_folder_footer(env):
    page = _page(env, _project("洛克王国 第7集", [env.roco]))
    rec = _bind_new_scheme(env, page)
    panel = page.finish_checklist_panel
    _flush()
    panel._auto_switch.setChecked(True)
    assert SeriesStore().get(rec.id).pipeline["enabled"] is True
    assert _button(panel, "finishCardTint", "现在套用到本片") is not None


# ------------------------------------------------------------------ no scheme yet
def test_create_card_builds_the_scheme_with_its_own_library(env):
    from twobyteasr.app.application_settings import series_episode_prompt_enabled
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    project = _project("洛克王国 第7集", [env.roco])
    page = _page(env, project)
    refresh_finish_checklist(page)
    panel = page.finish_checklist_panel
    texts = _texts(panel)
    assert "给这个系列建一份方案" in texts and "首页「识别方案」管识别模型，不在这里" in texts
    name = panel.findChild(QLineEdit, "finishNewSchemeName")
    assert name.text() == "洛克王国"
    combo = panel.findChild(QComboBox, "finishNewSchemeGlossary")
    assert combo.itemText(0) == "新建「洛克王国 · 专名」" and combo.findData(env.roco) > 0
    name.setText("洛克王国直播")
    assert combo.itemText(0) == "新建「洛克王国直播 · 专名」"
    checks = [box for box in panel.findChildren(QCheckBox, "folderFormCheck")]
    checks[-1].setChecked(False)  # 提醒
    _button(panel, "finishSaveAsScheme").click()
    rec = SeriesStore().find_by_name("洛克王国直播")
    assert legacy.glossary_display_name(rec.glossary_ids[0]) == "洛克王国直播 · 专名"
    assert rec.glossary_ids[1:] == [env.roco] and [m.name for m in rec.cast] == ["小K", "阿七"]
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    assert project.glossary_ids == [env.roco, rec.glossary_ids[0]]
    assert series_episode_prompt_enabled() is False
    assert any(p.get("kind") == "episode_bound" for p in rec.provenance)
    assert "系列方案 · 第 7 集" in _texts(panel)


def test_existing_scheme_chip_binds_and_applies(env):
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    first = _page(env, _project("洛克王国 第6集", [env.roco]))
    rec = _bind_new_scheme(env, first)
    project = _project("洛克王国 第7集")
    project.speakers[0].name, project.speakers[1].name = "S00", "S01"
    page = _page(env, project)
    refresh_finish_checklist(page)
    chip = _button(page.finish_checklist_panel, "finishSchemeChip")
    assert chip.text() == "洛克王国直播 · 上次用" and chip.property("seriesId") == rec.id
    chip.click()
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    assert set(rec.glossary_ids) <= set(project.glossary_ids)
    assert [sp.name for sp in project.speakers] == ["小K", "阿七"]


# ------------------------------------------------------------------ 「这像是『X』的新一集」
def test_episode_guess_reads_folder_name_and_title():
    from twobyteasr.projects.series_guess import episode_number, guess_series, series_title
    assert [episode_number(t) for t in ("洛克王国 第7集.mp4", "EP07 实况", "洛克王国#12", "洛克王国（3）", "S01E03 hello")] \
        == [7, 7, 12, 3, 3]
    assert episode_number("洛克王国直播 1208") is None
    assert series_title("洛克王国 第7集.mp4") == "洛克王国" and series_title("原神 - 05") == "原神"
    rec = SimpleNamespace(id="s1", name="洛克王国直播", last_used_at="2026-12-09",
                          provenance=[{"kind": "episode_bound", "episode": "洛克王国 第6集", "folder": "d:/录像/洛克王国"}])
    other = SimpleNamespace(id="s2", name="原神周报", last_used_at="2026-12-10", provenance=[])
    assert guess_series("第7集", "D:/录像/洛克王国/第7集.mp4", [rec, other]).reason == "folder"
    assert guess_series("洛克王国直播 第8集", "E:/别处/a.mp4", [rec, other]).series_id == "s1"
    assert guess_series("洛克王国 第8集", "E:/别处/a.mp4", [rec, other]).reason == "title"
    assert guess_series("我的世界生存", "E:/别处/b.mp4", [rec, other]) is None


def test_episode_prompt_offers_applies_declines_and_follows_the_setting(env):
    from twobyteasr.app.application_settings import save_series_episode_prompt, series_episode_prompt_enabled
    from twobyteasr.studio import series_folder_flow as flow
    first = _page(env, _project("洛克王国 第6集", [env.roco]))
    rec = _bind_new_scheme(env, first)

    def opened(name):
        project = _project(name)
        page = _page(env, project, panel=False)
        host = QWidget()
        layout = QVBoxLayout(host)
        page.cue_filter_track = QWidget()
        layout.addWidget(page.cue_filter_track)
        page._host = host
        return page, project

    assert series_episode_prompt_enabled() is True
    page, project = opened("洛克王国 第7集")
    guess = flow.check_episode_prompt(page)
    bar = page.series_episode_prompt
    assert guess.series_id == rec.id and bar.title.text() == "这像是「洛克王国直播」的新一集"
    assert not bar.isHidden() and page._host.layout().indexOf(bar) == 0
    assert bar.detail.text() == "要套用它的术语库、人名和字幕样式吗？"
    bar.apply_button.click()
    assert project.studio_state["series_binding"]["series_id"] == rec.id and bar.isHidden()
    assert env.roco in project.glossary_ids

    page, project = opened("洛克王国 第8集")
    flow.check_episode_prompt(page)
    page.series_episode_prompt.no_button.click()
    assert project.studio_state["series_prompt_declined"] == rec.id and "series_binding" not in project.studio_state
    assert flow.check_episode_prompt(page) is None

    save_series_episode_prompt(False)
    page, _project9 = opened("洛克王国 第9集")
    assert flow.check_episode_prompt(page) is None and getattr(page, "series_episode_prompt", None) is None
    save_series_episode_prompt(True)
    assert flow.check_episode_prompt(page).series_id == rec.id


# ------------------------------------------------------------------ 12-10 review fixes
def test_building_a_scheme_here_closes_the_new_episode_prompt(env):
    """「建好并用在本片」 left 「这像是『X』的新一集」 up; its 套用 would then bind the other scheme."""
    from twobyteasr.studio.studio_finish_flow import refresh_finish_checklist
    _bind_new_scheme(env, _page(env, _project("洛克王国 第6集", [env.roco])))
    project = _project("洛克王国 第7集")
    page = _page(env, project)
    host = QWidget()
    QVBoxLayout(host).addWidget(QWidget())
    page.cue_filter_track = host.layout().itemAt(0).widget()
    refresh_finish_checklist(page)          # opening the project asks about the series
    assert not page.series_episode_prompt.isHidden()
    rec = _bind_new_scheme(env, page, name="洛克王国二周目")
    assert project.studio_state["series_binding"]["series_id"] == rec.id
    assert page.series_episode_prompt.isHidden()


def test_first_episode_without_a_number_is_episode_one(env):
    """The episode is stored as titled (「直播回放.mp4」); the card compared it with the title minus .mp4."""
    from twobyteasr.projects.series_guess import episode_label
    from twobyteasr.studio import series_folder_flow as flow
    project = _project("直播回放.mp4", [env.roco])
    page = _page(env, project, panel=False)
    rec = _bind_new_scheme(env, page)
    assert [row["episode"] for row in SeriesStore().get(rec.id).provenance if row.get("kind") == "episode_bound"] \
        == ["直播回放.mp4"]
    assert flow.scheme_view(page, SeriesStore().get(rec.id))["episode"] == 1
    seen = SimpleNamespace(provenance=[{"kind": "episode_bound", "episode": "直播回放.mp4"},
                                       {"kind": "episode_settle", "episode": "直播回放"}])
    assert episode_label(seen, "直播回放") == 1 and episode_label(seen, "直播回放 下半场") == 2


def test_term_page_offers_a_new_library_when_the_schemes_own_was_deleted(env):
    from twobyteasr.studio.mission_strip_ui import FinishChecklistPanel
    from twobyteasr.studio.series_folder_card import SchemeFolderCard
    panel = FinishChecklistPanel()
    panel._folder_tab = "terms"
    view = {"id": "s1", "name": "洛克王国直播", "episode": 1, "own": ("gone-library", "gone-library"),
            "own_missing": True, "shared": [], "cast": [], "new_library": "洛克王国直播 · 专名"}
    panel._folder_view = view
    card = SchemeFolderCard(panel, view)
    assert _button(card, "finishCreateLibrary") is not None
    assert card.findChild(QLineEdit, "finishTermSearch").placeholderText() == "找词"
    assert any("这个方案还没有自己的术语库" in text for text in _texts(card))
    card.deleteLater()
    panel.close()


def test_accepting_on_the_card_reports_a_library_that_could_not_be_made(env, monkeypatch):
    from twobyteasr.glossary import scheme_glossary
    project = _project("原神 第3集")
    page = _page(env, project)
    cards = _learn(page, "这里是那维来特第一段", "这里是那维莱特第一段").cards

    def refuse(_name):
        raise ValueError("词库名已被占用")
    monkeypatch.setattr(scheme_glossary, "create_library", refuse)
    page.finish_checklist_panel.harvest_accept_requested.emit(tuple(cards))
    assert page.finish_checklist_panel.status_label.text() == "没收下：词库名已被占用"
    assert project.glossary_ids == [] and page._term_harvest.messages == []
