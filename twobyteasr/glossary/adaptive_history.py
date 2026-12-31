"""Inspect only explicitly selected local JSON snapshots, never their attachments.

No project loader, migration, sidecar access or Qt dependencies. The current
journal branch provides provenance, never additional votes. The preview and
resume cursor are transient and only selected corrections reach the store.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .adaptive_intent import KINDS, TEXT, classify, clean, digest, learning_scope, phrase, safe_text
from .adaptive_memory import Outdated
from .adaptive_policy import audio_key, language_key, model_key


class _Cancelled(Exception):
    pass


def _check(cancel):
    if cancel.is_set():
        raise _Cancelled


def _pin(path):
    stat = Path(path).stat()
    return str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _verify(pins):
    if tuple(_pin(item[0]) for item in pins) != pins:
        raise Outdated("所选工程已改变，请重新分析。")


def _read(pin, cancel):
    if pin[3] > 256 * 1024**2:
        raise ValueError("所选文件过大，请选择不超过 256 MB 的工程或识别记录。")
    data = bytearray()
    with Path(pin[0]).open("rb") as stream:
        while len(data) <= pin[3]:
            _check(cancel)
            chunk = stream.read(1024**2)
            if not chunk:
                break
            data.extend(chunk)
    if len(data) != pin[3]:
        raise Outdated("分析时文件已改变，请重新选择。")
    doc = json.loads(data)
    if not isinstance(doc, dict):
        raise ValueError("请选择工程或识别报告。")
    return doc


def _index(cues):
    result = {}
    for cue in cues:
        key = str(cue["id"])
        if not key or key in result or not isinstance(cue["text"], str):
            raise ValueError("字幕标识重复或文字无效，无法确认来源。")
        result[key] = cue
    return result


def _segments(doc):
    return (doc.get("edit_sequence") or {}).get("segments", [])


@dataclass
class _Trace:
    nodes: int = 0
    active: int = 0
    original: list | None = None
    segments: list = field(default_factory=list)
    edits: dict = field(default_factory=dict)
    structural: dict = field(default_factory=dict)
    operations: Counter = field(default_factory=Counter)


def _reverse_segments(segments, path, old, new, splice):
    if len(path) == 2 and len(splice) == 1:
        pos = splice[0]
        if pos >= 0 and segments[pos:pos+len(new)] == new:
            segments[pos:pos+len(new)] = [dict(s) for s in old]
            return
    if len(path) == 4 and not splice and 0 <= path[2] < len(segments):
        part, key = segments[path[2]], path[3]
        if ([part[key]] if key in part else []) == new:
            if old:
                part[key] = old[0]
            else:
                part.pop(key)
            return
    raise ValueError("历史时间轴与当前工程不一致。")


def _trace(doc, cancel):
    """Walk backwards with a detached ID vector. Splices change later ranks.

    Do not apply arbitrary journal paths, open referenced files, or attribute
    edits from a discarded branch. Only exact manual text deltas are accepted.
    """
    from ..projects.edit_journal import readable
    graph = readable(doc.get("studio_state", {}).get("editor_branch_journal_v1") or {})
    nodes = graph.get("nodes", {})
    cursor = graph.get("head", "root")
    trace = _Trace(nodes=len(nodes), segments=[dict(s) for s in _segments(doc)])
    branch = []
    seen = set()
    while cursor != "root":
        _check(cancel)
        if cursor in seen or cursor not in nodes:
            raise ValueError("当前历史分支不完整，无法确认修改来源。")
        seen.add(cursor)
        node = nodes[cursor]
        branch.append(node)
        cursor = node["parent"]
    trace.active = len(branch)
    ids = list(_index(doc["cues"]))
    for rank, node in enumerate(branch):
        _check(cancel)
        label = node.get("label", "")
        split = label.startswith(("Split subtitle", "切割字幕", "拆分字幕"))
        merge = label.startswith(("Merge subtitle", "合并字幕"))
        operation = "切割" if split else "合并" if merge else ""
        if operation:
            trace.operations[operation] += 1
        if label.startswith(("Delete subtitle", "删除字幕")):
            trace.operations["删除"] += 1
        for position, record in enumerate(reversed(node["delta"])):
            if position % 512 == 0:
                _check(cancel)
            path, old, new, *splice = record
            if path[:2] == ["edit_sequence", "segments"]:
                _reverse_segments(trace.segments, path, old, new, splice)
            if path == ["edit_sequence"]:
                raise ValueError("无法验证整条时间轴替换的来源。")
            if path == ["cues"]:
                if splice == ["speaker_fields_v1"]:
                    continue
                if len(splice) != 1:
                    raise ValueError("无法验证字幕整表替换。")
                pos = splice[0]
                removed, added = list(_index(old)), list(_index(new))
                if pos < 0 or ids[pos:pos+len(new)] != added:
                    raise ValueError("历史字幕位置与当前工程不一致。")
                if label in ("识别字幕", "Recognize subtitles") and not old and added == ids:
                    trace.original = new
                    return trace
                for key in removed + added:
                    trace.structural[key] = operation or "增删或重建"
                ids[pos:pos+len(new)] = removed
            elif len(path) == 3 and path[0] == "cues" and path[2] in ("id", "text"):
                index = path[1]
                if not 0 <= index < len(ids):
                    raise ValueError("历史字幕位置无效。")
                key = ids[index]
                if path[2] == "id":
                    ids[index] = str(old[0])
                    trace.structural[key] = trace.structural[ids[index]] = "标识更换"
                elif label in ("编辑原文", "编辑字幕", "Edit subtitle") and len(old) == len(new) == 1:
                    trace.edits.setdefault(key, (old[0], new[0], trace.active-rank))
                else:
                    trace.structural[key] = operation or "非直接手改"
    return trace


def _identity(doc):
    meta = doc.get("generation_metadata", {})
    return meta.get("media_identity") or doc.get("media", {}).get("identity") or {}


def _source(doc):
    # Legacy short fingerprints can anchor a preview inside the same project.
    # Only a recording hash can contribute independent evidence in Store.
    identity = _identity(doc)
    stream = (identity.get("selection") or {}).get("audio_stream", 0)
    return audio_key(identity, doc.get("media", {}).get("fingerprint")), stream


def _context(doc):
    meta = doc.get("generation_metadata", {})
    return dict(project=clean(doc.get("project_id"), 128), media=audio_key(_identity(doc)),
                language=language_key(meta.get("language")), model=clean(model_key(meta.get("models") or {}), 100))


def _baseline(first, final, trace):
    """A job report contains counts, not a reference transcript.

    Authenticate its embedded delivery against the selected journal. Never
    follow the report's cache or output paths to obtain missing captions.
    """
    context = _context(final)
    meta = final.get("generation_metadata", {})
    if "cues" not in first:
        job = first.get("job_id")
        if not (job and job == meta.get("job_id") and _source(final)[0]
                and _source(first) == _source(final) and trace.original
                and first.get("result", {}).get("cue_count") == len(trace.original)):
            raise ValueError("识别报告须搭配同一任务的工程，并保留首次识别历史。")
        context["model"] = clean(model_key(first.get("settings", {}).get("models", {})), 100)
    elif first is not final:
        prior = _context(first)
        job = first.get("generation_metadata", {}).get("job_id")
        if (not context["project"] or prior["project"] != context["project"]
                or _source(first) != _source(final) or (job and job != meta.get("job_id"))):
            raise ValueError("工程、音频或识别任务不同，无法确认修改来源。")
        return first["cues"], _segments(first), context
    if trace.original is not None:
        return trace.original, trace.segments, context
    return [dict(c, text=c.get("original_text") or c["text"]) for c in final["cues"]], _segments(final), context


def _clock(cue, segments, path):
    """Only a single, unambiguous, unit-speed original source span is valid."""
    start, end = cue.get("start_ms"), cue.get("end_ms")
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        return None
    if not segments:
        return start, end
    matches = [s for s in segments if s["timeline_in_ms"] < end and s["timeline_out_ms"] > start]
    if len(matches) != 1:
        return None
    s = matches[0]
    left, right = s["timeline_in_ms"], s["timeline_out_ms"]
    if (left > start or end > right or s["source_out_ms"] - s["source_in_ms"] != right-left
            or (s.get("source_path") and s["source_path"] != path)):
        return None
    delta = s["source_in_ms"] - left
    return (start+delta, end+delta) if start+delta >= 0 else None


def _kind(before, after):
    if not before or not after or clean(before, 256) != before or clean(after, 256) != after:
        return "unknown"
    return classify(before, after)


def _candidate_note(doc, cue, after):
    """Context only. An ASR candidate cannot create another human vote."""
    refs = cue.get("evidence_refs") or []
    if len(refs) != 1:
        return ""
    evidence = doc.get("asr_evidence", {}).get(refs[0], {})
    if any(evidence.get(k) != cue[k] for k in ("start_ms", "end_ms")):
        return ""
    models = [label for name, label in (("firered_text", "FireRed"), ("moss_text", "MOSS"),
                                         ("qwen_text", "Qwen")) if after == evidence.get(name)]
    return "、".join(models)


def _decision(key, a, b, left, right, trace, manual, hidden):
    if any(c and c.get("speaker_id") == "BACKGROUND_LYRICS" for c in (a, b)):
        return "lyrics", False, "背景歌词轨，删除或改写不作为识别纠错"
    structural = trace.structural.get(key)
    if structural in ("切割", "合并"):
        return "boundary", False, structural + "字幕，无法逐字归属"
    if not a or not b:
        return "unknown", False, "删除、新增或更换标识，无一对一来源"
    before, after = a["text"], b["text"]
    if structural or a.get("original_text", before) != b.get("original_text", before):
        return "unknown", False, structural or "原始文字已变化"
    if not left or left != right:
        return "boundary" if before == after else "unknown", False, "时间调整、跨剪辑点或来源不明"
    if a.get("speaker_id") != b.get("speaker_id") or a.get("speaker_id") in hidden:
        return "unknown", False, "说话人变化或轨道已隐藏"
    if a.get("evidence_refs") != b.get("evidence_refs"):
        return "unknown", False, "识别来源映射已变化"
    hand = trace.edits.get(key)
    if manual.get(key) != after or (trace.nodes and (not hand or hand[:2] != (before, after))):
        return "unknown", False, "未确认直接人工修改，排除自动改写和未采用候选"
    kind = _kind(before, after)
    if kind not in TEXT:
        return kind, False, KINDS[kind] + "，不作纠错学习"
    if not safe_text(*phrase(before, after, kind), kind):
        return kind, False, "数字、敏感内容或差异过大"
    return kind, True, "同一音频区间的人工修改，确认是识别错误后再勾选，仅限原工程"


def _result(state, cancelled):
    rows = state["rows"]
    counts = Counter(KINDS[r["kind"]] for r in rows)
    summary = dict(state["summary"], 已检查=state["offset"], 可勾选=sum(r["eligible"] for r in rows))
    summary.update(counts)
    return dict(rows=rows, summary=summary, cancelled=cancelled, checkpoint=state)


def _seal(row):
    return digest({k:v for k, v in row.items() if k != "_seal"})


def _inspect(state, cancel):
    pins = state["pins"]
    try:
        _check(cancel)
        first = _read(pins[0], cancel)
        final = _read(pins[1], cancel) if len(pins) == 2 else first
        if "cues" not in final:
            raise ValueError("请选择包含字幕的后稿，识别报告需配对工程。")
        trace = _trace(final, cancel)
        baseline, segments, context = _baseline(first, final, trace)
        identity, stream = _source(final)
        old, new = _index(baseline), _index(final["cues"])
        manual = final.get("studio_state", {}).get("manual_caption_text", {})
        hidden = {s["id"] for doc in (first, final) for s in doc.get("speakers", []) if s.get("hidden")}
        path = final.get("media", {}).get("path")
        keys = list(dict.fromkeys([*old, *new]))
        state["summary"] = dict(原稿=len(old), 后稿=len(new), 历史节点=trace.nodes, 当前分支=trace.active,
                                同标识文字变化=sum(old[k]["text"] != new[k]["text"] for k in old.keys() & new.keys()),
                                **trace.operations)
        for index in range(state["offset"], len(keys)):
            _check(cancel)
            key = keys[index]
            a, b = old.get(key), new.get(key)
            left = _clock(a, segments, path) if a else None
            right = _clock(b, _segments(final), path) if b else None
            before, after = (c["text"] if c else "" for c in (a, b))
            if not a or not b or before != after or left != right:
                kind, eligible, reason = _decision(key, a, b, left, right, trace, manual, hidden)
                if eligible and not (context["project"] and identity and clean(key, 128)):
                    eligible, reason = False, "缺少工程、音频或字幕标识"
                if eligible and not context["media"]:
                    reason += "（缺少音频哈希，不计独立证据）"
                models = _candidate_note(first if "cues" in first else final, a, after) if eligible else ""
                independent=""
                if models and len(a.get("evidence_refs") or ())==1:
                    from .adaptive_intent import independent_match
                    source=first if "cues" in first else final
                    evidence=(source.get("asr_evidence") or {}).get(a["evidence_refs"][0])
                    independent=independent_match(evidence,before,after,a["start_ms"],a["end_ms"])
                if models:
                    reason += f"（与已保存的 {models} 候选一致）"
                # Display the delivery time. Store uses original media time.
                cue = a or b
                row = dict(context, cue=key, before=before[:256], after=after[:256], kind=kind,
                           eligible=eligible, reason=reason, start_ms=cue.get("start_ms", 0),
                           end_ms=cue.get("end_ms", 0), source_clock=left, audio_stream=stream,
                           source_identity=identity,independent_match=independent,
                           reference=next(iter(cue.get("evidence_refs") or []), ""),
                           speaker=cue.get("speaker_id", ""), context=models,
                           order=trace.edits.get(key, (None, None, 0))[2], _pins=pins)
                if eligible:
                    row["_seal"] = _seal(row)
                state["rows"].append(row)
            state["offset"] += 1
        _verify(pins)
        _check(cancel)
        return _result(state, False)
    except _Cancelled:
        return _result(state, True)
    except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("工程或识别记录结构无效，无法确认修改来源。") from exc


def _child(sender, state, stop):
    with sender:
        try:
            result = _inspect(state, stop)
        except ValueError as exc:
            sender.send((False, str(exc)))
        except Exception:
            sender.send((False, "无法读取所选文件，请重新选择。"))
        else:
            sender.send((True, result))


def _large_preview(state, cancel):
    # The stdlib decoder holds the GIL, including on a background thread.
    # This disposable process returns only the preview, never a project cache.
    import multiprocessing
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    stop = ctx.Event()
    proc = ctx.Process(target=_child, args=(sender, state, stop), daemon=True,
                       name="adaptive-history-reader")
    deadline = monotonic() + 90
    try:
        proc.start()
        sender.close()
        while not receiver.poll(.05):
            if cancel.is_set() and not stop.is_set():
                stop.set()
                deadline = min(deadline, monotonic() + .35)
            if monotonic() >= deadline:
                if cancel.is_set():
                    return _result(state, True)
                raise TimeoutError("分析超时，未写入记忆。")
        ok, result = receiver.recv()
        if not ok:
            raise ValueError(result)
        if cancel.is_set():
            result["cancelled"] = True
        return result
    except EOFError as exc:
        raise ValueError("分析进程中断，未写入记忆。") from exc
    finally:
        sender.close()
        receiver.close()
        if proc.pid is not None:
            proc.join(.25)
            if proc.is_alive():
                proc.terminate()
                proc.join(2)
        proc.close()


def inspect_files(original, edited, cancel, checkpoint=None):
    """Preview without writing. Resume using the prior in-memory checkpoint."""
    pins = tuple(_pin(Path(p).absolute()) for p in (original, edited) if p is not None)
    state = dict(pins=pins, rows=[], offset=0, summary={})
    if checkpoint:
        if checkpoint["pins"] != pins:
            raise Outdated("文件已改变，不能继续上次分析。")
        state.update(checkpoint, rows=list(checkpoint["rows"]))
    if not cancel.is_set() and sum(p[3] for p in pins) >= 4 * 1024**2:
        return _large_preview(state, cancel)
    return _inspect(state, cancel)


def accept_history(store, rows, *, expected):
    """Publish a single undoable batch, without inheriting the next job's cast."""
    items = []
    sources = set()
    for row in rows:
        if not row.get("eligible"):
            continue
        if row.get("_seal") != _seal(row):
            raise Outdated("分析结果已改变，请重新分析。")
        sources.add(row["_pins"])
        item = {k:row[k] for k in ("project", "media", "language", "model", "cue", "speaker",
                                    "reference", "context", "audio_stream", "before", "after")}
        item["start_ms"], item["end_ms"] = row["source_clock"]
        item["independent_match"]=row.get("independent_match","")
        if expected.get("model_only") and not item["model"]:
            raise ValueError("原工程缺少模型标识，无法按指定模型学习。")
        scope = learning_scope(expected, item)
        item.update(origin="history", action="text",
                    node=digest("history", scope, row["source_identity"], item["audio_stream"], row["source_clock"],
                                item["before"], item["after"]))
        items.append(item)
    for pins in sources:
        _verify(pins)
    batch = uuid4().hex
    count = store.record(items, expected={"epoch":expected["epoch"]}, batch=batch)
    return dict(batch=batch if count else "", count=count)
