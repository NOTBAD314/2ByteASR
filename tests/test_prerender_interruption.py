from threading import Event
from types import SimpleNamespace as S
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio import studio_prerender as render


def test_input_yields_at_block_boundary_without_discarding_work():
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    area=S(page=page, running=True, manual=True, cancel=Event(), resume_manual=False)
    area.cancel.after_chunk=Event()
    render.WorkArea._input(area,page,None)
    assert not area.cancel.is_set()
    assert area.cancel.after_chunk.is_set() and area.resume_manual


def test_exited_worker_reports_exit_code(tmp_path,monkeypatch):
    from twobyteasr.system import processes
    monkeypatch.setattr(processes,'popen_hidden_subprocess',
                        lambda *a,**k:S(poll=lambda:23, returncode=23))
    rows,finished=[],[]
    render.supervise({},Event(),Event(),None,rows.append,finished.append)
    assert finished==[False] and any('23' in row.get('error','') for row in rows)


def test_resize_never_fits_a_partial_raster_to_whole_viewport():
    from twobyteasr.studio.canvas_native_region import CanvasNativeRegionMixin as Canvas
    pip = QImage(108,108,QImage.Format_ARGB32_Premultiplied)
    out = []
    page=S(VIDEO_OVERLAY_ID=3,_active_compositor_overlays={3},_video_overlay_epoch=1,devicePixelRatioF=lambda:1.,
           width=lambda:900,height=lambda:506,_video_fast_queue=S(latest={3:(1,3,pip,QRect(100,32,108,108),{})},put=out.append))
    assert not Canvas._replace_full_picture(page) and not out


def test_retiring_an_epoch_changes_actual_cache_binding():
    from twobyteasr.studio.studio_video_flow import cached_composition_binding
    scene=S(size=lambda:(64,36),geometry=lambda:(0,0,64,36),devicePixelRatioF=lambda:1,
            _preview_scale=1,_render_model_epoch=Event())
    def current():
        return cached_composition_binding({'clip_id':'block'},1,scene,1,'film',1)
    before=current(); scene._render_model_epoch.set();scene._render_model_epoch=Event()
    assert before != current()
