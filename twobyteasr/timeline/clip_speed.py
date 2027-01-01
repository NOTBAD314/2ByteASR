"""One constant speed for one clip (2026-12-23).

On the main track the film gets shorter or longer with it, as with a cut: everything after it moves, and what is said in it
is captioned faster or slower. A held picture that lies across all of it lasts as long as the same moments do; what was
recorded beside the film (``cut_ripple.film_sounds``) changes its speed at the same places, and music keeps its own. Whatever
else lies on it would come apart from the picture: that is named, and nothing is done.
On any other track only the clip's own end moves.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction

from . import retime_audio
from .edit_ledger import SLACK_MS
from .retime_clock import ClipClock, REMAINDERS, exact, record, stored_tick, word_owner

SLOWEST, FASTEST = .125, 8.
GRADE = 'colorGradeV1'


@dataclass(frozen=True)
class Moved:
    """Where a moment of the timeline is once the stretch ``start``–``end`` lasts until ``until``."""
    start: int
    end: int
    until: int
    before: ClipClock | None = None
    after: ClipClock | None = None

    def tick(self, ms):
        if ms <= self.start:
            return ms
        if ms >= self.end:
            return ms + self.until - self.end
        if self.before is None or self.after is None:
            return self.start + (ms - self.start) * Fraction(self.until - self.start, self.end - self.start)
        return self.start + self.after.project(self.before.source(ms - self.start))

    def __call__(self, ms) -> int:
        if ms <= self.start:
            return ms
        if ms >= self.end:
            return ms + self.until - self.end
        return self.start + round(self.tick(ms) - self.start)


class _Stored:
    """Added to a time stored in a clip's source: that time where its moment is now. ``held_pictures.later`` finds every
    such time of a clip and adds to it."""

    def __init__(self, clip, moved):
        self.source, self.begins, self.rate, self.moved = clip.source_in_ms, clip.timeline_in_ms, _rate(clip), moved

    def __radd__(self, source_ms):
        at = self.begins + (Fraction(source_ms) - self.source) / self.rate
        return source_ms if at <= self.moved.start else round(self.source + (self.moved(at) - self.begins) * self.rate)


def _rate(clip) -> Fraction:
    return Fraction(str(clip.playback_rate or 1.))


def _length(clip, rate) -> int:
    return max(1, round((clip.source_out_ms - clip.source_in_ms) / Fraction(str(rate))))


def stands_still(clip, asset) -> bool:
    """A picture, a text or a made layer: nothing in it plays."""
    from ..media.animated_gif import is_one_picture
    from .cut_compile import is_still
    from .freeze_frame import is_freeze
    from .held_pictures import held, made_layer
    effects = clip.effects or {}
    if 'puppet' in effects:
        return False
    return is_freeze(asset) or made_layer(asset) and not effects.get('nestedSequence') or is_still(asset.canonical_source) or (
        held(asset) and is_one_picture(asset.canonical_source, int(asset.duration_ms or 0), (asset.video_metadata or {}).get('fps')))


def _out_of_step(project, chosen, moved, *, fixed=(), recordings=None) -> list:
    """One sentence for everything on ``chosen``'s stretch of the film that could not go along with it, and what to do."""
    from . import cut_compile as cc, edit_ledger as el
    from .cut_ripple import SHORT_MS, film_sounds
    from .held_pictures import held
    own, beside = recordings if recordings is not None else film_sounds(project, el.read(project))
    assets, lines = {asset.asset_id: asset for asset in project.media_pool}, []
    for kind, track, clip in cc.timeline_clips(project):
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        if (kind == 'video' and clip is chosen) or start >= moved.end - SLACK_MS or end <= moved.start + SLACK_MS:
            continue
        asset, why = assets.get(clip.asset_id), ''
        across = start <= moved.start + SLACK_MS and end >= moved.end - SLACK_MS
        if kind == 'audio':
            if clip.id in own:
                why = '是录像自己的声音，已经从画面分离出来，变速后声音和画面会对不上。不要这段声音就先删掉它'
            elif clip.id not in beside and end - start <= SHORT_MS and (track.id, clip.id) not in fixed:
                why = '是配这个时刻的声音，变速后会对不上。先把它移开或删掉，变速后再放回来'
        elif not across:
            why = '只盖住其中一部分，变速后会对不上画面。先把画面切开，只变速被它整个盖住或完全没有它的一段；或先把它移开、剪短'
        elif asset is None or not held(asset):
            why = '也是会动的画面，盖着整段，变速后会和下面对不上。先把它移开或剪短'
        if why:
            first, last = (f'{ms / 1000:.3f}'.rstrip('0').rstrip('.') for ms in (start, end))
            lines.append((start, f'「{cc.clip_name(clip, asset)}」（{track.name}，{first}–{last} 秒）{why}'))
    return [line for _start, line in sorted(lines)] + (['用户点名要变速也得先这样做'] if lines else [])


def _grade_keys(effects, moved) -> dict:
    """The grade's keys count from the clip's start on the timeline, not in its source."""
    grade = (effects or {}).get(GRADE) or {}
    if not grade.get('keyframes'):
        return effects
    keys = {name: [[moved(point[0]), *point[1:]] for point in points] for name, points in grade['keyframes'].items()}
    if any(len({point[0] for point in points}) != len(points) for points in keys.values()):
        raise ValueError('变速后调色关键帧会重合，请先调整关键帧')
    return {**effects, GRADE: {**grade, 'keyframes': keys}}


def grade_goes_on(clip, ms) -> None:
    """The clip begins ``ms`` later on the timeline, at the picture that was there: its grade's keys count from its start."""
    grade = (getattr(clip, 'effects', None) or {}).get(GRADE) or {}          # a sound has none
    if not ms or not grade.get('keyframes'):
        return
    from ..playback.color_grading_engine import at_time
    now, keys = at_time(grade, ms), {}
    for name, points in grade['keyframes'].items():
        later = [[point[0] - ms, *point[1:]] for point in points if point[0] > ms]
        keys[name] = ([[0, now[name]]] if ms > 0 else []) + later or [[0, now[name]]]
    clip.effects = {**clip.effects, GRADE: {**grade, 'keyframes': keys}}


def _stretch(clip, moved) -> None:
    """A held picture across the stretch goes on until the same moment of the film as before."""
    from .held_pictures import later
    begins, until = clip.timeline_in_ms, moved(clip.timeline_out_ms)
    clip.effects = _grade_keys(later(clip.effects, _Stored(clip, moved)), lambda ms: moved(begins + ms) - begins)
    clip.source_out_ms += round((until - clip.timeline_out_ms) * _rate(clip))
    clip.timeline_out_ms = until


def _follow(clip, moved) -> None:
    """A sound on its own: what comes later moves. Music under the stretch keeps its speed; it ends earlier when the film
    gets shorter, and where it did when it gets longer."""
    from .studio_clip_edit import _shift
    if clip.timeline_in_ms >= moved.end - SLACK_MS:
        _shift(clip, moved.until - moved.end)
    elif clip.timeline_out_ms > moved.start + SLACK_MS:
        start = moved(clip.timeline_in_ms)
        length = min(clip.timeline_out_ms - clip.timeline_in_ms, max(1, moved(clip.timeline_out_ms) - start))
        clip.source_out_ms = min(clip.source_out_ms, clip.source_in_ms + round(length * _rate(clip)))
        clip.timeline_in_ms, clip.timeline_out_ms = start, start + length


def _in_step(clip, moved, change) -> list:
    """The pieces of a sound recorded beside the film: what lies on the stretch plays ``change`` times as fast."""
    import copy
    import uuid
    rate, begins, pieces = _rate(clip), clip.timeline_in_ms, []
    edges = [begins, *(ms for ms in (moved.start, moved.end) if begins + SLACK_MS < ms < clip.timeline_out_ms - SLACK_MS),
             clip.timeline_out_ms]
    for start, end in zip(edges, edges[1:]):
        piece = copy.copy(clip)
        piece.id = clip.id if not pieces else 'audio-' + uuid.uuid4().hex[:12]
        piece.source_in_ms = clip.source_in_ms + round((start - begins) * rate)
        piece.source_out_ms = clip.source_out_ms if end == edges[-1] else clip.source_in_ms + round((end - begins) * rate)
        if start >= moved.start - SLACK_MS and end <= moved.end + SLACK_MS:
            piece.playback_rate = float(rate * change)
        piece.timeline_in_ms, piece.timeline_out_ms = moved(start), moved(end)
        pieces.append(piece)
    return pieces


class _CaptionClock:
    """Keep fractional ticks in the editable receipt, never in recognition evidence.

    Each entry is guarded by the last displayed millisecond and row identity.
    Editing an endpoint replaces its anchor independently of the other endpoint.
    """
    def __init__(self, receipt, cue, moved):
        self.moved = moved
        self.owner = [cue.id, cue.text]
        self.receipt = receipt
        self.new = {}

    def exact(self, key, ms, owner):
        return exact(self.receipt, key, ms, owner)

    def map(self, key, ms, owner, minimum=0):
        original = self.exact(key, ms, owner)
        m = self.moved
        t = m.tick(original)
        # A rigid translation must not re-round a half tie at a different origin.
        if original <= m.start or original >= m.end:
            visible = max(minimum, ms + int(t - original))
        else:
            visible = max(minimum, m.start + round(t - m.start))
        record(self.new, key, visible, t, owner)
        return visible

    def words(self, words, group):
        for index, word in enumerate(words):
            owner = word_owner(self.owner, word)
            start = self.map(f'{group}.{index}.start', word['start_ms'], owner)
            end = self.map(f'{group}.{index}.end', word['end_ms'], owner, start)
            word.update(start_ms=start, end_ms=end)

    def store(self, working, cue):
        from .studio_caption_timeline import KEY
        receipt = working.studio_state[KEY]['instances'][cue.id]
        if self.new:
            receipt[REMAINDERS] = self.new
        else:
            receipt.pop(REMAINDERS, None)


def _retime_karaoke(cue, clock, start, end):
    """Map the authored offsets through the same piecewise clock as their cue.

    The source label describes how the editor was initialized. Even a 'words'
    timing can have hand-dragged boundaries. Never regenerate them from ASR.
    """
    from ..subtitle_rules import karaoke_timing as kt
    timing = (cue.transform or {}).get(kt.KEY)
    if timing is None:
        return
    try:
        valid = (kt.status(cue) == 'ok' and type(timing['duration_ms']) is int
                 and all(type(tick) is int for tick in timing['marks'])
                 and all(type(a) is int and type(b) is int and a < b for a, b in timing['spans']))
    except (ValueError, TypeError, KeyError, IndexError, OverflowError):
        valid = False
    if not valid:
        raise ValueError(f'字幕 {cue.id} 的 K 轴已失效，无法安全变速，请先检查文字和时间')

    # A split or a different spelling cannot inherit an old fractional
    # boundary just because it happens to have the same displayed offset.
    from hashlib import sha256
    from json import dumps
    shape = [cue.text, timing.get('split'), timing['spans']]
    token = sha256(dumps(shape, ensure_ascii=False).encode()).hexdigest()
    owner = [cue.id, '', token]
    duration = end - start
    marks = []
    for i, offset in enumerate(timing['marks']):
        key = f'karaoke.{i}'
        tick = cue.start_ms + offset
        # A true edge follows its cue. An inset can land exactly on an integer
        # while the cue rounds onto it, so an explicit zero also means independent.
        if offset in (0, timing['duration_ms']) and stored_tick(clock.receipt, key, tick, owner) is None:
            mapped = 0 if offset == 0 else duration
        else:
            mapped = clock.map(key, tick, owner) - start
            if mapped in (0, duration):
                clock.new.setdefault(key, [start + mapped, 0, 1, owner])
        if not 0 <= mapped <= duration or (marks and mapped - marks[-1] < kt.MIN_UNIT_MS):
            raise ValueError(f'字幕 {cue.id} 的 K 轴变速后无法保留逐字间距，请降低速度或调整标记')
        marks.append(mapped)
    cue.transform = {**cue.transform, kt.KEY: dict(timing, marks=marks, duration_ms=duration)}


def _retime_caption_motion(cue, clock, start, end):
    """Authored layer keys are cue-relative. Project them once, preserving easing and edge ownership."""
    transform = cue.transform or {}
    layers = transform.get('language_layers') or {}
    if not transform.get('caption_keys') and not any(row.get('keyframes') for row in layers.values()):
        return

    def retime(curves, layer):
        # Render-only records and unknown shapes must not be reinterpreted as editor keys.
        if not isinstance(curves, dict):
            raise ValueError('字幕动画关键帧格式无效，请先检查')
        result = {}
        for field, points in curves.items():
            result[field] = rows = []
            for i, point in enumerate(points):
                if not isinstance(point, (list, tuple)) or len(point) < 3 or type(point[0]) is not int:
                    raise ValueError('字幕动画关键帧缺少时间或缓动，请先检查')
                offset = point[0]
                key = f'motion.{layer}.{field}.{i}'
                owner = [cue.id, '', layer, field, i]
                absolute = cue.start_ms + offset
                if offset in (0, cue.end_ms - cue.start_ms) and stored_tick(clock.receipt, key, absolute, owner) is None:
                    tick = start if offset == 0 else end
                else:
                    tick = clock.map(key, absolute, owner, minimum=min(0, absolute))
                    if tick in (start, end):
                        clock.new.setdefault(key, [tick, 0, 1, owner])
                if rows and tick - start <= rows[-1][0]:
                    raise ValueError(f'字幕 {cue.id} 的动画关键帧变速后会重合，请降低速度或调整关键帧')
                rows.append([tick - start, *point[1:]])
        return result

    updated = dict(transform)
    if transform.get('caption_keys'):
        updated['caption_keys'] = retime(transform['caption_keys'], 'caption')
    if layers:
        updated['language_layers'] = {
            lang: dict(row, keyframes=retime(row['keyframes'], lang)) if row.get('keyframes') else row
            for lang, row in layers.items()}
    cue.transform = updated


def _captions(working, moved, locked, *, local=False, protect=None) -> set:
    """What is said in the stretch is said faster or slower, word by word. The speakers whose captions stay."""
    from .studio_caption_timeline import KEY, _remember, _words, caption_ripple_skipped, shift_caption
    skipped = caption_ripple_skipped(working)
    instances = working.studio_state.get(KEY, {}).get('instances', {})
    for cue in working.cues:
        if cue.speaker_id in skipped or cue.end_ms < moved.start:
            continue
        clock = _CaptionClock(instances.get(cue.id, {}), cue, moved)
        if clock.exact('end', cue.end_ms, clock.owner) <= moved.start:
            continue
        later = clock.exact('start', cue.start_ms, clock.owner) >= moved.end
        if local and later:
            if clock.exact('start', cue.start_ms, clock.owner) < moved.until:
                raise ValueError('局部变速会覆盖后续字幕，请缩短片段或启用波纹')
            continue
        if protect is not None:
            if cue.speaker_id in locked or cue.id in protect:
                raise ValueError('字幕已锁定，请先解锁或关闭字幕跟随')
            if local and clock.exact('end', cue.end_ms, clock.owner) > moved.end:
                raise ValueError('跨越片尾的字幕无法局部跟随')
        if later:
            delta = moved.until - moved.end
            shift_caption(working, cue, delta)
            continue
        words, reason = _words(working, cue)
        clock.words(words, 'word')
        start = clock.map('start', cue.start_ms, clock.owner)
        end = clock.map('end', cue.end_ms, clock.owner, start + 1)
        _retime_karaoke(cue, clock, start, end)
        _retime_caption_motion(cue, clock, start, end)
        cue.start_ms, cue.end_ms = start, end
        _remember(working, cue, cue, words, reason)
        clock.words((working.studio_state.get('term_word_overrides', {}).get(cue.id) or {}).get('words', ()), 'term')
        clock.store(working, cue)
    return skipped


def _note(working, people, moved, locked, *, local=False) -> None:
    """The change for the captions of ignored speakers, who are not on the timeline: see ``set_aside_captions``.
    ``points`` are moments of the film and where they are after it, straight from one to the next. A constant speed
    has two, as exact fractions: a half millisecond has to be rounded as on the timeline."""
    from .set_aside_captions import note
    span = moved.end - moved.start
    if isinstance(moved.after, ClipClock):
        points = [[moved.start + at, str(moved.start + moved.after.project(moved.before.source(at)))] for at in (0, span)]
    else:
        points = [[ms, str(round(float(moved.tick(ms)), 3))] for ms in range(moved.start, moved.end, max(20, span // 400))]
        points.append([moved.end, str(moved.until)])
    note(working.studio_state, people, 'speed', locked=locked, points=points, until=moved.until,
         **({'local': True} if local else {}))


class _Points:
    """The noted way through a stretch, in the place of its first clock."""

    def __init__(self, points):
        self.old, self.new = ([Fraction(point[side]) - points[0][0] for point in points] for side in (0, 1))

    def source(self, local):
        from bisect import bisect_right
        after = min(max(1, bisect_right(self.old, local)), len(self.old) - 1)
        a, b, c, d = self.old[after - 1], self.old[after], self.new[after - 1], self.new[after]
        return c + (local - a) * (d - c) / (b - a)


def captions_that_were_away(working, points, until, *, local=False) -> None:
    """``_captions`` for a noted change. Nobody is there to be asked any more, so it refuses nothing: where
    hand-set karaoke marks or animation keys would fall together, the caption comes back without them."""
    from ..subtitle_rules import karaoke_timing as kt
    moved = Moved(points[0][0], points[-1][0], until, _Points(points), ClipClock(Fraction(1)))

    def without_marks(transform):
        return {key: value for key, value in transform.items() if key != kt.KEY}

    def without_keys(transform):
        layers = {lang: {key: value for key, value in row.items() if key != 'keyframes'}
                  for lang, row in (transform.get('language_layers') or {}).items()}
        return {**{key: value for key, value in transform.items() if key != 'caption_keys'},
                **({'language_layers': layers} if layers else {})}
    cues = working.cues
    for cue in cues:
        if local and cue.start_ms >= moved.end:
            continue
        working.cues = [cue]
        whole = dict(cue.transform or {})
        for give_up in (dict, without_marks, without_keys, lambda transform: without_keys(without_marks(transform))):
            cue.transform = give_up(whole)
            try:
                _captions(working, moved, (), local=local)
                break
            except ValueError:
                continue
    working.cues = cues


def _film_follows(working, clip_id, moved, change, beside, *, fixed=None) -> None:
    """Every track, mark and in / out point after a change of length on the main track, where the clip plays ``change``
    times as fast as before. ``beside``: ids of the sounds that must stay in step with it."""
    from .audio_keyframes import curves_follow, retimed
    from .cut_ripple import STEMS, chapters_follow, hand_on
    from .studio_clip_edit import _shift
    from .studio_edit_sequence import sequence_of
    for track in working.video_tracks:
        for clip in track.clips:
            if clip.id == clip_id:
                continue
            if clip.timeline_in_ms >= moved.end - SLACK_MS:
                _shift(clip, moved.until - moved.end)
            elif clip.timeline_out_ms >= moved.end - SLACK_MS:
                _stretch(clip, moved)
    if fixed is None:  # Legacy single-clip command trims music and follows recorded sound.
        playing_on = {track.id for track in working.audio_tracks for clip in track.clips
                      if not clip.linked_video_clip_id and clip.id not in beside
                      and clip.timeline_in_ms < moved.end - SLACK_MS and clip.timeline_out_ms > moved.start + SLACK_MS}
        manual = {track.id for track in working.audio_tracks} - playing_on
    else:
        manual = retime_audio.manual_lanes(working, moved, fixed)

    def follow_curve(curve):
        if len({moved(at) for at in curve.times}) != len(curve.times):
            raise ValueError('变速后音量包络关键帧会重合，请先调整关键帧')
        return retimed(curve, moved, moved.start, moved.end)

    curves_follow(working, follow_curve, manual)
    for track in working.audio_tracks:
        clips = []
        for clip in track.clips:
            if clip.id in beside and clip.timeline_in_ms < moved.end - SLACK_MS and clip.timeline_out_ms > moved.start + SLACK_MS:
                pieces = _in_step(clip, moved, change)
                hand_on(working, clip.id, pieces[-1].id)
                clips += pieces
                continue
            if not clip.linked_video_clip_id:           # one that belongs to a picture follows it
                if fixed is None or ((track.id, clip.id) not in fixed and clip.timeline_in_ms >= moved.end):
                    _follow(clip, moved)
            clips.append(clip)
        track.clips = sorted(clips, key=lambda clip: (clip.timeline_in_ms, clip.id))
    if working.studio_state.get(STEMS):
        working.studio_state[STEMS] = [dict(row, start=moved(row['start']), end=moved(row['end']))
                                       for row in working.studio_state[STEMS]]
    sequence = sequence_of(working)
    for name in ('in_point_ms', 'out_point_ms'):
        if getattr(sequence, name) is not None:
            setattr(sequence, name, moved(getattr(sequence, name)))
    sequence.markers = [replace(mark, time_ms=moved(mark.time_ms)) for mark in sequence.markers]
    chapters_follow(working, moved)


def clip_speed_command(project, track_id, clip_id, rate, *, locked_speakers=()):
    """The clip plays at ``rate`` times the speed of its file. A ``ValueError`` says what is in the way."""
    from . import edit_ledger as el
    from .cut_ripple import film_sounds, locked_after
    from .studio_clip_edit import _editable, _finalize_edit, _split_preserves_captions, _working_copy
    from .studio_media_pool import asset_by_id, primary_video_track_id, track_by_id
    track = _editable(project, track_id, clip_ids=(clip_id,))
    clip = next((clip for clip in track.clips if clip.id == clip_id), None)
    if clip is None:
        raise ValueError('目标片段已不存在，请重新选择')
    if not SLOWEST <= float(rate) <= FASTEST:
        raise ValueError(f'速度须在 {SLOWEST:g} 至 {FASTEST:g} 倍之间，1 是原速')
    if stands_still(clip, asset_by_id(project, clip.asset_id)):
        raise ValueError('图片、文字和图层是静止的，没有速度；要它停得久一点或短一点，改它的长度')
    if abs(float(rate) - float(clip.playback_rate or 1.)) < 1e-6:
        raise ValueError(f'它现在就是 {float(rate):g} 倍')
    moved = Moved(clip.timeline_in_ms, clip.timeline_out_ms, clip.timeline_in_ms + _length(clip, rate),
                  ClipClock.read(project, clip), ClipClock(Fraction(str(rate))))
    locked_speakers = set(locked_speakers) | set(project.studio_state.get('locked_speakers') or ())
    locked_speakers.update(project.studio_state.get('subtitle_track_locks') or ())
    main, skipped = track.id == primary_video_track_id(project), set()
    if main and (problems := [*locked_after(project, moved.start, locked_speakers), *_out_of_step(project, clip, moved)]):
        raise ValueError('\n'.join(problems))
    retime_audio.check_components(project)
    working = _working_copy(project) if main else _working_copy(
        project, independent=False, preserve_captions=_split_preserves_captions(project))
    lane = track_by_id(working, track_id)
    chosen = next(clip for clip in lane.clips if clip.id == clip_id)
    begins = moved.start
    chosen.effects = _grade_keys(chosen.effects, lambda ms: moved(begins + ms) - begins)
    change = Fraction(str(float(rate))) / _rate(chosen)
    chosen.playback_rate, chosen.timeline_out_ms = float(rate), moved.until
    moved.after.store(working, chosen)
    if main:
        _film_follows(working, clip_id, moved, change, film_sounds(project, el.read(project))[1])
        skipped = _captions(working, moved, locked_speakers,
                            protect=set(project.studio_state.get('locked_cue_ids') or ()))
        from .set_aside_captions import waiting
        _note(working, waiting(project), moved, locked_speakers)
    lane.clips.sort(key=lambda clip: (clip.timeline_in_ms, clip.id))
    command = _finalize_edit(project, working, '改变片段速度', locked_speakers=locked_speakers)
    command.skipped_caption_speakers = frozenset(skipped)
    return command


def _audio_lane(project, targets):
    """Only independent instances, including a sound explicitly detached on a linked lane."""
    from .studio_track_gain import audio_track_locked
    from .cut_ripple import STEMS
    if not targets or any(not isinstance(pair, (tuple, list)) or len(pair) != 2
                          or not all(isinstance(k, str) and k for k in pair) for pair in targets):
        return None
    ids = {key for _, key in targets}
    lane = targets[0][0]
    if len(ids) != len(targets) or any(t != lane for t, _ in targets):
        return None
    tracks = [t for t in project.audio_tracks if t.id == lane]
    if len(tracks) != 1 or any(t.id == lane for t in project.video_tracks):
        return None
    track = tracks[0]
    groups = [g for g in project.av_track_groups if g.audio_track_id == lane]
    if groups or track.linked_video_track_id:
        # Detach keeps the sound on A1. Its *neighbours* may still belong to V1.
        if (len(groups) != 1 or not groups[0].linked
                or groups[0].video_track_id != track.linked_video_track_id
                or sum(t.id == track.linked_video_track_id for t in project.video_tracks) != 1):
            return None
    if (audio_track_locked(project, lane) or track.stream_ordinal >= 0
            or any((c.linked_video_clip_id or c.link_group_id) and (not groups or c.id in ids)
                   for c in track.clips)
            or any(lane == row.get('source') or lane in row.get('lanes', ())
                   for row in project.studio_state.get(STEMS) or ())):
        return None
    if len({c.id for c in track.clips}) != len(track.clips):
        return None
    seen = set()
    end = 0
    for clip in sorted(track.clips, key=lambda c: c.timeline_in_ms):
        if clip.timeline_in_ms < end or clip.timeline_out_ms <= clip.timeline_in_ms:
            return None
        end = clip.timeline_out_ms
        if clip.id in ids and clip.source_out_ms > clip.source_in_ms:
            seen.add(clip.id)
    if seen != ids:
        return None
    from ..media.audio_streams import asset_streams

    # Older single-stream assets may not have a probe table. An explicit
    # ordinal, however, must still resolve uniquely in the current asset.
    selected = [c for c in track.clips if c.id in ids]
    wanted = {c.asset_id for c in selected}
    available = {}
    for asset in project.media_pool:
        if asset.asset_id not in wanted:
            continue
        metadata = asset.audio_metadata or {}
        if asset.asset_id in available or metadata.get('has_audio') is False:
            return None
        rows = asset_streams(asset)
        ordinals = [s['ordinal'] for s in rows]
        if len(set(ordinals)) != len(rows) or (metadata.get('streams') and not rows):
            return None
        available[asset.asset_id] = set(ordinals) if rows else {0}
    if any(c.stream_index not in available.get(c.asset_id, ()) for c in selected):
        return None
    return track


def audio_timing_supported(project, selections) -> bool:
    """Read-only selection preflight. Duration-dependent collisions are checked at submission."""
    from ..projects.save_ownership import access
    if project is None or selections is None:
        return False
    with access(project):
        return _audio_lane(project, list(selections)) is not None


def _audio_timing(project, targets, speed, duration_ms, preserve_pitch, pitch_cents, formant, ripple, follow_envelopes, keep_pitch):
    from copy import deepcopy
    from .studio_media_commands import MediaGraphCommand
    from ..playback.clip_pitch import KEY, pitch_key

    track = _audio_lane(project, targets)
    if track is None:
        raise ValueError(f'{targets[0][0]} 无法单独变速，请检查素材音频流、音轨锁、音画关联、分离人声或片段重叠')
    retime_audio.check_components(project)
    from .audio_keyframes import KEY as CURVES
    envelope = project.studio_state.get(CURVES, {}).get(track.id, {})
    if (not follow_envelopes and (speed is not None or duration_ms is not None)
            and (envelope.get('manual') or envelope.get('duck'))):
        raise ValueError(f'独立音轨「{track.name}」({track.id}) 含工程时间包络，请先处理包络再变速')
    chosen = {key for _, key in targets}
    tracks = list(project.audio_tracks)
    draft = deepcopy(track)
    tracks[tracks.index(track)] = draft
    offset = end = 0
    for clip in sorted(draft.clips, key=lambda c: c.timeline_in_ms):
        if offset and (clip.linked_video_clip_id or clip.link_group_id):
            raise ValueError(f'波纹会移动「{track.name}」的关联原声，请关闭波纹或先调整相邻片段')
        clip.timeline_in_ms += offset
        clip.timeline_out_ms += offset
        if clip.timeline_in_ms < end:
            raise ValueError(f'音轨「{track.name}」({track.id}) 在 {clip.timeline_in_ms} 毫秒会重叠，请缩短时长或启用波纹')
        if clip.id in chosen:
            span = clip.source_out_ms - clip.source_in_ms
            target = Fraction(span, duration_ms) if duration_ms is not None else speed
            if target is not None:
                if not SLOWEST <= target <= FASTEST:
                    raise ValueError('速度须在 0.125 至 8 倍之间')
                length = round(span / target)
                if length < 1:
                    raise ValueError('变速后片段不足一毫秒')
                until = clip.timeline_in_ms + length
                if ripple:
                    offset += until - clip.timeline_out_ms
                clip.timeline_out_ms = until
                clip.playback_rate = float(target)
            pitch_key(clip.effects)
            if not keep_pitch:
                pitch = dict(clip.effects.get(KEY, {}))
                pitch.update(mode='custom' if pitch_cents else 'preserve' if preserve_pitch else 'natural',
                             cents=pitch_cents, formant=formant)
                if pitch_cents or formant or not preserve_pitch or len(pitch) > 3:
                    clip.effects[KEY] = pitch
                else:
                    clip.effects.pop(KEY, None)
        end = clip.timeline_out_ms
    # This command already has a Rust-first admission path and an exact
    # before-state check. It never invokes the video or caption ripple planner.
    state = retime_audio.audio_state(project, draft) if draft != track and (speed or duration_ms) else None
    if follow_envelopes and envelope.get('manual') and (speed is not None or duration_ms is not None):
        state = retime_audio.follow_manual(project, state, track, draft, chosen, ripple)
    command = MediaGraphCommand(project, project.media_pool, project.video_tracks, tracks,
                                project.av_track_groups, '独立音频变速与音高', after_state=state)
    _check_audio_graph(project, command, tracks)
    return command


def _check_audio_graph(project, command, tracks):
    # Validation on push can materialize missing links or erase other streams.
    # Check its fixed point on the command's private copies before any Rust edit.
    from types import SimpleNamespace
    from ..projects.studio_project import sync_linked_av_contract
    candidate = SimpleNamespace(
        media_pool=command.after_pool, video_tracks=command.after_tracks,
        audio_tracks=command.after_audio_tracks, av_track_groups=command.after_av_track_groups,
        studio_state=project.studio_state,
    )
    sync_linked_av_contract(candidate)
    if (candidate.audio_tracks != tracks or candidate.media_pool != project.media_pool
            or candidate.av_track_groups != project.av_track_groups):
        raise ValueError('关联音轨或音频流已变化，请先检查素材与音画关联')


def clip_timing_command(project, selections, *, rate=None, duration_ms=None, preserve_pitch=True,
                        pitch_cents=0, formant=False, ripple=True, follow_captions=True,
                        locked_speakers=(), follow_envelopes=False, speed_curve=None, confirmed_sounds=(), keep_pitch=False,
                        continuous_curve=None, prepared=None):
    """One undoable edit. Duration is per selected clip; rate is absolute.

    Independent audio ripples only its own lane. Only primary video ripples the film. Disjoint clips on one lane are evaluated in
    reverse timeline order, so every range is expressed in its original clock.
    No live command runs until the entire draft has passed AV validation.
    """
    from . import edit_ledger
    from .cut_ripple import film_sounds, locked_after
    from .studio_clip_edit import _editable, _finalize_edit, _working_copy
    from .studio_media_pool import asset_by_id, primary_video_track_id, track_by_id

    if continuous_curve is not None and (not ripple or speed_curve is not None or rate is not None
                                         or duration_ms is not None or not preserve_pitch or keep_pitch):
        raise ValueError('片内连续曲线须开启波纹，请选择保调或指定音高')
    if speed_curve is not None and (rate is not None or duration_ms is not None or not ripple):
        raise ValueError('按剪点分段变速需要开启波纹，并单独指定速度曲线')
    if rate is not None and duration_ms is not None:
        raise ValueError('速度和目标时长只能指定一项')
    if duration_ms is not None and (type(duration_ms) is not int or duration_ms <= 0):
        raise ValueError('目标时长须为正整数毫秒')
    if type(pitch_cents) is not int or not -1200 <= pitch_cents <= 1200:
        raise ValueError('音高须在 -1200 至 1200 整数音分之间')
    if any(type(flag) is not bool for flag in (preserve_pitch, formant, ripple, follow_captions, follow_envelopes, keep_pitch)):
        raise ValueError('速度选项必须为开关')
    try:
        speed = None if rate is None else Fraction(str(rate))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('速度无效') from exc
    if keep_pitch and (pitch_cents or formant or not preserve_pitch):
        raise ValueError('保留各段音高时不能同时设置统一音高')
    targets = list(selections)
    if not targets or any(not isinstance(pair, (tuple, list)) or len(pair) != 2
                          or not all(isinstance(k, str) and k for k in pair) for pair in targets):
        raise ValueError('请先选择视频片段')
    lanes = {lane for lane, _ in targets}
    ids = {key for _, key in targets}
    if len(lanes) != 1 or len(ids) != len(targets):
        raise ValueError('请选择同一视频轨上的不同片段')
    lane_id, = lanes
    from ..projects.save_ownership import access
    with access(project):
        if any(t.id == lane_id for t in project.audio_tracks):
            if speed_curve is not None or continuous_curve is not None:
                raise ValueError('速度曲线需要选择主视频轨上的片段')
            return _audio_timing(project, targets, speed, duration_ms, preserve_pitch, pitch_cents, formant, ripple, follow_envelopes, keep_pitch)
    track = _editable(project, lane_id, clip_ids=ids)
    originals = [item for item in track.clips if item.id in ids]
    if {c.id for c in originals} != ids or len(originals) != len(ids):
        raise ValueError('片段已改变，请重新选择')
    main = lane_id == primary_video_track_id(project)
    curve_lengths = {}
    take = None
    if continuous_curve is not None:
        from . import continuous_edit
        if not main or len(originals) != 1:
            raise ValueError('片内连续曲线只应用到一段主轨视频')
        take = continuous_edit.request(project, originals[0], continuous_curve)
        curve_lengths[take.clip_id] = take.clock.duration
    if speed_curve is not None:
        from .retime_curve import durations_at_cuts
        sequence = sorted(originals, key=lambda c: c.timeline_in_ms)
        if (not main or len(sequence) < 2 or any(
                left.timeline_out_ms != right.timeline_in_ms for left, right in zip(sequence, sequence[1:]))):
            raise ValueError('请选择主视频轨上至少两个首尾相接的片段')
        if not isinstance(speed_curve, (tuple, list)) or len(speed_curve) != 3:
            raise ValueError('请指定曲线的起点、终点和插值')
        lengths = durations_at_cuts([c.source_out_ms - c.source_in_ms for c in sequence], *speed_curve)
        curve_lengths = dict(zip((c.id for c in sequence), lengths))
    edits = []
    for clip in sorted(originals, key=lambda c: c.timeline_in_ms, reverse=True):
        if stands_still(clip, asset_by_id(project, clip.asset_id)):
            raise ValueError('静止画面不支持变速')
        span = clip.source_out_ms - clip.source_in_ms
        wanted = curve_lengths.get(clip.id, duration_ms)
        target = Fraction(span, wanted) if wanted is not None else speed
        if target is None:
            target = _rate(clip)
        if not SLOWEST <= target <= FASTEST:
            raise ValueError('速度须在 0.125 至 8 倍之间')
        length = (clip.timeline_out_ms - clip.timeline_in_ms if target == _rate(clip)
                  and wanted is None else round(span / target))
        if length < 1:
            raise ValueError('变速后片段不足一毫秒')
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        if any(c is not clip and c.timeline_in_ms < end and start < c.timeline_out_ms for c in track.clips):
            raise ValueError('重叠片段不能一起变速')
        edits.append((clip, target, Moved(start, end, start + length,
                                          ClipClock.read(project, clip), take.clock if take else ClipClock(target))))

    retiming = bool(take) or any(m.until != m.end or target != _rate(c) for c, target, m in edits)
    follow = main and retiming and follow_captions
    if retiming and project.studio_state.get('link_imports'):
        raise ValueError('请先解除关联导入，再变速')
    locked = set(locked_speakers)
    for key in ('locked_speakers', 'subtitle_track_locks'):
        locked.update(project.studio_state.get(key) or ())
    if main and retiming and not ripple:
        from .audio_keyframes import KEY as CURVES
        curves = project.studio_state.get(CURVES, {})
        for lane in project.audio_tracks:
            if (lane.linked_video_track_id == lane_id and curves.get(lane.id, {}).get('manual')
                    or curves.get(lane.id, {}).get('duck')):
                raise ValueError(f'局部变速无法同步音轨「{lane.name}」({lane.id}) 的音量包络，请先处理包络或启用波纹')
    retime_audio.check_components(project)
    fixed = set()
    if main and retiming:
        ledger = edit_ledger.read(project)
        recordings = film_sounds(project, ledger)
        changes = [(c, m) for c, target, m in edits if take or m.until != m.end or target != _rate(c)]
        fixed = retime_audio.fixed_sounds(project, [m for _, m in changes], ripple, ledger, recordings,
                                           confirmed=confirmed_sounds)
        for c, m in changes:
            problems = _out_of_step(project, c, m, fixed=fixed, recordings=recordings)
            if ripple:
                problems += locked_after(project, m.start, locked if follow else ())
            if problems:
                raise ValueError('\n'.join(problems))
            if not ripple and any(t.id != lane_id and other.timeline_in_ms < max(m.end, m.until)
                                  and other.timeline_out_ms > m.start for t in project.video_tracks for other in t.clips):
                raise ValueError('非波纹变速不支持叠放画面')
    from .studio_caption_timeline import independent_captions
    migrate = bool(take and not independent_captions(project) and project.cues)
    working = _working_copy(project, independent=follow and not migrate,
                            preserve_captions=not follow and not migrate)
    translations = continuous_edit.materialize_captions(project, working) if migrate else None
    from .set_aside_captions import waiting
    people = waiting(project) if follow else ()
    lane = track_by_id(working, lane_id)
    by_id = {c.id: c for c in lane.clips}
    pitch = dict(mode='custom' if pitch_cents else 'preserve' if preserve_pitch else 'natural',
                 cents=pitch_cents, formant=formant)
    skipped = set()
    for original, target, moved in edits:
        clip = by_id[original.id]
        effects = dict(clip.effects or {})
        if not keep_pitch:
            # Retain forward-compatible properties attached to the existing pitch effect.
            previous = dict(effects.get('playbackPitchV1') or {})
            previous.update(pitch)
            if pitch_cents or formant or not preserve_pitch or len(previous) > 3:
                effects['playbackPitchV1'] = previous
            else:
                effects.pop('playbackPitchV1', None)
        clip.effects = effects
        if not take and target == _rate(original) and moved.end == moved.until:
            continue
        clip.effects = _grade_keys(effects, lambda ms: moved(moved.start + ms) - moved.start)
        clip.playback_rate = float(target)
        clip.timeline_out_ms = moved.until
        if take:
            if prepared is not None:
                continuous_edit.bind(working, clip, take, prepared)
        else:
            moved.after.store(working, clip)
        if main and ripple:
            _film_follows(working, clip.id, moved, target / _rate(original), set(), fixed=fixed)
        if follow:
            skipped.update(_captions(working, moved, locked, local=not ripple,
                                     protect=set(project.studio_state.get('locked_cue_ids') or ())))
            _note(working, people, moved, locked, local=not ripple)
    if take and prepared is None:
        raise continuous_edit.NeedMedia(take)
    command = _finalize_edit(project, working, '片内连续变速' if take else '变速与音高', locked_speakers=locked)
    if take:
        command.curve_asset = continuous_edit.AssetChange(working.media_pool[-1], prepared.stat)
        if translations is not None:
            command.caption_translations = translations
    if retiming:
        retime_audio.check_audio_draft(project, working, fixed)
    command.skipped_caption_speakers = frozenset(skipped)
    return command
