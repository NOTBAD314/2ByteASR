"""Per-operation instrumentation for the headed benchmark, never imported by the app."""
from collections import Counter
import functools
import sys
import threading
from time import perf_counter

import psutil


class ArchitectureProbe:
    def __init__(self, page, writer):
        from twobyteasr.projects import edit_journal,studio_project
        from twobyteasr.timeline import studio_clip_edit
        from twobyteasr.timeline.caption_interval_tree import CaptionTree
        from twobyteasr.studio.history_drawer_ui import HistoryStack
        self.page=page
        self.writer=writer
        self.python=psutil.Process()
        self.rust=psutil.Process(writer.client.proc.pid)
        self.thread=threading.get_ident()
        self.active=False
        self.original=[]
        self.counts=Counter()
        self.calls=[]
        self.detailed=__import__('os').getenv('TWOBYTE_INPUT_SPANS')=='1'
        self.expanded=self.detailed or bool(__import__('os').getenv('TWOBYTE_LAYER_DIAGNOSTIC'))
        self.links=[]
        if self.detailed:
            self.hook(HistoryStack,'_publish','_history_publish')
            self.hook(type(writer.client),'request','_ipc_request')
            for name in ('_patch_waveform_rows','_waveform_envelope_tiles','_waveform_envelope',
                         '_static_picture','_thumbnail_refinement_ready','_time_to_x','_x_to_time'):
                self.hook(type(page.timeline),name,name)
            for name in ('dataChanged','modelReset','layoutChanged','rowsInserted','rowsRemoved'):
                signal=getattr(page.cue_model,name)
                def notice(*args,kind=name):
                    if self.active:
                        self.counts[kind]+=1
                        self.signals.append((kind,round((perf_counter()-self.began)*1e6),
                            [v.row() if hasattr(v,'row') else v for v in args if hasattr(v,'row') or isinstance(v,int)]))
                signal.connect(notice)
                self.links.append((signal,notice))
        if self.expanded:
            from twobyteasr.timeline import studio_media_pool
            from twobyteasr.studio.timeline_bar_jia import BarFit
            for owner,attr in ((studio_media_pool,'media_graph_duration_ms'),(BarFit,'refit'),
                               (type(page.cue_controller),'consume_state_delta'),
                               (type(page.video.controller),'post_seek'),(type(page),'_flush_caption_presentation'),
                               (type(page),'_refresh_edit_playback_state'),(type(page),'_schedule_autosave'),
                               (type(page),'_dispatch_state_delta'),(type(page),'_apply_project_playhead_frame'),
                               (type(page),'_resolve_multitrack_preview')):
                self.hook(owner,attr,'_'+attr.lstrip('_'))
        self.hook(studio_project.SubtitleProject,'__init__','project_init')
        self.hook(CaptionTree,'__iter__','caption_iterators')
        self.hook(studio_project.StudioCue,'__init__','cue_instances')
        self.hook(edit_journal.JournalRecords,'expand','history_node_expansions')
        self.hook(edit_journal,'plain_graph','plain_history')
        self.hook(studio_clip_edit,'_prepare_playhead_edit','legacy_prepare')
        self.hook(studio_clip_edit.ClipEditCommand,'__init__','legacy_clip_command')
        self.hook(HistoryStack,'push','legacy_push')
        self.hook(type(writer),'_send','document')
        self.hook(type(writer),'note','observation')
        from twobyteasr.studio import native_intent
        from twobyteasr.playback.playback_plan import PlaybackPlan
        self.hook(native_intent,'project_patch','_project_patch')
        self.hook(native_intent,'playhead','_playhead_intent')
        self.hook(PlaybackPlan,'__init__','_plan_build')
        for attr in ('_dispatch_shortcut_key','_run_shortcut_callback','_apply_filter','_seek_immediate'):
            self.hook(type(page),attr,attr)
        self.hook(type(page.cue_model),'data','_model_data')
        self.hook(type(page.video.controller),'command','_player_command')
        self.hook(type(page.timeline),'paintEvent','_timeline_paint')
        self.hook(type(page.cue_table),'paintEvent','_list_paint')
        for attr in ('refresh_media_graph','set_playhead','_render_static','_paint_timeline_contents'):
            self.hook(type(page.timeline),attr,attr)
        for attr in ('_seek','_sync_multitrack_preview_at','_refresh_video_transform_panel',
                     '_sync_video_tab_selection','_start_autosave_worker','_start_chunked_qc_scan'):
            self.hook(type(page),attr,attr)

    def hook(self,owner,name,label):
        real=getattr(owner,name,None)
        if real is None:
            return
        @functools.wraps(real)
        def record(*args,**kw):
            if not self.active or threading.get_ident()!=self.thread:
                return real(*args,**kw)
            self.counts[label]+=1
            if label=='observation':
                self.counts[args[1]]+=1
            timed=label.startswith('_') or label in ('document','refresh_media_graph','set_playhead')
            if timed:
                if self.detailed:
                    blocks=sys.getallocatedblocks()
                stamp=perf_counter()
            try:
                result=real(*args,**kw)
                if label=='document':
                    self.calls.append(dict(op=args[1],**self.writer.last_receipt))
                    if args[1] in ('studio_native','studio_edit','studio_checkout'):
                        self.counts['input_to_receipt_us']=round((perf_counter()-self.began)*1e6)
                return result
            finally:
                if timed:
                    if label in ('_timeline_paint','_list_paint'):
                        self.counts[label+'_finished_us']=round((perf_counter()-self.began)*1e6)
                    if label=='_timeline_paint' and args[0] is self.page.timeline:
                        stats=getattr(args[0],'_last_paint_stats',None) or {}
                        if self.detailed:
                            region=args[1].region()
                            self.paint_regions.append(dict(area=sum(r.width()*r.height() for r in region),
                                bounds=region.boundingRect().getRect(),retained=stats.get('retained_media_repaint'),
                                headers=bool(stats.get('fixed_headers_reused'))))
                        for flag in ('static_ripple_slide','static_damage_patch','static_cache_hit','fixed_headers_reused'):
                            self.counts[flag]+=int(bool(stats.get(flag)))
                    self.counts[label+'_us']+=round((perf_counter()-stamp)*1e6)
                    if self.detailed:
                        self.events.append([label,round((stamp-self.began)*1e6),round((perf_counter()-stamp)*1e6),
                                            sys.getallocatedblocks()-blocks])
                    elif self.expanded and len(self.events)<200:
                        self.events.append([label,round((stamp-self.began)*1e6),round((perf_counter()-stamp)*1e6)])
        self.original.append((owner,name,real,name in vars(owner)))
        setattr(owner,name,record)

    def close(self):
        self.active=False
        for signal,callback in self.links:
            signal.disconnect(callback)
        for obj,name,fn,own in reversed(self.original):
            if own:setattr(obj,name,fn)
            else:delattr(obj,name)

    def begin(self):
        self.paint_regions=[]
        self.signals=[]
        self.events=[]
        self.calls=[]
        self.counts=Counter()
        self.blocks=sys.getallocatedblocks()
        self.began=perf_counter()
        self.active=True

    def end(self,row):
        self.active=False
        if self.expanded:
            row['events_us']=self.events
        if self.detailed:
            row['model_signals']=self.signals
            row['timeline_regions']=self.paint_regions
        row['net_allocated_blocks']=sys.getallocatedblocks()-self.blocks
        row['python_rss']=self.python.memory_info().rss
        row['rust_rss']=self.rust.memory_info().rss
        row['handles']=self.python.num_handles()
        row['threads']=self.python.num_threads()
        row['costs']=dict(self.counts)
        row['requests']=self.calls
        row['rust_revision']=self.writer.client.revision
        for field in ('history_bytes','core_us','live_bytes','boundary_rows','shifted','wire_bytes','request_bytes','response_bytes'):
            row[field]=sum(r.get(field,0) for r in self.calls if r['op'] in ('studio_native','studio_checkout','studio_edit'))
        edits=[r for r in self.calls if r['op']=='studio_native']
        if edits:
            row['architecture_errors']=[key for key in ('legacy_prepare','legacy_push','legacy_clip_command',
                'history_node_expansions','plain_history','project_init','compatibility') if self.counts[key]]
            if len(edits)!=1 or any(r['op']=='studio_edit' for r in self.calls):
                row['architecture_errors'].append('duplicate commit')
