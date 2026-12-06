"""Measure a real term-library viewport, including page chrome, at Windows DPI."""
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from time import perf_counter

sys.path.insert(0, os.environ.get("TERM_BENCH_SOURCE") or str(Path(__file__).resolve().parents[1]))
from pytest import MonkeyPatch
from PySide6.QtCore import QPoint, QPointF, Qt, QEvent
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QStyle, QStyleOptionSlider
from PySide6.QtTest import QTest
from tests.test_glossary_card_wall import APP, page


def stats(values):
    ordered = sorted(values)
    return {key: round(ordered[math.ceil(p * len(values)) - 1], 2)
            for key, p in [('p50', .5), ('p95', .95), ('max', 1.)]}


def main():
    import faulthandler
    faulthandler.dump_traceback_later(55, exit=True)
    if APP.platformName() in ('offscreen', 'minimal'):
        raise RuntimeError('A desktop Qt platform is required')
    from twobyteasr.design.smooth_scroll import install
    install(APP)
    with tempfile.TemporaryDirectory() as temp, MonkeyPatch.context() as patch:
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QFontDatabase
        from twobyteasr.design import theme_manager
        from twobyteasr.design.typography import install_application_fonts
        from twobyteasr.runtime_paths import detect_install_root
        settings = QSettings(str(Path(temp)/"theme.ini"), QSettings.IniFormat)
        patch.setattr(theme_manager, "_settings", lambda: settings)
        for font in ("SourceHanSansSC-Medium.otf", "SourceHanSansSC-Heavy.otf"):
            QFontDatabase.addApplicationFont(str(detect_install_root()/"assets/fonts"/font))
        install_application_fonts(APP)
        theme_manager.apply_application_theme(APP)
        fixture = page.__wrapped__(Path(temp), patch)
        dialog = next(fixture)
        try:
            dialog.parentWidget().resize(1820, 1060)
            dialog.resize(1820, 1060)
            patch.setattr(dialog, '_apply_batch_summary', lambda *_: None)
            view = dialog.listing
            model = dialog._term_model
            base = model.data_for_row(0)
            source = Path(sys.path[0])
            entries = []
            for lexicon in sorted((source / "lexicons").glob("*.json")):
                data = json.loads(lexicon.read_text(encoding="utf-8-sig"))
                for entry in data.get("entries", []):
                    if isinstance(entry, dict) and entry.get("name"):
                        entries.append(dict(entry, category={"spirit":"角色","skill":"技能","operator":"角色"}.get(data.get("category"), "术语")))
            rows = []
            for i in range(5000):
                term = entries[i % len(entries)]
                rows.append(dict(base, concept_id=f"term-{i}", target=term["name"], source=term["name"],
                                 heard=[term["name"]+"音", "近音"], status="confirmed",
                                 category=term.get("category") or "角色", translation_code="EN",
                                 translation=f"Reference {i}", translation_state="confirmed"))
            model.set_data(rows)
            view.set_translation_line(True)
            QTest.qWait(400)
            view.cancel_position_restore()
            bar = view.verticalScrollBar()
            result = dict(platform=APP.platformName(), viewport=view.viewport().size().toTuple(),
                          dpi=view.devicePixelRatioF(), columns=view.columns(), rows=model.rowCount())
            for name, positions in [('cold', range(1, 81)), ('reverse', range(79, -1, -1))]:
                times = []
                for pos in positions:
                    start = perf_counter()
                    bar.setValue(pos * 51)
                    APP.processEvents()
                    times.append((perf_counter() - start) * 1000)
                result[name] = stats(times)
            opt = QStyleOptionSlider()
            bar.initStyleOption(opt)
            handle = bar.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, bar)
            start_pt = handle.center()
            QTest.mousePress(bar, Qt.LeftButton, pos=start_pt)
            times = []
            for step in range(1, 61):
                point = start_pt + QPoint(0, round((bar.height()-handle.height()-40)*step/60))
                event = QMouseEvent(QEvent.MouseMove, QPointF(point), QPointF(bar.mapToGlobal(point)),
                                    Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
                start = perf_counter()
                old = bar.value()
                APP.sendEvent(bar, event)
                APP.processEvents()
                if old != bar.value():
                    times.append((perf_counter()-start)*1000)
            QTest.mouseRelease(bar, Qt.LeftButton, pos=point)
            result["drag"] = stats(times)
            import numpy as np
            from PySide6.QtGui import QImage
            def viewport_pixels(jump):
                view.card_delegate._jump = jump
                image = view.viewport().grab().toImage().convertToFormat(QImage.Format_RGB32)
                if len(sys.argv) > 1:
                    image.scaledToWidth(900, Qt.SmoothTransformation).save(
                        str(Path(sys.argv[1]).with_name("drag.png" if jump else "regular.png")))
                return np.frombuffer(image.constBits(), dtype=np.uint8).copy().reshape(
                    image.height(), image.bytesPerLine()//4, 4)[:, :image.width(), :3]
            direct, regular = viewport_pixels(True), viewport_pixels(False)
            delta = np.abs(direct.astype(np.int16)-regular)
            result["drag_pixel_difference_over_16"] = round(float((delta.max(axis=2)>16).mean()), 6)
            result["drag_samples"] = len(times)
            result["unique_source_terms"] = len({row["name"] for row in entries})
            bar.setValue(0)
            QTest.qWait(60)
            def wheel_sample():
                wheel_times = []
                last_value = bar.value()
                last_frame = perf_counter()
                for i in range(28):
                    pt = QPointF(view.viewport().rect().center())
                    event = QWheelEvent(pt, QPointF(view.viewport().mapToGlobal(pt.toPoint())), QPoint(),
                                        QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                    APP.sendEvent(view.viewport(), event)
                    until = perf_counter() + .040
                    while perf_counter() < until:
                        APP.processEvents()
                        now = perf_counter()
                        if bar.value() != last_value:
                            wheel_times.append((now - last_frame) * 1000)
                            last_frame, last_value = now, bar.value()
                return stats(wheel_times), len(wheel_times)
            result['wheel_interval'], result['wheel_frames'] = wheel_sample()
            if os.environ.get("TERM_BENCH_BUNNY"):
                from PySide6.QtCore import QTimer
                from PySide6.QtGui import QPixmap
                from twobyteasr.app.bunny_overlay import FxOverlay
                from PySide6.QtWidgets import QWidget
                from twobyteasr.app.bunny_puck import _Carrier
                carrier = _Carrier(dialog.window(), True)
                carrier.cover()
                mascot = QWidget(carrier)
                mascot.resize(48, 48)
                carrier.hold(mascot, QPoint(100, 240))
                carrier.show()
                overlay = FxOverlay(carrier)
                icon = QPixmap(24, 24)
                icon.fill(Qt.white)
                started = perf_counter()
                overlay.fly(icon, QPointF(100, 240), QPointF(1350, 350), 0., 2.)
                tick = QTimer(overlay)
                tick.setTimerType(Qt.PreciseTimer)
                def animate():
                    overlay.step(perf_counter()-started)
                    carrier.cover()
                    carrier.set_extra(overlay.bounds())
                tick.timeout.connect(animate)
                tick.start(16)
                result["bunny_wheel"], _ = wheel_sample()
                tick.stop()
                overlay.clear()
                carrier.close()
            if len(sys.argv) > 1:
                dialog.grab().save(sys.argv[1])
            from twobyteasr.glossary.glossary_hub_ui import HubPanel
            patch.setattr(HubPanel, "load", lambda *_args, **_kwargs: None)
            dialog.show_page("hub")
            panel = dialog.hub_panel
            panel.entries = [dict(id=f"local-{i}", game=f"游戏词库 {i}", title=f"词库 {i}",
                                  version="1", note="离线目录样本", term_count=125) for i in range(40)]
            panel._render()
            QTest.qWait(100)
            hub_bar = panel.scroll.verticalScrollBar()
            hub_times = []
            for i in range(1, 41):
                start = perf_counter()
                hub_bar.setValue(hub_bar.maximum()*i//40)
                APP.processEvents()
                hub_times.append((perf_counter()-start)*1000)
            result["hub"] = stats(hub_times)
            assert len(panel.cards) == 40 and hub_bar.maximum() > 0
            print(json.dumps(result), flush=True)
        finally:
            fixture.close()


if __name__ == '__main__':
    main()
