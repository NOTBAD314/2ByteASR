import threading
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .test_background_export_queue import _job, _wait
from twobyteasr.exports.studio_render_queue import StudioRenderQueue, RenderQueueStore


def test_rendered_and_adopted_jobs_keep_warnings_on_reopen(tmp_path):
    def runner(ffmpeg, job, **kwargs):
        job.completion_metadata.update(picture_fallback_frames=4, hdr_sources=['one.mkv'])
    store = RenderQueueStore(tmp_path/'queue.json')
    q = StudioRenderQueue('ffmpeg', store=store, runner=runner)
    try:
        job = _job(tmp_path,'adopted.mp4')
        handle = q.adopt(job,threading.Event())
        job.completion_metadata.update(picture_fallback_frames=5)
        handle.succeeded()
        q.enqueue(_job(tmp_path))
        q.start()
        assert _wait(lambda: all(r['status']=='Completed' for r in q.summaries()))
    finally:
        q.stop()
    again = StudioRenderQueue('ffmpeg',store=store,runner=runner)
    rows = again.summaries()
    by_name = {Path(r['output_path']).name:r for r in rows}
    assert by_name['adopted.mp4']['picture_fallback_frames'] == 5
    assert by_name['out.mp4']['picture_fallback_frames'] == 4
    assert by_name['out.mp4']['hdr_8bit']
    assert not by_name['adopted.mp4']['hdr_8bit']


def test_foreground_completion_shows_output_frame_count(tmp_path):
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    app=QApplication.instance() or QApplication([])
    out=tmp_path/'out.mp4'
    out.write_bytes(b'UI receipt fixture')
    page=StudioExportWorkspace(SubtitleProject(StudioMedia(str(tmp_path/'input.mp4'),duration_ms=1000)),
                               str(tmp_path/'sub.ass'))
    try:
        job=_job(tmp_path)
        job.completion_metadata.update(output_path=str(out.resolve()),picture_fallback_frames=4)
        page._last_job=job
        page.show()
        page._show_success(str(out))
        app.processEvents()
        assert '4 帧' in page.success_meta.text() and page.success_meta.isVisibleTo(page)
        assert page.grab().save(str(tmp_path/'fallback-complete.png'))
    finally:
        page.close()
