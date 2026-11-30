"""剪辑助手: 文稿粗剪 / 找值得剪的片段 / 压缩口播停顿 share one row on top (2026-11-30)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel

APP = QApplication.instance() or QApplication([])


def test_tool_row_is_on_top_and_switches_tools():
    panel = HighlightAssistantPanel()
    panel.resize(420, 900)
    panel.show()
    APP.processEvents()
    layout = panel.layout()
    assert layout.indexOf(panel.tool_tabs) < layout.indexOf(panel.rough_cut_bar)
    assert panel.tool_tabs.isVisible() and panel.clips_tab_button.isVisible()
    assert panel.rough_tab_button.isChecked()
    assert panel.rough_cut_bar.isVisible() and not panel.clip_tools.isVisible()

    panel.clips_tab_button.click()
    APP.processEvents()
    assert panel.clips_tab_button.isChecked() and not panel.rough_tab_button.isChecked()
    assert panel.clip_tools.isVisible() and not panel.rough_cut_bar.isVisible()

    panel.pauses_tab_button.click()
    APP.processEvents()
    assert panel.pauses_tab_button.isChecked() and not panel.clips_tab_button.isChecked()

    panel.rough_tab_button.click()
    APP.processEvents()
    assert panel.rough_tab_button.isChecked()
    assert panel.rough_cut_bar.isVisible() and not panel.clip_tools.isVisible()
    panel.close()
