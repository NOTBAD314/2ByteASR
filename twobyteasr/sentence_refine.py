"""AI 断句/句内节奏优化（2026-09-18 III）。

模型只返回"在原文第几个字符后切分/插半角空格"的字符索引——文本守恒由
构造保证，本地只做索引合法性与反例护栏校验。时间分配优先用工程
asr_evidence 的词级证据对齐切分点；无证据时按字符占比分配并标记估算。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from .studio_project import StudioCue, SubtitleProject

# 独立语气词/应答白名单：句内空格或独立成句的候选，反例保护由 prompt+护栏共同兜
# 2026-09-18 VIII：补短语句末助词（吧/呢/嘛/啦…）——"长停顿也可能在普通短语
# 之间"，这些是自然的句内节奏锚点，护栏只在语气字后放行 space。
INTERJECTION_CHARS = set("啊嗯哦喔噢哇呀哈哎唉哟呦哼唔诶欸咦嘻嘿对好是呀吧呢嘛啦呗咯")

REFINE_SYSTEM_PROMPT = """你是中文直播字幕的断句与节奏编排引擎。输入是一批字幕 cue（含原文、时间与
真实停顿证据），你必须为每条 cue 决定：

- keep：保持原样（默认；不确定时一律 keep）。
- split：在"原文第几个字符后"切分成多条 cue。判据：两段各自语义完整、
  构成先后两个分句，cue 时长足以承载两条可读字幕（每段≥约1.2s），
  且切分点附近有真实停顿证据（pause_hints 的 gap_ms 较大，如 ≥350ms）。
  语气词收尾+新完整句（如"这个直言不讳的说啊|其实我想要的是"）应拆。
- space：不拆 cue，只在"原文第几个字符后"插入一个半角空格 U+0020，
  用于组织句内阅读节奏。覆盖三类位置：
  a. 句首独立语气词/应答之后（"啊 我很喜欢这个角色"、"嗯 然后我们走"）；
  b. 连续重复应答之间（"对对"→"对 对"、"好好好"→"好 好 好"）；
  c. 句末独立语气词之前——它与前面的语义单元各自独立（"很不错啊 嗯"）。
  判据：整体连贯、时长不足两条，但内部确有节奏边界；被空格分开的每个
  语义单元自身要自然（"很不错啊"是完整单元，不要在"啊"前再插空格）。
  典型样例："对对很不错啊嗯" → "对 对 很不错啊 嗯"（空格点：索引0、1、5 后）。

停顿证据的使用：
- pause_hints 给出词级时间戳推得的词间真实停顿（after_chars = 第几个
  字符后，gap_ms = 停顿毫秒）；null/缺失 = 无证据，不要臆造停顿。
- 真实停顿长且时长可读性允许 → split；停顿明显但整体仍是一句 → space；
  无停顿证据的位置只做语义判断，宁可 keep。

硬性规则：
1. 只能返回字符索引，禁止改写、增删、重排原文任何字符。
2. 不得因包含"好/对/啊"等单字拆开固定搭配：好像还不错、这个好厉害、
   对这个角色很满意、队伍搭配、我喜欢这个角色啊、这个判断是对的——
   全部 keep。
3. 人名、游戏术语、数字、英文单词内部禁止切分或插空格。
4. 切分产生的每段长度≥3 个字符；真正独立说出的"嗯/好/对"（前后有真实
   停顿且自身成句）可以单独成句，否则并入相邻句。
5. 已经含有半角空格的文本保持既有空格，不重复插空格。
6. 连续笑声/哭声等拟声（"哈哈哈哈"）不逐字加空格。
7. 只返回 JSON，不要解释。"""

REFINE_SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "cue_id": {"type": "string"},
                    "action": {"type": "string", "enum": ["keep", "split", "space"]},
                    "split_after_chars": {"type": "array", "items": {"type": "integer"}},
                    "space_after_chars": {"type": "array", "items": {"type": "integer"}},
                    "reason": {"type": "string", "maxLength": 120},
                },
                "required": ["cue_id", "action"],
            },
        }
    },
    "required": ["results"],
}


@dataclass
class CueRefineAction:
    cue_id: str
    action: str = "keep"  # keep | split | space
    split_after_chars: list[int] = field(default_factory=list)
    space_after_chars: list[int] = field(default_factory=list)
    estimated_timing: bool = False


@dataclass
class RefineOutcome:
    actions: list[CueRefineAction] = field(default_factory=list)
    rejected: int = 0
    llm_status: str = "completed"
    llm_error: str = ""


def _batch(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def validate_action(text: str, raw: Mapping[str, Any]) -> CueRefineAction | None:
    """索引合法性 + 反例护栏。非法一律丢弃（该 cue 保持原文）。"""
    action = str(raw.get("action") or "keep")
    if action not in {"keep", "split", "space"}:
        return None
    length = len(text)

    def clean_indices(value: Any) -> list[int]:
        try:
            indices = [int(item) for item in (value or []) if int(item) >= 0]
        except (TypeError, ValueError):
            return []
        return sorted(set(indices))

    splits = clean_indices(raw.get("split_after_chars"))
    spaces = clean_indices(raw.get("space_after_chars"))
    # 索引语义：第 index 个字符（0 基）之后。尾字符之后/越界均非法。
    if any(index >= length - (0 if action != "split" else 1) for index in splits):
        return None
    if any(index >= length for index in spaces):
        return None
    if action == "keep":
        return CueRefineAction(cue_id=str(raw.get("cue_id") or ""), action="keep")
    if action == "space":
        if not spaces:
            return None
        # 每个空格点必须紧跟白名单语气字之后（句内节奏位），否则视为误报
        for index in spaces:
            if index >= length or text[index] not in INTERJECTION_CHARS:
                return None
            if index == length - 1:
                return None  # 尾字符后不允许追加尾随空格
            if text[index + 1] == " ":
                return None  # 规则 5 本地强制：已有空格处不再重复插
        return CueRefineAction(
            cue_id=str(raw.get("cue_id") or ""), action="space",
            space_after_chars=spaces,
        )
    # split
    if not splits:
        return None
    # 每段 ≥3 字符（真正独立的语气词单句放开到 ≥1）
    bounds = [0, *(index + 1 for index in splits), length]
    for left, right in zip(bounds, bounds[1:]):
        segment = text[left:right]
        if len(segment) >= 3:
            continue
        stripped = segment.strip()
        if stripped and all(char in INTERJECTION_CHARS for char in stripped):
            continue  # 独立"嗯/好/对"允许
        return None
    return CueRefineAction(
        cue_id=str(raw.get("cue_id") or ""), action="split",
        split_after_chars=splits,
    )


def _word_evidence_for_cue(project: SubtitleProject | None, cue: StudioCue) -> list[tuple[str, int, int]]:
    """收集与 cue 时间重叠的词级证据 (text, start_ms, end_ms)。"""
    if project is None:
        return []
    evidence = getattr(project, "asr_evidence", None)
    if not isinstance(evidence, Mapping):
        return []
    words: list[tuple[str, int, int]] = []
    span_lo = cue.start_ms - 400
    span_hi = cue.end_ms + 400
    for row in evidence.values():
        if not isinstance(row, Mapping):
            continue
        try:
            row_start = int(row.get("start_ms", 0) or 0)
            row_end = int(row.get("end_ms", row_start) or row_start)
        except (TypeError, ValueError):
            continue
        if row_end < span_lo or row_start > span_hi:
            continue
        for word in row.get("words") or ():
            if not isinstance(word, Mapping):
                continue
            text = str(word.get("text") or word.get("word") or "")
            try:
                start = int(float(word.get("start_ms", word.get("start", 0)) or 0))
                end = int(float(word.get("end_ms", word.get("end", start)) or start))
            except (TypeError, ValueError):
                continue
            if text.strip() and end > start:
                words.append((text, start, end))
    words.sort(key=lambda item: item[1])
    return words


def allocate_split_times(
    cue: StudioCue,
    splits: Sequence[int],
    *,
    project: SubtitleProject | None = None,
) -> tuple[list[tuple[int, int]], bool]:
    """把 cue 时长分配给切分段：词级证据优先，占比估算兜底。

    返回 ([(start_ms, end_ms)], estimated)。段边界取切分字符处最近词的
    end_ms（容差 3 字符），并保证单调且各段 ≥120ms。
    """
    text = cue.text
    total = max(1, cue.end_ms - cue.start_ms)
    span = int(cue.start_ms)
    words = _word_evidence_for_cue(project, cue)
    estimated = True
    boundaries: list[int] = []
    if words:
        # 用词的累计字符长度近似对齐切分索引（两侧都去空白比较）
        normalized = ["".join(str(w).split()) for w, _s, _e in words]
        cumulative = 0
        cursor = 0
        word_ends: dict[int, int] = {}
        for word_text, _ws, word_end in zip(normalized, (w[1] for w in words), (w[2] for w in words)):
            cursor += len(word_text)
            word_ends[cursor] = word_end
        for index in splits:
            boundary_chars = index + 1
            best = min(word_ends, key=lambda pos: abs(pos - boundary_chars), default=None)
            if best is not None and abs(best - boundary_chars) <= 3:
                boundaries.append(int(word_ends[best]))
            else:
                boundaries.append(span + round(total * boundary_chars / max(1, len(text))))
        estimated = False
    else:
        for index in splits:
            boundaries.append(span + round(total * (index + 1) / max(1, len(text))))
    # 单调与最小时长保护
    cleaned: list[int] = []
    previous = cue.start_ms + 120
    for value in sorted(set(boundaries)):
        if value <= previous:
            continue
        if cue.end_ms - value < 120:
            continue
        cleaned.append(value)
        previous = value
    segments: list[tuple[int, int]] = []
    start = int(cue.start_ms)
    for boundary in cleaned:
        segments.append((start, boundary))
        start = boundary
    segments.append((start, int(cue.end_ms)))
    return segments, estimated


def build_replacement_cues(
    cue: StudioCue,
    action: CueRefineAction,
    *,
    project: SubtitleProject | None = None,
    used_ids: set[str] | None = None,
) -> list[StudioCue]:
    """按动作生成替换 cue 列表（split→多条；space→同条改文本；keep→空）。"""
    text = cue.text
    if action.action == "keep":
        return []
    if action.action == "space":
        chars = list(text)
        for offset, index in enumerate(action.space_after_chars):
            chars.insert(index + 1 + offset, " ")
        new_text = "".join(chars)
        if new_text == text:
            return []
        clone = StudioCue(
            id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms, text=new_text,
            speaker_id=cue.speaker_id, style_id=cue.style_id,
            base_preset_id=cue.base_preset_id, effect_id=cue.effect_id,
            original_text=cue.original_text, evidence_refs=list(cue.evidence_refs),
            raw_ass_override=cue.raw_ass_override,
            appearance_override=dict(cue.appearance_override),
            appearance_generation=cue.appearance_generation,
            transform=dict(cue.transform),
        )
        return [clone]

    # split：split_after_chars[i] = 在第 i 个字符（0 基）之后切分
    split_indices = sorted(action.split_after_chars)
    bounds = [0, *(index + 1 for index in split_indices), len(text)]
    segments_text = [text[left:right] for left, right in zip(bounds, bounds[1:])]
    timings, estimated = allocate_split_times(cue, split_indices, project=project)
    action.estimated_timing = estimated
    used = used_ids if used_ids is not None else set()
    result: list[StudioCue] = []
    for position, (segment_text, (start_ms, end_ms)) in enumerate(zip(segments_text, timings)):
        new_id = cue.id
        if position or f"{cue.id}-r1" in used or True:
            suffix = 0
            while True:
                suffix += 1
                candidate = f"{cue.id}-r{suffix}"
                if candidate not in used:
                    new_id = candidate
                    break
        used.add(new_id)
        result.append(StudioCue(
            id=new_id, start_ms=start_ms, end_ms=end_ms, text=segment_text,
            speaker_id=cue.speaker_id, style_id=cue.style_id,
            base_preset_id=cue.base_preset_id, effect_id=cue.effect_id,
            original_text=cue.original_text, evidence_refs=list(cue.evidence_refs),
            raw_ass_override=cue.raw_ass_override,
            appearance_override=dict(cue.appearance_override),
            appearance_generation=cue.appearance_generation,
            transform=dict(cue.transform),
        ))
    return result


def pause_hints_for_cue(
    cue: StudioCue,
    words: Sequence[tuple[str, int, int]],
    *,
    min_gap_ms: int = 150,
    max_hints: int = 12,
) -> list[dict]:
    """把词级证据里的词间真实停顿换算成"第几个字符后"的提示。

    词文本累计字符长度近似对齐到原文索引（与 allocate_split_times 同一
    口径）；gap = 后词 start − 前词 end。没有词级证据时返回空列表——
    宁可无提示也不臆造停顿。
    """
    hints: list[dict] = []
    previous_end: int | None = None
    previous_chars = 0
    for text, start, end in words:
        char_count = len("".join(str(text).split()))
        if previous_end is not None:
            gap = int(start) - int(previous_end)
            if gap >= min_gap_ms:
                hints.append({"after_chars": previous_chars - 1, "gap_ms": gap})
        previous_end = int(end)
        previous_chars += char_count
    return hints[:max_hints]


def refine_payload(
    cues: Sequence[StudioCue],
    *,
    neighbors: Mapping[str, tuple[str, str]] | None = None,
    project: SubtitleProject | None = None,
    following_gaps: Mapping[str, int] | None = None,
) -> dict:
    neighbors = neighbors or {}
    following_gaps = following_gaps or {}
    items = []
    for cue in cues:
        prev_text, next_text = neighbors.get(cue.id, ("", ""))
        words = _word_evidence_for_cue(project, cue) if project is not None else []
        item = {
            "cue_id": cue.id,
            "start_ms": cue.start_ms,
            "end_ms": cue.end_ms,
            "duration_ms": cue.end_ms - cue.start_ms,
            "speaker": cue.speaker_id,
            "text": cue.text,
            "context_prev": prev_text[:24],
            "context_next": next_text[:24],
        }
        if cue.id in following_gaps:
            item["gap_to_next_cue_ms"] = int(following_gaps[cue.id])
        hints = pause_hints_for_cue(cue, words)
        if hints:
            item["pause_hints"] = hints
        items.append(item)
    return {
        "cues": items,
        "rule": "只返回 JSON。action=keep 的 cue 可省略 split/space 字段。",
    }


def refine_cues_with_llm(
    cues: Sequence[StudioCue],
    *,
    project: SubtitleProject | None = None,
    runtime_settings: Mapping[str, Any] | None = None,
    ai_service: str = "",
    model: str = "",
    cancel_check: Callable[[], bool] | None = None,
    provider_post: Callable[..., str] | None = None,
    batch_size: int = 40,
) -> RefineOutcome:
    """对给定 cue 执行 LLM 断句/节奏优化。失败抛出；拒绝项计入 rejected。"""
    from .ai_providers import provider_for_stage

    settings = dict(runtime_settings or {})
    if not settings.get("models"):
        from .settings import load_runtime_settings
        loaded = load_runtime_settings()
        settings = loaded[0] if isinstance(loaded, tuple) else loaded
    if ai_service or model:
        settings = dict(settings)
        models = dict(settings.get("models") or {})
        polish = dict(models.get("polish") or {})
        if ai_service:
            polish["service"] = ai_service
        if model:
            polish["model"] = model
        models["polish"] = polish
        settings["models"] = models
    provider = provider_for_stage(settings, "polish", sender=provider_post)

    by_id = {cue.id: cue for cue in cues}
    ordered = sorted(cues, key=lambda item: item.start_ms)
    neighbors: dict[str, tuple[str, str]] = {}
    following_gaps: dict[str, int] = {}
    for index, cue in enumerate(ordered):
        prev_text = ordered[index - 1].text if index > 0 else ""
        next_text = ordered[index + 1].text if index + 1 < len(ordered) else ""
        neighbors[cue.id] = (prev_text, next_text)
        if index + 1 < len(ordered):
            following_gaps[cue.id] = ordered[index + 1].start_ms - cue.end_ms

    outcome = RefineOutcome()
    for group in _batch(ordered, batch_size):
        if cancel_check and cancel_check():
            outcome.llm_status = "cancelled"
            return outcome
        payload = refine_payload(
            group, neighbors=neighbors, project=project, following_gaps=following_gaps
        )
        content = provider.complete(
            [
                {"role": "system", "content": REFINE_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            max_tokens=6000,
            temperature=0.1,
            timeout=(15, 180),
            enable_thinking=False,
            response_format={"type": "json_object"},
            stage="sentence_refine",
            json_schema=REFINE_SCHEMA,
            cancel_check=cancel_check,
        )
        rows = _parse_results(content)
        seen: set[str] = set()
        for row in rows:
            cue_id = str(row.get("cue_id") or "")
            cue = by_id.get(cue_id)
            if cue is None or cue_id in seen:
                outcome.rejected += 1
                continue
            seen.add(cue_id)
            action = validate_action(cue.text, row)
            if action is None:
                outcome.rejected += 1
                continue
            outcome.actions.append(action)
    return outcome


def _parse_results(content: str) -> list[dict]:
    text = str(content or "").strip()
    try:
        payload = json.loads(text)
    except ValueError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return []
        try:
            payload = json.loads(text[start:end + 1])
        except ValueError:
            return []
    if isinstance(payload, dict) and isinstance(payload.get("results"), list):
        return [row for row in payload["results"] if isinstance(row, dict)]
    return []
