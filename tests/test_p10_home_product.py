"""Product regressions for entry discovery, discovery must never publish by itself."""
import pytest
from PySide6.QtWidgets import QApplication


@pytest.mark.parametrize("width,height", [(658, 104), (704, 106), (829, 106), (835, 76), (1200, 110)])
def test_home_help_is_readable(width, height):
    from twobyteasr.app.home_ai_widgets import HomeAiCard, AiCardView, NO_KEY
    app = QApplication.instance() or QApplication([])
    card = HomeAiCard()
    card.set_view(AiCardView(NO_KEY))
    card.set_block(height)
    card.resize(width, height)
    card.show()
    try:
        app.processEvents()
        for button in (card.connect_button, card.help_button):
            assert button.isVisible()
            assert card.rect().contains(button.geometry())
            assert button._places(button.face_rect())[0] == button.text()
            assert button.height() >= button.px(button.text_size + 8) + button.px(button.side_height)
        assert not card.connect_button.geometry().intersects(card.help_button.geometry())
        assert not card.feature_row.geometry().intersects(card.help_button.geometry())
    finally:
        card.close()


@pytest.mark.parametrize("query", [
    "如何导出 SRT 字幕？", "字幕怎么导出", "匯出字幕檔要按哪裡？", "我想导出ASS", "导出 WebVTT 文件",
])
def test_offline_subtitle_file_questions_reach_the_dialog(query):
    from twobyteasr.app.bunny_persona import offline_reply
    from twobyteasr.app.feature_search import entries
    answer = offline_reply(query, entries(object()))
    assert answer.offer_open == "subtitle_export"
    assert "导出字幕" in str(answer.lines)


def test_offline_help_stays_specific():
    from twobyteasr.app.bunny_persona import offline_reply
    from twobyteasr.app.feature_search import entries, search
    items = entries(object())
    for other in ("如何导出视频", "导入字幕", "压制成片", "classroom", "如何配置 API Key", "今天天气好吗"):
        assert offline_reply(other, items).offer_open != "subtitle_export"
    assert search(items, "SRT")[0].key == "subtitle_export"
    assert offline_reply("标点怎么关掉", items).offer_open == "punctuation_new_task"


def test_open_only_shows_options_for_active_context(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QMessageBox
    from twobyteasr.app.feature_search import entries
    calls = []
    studio = SimpleNamespace(project=object(), isVisible=lambda: True,
                             export_subtitles=lambda: calls.append('options'))
    window = SimpleNamespace(built_page=lambda name: studio)
    action = next(item.run for item in entries(window) if item.key == 'subtitle_export')
    assert not calls
    action()
    assert calls == ['options']
    studio.isVisible = lambda: False
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: calls.append('instructions'))
    action()
    assert calls == ['options', 'instructions']
    window.export_result_button = SimpleNamespace(isVisible=lambda: True, isEnabled=lambda: True,
                                                  click=lambda: calls.append('result options'))
    action()
    assert calls[-1] == 'result options'
