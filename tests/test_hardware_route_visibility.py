"""Recognition readiness is separate from display, encoding and Vulkan availability."""
from dataclasses import replace
from types import SimpleNamespace
import subprocess
import threading

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.app import guided_setup_dialog, quick_setup
from twobyteasr.system import hardware, vram_check


def simulated(card, code="gpu_or_driver_missing", memory=0):
    """Only NVIDIA compute devices occupy gpu_name. A display-only card has no CUDA memory."""
    display = (card,) if card.startswith(("AMD", "Intel")) else ()
    return hardware.CudaRuntimeStatus(code == "ready", code, "", "", "" if display else card, memory,
                                      display_adapters=display)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_for_probe(dialog):
    for _ in range(200):
        if dialog._cuda_answered:
            return
        QTest.qWait(15)
    raise AssertionError("CUDA check did not finish")


@pytest.fixture
def win(monkeypatch):
    for module in (quick_setup, guided_setup_dialog, vram_check):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))


@pytest.mark.parametrize("name", ["AMD Radeon RX 6800", "Intel(R) Arc(TM) A750 Graphics"])
def test_display_adapters_never_turn_into_cuda_devices(monkeypatch, win, name):
    monkeypatch.setattr(hardware, "_visible_nvidia_gpu", lambda: ("", 0))
    monkeypatch.setattr(hardware, "_nvidia_driver_version", lambda: "")
    monkeypatch.setattr(hardware, "windows_display_adapters", lambda: (name,))
    monkeypatch.setattr(vram_check, "_nvidia_smi", lambda: "")
    for imported in (True, False):
        result = hardware.detect_cuda_runtime(dict(imported=imported, usable=False))
        assert not result.ready and result.gpu_name == "" and name in result.summary
        assert not vram_check.can_prepare_cuda(result)
        for inventory in (vram_check.inventory_from_cuda_status(result), vram_check.read_gpu_inventory(refresh=True)):
            assert inventory.name == name and inventory.status == "no_nvidia"
            assert quick_setup.cloud_timeline(inventory) == "qwen_aligner"
            for key, mode in (("sensevoice", "cpu_only"), ("moss", "no_nvidia")):
                assessment = vram_check.assess([key], inventory)
                assert assessment.level == mode
                _, body = vram_check.warning_text(assessment)
                assert name in body and "CPU" in body and "Vulkan" in body
                assert "API Key" in body and "上传音频" in body


def test_a_failed_probe_is_not_a_new_install_or_a_cuda_device(monkeypatch, win):
    monkeypatch.setattr(hardware.shutil, "which", lambda tool: tool)
    monkeypatch.setattr(hardware, "run_hidden_subprocess",
                        lambda *a, **kw: subprocess.CompletedProcess([], 9, "NVIDIA error, 8192", ""))
    assert hardware._visible_nvidia_gpu() == ("", 0)
    monkeypatch.setattr(hardware, "_visible_nvidia_gpu", lambda: ("NVIDIA RTX", 12000))
    monkeypatch.setattr(hardware, "_nvidia_driver_version", lambda: "621.47")
    failed = hardware.detect_cuda_runtime(dict(imported=False, probe_failed=True, error="timeout"))
    assert failed.code == "probe_failed" and not vram_check.can_prepare_cuda(failed)
    for status in (failed, simulated("NVIDIA RTX", "cpu_torch", 12000), None):
        inventory = vram_check.inventory_from_cuda_status(status)
        assert quick_setup.cloud_timeline(inventory) == "qwen_aligner"
    fresh = hardware.detect_cuda_runtime(dict(imported=False))
    assert fresh.code == "torch_missing" and vram_check.can_prepare_cuda(fresh)
    assert quick_setup.cloud_timeline(vram_check.inventory_from_cuda_status(fresh)) == "local"
    assert vram_check.inventory_from_cuda_status(replace(fresh, memory_mb="N/A")).status == "unknown"


@pytest.mark.parametrize("status, word, timeline, local", [
    (simulated("AMD Radeon RX 6800"), "AMD", "qwen_aligner", False),
    (simulated("Intel Arc A750", "torch_missing"), "Intel", "qwen_aligner", False),
    (simulated("RTX 4060", "cpu_torch", 8192), "PyTorch", "qwen_aligner", False),
    (simulated("RTX 2060", "ready", 2048), "2.0 GB", "qwen_aligner", True),
    (simulated("RTX 2060", "ready", 6144), "6.0 GB", "local", True),
    (simulated("RTX 3090", "ready", 24576), "RTX 3090", "local", True),
    (None, "检查失败", "qwen_aligner", False),
])
def test_automatic_timeline_and_explicit_offline_choice(app, win, monkeypatch, status, word, timeline, local):
    monkeypatch.setattr(quick_setup, "_check_cuda", lambda: status)
    dialog = quick_setup.QuickSetupDialog(plan_keys=["local", "cloud", "light"], spoken="zh")
    try:
        dialog.select("local")
        wait_for_probe(dialog)
        assert dialog.choice == "local" and dialog.backends is None and dialog.api_preset == ""
        assert dialog.cards["local"].isEnabled() is local and dialog.go_button.isEnabled() is local
        assert word in dialog.cards["local"].status.text()
        assert dialog.cloud_backends()[1] == timeline
        if timeline != "local":
            assert "Qwen3" in dialog.cards["cloud"].line.text()
        if not local:
            dialog._go()
            assert dialog.backends is None and dialog.api_preset == ""
        dialog.select("light")
        dialog._go()
        assert dialog.backends == ("sensevoice", "off", "off") and dialog.api_preset == ""
    finally:
        dialog.close()
        dialog.deleteLater()
        QTest.qWait(20)


def test_guided_setup_says_which_models_need_cuda_and_keeps_the_selection(app, win, monkeypatch):
    monkeypatch.setattr(guided_setup_dialog, "detect_cuda_runtime", lambda: simulated("Intel UHD Graphics"))
    dialog = guided_setup_dialog.GuidedSetupDialog()
    try:
        wait_for_probe(dialog)
        assert dialog.selected_backends() == dialog.PRESETS["quality"]
        assert "Intel" in dialog.gpu_info.text() and "CPU" in dialog.gpu_info.text()
        assert "Vulkan" in dialog.gpu_info.toolTip()
        dialog._apply_preset("light")
        assert "CPU" in dialog.gpu_info.text() and dialog.gpu_info.objectName() == "statusGood"
        assert not dialog.auto_download
    finally:
        dialog.close()
        dialog.deleteLater()
        QTest.qWait(20)


def test_an_offline_choice_is_never_replaced_with_an_upload_even_if_no_light_card(app, win, monkeypatch):
    monkeypatch.setattr(quick_setup, "_check_cuda", lambda: simulated("AMD Radeon"))
    dialog = quick_setup.QuickSetupDialog(compare=True, current="local", plan_keys=["local", "cloud"], spoken="zh")
    try:
        wait_for_probe(dialog)
        assert dialog.choice == "local" and not dialog.go_button.isEnabled()
        assert "Vulkan" in dialog.spoken_advice.text()
        dialog._go()
        assert dialog.backends is None and dialog.api_preset == ""
        dialog.select("cloud")
        assert dialog.go_button.isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()
        QTest.qWait(20)


def test_low_memory_choice_requires_explicit_approval_and_keeps_local_when_requested(app, win, monkeypatch):
    monkeypatch.setattr(quick_setup, "_check_cuda", lambda: simulated("GeForce", "ready", 2048))
    monkeypatch.setattr(vram_check, "_ACKNOWLEDGED", set())
    dialog = quick_setup.QuickSetupDialog(plan_keys=["local", "cloud", "light"], spoken="zh")
    try:
        wait_for_probe(dialog)
        dialog.select("local")
        assert "4 GB" in dialog.cards["cloud"].status.text()
        monkeypatch.setattr(dialog, "_ask_vram", lambda assessment: "cancel")
        dialog._go()
        assert dialog.backends is None and dialog.api_preset == ""
        monkeypatch.setattr(dialog, "_ask_vram", lambda assessment: "keep")
        dialog._go()
        assert dialog.backends == ("moss", "local", "local") and dialog.api_preset == ""
    finally:
        dialog.close()
        dialog.deleteLater()
        QTest.qWait(20)


def test_runtime_failure_reports_the_reason_instead_of_promising_the_card_is_usable(win):
    for code, word in (("cpu_torch", "CPU"), ("driver_torch_mismatch", "驱动"),
                       ("gpu_arch_unsupported", "执行 CUDA")):
        status = simulated("RTX 4070", code, 12000)
        inventory = vram_check.inventory_from_cuda_status(status)
        assert quick_setup.cloud_timeline(inventory) == "qwen_aligner"
        assessment = vram_check.assess(["moss"], inventory)
        assert assessment.warn
        assert word in vram_check.warning_text(assessment)[1]


@pytest.mark.parametrize("status", [simulated("RTX 4060", "cpu_torch", 8192), simulated("GTX 1050", "ready", 2048)])
def test_pending_probe_cannot_be_bypassed_by_a_fast_click(app, win, monkeypatch, status):
    release = threading.Event()

    def slow():
        release.wait(8)
        return status

    monkeypatch.setattr(quick_setup, "_check_cuda", slow)
    monkeypatch.setattr(guided_setup_dialog, "detect_cuda_runtime", slow)
    monkeypatch.setattr(vram_check, "read_gpu_inventory", lambda: pytest.fail("no inventory call on the GUI thread"))
    monkeypatch.setattr(vram_check, "_ACKNOWLEDGED", set())
    quick = quick_setup.QuickSetupDialog(plan_keys=["local", "cloud", "light"], spoken="zh")
    guide = guided_setup_dialog.GuidedSetupDialog()
    asked = []
    for window in (quick, guide):
        monkeypatch.setattr(window, "_ask_vram", lambda check: asked.append(check.level) or "cancel")
    try:
        quick.select("local")
        assert "正在检查" in quick.go_button.text() and not quick.go_button.isEnabled()
        assert "正在检查" in guide.install_button.text() and not guide.install_button.isEnabled()
        quick.go_button.click()
        quick._go()
        guide.install_button.click()
        guide._accept_install()
        assert not quick.backends and not guide.auto_download and not asked
        for key in ("light", "cloud"):
            quick.select(key)
            guide._apply_preset("online" if key == "cloud" else "light")
            assert quick.go_button.isEnabled() and guide.install_button.isEnabled()
        assert quick.cloud_backends()[1] == "qwen_aligner"
        quick.select("local")
        guide._apply_preset("quality")
        release.set()
        wait_for_probe(quick)
        wait_for_probe(guide)
        assert guide.install_button.isEnabled()
        guide._accept_install()
        assert not guide.auto_download
        quick._go()
        assert not quick.backends
        if status.code == "cpu_torch":
            assert not quick.go_button.isEnabled() and asked == ["no_nvidia"]
        else:
            assert quick.go_button.isEnabled() and asked == ["insufficient", "insufficient"]
    finally:
        release.set()
        for window in (quick, guide):
            window.close()
            window.deleteLater()
        QTest.qWait(30)


def test_cpu_capable_guide_uses_the_actual_device_0_result_and_does_not_claim_oom_recovery(app, win, monkeypatch):
    monkeypatch.setattr(hardware, "_visible_nvidia_gpu", lambda: ("Large secondary", 24576))
    monkeypatch.setattr(hardware, "_nvidia_driver_version", lambda: "621.47")
    status = hardware.detect_cuda_runtime(dict(imported=True, usable=True, gpu_name="Small primary", memory_mb=2048))
    monkeypatch.setattr(guided_setup_dialog, "detect_cuda_runtime", lambda: status)
    dialog = guided_setup_dialog.GuidedSetupDialog()
    try:
        wait_for_probe(dialog)
        dialog._apply_preset("light")
        dialog.primary_combo.setCurrentIndex(dialog.primary_combo.findData("funasr_nano"))
        assert dialog.install_button.isEnabled() and "Small primary" in dialog.gpu_info.text()
        assert "不会自动改用 CPU" in dialog.gpu_info.text()
        dialog._cuda_probe_ready(simulated("Small primary", "cpu_torch", 2048))
        assert dialog._vram_assessment() is None and dialog.gpu_info.objectName() == "statusGood"
    finally:
        dialog.close()
        dialog.deleteLater()
        QTest.qWait(20)


def test_macos_has_its_own_route():
    assert quick_setup.cloud_timeline(platform="darwin", apple_silicon=True) == "mlx_qwen_aligner"
    assert quick_setup.cloud_timeline(platform="darwin", apple_silicon=False) == "off"
