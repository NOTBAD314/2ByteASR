"""Explicit, undoable identity confirmation without replaying ASR or changing text."""
from __future__ import annotations

import copy
from dataclasses import asdict, replace

import re

STASH_KEY = "generated_edit_caption_stash"
_PIECE = re.compile(r'(?:-split-[0-9a-f]{8}|-part-[0-9a-f]{10}|#[^#]*)$')


def belongs(cue_id, own, apart=()):
    """Whether a caption is one of ``own`` or was cut from one, unless its part was given away (``apart``)."""
    while cue_id not in apart:
        if cue_id in own:
            return True
        shorter = _PIECE.sub('', cue_id)
        if shorter == cue_id:
            break
        cue_id = shorter
    return False


def left_out(project):
    """The captions highlights left out: ``cue`` as it was, and its place in the recording."""
    from ..projects.document_read import read_value
    return (read_value(project, 'studio_state', STASH_KEY) or {}).get('entries', [])





def _known(cue_id, among):
    """The caption in ``among`` that this one is, or was cut from; None for a caption made since."""
    while cue_id not in among:
        shorter = _PIECE.sub('', cue_id)
        if shorter == cue_id:
            return None
        cue_id = shorter
    return cue_id


def _owners(organization, holders):
    """Whose caption each one is, from ``{cue id: the speaker who had it}``. The captions of somebody
    merged into that speaker on the board are still their own."""
    first, merged = organization.get('cue_origins') or {}, organization.get('current_speaker_ids') or {}
    return {cue_id: first[cue_id] if cue_id in first and merged.get(first[cue_id]) == holder else holder
            for cue_id, holder in holders.items()}


def give_back_confirmed_captions(result, recovery, label, role, track):
    """Before ``label`` leaves the one speaker that 确认全片只有一人 made: name its captions again.

    A role edit moves the captions of a label that ``recovery['cue_cache']`` lists. The confirmation
    copies no captions there, it keeps who had each one. The list may also be from before the user gave
    captions to somebody else, so what the confirmation says is right; halves of the label's captions
    that were somebody else's by then go to ``recovery['parted_captions']``. Captions that a highlight
    has left out since are named as well. ``result`` is the draft of the role edit; what is used up is
    taken out of its confirmation, and the list has it from then on."""
    organization = result.generation_metadata.get('speaker_organization') or {}
    confirmation = organization.get('single_speaker_confirmation') or {}
    target = confirmation.get('target')
    if not target or label == target or role != 'merge:' + target:
        return
    owners = _owners(organization, confirmation.get('cue_origins') or {})
    if label not in owners.values():
        return
    cache, parted = (recovery.setdefault(key, {}) for key in ('cue_cache', 'parted_captions'))
    rows = [row for row in cache.get(label) or () if isinstance(row, dict) and row.get('id')
            and _known(row['id'], owners) is None]
    apart = [cue_id for cue_id in parted.get(label) or () if _known(cue_id, owners) is None]
    waiting = [entry['cue'] for entry in left_out(result)]
    rows += [dict(asdict(cue), speaker_id=label) for cue in result.cues
             if cue.speaker_id == track and owners.get(_known(cue.id, owners)) == label]
    rows += [dict(row, speaker_id=label) for row in waiting if owners.get(_known(row['id'], owners)) == label]
    cache[label], own = rows, {row['id'] for row in rows}
    apart += [cue_id for cue_id in (*(cue.id for cue in result.cues), *(row['id'] for row in waiting))
              if owners.get(_known(cue_id, owners), label) != label and belongs(cue_id, own)]
    parted.pop(label, None)
    if apart:
        parted[label] = apart
    if not parted:
        del recovery['parted_captions']
    confirmation['cue_origins'] = {cue_id: holder for cue_id, holder in confirmation['cue_origins'].items()
                                   if owners[cue_id] != label}
    (organization.get('current_speaker_ids') or {}).pop(label, None)


def confirm_single_speaker_command(project, *, target_id=None, changed=None):
    """The caller explicitly confirms one person; automatic analysis never calls this.

    Keep every cue's authored appearance. A missing cue style that fell back
    to its former speaker's style is pinned before removing that speaker.
    Only small identity metadata branches are copied; ASR/translation archives
    are never rewritten or materialized by this operation.
    """
    from ..timeline.studio_commands import SpeakerStateCommand
    if not project.speakers:
        raise ValueError('当前工程没有说话人标签。')
    target_id = str(target_id or project.speakers[0].id)
    speakers = {s.id:s for s in project.speakers}
    if target_id not in speakers:
        raise ValueError('目标说话人已经不存在。')
    if len(speakers)==1:
        raise ValueError('当前工程已经只有一个说话人标签。')
    styles = {s.id for s in project.styles}
    from .document_read import caption_list
    cues, held = [], caption_list(project)
    for cue in held:
        style_id = cue.style_id
        if style_id not in styles and cue.base_preset_id not in styles:
            old = speakers.get(cue.speaker_id)
            style_id = old.style_id if old and old.style_id in styles else 'default'
        cues.append(replace(cue,speaker_id=target_id,style_id=style_id))
    target = replace(speakers[target_id],is_host=True)
    recovery = project.generation_metadata.get('speaker_recovery') or {}
    organization = project.generation_metadata.get('speaker_organization') or {}
    labels = set(speakers) | set(recovery.get('roles') or {})
    decisions = dict(organization.get('decisions') or {})
    decisions.update({label:'main' if label==target_id else 'merge:'+target_id for label in labels})
    originals = dict(organization.get('original_speakers') or {})
    originals.update({key:asdict(value) for key,value in speakers.items() if key!=target_id})
    # Who has each caption. A second confirmation still knows whose they were at the first.
    earlier = organization.get('single_speaker_confirmation') or {}
    known = earlier.get('cue_origins') or {}
    holders = dict(known)
    for entry in left_out(project):
        row = entry['cue']
        holders.setdefault(row['id'], row['speaker_id'])
    for cue in held:
        source = _known(cue.id,known) if cue.speaker_id==earlier.get('target') else None
        holders[cue.id] = known[source] if source else cue.speaker_id
    changes = {
        ('speaker_recovery','roles'):{label:'main' if label==target_id else 'merge:'+target_id for label in labels},
        ('speaker_recovery','confirmed_by'):'user_single_speaker',
        ('speaker_recovery','needs_confirmation'):False,
        ('speaker_recovery','unconfirmed_candidates'):[],
        ('speaker_organization','needs_manual_host_selection'):False,
        ('speaker_organization','decisions'):decisions,
        ('speaker_organization','original_speakers'):originals,
        ('speaker_organization','single_speaker_confirmation'):{
            'target':target_id,'members':sorted(labels),'confirmed_by':'user',
            'cue_origins':_owners(organization,holders),
            'style_rule':'preserve_each_cue_effective_style'},
    }
    if organization.get('current_speaker_ids'):
        changes['speaker_organization','current_speaker_ids'] = {}
    before = {path:(path[1] in (project.generation_metadata.get(path[0]) or {}),
                   copy.deepcopy((project.generation_metadata.get(path[0]) or {}).get(path[1]))) for path in changes}
    old_roots = {key:key in project.generation_metadata for key,_ in changes}
    old_view = {key:(key in project.studio_state,copy.deepcopy(project.studio_state.get(key)))
                for key in ('speaker_track_order','speaker_roles')}
    roles = dict(project.studio_state.get('speaker_roles') or {})
    roles.update(grouped=False,expanded=False,auto={target_id:'main'},manual={target_id:'main'})

    class Command(SpeakerStateCommand):
        journal_delta = None        # it writes metadata too: the whole project is compared

        def __init__(self):
            super().__init__(project,[target],cues,'确认全片为同一位说话人',changed,held=held)
            self.error = ''

        def _apply_identity(self, forward):
            backup = project.generation_metadata,project.studio_state,project.cues,project.speakers
            metadata = dict(project.generation_metadata)
            for root in old_roots:
                branch = dict(metadata.get(root) or {})
                for path, value in changes.items():
                    if path[0]!=root:continue
                    present, desired = (True,value) if forward else before[path]
                    if present:branch[path[1]]=copy.deepcopy(desired)
                    else:branch.pop(path[1],None)
                if branch or old_roots[root]:metadata[root]=branch
                else:metadata.pop(root,None)
            state = dict(project.studio_state)
            for key,value in (('speaker_track_order',[target_id]),('speaker_roles',roles)):
                present,desired = (True,value) if forward else old_view[key]
                if present:state[key]=copy.deepcopy(desired)
                else:state.pop(key,None)
            project.generation_metadata,project.studio_state = metadata,state
            self.error = ''
            try:
                self._apply(forward)
            except Exception as error:
                project.generation_metadata,project.studio_state,project.cues,project.speakers = backup
                self.error = f'{type(error).__name__}: {error}'
                if changed:changed()

        def redo(self):self._apply_identity(True)
        def undo(self):self._apply_identity(False)
    return Command()
