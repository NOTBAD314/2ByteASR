"""Open the saved reviewed project, capture native mpv, then use Studio's export workspace."""
import faulthandler
import os
import sys
import time
from huazi_eval import OUT
from huazi_visual import runtime


def main(label):
    assert label.isalnum()
    folder = OUT/label
    os.environ['2BYTEASR_USER_DATA_ROOT']=str(OUT.parent/'isolated')
    os.environ['LOCALAPPDATA']=str(OUT.parent/'isolated')
    import subtitle_core
    runtime()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.app.ui import _register_bundled_fonts,_app_font
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.project_range import set_range
    from twobyteasr.rendering.renderer_service import GLOBAL_RENDERER_SERVICE
    from twobyteasr.design.theme_manager import apply_theme
    app=QApplication.instance() or QApplication([])
    _register_bundled_fonts()
    app.setFont(_app_font())
    apply_theme('dark',app)
    page=SubtitleStudioPage()
    page.resize(1480,920)
    page.show()
    page.raise_()
    page.activateWindow()

    def shot(name):
        image=page.screen().grabWindow(int(page.winId()))
        image.save(str(folder/(name+'.png')))
        image.scaledToWidth(900,Qt.TransformationMode.SmoothTransformation).save(str(folder/(name+'-small.png')))

    def wait(test,timeout):
        end=time.monotonic()+timeout
        while not test() and time.monotonic()<end:
            app.processEvents()
            time.sleep(.01)
        if not test():
            raise TimeoutError('Studio wait')

    try:
        page.open_project(folder/'applied.2byteproj')
        wait(lambda:page.project and page.video._startup_state=='READY',25)
        QTest.qWait(1100)
        page.video.set_paused(True)
        page._seek(0.)
        until=time.monotonic()+1.5
        wait(lambda:time.monotonic()>=until,3)
        page.video.set_paused(False)
        wait(lambda:float(page.video.controller.observed_property('time-pos',0) or 0)>=9.8,25)
        print('playback',page.video.playback_health()['clock_position_ms'])
        page.video.controller.screenshot_to_file(folder/'08-mpv.png',mode='window')
        shot('08-live')
        page.video.set_paused(True)
        set_range(page.project,0,60000,page.undo_stack)
        page._open_render_dialog()
        QTest.qWait(900)
        w=page.export_workspace
        assert w
        w.directory.setText(str(OUT))
        w.filename.setText('兔白花字60秒-工作台')
        w.filename_prefix.clear()
        w.filename_suffix.clear()
        for combo, value in [(w.extension,'mp4'),(w.codec,'h264'),(w.fps,24.),(w.audio,'none')]:
            index=combo.findData(value)
            assert index>=0
            combo.setCurrentIndex(index)
        w.resolution.setCurrentIndex(0)
        QTest.qWait(700)
        target=w.export_target().full_path
        print(target,w._range_seconds(),w._render_settings())
        assert target.parent==OUT and not target.exists() and w._range_seconds()[2]==60
        shot('09-export')
        started=time.monotonic()
        QTest.mouseClick(w.export_button,Qt.MouseButton.LeftButton)
        until=time.monotonic()+1.4
        wait(lambda:time.monotonic()>=until,5)
        shot('10-progress')
        if w._running:
            until=time.monotonic()+5.5
            wait(lambda:time.monotonic()>=until,10)
            shot('11-progress')
        try:
            wait(lambda:not w._running,310)
        except TimeoutError:
            w._cancelled.set()
            wait(lambda:not w._running,25)
            raise
        print('elapsed',time.monotonic()-started,'exists',target.is_file())
        QTest.qWait(750)
        shot('12-finish')
        assert target.is_file()
        page._close_export_workspace()
        wait(lambda:page.video.parentWidget() is page.video_overlay_host,5)
        shot('13-return')
        print('returned to Studio',page.video.isVisible())
    finally:
        page.close_page()
        page.hide()
        GLOBAL_RENDERER_SERVICE.shutdown()
        app.processEvents()


if __name__=='__main__':
    faulthandler.dump_traceback_later(440,exit=True)
    main(sys.argv[1])

