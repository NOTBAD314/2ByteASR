from types import SimpleNamespace


def test_animation_timer_does_not_round_up_past_refresh_period():
    from twobyteasr.design.transitions import _frame_ms
    for rate, expected in ((0, 16), (60, 16), (120, 8)):
        assert _frame_ms(SimpleNamespace(screen=lambda: SimpleNamespace(refreshRate=lambda: rate))) == expected


def test_workshop_does_not_build_recognition_controls_during_navigation():
    from twobyteasr.app.ui import MainWindow
    events = []
    deferred = []
    page = SimpleNamespace(restore_active_navigation=lambda: events.append('restore'),
                           ensure_ui=lambda: events.append('build'),
                           update_runtime_settings=lambda settings: events.append(settings))
    host = SimpleNamespace(workshop_page=page, legacy=SimpleNamespace(RUNTIME_SETTINGS={}),
                           _switch_page=lambda widget: events.append(widget),
                           _after_page_motion=lambda widget, callback: deferred.append(callback))
    MainWindow._open_model_workshop(host, defer=True)
    assert events == ['restore', page]
    deferred.pop()()
    assert events[2:] == ['build', {}]


def test_identical_stylesheet_does_not_repolish_widget():
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.app.ui_zoom import set_sheet
    app = QApplication.instance() or QApplication([])
    class CountingWidget(QWidget):
        writes = 0
        def setStyleSheet(self, sheet):
            self.writes += 1
            super().setStyleSheet(sheet)
    widget = CountingWidget()
    try:
        for _ in range(2):
            set_sheet(widget, 'color: #abcdef;')
        assert widget.writes == 1
    finally:
        widget.close()


def test_export_catalog_never_probes_ffmpeg_when_given_a_snapshot(monkeypatch):
    from twobyteasr.exports import export_presets
    def unexpected(*args):
        raise AssertionError('synchronous capability probe')
    monkeypatch.setattr(export_presets, 'preset_available', unexpected)
    snapshot = {'available_by_codec': {'h264': ['libx264']}}
    assert export_presets.visible_product_presets('', None)
    result = export_presets.visible_product_presets('', snapshot)
    assert result and not any(item['requires'].endswith('-hw') for item in result)


def test_qt_fluidity_gate_rejects_missing_paints_and_late_panel_motion():
    from twobyteasr.acceptance.navigation_performance_audit import fluidity_breaches
    assert ('ai.open', 'missing visit') in fluidity_breaches([])
    cover = dict(first_ms=1, gaps_ms=dict(n=8, p95=12, max=14))
    for page in ('library', 'studio'):
        page_sample = dict(label=page, motion={'PageCrossfade': cover})
        assert (page, 1, 'no motion paints') in fluidity_breaches([page_sample])
    sample = dict(label='tools.show', motion={'PanelSlide': dict(first_ms=16, gaps_ms={'n': 0})})
    assert ('tools.show', 1, 'insufficient motion paints') in fluidity_breaches([sample])
    sample['motion']['PanelSlide']['gaps_ms'] = dict(n=20, p95=16.6, max=33)
    assert [issue for issue in fluidity_breaches([sample]) if issue[0] == 'tools.show'] == [
        ('tools.show', 1, 'motion.first_ms', 16)]
