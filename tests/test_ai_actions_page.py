"""Left AI page and AI 指令框 (2026-12-03, user approved 合并版 ③).

Both read ``ai_actions``; every action must reach the handler the old「AI 工具」menu used.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QTabWidget, QWidget

from twobyteasr.studio import ai_actions as catalog
from twobyteasr.studio.ai_actions import INOUT, PROJECT, SELECTED


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class _Signals(QObject):
    proofread = Signal()


class FakePage(QWidget):
    """The handful of Studio attributes the catalog touches; every call is recorded."""

    def __init__(self, *, selected=("c1", "c2"), points=(1000, 9000)):
        super().__init__()
        self.calls = []
        self.project = type("P", (), {"studio_state": {}})()
        self._selected = list(selected)
        self.selected_cue_id = self._selected[0] if self._selected else None
        self._points = points
        self._signals = _Signals()
        self.glossary_proofread_requested = self._signals.proofread
        self.glossary_proofread_requested.connect(lambda: self.calls.append(("proofread",)))
        self.ai_optimize_button = QPushButton(self)
        self.ai_optimize_button.clicked.connect(lambda: self.calls.append(("design_button",)))
        self.reasr_button = QPushButton(self)
        self.reasr_button.clicked.connect(lambda: self.calls.append(("reasr_button",)))

    def selected_cue_ids(self):
        return list(self._selected)

    def _open_ai_cleanup(self):
        self.calls.append(("cleanup", "project"))

    def run_sentence_refine(self, *, whole_project, retry_failed=False):
        self.calls.append(("refine", whole_project, retry_failed))

    def _open_translation_dialog(self, *, scope=None):
        self.calls.append(("translate_dialog", scope))

    def _smart_align_selected(self):
        self.calls.append(("smart_align_selected",))

    def cancel_sentence_refine(self):
        self.calls.append(("cancel_refine",))

    def _shortcut_key_text(self, command_id):
        return "Ctrl+/" if command_id == "ai_palette" else ""


@pytest.fixture
def patched(monkeypatch):
    """Replace the module-level handlers with recorders (same functions the old menu imported)."""
    log = []
    from twobyteasr.studio import (lively_marks, studio_lyrics_alignment, studio_reasr_batch, translation_actions,
                                   visual_context_ui)
    from twobyteasr.recognition import range_recognition
    from twobyteasr.media import vocal_enhancement
    monkeypatch.setattr(lively_marks, "run_lively_marks", lambda page, **kw: log.append(("lively", kw)))
    monkeypatch.setattr(translation_actions, "translate_selected", lambda page, **kw: log.append(("translate_selected",)))
    monkeypatch.setattr(studio_reasr_batch, "start", lambda page, ids=(), **kw: log.append(("reasr", list(ids), kw)))
    monkeypatch.setattr(studio_reasr_batch, "start_in_out", lambda page: log.append(("reasr_in_out",)))
    monkeypatch.setattr(studio_lyrics_alignment, "show", lambda page: log.append(("lyrics",)))
    monkeypatch.setattr(visual_context_ui, "open_visual_panel", lambda page, mode="ocr": log.append(("visual", mode)))
    monkeypatch.setattr(range_recognition, "requested_range", lambda project: getattr(project, "_points", None))
    monkeypatch.setattr(vocal_enhancement, "assets_present", lambda: True)
    return log


def _page(**kw):
    page = FakePage(**kw)
    page.project._points = page._points
    page._ai_recent_actions = []   # a fresh history; persistence has its own test
    return page


def test_catalog_groups_titles_and_unique_ids():
    ids = [action.id for action in catalog.ACTIONS]
    assert len(ids) == len(set(ids)) == 16
    assert catalog.search("续剪")[0].id == "story_drafts"
    groups = dict(catalog.grouped())
    # 2026-12-23: four groups; what makes a document instead of changing the subtitles is 其他.
    assert list(groups) == ["文字处理", "时间与识别", "画面与素材", "其他"]
    assert [a.title for a in groups["文字处理"]] == ["AI 校对", "AI 清理", "AI 断句", "AI 生动标记", "翻译…"]
    assert [a.title for a in groups["其他"]] == ["提炼到知识库…", "选片汇总表…"]
    assert [a.title for a in groups["时间与识别"]] == ["智能修轴", "重新识别", "对齐歌词…"]
    assert [a.title for a in groups["画面与素材"]][:3] == ["视频 OCR 扫字", "画面语境纠错", "按画面文字搜帧"]
    assert all(action.caption and len(action.caption) <= 30 for action in catalog.ACTIONS)


def test_search_matches_words_pinyin_and_aliases():
    assert catalog.search("修轴")[0].id == "smart_align"
    assert catalog.search("fanyi")[0].id == "translate"
    assert catalog.search("断句")[0].id == "refine"
    assert catalog.search("ocr")[0].id == "visual_ocr"
    assert catalog.search("没有这种功能zzz") == []
    assert len(catalog.search("")) == len(catalog.ACTIONS)


def test_availability_reasons_per_scope(app, patched):
    page = _page()
    by = catalog.BY_ID
    assert catalog.availability(page, by["proofread"], PROJECT) == ""
    assert catalog.availability(page, by["proofread"], SELECTED) == "对整个工程运行"
    assert catalog.availability(page, by["smart_align"], PROJECT) == "先选中要修轴的字幕"
    assert catalog.availability(page, by["lyrics"], INOUT) == ""            # 8 s range
    page.project._points = (0, 60_000)
    assert catalog.availability(page, by["lyrics"], INOUT) == "入点到出点要在 30 秒以内"
    page.project._points = None
    assert catalog.availability(page, by["reasr"], INOUT) == "需要先设入点和出点"
    empty = _page(selected=())
    assert catalog.availability(empty, by["cleanup"], SELECTED) == "先在字幕列表里选中字幕"
    assert catalog.availability(empty, by["design"], PROJECT) == "先点选一条字幕"
    empty.project = None
    assert catalog.availability(empty, by["proofread"], PROJECT) == "请先打开字幕工程"


def test_every_action_reaches_the_old_menu_handler(app, patched, monkeypatch):
    from twobyteasr.studio import studio_find_replace
    opened = []

    class Dialog:
        def __init__(self, parent, page):
            from PySide6.QtWidgets import QComboBox
            self.ai_scope = QComboBox()
            for value in ("current", "selected", "all"):
                self.ai_scope.addItem(value, value)
            self.ai_scope.setCurrentIndex(2)

        def exec(self):
            opened.append(self.ai_scope.currentData())
    monkeypatch.setattr(studio_find_replace, "AiCleanupDialog", Dialog)
    page = _page()
    expected = {
        ("proofread", PROJECT): [("proofread",)],
        ("cleanup", PROJECT): [("cleanup", "project")],
        ("refine", PROJECT): [("refine", True, False)],
        ("refine", SELECTED): [("refine", False, False)],
        ("translate", PROJECT): [("translate_dialog", "all")],
        ("smart_align", SELECTED): [("smart_align_selected",)],
        ("design", SELECTED): [("design_button",)],
    }
    for (action_id, scope), calls in expected.items():
        page.calls.clear()
        assert catalog.run_action(page, catalog.BY_ID[action_id], scope)
        assert page.calls == calls, action_id
    catalog.run_action(page, catalog.BY_ID["cleanup"], SELECTED)
    assert opened == ["selected"]
    for action_id, scope in (("lively", PROJECT), ("lively", SELECTED), ("translate", SELECTED), ("reasr", SELECTED),
                             ("reasr", INOUT), ("lyrics", INOUT), ("visual_ocr", PROJECT), ("visual_nex", SELECTED),
                             ("visual_search", INOUT)):
        assert catalog.run_action(page, catalog.BY_ID[action_id], scope), (action_id, scope)
    assert patched == [("lively", {"selected": False}), ("lively", {"selected": True}), ("translate_selected",),
                       ("reasr", ["c1", "c2"], {}), ("reasr_in_out",), ("lyrics",), ("visual", "ocr"),
                       ("visual", "nex"), ("visual", "search")]
    # Unavailable actions never call their handler.
    page.calls.clear()
    assert not catalog.run_action(page, catalog.BY_ID["proofread"], SELECTED) and page.calls == []
    assert [a.id for a in catalog.recent_actions(page)] == ["visual_search", "visual_nex", "visual_ocr"]


def test_reasr_variants_keep_the_rare_options(app, patched):
    page = _page()
    variants = catalog.BY_ID["reasr"].variants(page)
    titles = [variant.title for variant in variants]
    assert titles[:3] == ["只重新识别当前这一条", "增强人声后重新识别", "自动选择音频后重新识别"]
    variants[1].run()
    variants[0].run()
    assert patched[-1] == ("reasr", ["c1", "c2"], {"voice_mode": "prefer"})
    assert page.calls[-1] == ("reasr_button",)


def test_left_page_scope_rows_and_click(app, patched):
    from twobyteasr.studio.ai_actions_page import AiActionsPage
    page = _page()
    panel = AiActionsPage(page)
    panel.resize(320, 700)
    panel.show()
    QTest.qWait(10)
    assert panel.scope() == SELECTED                      # two selected → starts on 选中
    assert panel.scope_combo.itemText(1) == "选中 2 条"
    assert set(panel.rows) == set(catalog.BY_ID)
    assert not panel.rows["proofread"].isEnabled()
    assert panel.rows["proofread"].caption.text() == "对整个工程运行"
    assert panel.rows["smart_align"].isEnabled()
    panel.set_scope(PROJECT)
    assert panel.rows["proofread"].isEnabled() and not panel.rows["smart_align"].isEnabled()
    row = panel.rows["proofread"]
    QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=row.rect().center())
    assert page.calls[-1] == ("proofread",)
    panel.set_scope(INOUT)
    assert panel.rows["lyrics"].isEnabled() and not panel.rows["cleanup"].isEnabled()
    # The selection count changes: the scope button is renamed in place, not rebuilt.
    button = panel.scope_segments.buttons[1]
    page._selected = ["c1", "c2", "c3"]
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert panel.scope_segments.buttons[1] is button and button.text() == "选中 3 条"
    assert panel.scope() == SELECTED
    panel.close()


def test_palette_keyboard_search_scope_run_and_escape(app, patched):
    from twobyteasr.studio.ai_palette_ui import AiCommandPalette
    page = _page()
    page.resize(1200, 800)
    palette = AiCommandPalette(page, SELECTED)
    palette.open_over()
    assert palette.query.placeholderText() == "想让 AI 做什么？例如：断句、翻译、修轴"
    assert palette.scope_chip.text() == "范围：选中 2 条" and palette.keycap.text() == "Ctrl+/"
    assert palette.current_action().id == "cleanup"       # 校对 is project-only: skipped
    QTest.keyClick(palette.query, Qt.Key.Key_Tab)
    assert palette.scope() == INOUT and palette.current_action().id == "reasr"
    QTest.keyClick(palette.query, Qt.Key.Key_Backtab)
    QTest.keyClick(palette.query, Qt.Key.Key_Backtab)
    assert palette.scope() == PROJECT and palette.current_action().id == "proofread"
    QTest.keyClick(palette.query, Qt.Key.Key_Down)
    assert palette.current_action().id == "cleanup"
    QTest.keyClick(palette.query, Qt.Key.Key_Up)
    QTest.keyClick(palette.query, Qt.Key.Key_Up)
    assert palette.current_action().id == "design"          # wraps to the last row
    palette.cycle_scope(1)                                 # back to 选中
    palette.query.setText("修轴")   # QTest.keyClicks crashes offscreen on CJK text
    assert palette.current_action().id == "smart_align"
    QTest.keyClick(palette.query, Qt.Key.Key_Return)
    assert not palette.isVisible()
    QTest.qWait(20)
    assert page.calls[-1] == ("smart_align_selected",)
    again = AiCommandPalette(page)
    again.open_over()
    assert [row.action.id for row in again.rows][:1] == ["smart_align"]   # 最近使用 first
    QTest.keyClick(again.query, Qt.Key.Key_Escape)
    assert not again.isVisible()


def test_palette_shortcut_is_registered_and_free():
    from twobyteasr.studio import shortcut_registry
    from twobyteasr.studio.quick_command_palette import TOOL_KEYS
    action = shortcut_registry.BY_ID["ai_palette"]
    assert action.default == "Ctrl+/" and action.scope == "studio" and action.category == "工作台"
    assert "ai_palette" in TOOL_KEYS
    values = shortcut_registry.platform_defaults()
    assert values["quick_palette"] == "Ctrl+Space" and values["ai_palette"] == "Ctrl+/"
    clashing = [c for c in shortcut_registry.conflicts(values) if "ai_palette" in str(c)]
    assert clashing == []


def test_palette_recent_survives_a_new_window_and_columns_take_arrows(app, patched):
    from twobyteasr.studio.ai_palette_ui import AiCommandPalette
    first = _page()
    catalog.run_action(first, catalog.BY_ID["proofread"], PROJECT)
    catalog.run_action(first, catalog.BY_ID["smart_align"], SELECTED)
    later = FakePage()                 # a new window: no history of its own yet
    later.project._points = later._points
    assert [a.id for a in catalog.recent_actions(later)] == ["smart_align", "proofread"]
    later.resize(1200, 800)
    palette = AiCommandPalette(later, SELECTED)
    palette.open_over()
    # 最近使用 rows show their description; the three group columns are compact.
    recent = [row for row in palette.rows if row.column < 0]
    assert [row.action.id for row in recent] == ["smart_align", "proofread"]
    assert {row.column for row in palette.rows} == {-1, 0, 1, 2}
    assert all(row.caption.isHidden() for row in palette.rows if row.column >= 0)
    assert palette.current_action().id == "smart_align" and recent[0].hint.isVisible()
    QTest.keyClick(palette.query, Qt.Key.Key_Right)   # into 文字; 校对 is project-only
    assert palette.current_action().id == "cleanup" and not recent[0].hint.isVisible()
    QTest.keyClick(palette.query, Qt.Key.Key_Right)   # 时间与识别, same row
    assert palette.current_action().id == "reasr" and palette.rows[palette.current].column == 1
    QTest.keyClick(palette.query, Qt.Key.Key_Left)
    assert palette.current_action().id == "cleanup"
    # Typing gives one plain list again; ← → then move the text cursor.
    palette.query.setText("修轴")
    assert {row.column for row in palette.rows} == {-1}
    QTest.keyClick(palette.query, Qt.Key.Key_Left)
    assert palette.query.cursorPosition() == 1
    QTest.keyClick(palette.query, Qt.Key.Key_Escape)


def test_left_page_is_compact_groups_with_every_action_and_its_whole_sentence(app, patched):
    """2026-12-23 (user: big white plates with empty space): four groups of short rows; nothing is lost or cut off."""
    from twobyteasr.studio.ai_actions_page import ROW, AiActionsPage
    page = _page()
    panel = AiActionsPage(page)
    panel.resize(520, 260)                                   # a low window
    panel.show()
    QTest.qWait(10)
    panel.set_scope(PROJECT)
    assert set(catalog.SHORT) == set(catalog.BY_ID) and all(len(words) <= 10 for words in catalog.SHORT.values())
    assert list(panel.group_cards) == list(catalog.GROUPS)
    for action in catalog.ACTIONS:
        row = panel.rows[action.id]
        assert panel.group_cards[action.group].isAncestorOf(row) and row.height() == ROW
        assert row.title.text() == action.title and action.caption in row.toolTip(), action.id
        # The words under the pointer must not hide the row's tooltip with their own shorter one.
        assert row.title.toolTip() == row.caption.toolTip() == ""
        # Every action can be scrolled fully into view above the status line at the bottom.
        panel.scroll.ensureWidgetVisible(row, 0, 4)
        top = row.mapTo(panel, row.rect().topLeft()).y()
        assert panel.scroll.y() <= top and top + row.height() <= panel.scroll.geometry().bottom() + 1, action.id
        assert not panel.status_area.isVisible() or panel.scroll.geometry().bottom() < panel.status_area.y()
    # Two columns where every name and its words fit whole, one in a narrow list; the same rows either way.
    assert panel.columns == 2
    assert not [row for row in panel.rows.values() if row.needed_width() > row.width()]
    wide = panel.scroll.widget().sizeHint().height()
    panel.resize(275, 260)
    QTest.qWait(10)
    assert panel.columns == 1 and panel.scroll.widget().sizeHint().height() > wide
    assert panel.scroll.widget().width() <= panel.scroll.viewport().width()
    # A click presses and runs; the row of a job that is running says so.
    page._refine_worker = type("W", (), {"isRunning": lambda self: True})()
    panel.refresh()
    row = panel.rows["refine"]
    assert row.property("busy") and row.caption.text() == "正在断句…" and not row.isEnabled()
    page._refine_worker = None
    panel.refresh()
    assert not row.property("busy") and row.isEnabled() and row.caption.text() == catalog.SHORT["refine"]
    QTest.mousePress(row, Qt.MouseButton.LeftButton, pos=row.rect().center())
    assert row.property("pressed")
    QTest.mouseRelease(row, Qt.MouseButton.LeftButton, pos=row.rect().center())
    assert not row.property("pressed") and page.calls[-1] == ("refine", True, False)
    panel.close()


def test_every_word_of_the_page_has_english_and_japanese():
    from twobyteasr import i18n
    from twobyteasr.studio.ai_actions_page import GROUP_TONES
    words = {*catalog.GROUPS, *catalog.SHORT.values(), *(hint for _tone, _role, hint in GROUP_TONES.values()),
             *(text for action in catalog.ACTIONS for text in (action.title, action.caption, action.unsupported) if text)}
    for language in ("en", "ja"):
        table = i18n.language_table(language)
        assert not sorted(word for word in words if not table.get(word)), language
