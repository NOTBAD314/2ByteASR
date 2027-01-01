"""剪辑助手: 剪掉多余的 / 找值得剪的片段 share one row on top (2026-11-30, two tools since 2026-12-22)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel

APP = QApplication.instance() or QApplication([])


def test_tool_row_is_on_top_and_switches_tools():
    panel = HighlightAssistantPanel()
    panel.resize(420, 900)
    panel.show()
    APP.processEvents()
    layout = panel.layout()
    assert layout.indexOf(panel.tool_tabs) < layout.indexOf(panel.cut_panel)
    assert panel.tool_tabs.isVisible() and panel.clips_tab_button.isVisible()
    assert panel.rough_tab_button.isChecked()
    assert panel.cut_panel.isVisible() and not panel.clip_tools.isVisible()

    panel.clips_tab_button.click()
    APP.processEvents()
    assert panel.clips_tab_button.isChecked() and not panel.rough_tab_button.isChecked()
    assert panel.clip_tools.isVisible() and not panel.cut_panel.isVisible()
    assert not hasattr(panel, 'pause_area')
    assert not panel.findChildren(QWidget, 'highlightPauseArea')

    for tool in ("pauses", "rough"):            # both old names lead to the one tool
        panel.set_tool("clips")
        panel.set_tool(tool)
        APP.processEvents()
        assert panel.rough_tab_button.isChecked() and not panel.clips_tab_button.isChecked()
        assert panel.cut_panel.isVisible() and not panel.clip_tools.isVisible()
        assert not hasattr(panel, 'rough_cut_bar')
    panel.close()


def test_deferred_rough_cut_opens_without_hidden_controls_and_binds_latest_project():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia

    panel = HighlightAssistantPanel(deferred=True)
    built = []
    panel.controls_created = built.append
    panel.resize(310, 760)
    panel.set_project_status(None)
    panel.show()
    APP.processEvents()
    assert panel.cut_panel.isVisible() and not panel.controls_ready and not built
    project = SubtitleProject(media=StudioMedia(path="current.mp4", duration_ms=30000))
    panel.set_project_status(project)
    assert not panel.controls_ready
    panel.clips_tab_button.click()
    APP.processEvents()
    assert panel.clip_tools.isVisible() and panel._project is project
    panel.set_tool("rough")
    panel.set_tool("clips")
    APP.processEvents()
    assert panel.clip_tools.isVisible() and panel.clips_tab_button.isChecked()
    assert built == [panel]
    panel.close()


def test_deferred_existing_candidates_open_without_an_extra_click():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of

    project = SubtitleProject(media=StudioMedia(path="current.mp4", duration_ms=30000))
    sequence_of(project).clip_candidates = [HighlightCandidate(
        id="first", title="clip", source_path="current.mp4", source_duration_ms=30000,
        source_in_ms=5000, source_out_ms=13000)]
    for visible in (True, False):
        panel = HighlightAssistantPanel(deferred=True)
        if visible:
            panel.show()
        panel.set_project_status(project)
        panel.show()
        APP.processEvents()
        assert panel.controls_ready and panel.results.count() == 1
        assert panel.clip_tools.isVisible() and panel.clips_tab_button.isChecked()
        panel.close()


def test_explicit_tool_choice_survives_an_empty_refresh_and_host_is_scoped():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
    panel = HighlightAssistantPanel(deferred=True)
    panel.show()
    try:
        project = SubtitleProject(StudioMedia("film.mp4", duration_ms=30000))
        panel.cut_panel.set_project(project)
        panel.cut_panel.tune.set_host({'speaker': 'A'}, 'A')
        panel.set_tool('clips')
        panel.set_project_status(project)
        assert panel.clips_tab_button.isChecked() and panel.clip_scroll.isVisible()
        panel.set_tool('pauses')
        panel.set_project_status(project)
        assert panel.cut_panel.isVisible() and panel.cut_panel.tune.host == {'speaker': 'A'}
        panel.retire_project()
        assert not panel.cut_panel.tune.host and panel.cut_panel.project is None
    finally:
        panel.close()
        panel.deleteLater()
