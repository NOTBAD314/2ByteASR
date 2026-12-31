"""How far a place that could go may be taken without a person: the one rule every way in asks (2026-12-23).

User: 「听不准」 rows were ticked together with their kind. A tick may come from the search, a strength, a chip, 批量,
a second search, an old file or an AI; none of them decides here for itself, they all ask ``limit``:

* ``AUTO``: may be ticked by itself;
* ``SUGGEST``: only when the person asks for a whole lot at once;
* ``CONFIRM``: only by a person, at this one row or with 「全部剪掉」, which says before it is pressed how many it takes
  (2026-12-31); either is noted (``confirm``) with how, when and on what evidence;
* ``NEVER``: protected or without an answer.

A tick that was not allowed does not count: neither the list nor the plan takes it (``unsettled``). No Qt here.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime

from .rough_cut_decisions import FAILURES
from .rough_cut_timeline import PROTECTED

AUTO, SUGGEST, CONFIRM, NEVER = "auto", "suggest", "confirm", "never"
CONFIRMED = "confirmed"                 # in ``rough_cut_intervals``: {row member: how, at, evidence}
EVERY = "all"                           # the ``how`` of 「全部剪掉」: it holds for this list, not for the next search
BETWEEN = "between"                     # the ``source`` of a blank listed by 「只留主播说话」: the press itself is the yes

# What ``cut_stretches.judge`` could not settle about a long stretch. Everything it does not know by name waits too.
MILD = frozenset({"edge",               # the very start or end of the film
                  "cautious",           # good enough for 刚刚好, not for 少剪点
                  "sung"})              # the voice check hears a voice, a separated voice that works is quiet there
# A blank that somebody may be in, whatever the rest says.
SOMEBODY = frozenset({"检测到人声", "疑似主播反应", "混音待复核", "无字幕疑似主播", "疑似配乐", "疑似短促反应", "麦克风无人声"})
UNKNOWN = frozenset({"", "混合声音未知", "声音未知", "声音类型未知"})


def limit(record, level="") -> str:
    """How far this record may be taken. ``level``: the strength its list was made with, empty in older files."""
    if record.get("protected") or record.get("status") in FAILURES:
        return NEVER
    if record.get("source") == BETWEEN:
        return AUTO
    found = record.get("stretch")
    if found:
        if found["kind"] == "ask":
            return CONFIRM
        doubts = found.get("doubts")
        if _on_an_empty_track(found):
            return CONFIRM
        if doubts is None:              # saved before the doubts were written down: only what every cue agreed on
            return AUTO if found.get("ticked") and found.get("vad", 1) <= .2 else CONFIRM
        return AUTO if not doubts else SUGGEST if MILD.issuperset(doubts) else CONFIRM
    if record.get("reaction") or record.get("paragraph") or record.get("said_before") is not None:
        return CONFIRM
    if record.get("decision") == "review":
        # 多剪点 says so on its button: what is only a little unsure goes as well. No other strength does.
        return SUGGEST if level == "more" and _mild(record) else CONFIRM
    if not record.get("cue_id"):
        return CONFIRM if record.get("speech") == "人声" else AUTO
    if record.get("source") == "background":        # what a game character or a guest says is a real line: one by one
        return CONFIRM
    return SUGGEST if record.get("source") == "highlights" else AUTO        # real talk outside the marked highlights


def _on_an_empty_track(found) -> bool:
    """Whether this may rest on a separated voice nobody had checked: until 12-23 an empty track counted as proof.

    A sung tune did for certain. "Only a room" may have been a sentence that the empty track talked away, and an older
    list does not say; a tune and silence are measured from the sound itself."""
    return found.get("stem") != "quiet" if "sung" in (found.get("doubts") or ()) else (
        "stem" not in found and found.get("sound") == "环境声")


def _mild(record) -> bool:
    """An unsure row that costs little if it is wrong: a filler, or a pause with a known sound and nobody in it."""
    from .cut_list import FILLER, PAUSE, kind_of
    evidence = set(record.get("evidence", ()))
    if record["cue_id"]:
        return record.get("source") == "model" and kind_of(record) == FILLER and not evidence & PROTECTED
    return (kind_of(record) == PAUSE and record.get("speech") != "人声" and record.get("audio_type", "") not in UNKNOWN
            and not evidence & (SOMEBODY | PROTECTED))


def pause_limit(found, one_track=False) -> str:
    """The same for a pause straight from the voice check, before it is a row of any list: an outside AI names these.

    ``one_track``: only one track was listened to; somebody may be talking on another."""
    if found.get("readonly"):
        return NEVER
    sound = found.get("audio_type", "")
    if found.get("has_voice") or "人声" in sound or "主播" in sound or found.get("review") and (one_track or sound in UNKNOWN):
        return CONFIRM
    return SUGGEST if found.get("review") else AUTO


def pauses_for_a_person(analysis, ids) -> list:
    """Those of ``ids`` that no AI may cut on its own word."""
    found = {c.get("candidate_id"): c for c in analysis.get("candidates", ())}
    return [i for i in ids if i in found and pause_limit(found[i], bool(analysis.get("audio_track_id"))) in (CONFIRM, NEVER)]


def said_for_effect(line, before, after) -> bool:
    """A line that says what the one before it said, with nothing like it after: a streamer repeating with feeling.

    A retake is the other way round: the first try goes and the better one after it stays."""
    from difflib import SequenceMatcher
    plain = [re.sub(r"[\W_]+", "", r["text"]) if r else "" for r in (line, before, after)]

    def alike(other):
        return bool(plain[0] and other) and (plain[0] in other or SequenceMatcher(None, plain[0], other, autojunk=False).ratio() >= .8)
    return before is not None and line["start_ms"] - before["end_ms"] <= 3000 and alike(plain[1]) and not alike(plain[2])


def evidence_of(record, media="") -> str:
    """What a person said yes to. When any of it changes, the yes is gone."""
    from .cut_list import kind_of
    found = record.get("stretch")
    facts = ((found["kind"], found.get("vad"), found.get("sound"), found.get("keep"), found.get("picture"),
              sorted(set(found.get("doubts", ("?",))) - {"cautious"})) if found else
             (record.get("text", ""), kind_of(record), sorted(set(record.get("evidence", ())) - {"手动保留"}),
              record.get("speech"), record.get("audio_type"), record.get("said_before"), bool(record.get("paragraph"))))
    return hashlib.blake2s(repr((media, facts)).encode(), digest_size=8).hexdigest()


def key_of(record) -> str:
    return "cue:" + record["cue_id"] if record.get("cue_id") else record["id"]


def confirmed(data, record) -> dict | None:
    """The yes a person gave to just this record, as long as what they saw is still so."""
    note = (data.get(CONFIRMED) or {}).get(key_of(record))
    return note if note and note.get("evidence") == evidence_of(record, data.get("media_stamp", "")) else None


def confirm(data, records, how) -> None:
    """Note a yes given to one row. The table is replaced, never changed in place: undo keeps the old one."""
    at = datetime.now().astimezone().isoformat(timespec="seconds")
    media = data.get("media_stamp", "")
    data[CONFIRMED] = {**(data.get(CONFIRMED) or {}),
                       **{key_of(r): dict(how=how, at=at, evidence=evidence_of(r, media)) for r in records}}


def take_back(data, keys) -> None:
    notes = {key: note for key, note in (data.get(CONFIRMED) or {}).items() if key not in keys}
    if notes:
        data[CONFIRMED] = notes
    else:
        data.pop(CONFIRMED, None)


def allowed(data, record) -> bool:
    """Whether a tick on this record counts."""
    how_far = limit(record, data.get("level", ""))
    return how_far in (AUTO, SUGGEST) or how_far == CONFIRM and confirmed(data, record) is not None


def waiting(data) -> set:
    """The members that a bulk action has to leave out: nobody has said yes to them one by one."""
    return {key_of(r) for r in (data or {}).get("records", ()) if not allowed(data, r)}


def in_the_way(project, ranges) -> list:
    """Rows of the present list inside ``ranges`` that wait for a person: an AI that cuts by time asks this first."""
    from .rough_cut_timeline import INTERVALS, capture
    data = project.studio_state.get(INTERVALS)
    if not data or not data.get("records"):
        return []
    if data.get("stamp") != capture(project, highlight_pad=data.get("pad", 0)).stamp:
        return []                       # the film was edited since: the list's times mean other places now
    return [r for r in data["records"] if (r.get("decision") == "review" or r.get("protected")) and not allowed(data, r)
            and any(r["start_ms"] < b and a < r["end_ms"] for a, b in ranges)]


def refusal(rows) -> str:
    """Why an AI may not cut there, naming the first places."""
    if not rows:
        return ""
    clock = lambda ms: f"{ms // 60000}:{ms // 1000 % 60:02d}"
    places = "、".join(f"{clock(r['start_ms'])}–{clock(r['end_ms'])}" for r in rows[:3])
    return (f"这段里有 {len(rows)} 处要由用户自己确认（{places}{' 等' if len(rows) > 3 else ''}），没有剪。"
            "请用户在「剪掉多余的」清单里逐处点确认，或者自己在时间轴上剪。")


def unsettled(data, marks, lookup) -> tuple[set, set]:
    """Ticks that do not count: (ids of blanks, ids of captions). Drawn through by hand in the caption list counts."""
    from .ai_rough_cut import REASON_MANUAL
    if not data:
        return set(), set()
    gone = {g["id"] for g in data.get("gaps", ()) if g["decision"] == "remove"}
    blanks, lines = set(), set()
    if not data.get("records"):         # an old list without its evidence: nobody can say what these were ticked on
        return gone, lines
    for record in data["records"]:
        cid = record.get("cue_id")
        if cid:
            mark = lookup(marks, cid)
            if mark and not mark["keep"] and mark["reason"] != REASON_MANUAL and record["decision"] != "keep" and not allowed(data, record):
                lines.add(cid)
        elif record["id"] in gone and not allowed(data, record):
            blanks.add(record["id"])
    return blanks, lines
