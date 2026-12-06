"""One immutable target snapshot for style and caption geometry operations."""

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import lookup_for_runtime

from twobyteasr.projects.document_read import read_cues
from dataclasses import dataclass
from ..caption_style.caption_layer_transform import target_ids
from ..caption_style.bilingual_layout import translation_for_cue,translations_of


@dataclass(frozen=True)
class PresentationScope:
    project_id: str
    scope: str
    layer: str
    cue_ids: tuple[str,...]
    locked_ids: tuple[str,...]=()
    missing_layer_ids: tuple[str,...]=()


def _speaker_owners(project, cues=None):
    roles=read_fields(project, 'generation_metadata').get('speaker_recovery',{}).get('roles',{})
    decisions=read_fields(project, 'generation_metadata').get('speaker_organization',{}).get('decisions',{})
    result={}
    for original in {cue.speaker_id for cue in (project.cues if cues is None else cues)}:
        identity=original;seen=set()
        while identity not in seen:
            seen.add(identity)
            role=roles.get(identity,'')
            if decisions.get(identity) in {'restored','main'} or not str(role).startswith('merge:'):
                break
            identity=role[6:]
        else:identity=original
        result[original]=identity
    return result


def capture_scope(page, *, scope=None, layer=None, ids=None):
    project=getattr(page,'project',None)
    kind=scope or (page.style_scope.currentData() if hasattr(page,'style_scope') else 'current')
    language=layer or (page.style_layer.currentData() if hasattr(page,'style_layer') else 'original') or 'original'
    if language=='linked':language='group'
    if kind not in {'current','selected','speaker','all'}:raise ValueError('Unknown presentation scope')
    if language not in {'original','translation','group'}:raise ValueError('Unknown presentation layer')
    if project is None:return PresentationScope('',kind,language,())
    cues=read_cues(project);current=str(getattr(page,'selected_cue_id','') or '')
    # A single inspector target has no ordering ambiguity. Reuse the canonical
    # runtime lookup instead of constructing all IDs/speaker owners eight times
    # per click. Detached projections and bulk scopes retain the full path.
    single=None
    if ids is None and kind=='current':single=(current,) if current else ()
    elif ids is None and kind=='selected':
        selection=getattr(getattr(page,'selection_model',None),'scope',None)
        from ..timeline.selection_scope import SelectionMode
        if selection is not None and selection.mode==SelectionMode.EMPTY:single=()
        elif (selection is not None and selection.mode==SelectionMode.EXPLICIT_IDS
              and len(selection.explicit_ids)==1):single=tuple(selection.explicit_ids)
    runtime=getattr(project,'_studio_state_runtime',None)
    bounded=single is not None and runtime is not None and (getattr(runtime,'_view_cues',None) is cues or
        (getattr(cues,'tree',None) is not None and getattr(runtime,'_caption_tree',None) is cues.tree))
    if bounded:
        lookup=lookup_for_runtime(runtime)
        found=[lookup[key] for key in single if key in lookup]
        bounded=len(found)==len(single)
    if bounded:
        cues=found;wanted={c.id for c in cues}
    locked_speakers=set(read_fields(project, 'studio_state').get('locked_speakers',()))|set(getattr(getattr(page,'timeline',None),'locked_speakers',()))
    locked={str(item) for item in read_fields(project, 'studio_state').get('locked_cue_ids',())}
    owners=_speaker_owners(project,cues) if locked_speakers or (kind=='speaker' and ids is None) else {}
    if bounded:pass
    elif ids is not None:wanted=target_ids(project,ids)
    elif kind=='all':wanted=None
    elif kind=='current':wanted=target_ids(project,[current]) if current else set()
    elif kind=='speaker':
        current_ids=target_ids(project,[current])
        reference=next((c for c in cues if c.id in current_ids),None)
        wanted={c.id for c in cues if reference is not None and owners[c.speaker_id]==owners[reference.speaker_id]}
    else:
        selection=getattr(getattr(page,'selection_model',None),'scope',None)
        if selection is None:wanted=set()
        else:
            order=[c.id for c in getattr(getattr(page,'timeline',None),'_cues_by_start',())] or [c.id for c in cues]
            wanted=target_ids(project,selection.materialize(order))
    translations=translations_of(read_fields(project, 'generation_metadata')) if language=='translation' else {}
    translation_locked=language=='translation' and 'translation' in locked_speakers
    eligible=[];skipped=[];missing=[]
    for cue in cues:
        if wanted is not None and cue.id not in wanted:continue
        if (getattr(cue,'locked',False) or str(cue.id) in locked or translation_locked
                or (locked_speakers and (cue.speaker_id in locked_speakers or owners[cue.speaker_id] in locked_speakers))):
            skipped.append(cue.id)
        elif language=='translation' and not translation_for_cue(translations,cue.id):missing.append(cue.id)
        else:eligible.append(cue.id)
    return PresentationScope(str(project.project_id),kind,language,tuple(eligible),tuple(skipped),tuple(missing))


def describe_scope(page, scope):
    from ..i18n import tr
    layer = tr({'original':'原文', 'translation':'译文', 'group':'双语整组'}[scope.layer])
    count = len(scope.cue_ids)
    if scope.scope == 'current':
        text = tr('当前字幕 · {layer} · 共 {count} 条', layer=layer, count=count)
    elif scope.scope == 'selected':
        text = tr('已选 {count} 条 · {layer}', count=count, layer=layer)
    elif scope.scope == 'speaker':
        cue = next((c for c in page.project.cues if c.id == page.selected_cue_id), None)
        text = tr('说话人 {speaker} · {layer} · 共 {count} 条', speaker=cue.speaker_id if cue else '—', layer=layer, count=count)
    else:
        text = tr('全部{layer} · 共 {count} 条', layer=layer, count=count)
    if scope.locked_ids:
        text += ' · ' + tr('跳过锁定 {count} 条', count=len(scope.locked_ids))
    if scope.missing_layer_ids:
        text += ' · ' + tr('缺少译文 {count} 条', count=len(scope.missing_layer_ids))
    return text


def report_scope(page,scope,*,applied=None,label=''):
    from ..i18n import tr
    count=len(scope.cue_ids) if applied is None else applied
    message=(tr('已应用 {count} 条字幕',count=count) if count else
             tr('当前范围 {count} 条字幕的该项已一致',count=len(scope.cue_ids)) if scope.cue_ids else
             tr('当前范围没有可编辑字幕'))
    if label:message=label+' · '+message
    if scope.locked_ids:message+=' · '+tr('跳过锁定 {count} 条',count=len(scope.locked_ids))
    if scope.missing_layer_ids:message+=' · '+tr('缺少译文 {count} 条',count=len(scope.missing_layer_ids))
    page._last_presentation_scope=scope
    show=getattr(page,'_show_studio_hint',None)
    if callable(show):show(message)
    return message
