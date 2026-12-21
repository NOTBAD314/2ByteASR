"""Web AI glossary answers keep their categories on import (2026-11-30)."""
from twobyteasr.glossary.ai_term_text import (
    FIXED_CATEGORIES, build_web_ai_prompt, looks_like_ai_answer, map_category, parse_ai_term_text,
)
from twobyteasr.glossary.main_ui_glossary import preview_term_import

GPT_STYLE = """以下是《测试星海》常见专有名词整理，供字幕纠错参考：

# 《测试星海》术语表

## 角色
- **艾琳娜**（主角，又名：小艾）：旅行者
- 洛克 / 洛克队长 —— 舰队指挥官
- 米娅（常见误听：米亚、蜜雅）

## 首领与敌人
1. 深渊吞噬者：第一章 Boss
2. 霜牙狼王

### 区域
- 晨光港
- 灰烬荒原：危险地带，注意补给。

## 星灵契约
- 契约之心

注意：以上名称来自官方网站与 Wiki，如有更新请以游戏内为准。
来源：https://example.com/wiki
"""

GEMINI_STYLE = """好的，这是为您整理的表格：

| 标准词 | 分类 | 常见误听或错写 |
|---|---|---|
| 艾琳娜 | NPC | 爱琳娜、艾林娜 |
| 星核引擎 | 系统 | 星和引擎 |
| 苍蓝之刃 | 武器 | |
| 雾隐会 | 组织 | 物隐会 |

希望这些对您有帮助！
"""

PROMPT_TSV = "标准词\t分类\t常见误听或错写\n艾琳娜\t角色\t爱琳娜|艾林娜\n晨光港\t地点\t\n"


def _canon(records):
    return {row['to']: row for row in records if row['from'] == row['to']}


def test_gpt_headings_and_bullets_keep_categories_and_drop_prose():
    assert looks_like_ai_answer(GPT_STYLE)
    records = parse_ai_term_text(GPT_STYLE)
    canon = _canon(records)
    assert canon['艾琳娜']['category'] == '角色'
    assert canon['洛克']['category'] == '角色'
    assert canon['米娅']['category'] == '角色'
    assert canon['深渊吞噬者']['category'] == '怪物/Boss'
    assert canon['霜牙狼王']['category'] == '怪物/Boss'
    assert canon['晨光港']['category'] == '地点'
    assert canon['灰烬荒原']['category'] == '地点'
    aliases = {(row['from'], row['to']) for row in records if row['from'] != row['to']}
    assert ('小艾', '艾琳娜') in aliases
    assert ('洛克队长', '洛克') in aliases
    assert {('米亚', '米娅'), ('蜜雅', '米娅')} <= aliases
    names = {row['to'] for row in records} | {row['from'] for row in records}
    for prose in ('注意', '来源', '以下是', 'https://example.com/wiki', '旅行者', '舰队指挥官'):
        assert not any(prose in name for name in names), prose


def test_unmapped_heading_marks_terms_pending():
    canon = _canon(parse_ai_term_text(GPT_STYLE))
    row = canon['契约之心']
    assert row['category'] == '其他'
    assert row['category_pending'] is True
    assert row['category_label'] == '星灵契约'


def test_gemini_markdown_table_maps_ai_labels():
    assert looks_like_ai_answer(GEMINI_STYLE)
    records = parse_ai_term_text(GEMINI_STYLE)
    canon = _canon(records)
    assert canon['艾琳娜']['category'] == '角色'
    assert canon['星核引擎']['category'] == '机制'
    assert canon['苍蓝之刃']['category'] == '武器/装备'
    assert canon['雾隐会']['category'] == '阵营'
    assert ('物隐会', '雾隐会') in {(row['from'], row['to']) for row in records}
    assert not any('希望' in row['to'] or '好的' in row['to'] for row in records)


def test_import_preview_uses_ai_parser_and_existing_validation():
    rows = preview_term_import(GEMINI_STYLE, existing=[{'from': '艾琳娜', 'to': '艾琳娜'}])
    by_from = {row['from']: row for row in rows}
    assert by_from['艾琳娜']['status'] == 'duplicate'          # never overwritten
    assert by_from['爱琳娜']['status'] == 'ready'              # new mishearing merges as alias
    assert by_from['爱琳娜']['to'] == '艾琳娜'
    assert by_from['星核引擎']['category'] == '机制'


def test_prompt_header_tsv_keeps_aliases_column():
    rows = preview_term_import(PROMPT_TSV)
    pairs = {(row['from'], row['to'], row['category']) for row in rows}
    assert ('爱琳娜', '艾琳娜', '角色') in pairs
    assert ('晨光港', '晨光港', '地点') in pairs


def test_inline_category_lists():
    records = parse_ai_term_text('角色：甲乙丙、丁戊\n地点：晨光港，灰烬荒原\n')
    canon = _canon(records)
    assert canon['甲乙丙']['category'] == '角色'
    assert canon['灰烬荒原']['category'] == '地点'


def test_name_containing_category_word_is_not_a_label():
    records = parse_ai_term_text('## 技能\n- 火焰技能：造成大范围伤害\n')
    canon = _canon(records)
    assert canon['火焰技能']['category'] == '技能'
    assert '造成大范围伤害' not in canon


def test_legacy_inputs_unchanged():
    rows = preview_term_import('错词 -> 正词', mapping_mode=True)
    assert rows[0]['from'] == '错词' and rows[0]['to'] == '正词' and rows[0]['category'] == '其他'
    rows = preview_term_import('术语\t分类\n雾隐会\t事件\n')
    assert rows[0]['category'] == '事件'                       # editor's own category kept
    rows = preview_term_import('甲\n乙\n')
    assert [row['to'] for row in rows] == ['甲', '乙']


def test_map_category_and_prompt():
    assert map_category('NPC') == '角色'
    assert map_category('首领') == '怪物/Boss'
    assert map_category('区域') == '地点'
    assert map_category('其它') == '其他'
    assert map_category('完全无关') is None
    prompt = build_web_ai_prompt('测试星海')
    assert '《测试星海》' in prompt and '常见误听或错写' in prompt
    for category in FIXED_CATEGORIES:
        assert category in prompt


def test_boss_category_is_a_name_for_hotwords():
    from twobyteasr.glossary.terminology import _NAME_CATEGORIES
    assert '怪物/boss' in _NAME_CATEGORIES


def test_smart_glossary_paste_reads_markdown():
    from twobyteasr.glossary.smart_glossary import parse_ai_glossary_tsv
    found = {c.term: c for c in parse_ai_glossary_tsv(GEMINI_STYLE)}
    assert found['雾隐会'].category == 'faction'
    assert '物隐会' in found['雾隐会'].aliases


# ---------------------------------------------------------------- real Qt sheet

def _qt_page(tmp_path, monkeypatch):
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QWidget
    import subtitle_core as legacy
    from twobyteasr.glossary.main_ui_glossary import TermLibraryDialog
    app = QApplication.instance() or QApplication([])

    class Owner(QWidget):
        def __init__(self):
            super().__init__()
            self.legacy = legacy
            self.game_box = QComboBox()
            self.game_box.setEditable(True)
            self.terms = QCheckBox()
            self.term_hint = QLabel()

        def _enabled_glossary_ids(self):
            return []

        def _save_glossary_settings(self):
            pass

        def _refresh_content_choices(self):
            pass

    monkeypatch.setattr(legacy, 'LEARNED_TERMS_PATH', str(tmp_path / 'terms.json'))
    monkeypatch.setattr(legacy, 'load_game_profiles', lambda: {})
    monkeypatch.setattr(legacy, 'RUNTIME_SETTINGS', {'glossary': {'enabled_glossary_ids': []}})
    owner = Owner()
    page = TermLibraryDialog(owner, page_mode=True)
    page.resize(1200, 850)
    return app, legacy, owner, page


def test_web_ai_prompt_and_its_answer_in_the_box_and_in_the_table(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        page.game_input.setText('测试星海')
        page.create_game()
        app.processEvents()
        page.refresh_current_game()
        page.listing_empty_web_prompt.click()
        assert '《测试星海》' in app.clipboard().text()
        assert page.listing_empty_web_prompt.isVisibleTo(page)
        page.word_box.take_text(GPT_STYLE)
        found = {word.target: word.category for word in page.word_box.found.words}
        assert found['艾琳娜'] == '角色' and found['深渊吞噬者'] == '怪物/Boss' and found['晨光港'] == '地点'
        page.word_box.clear()
        # The table (「有 N 行没看懂」 opens it) is where a category nobody knows is chosen.
        page.show_import_dialog()
        page.import_sources.prompt.click()
        assert '常见误听或错写' in app.clipboard().text()
        page.import_editor.setPlainText(GPT_STYLE)
        app.processEvents()
        text = page.import_preview.toPlainText()
        assert text.startswith('可导入') and '分类待确认 1' in text
        table = page.import_table
        assert table.columnCount() == 5
        pending_rows = [i for i in range(table.rowCount()) if table.cellWidget(i, 3) is not None]
        assert len(pending_rows) == 1
        combo = table.cellWidget(pending_rows[0], 3)
        combo.setCurrentIndex(combo.findData('机制'))
        app.processEvents()
        assert '分类待确认 0' in page.import_preview.toPlainText()
        page.import_save_button.click()
        library_id = legacy.resolve_glossary_identity('测试星海')
        saved = {row['to']: row.get('category') for row in legacy.learned_mappings_for_game(library_id)}
        assert saved['艾琳娜'] == '角色'
        assert saved['深渊吞噬者'] == '怪物/Boss'
        assert saved['晨光港'] == '地点'
        assert saved['契约之心'] == '机制'
    finally:
        page._task_manager and page._task_manager.shutdown(wait_ms=300)
        page.close()
        owner.close()
