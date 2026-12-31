"""Long stretches without a caption: a tune, nobody there, waiting, or something worth a listen (2026-12-23).

No caption proves nothing: it may be a tune, a loading screen, a laugh, a line nobody recognised or a character
in the game. One cue is never enough either, so every stretch is weighed from all there is:

* the captions around it, their words and how loud they are;
* the voice check, the measures of ``cut_sound``, sudden swells in the vocal band;
* the separated voice, where the project has one; the streamer's own voice, where a reference was given;
* the picture, for the ones that would be ticked.

What comes out per stretch: a kind, what to cut, whether it is ticked, and why in one sentence. What sounds like
talk is not offered at all; what the cues disagree about is offered without a tick. No Qt here.
"""
from __future__ import annotations

import re
import subprocess
import time
import wave
from dataclasses import dataclass

from ..timeline.studio_clip_edit import merge_ranges
from . import cut_sound

MUSIC, EMPTY, WAIT, REPEAT, ASK = "music", "empty", "wait", "repeat", "ask"
WHOLE, ENDS, MIDDLE, KEEP = "whole", "ends", "middle", "keep"
SHAPES = (WHOLE, ENDS, MIDDLE, KEEP)
# Said shortly before a stretch in which nothing is said, or right after it.
WAITING = re.compile(r"等我|等一?[下会會]|稍等|[加载載]{2}|读条|讀條|排队|排隊|匹配|载入|喝口?水|厕所|廁所|接.{0,2}电话|"
                     r"找一?找|下一[页頁张張关關]|切[换換]|重启|重啟|loading|hold on|one (?:sec|moment)|"
                     r"ちょっと待|少々お待ち|ロード", re.IGNORECASE)
LONGEST_MS = 180_000            # nobody clears three minutes of film without looking
BREATH_MS = 150                 # left beside a caption even where a whole stretch goes
MARGIN_MS = 500                 # left around what must stay
SMALLEST_MS = 1200              # a cut shorter than this is not worth a seam
HOST = "无字幕疑似主播"           # ``studio_host_audio``: the reference voice is heard here
# The separated voice in a stretch, ``stem`` in a finding. Only ``QUIET`` says that nobody is there: it sounds in the
# lines around and not here. A track that is ``EMPTY`` in those lines too came from a separation that failed or from
# another sound, and one that was ``UNREAD`` here says nothing. No separated voice at all: "".
HEARD_THERE, QUIET, NO_VOICE, UNREAD = "heard", "quiet", "empty", "unread"


@dataclass(frozen=True)
class Policy:
    """What one strength does, not only how much of it."""

    shortest_ms: int
    shape: str
    edge_ms: int                # left at each end by 留头尾
    keep_s: float               # left altogether by 留 N 秒
    ticks: str                  # "agreed": every cue says so; "clear": no voice in all; "most": also against the voice check
    asks: bool = True           # list what nobody can tell


POLICIES = {"less": Policy(10_000, MIDDLE, 2000, 6, "agreed", asks=False),
            "even": Policy(5000, ENDS, 1200, 3, "clear"),
            "more": Policy(3000, KEEP, 600, 2, "most")}


def shares(spans, start, count):
    """How much of every second from ``start`` lies in ``spans``."""
    import numpy as np
    out = np.zeros(count, "float32")
    for a, b in spans:
        for second in range(max(0, (a - start) // 1000), min(count, (b - start + 999) // 1000)):
            low = start + second * 1000
            out[second] += max(0, min(b, low + 1000) - max(a, low)) / 1000
    return np.minimum(out, 1)


def cuts_for(start, end, shape, seconds, keep=(), *, edge_ms=1200):
    """The pieces that go when ``start``–``end`` is cut in this shape; what must stay is left with room around it."""
    from .ai_rough_cut import _subtract_intervals
    length = end - start
    side = {WHOLE: BREATH_MS, ENDS: edge_ms, MIDDLE: max(edge_ms, length // 5), KEEP: round(seconds * 500)}[shape]
    side = max(BREATH_MS, side)
    if length - 2 * side < SMALLEST_MS:
        return []
    keep = merge_ranges((a - MARGIN_MS, b + MARGIN_MS) for a, b in keep)
    return [[int(a), int(b)] for a, b in _subtract_intervals([(start + side, end - side)], keep) if b - a >= SMALLEST_MS]


def clear_of(cuts, guards):
    """``cuts`` without what the project protects: markers, highlights, a selection, locked lines. The plan never
    cuts into those, so a row must not promise it; they bring their own room along."""
    from .ai_rough_cut import _subtract_intervals
    cuts = [tuple(c) for c in cuts]
    guards = [(a, b) for a, b in guards if cuts and a < cuts[-1][1] and b > cuts[0][0]]
    return [[int(a), int(b)] for a, b in _subtract_intervals(cuts, guards) if b - a >= SMALLEST_MS]


def judge(start, end, rows, swells, *, voices=None, deaf=False, near_db=None, stem=None, works=None, host=False,
          before="", after="", level="even", partial=False, edge=False, padding_ms=200, talk=None):
    """One stretch. ``rows``/``swells``: ``cut_sound.read``; ``voices``: the voice check's spans, None without one;
    ``deaf``: it hears nobody in the lines nearby either; ``stem``: how much of each second the separated voice sounds,
    None when it could not be read; ``works``: whether it sounds in the lines nearby, None when nobody could tell;
    ``near_db``: how loud those lines are; ``edge``: the very start or end of the film."""
    import numpy as np
    from .rough_cut_timeline import REACTION
    policy, length, count = POLICIES[level], end - start, len(rows)
    if deaf and not voices:
        voices = None               # what hears nobody where somebody talks says nothing about here
    ear = voices is not None and not deaf       # a word it did hear all the same is kept, and that is all it is good for
    track = ("" if stem is None and works is None else UNREAD if stem is None else
             HEARD_THERE if float(np.mean(stem)) >= .15 else UNREAD if works is None else QUIET if works else NO_VOICE)
    if not count:
        return None
    talk = cut_sound.talk_of(rows) if talk is None else np.asarray(talk, "float32")
    level_db = rows[:, 0]
    heard = level_db > cut_sound.SILENT_DB
    raw = talk = np.where(heard, talk, 0)
    if count >= 3:              # one odd second is not a sentence: the middle one of three
        pad = np.pad(talk, 1, mode="edge")
        talk = np.median(np.stack((pad[:-2], pad[1:-1], pad[2:])), axis=0)
    vad = shares(voices, start, count) if voices is not None else np.zeros(count, "float32")
    # Unless the voice check hears that second too: then somebody called something out. With no voice check nobody
    # can tell; the second is left standing, and says nothing about the rest.
    called_out = (vad >= .3) & (raw > talk)
    talk = np.where(called_out, raw, talk)
    alone = (raw >= .5) & (talk < .5) & (not ear)
    # The weighing. A tune sung by somebody has the voice check against everything else and stays below a half.
    voice = .62 * talk + .33 * vad if ear else .9 * talk
    if stem is not None:
        told = .35 * voice + .65 * np.asarray(stem[:count], "float32")
        # Nothing in it takes away from what the others hear only where it is known to work.
        voice = np.maximum(voice, told) if track in (NO_VOICE, UNREAD) else told
    if near_db is not None:
        voice = voice + np.where(level_db >= near_db - 4, .08, np.where(level_db <= near_db - 9, -.12, 0))
    voice = np.where(heard, voice, 0)
    said = voice >= .5
    # The voice check on its own, against a sound that is nothing like talk, is a disagreement and not a doubt.
    doubt = (voice >= .38) & ~said & ((talk >= .25) | (np.asarray(stem[:count]) >= .5 if stem is not None else False))
    share, vad_share = float(said.mean()), float(vad.mean())
    # A swell that lasts, is much louder than the rest or has something of a voice: a laugh until heard otherwise.
    # Only a regular row of them is a drum.
    steps = np.diff([a for a, _b, _times in swells])
    drum = len(steps) >= 4 and float(np.std(steps)) < .2 * float(np.mean(steps))
    reactions = [] if drum else [(a, b) for a, b, times in swells if times >= 6 or b - a >= 200
                                 or talk[min(count - 1, max(0, (a - start) // 1000))] >= .3]
    if host or share >= .5 or (share >= .3 and count >= 4 and vad_share >= .6 and float(talk.mean()) >= .45):
        return dict(start_ms=start, end_ms=end, kind="", talk=True, vad=round(vad_share, 2), why="像是有人在说话，没有识别出来")
    tune = heard & (rows[:, 4] >= .80) & (rows[:, 5] >= .5) & (talk < .5)
    tuneful = float(tune.mean()) >= .55 and float(heard.mean()) >= .7
    waits = bool(WAITING.search(before[-24:] if before else "") or WAITING.search((after or "")[:16]))
    # "agreed": the voice check hears nobody either. The rest hangs on how much the others are sure of.
    against = voices is not None and vad_share > .2
    spoken = []
    for a in (start + np.flatnonzero(said | alone) * 1000).tolist():
        exact = [(max(a, x), min(a + 1000, y)) for x, y in voices or () if x < a + 1000 and y > a]
        spoken += exact if called_out[(a - start) // 1000] else [(a, a + 1000)]
    if stem is not None:                            # a chuckle, a word under the breath: too short to weigh, still there
        spoken += [(a, a + 1000) for a in (start + np.flatnonzero(np.asarray(stem[:count]) >= .3) * 1000).tolist()]
    if voices and not against:                      # a short voice, over a tune as well: cut around it
        spoken += voices
    called = any(a > start + 1000 and b < end - 1000 for a, b in merge_ranges(spoken))     # not the end of a line
    keep = spoken + reactions
    if REACTION.search(before or ""):
        keep.append((start, start + 1500))          # the beat after a laugh belongs to it
    apart = (near_db is not None and float(np.median(level_db)) <= near_db - 6) + (     # not from the sound's own shape
        track == QUIET)
    others = (float(talk.mean()) < .3) + tuneful + apart
    unclear = bool(reactions) or share > .12 or float(doubt.mean()) > .3 or length > LONGEST_MS
    kind = ASK if unclear else MUSIC if tuneful else WAIT if waits else EMPTY
    quiet = float(heard.mean()) < .2
    if kind == ASK and not policy.asks or length < policy.shortest_ms:
        # The fewest cuts do not list what nobody is sure of; the pause it falls back to must not be ticked for that.
        return dict(start_ms=start, end_ms=end, kind="", talk=False, why="", doubtful=kind == ASK)
    agree = others >= (1 if voices is not None else 2)          # with no voice check the others need company
    # What speaks against cutting it, by name: ``cut_safety`` alone says who may tick it then.
    doubts = ["reaction"] * bool(reactions) + ["long"] * (length > LONGEST_MS) + ["voice"] * (
        kind == ASK and not reactions and length <= LONGEST_MS)
    if against:
        # A voice heard here is never cut unasked, however faint. How loud it is proves nothing: a character in the
        # game is quieter than the streamer too. Only a separated voice that works and is quiet here says it was a song.
        doubts.append("sung" if tuneful and track == QUIET else "conflict")
    elif not (quiet or agree):
        doubts.append("thin")
    mute = near_db is not None and near_db < cut_sound.SILENT_DB        # the lines are as silent: this was not heard
    doubts += ["deaf"] * bool(deaf and not quiet) + ["mute"] * mute
    doubts += ["one_track"] * bool(partial) + ["edge"] * bool(edge)
    # With no voice check only silence can speak for itself to the fewest cuts.
    if policy.ticks == "agreed" and not doubts and not (float(talk.max()) < .5 and (
            quiet and not alone[1:-1].any() if voices is None else vad_share <= .05)):
        doubts.append("cautious")
    # Silence is cut like any pause; a tune or a room gets room to breathe out and in.
    shape, edge_ms = (ENDS, padding_ms) if quiet else (policy.shape, policy.edge_ms)
    cuts = cuts_for(start, end, shape, policy.keep_s, keep, edge_ms=edge_ms)
    if not cuts and kind == MUSIC and voices and not against:
        # Nothing is left around the voices heard in the tune: still worth showing, for a person to decide.
        cuts, called = cuts_for(start, end, shape, policy.keep_s, reactions, edge_ms=edge_ms), False
        against = True
        doubts.append("conflict")
    if not cuts:
        # Somebody in there as well: the pause it falls back to would take that along.
        inside = bool((said | alone).any()) or stem is not None and bool((np.asarray(stem[:count]) >= .3).any())
        return dict(start_ms=start, end_ms=end, kind="", talk=False, why="", doubtful=kind == ASK or against or inside)
    why = ("可能有笑声或惊叫" if reactions else "空了三分钟以上" if length > LONGEST_MS else
           "可能有人在说话" if unclear else "字幕那里也没有声音，可能没听到这条音轨" if mute else
           "人声检测在前后的话里也没听到人，要听一下" if "deaf" in doubts else "只听了一条音轨" if partial else
           "在片头或片尾" if edge else
           "像歌声，但人声轨前后也是空的，要听一下" if against and tuneful and track == NO_VOICE else
           "像歌声，但这里没有读到人声轨，要听一下" if against and tuneful and track == UNREAD else
           "更像配乐里的歌声" if against and tuneful else "听不准有没有人" if against or "thin" in doubts else
           "中间有一声像在说话，那里不剪" if called else
           # Still ticked, as without a separated voice: everything else heard nobody. Whoever reads the row is told.
           "没听到人，人声轨是空的" if track == NO_VOICE and not quiet else
           "没听到人，没读到人声轨" if track == UNREAD and not quiet else
           "只有配乐，没人说话" if tuneful else "前后的话像在等" if waits else
           "几乎没有声音" if quiet else "只有环境声，没人说话")
    sure = max(0., 1 - float(voice.mean()) - .25 * against - .2 * bool(reactions))
    ticked = not doubts or policy.ticks == "most" and doubts == ["sung"]
    return dict(start_ms=start, end_ms=end, kind=kind, talk=False, ticked=ticked, doubts=doubts, why=why, cuts=cuts,
                shape=shape, seconds=policy.keep_s, edge_ms=edge_ms, sure=round(sure, 2),
                keep=[[int(a), int(b)] for a, b in merge_ranges(keep)], vad=round(vad_share, 2), stem=track,
                sound="近静音" if quiet else "疑似背景音乐" if tuneful else "环境声")


# ------------------------------------------------------------------ the whole programme
NEAR_MS = 20_000                # lines this close to a stretch show whether the separated voice works there


def hears(voices, lines):
    """Whether the voice check hears anybody in ``lines``. Without lines: whether it hears anybody at all."""
    if not lines:
        return bool(voices)
    low, high = lines[0][0], max(b for _a, b, _t in lines)
    voices = [(x, y) for x, y in voices if x < high and y > low]
    heard = sum(max(0, min(b, y) - max(a, x)) for a, b, _t in lines for x, y in voices)
    return heard >= .2 * sum(b - a for a, b, _t in lines)


def find(cues, voices, duration, wav, coverage, *, level="even", minimum_ms=0, padding_ms=200, partial=False,
         host_evidence=(), stem=None, picture=None, check=lambda: None, say=lambda share: None, cache=None):
    """Every stretch without a caption that is long enough. Work grows with the silence, not with the film."""
    import numpy as np
    from .ai_rough_cut import _subtract_intervals
    lines = sorted((int(c.start_ms), min(duration, int(c.end_ms)), str(c.text)) for c in cues if c.end_ms > c.start_ms)
    gaps = _subtract_intervals([(0, duration)], merge_ranges((a, b) for a, b, _t in lines))
    shown = merge_ranges(coverage)
    policy, found, cache = POLICIES[level], [], {} if cache is None else cache
    gaps = [(a, b) for a, b in gaps if b - a >= max(minimum_ms, policy.shortest_ms)
            and any(x <= a + 50 and b - 50 <= y for x, y in shown)]          # with a picture all the way
    starts, ends = [a for a, _b, _t in lines], sorted((b, t) for _a, b, t in lines)
    hosts = [(a, b) for a, b, label in host_evidence if label == HOST]
    loud = {}
    from bisect import bisect_left, bisect_right
    with wave.open(str(wav), "rb") as stream:
        def line_db(index):
            """How loud the spoken part of a caption is, measured once."""
            if index not in loud:
                a, b, _t = lines[index]
                stream.setpos(min(stream.getnframes(), a * 16))
                x = np.frombuffer(stream.readframes(max(0, min(b - a, 6000)) * 16), dtype="<i2").astype("float32") / 32768
                x = x[:len(x) // 640 * 640].reshape(-1, 640)
                loud[index] = 10 * np.log10(np.percentile(np.mean(x ** 2, axis=1), 75) + 1e-9) if len(x) else -90.
            return loud[index]

        beside = {}
        def sounds_in(some, check):
            """Whether the separated voice sounds in these lines; None when nobody could tell."""
            if not some:
                return None
            low = some[0][0]
            high = max(low + 1000, max(y for _x, y, _t in some))
            if (low, high) not in beside:
                levels = stem(low, high, check)
                said = None if levels is None else shares(merge_ranges((x, y) for x, y, _t in some), low, len(levels))
                beside[low, high] = None if said is None or not said.sum() else bool(
                    np.minimum(levels, said).sum() >= .3 * said.sum())
            return beside[low, high]

        for number, (a, b) in enumerate(gaps):
            check()
            say(number / len(gaps))
            if (a, b) not in cache:
                cache[a, b] = cut_sound.read(stream, a, b, check)
            rows, swells = cache[a, b]
            at = bisect_left(starts, b)
            near = [line_db(i) for i in range(max(0, at - 6), min(len(lines), at + 6))]
            inside = None if voices is None else [(max(a, x), min(b, y)) for x, y in voices if x < b and y > a]
            past = bisect_right(ends, (a, "\U0010ffff"))
            around = lines[max(0, at - 6):at + 6]
            deaf = voices is not None and not hears(voices, around)
            level_here, works = stem(a, b, check) if stem else None, None if stem is None else False
            if level_here is not None and np.mean(level_here) < .15:        # quiet here: does it sound anywhere near?
                told = [sounds_in([x for x in lines[max(0, at - 3):at] if x[1] >= a - NEAR_MS], check),
                        sounds_in([x for x in lines[at:at + 3] if x[0] <= b + NEAR_MS], check)]
                works = None if told == [None, None] else any(told) and False not in told
            result = judge(a, b, rows, swells, voices=inside, near_db=float(np.median(near)) if near else None,
                           stem=level_here, works=works, deaf=deaf, host=any(x < b and y > a for x, y in hosts),
                           before=ends[past - 1][1] if past else "", after=lines[at][2] if at < len(lines) else "",
                           level=level, partial=partial, edge=a <= 0 or b >= duration, padding_ms=padding_ms)
            if result:
                found.append(result)
    if picture:
        for item in sorted((s for s in found if s.get("ticked")), key=lambda s: s["start_ms"] - s["end_ms"]):
            check()
            seen = picture(item["cuts"][0][0], item["cuts"][-1][1], check)
            if seen or seen is None:        # not looked at is not the same as nothing happens
                item.update(ticked=False, why="画面变化很大" if seen else "画面没看过，先不勾", picture=seen,
                            doubts=[*item["doubts"], "picture" if seen else "unseen"])
    say(1)
    return found


def lift(pauses):
    """The same evidence with what was settled here taken out, so no single cue overrules it further on.

    What sounds like talk the voice check missed goes in as the streamer's own."""
    from .ai_rough_cut import _subtract_intervals
    stretches = [s for s in pauses.get("stretches", ()) if s["kind"]]
    missed = [s for s in pauses.get("stretches", ()) if s["talk"] and s["vad"] < .5]
    unsure = [s for s in pauses.get("stretches", ()) if not s["kind"] and s.get("doubtful")]
    if not stretches and not missed and not unsure:
        return pauses
    spans = merge_ranges((s["start_ms"], s["end_ms"]) for s in stretches)

    def outside(a, b):
        return not any(a < y and b > x for x, y in spans)

    return dict(pauses, candidates=[c for c in pauses["candidates"] if outside(c["start_ms"], c["end_ms"])],
                voices=_subtract_intervals([tuple(v) for v in pauses.get("voices", ())], spans),
                host_evidence=[*(row for row in pauses.get("host_evidence", ()) if outside(row[0], row[1])),
                               *((s["start_ms"], s["end_ms"], HOST) for s in missed),
                               *((s["start_ms"], s["end_ms"], "混音待复核") for s in unsure),
                               *((s["start_ms"], s["end_ms"], HEARD) for s in stretches)])


def leave_whole(pauses, guards, *, passages=False):
    """Hand back the stretches that cannot be one row, before anything is asked: the pauses inside are listed then.

    ``guards``: what the project protects. Nothing long enough may be left between two markers. With ``passages`` the
    AI answers for whole passages, and a passage takes its silence along whole: not past a marker."""
    if not pauses:
        return pauses
    guards = merge_ranges(guards)
    return dict(pauses, stretches=[
        # What was not ticked, for whatever reason, does not come back as pauses that are.
        dict(s, kind="", doubtful=s.get("doubtful") or s["kind"] == ASK or not s.get("ticked")) if s["kind"] and (
            not clear_of(s["cuts"], guards) or passages and any(a < s["end_ms"] and b > s["start_ms"] for a, b in guards))
        else s for s in pauses.get("stretches", ())])


HEARD = "本地听过"               # evidence: settled here, nothing to ask the AI about


# ------------------------------------------------------------------ what else the project knows
def time_to_look(project):
    """Seconds for the picture, and as many for the separated voice: 20 up to an hour of film, 20 more for each hour."""
    ends = [c.timeline_out_ms for track in (*project.video_tracks, *project.audio_tracks) for c in track.clips]
    return max(20., 20 * max(ends, default=0) / 3_600_000)


def _place(clip, path):
    return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, float(clip.playback_rate or 1), path


def _in_file(place, a, b):
    """``a``–``b`` of the timeline in the clip's file, in seconds: (start, length). A sped-up clip takes more of it."""
    begin, _end, source_in, rate, _path = place
    return (source_in + (a - begin) * rate) / 1000, (b - a) * rate / 1000


def separated_voice(project, ffmpeg, *, budget_s=None):
    """A reader of the separated voice lying on the timeline, None when there is none."""
    from ..system.processes import run_hidden_subprocess
    paths = {a.asset_id: a.canonical_source for a in project.media_pool
             if (getattr(a, "audio_metadata", None) or {}).get("stem_role") == "vocal"}
    clips = [_place(c, paths[c.asset_id]) for track in project.audio_tracks for c in track.clips if c.asset_id in paths]
    if not clips:
        return None
    budget_s = time_to_look(project) if budget_s is None else budget_s
    spent = [0.]

    def levels(a, b, check):
        """How much of every second it sounds. Two of them over the same stretch: whichever does."""
        import numpy as np
        here = [c for c in clips if c[0] <= a and b <= c[1]]
        told = [one(clip, a, b, check) for clip in here]
        return np.max(told, axis=0) if told and all(x is not None for x in told) else None

    def one(clip, a, b, check):
        import numpy as np
        # What is longer is never ticked anyway, and would be read into memory whole.
        if b - a > LONGEST_MS or spent[0] >= budget_s:
            return None
        check()
        begun = time.monotonic()
        start, length = _in_file(clip, a, b)
        try:
            done = run_hidden_subprocess(
                [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                 "-i", str(clip[4]), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                purpose="studio separated voice level", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return None         # one cue less; the others still count
        finally:
            spent[0] += time.monotonic() - begun
        if done.returncode:
            return None
        x = np.frombuffer(done.stdout[:len(done.stdout) // 320 * 320], dtype="<i2").astype("float32") / 32768
        heard = np.sqrt(np.mean(x.reshape(-1, 160) ** 2, axis=1)) > .01 if len(x) else np.zeros(0, bool)
        # 20 ms of the file each; a second of the timeline holds 50 of them, or ``rate`` times as many.
        edges = np.round(np.arange((b - a) // 1000 + 1) * 50 * clip[3]).astype(int)
        if len(heard) < max(1, edges[-1] - round(50 * clip[3])):
            return None
        total = np.r_[0, np.cumsum(heard)]
        low = np.minimum(edges[:-1], len(heard) - 1)
        high = np.clip(edges[1:], low + 1, len(heard))
        return np.minimum(1, (total[high] - total[low]) / (high - low) * 2)
    return levels


def picture_jump(project, ffmpeg, *, budget_s=None):
    """Whether the picture jumps inside a stretch: True, False, or None where nobody could look (no time left,
    a file that does not open)."""
    from ..media.animated_gif import is_frame_image
    from ..system.processes import run_hidden_subprocess
    films = {a.asset_id: a.canonical_source for a in project.media_pool if a.canonical_source
             and not (getattr(a, "video_metadata", None) or {}).get("generator") and not is_frame_image(a.canonical_source)}
    clips = [_place(c, films[c.asset_id]) for track in project.video_tracks if track.enabled
             for c in track.clips if c.enabled and c.asset_id in films]
    budget_s = time_to_look(project) if budget_s is None else budget_s
    spent = [0.]

    def look(clip, a, b, check):
        import numpy as np
        start, length = _in_file(clip, a, b)
        # Some sixty pictures over all of it, however long it is. Key frames alone, with the one before the start:
        # a jump ahead of the first one inside is seen that way. Where none is inside, nearly every frame.
        for left_out, since in (("nokey", -60), ("bidir", 0)):
            if spent[0] >= budget_s:
                return None
            check()
            begun = time.monotonic()
            try:
                done = run_hidden_subprocess(
                    [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-skip_frame", left_out,
                     # counted from the first picture kept, which may lie well before the start
                     "-noaccurate_seek", "-ss", f"{start:.3f}", "-t", f"{length + (30 if since else 10):.3f}", "-i", str(clip[4]), "-an", "-sn", "-vf",
                     f"select='between(t,{since},{length:.3f})*(isnan(prev_selected_t)+gte(t-prev_selected_t,{length / 60:.4f}))',"
                     "scale=32:18,format=gray",
                     "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                    purpose="studio picture change", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6)
                if done.returncode:
                    return None
                frames = np.frombuffer(done.stdout[:len(done.stdout) // 576 * 576], dtype="u1").reshape(-1, 576).astype("float32")
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                return None
            finally:
                spent[0] += time.monotonic() - begun
            if len(frames) > 1:
                return bool(np.abs(np.diff(frames, axis=0)).mean(axis=1).max() > 46)
        return None

    def jumps(a, b, check):
        """Every clip in ``a``–``b``, each at its own place in its file: after an earlier cut there are several."""
        unseen = False
        for clip in clips:
            low, high = max(a, clip[0]), min(b, clip[1])
            if high - low > 250:            # less than that shows nobody anything
                seen = look(clip, low, high, check)
                if seen:
                    return True
                unseen = unseen or seen is None
        return None if unseen else False
    return jumps


# ------------------------------------------------------------------ the same introduction twice
def repeats(cues, *, apart_ms=20_000, letters=14):
    """Captions said almost word for word before: {caption id: when it was said first}.

    ``cues``: (start, end, id, text, …) in order. Two lines in a row or one long one: a short line that comes
    again is a habit."""
    from difflib import SequenceMatcher
    from .rough_cut_timeline import REACTION
    plain = [re.sub(r"[\W_]+", "", cue[3]).casefold() for cue in cues]
    index, first = {}, {}
    for i, text in enumerate(plain):
        if len(text) < 5 or REACTION.search(cues[i][3]):
            continue
        grams = {text[k:k + 4] for k in range(len(text) - 3)}
        votes = {}
        for gram in grams:
            for j in index.get(gram, ())[-24:]:
                votes[j] = votes.get(j, 0) + 1
        for j in sorted(votes, key=lambda j: (-votes[j], j))[:3]:
            if cues[i][0] - cues[j][1] >= apart_ms and SequenceMatcher(None, plain[j], text, autojunk=False).ratio() >= .82:
                first[i] = j
                break
        for gram in grams:
            index.setdefault(gram, []).append(i)
    found, run = {}, []

    def close():
        if sum(len(plain[i]) for i in run) >= letters:
            found.update((str(cues[i][2]), int(cues[first[i]][0])) for i in run)
    for i in sorted(first):
        if run and (i - run[-1] > 1 or not 1 <= first[i] - first[run[-1]] <= 2):
            close()
            run = []
        run.append(i)
    close()
    return found
