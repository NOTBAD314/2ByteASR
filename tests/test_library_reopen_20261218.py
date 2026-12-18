"""2026-12-18 (user): the project library could not be clicked after an opening was cancelled, and 批量替换 kept
appearing by itself."""
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QStackedWidget, QWidget

from tests.test_page_open_library import _page_with_index, _wait_scan, library  # noqa: F401


def test_the_library_stays_usable_when_an_opening_does_not_finish(library):  # noqa: F811
    page = _page_with_index(library)
    try:
        page.show_project_hub(); _wait_scan(page)

        class Host(QWidget):                       # the main window; this opening is cancelled, declined or waits for a save
            opened = []

            def open_studio_project(self, path, **options):
                self.opened.append(path)
        host = Host(); page.setParent(host); host.show()
        page._open_recent_project_card(page._hub_library_records[0]['path'], page.resume_continue_button)
        assert host.opened and page.studio_empty.isEnabled()
        page.show_project_hub(skip_dirty_guard=True)
        assert page.studio_empty.isEnabled() and not page.hub_loading_label.isVisible()
        page.setParent(None)
    finally:
        page.close_page()


def test_the_prepared_batch_replace_panel_waits_until_it_is_asked_for(library):  # noqa: F811
    page = _page_with_index(library)
    stack = QStackedWidget(); home = QWidget()
    try:
        stack.addWidget(page); stack.addWidget(home); stack.show()
        panel = page._prepare_find_dialog()
        for _ in range(3):                         # leave the workbench and come back, as Home and the library do
            stack.setCurrentWidget(home); QTest.qWait(10)
            stack.setCurrentWidget(page); QTest.qWait(10)
            assert not panel.isVisible()
        panel.show(); assert panel.isVisible()
        panel.reject(); stack.setCurrentWidget(home); stack.setCurrentWidget(page)
        assert not panel.isVisible()
        stack.removeWidget(page); page.setParent(None)
    finally:
        page.close_page()
