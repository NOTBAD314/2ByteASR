"""Source-only, private Studio entry. No original project or seed media is opened."""
import os
from pathlib import Path
import sys


def main():
    from unified_sandbox import ROOT, TREE, TRIAL, install
    folder = Path(os.environ.get('TWOBYTE_INDEX_BIN', ROOT/'artifacts/studio-index-phase2-20261226/release'))
    document = folder/'twobyte-document.exe'
    worker = folder/'tubai_media.exe'
    gpu = Path(os.environ.get('TWOBYTEASR_GPU_ENGINE',
        ROOT/'artifacts/rust-studio-2-dev/r2daily2b/2ByteASR/native/twobyte_gpu.cp310-win_amd64.pyd'))
    mpv = ROOT/'tools/mpv/mpv.exe'
    for file in (worker,document,gpu,mpv):
        if not file.is_file():
            raise FileNotFoundError(file)
    if folder.name!='release':
        raise ValueError('TWOBYTE_INDEX_BIN must point to a release directory')
    if '--check' in sys.argv:
        print('Found both isolated workers, GPU module and mpv')
        return
    smoke = '--smoke' in sys.argv
    home = install(TRIAL/('index-phase2-check' if smoke else 'index-phase2'))
    os.environ.update(TWOBYTE_MEDIA_INDEX='1', TWOBYTE_INDEX_HOVER='1',
                      CARGO_TARGET_DIR=str(folder.parent),
                      TWOBYTE_INDEX_CACHE=str(home/'viewport-v3'),
                      TWOBYTE_DOCUMENT_EXE=str(document),
                      TWOBYTEASR_MPV=str(mpv), TWOBYTEASR_GPU_ENGINE=str(gpu),
                      TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native',
                      TWOBYTEASR_DISABLE_UPDATE_CHECK='1', QT_QPA_PLATFORM='windows')
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    if not configure_gui_settings_profile():
        raise RuntimeError('private settings unavailable')
    from PySide6.QtWidgets import QApplication, QMainWindow
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.unified_document import release
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    app=QApplication([])
    install_gui_thread_collector(app)
    window=QMainWindow()
    page=SubtitleStudioPage()
    window.setCentralWidget(page)
    window.resize(1300,860)
    window.setWindowTitle('Studio 2.0 · 媒體索引隔離試用')
    window.show()
    if smoke:
        from PySide6.QtCore import QTimer
        checked=[]
        def check():
            checked.append(bool(page.timeline._thumbnails.index_link and window.isVisible()
                                and window.windowHandle().isExposed()))
            app.quit()
        QTimer.singleShot(1800,check)
    try:
        app.exec()
        if smoke:
            assert checked == [True], checked
            print('isolated indexed Studio visible',flush=True)
    finally:
        current=page.project
        page.close_page()
        if current is not None:
            release(current)


if __name__=='__main__':
    main()
