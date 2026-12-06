from collections import OrderedDict
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def test_history_first_paint_reads_only_the_matching_memory_index(tmp_path, monkeypatch):
    from twobyteasr.recognition.recognition_history import RecognitionHistoryIndex, RecognitionHistoryPage

    monkeypatch.setattr(RecognitionHistoryIndex, '_warm', OrderedDict())
    path = tmp_path / 'reports.json'
    report = tmp_path / 'one.json'
    entries = {str(report): (123, 456, None, 'incomplete')}
    RecognitionHistoryIndex._remember(path, entries)
    entries.clear()
    read = Mock(side_effect=AssertionError('disk access during GUI seed'))
    monkeypatch.setattr(Path, 'read_text', read)
    page = SimpleNamespace(_index=RecognitionHistoryIndex(path))
    RecognitionHistoryPage._seed_from_index(page)
    assert page._listing == [(report, 123, 456)]
    assert not page._index._loaded
    page._index = RecognitionHistoryIndex(tmp_path / 'other.json')
    RecognitionHistoryPage._seed_from_index(page)
    assert not page._listing
    read.assert_not_called()


def test_large_history_drops_obsolete_warm_snapshot(tmp_path, monkeypatch):
    from twobyteasr.recognition.recognition_history import RecognitionHistoryIndex

    monkeypatch.setattr(RecognitionHistoryIndex, '_warm', OrderedDict())
    path = tmp_path / 'index'
    entries = {str(number): (0, 1, None, None) for number in range(257)}
    RecognitionHistoryIndex._remember(path, {'old': (0, 1, None, None)})
    RecognitionHistoryIndex._remember(path, entries)
    index = RecognitionHistoryIndex(path)
    index.seed()
    assert not index.entries


def test_panel_moves_on_first_image_but_never_advances_an_unpainted_frame():
    from twobyteasr.design.painted_motion import PaintedMotion

    clock = PaintedMotion(160, 16)
    assert clock.first_interval() == pytest.approx(0.1)
    assert clock.step() is None and not clock.finished
    clock.painted()
    assert clock.step() >= 0.1
    assert clock.step() is None


def test_settings_immediate_result_does_not_leave_an_unpainted_backdrop(monkeypatch):
    from PySide6.QtWidgets import QApplication, QDialog, QWidget
    from twobyteasr.design import transitions

    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    dialog = QDialog(owner)
    dialog.SURFACE_MOTION = dialog.UNIFIED_TRANSITION = True
    backdrop = SimpleNamespace(flight_owned=True, alpha=0, set_progress=Mock())
    dialog._modal_backdrop = backdrop
    monkeypatch.setattr(transitions, 'enabled', lambda: True)
    complete = Mock()
    dialog.finished.connect(complete)
    dialog.show()
    controller = SimpleNamespace(_surfaces={}, _close_settings=Mock())
    try:
        assert transitions.DialogMotion.animate_done(controller, dialog, QDialog.DialogCode.Accepted)
        complete.assert_called_once_with(QDialog.DialogCode.Accepted)
        assert not dialog.isVisible()
        controller._close_settings.assert_not_called()
        backdrop.set_progress.assert_called_once_with(0)
    finally:
        owner.close()


def test_seek_reuses_endpoint_but_publishes_only_target_pcm(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.playback.audio_engine import _AudioEngineWorker, _PcmRingDevice

    app = QApplication.instance() or QApplication([])
    worker = _AudioEngineWorker(tmp_path / 'unused')
    sink = worker.sink = Mock()
    device = worker.device = _PcmRingDevice(worker)
    worker._output_spec = SimpleNamespace(bytes_per_second=1000)
    sink.processedUSecs.return_value = 0
    initial = device.reset_stream()
    assert device.append(bytes([4, 1]) * 80, initial, Event(), source_start_ms=0)
    assert worker._publish_stream()
    assert device.readData(100) == bytes([4, 1]) * 50
    sink.processedUSecs.return_value = 40_000
    worker._quiesce_output()
    sink.setVolume.assert_called_with(0.0)
    target = device.reset_stream()
    assert not device.append(b'old!', initial, Event())
    assert device.append(b'new!', target, Event(), source_start_ms=2400)
    worker._quiesce_output()
    assert not worker._publish_stream()
    assert device.readData(4) == b''
    sink.processedUSecs.return_value = 100_000
    assert worker._publish_stream()
    assert device.readData(4) == b'new!'
    assert device.stream_source_start_ms == 2400
    sink.processedUSecs.return_value = 120_000
    assert worker._generation_processed_us() == 20_000
    sink.start.assert_called_once_with(device)
    sink.reset.assert_not_called()
    sink.stop.assert_not_called()
    sink.setVolume.assert_called_with(1.0)


def test_stalled_endpoint_has_bounded_recovery(tmp_path):
    from twobyteasr.playback.audio_engine import _AudioEngineWorker

    worker = _AudioEngineWorker(tmp_path / 'unused')
    sink = worker.sink = Mock()
    worker.device = Mock()
    sink.processedUSecs.return_value = 0
    worker._output_resident = True
    worker._retire_until_us = 100_000
    worker._flush_deadline = 0
    assert worker._publish_stream()
    sink.reset.assert_called_once()
    sink.start.assert_called_once_with(worker.device)
    assert worker._generation_processed_us() == 0


def test_source_ffmpeg_search_never_substitutes_for_a_frozen_binary(tmp_path, monkeypatch):
    import sys
    from twobyteasr.playback import audio_engine
    from twobyteasr.system.platform_media import ffmpeg_tool

    root = tmp_path / 'install'
    bundled = ffmpeg_tool(root=root)
    candidate = tmp_path / bundled.name
    candidate.touch()
    candidate.chmod(0o755)
    monkeypatch.setattr(audio_engine, 'get_runtime_paths', lambda: SimpleNamespace(install_root=root))
    monkeypatch.setenv('PATH', str(tmp_path))
    monkeypatch.setattr(sys, 'frozen', False, raising=False)
    assert audio_engine.studio_ffmpeg_path() == candidate
    monkeypatch.setattr(sys, 'frozen', True)
    assert audio_engine.studio_ffmpeg_path() == bundled


def test_decoder_spawn_error_is_reported_as_decoder_not_endpoint(tmp_path, monkeypatch):
    from PySide6.QtMultimedia import QAudioFormat
    from twobyteasr.playback.audio_engine import AudioOutputSpec, _AudioEngineWorker, _PcmRingDevice
    from twobyteasr.system import processes

    worker = _AudioEngineWorker(tmp_path / 'missing-ffmpeg')
    worker.device = _PcmRingDevice(worker)
    worker._output_spec = AudioOutputSpec(48000, 2, QAudioFormat.SampleFormat.Int16, 2, 's16le')
    worker._ensure_sink = lambda: True
    worker._emit = Mock()
    monkeypatch.setattr(processes, 'popen_hidden_subprocess', Mock(side_effect=FileNotFoundError('missing-ffmpeg')))
    worker._start_decoder('fixture.wav', 25, 1.0)
    worker._emit.assert_called_once_with('DECODER_FAILED')
    assert worker._decoder_eof and worker._decoder_returncode == -1
    assert 'missing-ffmpeg' in worker._decoder_error


def test_cut_bounds_reused_only_after_success_and_within_same_media_epoch(tmp_path):
    from twobyteasr.playback.studio_mpv import MpvController

    executable = tmp_path / 'mpv'
    executable.touch()
    controller = MpvController(executable)
    controller._subtitle_media_ready = True
    controller._post = lambda callback, **kwargs: callback() or True
    controller._send = Mock(return_value={})
    limit = controller._source_out_command(4000)
    assert controller.post_seek(1.0, source_out_ms=4000)
    assert controller.post_seek(2.0, source_out_ms=4000)
    assert [call.args[0] for call in controller._send.call_args_list].count(limit) == 1
    controller._subtitle_binding_epoch += 1
    controller._send.side_effect = [{}, OSError('mpv unavailable')]
    with pytest.raises(OSError):
        controller.post_seek(1.0, source_out_ms=4000)
    controller._send.side_effect = None
    assert controller.post_seek(1.0, source_out_ms=4000)
    assert [call.args[0] for call in controller._send.call_args_list].count(limit) == 3
