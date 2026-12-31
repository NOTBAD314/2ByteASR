"""A narrow export page still routes the center of every command to that command."""
import pytest
from PySide6.QtWidgets import QApplication, QAbstractButton, QStackedWidget
from tests.test_export_entry_readiness import page


@pytest.fixture
def host(page):
    stack = QStackedWidget()
    stack.setFixedSize(1080, 890)
    stack.addWidget(page)
    stack.setCurrentWidget(page)
    stack.show()
    try:
        yield stack
    finally:
        stack.removeWidget(page)
        page.hide()
        page.setParent(None)
        stack.close()


def test_narrow_export_header_and_roundtrip(page, host):
    from twobyteasr.design.typography import application_font
    from twobyteasr.design import theme_manager
    app = QApplication.instance()
    theme_manager.apply_application_theme(app, 'grape')
    app.setFont(application_font())
    page._project_view_state = "open"
    page._set_hub_toolbar_mode(False)
    page.show()

    def settle():
        for _ in range(6):
            app.processEvents()

    def check_header():
        bar = page.studio_toolbar
        buttons = [b for b in bar.findChildren(QAbstractButton)
                   if b.isVisible() and b.window() == page.window()]
        assert page.studio_export_button in buttons
        assert page.studio_render_button in buttons
        assert page.output_add_button in buttons
        for button in buttons:
            point = button.mapTo(bar, button.rect().center())
            target = bar.childAt(point)
            assert target == button or target and button.isAncestorOf(target), (
                button.text(), button.toolTip(), target, page.size())
            assert button.visibleRegion().contains(button.rect().center())

    settle()
    page.studio_render_button.click()
    settle()
    assert page.export_workspace and page.export_workspace.isVisible()
    for width in (1080, 1152, 2194, 1080):
        host.setFixedSize(width, 890)
        settle()
        assert page.width() == width
        check_header()
        assert not set(page._studio_compact_commands).intersection(page._studio_toolbar_collapsed)
        if width == 2194:
            assert not page._studio_toolbar_collapsed
        else:
            assert page._studio_toolbar_collapsed
    page._close_export_workspace()
    settle()
    check_header()
    assert page.studio_render_button.isEnabled()
    page.project = None
    page._project_view_state = 'hub'
    page._set_hub_toolbar_mode(True)
    settle()
    assert page.studio_export_button.isHidden()
    assert page.studio_render_button.isHidden()
