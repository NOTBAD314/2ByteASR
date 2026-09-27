from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from twobyteasr.studio_video_canvas import MpvCanvas
from twobyteasr.studio_mpv import ADVANCED_OVERLAY_ID


def test_unload_removes_boundary_pixels_even_without_gui_registration(monkeypatch):
    app=QApplication.instance() or QApplication([])
    canvas=MpvCanvas()
    removed=[]
    boundary=SimpleNamespace(closed=False)
    boundary.close=lambda:setattr(boundary,'closed',True)
    controller=SimpleNamespace(running=True,source_epoch=3,_caption_boundary_publisher=boundary,
        post_remove_overlay=lambda ident,**kwargs:removed.append(ident) or True,
        post_clear_media=lambda:True)
    canvas.controller=controller
    canvas._media_attached=True
    canvas._active_compositor_overlays.clear()
    old_web=canvas._web_live_epoch;old_video=canvas._video_overlay_epoch
    try:
        canvas.unload_project_media()
        assert boundary.closed
        assert ADVANCED_OVERLAY_ID in removed
        assert canvas._web_live_epoch>old_web and canvas._video_overlay_epoch>old_video
        assert not canvas._media_attached and not canvas._web_live_overlay_active
    finally:
        canvas.controller=None;canvas.close();canvas.deleteLater();app.processEvents()


def test_force_remove_cleans_native_slot_when_gui_set_is_empty():
    app=QApplication.instance() or QApplication([])
    canvas=MpvCanvas();removed=[]
    canvas.controller=SimpleNamespace(running=True,post_remove_overlay=lambda n,**kw:removed.append(n) or True)
    try:
        assert canvas.remove_compositor_overlay(ADVANCED_OVERLAY_ID,force=True)
        assert removed==[ADVANCED_OVERLAY_ID]
    finally:
        canvas.controller=None;canvas.close();canvas.deleteLater();app.processEvents()

