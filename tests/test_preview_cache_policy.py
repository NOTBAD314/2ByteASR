from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys

import av
import pytest

from twobyteasr.exports import render_cache_worker as worker
from twobyteasr.exports.render_cache_codec import CANDIDATES,EXACT
from twobyteasr.exports.render_chunks import chunks,pictures
from twobyteasr.playback.render_cache_verify import acceptable,compare
from twobyteasr.storage.render_cache_space import CacheFull,room,clear_unused,usage
from twobyteasr.storage.storage_service import StorageService
from twobyteasr.studio.studio_prerender import work_range
from .test_render_chunks import fixture


def test_automatic_range_only_and_manual_work_area():
    assert work_range((1000,250000),85000,False)==(75000,145000)
    assert work_range((1000,250000),245000,False)==(235000,250000)
    assert work_range((1000,250000),85000,True)==(1000,250000)


def test_preview_roundtrip_tags_pixels_restart_and_confirmed_quality(tmp_path,monkeypatch):
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project,'studio_data_root',lambda:tmp_path/'studio')
    codec=CANDIDATES[-1]
    monkeypatch.setattr(worker,'select',lambda profile,cancel:EXACT if profile=='exact' else codec)
    request=dict(graph=fixture(tmp_path),range=(0,400),position=0)
    rows=[]
    worker.run(deepcopy(request),rows.append,lambda:False)
    items=[r for r in rows if r.get('first')==0 and r.get('path') and not r.get('run')]
    path=Path(items[-1]['path'])
    assert path.name.endswith('.preview.mkv')
    note=json.loads(path.with_suffix('.json').read_bytes())
    with av.open(str(path)) as media:
        stream=media.streams.video[0]
        assert stream.codec_context.name=='h264' and stream.codec_context.pix_fmt=='yuv420p'
        assert stream.codec_context.colorspace==1 and stream.codec_context.color_range==1
        decoded=list(media.decode(stream))
        assert len(decoded)==note['frames'] and decoded[0].key_frame
    source=pictures(note['program'],lambda:False)
    try: mean,psnr,peak=compare(str(path),0,next(source),details=True)
    finally:source.close()
    assert acceptable('preview',codec.encoder,mean,psnr,peak)
    assert not acceptable('preview',codec.encoder,.1,60,100)
    assert not acceptable('exact','ffv1',1.1,50,3)
    again=[]
    worker.run(deepcopy(request),again.append,lambda:False)
    assert all(r.get('path') for r in again if 'codec_info' not in r)
    exact=[]
    worker.run(dict(deepcopy(request),profile='exact'),exact.append,lambda:False)
    assert {r.get('key') for r in again if r.get('key')}.isdisjoint({r.get('key') for r in exact if r.get('key')})


def _owned(root,key,payload):
    from twobyteasr.storage.storage_service import register_cache
    path=root/key[:2]/(key+'.preview.mkv');path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b'x'*payload)
    note=path.with_suffix('.json');note.write_text('{}')
    for item in (path,note):assert register_cache(item,'render',producer='studio_render_cache')
    return path


def test_budget_reclaims_invalid_first_preserves_lease_and_clear_reports_remaining():
    from twobyteasr.projects.studio_project import studio_data_root
    from uuid import uuid4
    root=studio_data_root()/'render-cache'
    clear_unused(root)
    keys=[uuid4().hex+uuid4().hex for _ in range(3)]
    oldest,invalid,held=[_owned(root,k,4096) for k in keys]
    service=StorageService()
    with service.lease(held):
        with room(root,usage(root)-100,0,invalid=[keys[1]]):pass
        assert oldest.exists() and not invalid.exists() and held.exists()
        with pytest.raises(CacheFull):
            with room(root,100,100):pass
        result=clear_unused(root)
        assert result.held>=4096 and held.exists()
    assert clear_unused(root).removed>=4096 and not held.exists()


def test_preview_writer_killed_never_publishes(tmp_path):
    import time
    from dataclasses import asdict
    c=next(chunks(fixture(tmp_path),0,200,'preview-crash'))
    (tmp_path/'request').write_text(json.dumps(asdict(c)))
    script="""import time,sys,json
from pathlib import Path
from twobyteasr.exports import render_cache_worker as w
from twobyteasr.exports.render_chunks import Chunk
from twobyteasr.exports.render_cache_codec import CANDIDATES
root=Path(sys.argv[1]); original=w.pictures
def blocked(*args):
    for image in original(*args):
        yield image
        (root/'started').touch()
        time.sleep(10)
w.pictures=blocked
w.write_chunk(root,Chunk(**json.loads((root/'request').read_bytes())),'test',lambda:False,CANDIDATES[-1])
"""
    p=subprocess.Popen([sys.executable,'-c',script,str(tmp_path)])
    try:
        end=time.monotonic()+6
        while not (tmp_path/'started').exists() and time.monotonic()<end and p.poll() is None:time.sleep(.02)
        assert (tmp_path/'started').exists()
    finally:
        if p.poll() is None:p.kill()
        p.wait(timeout=4)
    assert not worker.available(tmp_path,c.key,c.frames,CANDIDATES[-1])


def test_common_budget_excludes_both_generations_of_render_cache(monkeypatch):
    service=StorageService()
    monkeypatch.setattr(service,'policy',lambda:dict(retention_days=7,log_days=7,budget_bytes=100,log_budget_bytes=100))
    from twobyteasr.storage.storage_service import CacheItem, ScanResult
    def item(path,category,size,producer):
        return CacheItem(path, category, size, 1000, producer)
    scan=ScanResult(items=[item('wave','waveform',80,'waveform'),item('cache','render',300,'studio_render_cache'),
                                item('legacy','preview',400,'studio_render_run')])
    assert all(row.cleanable for row in scan.items)
    assert not service.recommended(scan,now=1001)
    scan.items.append(CacheItem('another', 'waveform', 30, 1001, 'waveform'))
    assert service.recommended(scan, now=1002) == [scan.items[0]]


def test_capacity_failure_identifies_the_block_and_tells_the_ui(tmp_path,monkeypatch):
    from twobyteasr.projects import studio_project
    from twobyteasr.storage import render_cache_space
    monkeypatch.setattr(studio_project,'studio_data_root',lambda:tmp_path/'studio')
    monkeypatch.setattr(worker,'select',lambda *args:CANDIDATES[-1])
    def full(*args,**kwargs):raise CacheFull('预渲染空间不足，正在使用的缓存无法清理')
    monkeypatch.setattr(render_cache_space,'room',full)
    rows=[]
    worker.run(dict(graph=fixture(tmp_path),range=(0,400),position=0),rows.append,lambda:False)
    assert any(r.get('full') and r['first']==0 and '空间不足' in r['error'] for r in rows)
    assert not any(r.get('path') for r in rows)
