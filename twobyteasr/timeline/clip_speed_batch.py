"""The speed or the length of all chosen clips as one undo step: what the 「速度」 card of the 视频 page asks for.

Every clip is changed by the commands of ``clip_speed``, one after another on a draft, and the step is the difference
between the project and that draft. Two choices are added here:

* ``ripple`` off: only the clips change where they are. What follows stays, so a faster clip leaves a gap and a slower
  one needs as much room behind it. (Clips on another track than the main one never move what follows.)
* ``captions`` off: no caption moves.

Versions up to 1.3.3 open a clip that is faster than eight times as one at eight times and say nothing: its picture and
its sound part. A speed like that is therefore refused here, also where only the sound under a clip would get it. The
project format is as it was: nothing in a file could stop a version that is already out.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from ..projects.save_ownership import reads_owned_project
from ..projects.studio_project import MIN_CLIP_SPEED
from .clip_speed import _speed, _speed_of, set_duration_command, set_speed_command
from .studio_clip_edit import video_track_locked

OLD_SPEED_LIMIT = 8                     # the fastest a clip can be for 1.3.3 and older
OLD_SOUND_LIMIT = Fraction(1, 8)        # slower than this, they play the sound faster than the picture
SPEED, EACH, TOTAL = 'speed', 'each', 'total'
IN_THE_WAY = '后面的空位里已经有字幕：放慢之后会和它重叠'


class TooFastForOlderVersions(ValueError):
    """``least_ms``: the shortest the chosen clips can be together."""

    def __init__(self, speed, least_ms):
        super().__init__('1.3.3 和更早的版本最多认 8 倍：更快的片段会被它悄悄改成 8 倍，声音和画面对不上')
        self.speed, self.least_ms = speed, least_ms


class NoRoom(ValueError):
    """``ripple_helps``: with ripple there would be room (never on another track than the main one)."""

    def __init__(self, room_ms, need_ms, ripple_helps):
        super().__init__('后面的空位不够：放慢之后会压到后面的片段')
        self.room_ms, self.need_ms, self.ripple_helps = room_ms, need_ms, ripple_helps


@dataclass(frozen=True)
class Change:
    """One clip: ``film`` milliseconds of its file, shown from ``start`` for ``before``, then for ``after``."""
    clip_id: str
    track_id: str
    main: bool
    film: int
    start: int
    before: int
    after: int
    speed: Fraction


@dataclass(frozen=True)
class Plan:
    """``left_out``: chosen clips on locked tracks. ``chosen``: how many are left, with those that stay as they are."""
    changes: tuple
    left_out: tuple
    chosen: int
    before: int
    after: int
    ripple: bool
    captions: bool

    @property
    def delta(self):
        return self.after - self.before

    @property
    def moves_on(self):
        """By how much what follows on the main track moves."""
        return sum(change.after - change.before for change in self.changes if change.main) if self.ripple else 0


# ---------------------------------------------------------------- what is chosen, and what it would become

def chosen_clips(project, clip_ids):
    """``(track, clip)`` of these clips that can be changed, in time order, and the IDs of those on locked tracks."""
    wanted, free, locked = set(clip_ids), [], []
    for track in project.video_tracks:
        for clip in track.clips:
            if clip.id in wanted:
                locked.append(clip.id) if video_track_locked(project, track) else free.append((track, clip))
    return sorted(free, key=lambda row: (row[1].timeline_in_ms, row[0].id, row[1].id)), tuple(locked)


def _length(clip):
    return clip.timeline_out_ms - clip.timeline_in_ms


def _film(clip):
    return clip.source_out_ms - clip.source_in_ms


def _least(film):
    return max(1, round(Fraction(film, OLD_SPEED_LIMIT)))


def shared_out(films, total):
    """``total`` milliseconds for clips of these films, all at one speed: to the millisecond, none over the limit."""
    speed, lengths, film, done = Fraction(sum(films), total), [], 0, 0
    for part in films:
        film += part
        lengths.append(max(1, round(film / speed) - done))
        done += lengths[-1]
    lengths = [max(length, _least(part)) for length, part in zip(lengths, films)]
    over = sum(lengths) - total
    for number in sorted(range(len(films)), key=lambda n: _least(films[n]) - lengths[n]):
        given = min(over, lengths[number] - _least(films[number]))
        lengths[number] -= given
        over -= given
    return lengths


def _to_length(film, length):
    """The speed that makes ``film`` last ``length``: the limit itself where whole milliseconds seem to say more."""
    return Fraction(OLD_SPEED_LIMIT) if length == _least(film) and Fraction(film, length) > OLD_SPEED_LIMIT else _speed_of(film, length)


@reads_owned_project
def plan(project, clip_ids, mode, value, *, ripple=True, captions=True):
    """What ``value`` would make of the chosen clips: a speed, or the milliseconds of each or of all of them.

    Raises ``ValueError`` with the reason when it cannot be done. Changes nothing."""
    from .studio_clip_edit import _editable
    from .studio_media_pool import primary_video_track_id
    rows, left_out = chosen_clips(project, clip_ids)
    if not rows:
        raise ValueError('选中的片段都在锁定的轨道上，请先解锁' if left_out else '先在时间轴上选中视频片段')
    films, now = [_film(clip) for _track, clip in rows], [_length(clip) for _track, clip in rows]
    if min(films) < 1:
        raise ValueError('片段里没有可以变速的内容')
    least = sum(map(_least, films))
    if mode == SPEED:
        speeds = [_speed(value)] * len(rows)
        lengths = [max(1, round(film / speeds[0])) for film in films]
        if speeds[0] > OLD_SPEED_LIMIT and any(_speed_now(clip) != speeds[0] for _track, clip in rows):
            raise TooFastForOlderVersions(speeds[0], least)
    else:
        value = int(value)
        if value < 1:
            raise ValueError('时长要大于 0')
        if value == sum(now) if mode == TOTAL else set(now) == {value}:
            lengths = now
        elif mode == EACH:
            lengths, short = [value] * len(rows), [film for film in films if value < _least(film)]
            if short:
                raise TooFastForOlderVersions(Fraction(max(short), value), max(map(_least, films)))
        else:
            if value < least:
                raise TooFastForOlderVersions(Fraction(sum(films), value), least)
            lengths = shared_out(films, value)
        speeds = [Fraction(0) if length == old else _to_length(film, length) for film, length, old in zip(films, lengths, now)]
    main_id, changes = primary_video_track_id(project), []
    for (track, clip), film, length, speed in zip(rows, films, lengths, speeds):
        if length != _length(clip) or mode == SPEED and float(speed) != _speed_now(clip):
            changes.append(Change(clip.id, track.id, track.id == main_id, film, clip.timeline_in_ms, _length(clip), length, speed))
    result = Plan(tuple(changes), left_out, len(rows), sum(now), sum(lengths), ripple, captions)
    for change in changes:
        track = next(track for track in project.video_tracks if track.id == change.track_id)
        later = [clip for clip in track.clips if clip.timeline_in_ms >= change.start + change.before]
        moving = change.main and ripple
        _editable(project, track.id, clip_ids=[change.clip_id, *(clip.id for clip in later if moving)])
        if later and not moving and not (ripple and any(other.main for other in changes)):
            room = min(clip.timeline_in_ms for clip in later) - change.start - change.before
            if change.after - change.before > room:
                raise NoRoom(room, change.after - change.before, change.main)
    return result


def _speed_now(clip):
    return float(clip.playback_rate or 1.0)


def speeds_now(project, clip_ids):
    """The speeds of the chosen clips that can be changed, each once."""
    return sorted({_speed_now(clip) for _track, clip in chosen_clips(project, clip_ids)[0]})


def too_fast_for_older_versions(tracks):
    """``{(track, clip): speed}`` of the clips on these tracks that 1.3.3 would slow down."""
    return {(track.id, clip.id): _speed_now(clip) for track in tracks for clip in track.clips if _speed_now(clip) > OLD_SPEED_LIMIT}


@reads_owned_project
def stays_behind(project, made, *, page=None):
    """Names of the locked tracks that have something where ``made`` moves things: they stay, and no longer fit."""
    from .studio_caption_timeline import caption_ripple_skipped, locked_caption_speakers
    spans = [(change.start, change.start + change.before) for change in made.changes]
    if not spans:
        return []
    first = min((change.start for change in made.changes if change.main), default=None) if made.ripple else None

    def touched(start, end):
        return first is not None and end > first or any(start < b and end > a for a, b in spans)
    own = {change.track_id for change in made.changes}
    names = [track.name or track.id for track in project.video_tracks if track.id not in own and video_track_locked(project, track)
             and any(touched(clip.timeline_in_ms, clip.timeline_out_ms) for clip in track.clips)]
    names += [track.name or track.id for track in project.audio_tracks if track.locked
              and any(touched(clip.timeline_in_ms, clip.timeline_out_ms) for clip in track.clips)]
    if made.captions and any(change.main for change in made.changes):
        still = caption_ripple_skipped(project, locked_caption_speakers(project, page))
        found = {cue.speaker_id for cue in project.cues if cue.speaker_id in still and touched(cue.start_ms, cue.end_ms)}
        known = {speaker.id: speaker.name for speaker in project.speakers}
        names += [known.get(speaker) or speaker for speaker in sorted(found)]
    return names


# ---------------------------------------------------------------- the edit

@reads_owned_project
def speed_command(project, made, *, page=None, label='改变片段速度'):
    """``made`` as one undo step."""
    from .studio_caption_timeline import caption_ripple_skipped, locked_caption_speakers
    from .studio_clip_edit import ClipEditCommand, _working_copy
    if not made.changes:
        raise ValueError('片段速度没有改变')
    locked = locked_caption_speakers(project, page)
    still = locked if made.captions else locked | {cue.speaker_id for cue in project.cues}
    point = int(page.timeline.playhead_ms) if page is not None else None
    draft = _working_copy(project)
    near = _Near(draft, still)
    # The main track first: what lies on the others may move with it.
    for change in sorted(made.changes, key=lambda change: (not change.main, change.start)):
        clip = next(clip for track in draft.video_tracks for clip in track.clips if clip.id == change.clip_id)
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        near.around(*((start, end) if change.main else (None, None)))
        before = None if made.ripple or not change.main else _Before(draft, end)
        _change(draft, change, still).redo()
        delta = change.after - (end - start)
        if before is not None and delta:
            _put_back(draft, before, change, delta, still).redo()
        elif change.main:
            near.moved += delta
        if point is not None and change.main:
            if start < point < end:
                point = start + round((point - start) * Fraction(change.after, end - start))
            elif point >= end and made.ripple:
                point += delta
    near.around(None, None)
    if not made.ripple:
        _no_new_overlap(project, draft, caption_ripple_skipped(project, still))
    fast = too_fast_for_older_versions([*project.video_tracks, *project.audio_tracks])
    for key, speed in too_fast_for_older_versions([*draft.video_tracks, *draft.audio_tracks]).items():
        if fast.get(key) != speed:
            raise TooFastForOlderVersions(Fraction(speed), made.after)
    command = ClipEditCommand(project, draft, label, page, point)
    command.skipped_caption_speakers = frozenset(caption_ripple_skipped(project, locked)) if made.captions else frozenset()
    return command


class _Near:
    """Only the captions around the clip that is being changed are in the draft; the others wait outside.

    Those before it do not change. Those well after it only move on, and moving each of them for every clip is most of
    the work with many clips in a long film: they move once, by the sum."""
    ROOM = 10_000           # what is nearer than this can have to do with the captions of the clip

    def __init__(self, draft, still):
        from .studio_caption_timeline import KEY, caption_ripple_skipped, put_overrides_on_the_clock
        self.draft, self.moved, self.done, self.rows = draft, 0, [], {}
        self.whole = bool(draft.studio_state.get('link_imports'))       # those follow the clip they came with
        self.later = []                                                 # the next one last
        if not self.whole:
            draft.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
            put_overrides_on_the_clock(draft)
            skipped = caption_ripple_skipped(draft, still)              # these stay where they are, and in the draft
            self.later = self._out([cue for cue in draft.cues if cue.speaker_id not in skipped])
            self.later.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id), reverse=True)

    def _receipts(self):
        from .studio_caption_timeline import KEY
        return self.draft.studio_state[KEY]['instances']

    def _out(self, cues):
        receipts, names = self._receipts(), {cue.id for cue in cues}
        self.draft.cues = [cue for cue in self.draft.cues if cue.id not in names]
        self.rows.update({name: receipts.pop(name) for name in names if name in receipts})
        return cues

    def _back(self, cue):
        if cue.id in self.rows:
            self._receipts()[cue.id] = self.rows.pop(cue.id)
        self.draft.cues.append(cue)

    def around(self, start, end):
        """For the next clip; nothing waits with None."""
        from .studio_caption_timeline import shift_caption
        if self.whole:
            return
        reach = None if end is None else max([end, *(cue.end_ms for cue in self.draft.cues if cue.start_ms < end)])
        while self.later and (end is None or self.later[-1].start_ms + self.moved < reach + self.ROOM):
            cue = self.later.pop()
            self._back(cue)
            if self.moved:
                shift_caption(self.draft, cue, self.moved)
            if end is not None and cue.start_ms < end:
                reach = max(reach, cue.end_ms)
        if end is None:
            for cue in self.done:
                self._back(cue)
            self.done = []
        else:
            self.done += self._out([cue for cue in self.draft.cues if cue.end_ms < start - self.ROOM])
        self.draft.cues.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
        vars(self.draft).pop('_studio_state_runtime', None)


def _change(draft, change, still):
    """The verified command for this clip. A length that is exactly a speed is set as that speed."""
    if max(1, round(change.film / change.speed)) == change.after:
        return set_speed_command(draft, change.clip_id, change.speed, locked_speakers=still)
    return set_duration_command(draft, change.clip_id, change.after, locked_speakers=still)


# ---------------------------------------------------------------- without ripple: what follows goes back

class _Before:
    """Where everything was that is not part of the clip which ends at ``end``."""

    def __init__(self, project, end):
        from .audio_keyframes import KEY
        from .studio_edit_sequence import sequence_of
        from ..playback.chapter_progress_bar import KEY as CHAPTERS
        self.end, sequence = end, sequence_of(project)
        self.clips = {clip.id: (clip.timeline_in_ms, clip.timeline_out_ms)
                      for tracks in (project.video_tracks, project.audio_tracks) for track in tracks for clip in track.clips}
        self.captions = {cue.id: (cue.start_ms, cue.end_ms) for cue in project.cues}
        self.markers = {mark.id: mark.time_ms for mark in sequence.markers}
        self.range = {name: getattr(sequence, name) for name in ('in_point_ms', 'out_point_ms')}
        self.chapters = {row.get('id'): row for row in (project.studio_state.get(CHAPTERS) or {}).get('chapters') or ()}
        self.curves = {lane: {kind: rows for kind, rows in record.items() if isinstance(rows, list)}
                       for lane, record in (project.studio_state.get(KEY) or {}).items()}
        self.voices = [(row['start'], row['end']) for row in project.studio_state.get('audio_stem_replacements') or ()]


def _put_back(draft, before, change, delta, still):
    """After the clip was changed with ripple: everything from its old end on goes back where it was."""
    from ..playback.chapter_progress_bar import KEY as CHAPTERS
    from .held_pictures import held
    from .set_aside_captions import note, waiting
    from .studio_clip_edit import _finalize_edit, _rate, _shift, _working_copy
    from .studio_edit_sequence import sequence_of
    working, now = _working_copy(draft), before.end + delta
    assets = {asset.asset_id: asset for asset in working.media_pool}
    for track in working.video_tracks:
        if video_track_locked(draft, track):
            continue
        for clip in track.clips:
            old = before.clips.get(clip.id)
            if old is None or clip.id == change.clip_id:
                continue
            if old[0] >= before.end:
                _shift(clip, old[0] - clip.timeline_in_ms)
            elif old[1] > before.end and clip.timeline_out_ms == old[1] + delta and held(assets[clip.asset_id]):
                clip.timeline_out_ms = max(old[1], now)         # a title over the end: it still ends over the next clip
                clip.source_out_ms = clip.source_in_ms + max(1, round((clip.timeline_out_ms - clip.timeline_in_ms) * _rate(clip)))
    for lane in working.audio_tracks:
        for clip in () if lane.locked else lane.clips:
            old = before.clips.get(clip.id)
            if clip.linked_video_clip_id:
                continue                                        # follows its picture (the linked contract)
            if old is not None and old[0] >= before.end:
                _shift(clip, old[0] - clip.timeline_in_ms)
            elif old is None and clip.timeline_in_ms == now and delta < 0:
                _shift(clip, -delta)                            # cut off at the end of the clip just now
    skipped = _captions_back(working, before, delta, still)
    if delta < 0:
        note(working.studio_state, waiting(draft), 'open', locked=still, at=now, width=-delta)
    else:
        note(working.studio_state, waiting(draft), 'cut', locked=still, ranges=[[now, now + delta]])
    sequence = sequence_of(working)
    for name, old in before.range.items():
        if old is not None and (old > before.end or old == before.end and name == 'in_point_ms'):
            setattr(sequence, name, old)
    from dataclasses import replace
    sequence.markers = [replace(mark, time_ms=before.markers[mark.id]) if before.markers.get(mark.id, -1) >= before.end else mark
                        for mark in sequence.markers]
    for row in (working.studio_state.get(CHAPTERS) or {}).get('chapters') or ():
        for name in ('start_ms', 'end_ms'):
            if (old := before.chapters.get(row.get('id'), {}).get(name, -1)) >= before.end:
                row[name] = old
    _sound_settings_back(working, before, now)
    command = _finalize_edit(draft, working, '改变片段速度', locked_speakers=still)
    command.skipped_caption_speakers = frozenset(skipped)
    return command


def _captions_back(working, before, delta, still):
    from ..subtitle_rules import karaoke_timing
    from .clip_speed import KEY, LYRICS, _retime_look
    from .studio_caption_timeline import _remember, _words, caption_ripple_skipped, shift_caption
    skipped, at = caption_ripple_skipped(working, still), before.end + delta

    def back(time, start=True):
        """Where a moment from the old end of the clip on goes; the clip can be longer than the gap that was there."""
        return max(at, time - delta) if time > at or start and time == at else time
    for cue in working.cues:
        old = before.captions.get(cue.id)
        if old is None or cue.speaker_id in skipped:
            continue
        if old[0] >= before.end:
            if old[0] != cue.start_ms:
                shift_caption(working, cue, old[0] - cue.start_ms)
            continue
        if old[1] <= before.end or cue.end_ms != old[1] + delta:
            continue
        # Said in this clip and on in the next one: its later words, and what is kept for them, are where they were.
        timing = karaoke_timing.timing_of(cue) if karaoke_timing.status(cue) == 'ok' else None
        span, (words, reason) = (cue.start_ms, cue.end_ms), _words(working, cue)
        override = working.studio_state.get('term_word_overrides', {}).get(cue.id) or {}
        for word in (*words, *override.get('words', ())):
            word['start_ms'], word['end_ms'] = back(word['start_ms']), back(word['end_ms'], start=False)
            if word['start_ms'] >= word['end_ms']:
                raise ValueError(IN_THE_WAY)
        cue.end_ms = back(cue.end_ms, start=False)
        _remember(working, cue, cue, words, reason)
        look = dict(cue.transform or {})
        _retime_look(look, lambda _name, time, after=None: back(time), span, (cue.start_ms, cue.end_ms))
        if timing:
            look[karaoke_timing.KEY] = {**timing, 'duration_ms': cue.end_ms - cue.start_ms,
                                        'marks': [back(cue.start_ms + mark) - cue.start_ms for mark in timing['marks']]}
        if look != (cue.transform or {}):
            cue.transform = look
        receipt = working.studio_state[KEY]['instances'].get(cue.id) or {}
        if LYRICS in receipt:
            receipt[LYRICS] = [[back(start), back(end, start=False)] for start, end in receipt[LYRICS]]
    working.cues = sorted(working.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    return skipped


def _sound_settings_back(working, before, now):
    """Volume curves: as the change left them up to the end of the clip, as they were from its old end on."""
    from .audio_keyframes import KEY, GainCurve
    begin = max(before.end, now + 1)
    for lane, record in (working.studio_state.get(KEY) or {}).items():
        for kind, rows in before.curves.get(lane, {}).items():
            if record.get(kind) in (None, rows):
                continue                                        # a locked lane, or one that did not move
            old, moved = GainCurve.from_rows(rows), GainCurve.from_rows(record[kind])
            later = [row for row in rows if row[0] > begin]
            if later:
                left = next((row for row in reversed(rows) if row[0] <= begin), None)
                later = (old._part(left, later[0], begin, later[0][0]) if left else [[begin, old.at(begin), 'hold']]) + later
            elif rows and rows[-1][0] == begin:
                later = [rows[-1]]
            kept = [row for row in moved.rows() if row[0] < now]
            # Up to the end as loud as it was there; nothing is heard in the gap.
            record[kind] = kept + ([[now, moved.at(now), 'hold']] if later or len(kept) < len(moved.points) else []) + later
    if voices := working.studio_state.get('audio_stem_replacements'):
        if len(voices) == len(before.voices):
            working.studio_state['audio_stem_replacements'] = [
                {**row, 'start': start if start >= before.end else row['start'], 'end': end if end > before.end else row['end']}
                for row, (start, end) in zip(voices, before.voices)]


def _no_new_overlap(project, draft, skipped):
    def lanes(cues):
        found = {}
        for cue in sorted(cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id)):
            if cue.speaker_id not in skipped:
                found.setdefault(cue.speaker_id, []).append(cue)
        return found

    def touching(cues):
        pairs = set()
        for lane in lanes(cues).values():
            open_ones = []
            for cue in lane:
                open_ones = [other for other in open_ones if other.end_ms > cue.start_ms]
                pairs.update((other.id, cue.id) for other in open_ones)
                open_ones.append(cue)
        return {frozenset(pair) for pair in pairs}
    if touching(draft.cues) - touching(project.cues):
        raise ValueError(IN_THE_WAY)
