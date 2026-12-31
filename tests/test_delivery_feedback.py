"""Delivery preview uses a detached snapshot and never grants export permission."""
import os
from pathlib import Path
import shutil
import threading
import time

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from tests.test_packet_merge import sample
from twobyteasr.exports import delivery_feedback, studio_export_ui
from twobyteasr.exports.studio_render import run_render_job
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


def wait(app, done):
    deadline = time.monotonic() + 8
    while not done() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert done()


@pytest.fixture
def workspace(monkeypatch, tmp_path, sample):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(studio_export_ui, 'QSettings',
                        lambda *a: QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat))
    p = SubtitleProject(StudioMedia(str(sample), duration_ms=6400, width=320, height=180))
    p.validate()
    w = studio_export_ui.StudioExportWorkspace(p, str(tmp_path/'test.ass'))
    w._completion_notified = True
    w.resize(1600, 864)
    w.show()
    app.processEvents()
    yield w, app
    w.close()
    w.deleteLater()
    app.processEvents()


def capture(w, screen):
    if os.getenv('DELIVERY_SCREEN'):
        w.grab().scaledToWidth(1100).save(str(Path(os.environ['DELIVERY_SCREEN'])/screen))


def test_actual_feedback(workspace, tmp_path):
    w, app = workspace
    w.preset.setCurrentIndex(w.preset.findData('fast'))
    wait(app, lambda: '原始视频复制' in w.delivery_summary.text())
    assert '音频原样复制' in w.delivery_summary.text()
    assert '100%' in w.delivery_summary.text()
    assert w.delivery_summary.isVisible()
    capture(w, 'plan.png')
    for field in (w.encoder_preset, w.profile, w.level, w.pixel_format):
        selected = field.currentIndex()
        field.setCurrentIndex(0 if selected else 1)
        wait(app, lambda: '完整重新编码' in w.delivery_summary.text())
        field.setCurrentIndex(selected)
        wait(app, lambda: '原始视频复制' in w.delivery_summary.text())
    w.gop.setValue(30)
    wait(app, lambda: '完整重新编码' in w.delivery_summary.text())
    w.gop.setValue(0)
    wait(app, lambda: '原始视频复制' in w.delivery_summary.text())
    w.delivery_mode.setCurrentIndex(w.delivery_mode.findData('full'))
    wait(app, lambda: '完整重新编码' in w.delivery_summary.text())
    w.delivery_mode.setCurrentIndex(w.delivery_mode.findData('auto'))
    w.resolution.setCurrentIndex(1)
    assert tuple(w.resolution.currentData()) != (0, 0)
    wait(app, lambda: '完整重新编码' in w.delivery_summary.text())
    w.resolution.setCurrentIndex(0)
    wait(app, lambda: '原始视频复制' in w.delivery_summary.text())
    job = w._last_job = w._job(tmp_path/'actual.mp4')
    result = run_render_job(shutil.which('ffmpeg'), job)
    w._show_success(str(result))
    app.processEvents()
    text = w.success_meta.text()
    assert '复制 192 帧' in text and '重编码 0 帧' in text and '未回退' in text and '平均' in text
    for _ in range(5):
        app.processEvents()
    capture(w, 'done.png')
    assert w.success_page.scroll.horizontalScrollBar().maximum() == 0
    assert w.success_page.card.rect().contains(w.success_page.info.geometry())
    w._progress(dict(stage='encode', packet_title='正在无损合并视频'))
    w._progress(dict(fallback='1', notice='改用完整重新编码：参数集变化'))
    assert '完整重新编码' in w.processing_title.text() and '参数集变化' in w.processing_info.text()


def test_ignore_expired_probe(workspace, monkeypatch):
    w, app = workspace
    started, release = threading.Event(), threading.Event()
    def inspect(snapshot, cancelled):
        assert threading.current_thread() is not threading.main_thread()
        if snapshot[-1]['delivery_mode'] == 'full':
            return '新结果'
        started.set()
        release.wait(2)
        return '过期结果'
    monkeypatch.setattr(delivery_feedback, '_inspect', inspect)
    w._target_changed()
    wait(app, started.is_set)
    w.delivery_mode.setCurrentIndex(w.delivery_mode.findData('full'))
    release.set()
    wait(app, lambda: w.delivery_summary.text() == '新结果')
    w.output_kind.setCurrentIndex(w.output_kind.findData('subtitles'))
    assert not w.delivery_summary.isVisible()


def test_worker_rejects_packet_after_preview(workspace, tmp_path, monkeypatch):
    from twobyteasr.exports import whole_remux
    from twobyteasr.projects.project_range import set_range
    w, app = workspace
    set_range(w.project, 200, 5500)
    w._update_range()
    wait(app, lambda: '局部智能编码' in w.delivery_summary.text())
    assert '重编码' in w.delivery_summary.text() and '无中间视频' in w.delivery_summary.text()
    assert '2 处剪切' in w.delivery_summary.text()
    capture(w, 'smart.png')
    w.delivery_mode.setCurrentIndex(w.delivery_mode.findData('lossless'))
    wait(app, lambda: '无法按当前设置' in w.delivery_summary.text())
    set_range(w.project, None, None)
    w.delivery_mode.setCurrentIndex(w.delivery_mode.findData('auto'))
    w._update_range()
    wait(app, lambda: '原始视频复制' in w.delivery_summary.text())
    job = w._last_job = w._job(tmp_path/'fallback.mp4')
    job.settings.encoder = 'libx264'
    job.settings.preset = 'fast'
    job.settings.quality_mode = 'crf'
    job.preview_callback = None

    def reject(*args, **kwargs):
        raise ValueError('模拟输入时钟变化')

    monkeypatch.setattr(whole_remux, 'try_whole', reject)
    result = run_render_job(shutil.which('ffmpeg'), job, progress=w._progress)
    assert '已回退' in w.processing_title.text()
    assert '模拟输入时钟变化' in w.processing_info.text()
    w._show_success(str(result))
    app.processEvents()
    assert '完整重新编码' in w.success_meta.text() and '模拟输入时钟变化' in w.success_meta.text()
    assert '未回退' not in w.success_meta.text()
    wait(app, lambda: w.success_page.scroll.horizontalScrollBar().maximum() == 0)
    capture(w, 'fallback.png')
