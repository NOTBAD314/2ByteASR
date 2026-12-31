"""Bounded, independently validated batches. Never infer a decision from row order."""
from __future__ import annotations

import json
import re
from collections import Counter

from .ai_rough_cut import normalize_reason, REASON_DEAD_AIR, REASON_FILLER, REASON_RETAKE
from ..providers import ai_journal

FAILURES = {"missing": "响应缺少此编号", "parse_error": "决定格式无效",
            "request_failed": "本批请求失败", "unsent": "本批尚未发送"}


def _items(raw):
    """Only complete array elements can survive a truncated reply."""
    if not isinstance(raw, str):
        return raw, False
    raw = raw.strip().lstrip("\ufeff")
    decoder = json.JSONDecoder()
    opening = re.search(r"[\[{]", raw)
    if opening:
        try:
            return decoder.raw_decode(raw, opening.start())[0], False
        except ValueError:
            pass
    prefix = re.search(r'"decisions"\s*:\s*\[', raw)
    rows = []
    if prefix:
        position = prefix.end()
        while position < len(raw):
            try:
                item, position = decoder.raw_decode(raw, json.decoder.WHITESPACE.match(raw, position).end())
            except ValueError:
                break
            rows.append(item)
            position = json.decoder.WHITESPACE.match(raw, position).end()
            if raw[position:position+1] != ",":
                break
            position += 1
    return {"decisions": rows}, True


def parse(raw, batch, mode):
    """Do not accept ambiguous duplicates, model offsets or unrecognised actions."""
    payload, truncated = _items(raw)
    valid = {r["candidate_id"] for r in batch}
    issues = Counter()
    errors = {}
    decisions = {}
    legacy = isinstance(payload, dict) and "cuts" in payload and "decisions" not in payload and mode != "highlights"
    if legacy:
        items = payload["cuts"]
        issues["旧版响应只提供待剪句"] += 1
    elif isinstance(payload, dict):
        items = payload.get("decisions", payload.get("results"))
    else:
        items = payload
    if not isinstance(items, list):
        return {}, dict.fromkeys(valid, "parse_error"), ["缺少 decisions 数组"]
    if truncated:
        issues["JSON 未完整解析"] += 1
    cue_keys = {r["cue_id"]: r["candidate_id"] for r in batch if r["cue_id"]}
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            issues["无效条目"] += 1
            continue
        key = item.get("candidate_id", item.get("candidateId", item.get("id")))
        if legacy:
            cid = item.get("cue_id", item.get("cueId", key))
            key = cue_keys.get(cid) if isinstance(cid, str) else None
        if not isinstance(key, str) or key not in valid:
            issues["未知编号"] += 1
            continue
        if key in seen:
            decisions.pop(key, None)
            errors[key] = "parse_error"
            issues["重复编号"] += 1
            continue
        seen.add(key)
        score, decision = item.get("importance"), item.get("decision", item.get("action"))
        reason, context = item.get("reason"), item.get("context_required", item.get("contextRequired"))
        # Some live responses omit this field late in a batch. Preserve
        # explicit non-removals. A deletion still needs a verified boolean.
        if decision in ("keep", "review") and not ("context_required" in item or "contextRequired" in item):
            context = decision == "keep"
            issues["未提供上下文标记，保守保护"] += 1
        if legacy and isinstance(reason, str) and decision in (None, "remove"):
            reason = normalize_reason(reason, default="")
            if reason in (REASON_FILLER, REASON_RETAKE, REASON_DEAD_AIR):
                score, decision, context = .2, "remove", False
        if (decision not in ("keep", "remove", "review") or type(score) not in (int, float)
                or not 0 <= score <= 1 or not isinstance(reason, str) or not reason.strip() or type(context) is not bool):
            errors[key] = "parse_error"
            issues["无效决定"] += 1
            continue
        if decision == "remove" and (score >= .8 or context):
            decision, reason = "review", "保留价值或上下文与删除建议冲突"
        decisions[key] = decision, " ".join(reason.split())[:48], context
    for key in valid - decisions.keys() - errors.keys():
        errors[key] = "parse_error" if truncated else "missing"
    return decisions, errors, [f"{msg} × {count}" for msg, count in issues.items()]


def windows(rows, limit, overlap, *, context_rows=None):
    limit = min(max(1, limit), 40)
    overlap = min(max(0, overlap), 3)
    full = context_rows or rows
    indices = {row["candidate_id"]: i for i, row in enumerate(full)}

    def context(rs):
        return [dict(text=r["text"][:120], gap_ms=r["gap_ms"], speaker=r["speaker"]) for r in rs]

    start = 0
    while start < len(rows):
        end, budget = start, 12000
        while end < len(rows) and end-start < limit:
            cost = len(json.dumps(rows[end], ensure_ascii=False))
            if cost > budget and end > start:
                break
            budget -= cost
            end += 1
        lo = indices[rows[start]["candidate_id"]]
        hi = indices[rows[end-1]["candidate_id"]] + 1
        yield dict(before=context(full[max(0,lo-overlap):lo]), candidates=rows[start:end],
                   after=context(full[hi:hi+overlap]))
        start = end


def request_batches(provider, rows, pending, mode, limit, overlap, cancel, progress, prompt, schema, *, project_id=''):
    """See ``_request_batches``. An answer that left out what the second try did not bring either is asked for again."""
    with ai_journal.of_a_window(project_id=project_id), ai_journal.second_tries() as tries:
        done = _request_batches(provider, rows, pending, mode, limit, overlap, cancel, progress, prompt, schema)
        tries.still_open(done[1])
        return done


def _request_batches(provider, rows, pending, mode, limit, overlap, cancel, progress, prompt, schema):
    """One primary pass and at most one smaller retry for missing/malformed rows."""
    batches = failed = empty = 0
    decisions, errors, warnings = {}, {}, []
    for attempt in (0, 1):
        if attempt:
            pending = [r for r in pending if errors.get(r["candidate_id"]) in {"parse_error", "missing"}]
            if not pending:
                break
        parts = list(windows(pending, min(12, limit) if attempt else limit, overlap, context_rows=rows))
        for i, part in enumerate(parts):
            if cancel and cancel():
                return {}, {}, [], batches
            if progress:
                progress(f"{'补查遗漏' if attempt else 'AI 分析片段'}（{i+1}/{len(parts)}）",
                         (90 if attempt else 0) + round(i*(10 if attempt else 90)/len(parts)))
            messages = [{"role": "system", "content": prompt},
                        {"role": "user", "content": json.dumps(part, ensure_ascii=False, separators=(",",":"))}]
            opts = dict(max_tokens=3000, temperature=.1, timeout=(10,90), enable_thinking=False,
                        stage="studio_rough_cut", cancel_check=cancel)
            batches += 1
            try:
                with ai_journal.asking('rough_cut', judge=False) as kept:
                    if hasattr(provider, "complete"):
                        raw = provider.complete(messages, response_format={"type":"json_object"}, json_schema=schema, **opts)
                    elif hasattr(provider, "structured_complete"):
                        raw = provider.structured_complete(messages, schema, **opts)
                    else:
                        raw = provider(messages)
            except Exception as exc:
                failed += 1
                errors.update((row["candidate_id"], "request_failed") for row in part["candidates"])
                warnings.append(f"第 {batches} 次请求失败（{type(exc).__name__}）")
                if any(label in str(exc) for label in ("API Key", "API 密钥", "凭据未配置", "没填")):
                    warnings.insert(0, "请检查已选择的文字 AI 密钥。")
                    return decisions, errors, warnings, batches
                if failed >= 2 or getattr(exc, "status_code", None) in (401, 402, 403, 429):
                    return decisions, errors, warnings, batches
                continue
            failed = 0
            parsed, bad, issues = parse(raw, part["candidates"], mode)
            if bad:
                kept.leaves_open(bad, ValueError('incomplete'))
            decisions.update(parsed)
            for key in parsed:
                errors.pop(key, None)
            errors.update(bad)
            warnings.extend(issues)
            empty = 0 if parsed else empty + 1
            if empty >= 3:
                warnings.append("连续三批没有有效决定，已停止请求")
                return decisions, errors, warnings, batches
    return decisions, errors, warnings, batches
