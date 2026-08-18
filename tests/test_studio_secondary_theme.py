import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QMenu

from twobyteasr.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio_render_ui import StudioRenderDialog
from twobyteasr.studio_theme import (
    SECONDARY_SURFACE_QSS,
    StudioComboBox,
    create_studio_menu,
)
from twobyteasr.studio_ui import ShortcutSettingsDialog


def _app():
    return QApplication.instance() or QApplication([])


def _project(tmp_path):
    return SubtitleProject(media=StudioMedia(path=str(tmp_path / "source.mp4"), duration_ms=60_000))


def test_secondary_surface_theme_covers_required_states():
    required = (
        "QDialog",
        "QMessageBox",
        "QMenu::item:selected",
        "QMenu::item:disabled",
        "QToolTip",
        "QAbstractItemView::item:hover",
        "QAbstractItemView::item:selected",
        "QScrollBar:vertical",
        "QScrollBar:horizontal",
    )
    assert all(selector in SECONDARY_SURFACE_QSS for selector in required)


def test_menu_and_combobox_popup_share_top_level_theme():
    app = _app()
    menu = create_studio_menu()
    menu.addAction("可用项目")
    disabled = menu.addAction("不可用项目")
    disabled.setEnabled(False)
    assert isinstance(menu, QMenu)
    assert "QMenu::item:selected" in menu.styleSheet()
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    combo = StudioComboBox()
    combo.resize(160, 36)
    combo.addItems(("短选项", "一个用于验证弹出层宽度不会截断的长选项", "禁用选项"))
    combo.model().item(2).setEnabled(False)
    combo.show()
    combo.showPopup()
    app.processEvents()
    assert combo.view().minimumWidth() >= combo.width()
    assert "QAbstractItemView::item:selected" in combo.view().styleSheet()
    assert combo.view().window().testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    combo.hidePopup()
    combo.deleteLater()
    menu.deleteLater()


def test_shortcut_and_render_dialogs_fit_common_dpi_sizes(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setattr("twobyteasr.studio_render_ui.encoder_choices", lambda *_args: ["libx264"])
    shortcuts = ShortcutSettingsDialog({}, None)
    render = StudioRenderDialog(_project(tmp_path), str(tmp_path / "preview.ass"), 0.0)

    assert "QDialog" in shortcuts.styleSheet()
    assert "QDialog" in render.styleSheet()
    assert all(isinstance(combo, StudioComboBox) for combo in render.findChildren(QComboBox))

    for width, height in ((620, 620), (775, 720), (930, 810)):
        shortcuts.resize(width, height)
        shortcuts.show()
        app.processEvents()
        assert shortcuts.table.geometry().right() <= shortcuts.contentsRect().right()
        assert shortcuts.table.geometry().bottom() <= shortcuts.contentsRect().bottom()

    for width, height in ((560, 650), (700, 760), (840, 860)):
        render.resize(width, height)
        render.show()
        app.processEvents()
        assert render.layout().contentsRect().right() <= render.contentsRect().right()
        assert render.output.geometry().right() <= render.contentsRect().right()

    shortcuts.close()
    render.close()
    shortcuts.deleteLater()
    render.deleteLater()


def test_render_dialog_filters_codecs_by_container(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(
        "twobyteasr.studio_render_ui.encoder_choices",
        lambda _ffmpeg, codec: {
            "h264": ["libx264"],
            "hevc": ["libx265"],
            "av1": ["libaom-av1"],
        }[codec],
    )
    render = StudioRenderDialog(_project(tmp_path), str(tmp_path / "preview.ass"), 0.0)

    render.container.setCurrentText("WebM")
    assert [render.codec.itemData(index) for index in range(render.codec.count())] == ["av1"]
    assert [render.quality_mode.itemData(index) for index in range(render.quality_mode.count())] == [
        "crf", "bitrate"
    ]
    render.container.setCurrentText("FLV")
    assert [render.codec.itemData(index) for index in range(render.codec.count())] == ["h264"]
    render.resolution.setCurrentIndex(render.resolution.findText("Custom"))
    assert not render.custom_resolution_widget.isHidden()
    render.close()
    render.deleteLater()


def test_render_dialog_defaults_archive_projects_to_exports(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr("twobyteasr.studio_render_ui.encoder_choices", lambda *_args: ["libx264"])
    archive = tmp_path / "2ByteASR Projects" / "source"
    exports = archive / "exports"
    exports.mkdir(parents=True)
    project_path = archive / "source.2byteproj"
    project_path.write_text("{}", encoding="utf-8")

    render = StudioRenderDialog(
        _project(tmp_path),
        str(tmp_path / "preview.ass"),
        0.0,
        project_path=project_path,
    )
    assert Path(render.output.text()).parent == exports
    render.close()
    render.deleteLater()
