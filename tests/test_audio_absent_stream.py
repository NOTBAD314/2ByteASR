from pathlib import Path
import subprocess
from PySide6.QtCore import QCoreApplication
from twobyteasr.playback.audio_engine import _AudioEngineWorker
from twobyteasr.playback.audio_readiness import audio_readiness

def test_video_without_audio_is_ready_with_no_decoder(tmp_path,monkeypatch):
    app=QCoreApplication.instance() or QCoreApplication([])
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    ffmpeg=studio_ffmpeg_path()
    silent=tmp_path/'video.mp4'
    subprocess.run([str(ffmpeg),'-v','error','-f','lavfi','-i','color=red:size=64x64:duration=0.3',
                    '-an','-c:v','libx264',str(silent)],check=True,timeout=10)
    w=_AudioEngineWorker(ffmpeg); seen=[]; w.telemetry.connect(seen.append)
    starts=[]; monkeypatch.setattr(w,'_start_decoder', lambda *a:starts.append(a))
    req=dict(session_generation=1,transport_generation=(1,1),source_path=str(silent),audio_unprobed=True,
             audible=True,paused=False)
    for _ in range(2): w.synchronize(req)
    assert not starts and seen[-1]['state']=='SILENT'
    assert audio_readiness(req,seen[-1]).ready
    assert not audio_readiness(dict(req,source_path='other'),seen[-1]).ready
