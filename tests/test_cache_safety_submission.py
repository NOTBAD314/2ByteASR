"""One path, two takes with equal size and mtime. No third-party media or implementations."""
from copy import deepcopy
from hashlib import sha256
import json
import os
import struct

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.media import media_availability as state
from twobyteasr.studio.studio_helpers import probe_media_identity
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.projects.studio_project import StudioMedia,SubtitleProject,hydrate_media_contract
from twobyteasr.exports.studio_export_ui import _StudioExportRequest
from twobyteasr.exports.studio_render import RenderSettings,run_render_job
from twobyteasr.exports.smart_render import render_studio_job


def save(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,default=str,indent=2),'utf8')


def read(path):
    frames=[];audio=[]
    with av.open(str(path)) as f:
        duration=f.duration
        code=f.streams.video[0].metadata.get('timecode')
        for fr in f.decode(video=0):
            rgb=fr.to_ndarray(format='rgb24')
            frames.append([str(fr.pts*fr.time_base),sha256(rgb.tobytes()).hexdigest(),rgb[6,6].tolist()])
    with av.open(str(path)) as f:
        for fr in f.decode(audio=0):audio.append([str(fr.pts*fr.time_base),fr.samples,sha256(fr.to_ndarray().tobytes()).hexdigest()])
    return dict(duration=duration,code=code,frames=frames,audio=audio)


def create(folder):
    pair=[]
    for i,(col,hz) in enumerate([((211,17,9),523),((6,13,239),851)]):
        file=folder/('primary' if not i else 'other')/'take.mov'
        file.parent.mkdir()
        frames=[]
        for n in range(30-2*i):
            a=np.full((96,160,3),col,np.uint8)
            a[30:46,10+4*n:21+4*n]=253
            frames.append(a.tobytes())
        args=[str(ffmpeg_tool()),'-nostdin','-loglevel','error','-filter_threads','1','-f','rawvideo',
              '-pixel_format','rgb24','-video_size','160x96','-framerate','10','-i','pipe:0',
              '-f','lavfi','-i',f'sine=frequency={hz}:sample_rate=16000:duration=3','-map','0:v','-map','1:a',
              '-vf',f'setpts=PTS+{2*i}','-fps_mode','passthrough','-video_track_timescale','1000000',
              '-timecode',f'0{i+1}:00:00:00','-c:v','libx264rgb','-threads','1','-g','10','-crf','0',
              '-c:a','pcm_s16le',str(file)]
        run_hidden_subprocess(args,input=b''.join(frames),capture_output=True,check=True,timeout=15,purpose='P10 independent same-slot clocks')
        pair.append(file)
    size=max(p.stat().st_size for p in pair)+128
    for path in pair:
        padding=size-path.stat().st_size
        with path.open('ab') as f:f.write(struct.pack('>I4s',padding,b'free')+bytes(padding-8))
        os.utime(path,ns=(1711223000000000000,)*2)
    return pair


@pytest.fixture
def project(tmp_path):
    app=QApplication.instance() or QApplication([])
    a,b=create(tmp_path)
    old,new=read(a),read(b)
    assert old['duration']==new['duration']==3000000
    assert old['frames'][0][0]=='0' and new['frames'][0][0]=='1/5'
    assert old['audio']!=new['audio']
    assert old['code']!=new['code']
    assert a.stat().st_mtime_ns==b.stat().st_mtime_ns and a.stat().st_size==b.stat().st_size
    details=probe_media_identity(a)
    p=SubtitleProject(StudioMedia(str(a),width=160,height=96,duration_ms=3000,fingerprint=details['fingerprint']))
    p.validate()
    hydrate_media_contract(p,details)
    first=state.probe_sources([str(a)],decode=True,timeout=8)
    assert first[str(a)]['identity']['video_start_ms']==0
    state.apply_availability(p,first)
    save(tmp_path/'sources.json',dict(first=old,replacement=new,size=a.stat().st_size,mtime=a.stat().st_mtime_ns))
    try:yield p,a,b,first
    finally:state.shutdown_probe_worker()


def test_periodic_and_immediate_export_checks(tmp_path,project):
    p,a,b,first=project
    key=str(a)
    known=state.recent_results([key],decode=True)
    os.replace(b,a)
    immediate=state.probe_sources([key],timeout=8,decode=True,previous=known)
    current=probe_media_identity(a)
    forced=state.probe_sources([key],timeout=8,decode=True,previous={key:dict(first[key],next_probe_monotonic=0)})
    state.apply_availability(p,forced)
    values=[row.get('video_start_ms') for row in [first[key]['identity'],immediate[key].get('identity',{}),current,forced[key].get('identity',{})]]
    result=dict(start_ms=values,original=first,fast=immediate,metadata=current,forced=forced,
                available=state.media_available(p,key),offline=p.media_pool[0].offline)
    print('ORIGINS previous/recent/metadata/due',values,'available',result['available'],flush=True)
    save(tmp_path/'origins.json',result)
    assert values[2:]==[200,200]
    assert values[1]==200


def test_swap_after_submit_before_background_build(tmp_path,project):
    p,a,b,first=project
    def request(target):
        return _StudioExportRequest(deepcopy(p),target,RenderSettings(encoder='libx264',fps=10,quality=18,gop=10,audio_codec='aac'),
            0.,3.,3.,'full',False,True,1,str(tmp_path/'take.2byteproj'),'libx264',availability=deepcopy(first))
    expected_path=tmp_path/'as-submitted.mp4'
    render_studio_job(ffmpeg_tool(),request(expected_path).build(),run_render_job)
    original=read(expected_path)
    target=tmp_path/'final.mp4'
    pending=request(target)
    os.replace(b,a)
    error=None
    try:
        job=pending.build()
        render_studio_job(ffmpeg_tool(),job,run_render_job)
    except Exception as exception:
        error=f"{type(exception).__name__}: {exception}"
    actual=read(target) if target.is_file() else None
    diff=None if not actual else sum(i[1]!=j[1] for i,j in zip(original['frames'],actual['frames']))
    print('PREPARE',str(error)[:205],target.exists(),diff,'sound',actual and original['audio']==actual['audio'],flush=True)
    save(tmp_path/'preparation.json',dict(error=error,expected=original,actual=actual,changed=diff))
    if actual:
        same=actual==original
        assert same,'replacement got certified under the old submission'
    else:
        assert error and any(label in error for label in ('素材','来源','快照','source','版本')),error


def test_old_health_cannot_authorize_a_missing_export_file(tmp_path):
    import time
    path = str(tmp_path / 'gone.mov')
    previous = {path: dict(status='available', path=path, identity=dict(has_video=True, video_start_ms=0),
                           next_probe_monotonic=time.monotonic()+50)}
    try:
        current = state.probe_sources([path], previous=previous, timeout=5, decode=True, require_current=True)
        assert current[path]['status'] == 'missing'
        with pytest.raises(ValueError):
            state.require_available(current)
    finally:
        state.shutdown_probe_worker()


def test_unmodified_recent_metadata_still_spares_the_decoder(tmp_path, project):
    p, a, _, first = project
    result = state.probe_sources([str(a)], timeout=6, decode=True, previous=first, require_current=True)
    assert result[str(a)]['file_revision'] == first[str(a)]['file_revision']
    assert result[str(a)]['ffprobe_count'] == 0
    assert result[str(a)]['identity'] == first[str(a)]['identity']


def test_revoked_checked_snapshot_cannot_rebind_at_build(tmp_path, project, monkeypatch):
    from twobyteasr.exports.export_request import submission_versions
    from twobyteasr.exports.parallel_video_export import SourceChanged
    p,a,b,first=project
    p._export_input_versions=submission_versions(p,0,3000,lambda: None)
    settings=RenderSettings(encoder='libx264',fps=10,audio_codec='aac')
    with monkeypatch.context() as active:
        def fail_read(*args,**kwargs):
            raise AssertionError("pinned submit should only copy the preflight receipt")
        active.setattr("twobyteasr.system.cache_identity.file_revision",fail_read)
        req=_StudioExportRequest(p,tmp_path/'frozen.mp4',settings,0.,3.,3.,'full',False,True,1,
            str(tmp_path/'film.2byteproj'),'libx264',availability=first,shared_snapshot=True)
    os.replace(b,a)
    p._export_input_versions.clear()
    first[str(a)].clear()
    with pytest.raises(SourceChanged):
        req.build()
    assert not req.output.exists()


def test_unsubmitted_graphics_do_not_get_adopted(tmp_path, project):
    from twobyteasr.exports.parallel_video_export import SourceChanged
    p, a, b, first = project
    request = _StudioExportRequest(p, tmp_path / 'late.mp4', RenderSettings(encoder='libx264'),
                                   0., 3., 3., 'full', False, True, 1,
                                   str(tmp_path / 'film.2byteproj'), 'libx264', availability=first)
    pic = tmp_path / 'background.bmp'
    from PySide6.QtGui import QImage
    image = QImage(160, 96, QImage.Format_RGB32)
    image.fill(0xff00aa77)
    assert image.save(str(pic), 'BMP')
    p.studio_state['canvas_background'] = dict(mode='image', image=str(pic), dim=0)
    with pytest.raises(SourceChanged):
        request.build()
    assert not request.output.exists()


def test_unbound_request_cannot_scan_on_caller_thread(tmp_path, project, monkeypatch):
    from twobyteasr.exports.parallel_video_export import SourceChanged
    p, a, b, first = project
    seen = []
    with monkeypatch.context() as scope:
        def unidentified(path, *, allow_scan=True):
            seen.append(allow_scan)
            raise OSError('version only available by full scan')
        scope.setattr('twobyteasr.system.cache_identity.file_revision', unidentified)
        request = _StudioExportRequest(p, tmp_path / 'unsure.mp4', RenderSettings(encoder='libx264'),
                                      0., 3., 3., 'full', False, True, 1,
                                      str(tmp_path / 'film.2byteproj'), 'libx264')
    assert seen == [False]
    with pytest.raises(SourceChanged):
        request.build()
    assert not request.output.exists()
