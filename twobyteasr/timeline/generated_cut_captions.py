"""Every generated cut is made from the whole recording's captions, however many came before it.

A cut leaves captions out or keeps only part of them. Their originals wait in
``studio_state[STASH_KEY]``, in the time of their recording, one entry each. The
next cut and the return to the full recording take them out again, so a caption is
never shortened twice. What a person changed on a piece in between is kept:

* The new cut shows the same piece again: the piece stays exactly as it is, and
  one that was deleted stays deleted.
* The new cut shows more or less of the caption: text, style, speaker, word times
  and the caption's own start and end are written into the original. An edge the
  old cut made belongs to that cut and goes with it, unless a person moved it.
* That is not possible (the piece was split, joined, moved past its neighbours, or
  its halves now differ): the piece stands alone and only the text no piece shows
  comes back beside it. Its first and last captions get the edges of the original.
* A timeline edit removed part of its picture: the original comes back.
"""
from __future__ import annotations

import copy
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields, replace

from ..caption_style.text_marks import edit_marks, layer_marks, normalize_marks
from ..projects.studio_project import StudioCue, _normalized_media_source
from ..subtitle_rules.punctuation_style import NO_END_MARK_KEY
from . import hand_typed
from .left_out_captions import LeftOutCaptions
from .link_timing import following, keep_starts, starts_in
from .parenting import KEY as PARENT, ref_of
from .set_aside_captions import left_out, on_the_timeline
from .studio_caption_timeline import (
    CLOCK, DISABLED_KEY, KEY, STASH_KEY, CaptionPathMismatch,
    _caption_pieces, _carry_caption, _clip_of, _frozen_offsets, _move_frozen_cue, _retime, _source_clock,
    _source_of, _to_source, _to_time, _whole_caption, _without_seams, _words, clip_names, ensure_independent_captions,
    follow_in_recording, media_paths, parent_on, put_overrides_on_the_clock, remap_captions_to_sequence,
    restore_generated_edit_captions, source_now, starts_on, stash_generated_edit_captions, take_back_review_mark,
    take_stashed_captions, time_in_recording)
from .studio_edit_sequence import EditSequence, VideoSegment

# Written by the display pass, never by a person.
HANDOFF = 'display_handoff'
# Appearance entries that describe the text beside them, not the look of the caption.
TEXT_KEYS = ('text_marks', 'text_marks_review', 'text_alignment', 'manual_punctuation_epoch', NO_END_MARK_KEY)
_FOREVER = 10 ** 12


@dataclass
class _Original:
    """A caption as it is in its recording, in recording time."""
    cue: StudioCue
    receipt: dict | None
    override: dict | None
    path: str
    words: list
    status: dict = field(default_factory=dict)       # {'status_before': ...} while a cut's review mark stands
    held: list = field(default_factory=list)         # see _carry_caption
    names: list = field(default_factory=list)
    source: dict | None = None                       # its stash entry; its translation and its pieces are there
    previous: str = ''                               # the speaker it was put aside with, when merged since
    unlisted: bool = False                           # its speaker was not in the roster even then
    clips: list = field(default_factory=list)        # names of the clip that played it, if it is bound to that one
    typed: bool = False                              # a person typed its text (see hand_typed)
    text_edits: list = field(default_factory=list)   # original and edited character spans, never inferred times
    rows: list = field(default_factory=list)         # the captions made from it

    @property
    def roots(self):
        return _roots(self.receipt, self.cue.id)

    def entry(self):
        """Its row in the stash while no piece of it is on the timeline."""
        anchor = dict(source_path=self.path, source_start_ms=self.cue.start_ms, source_end_ms=self.cue.end_ms,
                      **({'clips': self.clips} if self.clips else {}))
        return dict(self.status, cue=asdict(self.cue), receipt=self.receipt, anchor=anchor, parts=[], shown={},
                    **({'override': self.override} if self.override else {}), **({'typed': True} if self.typed else {}))


@dataclass(eq=False)
class _Piece:
    """What the last cut left of one caption, and what became of it since."""
    id: str
    lo: int                      # its text in the original
    hi: int
    source: list                 # where the cut left it, in recording time
    cue: StudioCue | None        # None once it is off the timeline
    home: VideoSegment | None    # the clip that shows it; None when it is unknown or gone
    now: list | None = None      # where it is, in recording time
    reach: list | None = None    # the same with its words, some of which may lie outside
    slack: int = 0               # rounding of that clip's speed
    others: list = field(default_factory=list)       # captions split from it, or that it was joined into
    joined: bool = False
    adrift: bool = False         # its place says nothing: a locked track, or a timeline edit cut into its picture
    text: bool = False           # changed by a person since the cut:
    marks: bool = False
    time: bool = False
    spoken: bool = False
    look: dict = field(default_factory=dict)
    wears: dict = field(default_factory=dict)        # everything of that kind it has now

    @property
    def deleted(self):
        return self.cue is None and not self.others and self.home is not None

    @property
    def alone(self):
        return self.joined or bool(self.others)

    @property
    def edited(self):
        return self.text or self.marks or self.time or self.spoken or bool(self.look)

    def over(self, lo, hi):
        return self.lo < hi and lo < self.hi


def carry_captions_through_cut(project, before, after, *, locked=(), whole_recording=False):
    """Move the captions from V1 ``before`` to ``after``.

    Returns ``(skipped speakers, captions left out, {caption id: translation record it gets, or None})``.
    """
    locked = frozenset(locked)
    if whole_recording:
        # Project time is recording time now, whatever length the media claims.
        clip = clip_names(after, after.segments[0])
        after = _recording(_normalized_media_source(after.source_path), clip)
    # _recall removes captions and opens the stash. Reject an ambiguous hold before either happens.
    protected = set(project.studio_state.get('locked_cue_ids') or ())
    frozen = _frozen_offsets(project, before, after, locked, protected)
    for entry in (project.studio_state.get(STASH_KEY) or {}).get('entries', ()):
        for part, shown in (entry.get('shown') or {}).items():
            source = shown.get('source')
            if source and source[0] == source[1] and part not in frozen:
                raise CaptionPathMismatch(f'定格片段暂存的字幕 {part} 缺少可定位的时间，已停止重剪并保留原稿。')
    before = _without_seams(before)
    ensure_independent_captions(project)
    state = project.studio_state
    state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    put_overrides_on_the_clock(project)
    aside = LeftOutCaptions(project, locked)
    waiting, originals, kept, removed, edges = _recall(project, aside, before, after, locked, whole_recording, frozen.keys())
    protected.update(frozen)
    protected.update(part for entry in waiting for part in entry['parts'] if entry.get('stayed'))
    originals += _more_than_shown(project, before, _blocked(project, locked), edges, protected)
    changed, stationary = [], []
    skipped, dropped = remap_captions_to_sequence(project, before, after, locked=locked,
                                                   originals=changed, protected=protected)
    # A held piece can also be in the stash. Its source point never moves,
    # but its local timeline interval follows the same shift as the live row.
    cues = list(project.cues)
    if frozen:
        cues = [_move_frozen_cue(project, cue, frozen.get(cue.id)) for cue in cues]
        for entry in waiting:
            for part, shown in (entry.get('shown') or {}).items():
                if delta := frozen.get(part):
                    shown['at'] = [ms + delta for ms in shown['at']]
    if skipped or protected:
        # A whole line can still be on the previous cut's clock. Keep its
        # original position exactly once while the locked track stays put.
        held = {part for entry in waiting for part in entry['parts']}
        for cue in cues:
            if cue.id in frozen or cue.id in held or (cue.speaker_id not in skipped and cue.id not in protected):
                continue
            entry = _whole_caption(project, cue, before, _words(project, cue)[0])
            row = entry['cue']
            source = [row['start_ms'], row['end_ms']]
            at = [cue.start_ms, cue.end_ms]
            if entry['anchor'] and (not whole_recording or source != at):
                shown = dict(chars=[0, len(cue.text)], source=source, at=at)
                stationary.append(dict(entry, parts=[cue.id], shown={cue.id: shown}, stayed=True,
                                       typed=hand_typed.is_typed(state.get(hand_typed.KEY), cue.id)))
    for cue, clip in kept:
        _carry_caption(project, cue, before, after, [clip], cues)
    returning, taken = [], {cue.id for cue in cues}
    for original in originals:
        if whole_recording and original.path == after.source_path:
            returning.append(original.entry())
            continue
        entry, left_out = _place(project, original, after, cues, taken)
        if entry is not None:
            changed.append(entry)
        if left_out:
            dropped.append(entry)
    project.cues = sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
    for identity in removed - {cue.id for cue in cues} - {original.cue.id for original in originals}:
        for rows in (state[KEY]['instances'], state.get('cue_statuses', {}), state.get('term_word_overrides', {})):
            rows.pop(identity, None)
        hand_typed.forget(state, (identity,))
    if whole_recording:
        # Nothing of this recording is left out: a word on the edge of a clip comes back with its caption.
        for entry in changed:
            _keep_its_place(entry, after.source_path)
        stash_generated_edit_captions(project, returning + changed)
        returned, by_id = [], {original.cue.id: original for original in originals}
        restore_generated_edit_captions(project, after.source_path, returned, clip=clip)
        for cue, identity in returned:
            if identity in by_id:
                by_id[identity].rows.append(cue)
        changed = take_stashed_captions(project)
        dropped = [entry for entry in dropped if entry['anchor']['source_path'] != after.source_path]
    changed.extend(stationary)
    translations = aside.share_out_translations(originals, changed)
    aside.settle_speakers(originals)
    aside.put_back(waiting + changed, changed)
    return skipped, dropped, translations


def captions_to_return(project, media_path, *, locked=()):
    """Whether returning to the full recording would still bring captions back."""
    speakers = {cue.id: cue.speaker_id for cue in project.cues}
    blocked = set(locked)
    protected = set(project.studio_state.get('locked_cue_ids') or ())
    wanted, paths = _normalized_media_source(media_path), media_paths(project)
    here = [entry for entry in left_out(project) if (anchor := entry.get('anchor'))
            and source_now(paths, anchor['source_path'], anchor.get('asset_id')) == wanted]
    for entry, track in on_the_timeline(project, here):
        shown = [speakers[part] for part in entry.get('parts') or () if part in speakers]
        if entry['cue']['id'] in protected or not protected.isdisjoint(entry.get('parts') or ()):
            continue
        if (track is not None or shown) and track not in blocked and blocked.isdisjoint(shown):
            return True
    return False


def _blocked(project, locked):
    return set(locked) | set(project.studio_state.get(DISABLED_KEY, ()))


def _recording(path, names=()):
    """All of it on one clip, called ``names`` (nearest first)."""
    first, *others = names or ['recording']
    return EditSequence(source_path=path, segments=[VideoSegment(first, path, 0, _FOREVER, 0, _FOREVER)],
                        segment_lineage={first: others} if others else {})


def _keep_its_place(entry, path):
    """A caption past the end of the cut, over no picture, was where it is on the full recording too."""
    if not entry.get('anchor'):
        entry['anchor'] = dict(source_path=path, source_start_ms=entry['cue']['start_ms'],
                               source_end_ms=entry['cue']['end_ms'])


def _recall(project, aside, before, after, locked, whole_recording, frozen=frozenset()):
    """Take the originals out of the stash and the pieces they replace off the timeline.

    Returns the entries that have to wait, the originals to place, the pieces
    that stay as they are with the clip of the new cut that shows them, the ids
    of the pieces that go, and ``_own_edges`` of those that stand alone.
    """
    blocked = set(locked) if whole_recording else _blocked(project, locked)
    protected = set(project.studio_state.get('locked_cue_ids') or ()) | frozen
    entries = aside.entries
    live = {cue.id: cue for cue in project.cues}
    receipts = project.studio_state[KEY]['instances']
    family = {}
    for cue in project.cues if entries else ():
        for root in _roots(receipts.get(cue.id), cue.id):
            family.setdefault(root, []).append(cue)
    speakers = {speaker.id for speaker in project.speakers}
    waiting, originals, kept, removed, edges = [], [], {}, set(), {}
    for entry in entries:
        shown = [cue for part in (*entry['parts'], *_roots(entry.get('receipt'), entry['cue']['id']))
                 for cue in (live.get(part), *family.get(part, ())) if cue is not None]
        speaker = entry['cue']['speaker_id']
        # A cut has no track for a speaker who was deleted since.
        gone = speaker not in speakers and not entry.get('speaker_unlisted')
        if whole_recording:
            _keep_its_place(entry, after.source_path)
        # A locked track gets no captions from a later cut, and its pieces stay where they are.
        if (not entry.get('anchor') or entry['cue']['id'] in protected
                or not protected.isdisjoint(entry['parts'])
                or any(cue.speaker_id in blocked or cue.id in protected for cue in shown)
                or not shown and (speaker in blocked or gone and not whole_recording)):
            waiting.append(dict(entry, stayed=True) if shown or gone and entry['parts'] else entry)
            continue
        original = _original(project, entry)
        original.previous = aside.previous.get(entry['cue']['id'], '')
        original.unlisted = bool(entry.get('speaker_unlisted'))
        cut = None if whole_recording and original.path == after.source_path else after
        found, stay, leave, alone = _settle(project, original, entry, live, family, before, cut, aside.away)
        for part in found:
            part.source = entry if part.cue.id == entry['cue']['id'] else None
        originals.extend(found)
        kept.update(stay)
        removed |= leave
        edges.update(alone)
    removed -= kept.keys()
    project.cues = [cue for cue in project.cues if cue.id not in removed and cue.id not in kept]
    return waiting, originals, [(live[key], clip) for key, clip in kept.items()], removed, edges


def _roots(receipt, identity):
    receipt = receipt or {}
    return list(receipt.get('source_cue_ids') or [receipt.get('source_cue_id') or identity])


@contextmanager
def _filed_as(project, original):
    """Word lookups go by caption id, and a piece on the timeline may carry the original's.

    Clear what is yielded to leave the original's rows in place.
    """
    state, identity = project.studio_state, original.cue.id
    saved = []
    for table, row in ((state[KEY]['instances'], original.receipt),
                       (state.setdefault('term_word_overrides', {}), original.override)):
        saved.append((table, table.pop(identity, None)))
        if row:
            table[identity] = row
    try:
        yield saved
    finally:
        for table, row in saved:
            table.pop(identity, None)
            if row is not None:
                table[identity] = row
        if not state['term_word_overrides']:
            del state['term_word_overrides']


def _original(project, entry):
    """The original of a stash entry, with its measured words."""
    original = _Original(StudioCue(**entry['cue']), entry.get('receipt'), entry.get('override'),
                         entry['anchor']['source_path'], [],
                         {key: entry[key] for key in ('status_before',) if key in entry},
                         text_edits=entry.get('text_edits') or [],
                         clips=entry['anchor'].get('clips') or [], typed=bool(entry.get('typed')))
    with _filed_as(project, original):
        original.words = _words(project, original.cue)[0]
    return original


def _shown_marks(marks, text, lo):
    return normalize_marks(text, [dict(mark, start=mark['start'] - lo, end=mark['end'] - lo) for mark in marks])


def _parent(receipt, names):
    """What carries a caption; the clip it is on, with these ``names``, has a new name in every cut."""
    own = parent_on(receipt, names)
    return dict(own, clip_id='') if own else ref_of((receipt or {}).get(PARENT))


def _look(cue, whole):
    """Everything a person can choose for a caption besides its words and its time."""
    look = {row.name: getattr(cue, row.name) for row in fields(StudioCue)
            if row.name not in ('id', 'start_ms', 'end_ms', 'text', 'appearance_generation')}
    # The translation of half a caption says nothing about the whole one.
    skipped = TEXT_KEYS if whole else (*TEXT_KEYS, 'translation_group')
    for key, value in look.pop('appearance_override').items():
        if key == 'translation' and not whole and isinstance(value, dict):
            value = {name: row for name, row in value.items() if name != 'text_marks'} or None
        if key not in skipped and value is not None:
            look['appearance_override', key] = value
    for key, value in look.pop('transform').items():
        if key != HANDOFF:
            look['transform', key] = value
    return look


def _without_keys(layers):
    return {name: {key: value for key, value in row.items() if key != 'keyframes'} for name, row in (layers or {}).items()}


def _interval(cue):
    """Its start and end without what the display pass added."""
    tail, interval = cue.transform.get(HANDOFF) or {}, [cue.start_ms, cue.end_ms]
    if tail.get('display_interval_ms') == interval and len(tail.get('base_display_interval_ms') or ()) == 2:
        return tail['base_display_interval_ms']
    return interval


def _piece(project, entry, original, identity, live, family, before, away):
    receipts = project.studio_state[KEY]['instances']
    cue, whole_text = live.get(identity), original.cue.text
    receipt, row = receipts.get(identity) or {}, entry.get('shown', {}).get(identity)
    if row is None:
        # From an older build: its text says which part it is, and its place was not changed.
        text = str(receipt.get('text') or '')
        clip = _to_source(before, cue.start_ms)[0] if cue is not None else None
        if clip is None or _source_of(before, clip) != original.path or whole_text.count(text) != 1:
            return _Piece(identity, 0, len(whole_text), [original.cue.start_ms, original.cue.end_ms], cue, None)
        clock, lo = _source_clock(clip), whole_text.index(text)
        at = [cue.start_ms, cue.end_ms]
        row = dict(chars=[lo, lo + len(text)], source=[clock(time) for time in at], at=at)
    (lo, hi), source = row['chars'], list(row['source'])
    # The clip that plays it; the nearest one when a highlight is in the cut twice.
    near = cue.start_ms if cue is not None else row['at'][0]
    home = min((clip for clip in before.segments if clip.source_in_ms <= source[0]
                and source[1] <= clip.source_out_ms and _source_of(before, clip) == original.path),
               key=lambda clip: abs(_to_time(clip, source[0]) - near), default=None)
    stayed = VideoSegment(identity, original.path, *source, *row['at'])
    if entry.get('stayed'):
        home = stayed
    piece = _Piece(identity, lo, hi, source, cue, home, adrift=home is stayed)
    relatives = {row.id: row for key in (identity, *original.roots) for row in family.get(key, ())
                 if row.id != identity}
    if cue is None and identity in away:        # ignored with its speaker, not deleted: that text is still theirs
        piece.others = [away[identity]]
        return piece
    own = set(original.roots) | {identity}
    piece.joined = cue is not None and not set(_roots(receipt, identity)) <= own
    if home is None and cue is None:
        piece.others = [row for row in relatives.values() if not set(_roots(receipts.get(row.id), row.id)) <= own
                        and row.id not in entry['parts']]
        return piece
    if home is None:
        # A timeline edit cut into its picture. Its receipt says which text it left there.
        home, piece.home, piece.adrift = stayed, stayed, True
        text = str(receipt.get('text') or '')
        if whole_text[lo:hi].count(text) == 1:
            piece.lo = lo = whole_text.index(text, lo)
            piece.hi = hi = lo + len(text)
        elif cue.text not in whole_text[lo:hi]:
            piece.joined = True     # corrected before that edit: it stands for all of its text
    at = [_to_time(home, time) for time in source]
    for other in relatives.values():
        if cue is not None and other.id in entry['parts']:
            continue
        shared = min(at[1], other.end_ms) - max(at[0], other.start_ms)
        if shared * 2 > min(at[1] - at[0], other.end_ms - other.start_ms):
            piece.others.append(other)
    if cue is None:
        return piece
    clock, rate = _source_clock(home), home.source_duration_ms / max(1, home.duration_ms)
    piece.slack = 0 if rate == 1 else int(rate) + 1
    piece.now = [was if time == there or piece.adrift else clock(time)
                 for time, there, was in zip(_interval(cue), at, source)]
    piece.time = any(abs(time - was) > piece.slack for time, was in zip(piece.now, source))
    piece.text = cue.text != whole_text[lo:hi]
    if piece.text or home is stayed and not entry.get('stayed'):
        # A timeline edit leaves the marks where they were: only a new text says that they were looked at.
        piece.marks = piece.text and bool(layer_marks(cue))
    else:
        piece.marks = normalize_marks(cue.text, layer_marks(cue)) != _shown_marks(
            layer_marks(original.cue), whole_text[lo:hi], lo)
    spoken = [(clock(word['start_ms']), clock(word['end_ms'])) for word in receipt.get('words') or ()]
    wanted = [(word['start_ms'], word['end_ms']) for word in original.words if lo <= word['char_start'] < hi]
    piece.reach = [min([piece.now[0], *(start for start, _end in spoken)]),
                   max([piece.now[1], *(end for _start, end in spoken)])]
    # Part of the words is no record of a line that has no usable times of its own (it began before the recording).
    usable = bool(original.words) or hi - lo == len(whole_text)
    piece.spoken = usable and bool(spoken) and not piece.adrift and (len(spoken) != len(wanted) or any(
        abs(a - c) > piece.slack or abs(b - d) > piece.slack for (a, b), (c, d) in zip(spoken, wanted)))
    whole = hi - lo == len(whole_text)
    was, look = _look(original.cue, whole), _look(cue, whole)
    was['parent'], look['parent'] = _parent(original.receipt, original.clips), _parent(receipt, clip_names(before, home))
    if piece.adrift:
        # That edit moved the keyframes with the picture, and may have given it another clip.
        look['parent'], layers = was['parent'], ('transform', 'language_layers')
        if _without_keys(was.get(layers)) == _without_keys(look.get(layers)):
            look[layers] = was.get(layers)
    piece.wears = look
    piece.look = {key: copy.deepcopy(look.get(key)) for key in was.keys() | look.keys()
                  if was.get(key) != look.get(key)}
    return piece


def _settle(project, original, entry, live, family, before, after, away):
    """What a new cut starts from, for one stash entry:
    ``(originals, {id that stays: its clip}, ids that leave, _own_edges of those that stand alone)``.

    ``after`` is None on the way back to the full recording: every piece goes back into its original.
    """
    pieces = [_piece(project, entry, original, part, live, family, before, away) for part in entry['parts']]
    edges = {piece.id: _own_edges(piece, original.cue) for piece in pieces}
    joined_into = {other.id for piece in pieces for other in piece.others}
    for piece in pieces:
        piece.joined = piece.joined or piece.id in joined_into
    standing = [piece for piece in pieces if piece.cue is not None and piece.home is not None]
    # An edited piece that the new cut shows again stays as it is, a deleted one stays deleted.
    # An untouched one is made anew under its id, as the first cut of the recording would.
    targets = sorted(after.segments, key=lambda s: (s.timeline_in_ms, s.id)) if after else ()
    coming = _caption_pieces(original.cue, original.words, _recording(original.path), after, targets)[0]
    again = {}
    for piece in sorted(pieces, key=lambda p: (p.deleted, p.id != original.cue.id)):
        if piece.alone or piece.adrift or not piece.deleted and not (piece.edited and piece in standing):
            continue
        for row in coming:
            clip = row['target']
            if (list(row['chars']) == [piece.lo, piece.hi] and list(row['source']) == piece.source
                    and (piece.deleted or clip.source_in_ms - piece.slack <= piece.reach[0]
                         and piece.reach[1] <= clip.source_out_ms + piece.slack)):
                again[piece.id] = clip
                coming.remove(row)
                break
    alone = [piece for piece in pieces if piece.alone]
    # The pieces that speak for the caption; of two copies of the same text, the edited one.
    chosen = []
    for piece in sorted(standing, key=lambda p: (not p.edited, p.cue.start_ms)):
        if not any(piece.over(other.lo, other.hi) for other in chosen + alone):
            chosen.append(piece)
    if all(piece.wears == chosen[0].wears for piece in chosen[1:]):
        for piece in chosen[:1]:
            _dress(original.cue, piece.look, piece.hi - piece.lo == len(original.cue.text))
            if 'parent' in piece.look:
                _carried_by(original, piece.look['parent'], clip_names(before, piece.home))
    else:
        alone += [piece for piece in chosen if piece.look and piece.id not in again]
    # Removing a piece beside another is an edit. If the whole track went away
    # with only an excerpt shown, preserve the original for the full recording.
    everything = all(any(piece.lo <= word['char_start'] < piece.hi for piece in pieces) for word in original.words)
    cut_out = [piece for piece in pieces if (everything or standing) and piece.deleted and piece.id not in again
               and not any(piece.over(other.lo, other.hi) for other in standing)]
    ranges = {piece.id: [piece.lo, piece.hi] for piece in pieces}
    for piece in sorted(chosen, key=lambda p: -p.lo):
        if piece in alone or piece.id in again or not piece.edited:
            continue
        if not _write_back(project, original, piece, bool(alone or cut_out)):
            alone.append(piece)
            continue
        original.typed = original.typed or hand_typed.is_typed(project.studio_state.get(hand_typed.KEY), piece.id)
        grown = len(piece.cue.text) - (piece.hi - piece.lo)
        for span in ranges.values():
            if span[0] >= piece.hi:
                span[0] += grown
            if span[1] >= piece.hi:
                span[1] += grown
    covered = [ranges[piece.id] for piece in alone + cut_out]
    stay = {piece.id: again[piece.id] for piece in standing if piece.id in again}
    alone_ids = {piece.id for piece in alone}
    original.held = [(again[key], *ranges[key], key) for key in again]
    original.names = [(*ranges[piece.id], piece.id) for piece in standing
                      if piece.id not in alone_ids and piece.id not in stay]
    leave = {piece.id for piece in pieces if piece.cue is not None} - stay.keys() - alone_ids
    for piece in pieces:
        if piece.home is None or piece.adrift:
            leave |= _left_of(project, original, piece, entry, family, before)
    alone_edges = {key: edge for piece in alone for key, edge in edges[piece.id].items()}
    found = _uncovered(original, covered, {key for key in alone_ids if key in live or key in away})
    return found, stay, leave, alone_edges


def _own_edges(piece, whole):
    """``{(caption id, 0 for its start or 1 for its end): time in the recording}``: where the captions that show the
    first or the last text of ``whole`` begin and end there, as long as they do so here where the cut ended them."""
    if piece.home is None or piece.adrift:
        return {}
    found, clock = {}, _source_clock(piece.home)
    (first, last), whole_end = piece.source, piece.hi == len(whole.text)
    for side, edge, cut, shorter in ((0, whole.start_ms, first, piece.lo == 0 and first > whole.start_ms),
                                     (1, whole.end_ms, last, whole_end and last < whole.end_ms)):
        for cue in (piece.cue, *piece.others) if shorter else ():
            # Not one that is ignored: its speaker brings it back.
            if isinstance(cue, StudioCue) and abs(clock(_interval(cue)[side]) - cut) <= piece.slack:
                found[cue.id, side] = edge
    return found


def _left_of(project, original, piece, entry, family, before):
    """Captions that a timeline edit made from the rest of ``piece``."""
    receipts, found = project.studio_state[KEY]['instances'], set()
    for key in (piece.id, *original.roots):
        for cue in family.get(key, ()):
            clip, time = _to_source(before, cue.start_ms)
            if (cue.id not in entry['parts'] and clip is not None and _source_of(before, clip) == original.path
                    and piece.source[0] <= time < piece.source[1] and cue.text in original.cue.text
                    and set(_roots(receipts.get(cue.id), cue.id)) <= {cue.id, piece.id, *original.roots}):
                found.add(cue.id)
    return found


def _carried_by(original, parent, names):
    """The original has ``parent`` (see ``_parent``) from now on; ``names`` are those of the clip that shows the piece."""
    original.receipt = {key: value for key, value in (original.receipt or {}).items() if key != PARENT}
    if parent:
        original.receipt[PARENT] = dict(parent, clip_id=parent['clip_id'] or names[0])
        original.clips = list(dict.fromkeys([*names, *original.clips]))


def _dress(cue, look, whole):
    for key, value in look.items():
        if key == 'parent':
            continue
        if key == ('appearance_override', 'translation') and not whole:
            marks = (cue.appearance_override.get('translation') or {}).get('text_marks')
            value = dict(value or {}, **({'text_marks': marks} if marks else {})) or None
        if isinstance(key, str):
            setattr(cue, key, copy.deepcopy(value))
        elif value is None:
            getattr(cue, key[0]).pop(key[1], None)
        else:
            getattr(cue, key[0])[key[1]] = copy.deepcopy(value)


def _updated_spans(spans, changes):
    """[original start/end, current start/end] for edits at known character boundaries."""
    mapped = []
    for (lo, hi), text in sorted(changes.items()):
        start, end = lo, hi
        for a, b, c, d in spans:
            if c < lo < d or c < hi < d:
                return []  # Never apportion a hand-typed word by character count.
            if d <= lo:
                start += (b - a) - (d - c)
            if d <= hi:
                end += (b - a) - (d - c)
        mapped.append((start, end, len(text)))
    mapped.extend((a, b, d - c) for a, b, c, d in spans
                  if not any(lo < d and c < hi for lo, hi in changes))
    result, offset = [], 0
    for a, b, size in sorted(mapped):
        result.append([a, b, a + offset, a + offset + size])
        offset += size - (b - a)
    return result


def _write_back(project, original, piece, keep_words):
    """Write the text, times and word times of an edited piece into its original; False when they do not fit.

    ``keep_words``: other text of this caption has to be told apart from it, which only word times can do.
    """
    cue, new, (lo, hi) = original.cue, piece.cue, (piece.lo, piece.hi)
    start, end = cue.start_ms, cue.end_ms
    moved = [now - was for now, was in zip(piece.now, piece.source)]
    if piece.time and hi - lo == len(cue.text) and moved[0] == moved[1]:
        start, end = start + moved[0], end + moved[1]
    else:
        # Where the cut ended it is no edge of the caption, unless a person moved it and its first or last text is
        # there. Pulled out, it is at least as long as it was.
        if lo == 0 and piece.source[0] >= start and abs(moved[0]) > piece.slack:
            start = piece.now[0] if moved[0] > 0 or piece.source[0] == start else min(start, piece.now[0])
        if hi == len(cue.text) and piece.source[1] <= end and abs(moved[1]) > piece.slack:
            end = piece.now[1] if moved[1] < 0 or piece.source[1] == end else max(end, piece.now[1])
    if end <= start:
        return False
    text = cue.text[:lo] + new.text + cue.text[hi:]
    grown = len(text) - len(cue.text)
    rows, heard = None, original.words
    if piece.spoken:
        clock = _source_clock(piece.home)
        words, reason = _words(project, new)
        rows = copy.deepcopy([word for word in original.words if word['char_end'] <= lo])
        for word in copy.deepcopy(words):
            rows.append(dict(word, char_start=word['char_start'] + lo, char_end=word['char_end'] + lo,
                             start_ms=clock(word['start_ms']), end_ms=clock(word['end_ms'])))
        for word in copy.deepcopy([word for word in original.words if word['char_start'] >= hi]):
            rows.append(dict(word, char_start=word['char_start'] + grown, char_end=word['char_end'] + grown))
        if not words or any(a['end_ms'] > b['start_ms'] for a, b in zip(rows, rows[1:])):
            return False
    elif piece.text:
        trial = replace(original, cue=cue.with_interval(start, end))
        trial.cue.text = text
        with _filed_as(project, trial):
            heard = _words(project, trial.cue)[0]
        if keep_words and original.words and not heard:
            return False
    appearance = cue.appearance_override
    if piece.text or piece.marks:
        marks = edit_marks(cue.text, text, layer_marks(cue), lo, hi, lo + len(new.text)) + [
            dict(mark, start=mark['start'] + lo, end=mark['end'] + lo) for mark in layer_marks(new)]
        if marks or 'text_marks' in appearance:
            appearance['text_marks'] = normalize_marks(text, marks)
        for key in TEXT_KEYS[1:]:
            if key in new.appearance_override and (key != NO_END_MARK_KEY or hi == len(cue.text)):
                appearance[key] = copy.deepcopy(new.appearance_override[key])
        if 'text_alignment' in appearance:
            appearance['text_alignment'] = dict(appearance['text_alignment'], text=text)
    if piece.text and (original.text_edits or (original.receipt or {}).get('text') == cue.text):
        original.text_edits = _updated_spans(original.text_edits, {(lo, hi): new.text})
    cue.text, cue.start_ms, cue.end_ms = text, start, end
    cue.appearance_generation = max(cue.appearance_generation, new.appearance_generation)
    original.words = heard
    if rows is not None:
        original.words = rows
        original.receipt = _spoken_receipt(original, rows, reason)
        original.receipt.pop(CLOCK, None)
    return True


def _spoken_receipt(original, rows, reason):
    receipt = dict(original.receipt or {}, text=original.cue.text, words=copy.deepcopy(rows), word_alignment=reason,
                   word_base_interval=[original.cue.start_ms, original.cue.end_ms], word_base_words=copy.deepcopy(rows),
                   word_base_alignment=reason, word_clock_offset_ms=0)
    for key in ('boundaries', 'boundary_policy', 'boundary_second'):
        receipt.pop(key, None)
    return receipt


def _uncovered(original, covered, taken):
    """The original without the text that other captions stand for: as many captions as there are gaps."""
    if not covered:
        return [original]
    runs = [[]]
    for word in original.words:
        if any(lo < word['char_end'] and word['char_start'] < hi for lo, hi in covered):
            runs.append([])
        else:
            runs[-1].append(word)
    found = [_excerpt(original, run) for run in runs if run]
    if not original.words:
        # Nothing says where the rest was heard: keep its text once, over the whole time.
        text, at = original.cue.text, 0
        rest = []
        for lo, hi in [*sorted(covered), (len(text), len(text))]:
            rest.append(text[at:max(at, lo)])
            at = max(at, hi)
        original.cue.text = ''.join(rest).strip()
        original.held, original.names = [], []
        found = [original] if original.cue.text else []
    # The caption's own id goes to the part that already shows under it, else to the first.
    for part in sorted(found, key=lambda part: original.cue.id not in {row[-1] for row in part.held + part.names}):
        if original.cue.id in taken:
            part.cue.id += '-part-' + uuid.uuid4().hex[:10]
        taken.add(original.cue.id)
    return found


def _excerpt(original, run):
    """A caption of its own for some of the words in a row."""
    cue, words = original.cue, original.words
    first, last = words.index(run[0]), words.index(run[-1])
    lo = run[0]['char_start'] if first else 0
    # The mark after a word stays with it.
    hi = words[last + 1]['char_start'] if last + 1 < len(words) else len(cue.text)
    hi = max(run[-1]['char_end'], lo + len(cue.text[lo:hi].rstrip()))
    rows = [dict(word, char_start=word['char_start'] - lo, char_end=word['char_end'] - lo) for word in run]
    part = replace(copy.deepcopy(original), words=rows, override=None, status={})
    part.cue.text = cue.text[lo:hi]
    part.cue.start_ms = run[0]['start_ms'] if first else cue.start_ms
    part.cue.end_ms = run[-1]['end_ms'] if last + 1 < len(words) else cue.end_ms
    if layer_marks(cue):
        part.cue.appearance_override['text_marks'] = _shown_marks(layer_marks(cue), part.cue.text, lo)
    part.receipt = _spoken_receipt(part, rows, (original.receipt or {}).get('word_alignment', 'exact_token_text'))
    if starts := starts_in(part.receipt, cue):
        keep_starts(part.receipt, starts, part.cue, lo, 0)
    follow_in_recording(part.receipt, following(original.receipt, cue.start_ms, cue.end_ms),
                        [part.cue.start_ms, part.cue.end_ms], own=True)
    part.held = [(clip, a - lo, b - lo, key) for clip, a, b, key in original.held if a < hi and lo < b]
    part.names = [(a - lo, b - lo, key) for a, b, key in original.names if a < hi and lo < b]
    return part


def _more_than_shown(project, before, blocked, edges, protected):
    """Take captions off the timeline that are not in the recording what they are here: with words from several
    clips, which are apart there, or with an edge that the cut made (``edges``: see ``_own_edges``)."""
    found, left, receipts = [], [], project.studio_state[KEY]['instances']
    for cue in project.cues:
        if cue.id in protected:
            left.append(cue)
            continue
        words = _words(project, cue)[0] if cue.speaker_id not in blocked else ()
        clips = [_clip_of(before, word) for word in words]
        # A word on the edge of a clip belongs to the words before it.
        last = next((clip for clip in clips if clip is not None), None)
        runs = []
        for clip, word in zip(clips, words):
            clip = clip or last
            if not runs or clip is not last:
                runs.append((clip, []))
            runs[-1][1].append(word)
            last = clip
        own = {name: edges[cue.id, side] for side, name in enumerate(('start_ms', 'end_ms')) if (cue.id, side) in edges}
        if len(runs) < 2:
            if not own:
                left.append(cue)
                continue
            entry = _whole_caption(project, cue, before, words)
            row, receipt = entry['cue'], entry['receipt']
            link = following(receipt, row['start_ms'], row['end_ms'])
            row.update(own)
            if receipt:
                receipt['word_base_interval'] = interval = [row['start_ms'], row['end_ms']]
                follow_in_recording(receipt, link, interval, own=True)
            found.append(_original(project, entry))
            continue
        whole = _Original(cue, receipts.get(cue.id), None, '', words,
                          typed=hand_typed.is_typed(project.studio_state.get(hand_typed.KEY), cue.id))
        for number, (clip, run) in enumerate(runs):
            part, clock = _excerpt(whole, run), _source_clock(clip)
            part.path = _source_of(before, clip)
            part.cue.start_ms, part.cue.end_ms = time_in_recording(before, clip, part.cue, run)
            if not number:
                part.cue.start_ms = own.get('start_ms', part.cue.start_ms)
            if number + 1 == len(runs):
                part.cue.end_ms = own.get('end_ms', part.cue.end_ms)
            _retime(part.words, clock)
            part.receipt = _spoken_receipt(part, part.words, part.receipt['word_alignment'])
            part.receipt.pop(CLOCK, None)
            interval, names, link = [part.cue.start_ms, part.cue.end_ms], clip_names(before, clip), part.receipt.get('link_follow')
            if part.receipt.get('segment_anchors'):
                part.receipt.update(segment_anchors=starts_on(clock, part.receipt['segment_anchors']), anchor_base_interval=interval)
            on_it = bool(link) and not {link['clip_id'], link.get('instance_id')}.isdisjoint(names)
            follow_in_recording(part.receipt, link if on_it else None, interval, names, own=True)
            if on_it or parent_on(part.receipt, names):
                part.clips = list(dict.fromkeys([*names, *([link['clip_id']] if on_it else ())]))
            if number:
                part.cue.id += '-part-' + uuid.uuid4().hex[:10]
            found.append(part)
    project.cues = left
    return found


def _place(project, original, after, cues, taken):
    """Show what ``after`` plays of the original, beside the captions ``cues`` with the ids ``taken``."""
    kept = original.cue.id in {row[3] for row in original.held if row[3] in taken}
    if not kept:
        take_back_review_mark(project, original.cue.id, original.status)
    targets = sorted(after.segments, key=lambda s: (s.timeline_in_ms, s.id))
    with _filed_as(project, original) as saved:
        output = []
        entry, left_out = _carry_caption(project, original.cue, _recording(original.path, original.clips), after, targets,
                                         output, taken=taken, held=original.held, names=original.names,
                                         kept=True, edits=original.text_edits)
        if any(cue.id == original.cue.id for cue in output):
            saved.clear()
    for cue in output:
        hand_typed.mark(project.studio_state, cue, original.typed)
    original.rows = output
    cues.extend(output)
    taken.update(cue.id for cue in output)
    if entry is not None:
        entry['typed'] = original.typed
        if original.text_edits:
            entry['text_edits'] = original.text_edits
    if entry is not None and kept:
        entry.update({key: value for key, value in original.status.items() if key not in entry})
    return entry, left_out
