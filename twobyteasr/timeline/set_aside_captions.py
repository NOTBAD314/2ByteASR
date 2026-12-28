"""The edits a film goes through while a speaker is ignored, kept for their return.

``speaker_recovery.apply_candidate_role`` takes an ignored speaker's captions off the timeline and
keeps them as rows in ``generation_metadata['speaker_recovery']['cue_cache']``. A cut moves the
captions on the timeline, so it cannot reach those rows. While somebody is set aside, every edit
that moves the whole film or rewrites the whole script is therefore noted in
``studio_state[KEY]``, inside that edit's own undo step, and ``come_back`` puts the rows through
the same edits, with the same functions, when the speaker returns.

The rows are not rewritten at each cut: they belong to the recognition evidence, one large file
that every save would then have to write again.

``studio_state[KEY]`` is ``{'version': 1, 'edits': [...], 'since': {label: count}}``. ``count`` is
how many of the edits came before the label was ignored; a label without one was there for all.
Somebody merged into an ignored speaker is set aside, and comes back, with that speaker's rows.

A caption that a highlight left out waits elsewhere, in ``studio_state[STASH_KEY]``, with the speaker
it had then. ``holders`` tells who has that speaker's captions by now.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from functools import cache

KEY = 'set_aside_edits'
# What ``come_back`` may change besides, in ``studio_state`` and in ``generation_metadata``.
STATE_KEYS = ('caption_timeline', 'term_word_overrides', 'cue_statuses', 'generated_edit_caption_stash',
              'manual_caption_text')
METADATA_KEYS = ('translation_records', 'translations')
# What a split, a cut through the middle and an older projection add to a caption's id.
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


def _metadata(project, key):
    """One entry of ``generation_metadata``, read without making a published project unpack its captions."""
    from ..projects.document_read import read_value
    attrs = vars(project)
    root = attrs.get('_caption_revision')
    bank = getattr(attrs.get('_formal_owner'), 'banks', {}).get('generation_metadata')
    if 'generation_metadata' in attrs or root is None:
        try:
            value = read_value(project, 'generation_metadata', key)
        except (OSError, ValueError):
            return {}                       # its file is gone or damaged: nobody can come back from it
    elif bank is not None:
        value = bank.peek(key)              # an older project's inventory is added on opening
    else:
        import marshal
        base = getattr(root, 'base', None) or root
        kept = vars(base).setdefault('_set_aside_metadata', {})
        if key not in kept:
            blob = base.metadata_blobs.get(key)
            kept[key] = marshal.loads(blob) if blob is not None else None
        value = kept[key]
    return value if isinstance(value, Mapping) else {}


def _recovery(project):
    """The speaker inventory."""
    return _metadata(project, 'speaker_recovery')


def holders(project, roles=None):
    """Who has a speaker's captions now. The function returned takes the speaker and gives the track
    their captions are on, or the label they are ignored under, or None when that track was deleted.

    Merging, game sound and ignoring move the captions on the timeline and take the speaker off the
    list, but leave a record; captions that waited elsewhere meanwhile follow it here."""
    from ..recognition.speaker_recovery import anonymous_snapshot
    listed = {speaker.id for speaker in project.speakers}
    recovery = _recovery(project)
    roles = (recovery.get('roles') or {}) if roles is None else roles
    organization = _metadata(project, 'speaker_organization')
    merged, decisions = (organization.get(key) or {} for key in ('current_speaker_ids', 'decisions'))
    # Until 2026-12-27 a batch decision left these captions as they were.
    batch = {'background': 'GAME_BACKGROUND', 'single': 'SUBTITLES', 'identity_delete': 'SUBTITLES'}

    @cache
    def holder(speaker):
        passed = set()
        while speaker not in listed and speaker not in passed:
            passed.add(speaker)
            role = str(roles.get(speaker, ''))
            if speaker in merged:
                speaker = merged[speaker]
            elif role.startswith('merge:'):
                speaker = role[6:]
            elif role == 'ignore':
                return speaker
            elif role == 'game' or (role == 'unconfirmed' and not anonymous_snapshot(recovery)):
                speaker = 'GAME_BACKGROUND'
            elif decisions.get(speaker) in batch:
                speaker = batch[decisions[speaker]]
            else:
                break
        # A project without a list, or with captions of somebody it does not list, still shows them.
        shown = speaker in listed or not (listed or roles) or any(cue.speaker_id == speaker for cue in project.cues)
        return speaker if shown else None
    return holder


def left_out(project):
    """The captions highlights left out: ``cue`` as it was, and its place in the recording."""
    from ..projects.document_read import read_value
    from .studio_caption_timeline import STASH_KEY
    return (read_value(project, 'studio_state', STASH_KEY) or {}).get('entries', [])


def keep_left_out(state, entries):
    """``entries`` instead of those in ``state``, a draft of ``studio_state``."""
    from .studio_caption_timeline import STASH_KEY
    if entries:
        state[STASH_KEY] = {'version': 1, **(state.get(STASH_KEY) or {}), 'entries': entries}
    else:
        state.pop(STASH_KEY, None)


def on_the_timeline(project, entries):
    """Which of these left-out captions have a track to return to: ``[(entry, track or None)]``."""
    holder = holders(project)
    ignored = {label for label, role in (_recovery(project).get('roles') or {}).items() if role == 'ignore'}
    ignored -= {speaker.id for speaker in project.speakers}
    found = [(entry, holder(entry['cue']['speaker_id'])) for entry in entries]
    return [(entry, None if track in ignored else track) for entry, track in found]


def claim(project, label, place, holder, labels, cached, apart=(), destination=None):
    """The left-out captions that go where ``label`` goes from ``place``, the track or the ignored
    label that has its captions now. ``labels`` are all that have a role, ``holder`` is as of before
    the change. From here on these captions carry the label, and no others do; nor do others carry
    ``destination``, a label that gets its own track again."""
    entries, mine = [], []
    for entry in left_out(project):
        cue = entry['cue']
        speaker, now = cue['speaker_id'], holder(cue['speaker_id'])
        ours = now == place and (label in (place, speaker) or belongs(cue['id'], cached, apart))
        if ours:                            # those merged into the label keep their own
            name = speaker if place == label and speaker in labels else label
        else:
            name = speaker if speaker in labels and speaker not in (label, destination) else now or speaker
        if name != speaker:
            entry = dict(entry, cue=dict(cue, speaker_id=name))
        if ours:
            mine.append(entry)
        entries.append(entry)
    if entries:
        keep_left_out(project.studio_state, entries)
    return mine


def waiting(project):
    """The ignored labels that have captions to come back."""
    recovery = _recovery(project)
    roles, saved = recovery.get('roles'), recovery.get('cue_cache') or {}
    if not isinstance(roles, Mapping):
        return set()
    ignored = {label for label, role in roles.items() if role == 'ignore'}
    raw = recovery.get('allow_raw_recovery') is not False
    people = {label for label in ignored if raw or saved.get(label)}
    if people != ignored and (entries := left_out(project)):
        # A label put back on the list by a batch decision keeps its role; its captions are not away.
        away = ignored.difference(speaker.id for speaker in project.speakers)
        people |= away.intersection(map(holders(project), {entry['cue']['speaker_id'] for entry in entries}))
    return people


def note(state, people, kind, *, locked=None, **values):
    """Add one edit to ``state`` (the draft of ``studio_state`` that the edit commits).

    ``people`` is ``waiting(project)``: with nobody set aside nothing is kept. ``locked`` belongs to
    an edit that moves captions: a locked caption track, or one told not to follow ripples, stays
    where it is, and so do the captions set aside from it.
    """
    if not people:
        return
    from .studio_caption_timeline import DISABLED_KEY
    still = set() if locked is None else {*locked, *state.get(DISABLED_KEY, ())}
    book = state.get(KEY) or {'version': 1, 'edits': []}
    edit = dict(kind=kind, **values)
    if kept := sorted(still.intersection(people)):
        edit['kept'] = kept
    state[KEY] = dict(book, edits=[*book['edits'], edit])


def note_sequence(project, people, before, after, *, restore, locked=()):
    """A whole new arrangement: highlights, or the return to the full recording (``restore``).
    ``project`` is the draft that has it; ``assets`` say which files these are, wherever they go."""
    from ..projects.studio_project import _normalized_media_source
    from .studio_caption_timeline import media_paths

    def brief(sequence):
        rows = [segment.to_dict() for segment in sequence.segments]
        for row in rows:
            if row['source_path'] == sequence.source_path:
                row['source_path'] = ''
        return dict(source_path=sequence.source_path, source_duration_ms=sequence.source_duration_ms,
                    empty_timeline=sequence.empty_timeline, segments=rows)
    if people:
        used = {_normalized_media_source(path) for sequence in (before, after)
                for path in (sequence.source_path, *(segment.source_path for segment in sequence.segments))}
        assets = {path: asset for asset, path in media_paths(project).items() if path in used}
        note(project.studio_state, people, 'sequence', locked=locked, before=brief(before), after=brief(after),
             restore=bool(restore), assets=assets)


def seen(project, label):
    """How many of the noted edits came before ``label`` was ignored."""
    return (project.studio_state.get(KEY) or {}).get('since', {}).get(label, 0)


def settle(state, people, label, count=None):
    """After ``label`` changed its role, with ``people`` ignored now. Its rows have been through
    ``count`` of the noted edits (None: they were just taken off the timeline, so through all).

    Edits that everyone has been through go; the note goes with the last of them."""
    book = state.get(KEY)
    if not book:
        return
    edits, since = book['edits'], book.get('since', {})
    counts = {key: since.get(key, 0) for key in people}
    if label in counts:
        counts[label] = len(edits) if count is None else count
    first = min(counts.values(), default=len(edits))
    if first == len(edits):
        state.pop(KEY)
    else:
        state[KEY] = {'version': 1, 'edits': edits[first:],
                      'since': {key: count - first for key, count in counts.items() if count > first}}


def captions(project):
    """Every caption set aside, as it was: for a change to what is kept by caption id."""
    from ..projects.studio_project import StudioCue
    saved = _recovery(project).get('cue_cache') or {}
    present = {cue.id for cue in project.cues}
    return [StudioCue(**copy.deepcopy(row)) for label in waiting(project)
            for row in saved.get(label, ()) if row['id'] not in present]


def come_back(project, cues, count, *, label, track, mine=()):
    """``cues`` and ``mine``, the left-out captions that wait with them, as the film is now. They were
    ignored on ``track`` after ``count`` of the noted edits and return as ``label``. Those whose part
    of the film is gone stay away.

    ``project`` is the draft of the role change. Word times, review marks, translations and
    captions a highlight left out go into it; its banks are replaced, never changed in place.
    """
    edits = (project.studio_state.get(KEY) or {}).get('edits', [])[count:]
    ids = {cue.id for cue in cues} | {entry['cue']['id'] for entry in mine}
    if edits and (cues or mine):
        film = _film(project, cues, ids, mine)
        whole = _replay(film, edits, track)
        cues = film.cues
        # Back in one piece: what a highlight had left of it goes, whoever has that by now.
        project.cues = [cue for cue in project.cues if cue.id not in whole]
        _merge_state(project, film, ids | whole)
        _merge_records(project, film, ids)
        others = [entry for entry in left_out(project) if not any(entry is own for own in mine)]
        mine = [dict(entry, cue=dict(entry['cue'], speaker_id=label)) if entry['cue']['speaker_id'] == track else entry
                for entry in left_out(film)]
        keep_left_out(project.studio_state, [*others, *mine])
    _show_translations(project, cues)
    return cues, mine


def _film(project, cues, ids, entries):
    """A film of nothing but these captions, with their own copies of everything the edits touch."""
    from ..projects.studio_project import StudioMedia, StudioSpeaker, SubtitleProject
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, records_of
    from .hand_typed import KEY as TYPED
    from .studio_caption_timeline import KEY as TIMELINE
    from .studio_edit_sequence import source_cue_id_of
    state, metadata = project.studio_state, project.generation_metadata
    own = lambda bank: {key: copy.deepcopy(bank[key]) for key in ids if key in bank}
    speakers = {cue.speaker_id for cue in cues} | {entry['cue']['speaker_id'] for entry in entries}
    film = SubtitleProject(StudioMedia(project.media.path, duration_ms=project.media.duration_ms), cues=cues,
                           speakers=[StudioSpeaker(speaker) for speaker in sorted(speakers)],
                           asr_evidence=project.asr_evidence, render_settings={'_cue_domain': 'timeline'})
    film.studio_state = {TIMELINE: {'version': 1, 'instances': own((state.get(TIMELINE) or {}).get('instances', {}))},
                         'term_word_overrides': own(state.get('term_word_overrides', {})),
                         'locked_cue_ids': [key for key in state.get('locked_cue_ids') or () if key in ids]}
    typed = state.get(TYPED) or {}          # kept by the id of the caption a projected one stands for
    if typed := {key: typed[key] for key in ids.union(map(source_cue_id_of, ids)) if key in typed}:
        film.studio_state[TYPED] = typed
    film.media_pool = project.media_pool    # where the files are now; the edits do not touch it
    keep_left_out(film.studio_state, copy.deepcopy(list(entries)))
    if 'language' in metadata:
        film.generation_metadata['language'] = copy.deepcopy(metadata['language'])
    if records := records_of(project):
        film.generation_metadata[RECORDS_KEY] = dict(metadata[RECORDS_KEY], records=own(records))
    return film


def _replay(film, edits, label):
    """Put ``film`` through ``edits``; returns the ids that captions back in one piece had or left behind."""
    from .frame_hold import _open_captions
    from .studio_caption_timeline import (media_paths, remap_captions_to_sequence, restore_generated_edit_captions,
                                          source_now, stash_generated_edit_captions)
    from .studio_edit_sequence import EditSequence
    from ..projects.studio_project import _normalized_media_source
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, _empty_container
    paths = media_paths(film)

    def arrangement(edit, name):
        """As noted, with every file where it is now."""
        def now(row):
            path = _normalized_media_source(row['source_path'])
            return dict(row, source_path=path and source_now(paths, path, edit.get('assets', {}).get(path)))
        noted = edit[name]
        return EditSequence.from_dict(dict(now(noted), segments=[now(row) for row in noted['segments']]))

    cuts, whole = [], set()
    for edit in edits:
        kind, stays = edit['kind'], label in edit.get('kept', ())
        if stays and not edit.get('restore'):
            continue
        if kind == 'cut':
            cuts.extend((a, b) for a, b in reversed(edit['ranges']))
            continue
        _cut(film, cuts)
        cuts = []
        if kind == 'open':
            _open_captions(film, edit['at'], edit['width'], ())
        elif kind == 'sequence':
            before, after = arrangement(edit, 'before'), arrangement(edit, 'after')
            # Back to the full recording: a track that stays put still gets back what a highlight left out.
            dropped = () if stays else remap_captions_to_sequence(film, before, after)[1]
            if edit['restore']:
                for entry in left_out(film):
                    whole.update([entry['cue']['id']], entry.get('parts') or ())
                if records := restore_generated_edit_captions(film, after.source_path):
                    film.generation_metadata.setdefault(RECORDS_KEY, _empty_container())['records'].update(records)
            else:
                stash_generated_edit_captions(film, dropped)
            # A caption two highlights left out comes back twice; ``ClipEditCommand`` keeps the later.
            film.cues = list({cue.id: cue for cue in film.cues}.values())
        elif kind == 'script':
            from ..studio.studio_chinese_script import ConvertChineseScriptCommand
            command = ConvertChineseScriptCommand(film, edit['script'])
            command._mutate(command.after)
        else:
            raise ValueError(f'未知的剪辑记录：{kind}')
    _cut(film, cuts)
    return whole


def _cut(film, cuts):
    """The deletions in turn, as ``_ripple_rows`` makes them; a caption that only moves is moved once, by the sum."""
    if not cuts:
        return
    from .studio_caption_timeline import _ripple_rows, shift_caption
    done, queue = [], [(cue, 0) for cue in film.cues]
    for cue, first in queue:
        moved = 0
        for index in range(first, len(cuts)):
            a, b = cuts[index]
            if cue.end_ms + moved <= a:
                continue
            if cue.start_ms + moved >= b:
                moved -= b - a
                continue
            if moved:
                shift_caption(film, cue, moved)
            film.cues = [cue]
            _ripple_rows(film, a, b)
            queue.extend((piece, index + 1) for piece in film.cues)
            break
        else:
            if moved:
                shift_caption(film, cue, moved)
            done.append(cue)
    film.cues = sorted(done, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))


def _merge_state(project, film, ids):
    """``ids``: the captions whose word overrides are now what the film has, if anything."""
    from .hand_typed import KEY as TYPED
    from .studio_caption_timeline import KEY as TIMELINE
    state, own = project.studio_state, film.studio_state
    timeline = state.get(TIMELINE) or {'version': 1}
    state[TIMELINE] = dict(timeline, instances={**timeline.get('instances', {}), **own[TIMELINE]['instances']})
    if own.get('cue_statuses'):
        state['cue_statuses'] = {**state.get('cue_statuses', {}), **own['cue_statuses']}
    overrides = state.get('term_word_overrides') or {}
    others = {key: value for key, value in overrides.items() if key not in ids}
    if others != overrides or own.get('term_word_overrides'):
        state['term_word_overrides'] = {**others, **own.get('term_word_overrides', {})}
    if own.get(TYPED):
        state[TYPED] = {**state.get(TYPED, {}), **own[TYPED]}


def _merge_records(project, film, ids):
    """Translations as the edits left them; a caption that is gone for good takes its own along."""
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, RENDER_KEY, records_of
    metadata = project.generation_metadata
    gone = ids - {cue.id for cue in film.cues} - {entry['cue']['id'] for entry in left_out(film)}
    if records := {**records_of(project), **records_of(film)}:
        metadata[RECORDS_KEY] = dict(metadata.get(RECORDS_KEY) or film.generation_metadata[RECORDS_KEY], records={
            key: record for key, record in records.items() if key not in gone})
    if gone & (metadata.get(RENDER_KEY) or {}).keys():
        metadata[RENDER_KEY] = {key: text for key, text in metadata[RENDER_KEY].items() if key not in gone}


def _show_translations(project, cues):
    """Editing any translation lists again only the captions on the timeline; put the returning ones back."""
    from ..subtitle_rules.subtitle_translation import RENDER_KEY, records_of
    records = records_of(project)
    view = project.generation_metadata.get(RENDER_KEY) or {}
    texts = {cue.id: str((records.get(cue.id) or {}).get('text') or '') for cue in cues}
    missing = {key: text for key, text in texts.items() if text.strip() and view.get(key) != text}
    if missing:
        project.generation_metadata[RENDER_KEY] = {**view, **missing}
