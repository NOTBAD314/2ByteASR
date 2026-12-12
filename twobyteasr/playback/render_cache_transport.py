"""Keep a prepared external video track beside the source. Editing always sees the source."""
from pathlib import Path
from threading import Event
from time import perf_counter
from .transport_coordinator import transport_of


class CachedVideoTrack:
    def __init__(self):
        self.binding=None

    def prepare(self,page,path,*,hwdec=''):
        ctl=page.video.controller
        epoch=getattr(ctl,'_subtitle_binding_epoch',None)
        current=self.binding
        if current and (current[0] is not ctl or current[1:3]!=(epoch,path)):
            self.release()
            current=None
        if not path or ctl is None or epoch is None or transport_of(page).mode!='source':
            self.release()
            return None
        if current:return current
        cancelled,selected=Event(),Event()
        state=dict(choice=hwdec,wanted=False)
        current=self.binding=ctl,epoch,path,cancelled,selected,state
        def attach():
            if cancelled.is_set():return
            before=ctl.get_property('vid')
            if not isinstance(before,int) or isinstance(before,bool):return
            state['before']=before
            ctl._send(['video-add',path,'auto','2ByteASR cached picture'])
            tracks=ctl.get_property('track-list',[]) or []
            added=next((t['id'] for t in tracks if t.get('type')=='video' and t.get('external')
                        and t.get('external-filename') and Path(t['external-filename'])==Path(path)),None)
            if added is not None:
                state['track']=added
        if not ctl._post(attach,coalesce_key='cache-video-add',foreground=True):
            self.binding=None
            return None
        return current

    def use(self,page,path,*,hwdec=''):
        current=self.prepare(page,path,hwdec=hwdec)
        if not current:return False
        ctl,epoch,_,cancelled,selected,state=current
        if selected.is_set():return True
        state['wanted']=True
        now=perf_counter()
        if state.get('failed') or state.get('checking') or now<state.get('next_check',0):return False
        state['checking']=True
        def select():
            try:
                track=state.get('track')
                if cancelled.is_set() or not state['wanted'] or track is None:return
                if 'switched_at' not in state:
                    ctl._send(['set_property','vid',track])
                    state['switched_at']=perf_counter()
                if cancelled.is_set() or not state['wanted']:return
                # The VO can expose vid before its decoder or hwnd is ready.
                # Check later on the existing IPC actor, without stopping the GUI.
                actual=''
                if hwdec:
                    try:actual=ctl.get_property('hwdec-current','')
                    except (ValueError,OSError,RuntimeError):pass
                hardware=actual in ('nvdec','nvdec-copy','d3d11va','d3d11va-copy','vaapi','vaapi-copy','videotoolbox','videotoolbox-copy')
                if ctl.get_property('vid')==track and (not hwdec or hardware):
                    state['actual_hwdec']=actual
                    selected.set()
                elif perf_counter()-state['switched_at']>1.5:
                    if hwdec and 'old_hwdec' not in state:
                        state['old_hwdec']=ctl.get_property('hwdec')
                        ctl._send(['set_property','hwdec',hwdec])
                        state['switched_at']=perf_counter()
                    else:
                        state['failed']=True
                        self._restore(ctl,state)
            except (ValueError,OSError,RuntimeError) as exc:
                state['error']=str(exc)
                if state.get('switched_at',now)+3<perf_counter():
                    state['failed']=True
                    self._restore(ctl,state)
            finally:
                state['checking']=False
                state['next_check']=perf_counter()+.04
        if not ctl._post(select,coalesce_key='cache-video-select',foreground=True):
            state['checking']=False
        return False

    @staticmethod
    def _restore(ctl,state):
        track=state.get('track')
        if track is not None and ctl.get_property('vid')==track:
            ctl._send(['set_property','vid',state['before']])
        if 'old_hwdec' in state:
            old=state.pop('old_hwdec')
            if old!=state['choice'] and ctl.get_property('hwdec')==state['choice']:
                ctl._send(['set_property','hwdec',old])

    def deactivate(self):
        current=self.binding
        if not current:return
        ctl,epoch,_,cancelled,selected,state=current
        if not state['wanted']:return
        state['wanted']=False
        state.pop('switched_at',None);state.pop('next_check',None);state.pop('failed',None)
        selected.clear()
        if epoch==getattr(ctl,'_subtitle_binding_epoch',None):
            ctl._post(lambda:self._restore(ctl,state) if not state['wanted'] else None,
                      coalesce_key='cache-video-pause',foreground=True)

    def release(self):
        current,self.binding=self.binding,None
        if not current:return
        ctl,epoch,_,cancelled,selected,state=current
        cancelled.set();selected.clear();state['wanted']=False
        if epoch!=getattr(ctl,'_subtitle_binding_epoch',None):return
        def remove():
            self._restore(ctl,state)
            if (track:=state.get('track')) is not None:ctl._send(['video-remove',track])
        ctl._post(remove,coalesce_key='cache-video-release-'+str(id(cancelled)),foreground=True)
