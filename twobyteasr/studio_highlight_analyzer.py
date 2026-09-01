"""Two-pass livestream highlight discovery: local candidates, then LLM rank."""

from __future__ import annotations

import json
import re
import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .ai_providers import provider_for_stage
from .studio_danmaku import (
    DanmakuDocument,
    DanmakuWindow,
    aggregate_danmaku,
    local_spike_windows,
    parse_danmaku_xml,
)
from .studio_edit_sequence import HighlightCandidate
from .studio_project import StudioCue, SubtitleProject, analysis_transcript_cues


GENERIC_SYSTEM_PROMPT = """你是录播切片编辑。只对本地分析器召回的窗口排序，不得从整场录播盲找。
不要使用音量、响度或字幕字数作为高能信号。判断 setup/payoff、反转、搞笑、失误、clutch、强情绪、争论、故事节点、主播反应和聊天反应。
先用字幕和弹幕说明窗口里实际发生了什么、为什么值得剪，再给出包含铺垫、爆点和收尾的完整建议范围。title 必须描述事件本身，不要写“搞笑反应高峰”等内部分类名。
只返回 JSON。每个 candidate 必须包含 start_ms、end_ms、score(0-100)、grade、title、hook、reason、danmaku_evidence、subtitle_evidence、edit_direction、subtitle_emphasis、risk_notes、category。
grade 只能是强烈推荐、推荐、可考虑；category 只能是 funny、chaos、reaction、story、clutch、emotional、tutorial、other。
不得让所有候选同分，不得发明窗口摘要中不存在的证据。
"""

PREFERRED_SKILL_FOLDERS = (
    "livestream-clip-finder",
    "light-danmaku-clip-ranker",
)
SKILL_SEARCH_NAMES = (
    "SKILL.md",
    "livestream-clip/SKILL.md",
    "live-clip/SKILL.md",
    "highlight/SKILL.md",
)


@dataclass(frozen=True)
class HighlightSkillAdapter:
    path: str = ""
    prompt: str = ""
    found: bool = False

    @classmethod
    def discover(cls, roots: Iterable[str | Path] | None = None) -> "HighlightSkillAdapter":
        preferred: list[Path] = []
        fallback: list[Path] = []
        for root in roots or _default_skill_roots():
            base = Path(root)
            if not base.exists():
                continue
            for name in PREFERRED_SKILL_FOLDERS:
                preferred.append(base / name / "SKILL.md")
                preferred.append(base / "skills" / name / "SKILL.md")
            for name in SKILL_SEARCH_NAMES:
                fallback.append(base / name)
            if base.name.lower() in {"skills", "skill"} and base.is_dir():
                for child in base.iterdir():
                    if child.is_dir():
                        fallback.append(child / "SKILL.md")
        prompts: list[str] = []
        paths: list[str] = []
        seen: set[str] = set()
        for path in preferred + fallback:
            if not path.is_file():
                continue
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if _looks_like_clip_skill(text, path):
                paths.append(key)
                prompts.append(f"# {path.parent.name}\n{text[:7000]}")
            preferred_hit = sum(
                1 for item in paths
                if "livestream-clip-finder" in item or "light-danmaku-clip-ranker" in item
            )
            if preferred_hit >= 2:
                break
        if not prompts:
            return cls()
        return cls(path=" | ".join(paths), prompt="\n\n".join(prompts), found=True)


def _default_skill_roots() -> list[Path]:
    home = Path.home()
    project = Path(__file__).resolve().parents[1]
    return [
        project / ".agents" / "skills",
        home / ".agents" / "skills",
        home / ".grok" / "skills",
        home / ".claude" / "skills",
        home / ".codex" / "skills",
        home / ".cursor" / "skills",
        home / "Desktop",
    ]


def _looks_like_clip_skill(text: str, path: Path | None = None) -> bool:
    name = (path.parent.name if path is not None else "").casefold()
    if name in {item.casefold() for item in PREFERRED_SKILL_FOLDERS}:
        return True
    if "title" in name or "标题" in name:
        return False
    lowered = text.casefold()
    if "生成标题" in text or "bilibili-title" in lowered:
        return False
    needles = ("切片候选", "高能时间轴", "爆点", "livestream clip", "highlight clip", "danmaku high-energy")
    return any(item.casefold() in lowered for item in needles)


@dataclass
class LocalCandidate:
    start_ms: int
    end_ms: int
    score: float
    reasons: list[str]
    danmaku: DanmakuWindow | None = None
    quotes: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.quotes is None:
            self.quotes = []


def highlight_transcript_project(project: SubtitleProject) -> SubtitleProject:
    """Prefer the non-destructive fast transcript when Clip Assistant has one."""
    analysis_cues = analysis_transcript_cues(project)
    if not analysis_cues:
        return project
    view = copy.deepcopy(project)
    view.cues = analysis_cues
    return view


def _speaker_name(project: SubtitleProject, speaker_id: str) -> str:
    for speaker in project.speakers:
        if speaker.id == speaker_id:
            return speaker.name or speaker.id
    return speaker_id


def _cues_in_range(cues: list[StudioCue], start_ms: int, end_ms: int) -> list[StudioCue]:
    return [cue for cue in cues if cue.end_ms > start_ms and cue.start_ms < end_ms]


def transcript_window(project: SubtitleProject, start_ms: int, end_ms: int, *, limit: int = 24) -> str:
    lines: list[str] = []
    for cue in _cues_in_range(project.cues, start_ms, end_ms)[:limit]:
        name = _speaker_name(project, cue.speaker_id)
        lines.append(f"{name}: {cue.text.strip()}")
    return "\n".join(lines)


def expand_candidate_context(
    project: SubtitleProject,
    signal_in_ms: int,
    signal_out_ms: int,
    *,
    pad_ms: int = 45_000,
    min_ms: int = 30_000,
    max_ms: int = 180_000,
) -> tuple[int, int]:
    """Expand a short signal window to a cue-aligned editorial range."""
    duration = max(int(project.media.duration_ms or 0), max((cue.end_ms for cue in project.cues), default=0))
    signal_in = max(0, int(signal_in_ms))
    signal_out = max(signal_in + 1, int(signal_out_ms))
    start = max(0, signal_in - max(0, int(pad_ms)))
    end = min(duration or signal_out + pad_ms, signal_out + max(0, int(pad_ms)))
    nearby = _cues_in_range(project.cues, start, end)
    if nearby:
        start = max(0, min(start, nearby[0].start_ms))
        end = max(end, nearby[-1].end_ms)
    if end - start < min_ms:
        missing = min_ms - (end - start)
        start = max(0, start - missing // 2)
        end = min(duration or end + missing, end + (missing - (signal_in - start)))
        if end - start < min_ms and duration:
            start = max(0, end - min_ms)
    if end - start > max_ms:
        center = (signal_in + signal_out) // 2
        start = max(0, center - max_ms // 2)
        end = min(duration or start + max_ms, start + max_ms)
        start = max(0, end - max_ms)
    return int(start), int(max(start + 1, end))


def signal_context_range(
    project: SubtitleProject,
    signal_in_ms: int,
    signal_out_ms: int,
    *,
    pad_ms: int = 45_000,
) -> tuple[int, int]:
    """Broad evidence window retained separately from the edit recommendation."""
    duration = max(
        int(project.media.duration_ms or 0),
        max((cue.end_ms for cue in project.cues), default=0),
    )
    start = max(0, int(signal_in_ms) - max(30_000, int(pad_ms)))
    end = int(signal_out_ms) + max(30_000, int(pad_ms))
    if duration:
        end = min(duration, end)
    return start, max(start + 1, end)


def subtitle_density_windows(project: SubtitleProject, window_ms: int = 10000) -> list[tuple[int, int, int]]:
    if window_ms <= 0:
        return []
    duration = max((cue.end_ms for cue in project.cues), default=0)
    duration = max(duration, int(project.media.duration_ms or 0))
    last = max(0, duration // window_ms)
    buckets = [0] * (last + 1)
    for cue in project.cues:
        index = min(last, max(0, cue.start_ms // window_ms))
        buckets[index] += max(1, len(cue.text.strip()))
    return [
        (index * window_ms, (index + 1) * window_ms, count)
        for index, count in enumerate(buckets)
    ]


def conversation_boundaries(project: SubtitleProject, *, gap_ms: int = 2500) -> list[int]:
    marks = [0]
    previous = None
    for cue in sorted(project.cues, key=lambda item: item.start_ms):
        if previous is not None:
            if cue.start_ms - previous.end_ms >= gap_ms or cue.speaker_id != previous.speaker_id:
                marks.append(cue.start_ms)
        previous = cue
    return marks


def discover_local_candidates(
    project: SubtitleProject,
    danmaku: DanmakuDocument | None,
    *,
    window_ms: int = 10000,
    top_k: int = 50,
) -> list[LocalCandidate]:
    scored: dict[int, LocalCandidate] = {}

    def bump(start: int, end: int, score: float, reason: str, window: DanmakuWindow | None = None, quotes: list[str] | None = None) -> None:
        bucket = max(0, int(start) // 5000 * 5000)
        span = max(10000, min(30000, int(end) - int(start)))
        key = bucket
        current = scored.get(key)
        if current is None:
            scored[key] = LocalCandidate(bucket, bucket + span, score, [reason], window, list(quotes or []))
            return
        current.score = max(current.score, score)
        current.end_ms = max(current.end_ms, bucket + span)
        if reason not in current.reasons:
            current.reasons.append(reason)
        if quotes:
            current.quotes.extend(quotes)

    if danmaku is not None and danmaku.events:
        # The bundled livestream-clip-finder algorithm uses 10-30 second
        # windows and a nearby-window baseline. Long recordings use 30s.
        analysis_window = 30000 if danmaku.duration_ms >= 45 * 60 * 1000 else max(10000, min(30000, window_ms))
        windows = aggregate_danmaku(danmaku, window_ms=analysis_window, context=1)
        ranked_windows = local_spike_windows(windows, min_spike=1.25, top_k=top_k)
        max_raw = max((item.raw_score for item in ranked_windows), default=1.0)
        for rank, window in enumerate(ranked_windows):
            if not window.effective_count:
                continue
            evidence = [
                f"有效弹幕 {window.effective_count}/{window.count} 条，密度 {window.spike:.1f}×（基线 {window.baseline:.1f}）"
            ]
            if window.funny_hits:
                evidence.append(f"搞笑反应 {window.funny_hits} 条")
            if window.chaos_hits:
                evidence.append(f"惊讶/混乱 {window.chaos_hits} 条")
            if window.keywords:
                evidence.append("关键词：" + "、".join(window.keywords[:5]))
            if window.promotional_hits:
                evidence.append(f"推广/固定话术 {window.promotional_hits} 条（已过滤）")
            if window.routine_hits:
                evidence.append(f"例行告别话术 {window.routine_hits} 条（已过滤）")
            relative = window.raw_score / max(1.0, max_raw)
            rank_penalty = min(0.12, rank * 0.006)
            score = max(0.45, min(0.96, 0.50 + relative * 0.46 - rank_penalty))
            bump(
                window.start_ms,
                window.end_ms,
                score,
                "；".join(evidence),
                window,
                window.representative_comments,
            )
    else:
        # Subtitle-only recall uses semantic/emotional cues and conversation
        # boundaries. Raw subtitle density is intentionally not a signal.
        semantic = re.compile(r"(翻车|反杀|笑死|不是吧|卧槽|抽卡|boss|失误|赢了|寄了|离谱|破防|逆天|没想到|竟然|完了|成功了)", re.I)
        for cue in project.cues:
            match = semantic.search(cue.text)
            expressive = cue.text.count("！") + cue.text.count("!") + cue.text.count("？") + cue.text.count("?")
            if match or expressive >= 2:
                score = min(0.82, 0.55 + expressive * 0.04 + (0.12 if match else 0.0))
                bump(max(0, cue.start_ms - 5000), cue.end_ms + 8000, score, f"字幕语义：{cue.text[:28]}", quotes=[cue.text])
        if not scored:
            for start in conversation_boundaries(project)[1:top_k + 1]:
                bump(max(0, start - 5000), start + 10000, 0.42, "对话场景切换")

    ranked = sorted(scored.values(), key=lambda item: (item.score, -item.start_ms), reverse=True)
    return ranked[:top_k]


def _format_clock(ms: int) -> str:
    seconds = max(0, int(ms)) // 1000
    minutes, sec = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{sec:02d}"
    return f"{minutes:02d}:{sec:02d}"


def window_payload(
    project: SubtitleProject,
    candidate: LocalCandidate,
    *,
    pad_ms: int = 45000,
) -> dict[str, Any]:
    start = max(0, candidate.start_ms - pad_ms)
    end = candidate.end_ms + pad_ms
    danmaku = candidate.danmaku
    payload = {
        "time": f"{_format_clock(start)}–{_format_clock(end)}",
        "source_in_hint": candidate.start_ms / 1000.0,
        "source_out_hint": candidate.end_ms / 1000.0,
        "local_score": round(candidate.score, 3),
        "reasons": candidate.reasons[:6],
        "transcript": transcript_window(project, start, end),
    }
    if danmaku is not None:
        payload["danmaku"] = {
            "count": danmaku.count,
            "usable_count": danmaku.effective_count,
            "baseline": round(danmaku.baseline, 2),
            "spike": round(danmaku.spike, 2),
            "funny_hits": danmaku.funny_hits,
            "chaos_hits": danmaku.chaos_hits,
            "keywords": danmaku.keywords[:8],
            "representative_comments": danmaku.representative_comments[:4],
            "promotional_hits": danmaku.promotional_hits,
            "routine_hits": danmaku.routine_hits,
            "top": [{"text": text, "n": n} for text, n in danmaku.top_texts[:6]],
            "reactions": danmaku.reactions,
        }
    if candidate.quotes:
        payload["quotes"] = candidate.quotes[:6]
    return payload


def _danmaku_signal(window: DanmakuWindow | None) -> dict[str, Any]:
    if window is None:
        return {}
    return {
        "peak": window.effective_count,
        "raw_count": window.count,
        "baseline": round(window.baseline, 2),
        "spike": round(window.spike, 2),
        "funny_hits": window.funny_hits,
        "chaos_hits": window.chaos_hits,
        "keywords": list(window.keywords[:8]),
        "promotional_hits": window.promotional_hits,
        "routine_hits": window.routine_hits,
    }


def _danmaku_evidence(window: DanmakuWindow | None) -> list[str]:
    if window is None:
        return []
    evidence = [
        f"有效弹幕 {window.effective_count}/{window.count} 条，密度 {window.spike:.1f}×（基线 {window.baseline:.1f}）"
    ]
    if window.funny_hits:
        evidence.append(f"搞笑反应 {window.funny_hits} 条")
    if window.chaos_hits:
        evidence.append(f"惊讶/混乱 {window.chaos_hits} 条")
    if window.promotional_hits:
        evidence.append(f"推广/固定话术 {window.promotional_hits} 条（已过滤）")
    if window.routine_hits:
        evidence.append(f"例行告别话术 {window.routine_hits} 条（已过滤）")
    return evidence


def _local_candidate_title(candidate: LocalCandidate, index: int, project: SubtitleProject | None = None) -> str:
    """Produce an honest, scannable title before an LLM has ranked the window."""
    if project is not None:
        for line in transcript_window(project, candidate.start_ms, candidate.end_ms, limit=6).splitlines():
            clean = re.sub(r"^[^:：]{1,20}[:：]\s*", "", line).strip()
            visible = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", clean)
            if len(set(visible)) >= 4:
                return clean[:32]
    window = candidate.danmaku
    if window is not None:
        if window.funny_hits and window.funny_hits >= window.chaos_hits:
            signal = "搞笑反应高峰"
        elif window.chaos_hits:
            signal = "惊讶/混乱高峰"
        else:
            signal = "弹幕密度高峰"
        keywords = []
        for keyword in window.keywords:
            clean = re.sub(r"\s+", "", str(keyword))
            if len(clean) < 2 or len(set(clean)) < 2:
                continue
            keywords.append(clean[:10])
            if len(keywords) >= 2:
                break
        # If no readable transcript can name the actual event, keep an honest
        # signal label instead of inventing context. Normal transcript-backed
        # projects return above with an event/quote title.
        return signal + (f" · {' / '.join(keywords)}" if keywords else "")
    for quote in candidate.quotes:
        clean = re.sub(r"\s+", " ", str(quote)).strip()
        visible = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", clean)
        if len(set(visible)) >= 3:
            return clean[:28]
    return candidate.reasons[0][:28] if candidate.reasons else f"候选 {index + 1}"


def _local_candidate_reason(candidate: LocalCandidate) -> str:
    if candidate.danmaku is not None:
        return "这里出现明显的观众反应峰值，值得结合字幕检查触发点，并保留爆点前后的铺垫与收尾。"
    return "；".join(candidate.reasons[:3])


def parse_highlight_payload(content: str, fallback: list[LocalCandidate]) -> list[HighlightCandidate]:
    text = str(content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        payload = json.loads(match.group(0)) if match else {}
    rows = payload.get("candidates", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        rows = []
    results: list[HighlightCandidate] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            continue
        try:
            source_in = float(row.get("source_in", row.get("start_ms", row.get("source_in_ms", 0))) or 0)
            source_out = float(row.get("source_out", row.get("end_ms", row.get("source_out_ms", 0))) or 0)
        except (TypeError, ValueError):
            continue
        if source_in > 1000 and source_out > 1000:
            source_in_ms = int(source_in)
            source_out_ms = int(source_out)
        else:
            source_in_ms = int(source_in * 1000)
            source_out_ms = int(source_out * 1000)
        if source_out_ms - source_in_ms < 1000:
            continue
        try:
            score_value = float(row.get("score") or 60.0)
        except (TypeError, ValueError):
            score_value = 60.0
        score_value = score_value / 100.0 if score_value > 1.0 else score_value
        results.append(
            HighlightCandidate(
                id=f"hl-{index:03d}-{source_in_ms}",
                title=str(row.get("title") or f"候选 {index + 1}"),
                source_in_ms=source_in_ms,
                source_out_ms=source_out_ms,
                score=max(0.0, min(1.0, score_value)),
                reason=str(row.get("reason") or ""),
                danmaku_signal=dict(row.get("danmaku_signal") or {}),
                quotes=[str(item) for item in row.get("quotes", [])],
                status="suggested",
                origin="ai",
                grade=str(row.get("grade") or ""),
                hook=str(row.get("hook") or ""),
                danmaku_evidence=[str(item) for item in row.get("danmaku_evidence", [])],
                subtitle_evidence=[str(item) for item in row.get("subtitle_evidence", [])],
                edit_direction=str(row.get("edit_direction") or ""),
                subtitle_emphasis=[str(item) for item in row.get("subtitle_emphasis", [])],
                risk_notes=[str(item) for item in row.get("risk_notes", [])],
                category=str(row.get("category") or "other"),
            )
        )
    if results:
        return results
    # Local fallback so the UI still has something if the model returns prose.
    fallback_items = []
    for index, item in enumerate(fallback[:8]):
        fallback_items.append(
            HighlightCandidate(
                id=f"hl-local-{index:03d}",
                title=_local_candidate_title(item, index),
                source_in_ms=item.start_ms,
                source_out_ms=item.end_ms,
                score=item.score,
                reason=_local_candidate_reason(item),
                quotes=item.quotes,
                danmaku_signal=_danmaku_signal(item.danmaku),
                danmaku_evidence=_danmaku_evidence(item.danmaku),
                status="suggested",
                origin="ai",
            )
        )
    return fallback_items


def merge_overlapping_candidates(
    candidates: list[HighlightCandidate],
    *,
    overlap_threshold: float = 0.45,
) -> list[HighlightCandidate]:
    """Merge near-duplicate LLM/local ranges using overlap NMS."""
    kept: list[HighlightCandidate] = []
    for candidate in sorted(candidates, key=lambda item: (item.score, -item.source_in_ms), reverse=True):
        duplicate = None
        for existing in kept:
            overlap = max(0, min(candidate.source_out_ms, existing.source_out_ms) - max(candidate.source_in_ms, existing.source_in_ms))
            shorter = max(1, min(candidate.source_out_ms - candidate.source_in_ms, existing.source_out_ms - existing.source_in_ms))
            if overlap / shorter >= overlap_threshold:
                duplicate = existing
                break
        if duplicate is None:
            kept.append(candidate)
            continue
        duplicate.source_in_ms = min(duplicate.source_in_ms, candidate.source_in_ms)
        duplicate.source_out_ms = max(duplicate.source_out_ms, candidate.source_out_ms)
        duplicate.context_in_ms = min(
            duplicate.context_in_ms or duplicate.source_in_ms,
            candidate.context_in_ms or candidate.source_in_ms,
        )
        duplicate.context_out_ms = max(
            duplicate.context_out_ms or duplicate.source_out_ms,
            candidate.context_out_ms or candidate.source_out_ms,
        )
        duplicate.danmaku_evidence = list(dict.fromkeys(duplicate.danmaku_evidence + candidate.danmaku_evidence))
        duplicate.subtitle_evidence = list(dict.fromkeys(duplicate.subtitle_evidence + candidate.subtitle_evidence))
        duplicate.quotes = list(dict.fromkeys(duplicate.quotes + candidate.quotes))
        if candidate.reason and candidate.reason not in duplicate.reason:
            duplicate.reason = "；".join(filter(None, (duplicate.reason, candidate.reason)))
    kept.sort(key=lambda item: (item.score, -item.source_in_ms), reverse=True)
    return kept


def candidates_from_local(
    project: SubtitleProject,
    locals_: list[LocalCandidate],
    *,
    limit: int,
    max_seconds: int,
) -> list[HighlightCandidate]:
    candidates: list[HighlightCandidate] = []
    for index, item in enumerate(locals_[:max(1, limit)]):
        transcript = transcript_window(project, item.start_ms, item.end_ms, limit=4).splitlines()
        source_in, source_out = expand_candidate_context(
            project,
            item.start_ms,
            min(item.end_ms, item.start_ms + max_seconds * 1000),
            max_ms=max_seconds * 1000,
        )
        context_in, context_out = signal_context_range(
            project,
            item.start_ms,
            min(item.end_ms, item.start_ms + max_seconds * 1000),
        )
        candidates.append(
            HighlightCandidate(
                id=f"hl-local-{index:03d}-{item.start_ms}",
                title=_local_candidate_title(item, index, project),
                source_in_ms=source_in,
                source_out_ms=source_out,
                signal_in_ms=item.start_ms,
                signal_out_ms=min(item.end_ms, item.start_ms + max_seconds * 1000),
                context_in_ms=context_in,
                context_out_ms=context_out,
                score=max(0.0, min(1.0, item.score)),
                reason=_local_candidate_reason(item),
                quotes=list(item.quotes),
                danmaku_signal=_danmaku_signal(item.danmaku),
                danmaku_evidence=_danmaku_evidence(item.danmaku),
                subtitle_evidence=transcript,
                status="suggested",
                origin="ai",
                category=("funny" if item.danmaku and item.danmaku.funny_hits >= item.danmaku.chaos_hits and item.danmaku.funny_hits else
                          "chaos" if item.danmaku and item.danmaku.chaos_hits else "other"),
            )
        )
    return merge_overlapping_candidates(candidates)[:limit]


def rank_candidates_with_llm(
    project: SubtitleProject,
    locals_: list[LocalCandidate],
    *,
    runtime_settings: dict | None = None,
    skill: HighlightSkillAdapter | None = None,
    target_count: int = 20,
    min_seconds: int = 30,
    max_seconds: int = 180,
    post: Callable[..., str] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[HighlightCandidate]:
    settings = runtime_settings if isinstance(runtime_settings, dict) else {}
    if not settings.get("models"):
        from .settings import load_runtime_settings

        loaded = load_runtime_settings()
        settings = loaded[0] if isinstance(loaded, tuple) else loaded
    adapter = skill or HighlightSkillAdapter.discover()
    system = GENERIC_SYSTEM_PROMPT
    windows = [window_payload(project, item) for item in locals_[:50]]
    user = {
        "goal": {"count": int(target_count), "length_seconds": [int(min_seconds), int(max_seconds)]},
        "windows": windows,
        "rule": "只返回 JSON。不要解释。",
    }
    schema = {
        "type": "object",
        "properties": {
            "candidates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "start_ms": {"type": "integer"},
                        "end_ms": {"type": "integer"},
                        "score": {"type": "number"},
                        "grade": {"type": "string"},
                        "title": {"type": "string"},
                        "hook": {"type": "string"},
                        "reason": {"type": "string"},
                        "danmaku_evidence": {"type": "array", "items": {"type": "string"}},
                        "subtitle_evidence": {"type": "array", "items": {"type": "string"}},
                        "edit_direction": {"type": "string"},
                        "subtitle_emphasis": {"type": "array", "items": {"type": "string"}},
                        "risk_notes": {"type": "array", "items": {"type": "string"}},
                        "category": {"type": "string"},
                    },
                    "required": ["start_ms", "end_ms", "score", "grade", "title", "reason", "category"],
                },
            },
        },
        "required": ["candidates"],
    }
    provider = provider_for_stage(settings, "polish", sender=post)
    content = provider.complete(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
        ],
        max_tokens=3500,
        temperature=0.2,
        timeout=(15, 120),
        enable_thinking=False,
        response_format={"type": "json_object"},
        stage="studio_highlight",
        structured_retry_system_prompt=GENERIC_SYSTEM_PROMPT,
        json_schema=schema,
        cancel_check=cancel_check,
    )
    ranked = parse_highlight_payload(content, locals_)
    for candidate in ranked:
        local = next(
            (
                item for item in locals_
                if max(0, min(candidate.source_out_ms, item.end_ms) - max(candidate.source_in_ms, item.start_ms)) > 0
            ),
            None,
        )
        if local is not None:
            candidate.signal_in_ms = local.start_ms
            candidate.signal_out_ms = local.end_ms
            candidate.context_in_ms, candidate.context_out_ms = signal_context_range(
                project, local.start_ms, local.end_ms
            )
            candidate.danmaku_signal = candidate.danmaku_signal or _danmaku_signal(local.danmaku)
            candidate.danmaku_evidence = candidate.danmaku_evidence or _danmaku_evidence(local.danmaku)
            candidate.quotes = candidate.quotes or list(local.quotes)
            if not candidate.subtitle_evidence:
                candidate.subtitle_evidence = transcript_window(project, local.start_ms, local.end_ms, limit=4).splitlines()
            if candidate.source_out_ms - candidate.source_in_ms < min_seconds * 1000:
                candidate.source_in_ms, candidate.source_out_ms = expand_candidate_context(
                    project,
                    local.start_ms,
                    local.end_ms,
                    min_ms=min_seconds * 1000,
                    max_ms=max_seconds * 1000,
                )
    wanted = max(1, int(target_count))
    duration = int(project.media.duration_ms or 0)
    if len(ranked) == 1 and duration and ranked[0].source_out_ms - ranked[0].source_in_ms > duration * 0.7:
        ranked = []
    existing = {(item.source_in_ms // 1000, item.source_out_ms // 1000) for item in ranked}
    for index, item in enumerate(locals_):
        if len(ranked) >= wanted:
            break
        key = (item.start_ms // 1000, item.end_ms // 1000)
        if key in existing:
            continue
        source_in_ms, source_out_ms = expand_candidate_context(
            project,
            item.start_ms,
            item.end_ms,
            min_ms=min_seconds * 1000,
            max_ms=max_seconds * 1000,
        )
        context_in_ms, context_out_ms = signal_context_range(
            project, item.start_ms, item.end_ms
        )
        ranked.append(
            HighlightCandidate(
                id=f"hl-local-{index:03d}",
                title=_local_candidate_title(item, index, project),
                source_in_ms=source_in_ms,
                source_out_ms=source_out_ms,
                signal_in_ms=item.start_ms,
                signal_out_ms=item.end_ms,
                context_in_ms=context_in_ms,
                context_out_ms=context_out_ms,
                score=item.score,
                reason=_local_candidate_reason(item),
                quotes=item.quotes,
                danmaku_signal=_danmaku_signal(item.danmaku),
                danmaku_evidence=_danmaku_evidence(item.danmaku),
                subtitle_evidence=transcript_window(project, item.start_ms, item.end_ms, limit=4).splitlines(),
                status="suggested",
                origin="ai",
            )
        )
        existing.add(key)
    return merge_overlapping_candidates(ranked)[:wanted]


def analyze_highlights(
    project: SubtitleProject,
    *,
    danmaku_path: str = "",
    mode: str = "subtitles_xml",
    runtime_settings: dict | None = None,
    target_count: int = 20,
    min_seconds: int = 30,
    max_seconds: int = 180,
    post: Callable[..., str] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    project = highlight_transcript_project(project)
    if cancel_check is not None and cancel_check():
        raise RuntimeError("分析已取消")
    skill = HighlightSkillAdapter.discover()
    danmaku = None
    if danmaku_path and mode in {"xml", "subtitles_xml"}:
        danmaku = parse_danmaku_xml(danmaku_path)
    if mode == "xml" and danmaku is None:
        raise ValueError("请先导入弹幕 XML")
    locals_ = discover_local_candidates(project, danmaku if mode != "subtitles" else None)
    if cancel_check is not None and cancel_check():
        raise RuntimeError("分析已取消")
    llm_status = "completed"
    llm_error = ""
    try:
        ranked = rank_candidates_with_llm(
            project,
            locals_,
            runtime_settings=runtime_settings,
            skill=skill,
            target_count=target_count,
            min_seconds=min_seconds,
            max_seconds=max_seconds,
            post=post,
            cancel_check=cancel_check,
        )
    except Exception as exc:
        if cancel_check is not None and cancel_check():
            raise RuntimeError("分析已取消") from exc
        ranked = candidates_from_local(project, locals_, limit=target_count, max_seconds=max_seconds)
        llm_status = "local_fallback"
        llm_error = " ".join(str(exc).split())[:240]
    return {
        "skill_found": skill.found,
        "skill_path": skill.path,
        "local_count": len(locals_),
        "danmaku_count": danmaku.count if danmaku else 0,
        "danmaku_duration_ms": danmaku.duration_ms if danmaku else 0,
        "llm_status": llm_status,
        "llm_error": llm_error,
        "candidates": ranked,
    }
