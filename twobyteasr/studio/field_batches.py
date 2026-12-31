"""Build immutable Studio proposals without executing a live undo command.

Leave complex editorial handoffs, user callbacks and combined learning actions
with their original planners until every affected entry has a receipt.
"""
from copy import deepcopy

from ..projects.document_read import read_fields
from ..projects.edit_journal import changes
from ..projects.studio_runtime_state import DirtyDomain as D

_VISUAL = D.TIMELINE_PIXELS | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW
_APPEARANCE = ('style_id','effect_id','base_preset_id','appearance_override','transform')
_STATE = 'studio_state'
_META = 'generation_metadata'


def _entry(project, group, key, expected, value, default=None, *, remove=False):
    """Compare the exact prior entry; distinguish omitted, empty and null."""
    bank = read_fields(project,group)
    if bank.get(key,default) != expected:
        raise ValueError('属性已变化，请重新选择')
    if remove:
        return [[[group,key],[expected],[]]] if key in bank else []
    if key not in bank:
        return [[[group,key],[],[value]]]
    delta=[]
    changes(expected,value,[group,key],delta)
    return delta


def _metadata(project,cmd):
    from ..timeline.studio_media_commands import AudioMasterCommand
    from ..timeline.speech_gap_commands import ConfirmNoSpeechCommand
    from ..timeline.language_review_commands import ConfirmMixedLanguageCommand
    if type(cmd) is AudioMasterCommand:
        from ..timeline.studio_media_pool import audio_master_mode, track_by_id
        if audio_master_mode(project)!=cmd.before_mode or cmd.after_mode not in ('manual','mix_all'):
            raise ValueError('音频主轨设置已变化')
        rows=[]
        if cmd.after_track:
            track_by_id(project,cmd.after_track)
            rows+=_entry(project,_STATE,'audio_master_track_id',cmd.before_track,cmd.after_track,'')
        state=read_fields(project,_STATE)
        rows+=_entry(project,_STATE,'audio_master_mode',state.get('audio_master_mode'),cmd.after_mode)
        return rows,D.AUTOSAVE|D.VIDEO_TRACKS
    if type(cmd) is ConfirmNoSpeechCommand:
        from ..recognition.speech_coverage import KEY
        return _entry(project,_META,KEY,cmd.before,cmd.after,{}),D.PROJECT_METADATA|D.AUTOSAVE
    if type(cmd) is ConfirmMixedLanguageCommand:
        from ..recognition.transcript_acceptance import KEY
        record=read_fields(project,_META).get(KEY) or {}
        rows=[]
        for rank,region in enumerate(record.get('observed_ranges',())):
            if str(region.get('id'))==cmd.region_id and region.get('reason')=='language_guard_pending':
                after=dict(region,confirmed_mixed_language=True,resolved=True)
                changes(region,after,[_META,KEY,'observed_ranges',rank],rows)
                break
        return rows,D.PROJECT_METADATA|D.AUTOSAVE
    if type(cmd).__module__.endswith('.studio_speaker_roles'):
        from .studio_speaker_roles import KEY, SetSpeakerRolesCommand
        if type(cmd) is SetSpeakerRolesCommand:
            return (_entry(project,_STATE,KEY,cmd.before,cmd.after,remove=cmd.after is None),
                    D.TIMELINE_INDEX|D.TIMELINE_PIXELS|D.AUTOSAVE)
    if type(cmd).__module__.endswith('.studio_punctuation'):
        from .studio_punctuation import SetPunctuationStyleCommand
        if type(cmd) is SetPunctuationStyleCommand and not cmd.overrides_after:
            return _entry(project,_STATE,'punctuation',cmd.before,cmd.after),_VISUAL|D.PROJECT_METADATA|D.QC|D.AUTOSAVE
    if type(cmd).__module__.endswith('.export_issues_ui'):
        from ..exports.export_issues_ui import ConfirmEmptySourceCommand, EMPTY_CONFIRMATIONS, owner_for, empty_version
        if type(cmd) is ConfirmEmptySourceCommand:
            cue=owner_for(project,cmd.cue_id)
            before=read_fields(project,_STATE).get(EMPTY_CONFIRMATIONS,{})
            if (not cue or cue.text.strip() or before.get(cmd.cue_id)!=cmd.before
                    or empty_version(project,cue)!=cmd.after['input_version']):
                raise ValueError('字幕已变化，请重新检查')
            return (_entry(project,_STATE,EMPTY_CONFIRMATIONS,before,{**before,cmd.cue_id:cmd.after},{}),
                    D.QC|D.PROJECT_METADATA|D.AUTOSAVE)
    return None


def _rows(root, before, after, *, repaint):
    """Create old/new field records at ranks verified against stable IDs by Rust."""
    from ..timeline.caption_revision import editable
    from ..projects.studio_project import borrowed_record
    result=[]
    if before.keys()!=after.keys():
        raise ValueError('字幕范围已变化')
    for identity,expected in before.items():
        item=root.tree.get_by_id(identity)
        if item is None:
            raise ValueError('字幕已删除，请重新选择')
        old=editable(item)
        if any(getattr(old,k)!=v for k,v in expected.items()):
            raise ValueError('字幕已变化，请重新选择')
        new=deepcopy(old)
        for name,value in after[identity].items():
            setattr(new,name,deepcopy(value))
        if repaint:
            new.appearance_generation+=1
        new.validate()
        changes(borrowed_record(old),borrowed_record(new),['cues',root.tree.row_number(identity)],result)
    return result


def _visual_proposal(project,cmd,root,kind):
    from ..projects.document_read import read_cue_by_id
    from ..projects.studio_revisions import thaw_json
    if not root or root.tree.original_ranks is not None:
        return None
    if kind==('twobyteasr.caption_style.caption_group_transform','GroupTransformCommand'):
        from ..caption_style.caption_group_transform import KEY
        rows=_entry(project,_STATE,KEY,cmd.before,cmd.after,remove=cmd.after is None)
        before={k:dict(transform=v) for k,v in cmd.before_cues.items()}
        after={k:dict(transform=v) for k,v in cmd.after_cues.items()}
        rows.extend(_rows(root,before,after,repaint=False))
        return rows,_VISUAL|D.TRANSFORM|D.PROJECT_METADATA|D.AUTOSAVE
    from ..caption_style.paint_patch import Missing,_write
    before,after={},{}
    for key,entries in cmd.entries.items():
        cue=read_cue_by_id(project,key)
        value=cue.appearance_override
        before[key]=dict(appearance_override=value)
        for path,old,new in entries:
            current=value
            for part in path:
                current=current.get(part,Missing.VALUE) if isinstance(current,dict) else Missing.VALUE
            if current!=(old if old is Missing.VALUE else thaw_json(old)):
                raise ValueError('字幕颜色已变化，请重新选择')
            value=_write(value,path,new)
        after[key]=dict(appearance_override=value)
    return _rows(root,before,after,repaint=True),_VISUAL|D.CUE_STYLE|D.AUTOSAVE


def prepare(project,cmd):
    from ..timeline.studio_commands import (SetCuePresentationCommand,SetCuesPresentationCommand,
                                            BatchReplaceTextCommand, _field_domains)
    from ..timeline.managed_caption_fields import managed_root,reviewed_inputs
    if getattr(project,'_caption_preview_active',False):
        return None
    kind=(type(cmd).__module__,type(cmd).__name__)
    if kind == ('twobyteasr.studio.batch_edit_projection', 'BilingualPlan'):
        return cmd.prepare(project)
    if kind[1] in {'SetSpeakersVisibilityCommand','ApplyLimitedMaster','ImportSubtitlesCommand','RealignWordsCommand'}:
        from .track_proposals import prepare as track_proposal
        return track_proposal(project,cmd)
    if kind[1] in {'ManagedSplice','CaptionSplitCommand'}:
        from .splice_proposal import prepare as splice
        return splice(project,cmd)
    if kind[1] in {'ApplySafeFixesCommand','ConvertChineseScriptCommand',
                   'ManualTranslationCommand','ApplyTranslationSnapshotCommand','AdoptReviewCandidateCommand'}:
        from .caption_proposals import prepare as caption_proposal
        return caption_proposal(project,cmd)
    if kind[1] in {'ClipEditCommand','DeleteTrackCommand','MediaDropCommand','PlacedMediaDropCommand','MediaContractCommand',
                   'SourceInsertCommand','FreezeFrameCommand','VaultInsert','LibraryDropCommand','HoldCommand'}:
        from .media_proposals import prepare as media_proposal
        return media_proposal(project,cmd)
    if kind in {('twobyteasr.caption_style.paint_patch','PaintPatchCommand'),
                ('twobyteasr.caption_style.caption_group_transform','GroupTransformCommand')}:
        if reviewed_inputs(project):
            return None
        return _visual_proposal(project,cmd,managed_root(project),kind)
    if kind in {('twobyteasr.timeline.studio_commands','BatchTimingCommand'),
                ('twobyteasr.timeline.studio_commands','EditCueIntervalsCommand'),
                ('twobyteasr.timeline.managed_caption_splice','ManagedIntervals')}:
        from .timing_proposal import prepare as prepare_timing
        return prepare_timing(project,cmd)
    if kind==('twobyteasr.timeline.pip_keyframes','_ChangeKeys'):
        from ..timeline.pip_keyframes import EFFECT_KEY, _ABSENT
        (ti,ci,target),=((ti,ci,c) for ti,t in enumerate(project.video_tracks) if t.id==cmd.track_id
                         for ci,c in enumerate(t.clips) if c.id==cmd.clip_id)
        if project.video_tracks[ti].locked or target.effects.get(EFFECT_KEY,_ABSENT)!=cmd.before:
            raise ValueError('目标轨道已锁定或关键帧已变化')
        rows=[]
        changes(*({} if item is _ABSENT else {EFFECT_KEY:item} for item in (cmd.before,cmd.after)),
                ['video_tracks',ti,'clips',ci,'effects'],rows)
        return rows,D.VIDEO_COMPOSITION|D.TIMELINE_PIXELS|D.AUTOSAVE
    if kind==('twobyteasr.timeline.subtitle_track_drag','ReorderSubtitleTracksCommand'):
        if sorted(cmd.visible_before)!=sorted(cmd.after) or len(set(cmd.after))!=len(cmd.after):
            raise ValueError('字幕轨道已变化')
        state=read_fields(project,_STATE)
        if (('speaker_track_order' in state)!=cmd.was_present
                or list(cmd.page.timeline.speaker_ids())!=cmd.visible_before):
            raise ValueError('字幕轨道顺序已变化')
        return (_entry(project,_STATE,'speaker_track_order',cmd.stored_before,cmd.after),
                D.TIMELINE_INDEX|D.AUTOSAVE|D.TIMELINE_PIXELS)
    if (type(cmd).__module__, type(cmd).__name__) in {
            ('twobyteasr.timeline.clip_composition_edit','Edit'),
            ('twobyteasr.timeline.clip_effect_command','Edit'),
            ('twobyteasr.timeline.object_masks','ChangeMask'),
            ('twobyteasr.studio.video_keyframe_editor','Batch'),
            ('twobyteasr.timeline.clip_attributes','PasteAttributes'),
            ('twobyteasr.studio.project_defaults','ProjectDefaultsCommand'),
            ('twobyteasr.studio.danmaku_transaction','BindDanmaku'),
            ('twobyteasr.studio.recognition_preview','HeardCaptions'),
            ('twobyteasr.timeline.clip_gain','ClipGainCommand'),
            ('twobyteasr.timeline.audio_keyframes','CurveCommand'),
            ('twobyteasr.timeline.transition_command','TransitionsCommand'),
            ('twobyteasr.studio.studio_media_pool_ui','Change')}:
        return cmd.studio_proposal(project)
    from ..timeline.studio_media_commands import MediaPoolAssetsCommand, MediaGraphCommand
    if type(cmd) is MediaPoolAssetsCommand:
        if cmd.before!=project.media_pool:raise ValueError('素材已改变')
        return cmd.journal_delta(project,changes),D.ASSET_CATALOG|D.AUTOSAVE
    if type(cmd) is MediaGraphCommand:
        from ..timeline.studio_media_pool import primary_video_track_id
        from ..timeline.studio_edit_sequence import sequence_of
        from ..projects.studio_project import borrowed_record
        state=read_fields(project,_STATE)
        sequence=sequence_of(project)
        if ({key:state[key] for key in cmd.state_keys if key in state}!=cmd.before_state
                or sequence.video_track_locked!=cmd.old_primary_lock):
            raise ValueError('轨道状态已变化')
        if (project.media_pool!=cmd.before_pool or project.video_tracks!=cmd.before_tracks
                or project.audio_tracks!=cmd.before_audio_tracks or project.av_track_groups!=cmd.before_av_track_groups):
            raise ValueError('时间轴已变化，未覆盖当前内容')
        lane=next((t for t in cmd.after_tracks if t.id==primary_video_track_id(project)),None)
        new_lock=bool(lane.locked) if lane is not None else cmd.old_primary_lock
        dirty=D.AUTOSAVE|D.TIMELINE_PIXELS
        rows=cmd.journal_delta(project,changes)
        if cmd.state_keys:
            dirty|=D.VIDEO_TRACKS
        if cmd.relink:
            (media,seq),(replacement,updated)=cmd.relink
            if media!=project.media or seq.to_dict()!=sequence.to_dict():
                raise ValueError('素材或轨道位置已改变')
            changes(borrowed_record(media),borrowed_record(replacement),['media'],rows)
            next_seq=updated.to_dict()
            next_seq['video_track_locked']=new_lock
            changes(seq.to_dict(),next_seq,['edit_sequence'],rows)
            dirty|=D.MEDIA_TIMING|D.VIDEO_COMPOSITION|D.SEQUENCE_STRUCTURE|D.AUDIO_TRACKS
        elif new_lock!=cmd.old_primary_lock:
            changes(cmd.old_primary_lock,new_lock,['edit_sequence','video_track_locked'],rows)
            dirty|=D.SEQUENCE_STRUCTURE
        if cmd.before_pool!=cmd.after_pool:dirty|=D.MEDIA_POOL
        if cmd.before_tracks!=cmd.after_tracks:dirty|=D.VIDEO_TRACKS|D.VIDEO_COMPOSITION|D.MEDIA_TIMING
        if cmd.before_audio_tracks!=cmd.after_audio_tracks or cmd.before_av_track_groups!=cmd.after_av_track_groups:
            dirty|=D.AUDIO_TRACKS
        return rows,dirty
    layer=kind==('twobyteasr.caption_style.caption_layer_transform','LayerEditCommand')
    if not layer and type(cmd) not in (SetCuePresentationCommand, SetCuesPresentationCommand, BatchReplaceTextCommand):
        return _metadata(project,cmd) if not reviewed_inputs(project) else None
    root=managed_root(project)
    if root is None or root.tree.original_ranks is not None or reviewed_inputs(project):
        return None
    if type(cmd) is BatchReplaceTextCommand:
        if (cmd.first_check is not None or cmd.learning_observer or cmd.proofread_after is not None
                or cmd.glossary_after is not None or cmd.review_receipt is not None or cmd.translation_values
                or cmd.manual_confirmations_after is not None):
            return None
        # Do not bypass the existing handoff planner or a human correction.
        manual=read_fields(project,_STATE).get('manual_caption_text') or {}
        if getattr(cmd, '_batch_source_root', None) is root:
            from .batch_edit_projection import source_fields
            return source_fields(root, cmd, manual)
        for key in cmd.before:
            row=root.tree.get_by_id(key)
            if row is None:raise ValueError('字幕已删除')
            if key in manual or any(x.id!=key for x in root.tree.query_range(max(0,row.start_ms-200),row.end_ms+200)):
                return None
        def source(values,appearance):
            return {key:dict(text=text,appearance_override=appearance[key]) for key,text in values.items()}
        before=source(cmd.before,cmd.appearance_before)
        after=source(cmd.after,cmd.appearance_after)
        if any('display_handoff' in x for x in cmd.appearance_before.values()):
            return None
        return _rows(root,before,after,repaint=False), _field_domains(('text',))|D.AUTOSAVE
    # Send definition changes with the referencing rows as one transaction.
    from ..projects.studio_project import borrowed_record
    definitions=[]
    for key in ('styles','effects','style_recipes'):
        old=getattr(cmd,'before_'+key)
        if old!=getattr(project,key):
            raise ValueError('样式定义已变化')
        new=getattr(cmd,'after_'+key)
        if old!=new:
            if key=='style_recipes':
                from ..caption_style.style_recipe import whole_recipes
                new=whole_recipes(new,old)
            elif key=='styles':
                new=deepcopy(new)
                for style in new:
                    style.validate()
            changes(borrowed_record(old),borrowed_record(new),[key],definitions)
    if type(cmd) is SetCuePresentationCommand:
        if cmd.after_cue.keys()-set(_APPEARANCE):
            return None
        before,after={cmd.cue_id:cmd.before_cue},{cmd.cue_id:cmd.after_cue}
        repaint=bool(cmd.after_cue.keys() & set(_APPEARANCE[:-1]))
    else:
        if cmd.saved_generations:
            return None
        def mapped(data):
            return {key:{**dict(zip(_APPEARANCE,row)), 'transform':row[-1] or {}} for key,row in data.items()}
        before,after=mapped(cmd.before),mapped(cmd.after)
        repaint=True
    definitions.extend(_rows(root,before,after,repaint=repaint))
    return definitions, _VISUAL|D.CUE_STYLE|D.TRANSFORM|D.AUTOSAVE
