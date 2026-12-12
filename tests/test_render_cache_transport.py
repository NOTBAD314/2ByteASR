from types import SimpleNamespace
from twobyteasr.playback.render_cache_transport import CachedVideoTrack
from twobyteasr.playback.transport_coordinator import transport_of


class Controller:
    def __init__(self):
        self._subtitle_binding_epoch=1
        self.queue=[]
        self.tracks=[dict(id=1,type='video'),dict(id=1,type='audio')]
        self.vid=1
    def _post(self,func,**_):
        self.queue.append(func)
        return True
    def get_property(self,name,default=None):
        return self.vid if name=='vid' else list(self.tracks)
    def _send(self,cmd):
        if cmd[0]=='video-add':
            self.tracks.append(dict(type='video',id=2,external=True,**{'external-filename':cmd[1]}))
        elif cmd[0]=='set_property':
            self.vid=cmd[2]
        elif cmd[0]=='video-remove':
            self.tracks=[t for t in self.tracks if t.get('id')!=cmd[1] or t['type']!='video']
    def flush(self):
        while self.queue:self.queue.pop(0)()


def test_native_ownership_and_cancel_before_attach():
    ctl=Controller()
    page=SimpleNamespace(video=SimpleNamespace(controller=ctl))
    transport_of(page).mode='source'
    owner=CachedVideoTrack()
    assert not owner.use(page,'one.mkv')
    owner.release();ctl.flush()
    assert len(ctl.tracks)==2 and ctl.vid==1
    assert not owner.use(page,'one.mkv')
    ctl.flush()
    assert owner.use(page,'one.mkv') and ctl.vid==2
    transport_of(page).enter_cut_preview()
    assert not owner.use(page,'one.mkv')
    ctl.flush()
    assert ctl.vid==1 and len(ctl.tracks)==2


def test_new_media_epoch_does_not_restore_into_next_file():
    ctl=Controller()
    page=SimpleNamespace(video=SimpleNamespace(controller=ctl))
    transport_of(page).mode='source'
    owner=CachedVideoTrack();owner.use(page,'one.mkv');ctl.flush()
    ctl._subtitle_binding_epoch+=1
    ctl.vid=7;owner.release();ctl.flush()
    assert ctl.vid==7


def test_preattached_preview_keeps_the_source_while_paused_and_waits_for_decoder(monkeypatch):
    import twobyteasr.playback.render_cache_transport as transport
    clock=[1.]
    monkeypatch.setattr(transport,'perf_counter',lambda:clock[0])
    ctl=Controller()
    get=ctl.get_property
    backend=['']
    def read(name,default=None):
        if name=='hwdec-current':return backend[0]
        if name=='hwdec':return 'auto-safe'
        return get(name,default)
    ctl.get_property=read
    p=SimpleNamespace(video=SimpleNamespace(controller=ctl))
    transport_of(p).mode='source'
    owner=CachedVideoTrack()
    owner.prepare(p,'ready.preview.mkv',hwdec='nvdec-copy')
    ctl.flush()
    assert ctl.vid==1
    owner.use(p,'ready.preview.mkv',hwdec='nvdec-copy');ctl.flush()
    assert ctl.vid==2 and not owner.binding[4].is_set()
    backend[0]='nvdec-copy';clock[0]+=.1
    owner.use(p,'ready.preview.mkv',hwdec='nvdec-copy');ctl.flush()
    assert owner.binding[4].is_set()
    owner.deactivate();ctl.flush()
    assert ctl.vid==1 and len(ctl.tracks)==3
    owner.release();ctl.flush()
    assert len(ctl.tracks)==2
