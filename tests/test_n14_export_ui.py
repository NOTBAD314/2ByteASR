"""Action wiring and status copy in the existing Studio queue panel."""
import threading

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from twobyteasr.exports import studio_render_queue as queue_module
from twobyteasr.exports.background_exports_ui import BackgroundExportButton, QueueWatch
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
from tests.test_output_workspace import wait


def test_queue_actions_live_metrics_and_nonblocking_restart(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QueueWatch, '_instance', None)
    monkeypatch.setattr(queue_module, '_QUEUE', None)
    monkeypatch.setattr(queue_module, '_CREATED_CALLBACKS', [])
    src = tmp_path/'media.mp4'
    src.write_bytes(b'fake')
    queue = StudioRenderQueue('ffmpeg', store=RenderQueueStore(tmp_path/'queue.json'))
    monkeypatch.setattr(queue_module, '_QUEUE', queue)
    monkeypatch.setattr(queue, '_ensure_worker_locked', lambda: None)
    host = QWidget()
    button = BackgroundExportButton(host, studio=True)
    host.resize(640, 84)
    host.show()
    check_started, go = threading.Event(), threading.Event()
    def request(name):
        return RenderJob(str(src), '', str(tmp_path/(name+'.mp4')),
                         settings=RenderSettings(encoder='h264_nvenc', incremental=True),
                         duration_seconds=20, export_context={'delivery_mode':'full'})
    handle = queue.adopt(request('A'), threading.Event())
    try:
        keys = [queue.enqueue_id(request(n)) for n in ('B', 'C')]
        handle.progress(dict(stage='encode', stage_label='视频编码', out_time_us='2000000'))
        meter = queue._delivery_meters[handle.id]
        meter.anchor = meter.anchor[0]-1, meter.anchor[1]
        handle.progress(dict(stage='encode', stage_label='视频编码', out_time_us='6000000',
                             completed_segments='3', total_segments='10', space_warning='磁盘空间可能不足'))
        watch = QueueWatch.instance()
        watch.refresh()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        panel = button._panel
        wait(app, lambda: panel.isVisible() and len(panel._row_widgets) == 3, 'queue rows')
        def status(key):
            return panel._row_widgets[key]['status']
        def trigger(key, text):
            control = next(b for b in status(key).parentWidget().findChildren(QPushButton) if b.text() == text)
            assert control.isEnabled()
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)
            app.processEvents()
        text = status(handle.id).text()
        for part in ('视频编码', '硬件编码', '已保存 3/10 段', '平均', '实时', '剩余约', '空间可能不足'):
            assert part in text, text
        trigger(keys[1], '上移')
        assert list(panel._row_widgets) == [handle.id, *reversed(keys)]
        trigger(keys[0], '暂停')
        assert queue.summaries()[2]['status'] == 'Paused'

        def check(item, root):
            check_started.set()
            assert go.wait(3)
            return ''

        monkeypatch.setattr(queue_module, 'restart_blocker', check)
        trigger(keys[0], '开始导出')
        assert check_started.wait(2) and watch.resuming
        trigger(keys[0], '取消')
        go.set()
        wait(app, lambda: not watch.resuming, 'resume cancelled', 4)
        assert queue.summaries()[2]['status'] == 'Cancelled'
        trigger(handle.id, '暂停')
        assert handle.queue.summaries()[0]['status'] == 'Pausing'
        handle.cancelled()
        assert queue.summaries()[0]['status'] == 'Paused'
    finally:
        go.set()
        handle.cancelled()
        queue.stop()
        host.close()
        QueueWatch.instance().deleteLater()
        app.processEvents()


def test_diagnostic_hint_does_not_override_actual_failure(tmp_path):
    from twobyteasr.exports.export_delivery_status import summary_fields
    from twobyteasr.exports.studio_render_queue import QueuedRenderJob
    job = RenderJob('source', '', str(tmp_path/'target.mp4'))
    row = QueuedRenderJob(job, status='Failed',
        error="[error] Unrecognized option 'test'.\nFFmpeg 退出码：2880417800\n查看完整诊断日志，核对输入媒体和输出磁盘后重新导出。")
    advice = summary_fields(row)['advice']
    assert '参数' in advice and '清理' not in advice
    row.error = '文件被其它程序占用。\n请核对磁盘空间。'
    assert '清理' not in summary_fields(row)['advice']
    row.error = '[Errno 28] No space left on device'
    assert '清理' in summary_fields(row)['advice']
    row.error = '临时磁盘剩余空间不足以封装成片'
    assert '清理' in summary_fields(row)['advice']
