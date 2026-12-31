"""Offline recording search. All public intervals are half-open source milliseconds."""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
import re
import unicodedata

from ..media.shot_cache import source_stamp
from .recording_intent import Intent, parse_intent, SCRIPT

LABEL = dict(caption="字幕", chat="弹幕", audio="声音标记", visual="画面标记", ocr="OCR")
FIELDS = {"原話": "caption", "字幕": "caption", "彈幕": "chat", "聲音": "audio",
          "音訊": "audio", "畫面": "visual", "視覺": "visual", "ocr": "ocr"}
TRANS = str.maketrans("队关门后声画弹话视听见吓开没过响头镜闪场说惊惨员实况别会发着马讯觉", "隊關門後聲畫彈話視聽見嚇開沒過響頭鏡閃場說驚慘員實況別會發著馬訊覺")
GROUPS = (
    ("關門", "把門關上", "關上門", "門關上", "關了門", "把門關了", "關掉門"),
    ("尖叫", "驚叫", "嚇得大叫", "尖聲大叫", "尖叫聲", "慘叫", "嚇得尖叫"),
    ("笑聲", "大笑", "爆笑"), ("切鏡", "鏡頭切換", "切換鏡頭"),
    ("黑屏", "黑畫面"), ("閃光", "閃白"),
)
ROLES = {"隊友": ("隊友", "同伴", "隊員"), "主播": ("主播", "實況主", "播主")}


def norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold()).translate(TRANS)


@dataclass(frozen=True)
class Event:
    channel: str
    start: int
    end: int
    text: str
    speaker: str = ""
    offset: int = 0


@dataclass(frozen=True)
class Recording:
    project_id: str
    name: str
    asset_id: str
    path: str
    duration: int
    events: tuple[Event, ...]
    stamp: tuple
    revision: str = ""
    dependencies: tuple = ()

    @property
    def key(self):
        return self.project_id, self.asset_id


@dataclass(frozen=True)
class Hit:
    recording: Recording
    start: int
    end: int
    evidence: tuple[Event, ...]
    score: int
    explanation: str = ""

    @property
    def key(self):
        return self.recording.key + (self.recording.stamp, self.start, self.end)

    @property
    def reason(self):
        return (self.explanation + " · " if self.explanation else "") + " → ".join(f"{LABEL[e.channel]} {e.start/1000:.3f}s {e.speaker} {e.text}" for e in self.evidence)

    def candidate(self):
        from ..timeline.studio_edit_sequence import HighlightCandidate
        ident = sha256(repr(self.key).encode()).hexdigest()[:20]
        return HighlightCandidate("find-"+ident, self.evidence[-1].text[:60], self.start, self.end,
                                  reason=self.reason, origin="manual", source_path=self.recording.path,
                                  source_duration_ms=self.recording.duration,
                                  signal_in_ms=self.evidence[0].start,
                                  signal_out_ms=max(e.end for e in self.evidence))


@dataclass(frozen=True)
class Results:
    hits: tuple[Hit, ...]
    notices: tuple[str, ...]


@dataclass(frozen=True)
class Clause:
    channel: str
    role: str
    words: tuple[str, ...]
    literal: bool = False
    intent: Intent | None = None

    def matches(self, event):
        if self.channel and self.channel != event.channel:
            return False
        if self.literal:
            return self.words[0] in event.text
        speaker, text = norm(event.speaker), norm(event.text)
        if self.role and not any(speaker.startswith(alias) if speaker else text.startswith(alias)
                                 for alias in ROLES[self.role]):
            return False
        if self.intent:
            return event.channel == "caption" and self.intent.explain(text) is not None
        for word in self.words:
            pos = text.find(word)
            if pos >= 0 and not re.search(r"(?:沒[有]?|別|不要|並未|沒有在|沒能|未|不會|不敢|不想|不)$", text[:pos]):
                return True
        return False


def parse(query):
    query = re.sub(r"^(?:請|请)?(?:幫我|帮我)?(?:找出|搜尋|搜索|找一下|找)", "", query.strip())
    query = re.sub(r"的(?:片段|時候|时候)$", "", query)
    if re.match(r"^(?:原話|原话|字幕)[:：]?", query) and not re.search(r'[「“"]', query):
        text = re.sub(r"^(?:原話|原话|字幕)[:：]?\s*", "", query)
        if text:
            return [Clause("caption", "", (text,), True)], False
    # Quoted strings may themselves contain temporal separators.
    quoted = []
    def protect(match):
        quoted.append(match[1])
        return f"\x00{len(quoted)-1}\x00"
    if "\x00" in query:
        raise ValueError("无效搜索字符")
    query = re.sub(r'[「“"]([^」”"]+)[」”"]', protect, query)
    separator = r"(?:之|以|然)?[後后](?!面|方|門|门|台|果|悔|退|來|来)[，,]?(?:再)?"
    parts = re.split(separator + r"|[+＋]|同時|同时", query)
    if len(parts) > 2:
        raise ValueError("一次最多指定两个条件")
    clauses = []
    for part in parts:
        part = part.strip(" ，,")
        field = re.match(r"^(原話|原话|字幕|彈幕|弹幕|聲音|声音|音訊|音讯|畫面|画面|視覺|视觉|OCR)\s*[:：]?\s*", part, re.I)
        channel = ""
        if field:
            channel = FIELDS[norm(field[1])]
            part = part[field.end():]
        literal = re.fullmatch(r"\x00(\d+)\x00", part)
        if literal:
            part = quoted[int(literal[1])]
        if not part.strip() or "\x00" in part:
            raise ValueError("请输入完整条件，原话可用「」括起")
        if literal or channel == "caption":
            clauses.append(Clause(channel or "caption", "", (part,), True))
            continue
        word = norm(part)
        role = ""
        for variants in ROLES.values():
            for alias in variants:
                if word.startswith(alias):
                    role, word = variants[0], word[len(alias):].lstrip("的")
                    break
        word = re.sub(r"^(?:突然|馬上|马上|立刻|接著|接着|發出|发出|一聲|一声)+", "", word)
        if not word:
            raise ValueError("請在角色後加上事件")
        intent = parse_intent(word) if not channel else None
        words = (intent.noun,) if intent else next((g for g in GROUPS if word in g), (word,))
        clauses.append(Clause(channel, role, words, intent=intent))
    return clauses, bool(re.search(separator, query))


def check(cancel):
    if cancel():
        raise InterruptedError("已取消")


class Segment:
    """Character postings keep Chinese substring recall without a tokenizer."""
    def __init__(self, recording, cancel):
        self.recording = recording
        rows = []
        for e in recording.events:
            check(cancel)
            if e.channel not in LABEL or e.end <= e.start:
                raise ValueError("證據來源或時間無效")
            a, b = max(0, e.start+e.offset), min(recording.duration, e.end+e.offset)
            if a < b and e.text.strip():
                rows.append(replace(e, start=a, end=b, offset=0))
        self.rows = sorted(rows, key=lambda e: (e.start, e.end, e.channel))
        self.postings = defaultdict(list)
        self.channels = set()
        for i, e in enumerate(self.rows):
            check(cancel)
            self.channels.add(e.channel)
            folded = norm(e.text)
            for c in set(folded + folded.translate(SCRIPT)):
                self.postings[c].append(i)

    def matches(self, clause, cancel):
        ids = set()
        for word in clause.words:
            chars = norm(word)
            if chars:
                ids.update(min((self.postings.get(c, ()) for c in chars), key=len))
        for i in sorted(ids):
            check(cancel)
            e = self.rows[i]
            if clause.matches(e):
                yield e


def current(rec, cancel=lambda: False):
    try:
        return rec.stamp == source_stamp(rec.path, cancelled=cancel) and all(
            stamp == source_stamp(stamp[0], cancelled=cancel) for stamp in rec.dependencies
        )
    except InterruptedError:
        raise
    except OSError:
        return False


def weight(row):
    return {"audio": 5, "visual": 5, "caption": 3, "ocr": 2, "chat": 1}[row.channel] + bool(row.speaker)


class Index:
    """Single worker. A refresh takes the complete authorized set, never discovers files."""
    def __init__(self):
        self.segments = {}
        self.invalid = set()

    def refresh(self, recordings, cancel=lambda: False, progress=lambda done, total: None):
        batch = []
        for rec in recordings:
            check(cancel)
            batch.append(rec)
        recordings = tuple(batch)
        wanted = {r.key: r for r in recordings}
        if len(wanted) != len(recordings):
            self.segments.clear()
            raise ValueError("工程及素材 ID 重复")
        # Drop revoked and changed snapshots even if rebuilding is cancelled.
        self.segments = {k: s for k, s in self.segments.items() if wanted.get(k) == s.recording}
        pending = {}
        self.invalid = set()
        for i, rec in enumerate(recordings):
            check(cancel)
            if not all(rec.key) or not Path(rec.path).is_absolute() or rec.duration <= 0:
                raise ValueError("需要稳定工程、素材 ID、绝对路径与片长")
            if not current(rec, cancel):
                self.segments.pop(rec.key, None)
                self.invalid.add(rec.key)
            elif rec.key not in self.segments:
                built = Segment(rec, cancel)
                if current(rec, cancel):
                    pending[rec.key] = built
                else:
                    self.invalid.add(rec.key)
            progress(i+1, len(recordings))
        check(cancel)
        self.segments.update(pending)
        return len(pending)

    def valid(self, hit):
        segment = self.segments.get(hit.recording.key)
        return bool(segment and segment.recording is hit.recording and current(hit.recording))

    def search(self, query, limit=50, cancel=lambda: False):
        clauses, ordered = parse(query)
        mode = "中文动作与反应拆解" if any(c.intent for c in clauses) else "词组与既有标记"
        found, notices = {}, [f"本机{mode} · 未载入向量模型，声画降级为既有证据"]
        for key, segment in tuple(self.segments.items()):
            check(cancel)
            rec = segment.recording
            if not current(rec, cancel):
                self.invalid.add(key)
                del self.segments[key]
                continue
            missing = [LABEL[c] for c in ("visual", "audio", "ocr") if c not in segment.channels]
            if missing:
                notices.append(f"{rec.name} · {Path(rec.project_id).parent.name or rec.project_id} 缺少{'、'.join(missing)}")
            first = list(segment.matches(clauses[0], cancel))
            second = list(segment.matches(clauses[1], cancel)) if len(clauses) == 2 else []
            times = [e.start for e in second]
            for e in first:
                check(cancel)
                pair = (e,)
                if len(clauses) == 2:
                    lo = bisect_left(times, e.end if ordered else e.start-3000)
                    hi = bisect_left(times, e.end + (12001 if ordered else 3001))
                    best = None
                    for j in range(lo, hi):
                        check(cancel)
                        row = second[j]
                        if row == e:
                            continue
                        rank = (-weight(row), abs(row.start-e.end), j)
                        if best is None or rank < best:
                            best = rank
                    if best is None:
                        continue
                    pair = tuple(sorted((e, second[best[-1]]), key=lambda row: row.start))
                start, end = pair[0].start, max(row.end for row in pair)
                score = sum(weight(row) for row in pair)
                explanation = ""
                if clauses[0].intent:
                    explanation, bonus = clauses[0].intent.explain(norm(e.text))
                    score += bonus
                hit = Hit(rec, max(0, start-800), min(rec.duration, end+1200), pair, score, explanation)
                if hit.key not in found or found[hit.key].score < score:
                    found[hit.key] = hit
        if self.invalid:
            notices.append(f"{len(self.invalid)} 项素材已变动或离线，请重新建立证据")
        ranked = sorted(found.values(), key=lambda h: (-h.score, h.end-h.start, h.recording.key, h.start))
        return Results(tuple(ranked[:limit]), tuple(notices))


def from_project(project_id, name, project, *, document=None, chat_offset=0,
                 footage=None, ocr_step_ms=1000, scan=None, extra=(), revision="",
                 cancel=lambda: False):
    """Run on an authorized detached snapshot. document must use raw source time.
    extra contains source-bound, already classified events (never infer from captions).
    """
    from .highlight_evidence import source_project
    from .studio_sound_events import read_events, KINDS
    from ..media.footage_index import _key
    from ..timeline.studio_media_pool import MediaAssetLookup
    from ..timeline.studio_edit_sequence import sequence_of
    check(cancel)
    view = source_project(project)
    if not view.media.path:
        raise ValueError("找不到原始錄影")
    path = str(Path(view.media.path).resolve())
    stamp = source_stamp(path, cancelled=cancel)
    asset = MediaAssetLookup(project.media_pool).find(path, "")
    speakers = {s.id: ("主播 " if s.is_host else "") + (s.name or s.id) for s in project.speakers}
    events = list(extra)
    for cue in view.cues:
        check(cancel)
        events.append(Event("caption", cue.start_ms, cue.end_ms, cue.text,
                            speakers.get(cue.speaker_id, "")))
    if document is not None:
        for row in document.events:
            check(cancel)
            events.append(Event("chat", row.time_ms, row.time_ms+1000, row.text, offset=chat_offset))
    if footage is not None:
        if Path(footage["path"]).resolve() != Path(path) or not any(
            footage["index_key"] == _key(path, footage["step_ms"], flag, ocr_step_ms)
            for flag in (True, False)
        ):
            raise ValueError("素材索引已失效")
        for row in footage.get("text", ()):
            check(cancel)
            events.append(Event("ocr", row["from_ms"], row["to_ms"], row["text"]))
        for t in footage.get("cuts_ms", ()):
            events.append(Event("visual", t, t+1, "切鏡"))
    if scan is not None:
        if tuple(scan.source_stamp) != stamp:
            raise ValueError("鏡頭索引已失效")
        labels = dict(cut="切鏡", black="黑屏", flash="閃光")
        for row in scan.events:
            check(cancel)
            events.append(Event("visual", row.start_ms, row.end_ms, labels.get(row.kind, row.kind)))
    notes = read_events(project)
    if notes:
        segments = sequence_of(project).segments
        for note in notes:
            check(cancel)
            for seg in segments:
                if (seg.timeline_in_ms <= note.start_ms < note.end_ms <= seg.timeline_out_ms
                        and Path(seg.source_path).resolve() == Path(path)
                        and seg.source_out_ms-seg.source_in_ms == seg.timeline_out_ms-seg.timeline_in_ms):
                    events.append(Event("audio", note.start_ms, note.end_ms, KINDS[note.kind],
                                        offset=seg.source_in_ms-seg.timeline_in_ms))
                    break
    return Recording(project_id, name, asset.asset_id if asset else path, path,
                     view.media.duration_ms, tuple(events), stamp, revision)
