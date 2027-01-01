"""On a private Windows desktop, inspect recognition choices under controlled hardware probes.

Only the probe is replaced. No model, download or upload is started. Pass --output <new folder under tmp>.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def audit(output):
    from twobyteasr.test_isolation import install_pytest_network_guard, require_isolated_paths
    require_isolated_paths("recognition-hardware")
    install_pytest_network_guard()
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox
    from capture_process_window import print_window, visible_windows
    from tests.test_hardware_route_visibility import simulated, wait_for_probe
    from twobyteasr.app import guided_setup_dialog, quick_setup
    from twobyteasr.design.theme_manager import apply_application_theme

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "windows"
    apply_application_theme(app, "warm")
    records = dict(platform=app.platformName(), inventory="simulated", screenshots={})

    def capture(dialog, name, controls):
        assert QTest.qWaitForWindowExposed(dialog, 2500)
        QTest.qWait(300)
        hwnd = int(dialog.winId())
        bounds = dict(visible_windows({os.getpid()}))[hwnd]
        image = print_window(hwnd, bounds)
        assert image.getcolors(48) is None
        image.save(output / f"{name}.png")
        entry = records["screenshots"][name] = dict(hwnd=hwnd, labels={}, size=image.size)
        for key, label in controls.items():
            assert label.isVisible() and label.text()
            pt, ratio = label.mapToGlobal(QPoint(0, 0)), dialog.devicePixelRatioF()
            x, y = round(pt.x()*ratio)-bounds[0], round(pt.y()*ratio)-bounds[1]
            box = (x, y, x + round(label.width()*ratio), y + round(label.height()*ratio))
            assert x >= 0 and y >= 0 and box[2] <= image.width and box[3] <= image.height, (name, key, box, image.size)
            assert label.heightForWidth(label.width()) <= label.height(), (name, key, "clipped label")
            if key == "action":
                assert label.fontMetrics().horizontalAdvance(label.text()) + 12 <= label.width(), (name, "clipped button")
            cropped = image.crop(box)
            assert cropped.getcolors(6) is None, (name, key, "missing ink")
            if key == "body":
                dark, light = cropped.convert("L").getextrema()
                assert light-dark >= 120, (name, "low contrast", dark, light)
            cropped.save(output / f"{name}-{key}.png")
            entry["labels"][key] = dict(text=label.text(), bounds=box,
                                         needed=label.heightForWidth(label.width()), height=label.height())

    def check_warning(dialog, assessment, name, key="moss"):
        def inspect():
            warning = app.activeModalWidget()
            assert isinstance(warning, QMessageBox)
            try:
                capture(warning, name, {"body": warning.findChild(QLabel, "qt_msgbox_label")})
                image = warning.grab().toImage()
                assert image.save(str(output/f"{name}-qt.png"))
                assert image.pixelColor(110, 35).alpha() == 255
                records["screenshots"][name]["opaque"] = True
            finally:
                warning.reject()

        QTimer.singleShot(140, inspect)
        if assessment is None:
            assert not dialog._confirm_vram([key])
        else:
            assert dialog._ask_vram(assessment) == "cancel"
        assert records["screenshots"][name]["opaque"]

    scenarios = {"amd": simulated("AMD Radeon RX 6800"), "intel": simulated("Intel(R) Arc(TM) A750 Graphics"),
                 "low": simulated("NVIDIA GeForce GTX 1050", "ready", 2048),
                 "runtime": simulated("NVIDIA GeForce RTX 4060", "cpu_torch", 8192), "failed": None,
                 "ready": simulated("NVIDIA GeForce RTX 3090", "ready", 24576)}
    release = threading.Event()

    def slow_probe():
        release.wait(12)
        return scenarios["low"]

    with patch.object(quick_setup, "_check_cuda", slow_probe), patch.object(guided_setup_dialog, "detect_cuda_runtime", slow_probe):
        quick = quick_setup.QuickSetupDialog(plan_keys=["local", "cloud", "light"], spoken="zh",
                                            size_of=lambda values: guided_setup_dialog.GuidedSetupDialog.estimate_size(*values))
        guide = guided_setup_dialog.GuidedSetupDialog()
        try:
            quick.show()
            quick.select("local")
            guide.show()
            assert not quick.go_button.isEnabled() and not guide.install_button.isEnabled()
            quick.go_button.click()
            guide.install_button.click()
            assert not quick.backends and not guide.auto_download
            capture(quick, "quick-pending", {"action": quick.go_button, "detail": quick.cards["local"].status})
            capture(guide, "guide-pending", {"action": guide.install_button, "detail": guide.gpu_info})
            quick.select("light")
            guide._apply_preset("online")
            assert quick.go_button.isEnabled() and guide.install_button.isEnabled()
            release.set()
            wait_for_probe(quick)
            wait_for_probe(guide)
        finally:
            release.set()
            for window in (quick, guide):
                window.close()
                window.deleteLater()
            QTest.qWait(80)
    for name, status in scenarios.items():
        with patch.object(quick_setup, "_check_cuda", return_value=status):
            dialog = quick_setup.QuickSetupDialog(plan_keys=["local", "cloud", "light"], spoken="zh",
                                                   size_of=lambda values: guided_setup_dialog.GuidedSetupDialog.estimate_size(*values))
            try:
                dialog.show()
                dialog.select("local")
                wait_for_probe(dialog)
                assert dialog.choice == "local" and not dialog.api_preset and not dialog.backends
                assert dialog.cloud_backends()[1] == ("local" if name == "ready" else "qwen_aligner")
                capture(dialog, name, dict(local=dialog.cards["local"].status, cloud=dialog.cards["cloud"].status,
                                           route=dialog.spoken_advice, action=dialog.go_button))
                if name == "low":
                    check_warning(dialog, dialog._local_vram()[1], "quick-warning")
                dialog.select("light")
                assert dialog.choice == "light" and dialog.go_button.isEnabled()
            finally:
                dialog.close()
                dialog.deleteLater()
                QTest.qWait(70)

        if name in ("intel", "low", "failed"):
            with patch.object(guided_setup_dialog, "detect_cuda_runtime", return_value=status):
                dialog = guided_setup_dialog.GuidedSetupDialog()
                try:
                    dialog.show()
                    wait_for_probe(dialog)
                    assert dialog.selected_backends() == dialog.PRESETS["quality"]
                    capture(dialog, f"guide-{name}", {"detail": dialog.gpu_info})
                    if name == "intel":
                        check_warning(dialog, dialog._vram_assessment(), "guide-warning")
                    dialog._apply_preset("light")
                    assert not dialog.auto_download and dialog.selected_backends() == dialog.PRESETS["light"]
                    if name == "intel":
                        capture(dialog, "guide-cpu", {"detail": dialog.gpu_info})
                    elif name == "low":
                        dialog.primary_combo.setCurrentIndex(dialog.primary_combo.findData("funasr_nano"))
                        assert "不会自动改用 CPU" in dialog.gpu_info.text()
                        capture(dialog, "guide-optional-low", {"detail": dialog.gpu_info})
                        dialog._cuda_probe_ready(scenarios["runtime"])
                        assert dialog._vram_assessment() is None
                        capture(dialog, "guide-cpu-torch", {"detail": dialog.gpu_info})
                finally:
                    dialog.close()
                    dialog.deleteLater()
                    QTest.qWait(70)
    from twobyteasr.local_models import model_workshop
    from twobyteasr.system import vram_check
    inventory = vram_check.inventory_from_cuda_status(scenarios["amd"])
    with patch.object(model_workshop, "installed_model_keys", return_value=set()):
        for case in ("warm", "cinema", "pending", "failed", "optional-low"):
            apply_application_theme(app, "cinema" if case == "cinema" else "warm")
            release = threading.Event()

            def read_inventory():
                if case == "pending":
                    release.wait(10)
                if case == "failed":
                    raise OSError("controlled check failure")
                if case == "optional-low":
                    return vram_check.inventory_from_cuda_status(scenarios["low"])
                return inventory

            with patch.object(vram_check, "read_gpu_inventory", read_inventory):
                page = model_workshop.ModelWorkshopPage(ROOT, {"models": {}})
                try:
                    page.resize(1280, 900)
                    page.show()
                    if case != "pending":
                        for _ in range(150):
                            if page._vram_job is None:
                                break
                            QTest.qWait(10)
                        assert page._vram_job is None
                    check_warning(page, None, f"workshop-{case}", "glm_asr_nano" if case == "optional-low" else "moss")
                    body = records["screenshots"][f"workshop-{case}"]["labels"]["body"]["text"]
                    expected = {"pending": "正在检查", "failed": "检查失败", "optional-low": "不会自动改用 CPU"}
                    assert expected.get(case, "AMD") in body
                    assert page._confirm_vram(["mfa_aligner" if case == "optional-low" else "sensevoice"])
                finally:
                    release.set()
                    page.close()
                    page.deleteLater()
                    QTest.qWait(80)
    (output/"verified.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf8")


def main():
    from isolated_windows_desktop import run_on_desktop
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--child", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    if "tmp" not in output.parts:
        parser.error("Use a new folder under tmp")
    if args.child:
        if Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() != output/"isolated":
            parser.error("Unexpected data root")
        audit(output)
        return 0
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(output/"isolated"), QT_QPA_PLATFORM="windows",
               QT_SCALE_FACTOR="1", QT_ENABLE_HIGHDPI_SCALING="0")
    return run_on_desktop([sys.executable, "-X", "utf8", __file__, "--output", output, "--child"],
                          cwd=ROOT, env=env, output=output, timeout=120)


if __name__ == "__main__":
    raise SystemExit(main())
