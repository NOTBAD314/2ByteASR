"""2026-12-03 design A: tool strip + 图层 / 属性 / 画布 tabs; every old command still reachable."""
import io
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QToolButton

from twobyteasr.cover.cover_document import CoverDocument


@pytest.fixture(scope='module')
def app():
    app = QApplication.instance() or QApplication([])
    for path in (Path(__file__).resolve().parents[1]/'assets/fonts').glob('*.otf'):
        QFontDatabase.addApplicationFont(str(path))
    yield app


def png(size=(320, 180)):
    output = io.BytesIO()
    Image.new('RGBA', size, (40, 120, 200, 255)).save(output, format='PNG')
    return output.getvalue()


def editor_with_layers(app):
    from twobyteasr.cover.cover_editor import CoverEditor
    doc = CoverDocument(width=1920, height=1080)
    doc.add_image(png(), 'base.png', (320, 180), background=True)
    text = doc.add_text()
    editor = CoverEditor(doc)
    editor.resize(1280, 820)
    editor.show()
    app.processEvents()
    return editor, doc, text


def close(editor, app):
    editor.session.saved_signature = editor.session.document.signature()
    editor.session.undo.setClean()
    editor.close()
    app.processEvents()


def test_every_command_stays_reachable_without_the_workbench_menu(app):
    editor, _doc, _text = editor_with_layers(app)
    try:
        for key in ('new', 'open', 'image', 'text', 'background', 'undo', 'redo', 'save', 'save_as', 'export',
                    'export_jpeg', 'templates', 'save_template', 'lock', 'sidebar', 'effects', 'filters', 'matte',
                    'frames', 'models', 'mosaic', 'smear', 'pointer', 'eyedrop', 'transform', 'duplicate_here',
                    'group', 'ungroup', 'history', 'smart_snap', 'safe_frame', 'grid', 'rulers'):
            assert key in editor.cover_actions, key
        names = [button.text() for button in editor.toolbar.findChildren(QToolButton)]
        assert not any('工作台' in name for name in names)
        assert list(editor.rail_buttons) == ['pointer', 'text', 'image', 'matte', 'mosaic', 'smear', 'transform']
        view_menu = editor.view_button.menu().actions()
        assert [a for a in view_menu if not a.isSeparator()] == [editor.cover_actions[key] for key in
                                                                 ('smart_snap', 'safe_frame', 'grid', 'rulers', 'eyedrop')]
        assert editor.cover_actions['smart_snap'].isChecked()
    finally:
        close(editor, app)


def test_tabs_folds_and_tool_state_follow_the_selection(app):
    editor, doc, text = editor_with_layers(app)
    try:
        assert editor.side_tab() == 'layers'
        assert not editor.placement_more.isVisible() and not editor.advanced_more.isVisible()
        editor.show_side_tab('canvas')
        editor.session.selected = {text.id}
        editor.view.sync_document()
        editor.refresh()
        app.processEvents()
        # Picking a layer while the 画布 tab is open shows its properties.
        assert editor.side_tab() == 'properties'
        assert editor.pages.currentWidget() is editor.text_page
        assert editor.placement_more.isVisible() and not editor.placement.isVisible()
        assert not editor.advanced_buttons['filters'].isVisible()
        editor.placement_more.setChecked(True)
        assert editor.placement.isVisible()
        editor.session.selected = {doc.background_id}
        editor.refresh()
        app.processEvents()
        assert editor.pages.currentWidget() is editor.image_page
        editor.advanced_more.setChecked(True)
        assert editor.advanced_buttons['filters'].isVisible()
        # The canvas tab keeps showing the document size whatever is selected.
        assert editor.canvas_width.value() == 1920
        assert editor.rail_buttons['pointer'].isChecked()
        editor.rail_buttons['transform'].click()
        assert editor.view.free_mode and editor.rail_buttons['transform'].isChecked()
        assert not editor.rail_buttons['pointer'].isChecked()
        editor.rail_buttons['pointer'].click()
        assert not editor.view.free_mode and editor.rail_buttons['pointer'].isChecked()
        editor.rail_buttons['mosaic'].click()
        assert editor.view.brush == 'mosaic' and editor.rail_buttons['mosaic'].isChecked()
        editor.rail_buttons['pointer'].click()
        assert editor.view.brush is None and editor.rail_buttons['pointer'].isChecked()
    finally:
        close(editor, app)


def test_studio_frame_button_sits_left_of_save(app):
    """Opened from Studio the top bar carries 换一帧画面 before 保存 PSD (design A)."""
    editor, _doc, _text = editor_with_layers(app)
    calls = []
    editor.add_frame_action('换一帧画面', lambda: calls.append('frame'), '收起封面窗口去选画面')
    app.processEvents()
    button, save = editor.frame_button, editor.save_button
    assert button.isVisible() and button.text() == '换一帧画面'
    origin = lambda widget: widget.mapTo(editor, widget.rect().topLeft())
    assert origin(button).x() < origin(save).x() and abs(origin(button).y() - origin(save).y()) < 12
    button.click(); assert calls == ['frame']
    if __import__('os').environ.get('W3E_COVER_SHOT'):
        editor.grab().save(__import__('os').environ['W3E_COVER_SHOT'])
    close(editor, app)
