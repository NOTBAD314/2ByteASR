"""Admission to the document writer. Qt retains cursor positions, not edit payloads."""
from __future__ import annotations

import os
import time
from uuid import uuid4

from PySide6.QtGui import QUndoCommand

from ..projects.unified_document import attached
from ..projects.save_ownership import access


def _available(page):
    if page is None or page.project is None:
        return None
    session = attached(page.project)
    if session is None:
        return None
    if session.broken:
        raise ValueError('工程版本未确认，请重新打开已保存的副本')
    return session


def _fallback(session,op,reason):
    session.note('compatibility', intent=op, reason=reason)
    return False


def push(page, command, label, *, _split_hit=None, _linked_primary=False):
    session = _available(page)
    if session is None:
        return False
    stack = page.undo_stack
    if stack.recording or stack.macro_depth:
        return _fallback(session,command['op'],'enclosing macro')
    if not session.anchor:
        return _fallback(session,command['op'],'baseline exceeds anchor limit')
    from ..timeline.native_projection import along, cut_captions, unsupported_reason, with_transitions
    reason = unsupported_reason(page.project,command,page=page,_split_hit=_split_hit,
                                _linked_primary=_linked_primary)
    if not reason and command['op']=='ripple':
        reason,captions=cut_captions(page.project,command['start'],command['end'])
        command=dict(command,**captions or {})
    if not reason:
        reason,follow=along(page.project,command)
        command=dict(command,**follow or {})
    if reason:
        return _fallback(session,command['op'],reason)
    target=uuid4().hex
    try:
        command=with_transitions(page.project,command,
                                 lambda command:session._send('studio_plan',target=target,command=command))
    except RuntimeError as error:
        if session.client._failed or not str(error).startswith('unsupported:'):
            raise ValueError(str(error)) from error
        return _fallback(session,command['op'],str(error))
    if not _linked_primary:
        return stack.submit_native(session,command,label,target)
    from .native_timeline_edit import MediaView
    if command['op'] == 'split' and getattr(page, '_versions_enabled', False):
        # The compatibility RazorSplice is a protected cut. Preserve that
        # pre-edit snapshot when changing its transport to a plain dict.
        from ..projects.version_service import before_command, command_risk
        if not command_risk(command, operation='split')['protect']:
            before_command(page, command, operation='cut', label=label)
    # Only this synchronous stack call borrows the selection hint. Never
    # serialize it with the native command or retain a pointer to the page.
    timeline = page.timeline
    timeline._linked_cut_view = MediaView(timeline)
    try:
        return stack.submit_native(session,command,label,target)
    finally:
        del timeline._linked_cut_view


def playhead(page,action,at,track=''):
    session=_available(page)
    if session is None:
        return False
    from ..timeline.studio_clip_edit import video_track_locked
    from ..timeline.studio_ripple_target import resolve
    project=page.project
    at=int(at)
    split_hit=None
    with access(project):
        multi = (len(project.video_tracks) > 1 and os.environ.get("TWOBYTEASR_NATIVE_TIMELINE") == "1"
                 and getattr(page.timeline, 'native_active', False)
                 and getattr(page.timeline, 'project', None) is project)
        if len(project.video_tracks)!=1 and not multi:
            return _fallback(session,action,'multiple video lanes')
        lane=project.video_tracks[0]
        if video_track_locked(project,lane):
            return _fallback(session,action,'video lock or alternate target')
        if action=='split':
            from ..timeline.native_intervals import media
            found=media(page.timeline,lane,at,at+1) if getattr(page.timeline,'project',None) is project else None
            rows=[c for c in (found if found is not None else lane.clips) if c.timeline_in_ms<at<c.timeline_out_ms]
            if len(rows)!=1 or track and track!=lane.id:
                return _fallback(session,action,'ambiguous split')
            # This complete scan just excluded all other intersecting clips.
            # Keep the index and generic-command paths on full admission checks.
            if found is None:
                split_hit=(lane,at,rows[0])
            command=dict(op='split',id='video:'+rows[0].id,at=at,new_id='clip-'+uuid4().hex)
            label='拆分视频片段'
        elif action in ('ripple_start','ripple_end'):
            before=action=='ripple_start'
            target=resolve(project,at,before,timeline=page.timeline,track_id=track)
            if (target.gap or target.independent_audio
                    or set(target.video_ids)!={t.id for t in project.video_tracks}
                    or multi and target.lane_id!=lane.id):
                return _fallback(session,action,'partial ripple')
            command=dict(op='ripple',start=target.start,end=target.end)
            # Primary playhead cuts leave independent music in place. The
            # explicit range-delete shortcut instead cuts every sound lane.
            beds = [track.id for track in project.audio_tracks if not track.linked_video_track_id]
            if beds:
                command['fixed_audio'] = beds
            label=f'{"Q" if before else "W"} 波纹删除 {target.start/1000:.3f}–{target.end/1000:.3f} 秒'
        else:
            return False
        if multi:
            from .native_timeline_edit import intact_pairs
            if not intact_pairs(project, command.get('start', at), command.get('end', at)):
                return _fallback(session,action,'secondary lanes require separate edits')
    return push(page,command,label,_split_hit=split_hit,_linked_primary=multi)


def clip(page,track,action,values):
    session = _available(page)
    if session is None:
        return False
    if action=='split' and values.get('clip_id'):
        return push(page,dict(op='split',id='video:'+values['clip_id'],at=int(values['time_ms']),
                              new_id='clip-'+uuid4().hex),'拆分视频片段')
    if action not in ('move', 'trim'):
        return False
    identity = values.get('clip_id')
    if track != 'V1' or not identity or values.get('changed') is not None:
        return _fallback(session, action, 'non-primary or custom clip edit')
    from ..timeline.studio_edit_sequence import runtime_of
    with access(page.project):
        segment = runtime_of(page.project).segment_by_id.get(identity)
        if segment is None:
            return _fallback(session, action, 'missing V1 segment')
        start = int(values['start'])
        if action == 'move':
            selected = set(values.get('clip_ids', ())) | {identity}
            command = dict(op='move', ids=['video:' + key for key in sorted(selected)],
                           by=start - segment.timeline_in_ms)
            label = '移动视频片段'
        else:
            end = int(values['end'])
            key = 'video:' + identity
            if start == segment.timeline_in_ms:
                command = dict(op='trim_end', id=key, at=end)
            elif end == segment.timeline_out_ms:
                command = dict(op='trim_start', id=key, at=start)
            else:
                command = dict(op='timing', id=key, start=start, end=end)
            label = '裁切视频边缘'
    return push(page, command, label)


def delete(page,selection):
    session=_available(page)
    if session is None:
        return False
    if not selection.video_ids or selection.cue_ids or selection.alone:
        return _fallback(session,'delete','caption, audio-only or detached selection')
    with access(page.project):
        if len(page.project.video_tracks)!=1 or len(selection.video_ids)>=len(page.project.video_tracks[0].clips):
            return _fallback(session,'delete','retire or reorder tracks')
        if selection.audio_ids:
            linked={c.id for t in page.project.audio_tracks for c in t.clips if c.linked_video_clip_id in selection.video_ids}
            if not selection.audio_ids<=linked:
                return _fallback(session,'delete','independent sounds')
    return push(page,dict(op='delete',ids=['video:'+k for k in sorted(selection.video_ids)]),'删除片段')


def ripple(page,ranges):
    if _available(page) is None:
        return False
    from ..timeline.studio_clip_edit import merge_ranges
    spans=merge_ranges(ranges)
    if len(spans)!=1:
        return False
    (a,b),=spans
    return push(page,dict(op='ripple',start=a,end=b),'波纹删除')


def capture_view(page):
    t=page.timeline
    return (int(t.playhead_ms), getattr(t, '_linked_cut_view', None) or t.clip_selection())


def after_view(command,before):
    from ..timeline.studio_selection import ClipSelection
    pos,selection=before
    if command['op']=='ripple':
        a,b=command['start'],command['end']
        pos=pos if pos<a else max(a,pos-(b-a))
    if command['op'] in ('delete','ripple') and isinstance(selection,ClipSelection):
        selection=ClipSelection()
    return pos,selection


def refresh(page, view, *, split=False, live_sample=None):
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    from ..projects.studio_runtime_state import state_for
    project=page.project
    pos,selected=view
    state=state_for(project)
    with access(project):
        if getattr(page,'_media_graph_refreshed',None)!=(id(project),state.revision):
            page.timeline.refresh_media_graph()
        if hasattr(selected,'restore'):
            selected.restore(page.timeline, project)
        elif page.timeline.clip_selection()!=selected:
            page.timeline._publish_clip_selection(selected)
        rolling=getattr(page,'_resume_after_rolling_edit',False)
        page._resume_after_rolling_edit=False
        keep = getattr(page, '_continue_live_edit', None)
        if (not rolling and state.playback_invalidation in {'native_split', 'native_ripple', 'native_delete'}
                and callable(keep) and keep(split=split)):
            # This route has no seek acknowledgement. The same sample was
            # proven safe in the new revision, so release an edit fence now.
            frames = getattr(getattr(getattr(page, 'video', None), 'controller', None), 'owned_frames', None)
            if frames is not None:
                frames.retain(False)
            return
        if (live_sample is not None and not rolling and not split
                and state.playback_invalidation in {'native_ripple', 'native_delete'}):
            try:
                pos = page._live_history_cursor(live_sample, pos)
            except (AttributeError, LookupError, ValueError, TypeError, RuntimeError, ArithmeticError):
                pass  # The checkout succeeded. Its saved view is still safe to restore.
        if split and not rolling and state.playback_invalidation == 'native_split':
            locate = getattr(page, '_live_split_cursor', None)
            if callable(locate):
                pos = locate(pos)
        target=max(0,min(pos,timeline_duration_ms(project)))
        page.timeline.set_playhead(target)
        if not split or rolling:
            page._seek(target/1000)
            if rolling:page.video.set_paused(False)
        elif hasattr(page,'_sync_multitrack_preview_at'):
            page._sync_multitrack_preview_at(target)


def _keep_owned(project,data):
    """Take formal content from the writer. The rest stays as the editor and its jobs have it now."""
    from ..projects import project_fields
    from .history_drawer_ui import KEY,_plain
    for group in project_fields.GROUPS:
        if group in data:
            held=_plain(project,group)
            data[group]={**{k:v for k,v in data[group].items() if project_fields.formal(group,k) and k!=KEY},
                         **{k:held[k] for k in held if not project_fields.formal(group,k)}}
    if 'media_pool' in data:
        data['media_pool']=project_fields.with_observed_media(data['media_pool'],_plain(project,'media_pool'))


# A jump over more edits than this is read from the writer at once: every one of them would be drawn.
_FEW_STEPS=8


def _inverse(patch):
    """The same receipt the other way, for taking back the part of a jump that was already shown."""
    if patch['op']=='studio_edit':
        return dict(patch,reverse=not patch.get('reverse'))
    move=patch.get('translate')
    if 'along' in patch:
        patch=dict(patch,along=[[path,now,was] for path,was,now in patch['along']])
    return dict(patch,reverse=not patch.get('reverse'),rows=[[k,b,a] for k,a,b in patch['rows']],
                translate=[sum(move),-move[1]] if move else None)


def project_patch(session,page,result,*,dirty=None):
    from itertools import groupby
    from ..timeline.native_projection import apply_patch as media_patch
    from .field_projection import project_records
    def publish(kind,run):
        if kind=='studio_edit':
            project_records(page,run,dirty)
            return
        patch,=run
        if patch['op']=='manual_text':
            from .native_text import publish as text_patch
            text_patch(page.project,patch)
        else:
            if 'order_from' in patch:
                from ..projects.accepted_caption_order import received
                patch = dict(patch, _accepted_order=received(session, page.project, result, patch))
            # History can be reopened without the optional widget. An existing
            # native receipt must remain reversible after turning it off.
            linked = patch['op'] in ('ripple', 'split') and len(page.project.video_tracks)>1
            if linked:
                from .native_timeline_edit import verify_projection
                with access(page.project):
                    verify_projection(page.project, patch)
            media_patch(page.project,patch,page=page,_linked_primary=linked)
            chapters=getattr(page,'chapter_bar',None)
            if chapters is not None and any(path[1]=='chapter_bar' for path,_,_ in patch.get('along',())):
                if not linked:
                    chapters.project_changed()
                else:
                    # The model and writer have both advanced. A failing
                    # decoration must not undo only the writer's half.
                    try:
                        chapters.project_changed()
                    except Exception:
                        import logging
                        logging.getLogger(__name__).exception('Chapter panel refresh failed after linked edit')
    from ..timeline.caption_revision import current
    patches=result.get('patches') or [result['patch']]
    root=current(page.project)
    start=time.perf_counter()
    # Receipts of fields that follow each other are one change; each native receipt is its own.
    runs=[(kind,run) for kind,items in groupby(patches,lambda patch:patch['op'] if patch['op']=='studio_edit' else '')
          for run in ([list(items)] if kind else ([item] for item in items))]
    def resolve():
        # The touched domains once, from what the writer holds now.
        from .history_drawer_ui import _apply, _decode, _replay
        from .field_projection import _updates
        from ..projects import project_fields
        fields={'cues','studio_state'}
        for patch in patches:
            if patch['op']=='studio_edit':
                fields.update(record[0][0] for record in patch['delta'])
            elif patch['op']!='manual_text':
                # A cut takes the translations of the captions it took, and gives them back.
                fields.update(('video_tracks','audio_tracks','edit_sequence','generation_metadata'))
        data=session.client.request('studio_subset',fields=sorted(fields))
        with access(page.project):
            _keep_owned(page.project,data)
            for record,reverse in _updates([patch for patch in patches if patch['op']=='studio_edit']):
                if record[0][0] in project_fields.GROUPS and project_fields.owned_by_editor(record[0]):
                    _replay(data,record,reverse)        # what a step noted for the program goes with the step
            if hasattr(page,'_live_view_fields'):
                data['studio_state'].update(page._live_view_fields())
            _apply(page.project,_decode(page.project,data))
        from .field_projection import refresh_sync_map
        refresh_sync_map(page, {record[0][1] for patch in patches if patch['op'] == 'studio_edit'
                                for record in patch['delta']
                                if len(record[0]) >= 2 and record[0][0] == 'studio_state'})
    if len(runs)==1 and runs[0][0]:
        project_records(page,patches,dirty)
    elif (root is None or len(runs)>_FEW_STEPS
            or (any(patch['op']=='manual_text' for patch in patches)
                and getattr(vars(page.project).get('_formal_owner'),'legacy',False))):
        resolve()
    else:
        completed=[]
        try:
            for kind,run in runs:
                if not kind and current(page.project) is None:
                    resolve()               # the step before lent the captions out: the rest is read, not moved
                    break
                publish(kind,run)
                completed.append((kind,run))
        except Exception:
            try:
                for kind,run in reversed(completed):
                    publish(kind,[_inverse(patch) for patch in reversed(run)])
            except Exception:
                session.distrust()
                raise
            raise
    session.playback_revision=page.project._studio_state_runtime.playback_revision
    patch=patches[-1]
    session.note('project_patch',intent=patch['op'],reverse=patch.get('reverse',False),
                 projection_ms=round((time.perf_counter()-start)*1000,3))


class NativeCursor(QUndoCommand):
    """Only a UI cursor. The writer supplies all reversals from its branch."""
    _rust_edit=True
    def __init__(self,stack,label,parent,target,before,after,split):
        super().__init__(str(label))
        import weakref
        self.owner=weakref.ref(stack)
        self.parent_key=parent
        self.target_key=target
        self.before=before
        self.after=after
        self.split=split
        self.initial=True

    def _move(self,target,view):
        stack=self.owner()
        if stack is None or stack.bound is not stack.page.project:
            return
        session=attached(stack.bound)
        if session is None or session.head==target:
            return
        original=session.head
        live_sample = None
        capture = getattr(stack.page, '_live_history_sample', None)
        if type(self) is NativeCursor and view is not None and not self.split and callable(capture):
            with access(stack.bound):
                try:
                    live_sample = capture()
                except (AttributeError, LookupError, ValueError, TypeError, RuntimeError, ArithmeticError):
                    pass  # A missing playback hint must not prevent undo.
        try:
            receipt=session.checkout(target)
            try:
                view_hint=getattr(self,'media_view',None)
                if view_hint is not None:
                    from .media_proposals import defer_seek
                    with defer_seek(stack.page,view_hint):
                        project_patch(session,stack.page,receipt,dirty=self.dirty)
                else:
                    project_patch(session,stack.page,receipt,dirty=getattr(self,'dirty',None))
            except Exception:
                try:
                    session.checkout(original)
                except Exception:
                    session.distrust()
                raise
        except Exception as exc:
            stack._native_error=exc
            return
        if isinstance(self, FieldCursor):
            self.published(stack,target==self.parent_key,receipt)
        elif getattr(self,'_coalesce_text',False):
            observer=getattr(getattr(stack.page,'cue_controller',None),'observe_learnable_text',None)
            if observer:
                observer(self,target==self.parent_key)
        elif view is not None:
            refresh(stack.page,view,split=self.split,live_sample=live_sample)

    def id(self):
        return 0x2B18 if getattr(self,'_coalesce_text',False) else -1

    def mergeWith(self,other):
        if (not isinstance(other,NativeCursor) or not getattr(self,'_coalesce_text',False)
                or not getattr(other,'_coalesce_text',False) or self.cue_id!=other.cue_id
                or self.target_key!=other.parent_key or getattr(self,'_merge_sealed',False)):
            return False
        self.target_key=other.target_key
        self.after=other.after
        return True

    def undo(self):
        self._move(self.parent_key,self.before)

    def redo(self):
        if self.initial:
            self.initial=False
        else:
            self._move(self.target_key,self.after)



def made_of(step,kind):
    """Whether a step on the stack does nothing but commands of this kind. The writer's stack holds a
    cursor in place of the command, so its own class says nothing."""
    kinds=getattr(step,'kinds',None) or (type(step),)
    return all(issubclass(each,kind) for each in kinds)


class FieldCursor(NativeCursor):
    """Merge UI gestures by identity. Never hold the original graph/command."""
    def __init__(self,stack,label,parent,target,commands,group,dirty):
        super().__init__(stack,label,parent,target,None,None,False)
        self.kinds=tuple(dict.fromkeys(type(c) for c in commands))
        self.dirty=dirty
        self.group=group
        self.gesture=None
        self.changed=None
        self.learning=None
        self.view=None
        self.batch=False
        from .caption_proposals import on_published
        if len(commands)!=1 or group is not None:
            self.review_callbacks=tuple(call for c in commands if (call:=on_published(c)) is not None)
            if group is None:
                from .rehearsal import Several
                self.on_screen=Several(commands).on_screen()
            return
        self.review_callbacks=tuple(on_published(c) for c in commands
                                    if getattr(c,'_after_admission',False))
        cmd=commands[0]
        self.media_view=getattr(cmd,'_media_view',None)
        self.tracks_callback=getattr(cmd,'_publish_tracks',None)
        self.caption_callback=None if self.review_callbacks else on_published(cmd)
        if hasattr(cmd,'_history_view') and hasattr(stack.page,'_seek'):
            self.view=(cmd._history_view,capture_view(stack.page))
        self.on_screen=cmd.on_screen() if hasattr(cmd,'on_screen') else None
        self.changed=getattr(cmd,'changed',None)
        if not callable(self.changed) or self.view:
            self.changed=None
        from ..timeline.studio_commands import (BatchReplaceTextCommand, SetCueFieldsCommand, SetCueTranslationCommand,
                                                 SetCuesPresentationCommand, LEARNABLE_TEXT_ORIGINS)
        if isinstance(cmd,SetCueFieldsCommand):
            self.cue_id=cmd.cue_id
            self._coalesce_text=cmd._coalesce_text
            if cmd._coalesce_text and cmd.id()!=-1:
                self.gesture=('fields',cmd.cue_id,frozenset(cmd.after),cmd.origin)
            if 'text' in cmd.after:
                self.before={'text':cmd.before['text']}
                self.after={'text':cmd.after['text']}
                if cmd.learning_observer and cmd.origin in LEARNABLE_TEXT_ORIGINS:
                    self.learning=cmd.learning_observer
                    self.learning_meta=cmd.learning_meta
        elif isinstance(cmd,BatchReplaceTextCommand) and cmd.learning_observer and cmd.origin in LEARNABLE_TEXT_ORIGINS:
            self.batch=True
            self.learning=cmd.learning_observer
            self.learning_meta=cmd.learning_meta
            self.origin=cmd.origin
        elif isinstance(cmd,SetCueTranslationCommand):
            self.gesture=('translation',cmd.cue_id)
        elif isinstance(cmd,SetCuesPresentationCommand) and cmd.merge_enabled:
            self.gesture=('presentation',type(cmd),getattr(cmd,'merge_token',None),frozenset(cmd.before))
        elif getattr(cmd,'merge_key',None) is not None and hasattr(cmd,'clip_key'):
            self.gesture=('effect',cmd.clip_key,cmd.name,cmd.merge_key)
        elif getattr(cmd,'gesture',None):
            self.gesture=(type(cmd),cmd.gesture)

    def id(self):
        return 0x2B19 if self.group is not None or self.gesture is not None else -1

    def mergeWith(self,other):
        if (not isinstance(other,FieldCursor) or self.target_key!=other.parent_key
                or self.group is not other.group or self.gesture!=other.gesture
                or getattr(self,'_merge_sealed',False)):
            return False
        self.target_key=other.target_key
        self.after=other.after
        self.dirty=self.dirty|other.dirty if self.dirty and other.dirty else None
        self.setText(other.text())
        return True

    def published(self,stack,undone,receipt):
        # Already accepted by both the writer and projection. Never let a
        # post-commit subscriber exception escape into a Qt virtual method.
        try:
            self._notify(stack,undone,receipt)
        except Exception as error:
            if hasattr(stack.page,'save_state'):
                stack.page.save_state.setText(str(error))

    def review_published(self,stack,undone):
        callbacks=getattr(self,'review_callbacks',())
        for callback in (reversed(callbacks) if undone else callbacks):
            if callback:
                try:
                    callback(stack.bound,undone)
                except Exception as error:
                    if hasattr(stack.page,'save_state'):
                        stack.page.save_state.setText(str(error))

    def _notify(self,stack,undone,receipt):
        from ..projects.studio_runtime_state import state_for
        self.review_published(stack,undone)
        if callback:=getattr(self,'tracks_callback',None):
            callback()
        if callback:=getattr(self,'caption_callback',None):
            callback(stack.bound,undone)
        if getattr(self,'media_view',None) is not None:
            from .media_proposals import publish_view
            publish_view(stack.page,self.media_view,undone)
        if callback:=getattr(self,'on_screen',None):
            callback(undone)
        if self.view:
            refresh(stack.page,self.view[0 if undone else 1],split=self.text()=='拆分视频片段')
        if self.changed and not state_for(stack.bound).has_subscribers:
            self.changed()
        if self.learning:
            observed=self
            if self.batch:
                # The learning observer dispatches on the original command type.
                # Reconstruct only its text evidence from the Rust receipt.
                from ..timeline.studio_commands import BatchReplaceTextCommand
                from ..projects.document_read import read_records_only
                observed=BatchReplaceTextCommand.__new__(BatchReplaceTextCommand)
                QUndoCommand.__init__(observed, self.text())
                observed.before,observed.after={},{}
                observed.learning_meta=self.learning_meta
                observed.origin=self.origin
                with access(stack.bound):
                    captions=read_records_only(stack.bound)
                    for patch in receipt.get('patches') or [receipt['patch']]:
                        for item in patch['delta']:
                            path=item[0]
                            if len(path)==3 and path[0]=='cues' and path[2]=='text':
                                key=captions[path[1]].id
                                observed.before[key]=item[1][0]
                                observed.after[key]=item[2][0]
            self.learning(observed,undone)
