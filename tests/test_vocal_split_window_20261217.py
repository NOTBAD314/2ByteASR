"""The vocal-separation window (user's draft B, 2026-12-17): frame the part on the wave, listen, then place it."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import wave
from time import perf_counter, sleep
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QUndoStack, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.media import vocal_studio_bridge as bridge
from twobyteasr.media.vocal_separation_service import stem_loudness
from twobyteasr.playback.stem_audition import StemAudition
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, StudioMedia, SubtitleProject
from twobyteasr.studio.vocal_split_lanes import clock, from_clock, lane_loudness
from twobyteasr.timeline.studio_media_pool import add_media_asset

LEVELS = dict(vocal=.5, other=.25, music=.2, sfx=.1, audio=.6)


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def sound(path, frames, level):
    raw = np.full((frames, 2), int(level * 8388608), '<i4').view(np.uint8).reshape(-1, 4)[:, :3]
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 3, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(raw.tobytes())
    return path


class Output:
    """Stands in for the sound card: takes 10 ms at a time and has always played it."""
    heard = []

    def room(self):
        return 480

    def waiting(self):
        return 0

    def write(self, samples):
        self.heard.append(samples)

    def close(self):
        pass


@pytest.fixture
def page(app, tmp_path, monkeypatch):
    source = sound(tmp_path / 'source.wav', 96000, .6)
    project = SubtitleProject(StudioMedia('', duration_ms=0))
    asset = add_media_asset(project, source, duration_ms=2000, audio_metadata={'has_audio': True}, materialize_audio=False)
    project.audio_tracks.append(AudioTrack('A1', '原声', [AudioClip('one', asset.asset_id, 0, 800, 0, 800),
                                                        AudioClip('two', asset.asset_id, 800, 2000, 800, 2000)]))
    page = QWidget()
    page.project, page.undo_stack, page.project_path = project, QUndoStack(page), tmp_path / 'p.2byteproj'
    hints = page.hints = []
    page._show_studio_hint = hints.append
    runtime = bridge.Runtime(tmp_path, tmp_path, tmp_path, {'fast': 'vocal-studio', 'three': 'vocal-studio'},
                             {'quality': '高质量直播不可用：缺少权重'}, {'fast': 'x', 'three': 'y'})
    monkeypatch.setattr(bridge, 'discover', lambda **options: runtime)
    from twobyteasr.media import vocal_studio_install
    monkeypatch.setattr(vocal_studio_install, 'offered', lambda: False)          # whatever this computer has
    monkeypatch.setattr(vocal_studio_install, 'needs_runtime', lambda: False)

    def separate(runtime, original, frames, mode, output, work, control):
        for role in bridge.ROLES[mode]:
            sound(output / f'input_{role}.wav', frames, LEVELS[role])
    monkeypatch.setattr(bridge, 'separate_pcm', separate)
    from twobyteasr.media import vocal_separation_service as service
    monkeypatch.setattr(service, 'get_runtime_paths', lambda: SimpleNamespace(cache_root=tmp_path / 'cache'))
    Output.heard = []
    yield page
    if getattr(page, '_vocal_mix_dialog', None):
        page._vocal_mix_dialog.reject()
    page.close()


def opened(page, **options):
    from twobyteasr.studio.vocal_separation_ui import open_panel
    window = open_panel(page, **options)
    window.audition.open_output = Output
    QApplication.processEvents()
    return window


def finish(window):
    until = perf_counter() + 20
    while window.job is not None and perf_counter() < until:
        QApplication.processEvents()
        sleep(.01)
    assert window.job is None, window.status.text()


def drag(wave_, start, end):
    y = wave_.height() / 2
    QTest.mousePress(wave_, Qt.LeftButton, Qt.NoModifier, QPointF(start, y).toPoint())
    at = QPointF(end, y)
    wave_.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, at, at, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    QTest.mouseRelease(wave_, Qt.LeftButton, Qt.NoModifier, at.toPoint())


def test_separate_listen_and_place(page):
    window = opened(page)
    assert window.region() == (0, 2000) and not window.play.isEnabled() and not window.bind_button.isVisible()
    assert [lane.name.text() for lane in window.lanes.values()] == ['人声', '背景声']
    window.set_range(500, 1500)
    window.separate_button.click()
    assert window.stop.isVisible() and not window.range_wave.isEnabled()
    finish(window)
    assert window.bind_button.isVisible() and window.bind_button.isEnabled() and window.separate_button.text() == '重新分离'
    assert len(page.project.audio_tracks) == 1                              # nothing is placed by separating
    assert window.stem_sound['vocal'].max() == pytest.approx(.5, abs=.01)
    vocal, other = window.lanes['vocal'], window.lanes['other']
    vocal.solo.click()                                                       # S: only this one, at once
    assert window.audition.playing and Output.heard[-1].max() == pytest.approx(.5, abs=.001)
    assert other.wave.faint and not vocal.wave.faint
    other.solo.click()
    window.audition._fill()
    assert Output.heard[-1].max() == pytest.approx(.75, abs=.001)
    vocal.mute.click()
    window.audition._fill()
    assert Output.heard[-1].max() == pytest.approx(.25, abs=.001)
    assert window.range_wave.playhead >= 500                                 # shown where the sound is in the project
    other.solo.click()
    vocal.solo.click()
    assert not window.audition.playing
    window.bind_button.click()
    finish(window)
    placed = page.project.audio_tracks[1:]
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for track in placed for clip in track.clips] == [(500, 1500)] * 2
    assert not window.bind_button.isEnabled() and '已放进时间轴' in window.status.text()
    window.undo()
    assert len(page.project.audio_tracks) == 1 and window.bind_button.isEnabled()      # still there to place again


def test_the_frame_is_dragged_typed_and_comes_from_the_clicked_sound(page):
    window = opened(page, track_id='A1', clip_ids=('two',))
    wave_ = window.range_wave
    assert window.region() == (800, 2000) and window.range_from.text() == '00:00.8' and window.range_to.text() == '00:02'
    drag(wave_, wave_.x_of(800), wave_.x_of(400))
    assert window.region()[0] == pytest.approx(400, abs=20) and window.region()[1] == 2000
    drag(wave_, wave_.x_of(1000), wave_.x_of(1400))                          # anywhere else: a new frame
    assert window.region() == pytest.approx((1000, 1400), abs=20)
    drag(wave_, wave_.x_of(window.region()[0]), wave_.width() + 50)          # a side never passes the other
    start, end = window.region()
    assert end - start == 100
    QTest.mouseDClick(wave_, Qt.LeftButton, Qt.NoModifier, QPointF(wave_.x_of(300), 20).toPoint())
    assert window.region() == (0, 2000)
    window.range_from.setText('0:00.25')
    window.range_from.editingFinished.emit()
    assert window.region() == (250, 2000)
    window.range_to.setText('0:00.1')                                        # before the start: said, and left
    window.range_to.editingFinished.emit()
    assert window.region() == (250, 2000) and window.status.property('tone') == 'error' and window.range_to.text() == '00:02'


def test_a_short_sound_in_a_long_project_opens_large_enough_to_frame(page):
    track = page.project.audio_tracks[0]
    track.clips.append(AudioClip('far', track.clips[0].asset_id, 0, 2000, 3_600_000, 3_602_000))
    window = opened(page, track_id='A1', clip_ids=('one',))
    wave_ = window.range_wave
    assert window.region() == (0, 800)
    assert wave_.x_of(800) - wave_.x_of(0) > wave_.width() * .5              # not the two pixels it has in the hour
    assert {lane.wave.view for lane in window.lanes.values()} == {wave_.view}

    def wheel(steps, modifiers=Qt.NoModifier):
        at = QPointF(wave_.x_of(400), 20)
        wave_.wheelEvent(QWheelEvent(at, at, QPoint(), QPoint(0, 120 * steps), Qt.NoButton, modifiers, Qt.NoScrollPhase, False))
    x, wide = wave_.x_of(400), wave_.view[1] - wave_.view[0]
    wheel(-1)
    assert wave_.view[1] - wave_.view[0] > wide and window.region() == (0, 800)
    wheel(1)
    assert wave_.x_of(400) == pytest.approx(x, abs=wave_.width() * .1)       # the sound under the pointer stays there
    left = wave_.view[0]
    wheel(-2, Qt.ShiftModifier)
    assert wave_.view[0] > left
    drag(wave_, wave_.x_of(800), wave_.width() + 4000)                       # far past the edge: a small step only
    assert 800 < window.region()[1] <= wave_.view[1] < 4000
    wheel(-200)
    assert wave_.view == (0, 3_602_000)
    window.set_range(3_600_000, 3_602_000)                                   # typed: shown as large again
    assert wave_.x_of(3_602_000) - wave_.x_of(3_600_000) > wave_.width() * .5


def test_only_the_chosen_tab_is_marked(page):
    window = opened(page)
    window.tabs.setCurrentIndex(1)
    assert [button.isChecked() for button in window.tab_buttons.buttons()] == [False, True]


def test_changing_what_is_asked_drops_the_old_result(page):
    window = opened(page)
    window.separate_button.click()
    finish(window)
    window.start_audition()
    assert window.audition.playing
    window.set_range(0, 1000)
    assert not window.audition.playing and not window.audition.stems and not window.stem_sound
    assert not window.bind_button.isVisible() and window.separate_button.text() == '开始分离'
    window.mode.setCurrentIndex(window.mode.findData('three'))
    assert [lane.name.text() for lane in window.lanes.values()] == ['对白', '音乐', '音效']


def test_a_way_that_is_not_installed_says_why(page):
    window = opened(page)
    index = window.mode.findData('quality')
    assert not window.mode.model().item(index).isEnabled()
    assert '缺少权重' in window.mode.itemData(index, Qt.ItemDataRole.ToolTipRole)


@pytest.fixture
def bare(page, tmp_path, monkeypatch):
    """A computer without Vocal Studio and without the model; ``bare.installed`` is what a download changes."""
    from twobyteasr.media import vocal_model_download
    state = SimpleNamespace(installed=False, possible=True, fetched=[], failure=None)

    def discover(**options):
        engines = {'fast': 'htdemucs', 'extract': 'copy'} if state.installed else {'extract': 'copy'}
        reasons = {mode: name + '不可用：未配置此模式模型' for mode, name in bridge.MODES.items() if mode not in engines}
        return bridge.Runtime(tmp_path, tmp_path, tmp_path, engines, reasons, dict.fromkeys(engines, 'x'))

    def fetch(control, report):
        for done in (0, vocal_model_download.SIZE // 2, vocal_model_download.SIZE):
            control.check()
            report('download', done, 'hf-mirror')
            state.fetched.append(done)
        if state.failure:
            raise state.failure
        state.installed = True
    monkeypatch.setattr(bridge, 'discover', discover)
    monkeypatch.setattr(vocal_model_download, 'offered', lambda: state.possible and not state.installed)
    monkeypatch.setattr(vocal_model_download, 'fetch', fetch)
    return state


def listed(window):
    return [window.mode.itemData(index) for index in range(window.mode.count())]


def test_without_vocal_studio_there_is_one_way_to_separate_and_a_button_that_downloads_it(page, bare):
    window = opened(page)
    assert listed(window) == ['fast', 'extract']
    assert window.mode.currentText() == '人声＋背景声'
    assert window.separate_button.isEnabled() and window.separate_button.text() == '下载分离模型（84 MB）'
    assert '不上传' in window.status.text() and not window.status.property('tone')
    window.separate_button.click()
    assert window.stop.isVisible() and window.progress.isVisible()
    finish(window)
    assert bare.fetched[-1] and window.separate_button.text() == '开始分离' and window.separate_button.isEnabled()
    assert '下载好了' in window.status.text()
    window.separate_button.click()
    finish(window)
    assert window.bind_button.isVisible() and window.bind_button.isEnabled()


def test_stems_fit_their_lanes_before_the_source_is_drawn(page):
    window = opened(page)                                                    # this page has no waveform to measure
    window.separate_button.click()
    finish(window)
    tallest = [lane.wave.scale * float(window.stem_sound[role].max()) for role, lane in window.lanes.items()]
    assert max(tallest) == pytest.approx(.95) and min(tallest) == pytest.approx(.475, abs=.01)      # half as loud, half as tall


def test_a_failed_download_can_be_tried_again(page, bare):
    bare.failure = RuntimeError('两个来源都没有成功')
    window = opened(page)
    window.separate_button.click()
    finish(window)
    assert window.status.property('tone') == 'error' and '两个来源' in window.status.text()
    assert window.separate_button.isEnabled() and window.separate_button.text() == '下载分离模型（84 MB）'


def test_the_download_tells_how_far_it_is(page, bare, monkeypatch):
    window = opened(page)
    said = []
    monkeypatch.setattr(window, 'say', lambda text, **options: said.append(text))
    window.separate_button.click()
    finish(window)
    assert any('42' in text and '84' in text and 'hf-mirror' in text for text in said)


def test_where_the_model_does_not_run_only_the_track_itself_is_offered(page, bare):
    bare.possible = False
    window = opened(page)
    assert window.mode.currentData() == 'extract' and window.separate_button.text() == '开始分离'
    assert not window.mode.model().item(window.mode.findData('fast')).isEnabled()


def test_vocal_studio_without_the_fast_weights_still_offers_the_download(page, bare, tmp_path, monkeypatch):
    runtime = bridge.Runtime(tmp_path, tmp_path, tmp_path, {'extract': 'vocal-studio'}, {'fast': '极速直播不可用：缺少权重'}, {'extract': 'x'})
    monkeypatch.setattr(bridge, 'discover', lambda **options: runtime)
    window = opened(page)
    assert window.mode.count() == 6 and window.mode.currentData() == 'fast'          # separating comes before the track itself
    assert window.separate_button.text() == '下载分离模型（84 MB）' and window.separate_button.isEnabled()
    window.mode.setCurrentIndex(window.mode.findData('extract'))
    assert window.separate_button.text() == '开始分离' and window.separate_button.isEnabled()
    window.mode.setCurrentIndex(window.mode.findData('fast'))
    window.set_device('cpu')
    assert window.mode.currentData() == 'fast'


def test_space_plays_and_closing_lets_go_of_the_files(page):
    window = opened(page)
    assert not window.space.isEnabled()
    window.separate_button.click()
    finish(window)
    assert window.space.isEnabled()
    window.space.activated.emit()
    assert window.audition.playing
    stems = list(window.audition.stems.values())
    window.reject()
    assert all(stem.file.closed for stem in stems)


def test_the_project_and_the_stems_never_sound_together(page):
    paused = []
    page.video = SimpleNamespace(controller=object(), _paused=False, set_paused=paused.append)
    page._sync_play_button = lambda on: None
    window = opened(page)
    window.separate_button.click()
    finish(window)
    window.start_audition()
    assert paused == [True]
    window._project_plays(False)
    assert not window.audition.playing


def test_audition_plays_to_the_end_and_seeks(app, tmp_path):
    player = StemAudition()
    player.open_output = Output
    Output.heard = []
    player.load({'vocal': sound(tmp_path / 'a.wav', 1000, .5), 'other': sound(tmp_path / 'b.wav', 1000, -.25)})
    assert player.mix(0, 10)[0] == pytest.approx([.25, .25], abs=1e-6)       # sample for sample, sign kept
    player.play()
    for _ in range(4):
        if player.playing:
            player._fill()
    assert not player.playing and sum(map(len, Output.heard)) == 1000 and player.frame == 0
    player.seek(10)
    assert player.position_ms() == 10
    player.open_output = lambda: (_ for _ in ()).throw(RuntimeError('找不到可以播放的声音设备'))
    said = []
    player.failed.connect(said.append)
    player.play()
    assert said and not player.playing
    player.unload()


def test_loudness_is_the_loudest_sample_of_each_part(tmp_path):
    path = tmp_path / 'l.wav'
    samples = np.zeros((48000, 2), '<i4')
    samples[24000:, 1] = -int(.5 * 8388608)
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 3, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(samples.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())
    assert stem_loudness(path, 4, bridge.JobControl()).tolist() == [0, 0, .5, .5]


def test_the_track_is_drawn_from_the_timelines_waveforms(page):
    class Cache:
        def read_window(self, start, end, width):
            level = .8 if start >= 800 else .2
            return None, np.tile([-level, level], (3, 1))
    timeline = SimpleNamespace(waveform_cache_for_source=lambda source, stream: Cache())
    loud, known = lane_loudness(timeline, page.project, 'A1', (0, 2000), 20)
    assert known and loud.tolist() == pytest.approx([.2] * 8 + [.8] * 12)
    loud, known = lane_loudness(timeline, page.project, 'A1', (600, 1000), 4)        # a part of it, larger
    assert known and loud.tolist() == pytest.approx([.2, .2, .8, .8])
    _loud, known = lane_loudness(None, page.project, 'A1', (0, 2000), 20)
    assert not known


def test_times_as_they_are_written():
    assert [clock(ms) for ms in (0, 130000, 130400, 3730005)] == ['00:00', '02:10', '02:10.4', '1:02:10.005']
    assert [from_clock(said) for said in ('130', '2:10', '1:02:10.5', '2：10', '', 'x', '1:2:3:4')] == [
        130000, 130000, 3730500, 130000, None, None, None]


@pytest.fixture
def installer(page, tmp_path, monkeypatch):
    """A computer with the local recognition runtime and nothing of Vocal Studio yet; ``asked`` lists what was installed."""
    from twobyteasr.media import vocal_studio_install
    state = SimpleNamespace(installed=set(), asked=[])
    sizes = dict(fast=4_177_152, quality=4_177_152, three=4_177_152, general=1_913_017_611, experiment=1_917_129_447)
    together = ('fast', 'quality', 'three')         # one model

    def discover(**options):
        engines = {'extract': 'copy', **dict.fromkeys(sorted(state.installed), 'vocal-studio')}
        reasons = {mode: name + '不可用：缺少权重' for mode, name in bridge.MODES.items() if mode not in engines}
        return bridge.Runtime(tmp_path, tmp_path, tmp_path, engines, reasons, dict.fromkeys(engines, 'x'))

    def install(mode, control, report, **options):
        state.asked.append(mode)
        report('download', sizes[mode] // 2, 'hf-mirror')
        control.check()
        state.installed.update(together if mode in together else (mode,))
    monkeypatch.setattr(bridge, 'discover', discover)
    monkeypatch.setattr(vocal_studio_install, 'offered', lambda: True)
    monkeypatch.setattr(vocal_studio_install, 'missing_bytes', lambda mode, **options: 0 if mode in state.installed else sizes[mode])
    monkeypatch.setattr(vocal_studio_install, 'install', install)
    return state


def test_every_way_can_be_installed_from_the_window(page, installer):
    window = opened(page)
    assert listed(window) == list(bridge.MODES)
    assert all(window.mode.model().item(index).isEnabled() for index in range(6))
    assert window.mode.currentData() == 'fast' and window.separate_button.text() == '下载分离模型（4 MB）'
    window.mode.setCurrentIndex(window.mode.findData('general'))
    assert window.separate_button.text() == '下载分离模型（1.9 GB）' and window.separate_button.isEnabled()
    assert '不上传' in window.status.text() and not window.status.property('tone')
    window.mode.setCurrentIndex(window.mode.findData('three'))
    window.separate_button.click()
    finish(window)
    assert installer.asked == ['three'] and window.mode.currentData() == 'three'
    assert window.separate_button.text() == '开始分离' and '下载好了' in window.status.text()
    window.mode.setCurrentIndex(window.mode.findData('quality'))
    assert window.separate_button.text() == '开始分离'                 # the same model
    window.separate_button.click()
    finish(window)
    assert window.bind_button.isVisible() and window.bind_button.isEnabled()


def test_without_the_local_runtime_the_window_says_what_brings_the_other_ways(page, bare, monkeypatch):
    from twobyteasr.media import vocal_studio_install
    monkeypatch.setattr(vocal_studio_install, 'needs_runtime', lambda: True)
    window = opened(page)
    assert listed(window) == ['fast', 'extract']
    assert '本机识别运行环境' in window.runtime_words()
