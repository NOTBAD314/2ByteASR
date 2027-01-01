"""The edits a film goes through while a speaker is ignored, kept for their return.

``speaker_recovery.apply_candidate_role`` takes an ignored speaker's captions off the timeline and
keeps them as rows in ``generation_metadata['speaker_recovery']['cue_cache']``. A cut moves the
captions on the timeline, so it cannot reach those rows. While somebody is set aside, every edit
that moves the whole film or rewrites the whole script is therefore noted in
``studio_state[KEY]``, inside that edit's own undo step, and ``come_back`` puts the rows through
the same edits, with the same functions, when the speaker returns. A cut that the document writer makes by
itself (``native_projection.along``) is noted by the writer, in the same step.

The captions that a highlight had left out before wait with them: those of an ignored speaker stay
in ``studio_state[STASH_KEY]`` as they are and go through the same edits (``left_out_captions``
has the others). ``holders`` tells who has a speaker's captions by now.

The rows are not rewritten at each cut: they belong to the recognition evidence, one large file
that every save would then have to write again.

``studio_state[KEY]`` is ``{'version': 1, 'edits': [...], 'since': {label: count}}``. ``count`` is
how many of the edits came before the label was ignored; a label without one was there for all.
Somebody merged into an ignored speaker is set aside, and comes back, with that speaker's rows.

The 2.0 daily versions of 2026-12-24 to 2027-01-01 noted no edits. They kept the arrangement of the film
as it was when somebody was ignored (``speaker_recovery[FILM][label]``); for these the whole way from
there to the film of today is one edit. The record goes when they come back, and no new one is made.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from dataclasses import replace
from functools import cache
from types import SimpleNamespace

KEY = 'set_aside_edits'
FILM = 'cue_cache_film'
TIMELINE, STASH_KEY = 'caption_timeline', 'generated_edit_caption_stash'     # as studio_caption_timeline has them
# What ``come_back`` may change besides, in ``studio_state`` and in ``generation_metadata``.
STATE_KEYS = (TIMELINE, 'term_word_overrides', 'cue_statuses', STASH_KEY, 'manual_caption_text')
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


def _listed(project):
    """The speakers that have a track. Only looked at: a published project lends nothing for it."""
    from ..projects.save_ownership import access
    with access(project):
        return {speaker.id for speaker in project.speakers}


def ways(project, roles=None):
    """The way a speaker's captions went: the function returned takes the speaker and gives everyone
    who had them, in turn. The last has them now. That one is not on the list when they are ignored,
    or when that track was deleted.

    Merging, game sound and ignoring move the captions on the timeline and take the speaker off the
    list, but leave a record; captions that waited elsewhere meanwhile follow it here."""
    from ..recognition.speaker_recovery import anonymous_snapshot
    listed = _listed(project)
    recovery = _recovery(project)
    roles = (recovery.get('roles') or {}) if roles is None else roles
    organization = _metadata(project, 'speaker_organization')
    merged, decisions = (organization.get(key) or {} for key in ('current_speaker_ids', 'decisions'))
    # Until 2026-12-27 a batch decision left these captions as they were.
    batch = {'background': 'GAME_BACKGROUND', 'single': 'SUBTITLES', 'identity_delete': 'SUBTITLES'}

    @cache
    def way(speaker):
        passed = []
        while speaker not in passed:
            passed.append(speaker)
            role = str(roles.get(speaker, ''))
            if speaker in listed:
                break
            if speaker in merged:
                speaker = merged[speaker]
            elif role.startswith('merge:'):
                speaker = role[6:]
            elif role == 'ignore':
                break
            elif role == 'game' or (role == 'unconfirmed' and not anonymous_snapshot(recovery)):
                speaker = 'GAME_BACKGROUND'
            elif decisions.get(speaker) in batch:
                speaker = batch[decisions[speaker]]
            else:
                break
        return passed
    return way


def holders(project, roles=None):
    """Who has a speaker's captions now: the function returned takes the speaker. See ``ways``."""
    way = ways(project, roles)
    return lambda speaker: way(speaker)[-1]


def left_out(project):
    """The captions highlights left out: ``cue`` as it was, and its place in the recording."""
    from ..projects.document_read import read_value
    return (read_value(project, 'studio_state', STASH_KEY) or {}).get('entries', [])


def keep_left_out(state, entries):
    """``entries`` instead of those in ``state``, a draft of ``studio_state``."""
    if entries:
        state[STASH_KEY] = {'version': 1, **(state.get(STASH_KEY) or {}), 'entries': entries}
    else:
        state.pop(STASH_KEY, None)


def _ignored(project):
    """The labels whose captions are off the timeline: a batch decision may list a label again without its role."""
    roles = _recovery(project).get('roles')
    ignored = {label for label, role in roles.items() if role == 'ignore'} if isinstance(roles, Mapping) else set()
    return ignored.difference(_listed(project)) if ignored else ignored


def on_the_timeline(project, entries):
    """Which of these left-out captions have a track to return to: ``[(entry, track or None)]``.

    None says that their speaker is ignored. A track that was deleted returns with them."""
    holder, ignored = holders(project), _ignored(project)
    found = [(entry, holder(entry['cue']['speaker_id'])) for entry in entries]
    return [(entry, None if track in ignored else track) for entry, track in found]


def pieces_away(project):
    """``{id: row}`` of the captions, and of what highlights left of them, that are ignored with their speaker."""
    ignored, saved = _ignored(project), _recovery(project).get('cue_cache') or {}
    return {row['id']: SimpleNamespace(**row) for label in ignored for row in saved.get(label, ())}


def ignored_count(project):
    """How many captions are ignored; one that a highlight cut into pieces is one."""
    away = [entry for entry, track in on_the_timeline(project, left_out(project)) if track is None]
    pieces = {part for entry in away for part in entry.get('parts') or ()}
    roles, saved = (_recovery(project).get(key) or {} for key in ('roles', 'cue_cache'))
    return len(away) + sum(row['id'] not in pieces for label, rows in saved.items()
                           if roles.get(label) == 'ignore' for row in rows)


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
        people |= _ignored(project).intersection(map(holders(project), {entry['cue']['speaker_id'] for entry in entries}))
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
    # Explicit return restores the full recording even with ripple off.
    # Only actual locks prevent that operation, including during later replay.
    still = set(locked or ())
    if locked is not None and not (kind == 'sequence' and values.get('restore')):
        still.update(state.get(DISABLED_KEY, ()))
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
    from ..projects.document_read import read_records_only
    from ..projects.studio_project import StudioCue
    saved = _recovery(project).get('cue_cache') or {}
    present = {cue.id for cue in read_records_only(project)}
    return [StudioCue(**copy.deepcopy(row)) for label in waiting(project)
            for row in saved.get(label, ()) if row['id'] not in present]


def _since_then(project, rows, track):
    """What happened to the film since ``rows``, ``[[file, from, to, starts, ends], ...]``: see ``FILM``."""
    from .studio_caption_timeline import DISABLED_KEY, independent_captions
    from .studio_edit_sequence import EditSequence, VideoSegment, caption_projection_sequence
    if not independent_captions(project):
        return []
    draft = SimpleNamespace(media_pool=project.media_pool, media=project.media, studio_state={
        DISABLED_KEY: project.studio_state.get(DISABLED_KEY, ())})
    before = EditSequence(source_path=rows[0][0] if rows else '')
    before.segments = [VideoSegment(f'aside-{index}', *row) for index, row in enumerate(rows)]
    after = caption_projection_sequence(project)
    if [[part.source_path or after.source_path, part.source_in_ms, part.source_out_ms, part.timeline_in_ms,
         part.timeline_out_ms] for part in after.segments] == [list(row) for row in rows]:
        return []
    note_sequence(draft, {track}, before, after, restore=False)
    return draft.studio_state[KEY]['edits']


def come_back(project, cues, count, *, label, track, mine=(), film=None):
    """``cues`` and ``mine``, the left-out captions that wait with them, as the film is now. They were
    ignored on ``track`` after ``count`` of the noted edits and return as ``label``. Those whose part
    of the film is gone stay away.

    ``film`` is the arrangement that an older version kept instead of the edits, see ``FILM``.
    ``project`` is the draft of the role change. Word times, review marks, translations and
    captions a highlight left out go into it; its banks are replaced, never changed in place.
    """
    edits = (project.studio_state.get(KEY) or {}).get('edits', [])[count:]
    if film is not None:
        edits = [*(edit for edit in edits if edit['kind'] == 'script'), *_since_then(project, film, track)]
    present = {cue.id for cue in project.cues}
    # One that still has a piece on the timeline, with somebody else, went through the edits there.
    absent = [entry for entry in mine if present.isdisjoint(entry.get('parts') or ())]
    if edits and (cues or absent):
        names = {entry['cue']['id']: entry['cue']['speaker_id'] for entry in absent}
        ids = {cue.id for cue in cues} | names.keys() | {part for entry in absent for part in entry.get('parts') or ()}
        film = _film(project, cues, ids, absent, track, edits)
        _replay(film, edits, track)
        cues = film.cues
        _merge(project, film, ids)
        # Those merged into ``label`` keep their own name.
        returned = [dict(entry, cue=dict(entry['cue'], speaker_id=names.get(_PIECE.sub('', key), names.get(key, label))))
                    for entry in left_out(film) for key in (entry['cue']['id'],)]
        if scripts := (film.studio_state.get(STASH_KEY) or {}).get('scripts'):
            returned = [{'scripts': scripts, **entry} for entry in returned]
        others = [entry for entry in left_out(project) if not any(entry is own for own in absent)]
        keep_left_out(project.studio_state, [*others, *returned])
        mine = [entry for entry in mine if not any(entry is own for own in absent)] + returned
    _show_translations(project, cues)
    return cues, mine


def _film(project, cues, ids, entries, track, edits):
    """A film of nothing but these captions, with their own copies of everything the edits touch."""
    from ..projects.studio_project import StudioMedia, StudioSpeaker, SubtitleProject
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, RENDER_KEY
    from .hand_typed import KEY as TYPED
    state, metadata, marked = project.studio_state, project.generation_metadata, _marked(ids)
    own = lambda bank: {key: copy.deepcopy(bank[key]) for key in ids if key in (bank or {})}
    film = SubtitleProject(StudioMedia(project.media.path, duration_ms=project.media.duration_ms),
                           cues=[replace(cue, speaker_id=track) for cue in cues],
                           speakers=[StudioSpeaker(track)], asr_evidence=project.asr_evidence,
                           render_settings={'_cue_domain': 'timeline'})
    film.media_pool = project.media_pool    # where the files are now; the edits do not touch it
    film.studio_state = {TIMELINE: {'version': 1, 'instances': own((state.get(TIMELINE) or {}).get('instances'))},
                         'term_word_overrides': own(state.get('term_word_overrides')),
                         'cue_statuses': {key: value for key, value in (state.get('cue_statuses') or {}).items()
                                          if key in marked},
                         'locked_cue_ids': [key for key in state.get('locked_cue_ids') or () if key in ids]}
    # Typed text is kept by the id of the caption that a projected one stands for, as review marks are.
    if typed := {key: text for key, text in (state.get(TYPED) or {}).items() if key in ids or key in marked}:
        film.studio_state[TYPED] = typed
    if entries:
        film.studio_state[STASH_KEY] = dict(state[STASH_KEY], entries=[
            dict(entry, cue=dict(entry['cue'], speaker_id=track)) for entry in copy.deepcopy(entries)])
    film.generation_metadata = {'speaker_recovery': _recovery(project)}
    # The captions are written as the project was when they were taken off the timeline.
    language = dict(metadata.get('language') or {})
    script = next((edit['was'] for edit in edits if edit['kind'] == 'script'), language.get('script'))
    film.generation_metadata['language'] = {**{key: value for key, value in language.items() if key != 'script'},
                                            **({'script': script} if script else {})}
    if RECORDS_KEY in metadata:
        film.generation_metadata[RECORDS_KEY] = dict(
            metadata[RECORDS_KEY], records=own(metadata[RECORDS_KEY].get('records')))
    if RENDER_KEY in metadata:
        film.generation_metadata[RENDER_KEY] = own(metadata[RENDER_KEY])
    return film


def _marked(ids):
    """The review marks of these captions are kept under these ids."""
    from .studio_edit_sequence import source_cue_id_of
    return {source_cue_id_of(key) for key in ids}


def _replay(film, edits, label):
    """Put ``film`` through ``edits``, as each of them did with the captions on the timeline."""
    from .caption_translation_splice import TranslationSplice
    from .frame_hold import _open_captions
    from .generated_cut_captions import carry_captions_through_cut
    from .studio_caption_timeline import media_paths, source_now
    from .studio_edit_sequence import EditSequence
    from ..projects.studio_project import _normalized_media_source
    paths = media_paths(film)

    def arrangement(edit, name):
        """As noted, with every file where it is now."""
        def now(row):
            path = _normalized_media_source(row['source_path'])
            return dict(row, source_path=path and source_now(paths, path, edit.get('assets', {}).get(path)))
        noted = edit[name]
        return EditSequence.from_dict(dict(now(noted), segments=[now(row) for row in noted['segments']]))

    cuts = []
    for edit in edits:
        kind, locked = edit['kind'], {label}.intersection(edit.get('kept', ()))
        if locked and kind != 'sequence':
            continue
        if kind == 'cut':
            cuts.extend((a, b) for a, b in reversed(edit['ranges']))
            continue
        _cut(film, cuts)
        cuts = []
        if kind == 'open':
            _open_captions(film, edit['at'], edit['width'], ())
        elif kind == 'speed':
            from .clip_speed import captions_that_were_away
            captions_that_were_away(film, edit['points'], edit['until'], local=edit.get('local', False))
        elif kind == 'sequence':
            before, after = arrangement(edit, 'before'), arrangement(edit, 'after')
            rows = film.cues
            translations = carry_captions_through_cut(film, before, after, locked=locked,
                                                      whole_recording=edit['restore'])[2]
            TranslationSplice(film, rows, film.cues, returning=translations).apply(film, True)
        elif kind == 'script':
            from ..studio.studio_chinese_script import ConvertChineseScriptCommand
            command = ConvertChineseScriptCommand(film, edit['script'])
            command._mutate(command.after)
        else:
            raise ValueError(f'未知的剪辑记录：{kind}')
    _cut(film, cuts)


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


def _merge(project, film, ids):
    """Everything that is kept by caption id, for ``ids`` and what the edits made of them, as the film has it now.

    A translation goes with its caption: one that is left out has its own, one that is gone needs none."""
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, RENDER_KEY
    from .hand_typed import KEY as TYPED
    shown = {cue.id for cue in film.cues}

    def merged(bank, own, keys=ids):
        return {**{key: value for key, value in (bank or {}).items() if key not in keys}, **(own or {})}
    state, own = project.studio_state, film.studio_state
    timeline = state.get(TIMELINE) or {'version': 1}
    state[TIMELINE] = dict(timeline, instances=merged(timeline.get('instances'), own[TIMELINE]['instances']))
    for name, keys in (('term_word_overrides', ids), ('cue_statuses', _marked(ids))):
        bank = merged(state.get(name), own.get(name), keys)
        if bank or name in state:
            state[name] = bank
    if own.get(TYPED):
        state[TYPED] = {**(state.get(TYPED) or {}), **own[TYPED]}
    metadata, made = project.generation_metadata, film.generation_metadata
    if RECORDS_KEY in made:
        records = {key: record for key, record in made[RECORDS_KEY]['records'].items() if key in shown}
        kept = metadata.get(RECORDS_KEY) or made[RECORDS_KEY]
        metadata[RECORDS_KEY] = dict(kept, records=merged((metadata.get(RECORDS_KEY) or {}).get('records'), records))
    if RENDER_KEY in made:
        metadata[RENDER_KEY] = merged(metadata.get(RENDER_KEY), {
            key: text for key, text in made[RENDER_KEY].items() if key in shown})


def file_translations(project, cues):
    """A translation that was only typed into the list of those shown goes into its record: the list
    is made again from the records, for the captions on the timeline, while ``cues`` are away."""
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, read_records
    from .caption_translation_splice import stored_translations
    records = read_records(project)
    if records:
        typed = {key: record for key, record in stored_translations(project, cues).items() if records.get(key) != record}
        if typed:
            metadata = project.generation_metadata
            metadata[RECORDS_KEY] = dict(metadata[RECORDS_KEY], records={**records, **typed})


def _show_translations(project, cues):
    """Editing any translation lists again only the captions on the timeline; put the returning ones back."""
    from ..subtitle_rules.subtitle_translation import RENDER_KEY, read_records
    records = read_records(project)
    view = project.generation_metadata.get(RENDER_KEY) or {}
    texts = {cue.id: str((records.get(cue.id) or {}).get('text') or '') for cue in cues}
    missing = {key: text for key, text in texts.items() if text.strip() and view.get(key) != text}
    if missing:
        project.generation_metadata[RENDER_KEY] = {**view, **missing}
