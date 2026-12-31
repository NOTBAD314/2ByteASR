"""Windows Studio subtitle import and mpv window pixel check with isolated generated media."""
import os
import sys
import time
import tempfile
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(out, tools):
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out/'profile'), QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_INVOKER_CWD=str(tools.parent), HF_HUB_OFFLINE='1',
                      HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
                      PATH=os.pathsep.join([str(tools/'mpv'), str(tools/'ffmpeg/bin'), os.environ['PATH']]))
    from twobyteasr.test_isolation import install
    install()
    import numpy as np
    from PIL import Image
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project, hydrate_media_contract
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    def wait(seconds, condition=lambda: False):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if condition():
                return True
            time.sleep(.01)
        return False

    def pixels(label):
        path = out/(label+'.png')
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        assert wait(1, path.is_file)
        wait(.05)
        with Image.open(path) as img:
            frame = np.asarray(img.convert('L'))
        count = int((frame[int(len(frame)*.55):] > 215).sum())
        print(label, page.timeline.playhead_ms, count, flush=True)
        return count

    app = QApplication.instance() or QApplication([])
    movie = out/'movie.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=960x540:r=30:d=6',
                    '-c:v', 'libx264', '-preset', 'ultrafast', str(movie)], timeout=10, check=True)
    project = SubtitleProject(media=StudioMedia(str(movie), duration_ms=6000, width=960, height=540))
    hydrate_media_contract(project, probe_media_identity(str(movie)))
    project.validate()
    file = save_project(project, out/'empty.2byteproj')
    srt = out/'plain.srt'
    srt.write_text('1\n00:00:01,000 --> 00:00:03,000\nCLOCK TEST 12345\n', encoding='utf8')
    page = SubtitleStudioPage()
    page.resize(1360, 810)
    page.show()
    try:
        ready = []
        page.open_project(file, on_ready=lambda: ready.append(True))
        assert wait(12, lambda: ready and page.video.controller.running)
        page.timeline.set_playhead(4100)
        plan = page._import_subtitle_files([srt])
        assert plan and [(c.start_ms, c.end_ms) for c in page.project.cues] == [(1000, 3000)]
        wait(1)
        page.timeline.set_playhead(300)
        page.timeline.seek_requested.emit(.3)
        wait(.7)
        assert pixels('before') < 20
        page.video.set_paused(False)
        assert wait(4, lambda: page.timeline.playhead_ms >= 1550)
        assert pixels('during') > 80
        assert wait(4, lambda: page.timeline.playhead_ms >= 3500)
        assert pixels('after') < 20
        page.video.set_paused(True)
        saved = save_project(page.project, out/'saved.2byteproj')
        ready.clear()
        page.open_project(saved, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
        assert page._readiness.active
        assert page._import_subtitle_files([srt]) is None
        assert wait(10, lambda: ready)
        page.timeline.set_playhead(1500)
        page.timeline.seek_requested.emit(1.5)
        wait(.8)
        assert pixels('reopened') > 80
        assert [(c.start_ms, c.end_ms) for c in page.project.cues] == [(1000, 3000)]
    finally:
        page.close_page()
        page.deleteLater()
        wait(.35)


if __name__ == '__main__':
    host = next(p for p in ROOT.parents if (p/'tools/mpv').is_dir())
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory(dir=host/'tmp', prefix='srt-mpv-') as folder:
            subprocess.run([sys.executable, '-X', 'utf8', __file__, folder], check=True, timeout=35)
    else:
        folder = Path(sys.argv[1]).resolve()
        assert folder.parent == host/'tmp' and folder.name.startswith('srt-mpv-') and not list(folder.iterdir())
        verify(folder, host/'tools')
