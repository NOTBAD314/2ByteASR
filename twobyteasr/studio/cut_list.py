"""One list of everything that could go: pauses, retakes, fillers, other voices (2026-12-22).

What to look for (``Wanted``), one search over sound and captions, and the project's own rough-cut marks and
intervals read back as rows. Nothing new is stored in a project: ``rough_cut_marks`` holds the sentences,
``rough_cut_intervals`` the stretches without words, ``rough_cut_reasons_off`` the kinds held back for now.

No Qt here.
"""
from __future__ import annotations

import copy
import hashlib
import re
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping

from . import cut_safety as safety
from . import cut_stretches as stretch
from . import rough_cut_timeline as timeline
from .ai_rough_cut import (
    HIGHLIGHT_PAD_MS, REASON_BACKGROUND, REASON_DEAD_AIR, REASON_FILLER, REASON_MANUAL, REASON_NON_HIGHLIGHT,
    REASON_RETAKE, REASON_SILENCE, ROUGH_CUT_REASONS_OFF_KEY, RoughCutAnalysisResult, _lookup_mark, _write_marks,
    analyze_cues_with_ai, get_rough_cut_marks, normalize_reason,
)
from .rough_cut_decisions import FAILURES
from .rough_cut_timeline import INTERVALS

PAUSE, REDO, FILLER, IDLE, VOICE, DULL, HAND = "pause", "redo", "filler", "idle", "voice", "dull", "hand"
MUSIC, EMPTY, WAIT, REPEAT, ASK = stretch.MUSIC, stretch.EMPTY, stretch.WAIT, stretch.REPEAT, stretch.ASK
STRETCHES = frozenset({MUSIC, EMPTY, WAIT, ASK})        # the long ones without a caption: found with the pauses
BLANK = "blank"                                         # everything between the captions, asked for in one press
KINDS = (BLANK, MUSIC, EMPTY, WAIT, PAUSE, REPEAT, REDO, FILLER, IDLE, VOICE, DULL, HAND, ASK)
REASON_OF = {PAUSE: REASON_SILENCE, REDO: REASON_RETAKE, FILLER: REASON_FILLER, IDLE: REASON_DEAD_AIR,
             VOICE: REASON_BACKGROUND, DULL: REASON_NON_HIGHLIGHT, HAND: REASON_MANUAL}
KIND_OF = {reason: kind for kind, reason in REASON_OF.items()}
# The project's marks know the reasons above only; what a whole kind held back is noted under these names.
REASON_OF |= {MUSIC: "纯音乐", EMPTY: "无人声", WAIT: "等待操作", ASK: "需要确认", REPEAT: REASON_RETAKE, BLANK: "没有字幕"}
HELD_AS = REASON_OF | {REPEAT: "前面说过"}               # a mark calls it a retake; held back it is a kind of its own
# The AI is asked to begin its reason with one of the labels; these catch it when it does not.
SPOKEN = ((REDO, re.compile("重新说|又说了?一遍|再说一遍|说错|改口")), (FILLER, re.compile("语气词|口头禅|没有实义")))
FIRST_CHOICE = frozenset({PAUSE, REDO, FILLER})
MODES = ("smart", "silence", "live", "host", "compress", "gaps")
GAP_KEYS = ("id", "start_ms", "end_ms", "decision", "reason", "status", "protected", "audio_type")
VOICE_MODES = {"smart", "live", "host", "compress"}      # these need the local voice check


@dataclass(frozen=True)
class Level:
    minimum_s: float
    padding_s: float
    tightness: str
    takes_unsure: bool = False


LEVELS = {"less": Level(1.8, .3, "light"), "even": Level(1.0, .2, "tight"), "more": Level(.7, .15, "tight", True)}


@dataclass(frozen=True)
class Wanted:
    """What to look for. ``kinds`` holds what the page ticks: idle talk comes with the fillers."""

    kinds: frozenset = FIRST_CHOICE
    level: str = "even"
    minimum_s: float = 1.0
    padding_s: float = .2
    mode: str = "smart"
    track_id: str = ""
    speaker_id: str = ""            # "" = the game's own voices
    extra: Mapping[str, Any] = field(default_factory=dict)      # further options of the AI pass

    @property
    def shown(self) -> frozenset:
        more = {IDLE} if self.kinds & {FILLER, DULL} else set()
        if PAUSE in self.kinds:
            more |= STRETCHES | ({VOICE} if self.mode in ("live", "host") else set())      # these two look for voices
        if REDO in self.kinds:
            more.add(REPEAT)
        return self.kinds | more

    def tightness(self, has_highlights: bool) -> str:
        """With no highlight marked yet, the AI has to pick the good parts itself."""
        return "highlights" if DULL in self.kinds and not has_highlights else LEVELS[self.level].tightness

    def needs_ai(self, has_highlights: bool) -> bool:
        return bool(self.kinds & {REDO, FILLER}) or (DULL in self.kinds and not has_highlights)


@dataclass
class Found:
    result: RoughCutAnalysisResult
    notes: list = field(default_factory=list)       # "no_voice_check", "no_key", "ai_failed", "no_sound"
    why: str = ""


# ------------------------------------------------------------------ looking
def has_highlights(project) -> bool:
    from ..timeline.studio_edit_sequence import sequence_of
    return bool(timeline.mapped_highlights(sequence_of(project))) if project is not None else False


def _held(state) -> set:
    """What a whole kind kept back: ids of sentences and of pauses."""
    return {key for ids in (state.get(ROUGH_CUT_REASONS_OFF_KEY) or {}).values() for key in ids}


def capture(project, wanted: Wanted, caches=()):
    """What the search reads. A kind held back is free again; a sentence kept by hand is not touched."""
    held = _held(project.studio_state)
    marks = {cid: mark for cid, mark in get_rough_cut_marks(project).items() if cid not in held}
    pad = HIGHLIGHT_PAD_MS if DULL in wanted.kinds and has_highlights(project) else 0
    return timeline.capture(project, highlight_pad=pad, caches=caches, marks=marks)


def voice_check_ready() -> bool:
    """Whether the local voice detection can run (the same three files ``analyze_speech_pauses`` asks for)."""
    from ..runtime_paths import resolve_model_dir
    from ..system.runtime_registry import resolve_runtime_python
    return (resolve_model_dir("FireRedVAD") / "VAD/model.pth.tar").is_file() and bool(
        resolve_runtime_python("main", register=False))


def search(snapshot, project, wanted: Wanted, work, *, background_ids=(), settings=None, has_key=True,
           request=None, say: Callable[[str, float], None] = lambda *_: None, retry=None,
           listen=None, ask=analyze_cues_with_ai, sound_options=None) -> Found:
    """Everything asked for in one pass: the sound first, then the captions. Runs off the GUI thread.

    ``snapshot`` is ``capture``; ``project`` a detached copy for the sound.
    """
    def stopped():
        return request is not None and request.is_cancelled

    marked = any("高光" in kind for _a, _b, kind in snapshot.evidence)
    needs_ai = bool(retry) or wanted.needs_ai(marked)
    asks = needs_ai and has_key
    found = Found(None)
    pauses = _pauses_of(retry) if retry else None
    if not retry and wanted.kinds & {PAUSE, VOICE}:
        pauses = _listen(project, wanted, work, request, lambda share: say("sound", share * (.55 if asks else 1)),
                         found, listen, sound_options or {})
        pauses = stretch.leave_whole(pauses, [(a, b) for a, b, k in snapshot.evidence if k in timeline.PROTECTED],
                                     passages=asks and bool(wanted.extra.get("paragraph_mode")))
    if stopped():
        return found
    if needs_ai and not has_key:
        found.notes.append("no_key")
    result = None
    if asks:
        start = 0 if retry or pauses is None else .55
        result = ask(snapshot, runtime_settings=settings, pause_analysis=None if retry or not pauses else stretch.lift(pauses),
                     highlights_only=DULL in wanted.kinds and marked, background_ids=background_ids,
                     background_enabled=VOICE in wanted.shown, retry_intervals=retry, tightness=wanted.tightness(marked),
                     cancel_check=stopped, progress=lambda _stage, share: say("words", start + (1 - start) * share / 100),
                     **wanted.extra)
        if stopped():
            return found
        if not result.ok:
            found.notes.append("ai_failed")
            found.why = result.message
        if retry and not result.intervals:
            found.result = result
            return found
    if result is None or not result.intervals:
        result = _without_ai(snapshot, wanted, background_ids, marked, stretch.lift(pauses) if pauses else pauses)
    result = settle(result, wanted, pauses, stretch.repeats(snapshot.cues) if REPEAT in wanted.shown else {})
    # An answer that never came leaves the pauses found here: these are still good.
    here = not retry and bool(result.suggestions or result.intervals["gaps"])
    found.result = replace(result, ok=result.ok or here)
    return found


SOUND_STEPS = (("解码", (0, .3)), ("人声活动检测", (.3, .85)), ("没有字幕的长段", (.85, 1)), ("低音量", (.3, .85)))


def _listen(project, wanted, work, request, say, found, listen, options):
    if listen is None:
        from .studio_speech_cut import analyze_speech_pauses as listen
    mode = wanted.mode
    if mode in VOICE_MODES and not voice_check_ready():
        mode = "silence"
        found.notes.append("no_voice_check")
    say(0)

    def heard(stage, done, total):
        low, high = next((part for name, part in SOUND_STEPS if name in stage), (0, 0))
        if high:
            say(low + (high - low) * min(1, done / total) if total else low)
    try:
        pauses = listen(project, work, mode=mode, minimum_s=wanted.minimum_s, padding_s=wanted.padding_s,
                        audio_track_id=wanted.track_id, request=request,
                        progress=heard,
                        **({"stretches": wanted.level} if PAUSE in wanted.kinds else {}), **options)
    except ValueError as exc:           # no audible track in range: the captions can still be searched
        found.notes.append("no_sound")
        found.why = " ".join(str(exc).split())
        return None
    if wanted.mode == "silence":        # asked for by volume alone: what can be heard is shown, never ticked
        for item in (pauses or {}).get("stretches", ()):
            if item["kind"] and item["sound"] != "近静音":
                item.update(doubts=[*item.get("doubts", ()), "volume_only"], **(
                    dict(ticked=False, why="有声音，只看音量时不自动勾") if item.get("ticked") else {}))
    return pauses


def _without_ai(snapshot, wanted, background_ids, marked, pauses):
    """The same rules for protected places, with nothing asked of anybody."""
    rows = timeline.candidates(snapshot, pauses)
    votes = {row["candidate_id"]: ("keep", "", False) for row in rows}
    return timeline._coordinate(snapshot, rows, votes, wanted.tightness(marked), 0, [],
                                DULL in wanted.kinds and marked, set(background_ids), VOICE in wanted.shown,
                                {}, set(), {}, True)


# ------------------------------------------------------------------ settling one answer
def _spans(pauses):
    return sorted((int(c["start_ms"]), int(c["end_ms"]), c) for c in (pauses or {}).get("candidates", ())
                  if not c.get("readonly") and c["end_ms"] > c["start_ms"])


def _pauses_of(data):
    """The pauses of an earlier pass, for asking the AI once more without listening again."""
    return dict(candidates=[dict(start_ms=r["start_ms"], end_ms=r["end_ms"], review=r["decision"] == "review",
                                 reason=r["reason"], audio_type=r.get("audio_type", ""))
                            for r in data.get("records", ()) if not r["cue_id"] and r["decision"] != "keep"
                            and not r.get("stretch")],
                stretches=[r["stretch"] for r in data.get("records", ()) if r.get("stretch")])


def _split_at(records, spans):
    """Cut the stretches without words where a pause starts or ends; their ids name the new times."""
    edges = sorted({edge for a, b, _c in spans for edge in (a, b)})
    result = []
    for record in records:
        a, b = record["start_ms"], record["end_ms"]
        inside = () if record["cue_id"] else edges[bisect_right(edges, a):bisect_right(edges, b - 1)]
        if not inside:
            result.append(record)
            continue
        points = [a, *inside, b]
        for lo, hi in zip(points, points[1:]):
            key = hashlib.blake2s(f"{lo}:{hi}:".encode(), digest_size=8).hexdigest()
            result.append(dict(record, id=key, start_ms=lo, end_ms=hi))
    return result


def settle(result, wanted: Wanted, pauses, said_before=None) -> RoughCutAnalysisResult:
    """Leave only the kinds asked for. Pauses follow what was heard, never the AI: it does not hear.

    ``said_before``: captions said almost word for word earlier, and when."""
    records = copy.deepcopy(result.intervals["records"])
    blanks = {(r["start_ms"], r["end_ms"]) for r in records if not r["cue_id"]}
    if pauses:      # a stretch without a record of its own leaves the pauses in it where they were
        pauses = dict(pauses, stretches=[s for s in pauses.get("stretches", ()) if not s["kind"]
                                         or (s["start_ms"], s["end_ms"]) in blanks])
    long_ones = {(s["start_ms"], s["end_ms"]): s for s in (pauses or {}).get("stretches", ()) if s["kind"]}
    guards = result.intervals.get("guards", ())
    said_before = said_before or {}
    spans = _spans(stretch.lift(pauses) if pauses else pauses)
    if "paragraphs" not in result.intervals:        # those are counted by their place in the list
        records = _split_at(records, spans)
    shown, light = wanted.shown, LEVELS[wanted.level].tightness == "light"
    starts = [a for a, _b, _c in spans]
    gaps, review_cues = [], {}
    lines = [r for r in records if r["cue_id"]]
    beside = {r["id"]: (before, after) for before, r, after in zip([None, *lines], lines, [*lines[1:], None])}
    for record in records:
        long_one = None if record["cue_id"] else long_ones.get((record["start_ms"], record["end_ms"]))
        # Heard here, so no answer about the lines around it changes it; a passage that may go takes it along,
        # but never a laugh or a voice in it without saying so: that keeps its own row.
        if long_one and long_one["kind"] in shown and not record["protected"] and not (
                record.get("paragraph") and record["decision"] != "keep" and long_one["kind"] != ASK):
            pieces = stretch.clear_of(long_one["cuts"], guards)
            if pieces:
                _take_stretch(record, dict(long_one, cuts=pieces), gaps)
                continue
        if record["status"] in FAILURES and (record["cue_id"] or "paragraphs" in result.intervals):
            # A missing decision is not an acoustic pause. Keep the ID and
            # error for selective retry, including a whole unanswered block.
            continue
        if record["cue_id"]:
            if record["decision"] != "keep" and kind_of(record) not in shown:
                record.update(decision="keep", status="keep")
            if (record["cue_id"] in said_before and record["decision"] == "keep" and not record["protected"]
                    and not record.get("reaction") and not record.get("paragraph")):
                # Said again on purpose or by habit: only a person can tell, so it waits for one.
                record.update(decision="review", status="review", said_before=said_before[record["cue_id"]],
                              reason="前面说过几乎一样的话")
            elif record["decision"] == "remove" and record.get("paragraph"):
                record.update(decision="review", status="review")       # a whole passage waits for a yes
            elif (record["decision"] == "remove" and kind_of(record) == REDO
                  and safety.said_for_effect(record, *beside[record["id"]])):
                record.update(decision="review", status="review", reason="和上一句几乎一样，可能是在强调")
            if record["decision"] == "review":
                review_cues[record["cue_id"]] = record["reason"]
            continue
        index = bisect_right(starts, record["start_ms"]) - 1
        heard = spans[index][2] if index >= 0 and record["end_ms"] <= spans[index][1] else None
        if record.get("paragraph") and record["decision"] != "keep" and heard is None and not (
                long_one and long_one["kind"] == ASK):
            # The silence inside a passage that may go belongs to it.
            record["source"] = "protected" if record["protected"] else "paragraph"
            choice = "review" if kind_of(record) in shown and not record["protected"] else "keep"
            record.update(decision=choice, status="protected" if record["protected"] else choice)
            if choice != "keep":
                gaps.append({key: record[key] for key in GAP_KEYS})
            continue
        voice = record["speech"] == "人声" or bool(heard and heard.get("has_voice"))
        wanted_here = (VOICE in shown and (voice or record["source"] == "background")) or (
            PAUSE in shown and heard is not None and not voice)
        if record["protected"] or not wanted_here:
            choice = "keep"
        elif (voice or heard is None or heard.get("review") or (light and heard.get("transition"))
              or record.get("paragraph") or wanted.mode=="gaps"
              or set(record.get("evidence", ())) & {"疑似配乐","混音待复核","无字幕疑似主播","疑似主播反应"}):
            choice = "review"
        else:
            choice = "remove"
        if heard is not None and choice != "keep":
            record.update(reason=heard.get("reason") or REASON_SILENCE, source="local",
                          audio_type=heard.get("audio_type") or record["audio_type"])
        record.update(decision=choice, status="protected" if record["protected"] else choice)
        if choice != "keep":
            gaps.append({key: record[key] for key in GAP_KEYS})
    suggestions = {} if "paragraphs" in result.intervals else {
        cid: reason for cid, reason in result.suggestions.items()
        if KIND_OF.get(normalize_reason(reason), IDLE) in shown}
    return replace(result, suggestions=suggestions, intervals=dict(
        result.intervals, records=records, gaps=gaps, review_cues=review_cues, count=len(records),
        review=sum(r["decision"] == "review" for r in records),
        failed=sum(r["status"] in FAILURES for r in records)))


def _take_stretch(record, found, gaps) -> None:
    """A long stretch as one row: its kind, what goes of it, and whether that is ticked."""
    choice = "review" if found["kind"] == ASK else "remove"
    record.update(decision=choice, status=choice, protected=False, source="stretch", reason=found["why"],
                  audio_type=found["sound"], stretch=copy.deepcopy(found))
    gaps.append(dict({key: record[key] for key in GAP_KEYS}, cuts=copy.deepcopy(found["cuts"]), shape=found["shape"],
                     seconds=found["seconds"], decision="remove" if found["ticked"] else "review" if choice == "review" else "keep"))


def kind_of(record) -> str:
    """A record's kind: what the AI called it, also when a rule turned it into a question."""
    if record.get("source") == safety.BETWEEN:
        return BLANK
    if record.get("stretch"):
        return record["stretch"]["kind"]
    if record.get("said_before") is not None:
        return REPEAT
    if not record["cue_id"] and record.get("source") != "paragraph":
        return VOICE if record.get("speech") == "人声" or record.get("source") == "background" else PAUSE
    said = [str(record.get("reason") or ""), str((record.get("vote") or ("", ""))[1] or "")]
    for reason in said if record["decision"] == "remove" else reversed(said):
        kind = KIND_OF.get(normalize_reason(reason, default=""))
        kind = kind or next((kind for kind, spoken in SPOKEN if spoken.search(reason)), None)
        if kind:
            return kind
    return IDLE


# ------------------------------------------------------------------ the project's marks
def take_in(project, result, wanted: Wanted, *, again=False) -> None:
    """Put one search into the project. A row kept by hand stays kept; a kind held back is free again.

    ``again``: only the sentences without an answer were asked once more, so every choice stands."""
    if not result.intervals:
        return
    state = project.studio_state
    marks = get_rough_cut_marks(project)
    previous = state.get(INTERVALS) or {}
    held = _held(state)
    state.pop(ROUGH_CUT_REASONS_OFF_KEY, None)
    automatic = set(previous.get("auto", tuple(marks)))
    previous_picks=set(previous.get("list_picks", ()))
    if not again:
        automatic.update(previous_picks)
        old_ids = set(previous.get("paragraph_picks",()))
        automatic.update(r["cue_id"] for r in previous.get("records",()) if r.get("cue_id") and r["id"] in old_ids)
    for cid in list(marks):
        if (cid in previous_picks and not again and not marks[cid]["keep"]) or (
                marks[cid]["reason"] != REASON_MANUAL and (cid in held or (cid in automatic and not marks[cid]["keep"]))):
            del marks[cid]
    data = copy.deepcopy(result.intervals)
    valid = {r["cue_id"] for r in data["records"] if r.get("cue_id") and _eligible(r)}
    # A local safety rule can downgrade an AI "remove" vote. The
    # resulting review cannot be promoted again by the intensity switch.
    recommended = {r["cue_id"] for r in data["records"] if r["decision"] == "remove"
                   and not r.get("reaction") and not r.get("paragraph")}
    suggested = {cid:why for cid,why in result.suggestions.items()
                 if cid in valid and cid in recommended and "paragraphs" not in data}
    if again and data["stamp"] == previous.get("stamp"):
        for cid in previous_picks - valid:
            if cid in marks and not marks[cid]["keep"]:
                del marks[cid]
        data["list_picks"] = sorted(valid.intersection(previous.get("list_picks", ())))
    for r in data["records"]:
        if r.get("cue_id") and (r.get("protected") or r["status"] in FAILURES):
            mark = _lookup_mark(marks, r["cue_id"])
            if mark and not mark["keep"]:
                marks[r["cue_id"]] = dict(mark,keep=True)
    data["level"] = wanted.level
    data.pop(safety.CONFIRMED, None)
    # A yes given to one row holds for the same stretch on the same evidence, also after another search.
    asked_before = dict(previous, media_stamp=previous.get("media_stamp", ""))
    yes = {r["id"]: r for r in data["records"] if _eligible(r) and previous.get("media_stamp") == data.get("media_stamp")
           and (safety.confirmed(asked_before, r) or {"how": safety.EVERY})["how"] != safety.EVERY}
    if yes:
        data[safety.CONFIRMED] = {safety.key_of(r): previous[safety.CONFIRMED][safety.key_of(r)] for r in yes.values()}
    # The search ticks only what may go by itself; a whole lot at once is the person's press.
    unlisted = {"cue:" + r["cue_id"] for r in data["records"] if r.get("cue_id") and safety.limit(r, wanted.level) != safety.AUTO}
    suggested = {cid: why for cid, why in suggested.items() if "cue:" + cid not in unlisted}
    for record in data["records"]:
        if record["cue_id"] and record["decision"] == "review" and _eligible(record) and (
                record["id"] in yes or safety.limit(record, wanted.level) == safety.SUGGEST and "paragraphs" not in data):
            suggested.setdefault(record["cue_id"], REASON_OF[kind_of(record)])
    auto = []
    for cid, reason in suggested.items():
        if _lookup_mark(marks, cid) is None:
            marks[cid] = {"keep": False, "reason": normalize_reason(reason)}
            auto.append(cid)
    _write_marks(project, marks)
    data["auto"] = auto
    if yes:
        data["list_picks"] = sorted({*data.get("list_picks", ()), *(r["cue_id"] for r in yes.values() if r["cue_id"])})
    unsure = {r["id"]: r for r in data["records"] if not r["cue_id"] and r["decision"] == "review"}
    kept = {g["id"] for g in previous.get("gaps", ()) if g.get("restored") and g["id"] not in held} if (
        previous.get("media_stamp") == data["media_stamp"]) else set()
    # A yes to a stretch was a yes to its pieces, with its ends and any laugh left out, not to all of it.
    chosen = ({g["id"] for g in previous.get("gaps", ()) if g["decision"] == "remove" and not g.get("cuts")}
              if again and data["stamp"] == previous.get("stamp") else set())
    shaped = {g["id"]: g for g in previous.get("gaps", ()) if g.get("cuts")} if (
        previous.get("media_stamp") == data["media_stamp"]) else {}
    for gap in data["gaps"]:
        rec = unsure.get(gap["id"],gap)
        if gap.get("cuts") and gap["id"] in shaped and (again or gap["id"] in yes):     # how it was cut to size stands, and its tick
            old = shaped[gap["id"]]
            left = stretch.clear_of(old["cuts"], data.get("guards", ()))        # an answer may protect more than before
            gap.update({key: old[key] for key in ("shape", "seconds", "decision")}, cuts=left or gap["cuts"])
            if old.get("restored") and gap["id"] not in held:       # kept by hand: a later search leaves it so
                gap["restored"] = True
            continue
        if "paragraphs" in data and gap["decision"]=="remove":
            gap["decision"]="review"
        if gap["id"] in kept:
            gap.update(decision="keep", restored=True)
        elif (gap["id"] in chosen or gap["id"] in yes) and _eligible(rec):
            gap["decision"] = "remove"
        elif ("paragraphs" not in data and gap["id"] in unsure and wanted.mode != "gaps" and _eligible(rec)
              and "stretch" not in rec and safety.limit(rec, wanted.level) == safety.SUGGEST):
            gap["decision"] = "remove"
    # Whatever put a tick there: one that was not allowed does not stay.
    for gap in data["gaps"]:
        if gap["decision"] == "remove" and gap["id"] in unlisted:
            gap["decision"] = "review" if gap["id"] in unsure else "keep"
    state[INTERVALS] = data


def _eligible(record):
    return (record.get("status") not in FAILURES and not record.get("protected")
            and record.get("decision") != "keep")


# ------------------------------------------------------------------ only what has a caption
BEFORE_MS, AFTER_MS = 300, 400          # left before the first word of a sentence and after the last one
WORTH_MS = 400                          # what is left between two sentences after that has to be worth a seam
# What somebody marked by hand stays as well; places a program only suggested do not.
STAYS = frozenset({"锁定字幕及其前段", "人工标记", "人工选区", "人工高光"})


def _going(snapshot, marks, data) -> set:
    """The captions of ``snapshot`` that are ticked to go; a tick that does not count is none."""
    held = safety.unsettled(data or {}, marks, _lookup_mark)[1] if marks else ()
    return {row[2] for row in snapshot.cues if row[2] not in held and not (_lookup_mark(marks, row[2]) or {"keep": True})["keep"]}


def _between(cues, duration, stays, going=frozenset()):
    """(blanks without a caption, the pieces of the film that go) when only the kept captions stay."""
    from .ai_rough_cut import _merge_intervals, _subtract_intervals
    lines = [(max(0, int(a)), min(duration, int(b)), cid) for a, b, cid in cues if b > a and a < duration]
    kept = _merge_intervals([*((max(0, a - BEFORE_MS), min(duration, b + AFTER_MS)) for a, b, cid in lines if cid not in going),
                             *((max(0, a), min(duration, b)) for a, b in stays)])
    room = []                           # sentences that are close stay joined
    for a, b in kept:
        if room and a - room[-1][1] < WORTH_MS:
            room[-1] = room[-1][0], b
        else:
            room.append((a, b))
    if room and room[0][0] < WORTH_MS:
        room[0] = 0, room[0][1]
    if room and duration - room[-1][1] < WORTH_MS:
        room[-1] = room[-1][0], duration
    whole = [(0, duration)]
    return _subtract_intervals(whole, [(a, b) for a, b, _cid in lines]), _subtract_intervals(whole, room)


def only_lines_left(snapshot, marks, previous=None) -> tuple[int, int]:
    """(how long the film would be with nothing but its captions, how many people talk in them); (0, 0) without any."""
    going = _going(snapshot, marks, previous)
    people = {row[4] for row in snapshot.cues if row[2] not in going}
    if not people:
        return 0, 0
    _blanks, goes = _between([row[:3] for row in snapshot.cues], snapshot.duration, _stays(snapshot.evidence), going)
    return snapshot.duration - sum(b - a for a, b in goes), len(people)


def _stays(evidence):
    return [(a, b) for a, b, kind in evidence if kind in STAYS]


def only_lines(snapshot, marks, previous=None) -> dict | None:
    """A list in which everything between the kept captions goes, with room to breathe around every sentence.

    User (2026-12-31): twenty minutes of the streamer's own captions left in an hour, and the search took five minutes
    out, because it proves of every blank that nobody talks there. Here the captions that are left say what stays. The
    lines an earlier search of the same film listed stay listed, ticked or not. None when there is nothing to cut."""
    from .ai_rough_cut import _subtract_intervals
    previous = previous if previous and previous.get("stamp") == snapshot.stamp else {}
    going = _going(snapshot, marks, previous)
    if not any(cid not in going for _a, _b, cid, *_ in snapshot.cues):
        return None
    stays = _stays(snapshot.evidence)
    blanks, goes = _between([row[:3] for row in snapshot.cues], snapshot.duration, stays, going)
    before = {r["cue_id"]: r for r in previous.get("records", ()) if r["cue_id"]}
    voices = [(r["start_ms"], r["end_ms"]) for r in previous.get("records", ()) if not r["cue_id"] and r["speech"] == "人声"]
    records, gaps = [], []
    for a, b, cid, text, *_ in sorted([*snapshot.cues, *((a, b, "", "") for a, b in blanks)]):
        key = hashlib.blake2s(f"{a}:{b}:{cid}".encode(), digest_size=8).hexdigest()
        if cid:
            records.append(copy.deepcopy(before.get(cid)) or dict(
                id=key, cue_id=cid, start_ms=a, end_ms=b, text=text, decision="keep", reason="", source="local", origin="local",
                audio_type="字幕", reaction=False, protected=False, status="keep", vote=["keep", "", False], speech="字幕", evidence=[]))
            continue
        cuts = [[int(x), int(y)] for x, y in _subtract_intervals([(a, b)], _subtract_intervals([(0, snapshot.duration)], goes))]
        heard = any(min(b, y) - max(a, x) >= 200 for x, y in voices)
        choice = "remove" if cuts else "keep"
        record = dict(id=key, cue_id="", start_ms=a, end_ms=b, text="", decision=choice, source=safety.BETWEEN, origin="local",
                      reason="有人声，没字幕" if heard else "前后各留一点", audio_type="", reaction=False, protected=False,
                      status=choice, vote=[choice, "", False], speech="人声" if heard else "未知", evidence=[])
        records.append(record)
        if cuts:
            gaps.append(dict({name: record[name] for name in GAP_KEYS}, cuts=cuts, shape="", seconds=0))
    if not gaps:
        return None
    kept = {name: previous[name] for name in ("auto", "list_picks", "level", "review_cues", safety.CONFIRMED) if name in previous}
    return dict(kept, stamp=snapshot.stamp, media_stamp=snapshot.media_stamp, pad=snapshot.pad, gaps=gaps, records=records,
                guards=[list(span) for span in stays], duration=snapshot.duration, count=len(records), failed=0, mode="lines",
                review=sum(r["decision"] == "review" for r in records), background_enabled=False, background_ids=[],
                highlights_only=False)


def take_only_lines(project, data) -> None:
    project.studio_state.pop(ROUGH_CUT_REASONS_OFF_KEY, None)
    project.studio_state[INTERVALS] = data


def shows_only_lines(project) -> bool:
    return project is not None and (project.studio_state.get(INTERVALS) or {}).get("mode") == "lines"


@dataclass(frozen=True)
class Row:
    key: str
    kind: str
    start_ms: int
    end_ms: int
    text: str = ""
    cut: bool = False
    unsure: bool = False
    why: str = ""                       # what the AI or the sound check said about it
    sound: str = ""
    total_ms: int = 0                   # a pause: how long nobody speaks
    members: tuple = ()                 # the marks behind this row: "cue:<id>" or a gap's id

    confidence: float | None = None
    paragraph: str = ""
    cuts: tuple = ()                    # a long stretch: the pieces of it that go
    shape: str = ""
    seconds: float = 0
    said_ms: int | None = None          # when the same was said first
    limit: str = ""                     # ``cut_safety``: how far it may be taken without a person
    confirmed: str = ""                 # when somebody said yes to just this row

    @property
    def waits(self) -> bool:
        """Only this one row, by a person: nothing that ticks many may take it."""
        return self.limit in (safety.CONFIRM, safety.NEVER) if self.limit else self.unsure or bool(self.paragraph)

    @property
    def length_ms(self) -> int:
        return sum(b - a for a, b in self.cuts) if self.cuts else self.end_ms - self.start_ms

    @property
    def spans(self) -> tuple:
        """What goes when this row goes."""
        return self.cuts or ((self.start_ms, self.end_ms),)

    @property
    def left_ms(self) -> int:
        return max(0, self.total_ms - self.length_ms)


def rows_of(project, cues: Iterable[Any] | None = None, *, also=frozenset()) -> list[Row]:
    """The list: by time, what nobody is sure of last. ``also``: sentences marked by hand and kept again in
    the list, which stay in it so the choice can be taken back."""
    if project is None:
        return []
    data = project.studio_state.get(INTERVALS) or {}
    marks = get_rough_cut_marks(project)
    gaps = {g["id"]: g for g in data.get("gaps", ())}
    records = data.get("records", ())
    rows, seen = [], set()
    blanks, lines = safety.unsettled(data, marks, _lookup_mark)     # ticked once, and never by a person: not ticked
    level = data.get("level", "")

    def safe(record):
        note = safety.confirmed(data, record) or {}
        return dict(limit=safety.limit(record, level), confirmed=note.get("at", "") if note.get("how") != safety.EVERY else "")
    passage = None                      # (its name, its place in ``rows``): one row, whatever pauses are in it
    for index, record in enumerate(records):
        a, b, cid = record["start_ms"], record["end_ms"], record["cue_id"]
        if cid and record["decision"] == "keep" or passage and record.get("paragraph") != passage[0]:
            passage = None
        if cid:
            mark = _lookup_mark(marks, cid)
            asked = _eligible(record)
            drawn = cid in also or (mark is not None and not mark["keep"])
            if not asked and not drawn:
                continue
            seen.add(cid)
            by_hand = not asked or (not record.get("paragraph") and mark is not None and mark["reason"] == REASON_MANUAL)
            row = Row(cid, _marked_kind(mark) if by_hand else kind_of(record), a, b, record["text"],
                      cut=bool(mark and not mark["keep"]) and cid not in lines, **({} if by_hand else safe(record)),
                      unsure=asked and not by_hand and record["decision"] == "review", why=record["reason"],
                      members=(f"cue:{cid}",), confidence=record.get("confidence"), paragraph=record.get("paragraph",""),
                      said_ms=None if by_hand else record.get("said_before"))
            if passage and rows[passage[1]].end_ms==a and _same(rows[passage[1]], row):
                _join(rows, passage[1], row)
                continue
            passage = (record["paragraph"], len(rows)) if record.get("paragraph") and not by_hand else None
            rows.append(row)
            continue
        gap = gaps.get(record["id"])
        if (gap is None or record["status"] in FAILURES or record.get("protected")
                or (record["decision"] == "keep" and gap["decision"] == "keep" and not gap.get("restored"))):
            passage = None
            continue
        if record.get("source") == safety.BETWEEN:
            passage = None
            rows.append(Row(record["id"], BLANK, a, b, cut=gap["decision"] == "remove", why=record["reason"], total_ms=b - a,
                            members=(record["id"],), cuts=tuple(tuple(c) for c in gap["cuts"]), **safe(record)))
            continue
        if record.get("stretch"):
            passage = None
            rows.append(Row(record["id"], kind_of(record), a, b, cut=gap["decision"] == "remove" and gap["id"] not in blanks, **safe(record),
                            unsure=record["decision"] == "review", why=record["reason"], sound=record["audio_type"],
                            total_ms=b - a, members=(record["id"],), cuts=tuple(tuple(c) for c in gap["cuts"]),
                            shape=gap["shape"], seconds=gap["seconds"]))
            continue
        row = Row(record["id"], kind_of(record), a, b, cut=gap["decision"] == "remove" and gap["id"] not in blanks, **safe(record),
                  unsure=record["decision"] == "review", why=record["reason"], sound=record["audio_type"],
                  total_ms=_silence_around(records, index), members=(record["id"],),
                  confidence=record.get("confidence"), paragraph=record.get("paragraph",""))
        if record["source"] == "paragraph":
            if passage and rows[passage[1]].end_ms==a and _same(rows[passage[1]], row):
                _join(rows, passage[1], row)
            else:
                passage = (record["paragraph"], len(rows))
                rows.append(replace(row, sound="", total_ms=0))
        elif rows and rows[-1].sound and not rows[-1].cuts and rows[-1].end_ms == a and _same(rows[-1], row):
            _join(rows, -1, row)
        else:
            rows.append(row)
    loose = ({cid for cid, mark in marks.items() if not mark["keep"]} | set(also)) - seen
    if loose:
        if cues is None:
            from ..timeline.studio_edit_sequence import projected_cues
            cues = projected_cues(project)
        for cue in cues:
            cid, mark = str(cue.id), _lookup_mark(marks, cue.id)
            cut = mark is not None and not mark["keep"]
            if cid not in seen and (cut or cid in also):
                rows.append(Row(cid, _marked_kind(mark), int(cue.start_ms), int(cue.end_ms), str(cue.text), cut=cut,
                                members=(f"cue:{cid}",)))
    rows.sort(key=lambda row: (row.unsure, row.start_ms, row.end_ms))
    return rows


def _same(one, other) -> bool:
    return (one.kind, one.cut, one.unsure, one.limit) == (other.kind, other.cut, other.unsure, other.limit)


def _join(rows, index, row) -> None:
    old = rows[index]
    rows[index] = replace(old, end_ms=row.end_ms, members=old.members + row.members,
                          text=" ".join(filter(None, (old.text, row.text))))


def _marked_kind(mark) -> str:
    return KIND_OF.get(mark["reason"], HAND) if mark else HAND


def _silence_around(records, index) -> int:
    """How long nobody speaks around this piece: the neighbours without words or voice belong to it."""
    def quiet(record):
        return not record["cue_id"] and record["speech"] != "人声"

    first = last = index
    while first and quiet(records[first - 1]) and records[first - 1]["end_ms"] == records[first]["start_ms"]:
        first -= 1
    while last + 1 < len(records) and quiet(records[last + 1]) and records[last]["end_ms"] == records[last + 1]["start_ms"]:
        last += 1
    return records[last]["end_ms"] - records[first]["start_ms"]


def decide(project, changes: Mapping[str, bool], *, by="row") -> int:
    """Cut (True) or keep the named members of rows; how many rows had to be left out.

    ``by``: "row" is a person at one row, and a yes to a row that waits for one is noted. "all" is a person at
    「全部剪掉」, which names the number first: it takes the waiting rows as well and notes that. Anything else is a bulk
    action, and so is a "row" that names more than one: it takes only what ``cut_safety`` lets it."""
    state = project.studio_state
    data = state.get(INTERVALS) or {}
    marks = get_rough_cut_marks(project)
    # A line the search left alone has no reason of its own: drawn through, it is so by hand.
    reasons = {r["cue_id"]: REASON_OF[kind_of(r)] for r in data.get("records", ()) if r["cue_id"] and r["decision"] != "keep"}
    picks = set(data.get("list_picks", ()))
    blocked = {("cue:"+r["cue_id"] if r["cue_id"] else r["id"]) for r in data.get("records",())
               if r.get("protected") or r.get("status") in FAILURES}
    changes = {k:v for k,v in changes.items() if not v or k not in blocked}
    records = {safety.key_of(r): r for r in data.get("records", ())}
    alone = {key for key, cut in changes.items() if cut and key in records
             and safety.limit(records[key], data.get("level", "")) == safety.CONFIRM}
    left_out = 0
    if alone:
        asked = [row for row in rows_of(project, ()) if alone.intersection(row.members)]
        if by == safety.EVERY or by == "row" and len(asked) == 1:
            safety.confirm(data, [records[key] for key in alone], by)
        else:
            held_back = alone & safety.waiting(data)
            left_out = sum(1 for row in asked if held_back.intersection(row.members))
            changes = {key: cut for key, cut in changes.items() if key not in held_back}
    safety.take_back(data, {key for key, cut in changes.items() if not cut})
    for key, cut in changes.items():
        if key.startswith("cue:"):
            cid = key[4:]
            mark = _lookup_mark(marks, cid)
            reason = mark["reason"] if mark else reasons.get(cid, REASON_MANUAL)
            if cut and cid in reasons:
                picks.add(cid)
            else:
                picks.discard(cid)
            marks[cid] = {"keep": not cut, "reason": reason}
            if not cut and reason == REASON_MANUAL:
                del marks[cid]          # drawn by hand and taken back: no mark, as in the caption list
    for gap in data.get("gaps", ()):
        if gap["id"] in changes:
            cut = changes[gap["id"]]
            gap.update(decision="remove" if cut else "keep", restored=not cut)
    if data:
        data["list_picks"] = sorted(picks)
    _write_marks(project, marks)
    _let_go(state, {key.removeprefix("cue:") for key in changes})
    return left_out


def reshape(project, key: str, shape: str, seconds: float | None = None) -> bool:
    """Cut one long stretch another way, and take it. False when nothing is left to cut that way."""
    data = project.studio_state.get(INTERVALS) or {}
    record = next((r for r in data.get("records", ()) if r["id"] == key and r.get("stretch")), None)
    gap = next((g for g in data.get("gaps", ()) if g["id"] == key), None)
    if record is None or gap is None or shape not in stretch.SHAPES:
        return False
    seconds = gap["seconds"] if seconds is None else max(1, min(60, seconds))
    found = record["stretch"]
    # Asked for by hand, the whole of it goes: what sounded like a laugh was heard by then.
    cuts = stretch.clear_of(stretch.cuts_for(
        gap["start_ms"], gap["end_ms"], shape, seconds, () if shape == stretch.WHOLE else found["keep"],
        edge_ms=found["edge_ms"]), data.get("guards", ()))
    if not cuts:
        return False
    gap.update(shape=shape, seconds=seconds, cuts=cuts, decision="remove", restored=False)
    safety.confirm(data, [record], "shape")         # one row, and by hand: there is no other way in here
    _let_go(project.studio_state, {key})
    return True


def _let_go(state, keys) -> None:
    off = {reason: [key for key in ids if key not in keys]
           for reason, ids in (state.get(ROUGH_CUT_REASONS_OFF_KEY) or {}).items()}
    off = {reason: ids for reason, ids in off.items() if ids}
    if off:
        state[ROUGH_CUT_REASONS_OFF_KEY] = off
    else:
        state.pop(ROUGH_CUT_REASONS_OFF_KEY, None)


def set_kind(project, kind: str, cut: bool) -> None:
    """Restore explicit selections, otherwise include only ordinary recommendations."""
    rows = [row for row in rows_of(project, ()) if row.kind == kind]
    if kind == HAND:                    # drawn through in the caption list: there is no more to them than the mark
        listed = {key for row in rows for key in row.members}
        drawn = {cid: not mark["keep"] for cid, mark in get_rough_cut_marks(project).items() if mark["reason"] == REASON_MANUAL}
        drawn |= dict.fromkeys((project.studio_state.get(ROUGH_CUT_REASONS_OFF_KEY) or {}).get(HELD_AS[HAND], ()), False)
        rows += [Row(cid, HAND, 0, 0, cut=going, members=(f"cue:{cid}",)) for cid, going in drawn.items() if f"cue:{cid}" not in listed]
    off = project.studio_state.get(ROUGH_CUT_REASONS_OFF_KEY) or {}
    held = set(off.get(HELD_AS[kind], ()))
    if not cut:
        changing = [row for row in rows if row.cut]
    else:
        # A group toggle is not a confirmation: what waits for a person stays as it is.
        ordinary = [row for row in rows if not row.waits]
        changing = ([row for row in ordinary if row.members and all(
            key.removeprefix("cue:") in held for key in row.members)] or ordinary)
    keys = {key: cut for row in changing for key in row.members}
    if not keys:
        return
    decide(project, keys, by="kind")
    if not cut:
        state = project.studio_state
        state[ROUGH_CUT_REASONS_OFF_KEY] = {**(state.get(ROUGH_CUT_REASONS_OFF_KEY) or {}),
                                            HELD_AS[kind]: sorted(key.removeprefix("cue:") for key in keys)}


def left_waiting(rows, kind=None) -> int:
    """How many rows (of a kind) no bulk action may tick and nobody has said yes to yet."""
    return sum(row.waits and not row.cut for row in rows if kind is None or row.kind == kind)


def kind_counts(rows) -> list[tuple[str, int, bool]]:
    """(kind, how many, whether any of them goes), in the order of ``KINDS``."""
    counts = {}
    for row in rows:
        number, cut = counts.get(row.kind, (0, False))
        counts[row.kind] = (number + 1, cut or row.cut)
    return [(kind, *counts[kind]) for kind in KINDS if kind in counts]
