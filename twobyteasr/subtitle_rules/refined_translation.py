"""精翻: literal translation → reflection → polish (2026-12-09).

``subtitle_translation.translate(mode="refined")`` first runs the ordinary
single-step translation (its literal output and cache are exactly the
single-step ones), then this module sends each batch of finished lines twice
more: once for a list of problems per line (reflection), once to rewrite only
the lines that have problems (polish). A polished line replaces the literal
one only when it passes the same validation as a first-round translation
(terminology, numbers, timestamps); otherwise the literal line stays.

Each refined line is cached under its own key (literal key + literal text +
``REFINE_VERSION``), so a re-run, or a single-step run afterwards, never
mixes the two. Cancel keeps every line that is already done, literal lines
included; a failed batch keeps its literal lines and is reported.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping, MutableMapping, Sequence

REFINE_VERSION = "refine-1"
MODES = ("single", "refined")
STEPS = ("直译", "反思", "润色")

REFLECT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "issues": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "issues"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}

POLISH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "source_head": {"type": "string"},
                               "translation": {"type": "string"}},
                "required": ["id", "translation"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}

REFLECT_RULE = (
    "你是资深字幕译审。每条给出原文和直译稿。逐条找出直译稿的问题：错译、漏译、多译；"
    "术语、专名、人名前后不一致；不像{label}母语者会说的话；语气和说话人身份不符；"
    "字幕太长、读起来费劲。每个问题写成一句具体的修改建议。没有问题的条目 issues 留空数组。"
    "不要直接给出改好的译文，不要输出思考过程。只返回 JSON：{{\"items\":[{{\"id\":\"…\",\"issues\":[\"…\"]}}]}}。"
)
POLISH_OUTPUT = '只返回 JSON：{"items":[{"id":"…","translation":"…"}]}。'
POLISH_RULE = (
    "你是{label}字幕润色编辑。每条给出原文、直译稿和审校意见。按意见改写直译稿，"
    "让它准确、自然、口语化、适合当字幕读；保持原意、数字、专名和术语表里的译法，不增删信息，"
    "不加注释和引号，不出现时间码。"
)
# Keep the identity of paid, possibly still in-flight polishing steps. The
# copied text is a wire-level check, never a new editorial instruction.
POLISH_ALIGNMENT = (
    '每条按 id 先照抄该条 source 的开头六个字或三个词到 source_head，再只润色这条的译文。'
    '只返回 JSON：{"items":[{"id":"…","source_head":"…","translation":"…"}]}。'
)


@dataclass
class RefineReport:
    """What the reflection and polish steps did (kept on ``TranslationResult.refine``)."""

    attempted: int = 0
    polished: dict[str, dict] = field(default_factory=dict)   # cue_id → {literal, issues}
    unchanged: list[str] = field(default_factory=list)        # no issues found
    kept_literal: dict[str, str] = field(default_factory=dict)  # cue_id → reason
    cache_hits: int = 0
    requests: int = 0
    problems: list[str] = field(default_factory=list)
    cancelled: bool = False

    def summary(self) -> dict[str, Any]:
        return {"attempted": self.attempted, "polished": len(self.polished), "unchanged": len(self.unchanged),
                "kept_literal": len(self.kept_literal), "cache_hits": self.cache_hits,
                "requests": self.requests, "problems": list(self.problems), "cancelled": self.cancelled}


STEP = "step:"


def refine_key(literal_key: str, literal: str) -> str:
    raw = json.dumps([REFINE_VERSION, literal_key, literal], ensure_ascii=False, separators=(",", ":"))
    return "refine:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def step_key(result, messages: Sequence[Mapping]) -> str:
    """One exact request of the second or third step."""
    raw = json.dumps([REFINE_VERSION, result.provider, result.model, list(messages)], ensure_ascii=False, separators=(",", ":"))
    return STEP + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _cached(cache: Mapping | None, key: str) -> dict | None:
    if not isinstance(cache, Mapping):
        return None
    value = cache.get(key)
    if isinstance(value, Mapping) and isinstance(value.get("text"), str) and value.get("version") == REFINE_VERSION:
        return dict(value)
    return None


def plan_batches(items: Sequence[tuple[str, str, str]], *, max_items: int = 20, max_chars: int = 2400):
    """``items`` = (id, source, literal) in timeline order → lists of them."""
    batch: list[tuple[str, str, str]] = []
    size = 0
    for item in items:
        cost = len(item[1]) + len(item[2])
        if batch and (len(batch) >= max_items or size + cost > max_chars):
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += cost
    if batch:
        yield batch


def _extras(style_prompt: str, knowledge: str, terms: Mapping[str, list]) -> str:
    text = ""
    if style_prompt:
        text += "\n译文风格要求：" + style_prompt
    if knowledge:
        text += knowledge
    rows = {(row.get("source"), row.get("target")) for values in terms.values() for row in values
            if isinstance(row, Mapping)}
    if rows:
        text += "\n必须使用的术语译法：" + "；".join(f"{s} → {t}" for s, t in sorted(rows) if s and t)
    return text


def reflect_messages(batch, *, label: str, style_prompt: str = "", knowledge: str = "",
                     terms: Mapping[str, list] | None = None) -> list[dict[str, str]]:
    system = REFLECT_RULE.format(label=label) + _extras(style_prompt, knowledge, terms or {})
    body = {"target_language": label,
            "items": [{"id": cue_id, "source": source, "draft": literal} for cue_id, source, literal in batch]}
    return [{"role": "system", "content": system},
            {"role": "user", "content": json.dumps(body, ensure_ascii=False, separators=(",", ":"))}]


def polish_messages(batch, issues: Mapping[str, list[str]], *, label: str, style_prompt: str = "",
                    knowledge: str = "", terms: Mapping[str, list] | None = None) -> list[dict[str, str]]:
    system = POLISH_RULE.format(label=label) + POLISH_OUTPUT + _extras(style_prompt, knowledge, terms or {})
    body = {"target_language": label,
            "items": [{"id": cue_id, "source": source, "draft": literal, "review": list(issues.get(cue_id, ()))}
                      for cue_id, source, literal in batch]}
    return [{"role": "system", "content": system},
            {"role": "user", "content": json.dumps(body, ensure_ascii=False, separators=(",", ":"))}]


def _items(payload: Any, ids: Sequence[str]) -> dict[str, Mapping]:
    """Only a unique row can assess a draft or replace it."""
    from .subtitle_translation import _payload_items
    wanted, seen = set(ids), set()
    unique: dict[str, Mapping] = {}
    for row in _payload_items(payload) or ():
        key = row.get("id") if isinstance(row, Mapping) else None
        if not isinstance(key, str) or key not in wanted:
            continue
        if key in seen:
            unique.pop(key, None)
        else:
            seen.add(key)
            unique[key] = row
    return unique


def parse_issues(payload: Any, ids: Sequence[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for cue_id, row in _items(payload, ids).items():
        raw = row.get("issues")
        if isinstance(raw, str) and raw.strip():
            raw = [raw]  # legacy single issue
        if isinstance(raw, list) and all(isinstance(item, str) and item.strip() for item in raw):
            found[cue_id] = [item.strip() for item in raw[:6]]
    return found


def parse_polished(payload: Any, ids: Sequence[str], *, sources=()) -> dict[str, str]:
    from .translation_alignment import HEAD_KEY, head_states, out_of_place
    rows = _items(payload, ids)
    heads = {key: row.get(HEAD_KEY) for key, row in rows.items()}
    suspect = out_of_place(ids, head_states(sources, heads), merged=True, doubt=True) if sources else set()
    out: dict[str, str] = {}
    for cue_id, row in rows.items():
        if cue_id in suspect:
            continue
        text = row.get("translation", row.get("text"))
        if isinstance(text, str):
            out[cue_id] = text
    return out


def _call(provider, messages, schema, *, timeout: float, cancel_check, operation: str):
    from .subtitle_translation import PROVIDER_STAGE, BUDGET_OPERATION
    if schema is REFLECT_SCHEMA or schema is POLISH_SCHEMA:
        system, *rest = messages
        content = system['content']
        if schema is POLISH_SCHEMA:
            content = content.replace(POLISH_OUTPUT, POLISH_ALIGNMENT, 1)
        else:
            count = len(json.loads(rest[-1]['content'])['items'])
            content += (f'\n本批输入 {count} 条，items 必须按原顺序逐一返回全部 {count} 个 id。'
                        '没有问题的一条也要返回，写 "issues":[]。')
        messages = [dict(system, content=content), *rest]
    kwargs = dict(max_tokens=4096, temperature=0.3, timeout=timeout, stage=PROVIDER_STAGE,
                  cancel_check=cancel_check, operation_kind=BUDGET_OPERATION)
    if callable(getattr(provider, "structured_complete", None)):
        from ..providers.ai_providers import AIProviderError
        try:
            return provider.structured_complete(messages, schema, **kwargs)
        except AIProviderError as exc:
            # Flash sometimes echoes the final } or ]} after a complete table.
            # Do not search prose, complete a fragment or send another paid request.
            raw = getattr(exc, 'partial', None)
            if ((schema is not REFLECT_SCHEMA and schema is not POLISH_SCHEMA)
                    or exc.category != 'structured_json_parse_error'
                    or not isinstance(raw, str) or (cancel_check and cancel_check())):
                raise
            if raw.endswith(']}}'):
                table = raw[:-1]
            elif raw.endswith(']}]}'):
                table = raw[:-2]
            else:
                raise
            from ..providers.strict_tool_output import checked
            reviewed = checked(table, schema)
            expected = [r['id'] for r in json.loads(messages[-1]['content'])['items']]
            if [r['id'] for r in reviewed['items']] != expected:
                raise
            return reviewed
    return provider.complete(messages, response_format={"type": "json_object"}, json_schema=schema, **kwargs)


def refine_result(result, client: Callable[[], Any], *, target: str, source_language: str,
                  keys: Mapping[str, str], cache: MutableMapping[str, Any] | None,
                  cancel_check: Callable[[], bool], progress: Callable[[int, int, str], None] | None = None,
                  emit: Callable[..., None] | None = None, terms: Callable[[str], list] | None = None,
                  style_prompt: str = "", knowledge: str = "", workers: int = 1, max_items: int = 20,
                  max_chars: int = 2400, timeout: float = 180.0, names=(),
                  paid: Callable[[str, list, Callable], Any] | None = None,
                  groups: Sequence[Sequence[str]] = (), cache_only: bool = False) -> RefineReport:
    """Reflect on and polish ``result``'s finished, non-cached-literal lines in place.

    ``paid(key, captions, ask)`` stands between a request and its answer, so that a paid one outlives a stopped run;
    ``groups`` are the captions of reviews that are still under way for such a run."""
    from .subtitle_translation import (TARGET_LABELS, clean_translation, normalize_target, number_doubts,
                                       validate_translation)
    label = TARGET_LABELS.get(normalize_target(target), target)
    emit = emit or (lambda *_a, **_k: None)
    terms = terms or (lambda _cue_id: [])
    report = RefineReport()
    lock = threading.RLock()
    pools = [result.translations, result.suggestions]
    work: list[tuple[str, str, str]] = []
    for pool in pools:
        for cue_id, item in pool.items():
            work.append((cue_id, item.source_text, item.text))
    order = {cue_id: index for index, cue_id in enumerate(result.requested)}
    work.sort(key=lambda row: order.get(row[0], len(order)))
    report.attempted = len(work)

    def answer_to(messages: list, schema: Mapping, operation: str, ids: list[str]) -> tuple[str, Any]:
        owner, key = client(), step_key(result, messages)

        def ask(stopped):
            if cancel_check():
                raise RuntimeError("cancelled before dispatch")
            return _call(owner, messages, schema, timeout=timeout, cancel_check=stopped, operation=operation)
        if paid is None:
            return key, ask(cancel_check)
        kept = cache.get(key) if cache is not None else None
        return key, kept["answer"] if kept else paid(key, ids, ask)

    def refused(cue_id: str, source: str, literal: str, text: str) -> str | None:
        """Why the literal line stays. Polishing never trades a clear number for a doubtful one."""
        rules = dict(target=target, source_language=source_language, terms=terms(cue_id))
        return validate_translation(source, text, names=names, **rules) or (
            "number_unsure" if number_doubts(source, text, **rules) and not number_doubts(source, literal, **rules) else None)

    def pool_of(cue_id: str):
        return result.translations if cue_id in result.translations else result.suggestions

    def put(cue_id: str, text: str, issues: list[str], cached: bool) -> None:
        pool = pool_of(cue_id)
        literal = pool[cue_id].text
        if text != literal:
            pool[cue_id] = replace(pool[cue_id], text=text, cached=pool[cue_id].cached and cached)
            report.polished[cue_id] = {"literal": literal, "issues": list(issues)}
        else:
            report.unchanged.append(cue_id)

    # Cached refined lines first.
    pending: list[tuple[str, str, str]] = []
    for row in work:
        hit = _cached(cache, refine_key(keys.get(row[0], ""), row[2]))
        if hit is not None and refused(*row, hit["text"]) is None:
            put(row[0], clean_translation(hit["text"]), list(hit.get("issues") or ()), True)
            report.cache_hits += 1
        else:
            pending.append(row)
    total = len(work)
    done = [report.cache_hits]

    def tick(step: int, message: str) -> None:
        if progress is not None:
            with lock:
                progress(done[0], total, f"第 {step}/3 步 {STEPS[step - 1]}：{message}")

    tick(2, f"缓存命中 {report.cache_hits} 条" if report.cache_hits else f"共 {len(pending)} 条")
    emit("refine_started", attempted=total, cache_hits=report.cache_hits, version=REFINE_VERSION)

    def remember(cue_id: str, literal: str, text: str, issues: list[str]) -> None:
        if cache is not None:
            cache[refine_key(keys.get(cue_id, ""), literal)] = {"text": text, "issues": issues,
                                                                 "version": REFINE_VERSION}

    def forget(*steps: str) -> None:
        """The lines of a batch are remembered one by one now."""
        for key in steps:
            if cache is not None:
                cache.pop(key, None)

    def run(batch_no: int, batch: list[tuple[str, str, str]]) -> None:
        if cancel_check():
            report.cancelled = True
            return
        ids = [row[0] for row in batch]
        term_rows = {cue_id: terms(cue_id) for cue_id in ids}
        tick(2, f"第 {batch_no} 批 {len(ids)} 条")
        try:
            with lock:
                report.requests += 1
            review, payload = answer_to(reflect_messages(batch, label=label, style_prompt=style_prompt,
                                                         knowledge=knowledge, terms=term_rows), REFLECT_SCHEMA, "reflect", ids)
            emit("refine_reflect", batch=batch_no, ids=ids, output=payload)
            issues = parse_issues(payload, ids)
        except Exception as exc:  # noqa: BLE001 - this batch keeps its literal lines
            if cancel_check():
                report.cancelled = True
                return
            with lock:
                report.problems.append(f"第 {batch_no} 批反思失败：{str(exc)[:200]}")
                for cue_id in ids:
                    report.kept_literal[cue_id] = "reflect_failed"
                done[0] += len(ids)
            emit("refine_error", batch=batch_no, step="reflect", error=str(exc)[:600])
            return
        if cancel_check():
            report.cancelled = True
            return
        to_polish = [row for row in batch if issues.get(row[0])]
        with lock:
            for cue_id, _source, literal in batch:
                if cue_id not in issues:
                    # Only an explicit empty list means the model endorsed the draft.
                    report.kept_literal[cue_id] = "reflect_missing_or_invalid"
                    emit("refine_rejected", id=cue_id, reason="reflect_missing_or_invalid")
                elif not issues[cue_id]:
                    report.unchanged.append(cue_id)
                    remember(cue_id, literal, literal, [])
            done[0] += len(batch) - len(to_polish)
        if not to_polish:
            forget(review)
            return
        if cancel_check():
            report.cancelled = True
            return
        tick(3, f"第 {batch_no} 批 {len(to_polish)} 条")
        try:
            with lock:
                report.requests += 1
            polish, payload = answer_to(polish_messages(to_polish, issues, label=label, style_prompt=style_prompt,
                                                        knowledge=knowledge, terms=term_rows), POLISH_SCHEMA, "polish", [])
            emit("refine_polish", batch=batch_no, ids=[row[0] for row in to_polish], output=payload)
            polished = parse_polished(payload, [row[0] for row in to_polish],
                                      sources=[(key, source) for key, source, _ in to_polish])
        except Exception as exc:  # noqa: BLE001
            if cancel_check():
                report.cancelled = True
                return
            with lock:
                report.problems.append(f"第 {batch_no} 批润色失败：{str(exc)[:200]}")
                for row in to_polish:
                    report.kept_literal[row[0]] = "polish_failed"
                done[0] += len(to_polish)
            emit("refine_error", batch=batch_no, step="polish", error=str(exc)[:600])
            return
        if cancel_check():
            report.cancelled = True
            return
        with lock:
            for cue_id, source, literal in to_polish:
                text = clean_translation(polished.get(cue_id, ""))
                reason = "missing" if not text else refused(cue_id, source, literal, text)
                if reason:
                    report.kept_literal[cue_id] = reason
                    emit("refine_rejected", id=cue_id, reason=reason, offered=text)
                else:
                    put(cue_id, text, issues[cue_id], False)
                    remember(cue_id, literal, text, issues[cue_id])
            done[0] += len(to_polish)
        forget(review, polish)
        tick(3, f"已完成 {done[0]}/{total} 条")

    def planned():
        """Captions whose review was paid for stay together as they were asked; the others are cut anew."""
        rows = {row[0]: row for row in pending}
        reviews = [value.get("ids") for key, value in (cache.items() if paid is not None and cache is not None else ())
                   if key.startswith(STEP) and isinstance(value, Mapping)]
        for ids in (*groups, *reviews):
            if ids and all(cue_id in rows for cue_id in ids):
                yield [rows.pop(cue_id) for cue_id in ids]
        yield from plan_batches(list(rows.values()), max_items=max_items, max_chars=max_chars)

    if cache_only:
        # Never regress a finished line to the literal on an offline restore.
        report.kept_literal.update({key: 'cache_miss' for key, _, _ in pending})
    batches = [] if cache_only else list(planned())
    workers = max(1, min(4, int(workers or 1)))
    if workers == 1 or len(batches) <= 1:
        for number, batch in enumerate(batches, 1):
            if report.cancelled or cancel_check():
                report.cancelled = True
                break
            run(number, batch)
    else:
        # The request monitor and its limit must follow reflection and polishing,
        # just as they follow the first translation pass.
        from ..recognition.run_context import ContextExecutor
        with ContextExecutor(max_workers=workers, thread_name_prefix="subtitle-refine") as pool:
            for future in [pool.submit(run, number, batch) for number, batch in enumerate(batches, 1)]:
                future.result()
    report.cancelled = report.cancelled or cancel_check()
    emit("refine_finished", summary=report.summary())
    tick(3, "已取消，已完成的保留" if report.cancelled else "完成")
    return report
