"""Stage-9-only contract. Never validate human edits against ASR.

Offsets count Unicode code points matched by text_rules.content_exact, not
UTF-16 units, graphemes or raw string length. All other source characters are
preserved by local reconstruction.
"""
from __future__ import annotations
from bisect import bisect_right
from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any

from ..diagnostics.event_bridge import validation

CONTRACT_VERSION = "grouping-source-contract-v1"


class GroupingContractError(ValueError):
    def __init__(self, message, *, category="grouping_data_inconsistent", details=None):
        super().__init__(message)
        self.category = category
        self.details = details or {}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _field(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def _time(value):
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except (OverflowError, ValueError):
        valid = False
    if not valid:
        raise GroupingContractError("来源或字幕时间不是有限数字。", category="invalid_time")
    return float(value)


@dataclass(frozen=True)
class GroupingSourceRow:
    source_id: Any
    start: float
    end: float
    text: str
    speaker: str
    words: tuple[tuple[float, float, str], ...] = ()
    timing_locked: bool = False
    word_evidence_sha256: str = ""
    audible_basis: str = ""


@dataclass(frozen=True)
class GroupingSourceSnapshot:
    rows: tuple[GroupingSourceRow, ...]
    job_id: str = ""
    batch_id: str = ""
    version: str = CONTRACT_VERSION

    @property
    def fingerprint(self):
        return _hash([(row.source_id, row.start, row.end, row.text, row.speaker,
                       row.words, row.timing_locked, row.word_evidence_sha256, row.audible_basis) for row in self.rows])

    @property
    def source_text(self):
        return "".join(row.text for row in self.rows)

    def identity(self):
        return {"contract_version": self.version, "job_id": self.job_id,
                "batch_id": self.batch_id, "source_sha256": self.fingerprint,
                "source_ids": [row.source_id for row in self.rows],
                "index_unit": "content_exact_unicode_codepoints",
                "time_domain": "source_seconds"}

    def require_current(self, rows):
        if capture_grouping_source(rows).fingerprint != self.fingerprint:
            raise GroupingContractError("断句来源已变化；过期候选不能覆盖新的来源。",
                                        category="stale_source")


def runtime_task_binding(context):
    """A non-secret identity of the local destination, not an AI-returned ID."""
    return _hash([str(getattr(context, "job_id", "")),
                  str(getattr(context, "media_index", "")),
                  str(getattr(context, "media_path", "")),
                  str(getattr(context, "studio_project_path", ""))])


def capture_grouping_source(rows, *, job_id="", batch_id=""):
    captured, ids = [], set()
    for index, row in enumerate(rows):
        source_id = _field(row, "segment_id", _field(row, "id", index))
        if isinstance(source_id, bool) or not isinstance(source_id, (str, int)) or source_id in ids:
            raise GroupingContractError("断句来源 ID 缺失、重复或类型错误。", category="source_identity")
        ids.add(source_id)
        text = _field(row, "text")
        if not isinstance(text, str) or not text.strip():
            raise GroupingContractError("断句来源正文为空或类型错误。", category="source_text")
        start, end = _time(_field(row, "start")), _time(_field(row, "end"))
        if start < 0 or end <= start:
            raise GroupingContractError("断句来源句级时间无效。", category="invalid_time")
        speaker = _field(row, "speaker", "S00") or "S00"
        if not isinstance(speaker, str):
            raise GroupingContractError("断句来源说话人类型错误。", category="source_identity")
        words = []
        raw_words = tuple(_field(row, "words", ()) or ())
        word_identity = [(repr(_field(word, "start")), repr(_field(word, "end")),
                          repr(_field(word, "text")), repr(_field(word, "probability")))
                         for word in raw_words]
        for word in raw_words:
            a, b = _field(word, "start"), _field(word, "end")
            word_text = _field(word, "text", "")
            try:
                valid = _time(a) >= 0 and _time(b) > _time(a) and isinstance(word_text, str)
            except GroupingContractError:
                valid = False
            if valid:
                words.append((float(a), float(b), word_text))
        arbitration = _field(row, "caption_arbitration", {}) or {}
        basis = (arbitration.get("word_timing") or {}).get("basis", "")
        audible_basis = ("independent_acoustic_verification" if arbitration.get("acoustic_verified") is True
                         else basis if words and basis in {"provider_words", "aligner_words"} else "")
        captured.append(GroupingSourceRow(source_id, start, end, text, speaker,
            tuple(words), bool(_field(row, "timing_locked", False)), _hash(word_identity), audible_basis))
    return GroupingSourceSnapshot(tuple(captured), str(job_id or ""), str(batch_id or ""))


@validation("grouping.speaker_text_order_and_source_time")
def validate_grouping_result(source, cues, *, minimum_seconds=.35,
                             protected_after_source_ids=(), protect_all_source_boundaries=False):
    """Read-only conservation, ownership and source-seconds checks.

    Normal simultaneous speech is allowed. Readability may extend a short cue
    to its existing minimum duration; arbitrary other-source times fail.
    """
    from ..providers.asr_provider_snapshot import strip_boundary_space, _boundary_space
    from .segmentation_profiles import current_profile
    long_pause=current_profile().source_contiguity_max_gap
    snapshot = source if isinstance(source, GroupingSourceSnapshot) else capture_grouping_source(source)
    groups = {}
    positions = {row.source_id: index for index, row in enumerate(snapshot.rows)}
    protected = set(protected_after_source_ids)
    for row in snapshot.rows:
        groups.setdefault(row.speaker, []).append(row)
    output = {speaker: [] for speaker in groups}
    for cue in cues:
        speaker = _field(cue, "speaker", "S00") or "S00"
        if speaker not in output:
            raise GroupingContractError("断句候选引用了未知说话人。", category="source_identity")
        output[speaker].append(cue)
    for speaker, rows in groups.items():
        text = "".join(row.text for row in rows)
        ends, running = [], 0
        for row in rows:
            running += len(row.text)
            ends.append(running)
        cursor = 0
        for cue in output[speaker]:
            value = _field(cue, "text")
            if not isinstance(value, str):
                raise GroupingContractError("断句候选正文类型错误。", category="source_text")
            core = strip_boundary_space(value)
            if not core:
                raise GroupingContractError("断句候选包含空字幕。", category="source_text")
            while cursor < len(text) and _boundary_space(text[cursor]):
                cursor += 1
            left, right = cursor, cursor + len(core)
            if not text.startswith(core, cursor):
                mismatch = next((i for i, (expected, actual) in enumerate(zip(text[cursor:], core))
                                 if expected != actual), max(0, len(text) - cursor))
                source_index = bisect_right(ends, cursor + mismatch)
                raise GroupingContractError("断句未保持每个说话人的完整来源正文与顺序。",
                    category="text_mutation_rejected", details=dict(speaker=speaker,
                        source_id=rows[source_index].source_id if source_index < len(rows) else None,
                        speaker_char_offset=cursor + mismatch,
                        expected=text[cursor + mismatch:cursor + mismatch + 12],
                        actual=core[mismatch:mismatch + 12]))
            cursor = right
            owners = rows[bisect_right(ends, left):bisect_right(ends, right - 1) + 1]
            start, end = _time(_field(cue, "start")), _time(_field(cue, "end"))
            if not owners or start < 0 or end <= start:
                raise GroupingContractError("断句候选句级时间无效。", category="invalid_time")
            for left_owner, right_owner in zip(owners, owners[1:]):
                if (protect_all_source_boundaries or left_owner.source_id in protected
                        or positions[right_owner.source_id] != positions[left_owner.source_id] + 1
                        or right_owner.start - left_owner.end > long_pause):
                    raise GroupingContractError("断句跨过了受保护的来源或说话人交接边界。",
                                                category="protected_boundary")
            # Raw word evidence can itself be stale or in another time domain.
            # It participates in source identity but cannot widen the trusted
            # sentence envelope; reject and retain source sentences instead.
            earliest = min(row.start for row in owners)
            latest = max(row.end for row in owners)
            if start < earliest - .05 or start > latest + .05 or end > max(latest, start + minimum_seconds) + .05:
                raise GroupingContractError("断句候选时间超出其实际来源范围。", category="source_time_mismatch")
        while cursor < len(text) and _boundary_space(text[cursor]):
            cursor += 1
        if cursor != len(text):
            raise GroupingContractError("断句未覆盖完整来源正文。", category="text_mutation_rejected")
    return True


def attach_grouping_spans(source,cues):
    """Persist exact source slices after validation; never fuzzy-compare spaces."""
    from ..providers.asr_provider_snapshot import strip_boundary_space,_boundary_space
    from .segmentation_profiles import task_language_tag,graphemes
    snapshot=source if isinstance(source,GroupingSourceSnapshot) else capture_grouping_source(source)
    validate_grouping_result(snapshot,cues)
    groups, output_by_speaker = {}, {}
    source_order = {row.source_id: index for index, row in enumerate(snapshot.rows)}
    for row in snapshot.rows:
        groups.setdefault(row.speaker, []).append(row)
    for cue in cues:
        output_by_speaker.setdefault(_field(cue, 'speaker', 'S00') or 'S00', []).append(cue)
    for speaker, rows in groups.items():
        output = output_by_speaker.get(speaker, ())
        text=''.join(row.text for row in rows)
        offsets, ends, allowed, position = [], [], {0}, 0
        for row in rows:
            end = position + len(row.text)
            offsets.append((position, end, row))
            ends.append(end)
            allowed.update(position + b for _, b, _ in graphemes(row.text))
            position = end
        cursor=0
        for cue in output:
            begin=cursor
            while cursor<len(text) and _boundary_space(text[cursor]):cursor+=1
            core=strip_boundary_space(_field(cue,'text',''))
            if not text.startswith(core,cursor):raise GroupingContractError('原文跨度不匹配。',category='source_span_mismatch')
            end=cursor+len(core)
            while end<len(text) and _boundary_space(text[end]):end+=1
            if begin not in allowed or end not in allowed:
                raise GroupingContractError('断句切入字符簇内部。',category='grapheme_boundary')
            parts=[]
            for a,b,row in offsets[bisect_right(ends, begin):bisect_right(ends, end - 1) + 1]:
                lo,hi=max(begin,a),min(end,b)
                if lo<hi:
                    raw=row.text[lo-a:hi-a]
                    parts.append(dict(source_id=row.source_id,char_start=lo-a,char_end=hi-a,
                        raw_text=raw,index_unit='python_unicode_codepoint',source_time=[row.start,row.end],
                        speaker_id=row.speaker,source_order=source_order[row.source_id],
                        audible=bool(row.audible_basis and strip_boundary_space(raw)), audible_basis=row.audible_basis))
            cue.source_spans=parts
            cue.segmentation_language=task_language_tag()
            cue.timing_basis=getattr(cue,'timing_basis','source_envelope_and_existing_word_evidence')
            cursor=end
        if cursor!=len(text):raise GroupingContractError('原文跨度没有完整覆盖输入。',category='source_span_coverage')
    return cues


def grouped_result_is_valid(source, cues, **kwargs):
    try:
        return validate_grouping_result(source, cues, **kwargs)
    except (GroupingContractError, TypeError, AttributeError, KeyError):
        return False


def _unique_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise GroupingContractError("断句 JSON 包含重复字段。", category="format_mismatch")
        value[key] = item
    return value


@validation("grouping.boundary_schema_range")
def validate_boundary_offsets(boundaries, total):
    if (not isinstance(boundaries, list) or not boundaries or len(boundaries) > total
            or any(type(item) is not int for item in boundaries)):
        raise GroupingContractError("断句 boundaries 必须是非空整数数组。", category="boundary_schema")
    if boundaries != sorted(set(boundaries)) or boundaries[0] <= 0 or boundaries[-1] != total:
        raise GroupingContractError("断句 boundaries 必须递增、合法且覆盖全文终点。", category="boundary_range")
    return boundaries


@validation("grouping.independent_length_and_semantic_quality")
def assess_grouping_boundaries(source_text, boundaries, *, quality=None):
    """Data validity and readable segmentation are deliberately separate gates."""
    from .grouping_quality import BoundaryQuality
    evaluator = quality if quality is not None else BoundaryQuality(source_text)
    if evaluator.index.text != source_text:
        raise GroupingContractError("质量校验的正文与索引来源不一致。", category="stale_source")
    return evaluator.inspect(boundaries)


def _complete_closing_boundary(boundaries, total, closing_added):
    """2026-10-18 (日常 19): with fewer cuts the model sometimes stops at its
    last cut and leaves out the closing total_length. The end of the text is
    always a boundary; every other check still applies."""
    if (isinstance(boundaries, list) and boundaries and all(type(item) is int for item in boundaries)
            and boundaries == sorted(set(boundaries)) and boundaries[0] > 0 and boundaries[-1] < total):
        if closing_added is not None:
            closing_added(total)
        return [*boundaries, total]
    return boundaries


def _boundaries_from_bars(segmented, source_text):
    """Cuts at the bars of a copy compared by content characters (Japanese prompt)."""
    from .text_rules import display_length, content_exact
    if content_exact(segmented.replace("|", "")) != content_exact(source_text):
        raise GroupingContractError("segmented_text 改动、遗漏或混入了来源正文。",
                                    category="text_mutation_rejected")
    # Offsets count content characters only, so a copy that differs in
    # spaces/punctuation, or a stray leading, trailing or doubled bar, gives
    # the same cuts (日语模型数错 offset，照抄加竖线更可靠)。
    boundaries, running = [], 0
    for piece in segmented.split("|"):
        running += display_length(piece)
        if running and running not in boundaries:
            boundaries.append(running)
    return boundaries


@validation("grouping.json_and_source_equivalence")
def parse_grouping_response(content, source_text, *, bars_win=False, closing_added=None):
    """Accept complete JSON; a whole fenced object/numeric array is legacy.

    Never extract arbitrary objects from prose/error pages, or prefer one of
    two contradictory representations before local quality repairs.

    ``bars_win`` (2026-10-18, the Japanese prompt, which tells the model that
    the bars of segmented_text decide): the copy is compared by content
    characters and boundaries that disagree with the bars are not used.
    ``closing_added(total)`` is told when a missing closing boundary is added.
    """
    from .text_rules import display_length, content_exact
    if not isinstance(content, str) or not content.strip():
        raise GroupingContractError("断句响应为空或类型错误。", category="empty_response")
    total = display_length(source_text)
    if total != len(content_exact(source_text)):
        raise GroupingContractError("来源字形归一化改变了索引长度；仅可使用原语音段边界。",
                                    category="index_unit_mismatch")
    if len(content.encode("utf-8")) > min(1024 * 1024, max(4096, len(source_text.encode("utf-8")) * 4 + total * 24)):
        raise GroupingContractError("断句响应超过本批合理大小。", category="response_too_large")
    raw = content.lstrip("\ufeff").strip()
    fence = chr(96) * 3
    if raw.startswith(fence) and raw.endswith(fence):
        lines = raw.splitlines()
        if lines[0].strip().lower() not in (fence, fence + "json") or lines[-1].strip() != fence:
            raise GroupingContractError("断句响应外层格式不完整。", category="parse_failure")
        raw = "\n".join(lines[1:-1]).strip()
    try:
        returned = json.loads(raw, object_pairs_hook=_unique_pairs,
                              parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (ValueError, TypeError) as exc:
        if isinstance(exc, GroupingContractError):
            raise
        raise GroupingContractError("断句 JSON 必须是完整响应，不能混入解释、错误页或尾随内容。",
                                    category="parse_failure") from exc
    if isinstance(returned, list):
        returned = {"boundaries": returned}
    if not isinstance(returned, dict) or not returned or set(returned) - {"boundaries", "segmented_text"}:
        raise GroupingContractError("断句 JSON 字段不符合协议。", category="format_mismatch")
    boundaries = returned.get("boundaries")
    if bars_win and isinstance(returned.get("segmented_text"), str) and returned["segmented_text"].strip():
        boundaries = _boundaries_from_bars(returned["segmented_text"], source_text)
        validate_boundary_offsets(boundaries, total)
        return list(boundaries), returned
    boundaries = _complete_closing_boundary(boundaries, total, closing_added)
    if "boundaries" in returned:
        validate_boundary_offsets(boundaries, total)
    if "segmented_text" in returned:
        segmented = returned["segmented_text"]
        if not isinstance(segmented, str) or not segmented:
            raise GroupingContractError("segmented_text 必须是完整非空正文。", category="format_mismatch")
        pieces = segmented.split("|")
        if any(not piece or display_length(piece) <= 0 for piece in pieces) or "".join(pieces) != source_text:
            raise GroupingContractError("segmented_text 改动、遗漏或混入了来源正文。",
                                        category="text_mutation_rejected")
        legacy, running = [], 0
        for piece in pieces:
            running += display_length(piece)
            legacy.append(running)
        validate_boundary_offsets(legacy, total)
        if boundaries is not None and boundaries != legacy:
            raise GroupingContractError("boundaries 与 segmented_text 相互矛盾。",
                                        category="conflicting_representations")
        boundaries = legacy
    validate_boundary_offsets(boundaries, total)
    return list(boundaries), returned

