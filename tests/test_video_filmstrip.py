import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import time
from pathlib import Path
from PySide6.QtWidgets import QApplication
from twobyteasr.video_filmstrip import FilmstripCache,filmstrip_tiles


def test_trim_rate_and_zoom_select_source_seconds_without_gaps():
    # Ten seconds of source occupy five seconds of timeline at 2x, scrolled into its middle.
    tiles=filmstrip_tiles(0,1000,400,800,10000,20000,40)
    assert tiles[0][2]==14000 and tiles[-1][2]==17000
    assert all(b==c for (a,b,_),(c,d,_) in zip(tiles,tiles[1:]))
    assert len(filmstrip_tiles(0,100,0,100,10000,20000,40))<len(tiles)


def test_async_decode_disk_reuse_and_viewport_cancellation(tmp_path):
    app=QApplication.instance() or QApplication([])
    from twobyteasr.processes import run_hidden_subprocess
    source=tmp_path/'silent.mp4'
    run_hidden_subprocess([str(Path(__file__).resolve().parents[1]/'tools/ffmpeg/bin/ffmpeg.exe'),'-v','error','-y',
        '-f','lavfi','-i','testsrc2=s=320x180:r=30:d=4','-c:v','libx264','-preset','ultrafast',str(source)],
        purpose='small silent filmstrip test fixture',check=True,timeout=15)
    def wait(predicate):
        deadline=time.monotonic()+6
        while not predicate() and time.monotonic()<deadline:app.processEvents();time.sleep(.01)
        assert predicate()
    cache=FilmstripCache(cache_root=tmp_path/'cache');cache.set_view([(str(source),0,4000,0)])
    try:
        wait(lambda:len(cache.memory)==4)
        assert cache.metrics['batches']==1 and cache.metrics['decoded']==4
        first=cache.key(str(source),1000);assert cache.get(str(source),1000) is not None
        cache.set_paused(True);cache.set_view([(str(source),90000,100000,0)])
        assert all(v[2]>=90 for v in cache.wanted.values())
        cache.set_view([]);assert not cache.wanted
    finally:cache.close();cache.thread.join(2)
    reopened=FilmstripCache(cache_root=tmp_path/'cache')
    try:
        reopened.set_view([(str(source),0,4000,0)]);wait(lambda:len(reopened.memory)==4)
        assert reopened.metrics['disk_hits']==4 and reopened.metrics['decoded']==0
        # Replacement under the same name invalidates identity by mtime/size.
        source.write_bytes(source.read_bytes()+b'cache-invalidation')
        reopened.identities.clear()
        assert reopened.key(str(source),1000)!=first
    finally:reopened.close();reopened.thread.join(2)
