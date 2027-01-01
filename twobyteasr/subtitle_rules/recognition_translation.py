"""Subtitle translation at the end of a recognition task.

Runs when the user chose translated or bilingual output before starting.  The
source is the task language (zh/ja/en/ko/es/de/fr/pt/it/ru, SOURCE_LANGUAGES)
and the target is the task's ``translation_script``; nothing runs when the
target is the source language. It runs before the project is
written, so the delivered project already holds its translation records; a
failure never fails the recognition (the user can translate later in Studio).
Only subtitle text goes to the configured text AI service.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

CACHE_FILE = "subtitle-translation-cache.json"
CACHE_LIMIT = 40000                     # two entries for each caption since 2026-12-26: with its times and without


def cache_path() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / "cache" / CACHE_FILE


def load_cache(*, to_save=False) -> dict:
    """``to_save``: raises when another program holds the file, instead of an empty cache to write over it."""
    from ..storage import kept_copy
    raw = None
    try:
        raw = kept_copy._bytes(cache_path()) or b"{}"
        payload = json.loads(raw.decode("utf-8"))
        payload = payload if isinstance(payload, dict) else {}
    except OSError:
        if to_save:
            raise
        payload = {}
    except ValueError:
        payload = {}
        if to_save:
            kept_copy.set_aside(cache_path(), raw)  # paid for: never written over unseen
    answers = {}
    for path in _kept_answers():
        try:
            lines = path.read_text("utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                answers.update(json.loads(line))
            except (ValueError, TypeError):
                continue                    # the last line of a run that was cut short
    return {**answers, **payload}           # what was saved at the end of a run is the later word


def _kept_answers():
    return sorted(cache_path().parent.glob(Path(CACHE_FILE).stem + ".run-*.jsonl"))


class KeptAnswers:
    """The answers of a run that is still going, one line per batch, on the disk as soon as they arrive.

    The whole cache was written when the run ended: a crash at 90 % of a long film lost every line, and the
    next run paid for all of them again. ``load_cache`` reads these files too; the next ``save_cache`` takes
    them in, and removes those whose program is gone.
    """
    def __init__(self, cache):
        import threading
        import uuid
        self.known, self.lock = set(cache), threading.Lock()
        self.path = cache_path().with_name(f"{Path(CACHE_FILE).stem}.run-{os.getpid()}-{uuid.uuid4().hex[:8]}.jsonl")

    def keep(self, cache) -> None:
        with self.lock:
            added = {key: value for key, value in list(cache.items()) if key not in self.known}     # other threads take some out
            if not added:
                return
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8", newline="\n", errors="whole-characters") as stream:
                    stream.write(json.dumps(added, ensure_ascii=False) + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                self.known.update(added)
            except OSError:
                pass                        # still in memory, written with the whole cache at the end

    def done(self, cache, save=None) -> None:
        (save or save_cache)(cache)
        self.path.unlink(missing_ok=True)


def save_cache(cache: dict) -> None:
    from ..recognition.task_journal import FileLease,TaskBusy
    from ..storage.atomic_files import write_text_atomic
    import time
    path=cache_path();path.parent.mkdir(parents=True,exist_ok=True)
    lease=FileLease(path.with_suffix('.lock'))
    for attempt in range(8):
        try:lease.acquire();break
        except TaskBusy:
            if attempt==7:raise OSError('Translation cache is busy; task checkpoints remain available')
            time.sleep(.02*(attempt+1))
    try:
        taken=_kept_answers()
        merged=load_cache(to_save=True);merged.update(cache)
        _save_cache_locked(merged,path,write_text_atomic)
        for kept in taken:
            if not _running(kept):
                kept.unlink(missing_ok=True)
    finally:lease.close()


def _running(kept) -> bool:
    import psutil
    try:
        return psutil.pid_exists(int(kept.name.split(".run-", 1)[1].split("-")[0]))
    except ValueError:
        return False


def _save_cache_locked(cache,path,writer):
    if len(cache) > CACHE_LIMIT:
        for key in list(cache)[: len(cache) - CACHE_LIMIT]:
            cache.pop(key, None)
    writer(path,json.dumps(cache,ensure_ascii=False))


def _cache_artifact_key(context, entries, *, legacy=False):
    """Keep the v1 payload and key shape. Scope new checkpoints to one film."""
    from ..recognition.task_journal import digest
    keys = sorted(entries)
    owner = (getattr(context, "job_id", ""), getattr(context, "media_index", None),
             (getattr(context, "media_identity", None) or {}).get("fingerprint"))
    if not legacy and not all(owner):
        return None
    return "translation-cache:" + digest(keys if legacy else [owner, keys])[:24]


def task_cache(context, cache, *, receipt_only=False):
    journal = getattr(context, "task_journal", None)
    if journal is not None:
        for key in tuple(journal.record["task"].get("artifacts", {})):
            if not str(key).startswith("translation-cache:"):
                continue
            value = journal.load_artifact(key, {"kind": "translation-cache-v1"})
            if not isinstance(value, dict):
                continue
            # Old content-only entries remain useful for ordinary translation;
            # they cannot settle an unanswered request of a specific film.
            if key == _cache_artifact_key(context, value) or (
                    not receipt_only and key == _cache_artifact_key(context, value, legacy=True)):
                cache.update(value)
    return cache


def checkpoint_cache(context,cache,previous):
    journal=getattr(context,'task_journal',None)
    if journal is None:return
    added={key:cache[key] for key in cache.keys()-previous}
    if not added:return
    name = _cache_artifact_key(context, added) or _cache_artifact_key(context, added, legacy=True)
    journal.publish(name, added, {"kind": "translation-cache-v1"})
    previous.update(added)


# Existing failed-record reasons. Absence alone is never proof of non-dispatch.
UNSENT = "provider_error:cancelled_before_send: 取消时此句尚未提交，续作可补译"
UNCONFIRMED = "provider_error:charge_unknown: 缺少可确认的答复，可能已计费，请先核对服务记录，暂勿重发。"


def _delivery_target(context):
    from .subtitle_translation import SOURCE_LANGUAGES, normalize_target, same_language
    if context.subtitle_output == "original" or context.task_language not in SOURCE_LANGUAGES:
        return None
    try:
        target = normalize_target(context.translation_script)
    except ValueError:
        target = "zh-Hans"
    return None if same_language(context.task_language, target) else target


def _missing(metadata, cues, target):
    from .subtitle_translation import DONE, MANUAL, normalize_source, status_of
    records = ((metadata or {}).get("translation_records") or {}).get("records") or {}
    return [key for key, cue in zip(project_cue_ids(cues), cues) if normalize_source(cue.text)
            and status_of(records.get(key), cue.text, target=target) not in (DONE, MANUAL)]


def metadata_complete(metadata, cues, context):
    target = _delivery_target(context)
    return target is None or not _missing(metadata, cues, target)


def project_cue_ids(cues) -> list[str]:
    """The ids ``project_from_runtime_cues`` will give these runtime cues."""
    used, ids = set(), []
    for index, cue in enumerate(cues, 1):
        cue_id = str(getattr(cue, "cue_id", index) or index)
        if cue_id in used:
            cue_id = f"{cue_id}-{index}"
        used.add(cue_id)
        ids.append(cue_id)
    return ids


def resume_translation(cues, context, legacy, saved, checkpoint, *, verified=True):
    """Reconcile the delivery envelope before authorizing any new model call."""
    from .subtitle_translation import (FAILED, ORIGIN_AI, ORIGIN_MANUAL, _empty_container,
                                       _pushed_previous, _record, normalize_source, source_sha)
    target = _delivery_target(context)
    if target is None:
        return {}
    data = copy.deepcopy(saved or {})
    container = data.setdefault("translation_records", _empty_container(target))
    records = container["records"]
    view = data.setdefault("translations", {})
    unsent, lookup = [], []
    for key, cue in zip(project_cue_ids(cues), cues):
        if not normalize_source(cue.text):
            continue
        row = records.get(key) or {}
        bound = row.get("source_sha") == source_sha(cue.text) and row.get("target") == target
        if row.get("origin") == ORIGIN_MANUAL and row.get("cleared") is True and not row.get("text"):
            # An explicit absence cannot supply stale text. Preserve it even
            # after an edit or when an old record lacks its original digest.
            view.pop(key, None)
            continue
        if bound and row.get("origin") == ORIGIN_MANUAL:
            if row.get("text"):
                view[key] = row["text"]
            continue
        if bound and row.get("text"):
            # A separately edited render view also belongs to the person.
            if view.get(key) and view[key] != row["text"]:
                records[key] = _record(view[key], cue.text, origin=ORIGIN_MANUAL,
                                       target=target, previous=_pushed_previous(row))
            else:
                view[key] = row["text"]
            continue
        if (bound and row.get("origin") == ORIGIN_AI and row.get("status") == FAILED
                and row.get("error") and not view.get(key)):
            if row["error"] == UNSENT:
                unsent.append(key)
            elif row["error"] == UNCONFIRMED:
                lookup.append(key)
            continue  # normal validation failures remain normal failures
        # Preserve an orphaned answer for inspection, never as a live subtitle.
        orphan = view.pop(key, None)
        previous = _pushed_previous(row) if row else []
        if orphan and orphan != row.get("text"):
            previous.insert(0, {"text": orphan, "origin": ORIGIN_MANUAL})
        records[key] = _record("", cue.text, status=FAILED, origin=ORIGIN_AI,
                               target=target, error=UNCONFIRMED, previous=previous)
        if not previous:
            lookup.append(key)

    def before_request(ids):
        # Only these rows lose the proof of non-dispatch. Fail closed
        # if their updated checkpoint cannot be published.
        if any(records[key]["error"] == UNSENT for key in ids):
            for key in ids:
                records[key]["error"] = UNCONFIRMED
            checkpoint(data)

    from ..recognition.service import CancelledError
    try:
        if lookup:
            # A checked answer may have reached the task cache before final delivery.
            data = translate_runtime_cues(cues, context, legacy, prior=data, selected=lookup, cache_only=True)
            records = data["translation_records"]["records"]
        if unsent:
            legacy.record_run_event("translation_unsent_resumed", cue_ids=unsent)
            return translate_runtime_cues(cues, context, legacy, prior=data, selected=unsent,
                                          before_request=before_request)
    except CancelledError:
        raise
    except Exception as exc:
        # A missing profile or an unavailable local model must not turn
        # an otherwise readable delivery into an empty translation layer.
        legacy.record_run_event("translation_resume_failed", reason=type(exc).__name__)
        legacy.add_review_item(0., "翻译未全部完成", "未能继续翻译，已保留原有译文，请核对未完成的字幕。",
                               priority=2, severity="warning")
    missing = _missing(data, cues, target)
    if missing:
        legacy.record_run_event("translation_partial_retained", missing=missing)
    else:
        legacy.record_run_event("translation_ready_reused" if verified else "translation_rows_reconciled",
                                cues=len(cues), time_only_changes_allowed=True)
    return data


def translate_runtime_cues(cues, runtime_context, legacy, *, provider=None, prior=None, selected=None,
                           before_request=None, cache_only=False) -> dict:
    """Metadata additions (translation records + render view), or {} when not applicable."""
    mode = str(getattr(runtime_context, "subtitle_output", "original") or "original")
    if mode == "original":
        return {}
    language = str(getattr(runtime_context, "task_language", "") or "")
    from .subtitle_translation import (SOURCE_LANGUAGES, TARGET_LABELS, normalize_target, same_language)
    try:
        target = normalize_target(getattr(runtime_context, "translation_script", "zh-Hans") or "zh-Hans")
    except ValueError:
        target = "zh-Hans"
    # Any direction since 2026-10-14; only "translate into the same language" is skipped.
    if language not in SOURCE_LANGUAGES or same_language(language, target):
        legacy.record_run_event("subtitle_translation_skipped",
                                reason="unknown_source_language" if language not in SOURCE_LANGUAGES
                                else "target_is_source_language", language=language, target=target)
        print(f"   [翻译] 译文语言（{TARGET_LABELS[target]}）与识别语言相同，不翻译。")
        return {}
    from ..projects.studio_project import StudioCue
    from .subtitle_translation import (apply_translation_result, status_counts, translate, translation_source,
                                       RECOMMENDED_BATCH_ITEMS)
    cues = list(cues)
    from ..glossary.translation_terms import KEY, normalize
    term_policy = normalize(getattr(runtime_context, KEY, None))
    if language == 'zh': term_policy['source_locale'] = getattr(runtime_context, 'chinese_script', 'zh-Hans')
    fake = SimpleNamespace(cues=[StudioCue(id=cue_id, start_ms=round(float(cue.start) * 1000),
                                           end_ms=round(float(cue.end) * 1000), text=str(cue.text or ""),
                                           speaker_id=str(getattr(cue, "speaker", "S00") or "S00"))
                                 for cue_id, cue in zip(project_cue_ids(cues), cues)],
                           generation_metadata={"language": {"code": language}, KEY: term_policy},
                           _frozen_translation_policy=term_policy, studio_state={}, speakers=[])
    if prior is not None:
        for key in ("translation_records", "translations"):
            if key in prior:
                fake.generation_metadata[key] = copy.deepcopy(prior[key])
        for key in selected:
            fake.generation_metadata["translation_records"]["records"].pop(key)
    snapshot = (getattr(runtime_context, "provider_snapshots", {}) or {}).get("polish")
    choice = getattr(runtime_context, 'local_translator', None)
    if provider is None and choice is not None:
        from ..local_models.local_translation import LocalTranslator
        provider = LocalTranslator(choice)
    if provider is None:
        from ..local_models.local_translation import translation_provider
        from ..providers.asr_provider_snapshot import resolve_provider_snapshot
        from ..providers.llm_adapter import post_chat_completion
        settings = getattr(runtime_context, "asr_settings_snapshot", None) or getattr(legacy, "RUNTIME_SETTINGS", {})
        if snapshot is None:
            snapshot = resolve_provider_snapshot(settings, stage="polish")
        provider = translation_provider(snapshot.execution_settings(), sender=post_chat_completion,
                                        engine_identity=getattr(runtime_context, 'translation_engine', ''))
    from ..providers.provider_service import AIClient
    if isinstance(provider,AIClient):
        provider=provider.concurrent_client()
        provider.scheduling_lane='translation'
    token = getattr(runtime_context, "cancellation_token", None)
    # An unowned global content hit cannot decide an interrupted delivery.
    cache = task_cache(runtime_context, {} if cache_only else load_cache(), receipt_only=cache_only)
    checkpointed=set(cache)
    from .european_text import LABELS as european_labels
    source_label = {"zh": "中文", "ja": "日文", "en": "英文", "ko": "韩文", **european_labels}[language]
    local = getattr(provider, "provider_id", "") == "local"
    print(f"   [翻译] {source_label} → {TARGET_LABELS[target]}：{len(fake.cues)} 条，"
          + ("在这台电脑上用 Hy-MT3 翻译…" if local else "按批发送字幕文字到已配置的 AI 服务…"))

    def progress(done, total, message=""):
        checkpoint_cache(runtime_context,cache,checkpointed)
        print(f"   [翻译] {done}/{total} {message}".rstrip())
        # 2026-10-15: the progress page shows translated / total cues live.
        legacy.record_run_event("subtitle_translation_progress", target=target, done=int(done),
                                total=int(total), message=str(message or "")[:120])

    from .translation_diagnostics import TranslationLog
    request_log = TranslationLog()
    print(f"   [翻译] 请求日志（含字幕文字，不含 API Key）：{request_log.path}")
    # 2026-10-22: batches go out like AI proofreading's, within the broker's admission limit.
    workers = 1
    if getattr(legacy, "PARALLEL_CLOUD_BATCHES", False):
        from ..providers.provider_service import GLOBAL_PROVIDER_SERVICE
        from ..system.task_resources import cloud_request_workers
        workers = max(1, min(cloud_request_workers(snapshot,int(getattr(legacy, "CLOUD_BATCH_WORKERS", 1) or 1)),
                             int(GLOBAL_PROVIDER_SERVICE.scheduling_capacity()["effective_workers"])))
    # 2026-12-08: the style last confirmed in the translation dialog ("标准" until one is chosen).
    from .translation_styles import clean_prompt, default_style
    style = default_style(target)
    if style.get("prompt") and not local:
        print(f"   [翻译] 译文语气：{style['name']}")
    result = translate(translation_source(fake), selected, provider, target=target,
                       before_request=before_request, cache_only=cache_only,
                       max_items=RECOMMENDED_BATCH_ITEMS, style_prompt=clean_prompt(style.get("prompt")),
                       game_context=str(getattr(runtime_context, "game_name", "") or ""),
                       cancel_check=(lambda: bool(token and token.is_cancelled)), progress=progress, cache=cache,
                       event=request_log, workers=workers, entrypoint="recognition_auto")
    if request_log.error:
        print(f"   [翻译] 请求日志写入失败：{request_log.error}")
    if not cache_only:
        try:
            save_cache(cache)
        except OSError:
            pass
    apply_translation_result(fake, result)
    counts = status_counts(fake, target=target)
    legacy.record_run_event("subtitle_translation", target=target, requested_output=mode,
                            translated=len(result.translations), failed=len(result.failed),
                            cache_hits=result.cache_hits, requests=result.requests, cancelled=result.cancelled,
                            fatal_error=str(getattr(result, "fatal_error", "") or ""), counts=counts)
    if any(reason != UNSENT for reason in result.failed.values()) or result.fatal_error:
        unknown = any(reason.startswith("provider_error:charge_unknown:") for reason in result.failed.values())
        detail = ("部分回复或费用待核对，请先检查服务记录，暂勿重发。" if unknown else
                  "检查点写入失败，请检查磁盘并恢复任务。" if result.fatal_error.startswith("provider_error:checkpoint_failed:") else
                  "可在工作台“双语 → 翻译 / 生成双语字幕”只重试未完成的字幕。")
        legacy.add_review_item(0.0, "翻译未全部完成", f"{len(result.failed)} 条没有译文。{detail}",
                               priority=2, severity="warning")
    print(f"   [翻译] 完成 {len(result.translations)} 条，失败 {len(result.failed)} 条，缓存命中 {result.cache_hits} 条。")
    metadata = fake.generation_metadata
    return {key: metadata[key] for key in ("translation_records", "translations", KEY) if key in metadata}
