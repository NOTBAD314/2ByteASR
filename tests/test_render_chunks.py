from copy import deepcopy
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

from twobyteasr.exports.render_chunks import chunks, pictures
from twobyteasr.exports.render_cache_worker import available, write_chunk


def fixture(tmp_path):
    path = tmp_path/'source.mkv'
    with av.open(str(path),'w') as out:
        stream = out.add_stream('ffv1',rate=30)
        stream.width,stream.height,stream.pix_fmt=32,24,'bgra'
        for i in range(8):
            data=np.zeros((24,32,4),dtype=np.uint8)
            data[:]=[15+i,90,150,255]
            for packet in stream.encode(av.VideoFrame.from_ndarray(data,format='bgra')):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    def clip(i):
        return dict(id=str(i),asset_id='a',timeline_in_ms=i*200,timeline_out_ms=(i+1)*200,
                    source_in_ms=0,source_out_ms=200,playback_rate=1,transform={},effects={})
    return dict(width=32,height=24,fps='30',media_pool=[dict(asset_id='a',canonical_source=str(path),
                video_metadata=dict(width=32,height=24,fps=30))],video_tracks=[dict(id='v',clips=[clip(0),clip(1)])])


def test_only_touched_clips_and_dependencies_change(tmp_path):
    graph=fixture(tmp_path)
    keys=lambda g:[c.key for c in chunks(g,0,400,'test')]
    a,b=keys(graph)
    clips=graph['video_tracks'][0]['clips']
    clips[0]['effects']['layer3d']={'enabled':True,'position_z':.3}
    assert keys(graph)[0]!=a and keys(graph)[1]==b
    graph['captions']=['a subtitle']
    assert keys(graph)[1]==b
    clips[0]['effects']['object_masks']=[{'use':'foreground'}]
    assert keys(graph)==['',b]
    clips.pop(0)
    clips[0].update(timeline_in_ms=0,timeline_out_ms=200)
    assert keys(graph)[0]==b
    graph['media_pool'][0]['fingerprint']='new'
    assert keys(graph)[0]!=b


def test_lossless_chunk_round_trip_and_cancel(tmp_path):
    graph=fixture(tmp_path)
    c=next(chunks(graph,0,200,'test'))
    frames=[np.frombuffer(img.constBits(),np.uint8).copy().reshape(24,32,4) for img in pictures(c.program,lambda:False)]
    assert len(frames)==6 and tuple(frames[0][0,0])==(15,90,150,255)
    root=tmp_path/'cache'
    path=write_chunk(root,c,'test',lambda:False)
    assert available(root,c.key,6)==path
    with av.open(str(path)) as src:
        decoded=[frame.to_ndarray(format='bgra') for frame in src.decode(video=0)]
    assert len(decoded)==6 and all(np.array_equal(a,b) for a,b in zip(frames,decoded))
    import pytest
    with pytest.raises(InterruptedError):
        write_chunk(tmp_path/'cancel',c,'test',lambda:True)
    assert not list((tmp_path/'cancel').rglob('*.partial'))
    assert not available(tmp_path/'cancel',c.key,6)


def test_fractional_grid(tmp_path):
    graph=fixture(tmp_path)
    graph['fps']='60000/1001'
    blocks=list(chunks(graph,50,383,'test'))
    assert blocks[0].first==3 and blocks[-1].first+blocks[-1].frames==23
    assert sum(c.frames for c in blocks)==20


def test_frame_replay_owns_full_pixels_and_limits_memory():
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QRect
    from twobyteasr.playback.frame_replay import FrameReplay
    ring = FrameReplay()
    img=QImage(8,8,QImage.Format_ARGB32);img.fill(0xff123456)
    ring.put(b'first',img,QRect(0,0,8,8),256)
    img.fill(0xffabcdef)
    assert ring.get(b'first')[0].pixel(0,0)==0xff123456
    ring.put(b'next',img,QRect(0,0,8,8),256)
    assert ring.get(b'first') is None and ring.bytes==256
    ring.limit(0)
    assert not ring.frames and ring.bytes==0


def test_camera_edits_only_change_visible_space_chunks(tmp_path):
    from twobyteasr.timeline import camera3d,layer3d
    from twobyteasr.exports.video_export import export_tracks
    graph=fixture(tmp_path)
    base=graph['video_tracks'][0]['clips']
    base[0]['effects'][layer3d.KEY]={'enabled':True,'position_z':.1}
    cam=deepcopy(base[0])
    cam.update(id='lens',effects=camera3d.new_effects(4/3),timeline_out_ms=400,source_out_ms=400)
    graph['video_tracks'].append(dict(id='camera-track',z_index=1,clips=[cam]))
    def keys():
        doc=deepcopy(graph)
        doc['video_tracks']=export_tracks(doc['video_tracks'],doc['media_pool'])
        return [c.key for c in chunks(doc,0,400,'test')]
    before=keys()
    cam['effects'][camera3d.KEY]['focal_length']=27
    after=keys()
    assert before[0]!=after[0] and before[1]==after[1]


def test_incremental_edit_keeps_other_receipts_and_never_reuses_old_run():
    from threading import Event
    from types import SimpleNamespace
    from twobyteasr.studio.studio_prerender import WorkArea
    from twobyteasr.projects.studio_runtime_state import DirtyDomain
    old=Event()
    area=SimpleNamespace(native=SimpleNamespace(release=lambda:None),retire=old,cancel=Event(),
                         leases=SimpleNamespace(discard=lambda paths:None),invalid_keys=set(),records={'L':1,'R':2},affected={'L':{0},'R':{60}},
                         rows={0:{'path':'left'},60:{'path':'right','run_token':old}})
    delta=SimpleNamespace(dirty=DirtyDomain.VIDEO_KEYFRAMES|DirtyDomain.AUTOSAVE,affected_sequence_ids={'L'})
    WorkArea.edit(area,delta)
    assert old.is_set() and not area.rows[0]['path'] and area.rows[60]['path']=='right'
    assert area.rows[60]['run_token'] is not area.retire and area.records=={'R':2}


def test_registered_chunk_is_protected_then_reclaimable(tmp_path):
    from twobyteasr.storage.storage_service import StorageService
    from twobyteasr.projects.studio_project import studio_data_root
    root=studio_data_root()/'render-cache'
    chunk=next(chunks(fixture(tmp_path),0,200,'storage-test'))
    path=write_chunk(root,chunk,'storage-test',lambda:False)
    service=StorageService()
    with service.lease(path):
        entries=service.scan(include_models=False).items
        item=next(item for item in entries if Path(item.path)==path)
        assert not item.cleanable and item.producer=='studio_render_cache'
        service.clean([item])
        assert path.exists()
    items=[item for item in service.scan(include_models=False).items
           if Path(item.path) in (path,path.with_suffix('.json'))]
    assert len(items)==2 and all(item.cleanable for item in items)
    service.clean(items)
    assert not available(root,chunk.key,chunk.frames)


def test_killed_writer_without_receipt_cannot_be_replayed(tmp_path):
    import subprocess,sys,time
    graph=fixture(tmp_path)
    chunk=next(chunks(graph,0,200,'killed'))
    import json
    from dataclasses import asdict
    request=tmp_path/'request.json'
    request.write_text(json.dumps(asdict(chunk)),encoding='utf8')
    script="""import sys,json,time
from pathlib import Path
from twobyteasr.exports import render_cache_worker as worker
from twobyteasr.exports.render_chunks import Chunk
out=Path(sys.argv[1])
original=worker.pictures
def blocked(program,stop):
    for image in original(program,stop):
        yield image
        (out/'started').touch()
        time.sleep(10)
worker.pictures=blocked
worker.write_chunk(out,Chunk(**json.loads((out/'request.json').read_bytes())),'killed',lambda:False)
"""
    child=subprocess.Popen([sys.executable,'-c',script,str(tmp_path)])
    try:
        deadline=time.monotonic()+5
        while not (tmp_path/'started').exists() and time.monotonic()<deadline and child.poll() is None:
            time.sleep(.02)
        assert (tmp_path/'started').exists()
    finally:
        if child.poll() is None:child.kill()
        child.wait(timeout=5)
    assert not available(tmp_path,chunk.key,chunk.frames)
    assert write_chunk(tmp_path,chunk,'killed',lambda:False)==available(tmp_path,chunk.key,chunk.frames)


def test_second_worker_run_reuses_published_chunks(tmp_path,monkeypatch):
    from twobyteasr.exports import render_cache_worker as worker
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project,'studio_data_root',lambda:tmp_path/'storage')
    request=dict(graph=fixture(tmp_path),range=(0,400),position=0,disk_gib=1,profile='exact')
    first=[]
    worker.run(deepcopy(request),first.append,lambda:False)
    assert len([r for r in first if r.get('path') and not r.get('run')])==2
    def forbidden(*_):
        raise AssertionError('same input after restart should not encode')
    monkeypatch.setattr(worker,'write_chunk',forbidden)
    second=[]
    worker.run(deepcopy(request),second.append,lambda:False)
    assert all(row.get('path') for row in second if 'codec_info' not in row)
    assert second[-1]['run']


def test_verify_compares_actual_encoded_pixels_and_rejects_receipt(tmp_path):
    from twobyteasr.playback.render_cache_verify import compare,reject_receipt
    c=next(chunks(fixture(tmp_path),0,200,'quality'))
    path=write_chunk(tmp_path,c,'quality',lambda:False)
    images=pictures(c.program,lambda:False)
    try:live=next(images)
    finally:images.close()
    mean,psnr=compare(str(path),0,live)
    assert mean==0 and psnr==float('inf')
    live.fill(0xffffffff)
    mean,psnr=compare(str(path),0,live)
    assert mean>1 and psnr<45
    reject_receipt(path,c.key)
    assert not available(tmp_path,c.key,c.frames)
