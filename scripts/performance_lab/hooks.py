"""Process-local adapter. Install before constructing the private QApplication."""
from functools import wraps
from .recorder import now


def install(rec, native=False):
    from PySide6.QtCore import QEvent
    from twobyteasr.studio import native_intent, studio_playback_flow, document_client
    from twobyteasr.timeline import native_projection
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.projects import persistence_queue, unified_storage
    from weakref import WeakKeyDictionary
    from twobyteasr.playback.studio_mpv import MpvController
    from concurrent.futures import ThreadPoolExecutor
    originals = []

    def hook(target, name, fn):
        old = getattr(target,name)
        originals.append((target,name,old))
        setattr(target,name,wraps(old)(fn(old)))

    def timed(stage):
        def build(old):
            def call(*a,**kw):
                with rec.span(stage):
                    return old(*a,**kw)
            return call
        return build

    def transport(old):
        def call(client, op, **kw):
            with rec.span('ipc') as trace:
                sent=now()
                if native and trace:
                    kw['_lab'] = trace
                result = old(client,op,**kw)
                reply = now()
                if native and trace and isinstance(result,dict):
                    packet = result.pop('_lab',None)
                    if packet:
                        if packet[0] != trace:
                            raise ValueError('worker trace mismatch')
                        for name,start,end in packet[1]:
                            if name not in ('core','lock','worker') or not sent<=start<=end<=reply:
                                raise ValueError('invalid native span')
                            rec.emit(name,start,end,lane=2)
                stats = client.transport_stats
                rec.emit('reply',reply,reply,context=(trace,client.revision,rec.context.get()[2]),
                         request_bytes=stats['request_bytes'],response_bytes=stats['response_bytes'],
                         live_bytes=result.get('live_bytes') if isinstance(result,dict) else None)
                return result
        return call

    def cached(old):
        def call(timeline,*a,**kw):
            start=now()
            value=old(timeline,*a,**kw)
            rec.emit('cache',start,hits=timeline._paint_envelope_hits,misses=timeline._paint_envelope_misses)
            return value
        return call

    # Pending saves can be started by the previous completion. Remember the
    # submitter rather than inheriting the context of that unrelated callback.
    contexts = WeakKeyDictionary()
    def submission(old):
        def call(queue,request,callback):
            trace,rev,parent=rec.context.get()
            stamp=getattr(request.revision,'stamp',None)
            contexts[request.trace]=(trace or next(rec.serial),getattr(stamp,'revision',rev),parent)
            return old(queue,request,callback)
        return call

    def storage(old):
        def call(background,request,publication):
            token=rec.context.set(contexts.get(request.trace,rec.context.get()))
            try:
                with rec.span('save' if request.kind=='formal' else 'autosave'):
                    return old(background,request,publication)
            finally:
                rec.context.reset(token)
        return call

    hook(persistence_queue.PersistenceQueue,'submit',submission)
    hook(unified_storage,'save',storage)
    hook(WaveformTimeline,'_static_picture',cached)
    hook(document_client.DocumentClient,'request',transport)
    for target,name,stage in [
        (WaveformTimeline,'_patch_waveform_rows','cache'),
        (native_intent,'push','transaction'),(native_intent,'refresh','refresh'),
        (native_projection,'apply_patch','projection'),
        (studio_playback_flow.StudioPlaybackFlowMixin,'_seek','seek'),
        (MpvController,'load','switch'),(MpvController,'seek','playback'),
        (persistence_queue,'save_autosave_revision','autosave'),
        (persistence_queue,'save_project_revision','save')]:
        if hasattr(target,name):
            hook(target,name,timed(stage))
    hook(ThreadPoolExecutor,'submit',lambda old: lambda pool,fn,*a,**kw:
         old(pool,rec.wrap(fn),*a,**kw))
    # Never wrap QApplication.notify: Qt dispatches to half-constructed native
    # objects there. Intercept only known Python subclasses, before creation.
    from twobyteasr.studio.studio_workspace import ResponsiveCueTableView
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    kinds = {QEvent.LayoutRequest:'layout',QEvent.KeyPress:'command',
             QEvent.MouseButtonPress:'input',QEvent.MouseButtonRelease:'input',
             QEvent.UpdateRequest:'update'}

    def event_call(old):
        def call(widget,event):
            stage=kinds.get(event.type())
            if not stage or not rec.thread:
                return old(widget,event)
            with rec.span(stage):
                return old(widget,event)
        return call

    def paint(stage):
        def build(old):
            def call(widget,event):
                if not rec.thread:
                    return old(widget,event)
                pixels=sum(r.width()*r.height() for r in event.region())
                with rec.span(stage,pixels=pixels):
                    return old(widget,event)
            return call
        return build

    for cls in (WaveformTimeline,ResponsiveCueTableView,SubtitleStudioPage):
        hook(cls,'event',event_call)
    hook(WaveformTimeline,'paintEvent',paint('timeline'))
    hook(ResponsiveCueTableView,'paintEvent',paint('list'))

    def restore():
        for target,name,old in reversed(originals):
            setattr(target,name,old)
    return restore
