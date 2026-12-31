"""One immutable target snapshot for style and caption geometry operations."""

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import lookup_for_runtime

from twobyteasr.projects.document_read import read_cues, read_lookup, root_of
from dataclasses import dataclass
from operator import itemgetter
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


def _speaker_owners(project, speakers):
    roles=read_fields(project, 'generation_metadata').get('speaker_recovery',{}).get('roles',{})
    decisions=read_fields(project, 'generation_metadata').get('speaker_organization',{}).get('decisions',{})
    result={}
    for original in speakers:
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
    by_speaker=kind=='speaker' and ids is None
    root=None if bounded else root_of(project)
    if root is not None:pairs=root.identities()
    else:
        pairs=[(c.id,c.speaker_id) for c in cues]
        locked.update(str(c.id) for c in cues if getattr(c,'locked',False))
    owners={}
    if locked_speakers or by_speaker:
        owners=_speaker_owners(project,root.tree.lanes if root is not None else {speaker for _,speaker in pairs})
    speakers=None
    if bounded:pass
    elif ids is not None:wanted=target_ids(project,ids)
    elif kind=='all':wanted=None
    elif kind=='current':wanted=target_ids(project,[current]) if current else set()
    elif kind=='speaker':
        current_ids=target_ids(project,[current])
        if root is not None:reference=next((row.speaker_id for key in current_ids if (row:=root.tree.get_by_id(key)) is not None),None)
        else:reference=next((speaker for key,speaker in pairs if key in current_ids),None)
        wanted=None
        speakers=frozenset(key for key,owner in owners.items() if reference is not None and owner==owners[reference])
    else:
        selection=getattr(getattr(page,'selection_model',None),'scope',None)
        if selection is None:wanted=set()
        else:
            from ..timeline.selection_scope import SelectionMode
            if root is not None and selection.mode==SelectionMode.EXPLICIT_IDS:
                wanted={key for key in selection.explicit_ids if root.tree.get_by_id(key) is not None}
            else:
                order=[c.id for c in getattr(getattr(page,'timeline',None),'_cues_by_start',())] or [key for key,_ in pairs]
                wanted=target_ids(project,selection.materialize(order))
    if language!='translation':empty=()
    elif root is not None:empty=root.untranslated()
    else:
        translations=translations_of(read_fields(project, 'generation_metadata'))
        empty={key for key,_ in pairs if (wanted is None or key in wanted) and not translation_for_cue(translations,key)}
    translation_locked=language=='translation' and 'translation' in locked_speakers
    # The inspector asks for the same captions several times per selection and edit.
    # Text and timing edits keep both per-document answers, so they keep this one too.
    key=(project,pairs,empty,wanted,speakers,locked,locked_speakers,owners) if root is not None else None
    cache=vars(page).setdefault('_presentation_scopes',{}) if key is not None and hasattr(page,'__dict__') else {}
    known=cache.get((kind,language))
    if known is not None and all(a is b for a,b in zip(known[0][:3],key)) and known[0][3:]==key[3:]:return known[1]
    # The all-original ID query after undo often has the exact immutable
    # file order already. Never shortcut a selection, language or lock test.
    if (root is not None and kind == 'all' and language == 'original' and ids is None
            and not locked and not locked_speakers):
        order = root.tree.original_order
        eligible = order if type(order) is tuple else tuple(map(itemgetter(0), pairs))
        result = PresentationScope(str(project.project_id), kind, language, eligible)
        cache[kind, language] = key, result
        return result
    eligible=[];skipped=[];missing=[]
    for identity,speaker in pairs:
        if wanted is not None and identity not in wanted or speakers is not None and speaker not in speakers:continue
        if (str(identity) in locked or translation_locked
                or (locked_speakers and (speaker in locked_speakers or owners[speaker] in locked_speakers))):
            skipped.append(identity)
        elif identity in empty:missing.append(identity)
        else:eligible.append(identity)
    result=PresentationScope(str(project.project_id),kind,language,tuple(eligible),tuple(skipped),tuple(missing))
    cache[kind,language]=key,result
    return result


def selection_face_ids(page, root, scope):
    """Return None only for the current, proven full original selection.

    The inspector reads every face in this case. Building a temporary set
    of every ID and intersecting every leaf would ask the same question
    again. Never infer this from the number of selected rows alone.
    """
    import os
    if (scope.scope == 'all' and scope.layer == 'original'
            and os.getenv('TWOBYTE_SELECTION_SCOPE', os.getenv('TWOBYTE_SUBTITLE_INDEX')) == '1'
            and not scope.locked_ids and not scope.missing_layer_ids
            and len(scope.cue_ids) == len(root.tree)):
        saved = getattr(page, '_presentation_scopes', {}).get(('all', 'original'))
        if saved is not None and saved[1] is scope:
            project, pairs, _, wanted, speakers, locked, locked_speakers, _ = saved[0]
            if (wanted is None and speakers is None and not locked and not locked_speakers
                    and project is page.project and root_of(project) is root
                    and pairs is root.known('_identities')):
                return None
    return set(scope.cue_ids)


def describe_scope(page, scope):
    from ..i18n import tr
    layer = tr({'original':'原文', 'translation':'译文', 'group':'双语整组'}[scope.layer])
    count = len(scope.cue_ids)
    if scope.scope == 'current':
        text = tr('当前字幕 · {layer} · 共 {count} 条', layer=layer, count=count)
    elif scope.scope == 'selected':
        text = tr('已选 {count} 条 · {layer}', count=count, layer=layer)
    elif scope.scope == 'speaker':
        cue = read_lookup(page.project).get(page.selected_cue_id)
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
