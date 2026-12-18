def test_optional_font_button_preserves_qwidget_font(monkeypatch):
    from PySide6.QtWidgets import QApplication, QPushButton
    from twobyteasr.caption_design import title_fonts
    from twobyteasr.studio.title_controls import ArtControls
    monkeypatch.setattr(title_fonts, 'wenkai_installed', lambda: False)
    app = QApplication.instance() or QApplication([])
    panel = ArtControls(None)
    try:
        assert panel.font().key()
        button = panel.findChild(QPushButton, 'aiWenkaiInstall')
        panel.finish(True, '')
        assert not button.isEnabled()
        panel.finish(False, 'offline')
        assert button.isEnabled()
        assert panel.font().key()
    finally:
        panel.close()
        app.processEvents()
