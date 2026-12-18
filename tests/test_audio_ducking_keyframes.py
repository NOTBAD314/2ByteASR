"""Audio automation: real PCM, timeline undo and a one-hour analysis budget."""
import subprocess
from time import perf_counter, sleep
from types import SimpleNamespace
import wave

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.audio_export import compile_audio_mix
from twobyteasr.media.vocal_studio_bridge import media_tool
from twobyteasr.playback.audio_ducking import DuckingSettings, ducking_curve, window_power
from twobyteasr.playback.audio_engine import build_audio_decode_command
from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.timeline.audio_keyframes import (GainCurve, Keyframe, edit_keyframe_command,
                                                 replace_curve_command, track_curve)
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def project(tmp_path):
    source = tmp_path / 'constant.wav'
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(np.tile(np.array([8192, -4096], '<i2'), 48000).tobytes())
    project = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=1000))
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    project.audio_tracks[0].locked = False
    return project


def test_rms_uses_energy_not_channel_sum_and_keeps_partial_tail():
    sound = np.tile(np.array([16384, -16384], np.int16), (23, 1))
    assert window_power(sound, 10) == pytest.approx([.25] * 3)
    assert window_power(sound.astype(np.float32) / 32768, 10) == pytest.approx([.25] * 3)
    assert not len(window_power(sound[:0], 10))


def test_attack_hold_release_and_threshold():
    signal = np.full(1000, .01, dtype=np.float32)
    settings = DuckingSettings(-20, 12, 40, 100, 30, 10)
    assert not ducking_curve(signal, 1000, settings).points
    signal[100:300] = .5
    curve = ducking_curve(signal, 1000, settings, start_ms=1000)
    assert [curve.at(1000 + time) for time in (0, 100, 120, 140, 330, 380, 430)] == pytest.approx([0, 0, -6, -12, -12, -6, 0])
    signal[360:500] = .5
    curve = ducking_curve(signal, 1000, settings)
    assert [curve.at(time) for time in (330, 360, 400, 530, 630)] == pytest.approx([-12, -8.4, -12, -12, 0])
    signal[301:360] = .5
    assert ducking_curve(signal, 1000, settings).at(350) == -12
    instant = ducking_curve(signal, 1000, DuckingSettings(-20, 12, 0, 0, 0, 10))
    assert [instant.at(time) for time in (99, 100, 499, 500)] == [0, -12, -12, 0]
    with pytest.raises(ValueError):
        DuckingSettings(attack_ms=-1)


def test_keyframe_editing_is_undoable_and_separate_from_duck(project, app):
    stack = QUndoStack()
    curve = GainCurve((Keyframe(100, 0, 'smooth'), Keyframe(200, -16, 'hold'), Keyframe(300, -4)))
    assert [curve.at(time) for time in (0, 125, 150, 175, 200, 299, 300, 500)] == [0, -2.5, -8, -13.5, -16, -16, -4, -4]
    stack.push(replace_curve_command(project, 'A1', 'duck', curve, settings={'depth_db': 16}))
    first = Keyframe(245, -4)
    stack.push(edit_keyframe_command(project, 'A1', point=first))
    stack.push(edit_keyframe_command(project, 'A1', previous_ms=245, point=Keyframe(280, -9)))
    with pytest.raises(ValueError):
        edit_keyframe_command(project, 'A1', point=Keyframe(280, -6))
    stack.push(edit_keyframe_command(project, 'A1', previous_ms=280))
    assert not track_curve(project, 'A1').points
    stack.undo(); stack.undo()
    assert track_curve(project, 'A1').points == (first,)
    reopened = SubtitleProject.from_dict(project.to_dict())
    assert track_curve(reopened, 'A1', 'duck') == curve
    assert track_curve(reopened, 'A1').points == (first,)
    stack.undo(); stack.undo()
    assert 'audio_keyframes' not in project.studio_state
    stack.redo()
    assert track_curve(project, 'A1', 'duck') == curve


@pytest.mark.parametrize('start,dense', [(0, False), (237, False), (311, True)])
def test_seek_preview_export_have_same_sample_clock(project, app, start, dense):
    manual = (GainCurve(tuple(Keyframe(index * 3, -4. * (index % 3), 'smooth') for index in range(301))) if dense else
              GainCurve((Keyframe(0, 0, 'smooth'), Keyframe(400, -12), Keyframe(950, 0))))
    duck = GainCurve((Keyframe(0, 0), Keyframe(220, -9, 'hold'), Keyframe(600, -9), Keyframe(900, 0)))
    for kind, curve in (('manual', manual), ('duck', duck)):
        replace_curve_command(project, 'A1', kind, curve).redo()
    graph = capture_audio_graph(project)
    layer, = preview_audio_layers(graph, start)
    ffmpeg = str(media_tool('ffmpeg'))
    duration = 600
    preview = build_audio_decode_command(ffmpeg, layer['source_path'], source_ms=layer['source_ms'], rate=1.,
        project_ms=start, source_out_ms=start+duration, audio_envelopes=layer['audio_envelopes'], pcm_format='f32le')
    job = SimpleNamespace(start_seconds=start / 1000, duration_seconds=duration / 1000)
    inputs, filters, label = compile_audio_mix(ffmpeg, job, graph['segments'], input_offset=0, audio_only=True, audio_verified=True)
    export = [ffmpeg, '-v', 'error', '-nostdin', *inputs, '-filter_complex', ';'.join(filters), '-map', label,
              '-f', 'f32le', '-ac', '2', '-ar', '48000', 'pipe:1']
    if dense:
        assert '/exprs=' in preview[preview.index('-af') + 1]
    def decode(command):
        output = subprocess.run(command, capture_output=True, timeout=15)
        assert output.returncode == 0, output.stderr.decode(errors='replace')
        return np.frombuffer(output.stdout, '<f4').reshape(-1, 2)
    audition, exported = decode(preview), decode(export)
    assert audition.shape == exported.shape == (duration * 48, 2)
    assert np.max(np.abs(audition - exported)) < 2e-6
    for sample in (0, 15, 1001, 5321, 13777, 24567):
        time_ms = start + sample / 48
        amplitude = 10 ** ((manual.at(time_ms) + duck.at(time_ms)) / 20)
        assert audition[sample] == pytest.approx([.25 * amplitude, -.125 * amplitude], abs=2e-6)


@pytest.mark.parametrize('rate,channels', [(16000, 1), (16000, 2), (48000, 1)])
def test_hour_of_real_pcm_under_200ms(rate, channels):
    signal = np.full((3600, rate, channels), .25, np.float32)
    signal[:, :rate // 2] = .0
    samples = signal.reshape(-1, channels)
    started = perf_counter()
    curve = ducking_curve(samples, rate)
    elapsed = perf_counter() - started
    print(f'{rate} Hz, {channels} channels, one hour RMS + automation: {elapsed * 1000:.1f} ms')
    assert elapsed < .2
    assert curve.at(500) == 0 and curve.at(570) == -14 and curve.at(3599570) == -14



def test_toolbar_range_binding_ducking_and_drag_undo(project, app, monkeypatch, tmp_path):
    import shutil
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget
    from twobyteasr.media import vocal_studio_bridge as bridge
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    from twobyteasr.studio.toolbar_audio_buttons import LoudnessButton

    asset = project.media_pool[0]
    with wave.open(asset.canonical_source, 'wb') as stream:
        stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        pcm = np.zeros((48000, 2), '<i2'); pcm[9600:24000] = [16384, -16384]
        stream.writeframes(pcm.tobytes())
    project.audio_tracks.append(AudioTrack('BGM', '背景音乐', [AudioClip('bed', asset.asset_id, 0, 1000, 0, 1000)]))
    page = QWidget(); page.project = project; page.undo_stack = QUndoStack(page)
    page.project_path = tmp_path / 'mix.2byteproj'
    runtime = bridge.Runtime(tmp_path, tmp_path, tmp_path, {'extract': 'vocal-studio'}, {}, {'extract': 'local-fixture'})
    monkeypatch.setattr(bridge, 'discover', lambda **kwargs: runtime)
    from twobyteasr.media import vocal_model_download, vocal_studio_install
    monkeypatch.setattr(vocal_studio_install, 'offered', lambda: False)        # nothing to download on any computer
    monkeypatch.setattr(vocal_model_download, 'offered', lambda: False)
    monkeypatch.setattr(bridge, 'separate_pcm', lambda runtime, source, frames, mode, output, work, control:
                        shutil.copyfile(source, output / 'input_audio.wav'))
    button = LoudnessButton(page, page); actions = button.menu().actions()
    def finish(panel):
        deadline = perf_counter() + 12
        while panel.job is not None and perf_counter() < deadline:
            app.processEvents(); sleep(.015)
        assert panel.job is None, panel.status.text()
    try:
        actions[0].trigger(); panel = page._vocal_mix_dialog; app.processEvents()
        assert panel.tabs.currentIndex() == 0 and panel.mode.count() == 6 and panel.mode.currentData() == 'extract'
        panel.set_range(200, 800)
        panel.separate_button.click(); finish(panel)
        assert panel.bind_button.isEnabled(), panel.status.text()
        panel.bind_button.click(); finish(panel)
        assert len(project.audio_tracks) == 3, panel.status.text()
        clip, = project.audio_tracks[-1].clips
        assert (clip.timeline_in_ms, clip.timeline_out_ms) == (200, 800)
        panel.undo(); assert len(project.audio_tracks) == 2
        actions[1].trigger(); assert page._vocal_mix_dialog is panel and panel.tabs.currentIndex() == 1
        assert panel.target.currentData() == 'BGM' and panel.apply_duck.isEnabled()
        panel.apply_duck.click(); finish(panel)
        curve = track_curve(project, 'BGM', 'duck')
        assert curve.at(100) == 0 and curve.at(300) == -14, panel.status.text()
        panel.kind.setCurrentIndex(0); panel.point_time.setValue(250); panel.point_db.setValue(-6.)
        panel.add_point.click(); app.processEvents(); editor = panel.editor
        start = editor.position(250, -6.).toPoint(); dest = editor.position(740, -12.).toPoint()
        QTest.mousePress(editor, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(editor, dest); QTest.mouseRelease(editor, Qt.MouseButton.LeftButton, pos=dest)
        moved, = track_curve(project, 'BGM').points
        assert abs(moved.time_ms - 740) <= 3 and abs(moved.db + 12) < 1
        QTest.keyClick(editor, Qt.Key.Key_Delete); assert not track_curve(project, 'BGM').points
        panel.undo(); assert track_curve(project, 'BGM').points == (moved,)
        panel.undo(); assert track_curve(project, 'BGM').points == (Keyframe(250, -6),)
        assert track_curve(project, 'BGM', 'duck') == curve
    finally:
        if getattr(page, '_vocal_mix_dialog', None): page._vocal_mix_dialog.reject()
        page.close(); page.deleteLater()
