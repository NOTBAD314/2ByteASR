import json
import time

from PySide6.QtWidgets import QApplication
from twobyteasr.exports import studio_render as render


def test_changed_driver_and_aged_software_only_result_trigger_scan(tmp_path, monkeypatch):
    binary = tmp_path/'ffmpeg.exe'
    binary.write_bytes(b'synthetic')
    path = tmp_path/'encoders.json'
    monkeypatch.setattr(render, '_capability_cache_path', lambda: path)
    device = ['gpu-driver-1']
    monkeypatch.setattr(render, '_encoder_devices', lambda: device, raising=False)
    data = dict(schema=render.CAPABILITY_SCHEMA, ffmpeg=render._ffmpeg_signature(binary),
                devices=list(device), scanned_at=time.time(), available_by_codec={'h264':['libx264']})
    path.write_text(json.dumps(data))
    assert render.load_encoder_capabilities(binary) == data
    device[0] = 'gpu-driver-2'
    assert render.load_encoder_capabilities(binary) is None
    data.update(devices=list(device), scanned_at=time.time()-86400)
    path.write_text(json.dumps(data))
    assert render.load_encoder_capabilities(binary) is None


def test_export_page_requests_scan_and_refreshes_choices(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui as ui
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    app = QApplication.instance() or QApplication([])
    calls = []
    def scan(path, **options):
        calls.append(options)
    monkeypatch.setattr(render, 'start_encoder_capability_scan', scan)
    monkeypatch.setattr(ui, 'load_encoder_capabilities', lambda _: None)
    from twobyteasr.exports import cuda_effect_route
    monkeypatch.setattr(cuda_effect_route,'prewarm',lambda *_: None)
    source = tmp_path/'film.mp4'
    source.touch()
    page = ui.StudioExportWorkspace(SubtitleProject(StudioMedia(str(source),duration_ms=3000,width=320,height=180)), '')
    try:
        page.show()
        app.processEvents()
        assert len(calls)==1
        calls[0]['on_ready'](dict(available_by_codec={'h264':['h264_nvenc','libx264']}))
        app.processEvents()
        assert page.encoder.findData('h264_nvenc')>=0 and page._resolved_encoder()=='h264_nvenc'
        assert not page.grab().isNull()
    finally:
        page.close()


def test_shutdown_interrupts_live_driver_and_encoder_probes(monkeypatch):
    import sys
    import threading

    import pytest
    original = render.popen_hidden_subprocess
    launched = []
    cancel = threading.Event()

    def slow_probe(command, **options):
        child = original([sys.executable, "-c", "import time; time.sleep(8)"], **options)
        launched.append(child)
        timer.start()
        return child

    monkeypatch.setattr(render, "popen_hidden_subprocess", slow_probe)
    for probe in (lambda: render._nvidia_driver_info(cancel.is_set),
                  lambda: render.probe_encoder_detail("ffmpeg", "h264_nvenc",
                                                       cancelled=cancel.is_set, include_driver=False)):
        cancel.clear()
        timer = threading.Timer(.3, cancel.set)
        started = time.monotonic()
        try:
            with pytest.raises(InterruptedError):
                probe()
        finally:
            if timer.ident is not None:
                timer.join(1)
        assert time.monotonic() - started < 4
        child = launched[-1]
        assert child.poll() is not None and child.stdout.closed and child.stderr.closed
    assert len(launched) == 2


def test_live_ffmpeg_listing_with_cancellation_enabled():
    import shutil
    import pytest
    binary = shutil.which("ffmpeg")
    if not binary:
        pytest.skip("ffmpeg required")
    assert render._list_encoders(binary, lambda: False) == render.available_encoders(binary)
