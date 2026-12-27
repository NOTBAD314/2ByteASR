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
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping

KEY = 'set_aside_edits'
# What ``come_back`` may change besides, in ``studio_state`` and in ``generation_metadata``.
STATE_KEYS = ('caption_timeline', 'term_word_overrides', 'cue_statuses', 'generated_edit_caption_stash')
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


def _recovery(project):
    """The speaker inventory, read without making a published project unpack its captions."""
    from ..projects.document_read import read_value
    attrs = vars(project)
    root = attrs.get('_caption_revision')
    bank = getattr(attrs.get('_formal_owner'), 'banks', {}).get('generation_metadata')
    if 'generation_metadata' in attrs or root is None:
        try:
            state = read_value(project, 'generation_metadata', 'speaker_recovery')
        except (OSError, ValueError):
            return {}                       # its file is gone or damaged: nobody can come back from it
    elif bank is not None:
        state = bank.peek('speaker_recovery')       # an older project's inventory is added on opening
    else:
        import marshal
        base = getattr(root, 'base', None) or root
        kept = vars(base)
        if '_speaker_recovery' not in kept:
            blob = base.metadata_blobs.get('speaker_recovery')
            kept['_speaker_recovery'] = marshal.loads(blob) if blob is not None else None
        state = kept['_speaker_recovery']
    return state if isinstance(state, Mapping) else {}


def waiting(project):
    """The ignored labels that have captions to come back."""
    recovery = _recovery(project)
    roles, saved = recovery.get('roles'), recovery.get('cue_cache') or {}
    if not isinstance(roles, Mapping):
        return set()
    return {label for label, role in roles.items()
            if role == 'ignore' and (saved.get(label) or recovery.get('allow_raw_recovery') is not False)}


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


def note_sequence(state, people, before, after, *, restore, locked=()):
    """A whole new arrangement: highlights, or the return to the full recording (``restore``)."""
    def brief(sequence):
        rows = [segment.to_dict() for segment in sequence.segments]
        for row in rows:
            if row['source_path'] == sequence.source_path:
                row['source_path'] = ''
        return dict(source_path=sequence.source_path, source_duration_ms=sequence.source_duration_ms,
                    empty_timeline=sequence.empty_timeline, segments=rows)
    if people:
        note(state, people, 'sequence', locked=locked, before=brief(before), after=brief(after), restore=bool(restore))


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


def come_back(project, cues, count, *, label, destination):
    """``cues``, ignored as ``label`` after ``count`` of the noted edits, as the film is now.
    Those whose part of the film is gone stay away.

    ``project`` is the draft of the role change. Word times, review marks, translations and
    captions a highlight left out go into it; its banks are replaced, never changed in place.
    """
    edits = (project.studio_state.get(KEY) or {}).get('edits', [])[count:]
    ids = {cue.id for cue in cues}
    if edits and cues:
        film = _film(project, cues, ids)
        _replay(film, edits, label)
        cues = film.cues
        _merge_state(project, film, destination)
        _merge_records(project, film, ids)
    _show_translations(project, cues)
    return cues


def _film(project, cues, ids):
    """A film of nothing but these captions, with their own copies of everything the edits touch."""
    from ..projects.studio_project import StudioMedia, SubtitleProject
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, records_of
    from .studio_caption_timeline import KEY as TIMELINE
    state, metadata = project.studio_state, project.generation_metadata
    own = lambda bank: {key: copy.deepcopy(bank[key]) for key in ids if key in bank}
    film = SubtitleProject(StudioMedia(project.media.path, duration_ms=project.media.duration_ms), cues=cues,
                           asr_evidence=project.asr_evidence, render_settings={'_cue_domain': 'timeline'})
    film.studio_state = {TIMELINE: {'version': 1, 'instances': own((state.get(TIMELINE) or {}).get('instances', {}))},
                         'term_word_overrides': own(state.get('term_word_overrides', {}))}
    if 'language' in metadata:
        film.generation_metadata['language'] = copy.deepcopy(metadata['language'])
    if records := records_of(project):
        film.generation_metadata[RECORDS_KEY] = dict(metadata[RECORDS_KEY], records=own(records))
    return film


def _replay(film, edits, label):
    from .frame_hold import _open_captions
    from .studio_caption_timeline import (remap_captions_to_sequence, restore_generated_edit_captions,
                                          stash_generated_edit_captions)
    from .studio_edit_sequence import EditSequence
    cuts = []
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
            before, after = (EditSequence.from_dict(edit[name]) for name in ('before', 'after'))
            # Back to the full recording: a track that stays put still gets back what a highlight left out.
            dropped = () if stays else remap_captions_to_sequence(film, before, after)[1]
            if edit['restore']:
                restore_generated_edit_captions(film, after.source_path)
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


def _merge_state(project, film, destination):
    from .studio_caption_timeline import KEY as TIMELINE, STASH_KEY
    state, own = project.studio_state, film.studio_state
    timeline = state.get(TIMELINE) or {'version': 1}
    state[TIMELINE] = dict(timeline, instances={**timeline.get('instances', {}), **own[TIMELINE]['instances']})
    for key in ('term_word_overrides', 'cue_statuses'):
        if own.get(key):
            state[key] = {**state.get(key, {}), **own[key]}
    if left_out := (own.get(STASH_KEY) or {}).get('entries'):
        for entry in left_out:
            entry['cue']['speaker_id'] = destination
        stash = state.get(STASH_KEY) or {'version': 1, 'entries': []}
        state[STASH_KEY] = dict(stash, entries=[*stash['entries'], *left_out])


def _merge_records(project, film, ids):
    """Translations as the edits left them; a caption that is gone for good takes its own along."""
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, RENDER_KEY, records_of
    from .studio_caption_timeline import STASH_KEY
    metadata = project.generation_metadata
    stashed = (film.studio_state.get(STASH_KEY) or {}).get('entries', ())
    gone = ids - {cue.id for cue in film.cues} - {entry['cue']['id'] for entry in stashed}
    if records := records_of(project):
        records = {**records, **records_of(film)}
        metadata[RECORDS_KEY] = dict(metadata[RECORDS_KEY], records={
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
