"""Subtitle translation: records, batching, validation.

Sources are the recognised languages (Chinese, Japanese, English); targets are
Simplified/Traditional Chinese, English, Japanese and Korean, any target whose
language differs from the source (2026-10-14; before: Japanese/English ->
Chinese only).

Pure logic (no Qt). The project stores one translation record per cue id in
``generation_metadata["translation_records"]``; the old
``generation_metadata["translations"]`` {cue_id: text} dict stays the render
view that ASS / preview / timeline read, and is rebuilt from the records by
``sync_render_view``.

A record never stores whether it is current. Its status is derived from the
sha of the Japanese text it was made from versus the cue's current text, so
undo/redo of text edits stays correct. Structural merges also compose the
existing translations in the same cue transaction; they never call a provider.
Splits divide the parent's translation between the two halves the same way
(2026-10-22, a local estimate flagged "needs update"; ``split_snapshot``).

The provider is injected by the caller (the configured "polish" client); this
module never chooses a model. ``translate`` is synchronous and only reads a
``TranslationSource`` snapshot, so it can run on a worker thread; every
project change goes through ``apply_translation_result`` / ``set_manual``,
which return a (before, after) snapshot pair for one undo command.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
import threading
import unicodedata
from ..diagnostics.text_work import measured, count
from ..storage.half_characters import AS_JSON, whole
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping, MutableMapping, Sequence

from .translation_alignment import (HEAD_KEY, HEAD_RULE, MISALIGNED, OTHER, OWN, UNKNOWN, head_states,
                                    out_of_place)

RECORDS_KEY = "translation_records"
RENDER_KEY = "translations"
RECORDS_VERSION = 1
# v2 (2026-12-21): every answer copies the beginning of its line; v1 answers may stand on the wrong line.
PROMPT_VERSION = "ja-zh-subtitle-v2"
EN_PROMPT_VERSION = "en-zh-subtitle-v2"   # 2026-10-14: English sources
KO_PROMPT_VERSION = "ko-zh-subtitle-v2"   # 2026-10-19: Korean sources
VALIDATION_VERSION = 'translation-language-quantities-repair-v5'
DEFAULT_TARGET = "zh-Hans"
# 2026-10-19: Spanish, German, French, Portuguese, Italian and Russian as both
# targets and (recognized) sources.
EUROPEAN = ("es", "de", "fr", "pt", "it", "ru")
TARGETS = ("zh-Hans", "zh-Hant", "en", "ja", "ko", *EUROPEAN,'pt-BR','pt-PT')
# Native names: shown as they are in every UI language, like the UI language menu.
TARGET_LABELS = {"zh-Hans": "简体中文", "zh-Hant": "繁體中文", "en": "English", "ja": "日本語", "ko": "한국어",
                 "es": "Español", "de": "Deutsch", "fr": "Français", "pt": "Português", "it": "Italiano",
                 "ru": "Русский"}
TARGET_LANGUAGE = {"zh-Hans": "zh", "zh-Hant": "zh", "en": "en", "ja": "ja", "ko": "ko",
                   **{code: code for code in EUROPEAN}}
SOURCE_LANGUAGES = ("zh", "ja", "en", "ko", *EUROPEAN)
LANGUAGE_NAMES = {"zh": "Chinese", "ja": "Japanese", "en": "English", "ko": "Korean", "es": "Spanish",
                  "de": "German", "fr": "French", "pt": "Portuguese", "it": "Italian", "ru": "Russian"}
# File-name suffix of a translation layer (``stem.<suffix>.srt``).
TARGET_SUFFIX = {"zh-Hans": "zh", "zh-Hant": "zh-Hant", "en": "en", "ja": "ja", "ko": "ko",
                 **{code: code for code in EUROPEAN}}
TARGET_LABELS.update({'pt-BR':'Português (Brasil)','pt-PT':'Português (Portugal)'})
TARGET_LANGUAGE.update({'pt-BR':'pt','pt-PT':'pt'})
TARGET_SUFFIX.update({'pt-BR':'pt-BR','pt-PT':'pt-PT'})
LANGUAGE_NAMES.update({'ar':'Arabic','hi':'Hindi','vi':'Vietnamese','th':'Thai','und':'the declared source language'})


def source_language_of(language: str = "") -> str:
    """The translation source language; projects without a record count as Japanese (the first pair)."""
    if not language:return 'ja'
    from .segmentation_profiles import profile_for
    return profile_for(language).code


def targets_for(language: str = "") -> tuple[str, ...]:
    """Targets offered for a source: every target in another language."""
    source = source_language_of(language)
    return tuple(target for target in TARGETS if TARGET_LANGUAGE[target] != source)


def same_language(language: str, target: str) -> bool:
    """True when ``target`` is the source language itself (nothing to translate)."""
    return TARGET_LANGUAGE.get(normalize_target(target)) == source_language_of(language)


def prompt_version_for(language: str = "", target: str = DEFAULT_TARGET) -> str:
    """Japanese/English/Korean -> Chinese keep their prompts; other pairs share one generic prompt."""
    if TARGET_LANGUAGE.get(normalize_target(target)) == "zh":
        if language in EUROPEAN:
            return f"{language}-zh-subtitle-v2"
        return {"en": EN_PROMPT_VERSION, "ko": KO_PROMPT_VERSION}.get(language, PROMPT_VERSION)
    return f"{source_language_of(language)}-{normalize_target(target)}-subtitle-v2"
MAX_PREVIOUS = 5
MAX_HISTORY = 50
OBSERVED_CONTEXT = 'first_observed_project_revision'    # not what a request or an edit read: see _observed_context
BATCH_PROBLEM_KEY = "*"
PROVIDER_STAGE = "subtitle_translation"
BUDGET_OPERATION = "polish"
MAX_GLOSSARY_PAIRS_PER_BATCH = 80
RECOMMENDED_BATCH_ITEMS = 40  # 80 was faster but failed representative semantic review.

UNTRANSLATED = "untranslated"
DONE = "done"
NEEDS_UPDATE = "needs_update"
FAILED = "failed"
MANUAL = "manual"
STATUSES = (UNTRANSLATED, DONE, NEEDS_UPDATE, FAILED, MANUAL)

ORIGIN_AI = "ai"
ORIGIN_MANUAL = "manual"

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    HEAD_KEY: {"type": "string"},
                    "translation": {"type": "string"},
                },
                "required": ["id", HEAD_KEY, "translation"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}

_SPLIT_ID = re.compile(r"^(?P<parent>.+)-split-[0-9a-f]{8}$")
_TIMESTAMP = re.compile(
    r"-->|\b\d{1,2}:\d{2}:\d{2}(?:[,.]\d{1,3})?\b|\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]"
)
_TARGET_ALIASES = {
    "zh-hans": "zh-Hans", "zh": "zh-Hans", "zh-cn": "zh-Hans", "zh-sg": "zh-Hans",
    "hans": "zh-Hans", "simplified": "zh-Hans", "简体中文": "zh-Hans",
    "zh-hant": "zh-Hant", "zh-tw": "zh-Hant", "zh-hk": "zh-Hant", "zh-mo": "zh-Hant",
    "hant": "zh-Hant", "traditional": "zh-Hant", "繁體中文": "zh-Hant", "繁体中文": "zh-Hant",
    "en": "en", "en-us": "en", "en-gb": "en", "english": "en", "英语": "en", "英文": "en",
    "ja": "ja", "ja-jp": "ja", "jp": "ja", "japanese": "ja", "日语": "ja", "日文": "ja", "日本語": "ja",
    "ko": "ko", "ko-kr": "ko", "kr": "ko", "korean": "ko", "韩语": "ko", "韩文": "ko", "한국어": "ko",
    "es": "es", "es-es": "es", "es-mx": "es", "spanish": "es", "español": "es", "西班牙语": "es",
    "de": "de", "de-de": "de", "german": "de", "deutsch": "de", "德语": "de",
    "fr": "fr", "fr-fr": "fr", "french": "fr", "français": "fr", "法语": "fr",
    "pt": "pt", "pt-br": "pt-BR", "pt-pt": "pt-PT", "portuguese": "pt", "português": "pt", "葡萄牙语": "pt",
    "it": "it", "it-it": "it", "italian": "it", "italiano": "it", "意大利语": "it",
    "ru": "ru", "ru-ru": "ru", "russian": "ru", "русский": "ru", "俄语": "ru",
}


# ---------------------------------------------------------------------------
# Small helpers


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_source(text: Any) -> str:
    """Line endings unified, no half characters, outer whitespace stripped (sha basis)."""
    return whole(str(text or "")).replace("\r\n", "\n").replace("\r", "\n").strip()


def source_sha(text: Any) -> str:
    return hashlib.sha256(normalize_source(text).encode("utf-8")).hexdigest()[:16]


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8", AS_JSON)).hexdigest()[:16]


def clean_translation(text: Any) -> str:
    """Strip each line and drop blank lines (a blank line ends an SRT block)."""
    lines = [line.strip() for line in normalize_source(text).split("\n")]
    return "\n".join(line for line in lines if line)


def normalize_target(target: Any) -> str:
    value = str(target or "").strip()
    if not value:
        return DEFAULT_TARGET
    resolved = _TARGET_ALIASES.get(value.casefold().replace("_", "-"))
    if resolved is None:
        raise ValueError(f"unsupported translation target: {value}")
    return resolved


def normalize_glossary(pairs: Any) -> tuple[tuple[str, str], ...]:
    """(source term, target term) pairs; accepts tuples or mappings."""
    if isinstance(pairs, Mapping):
        pairs = list(pairs.items())
    result: dict[str, str] = {}
    for item in pairs or ():
        if isinstance(item, Mapping):
            ja = item.get("ja", item.get("source", item.get("term", "")))
            zh = item.get("zh", item.get("target", item.get("translation", "")))
        else:
            try:
                ja, zh = item
            except (TypeError, ValueError):
                continue
        ja, zh = str(ja or "").strip(), str(zh or "").strip()
        if ja and zh:
            result[ja] = zh
    return tuple(sorted(result.items()))


def glossary_digest(pairs: Any) -> str:
    normalized = normalize_glossary(pairs)
    return _digest(normalized) if normalized else ""


def _is_hiragana(code: int) -> bool:
    return 0x3041 <= code <= 0x309F


def _is_katakana(code: int) -> bool:
    return 0x30A1 <= code <= 0x30FA or code in (0x30FC, 0x30FD, 0x30FE) or 0x31F0 <= code <= 0x31FF or 0xFF66 <= code <= 0xFF9D


def _is_han(code: int) -> bool:
    return (0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0xF900 <= code <= 0xFAFF
            or 0x20000 <= code <= 0x2FA1F)


def script_counts(text: str) -> dict[str, int]:
    counts = {"hiragana": 0, "katakana": 0, "han": 0, "other": 0}
    for char in str(text or ""):
        code = ord(char)
        if char == "々":  # 々 is Japanese-only
            counts["hiragana"] += 1
        elif _is_hiragana(code):
            counts["hiragana"] += 1
        elif _is_katakana(code):
            counts["katakana"] += 1
        elif _is_han(code):
            counts["han"] += 1
        elif unicodedata.category(char).startswith(("L", "N")):
            counts["other"] += 1
    return counts


def _content(text: str) -> str:
    return "".join(
        char.casefold() for char in str(text or "")
        if not char.isspace() and not unicodedata.category(char).startswith(("P", "Z", "S"))
    )


# ---------------------------------------------------------------------------
# Records container


def _metadata(project) -> dict:
    meta = getattr(project, "generation_metadata", None)
    if not isinstance(meta, MutableMapping):
        meta = {}
        project.generation_metadata = meta
    return meta


def _empty_container(target: str = DEFAULT_TARGET) -> dict:
    return {"version": RECORDS_VERSION, "target": target, "records": {}, "history": []}


def _valid_container(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("records"), dict)


def records_of(project) -> dict[str, dict]:
    """The stored records (live dict; empty when the project has none)."""
    container = _metadata(project).get(RECORDS_KEY)
    return container["records"] if _valid_container(container) else {}


def container_target(project) -> str:
    from ..projects.document_read import read_value
    container = read_value(project,'generation_metadata',RECORDS_KEY)
    try:
        return normalize_target(container.get("target")) if _valid_container(container) else DEFAULT_TARGET
    except ValueError:
        return DEFAULT_TARGET


def _record(text: str, source_text: str, *, origin: str, status: str = DONE, target: str = DEFAULT_TARGET,
            model: str = "", provider: str = "", prompt_version: str = "", glossary: str = "",
            context_sha: str = "", previous: Sequence[Mapping] = (), **extra: Any) -> dict:
    record = {
        "text": str(text or ""),
        "source_text": str(source_text or ""),
        "source_sha": source_sha(source_text),
        "origin": origin,
        "status": status,
        "target": target,
        "model": str(model or ""),
        "provider": str(provider or ""),
        "prompt_version": str(prompt_version or ""),
        "glossary_digest": str(glossary or ""),
        "context_sha": str(context_sha or ""),
        "updated_at": _now(),
        "previous": [dict(item) for item in previous][:MAX_PREVIOUS],
    }
    record.update({key: value for key, value in extra.items() if value is not None})
    return record


def _pushed_previous(old: Mapping | None) -> list[dict]:
    if not isinstance(old, Mapping):
        return []
    history = [dict(item) for item in old.get("previous", ()) if isinstance(item, Mapping)]
    if str(old.get("text") or ""):
        entry = {key: old.get(key, "") for key in ("text", "origin", "source_text", "updated_at")}
        history.insert(0, entry)
    return history[:MAX_PREVIOUS]


def _append_history(container: dict, entry: Mapping) -> None:
    history = container.get("history")
    if not isinstance(history, list):
        history = []
    history.append({"at": _now(), **dict(entry)})
    container["history"] = history[-MAX_HISTORY:]


def _migrated_container(meta: Mapping, cues: Sequence, *, copy_records=True, stamp=None) -> tuple[dict | None, bool]:
    """Container after legacy migration/reconciliation, on a copy.

    Returns ``(container_or_None, changed)``. ``None`` means the project has no
    translations at all and nothing is created.
    """
    stored = meta.get(RECORDS_KEY)
    legacy = meta.get(RENDER_KEY)
    legacy = legacy if isinstance(legacy, Mapping) else {}
    if not _valid_container(stored) and not any(str(v or "").strip() for v in legacy.values()):
        return None, False
    container = (_json_copy(stored) if copy_records else
        {**stored, 'records':dict(stored['records']), 'history':list(stored['history']) if isinstance(stored.get('history'),list) else []}) if _valid_container(stored) else _empty_container()
    changed = not _valid_container(stored)
    container.setdefault("version", RECORDS_VERSION)
    container.setdefault("target", DEFAULT_TARGET)
    if not isinstance(container.get("history"), list):
        container["history"] = []
    records = container["records"]
    texts = {str(cue.id): str(cue.text or "") for cue in cues}
    target = container_target_value(container)
    adopted = 0
    for cue_id, value in legacy.items():
        cue_id, text = str(cue_id), str(value or "")
        if not text.strip():
            continue
        record = records.get(cue_id)
        if not isinstance(record, Mapping):
            # Old {cue_id: text} data: origin unknown -> protected as manual.
            records[cue_id] = _record(text, texts.get(cue_id, ""), origin=ORIGIN_MANUAL, target=target,
                                      legacy=True, updated_at=stamp)
            adopted += 1
        elif cue_id in texts and str(record.get("text") or "") != text:
            # The render view was edited outside the records (legacy command
            # path): that is a manual translation of the current Japanese.
            records[cue_id] = _record(text, texts[cue_id], origin=ORIGIN_MANUAL, target=target,
                                      previous=_pushed_previous(record), updated_at=stamp)
            adopted += 1
    if adopted:
        changed = True
        _append_history(container, {"kind": "migrate", "records": adopted, **({"at": stamp} if stamp else {})})
    return container, changed


def container_target_value(container: Mapping) -> str:
    try:
        return normalize_target(container.get("target"))
    except ValueError:
        return DEFAULT_TARGET


def migrate(project) -> bool:
    """Create/reconcile records from the legacy render dict. Idempotent.

    Old projects with only ``translations`` get one record per entry with
    origin "manual" and ``legacy: True`` (source sha = current cue text).
    A render-view entry that differs from its record (written by the legacy
    ``SetCueTranslationCommand``) is adopted as a manual edit. Absence from
    the view never deletes a record. Projects without translations are left
    untouched.
    """
    meta = _metadata(project)
    container, changed = _migrated_container(meta, list(getattr(project, "cues", ()) or ()))
    if changed and container is not None:
        meta[RECORDS_KEY] = container
    return changed


def _ensure_container(project) -> dict:
    migrate(project)
    meta = _metadata(project)
    if not _valid_container(meta.get(RECORDS_KEY)):
        meta[RECORDS_KEY] = _empty_container()
    return meta[RECORDS_KEY]


# ---------------------------------------------------------------------------
# Derived status


def status_of(record: Mapping | None, text: str, *, target: str | None = None) -> str:
    if not isinstance(record, Mapping):
        return UNTRANSLATED
    if record.get("status") == FAILED:
        return FAILED
    if not str(record.get("text") or "").strip():
        return UNTRANSLATED
    if record.get("merge_missing") or record.get("merge_stale") or record.get("split_estimate"):
        return NEEDS_UPDATE
    if str(record.get("source_sha") or "") != source_sha(text):
        return NEEDS_UPDATE
    if target and record.get("target") and str(record.get("target")) != normalize_target(target):
        return NEEDS_UPDATE
    if record.get("origin") == ORIGIN_MANUAL:
        return MANUAL
    return DONE


@measured('statuses')
def statuses(project, *, target: str | None = None) -> dict[str, str]:
    records = records_of(project)
    count('status_cues_scanned', len(project.cues))
    count('status_records_observed', len(records))
    result = {cue.id: status_of(records.get(cue.id), cue.text, target=target) for cue in project.cues}
    dependent = {key:record for key,record in records.items() if record.get('source_context_identity')
                 and result.get(key) in {DONE,MANUAL}}
    if dependent:
        source = translation_context_source(project)
        for cue_id,record in dependent.items():
            if context_identity(source,cue_id,int(record.get('source_context_cues',3))) != record['source_context_identity']:
                result[cue_id] = NEEDS_UPDATE
    from ..glossary.translation_terms import rule_version, freeze, policy_of
    meta = getattr(project, 'generation_metadata', None) or {}
    if records and (_has_term_configuration(meta) or any(r.get('terminology_version') for r in records.values())):
        # Status derivation needs text and nearby cues, not a provider task's
        # deep copy of records, history, references and recovery candidates.
        policy = freeze(policy_of(project))
        language = _translation_language(project, policy.value)
        eligible = _source_cue_ids(project, language)
        ordered = sorted((c for c in project.cues if c.id in eligible), key=lambda c: (c.start_ms,c.end_ms,c.id))
        pairs = normalize_glossary(meta.get('translation_glossary', ()))
        default_target = container_target(project)
        previous_cache = getattr(project, '_translation_status_memo', None)
        signature = (policy.serialized, pairs, language)
        old = previous_cache[1] if previous_cache is not None and previous_cache[0] == signature else {}
        current = {}
        for index, cue in enumerate(ordered):
            record = records.get(cue.id, {})
            if result[cue.id] != DONE:
                continue
            direction = target or record.get('target') or default_target
            text = cue.text
            key = (direction, text, str(record.get('text') or ''), record.get('terminology_version'))
            cached = old.get(cue.id)
            if cached is not None and cached[0] == key and len(cached) == 3:
                expected, needs_update = cached[1:]
                count('status_rule_cache_hits')
            else:
                from ..glossary.translation_terms import effective_policy, relevant, validation_issues
                rules = relevant(effective_policy(policy, pairs, language, direction), language, direction, cue.text)
                expected = rule_version(policy, pairs, language, direction, text)
                needs_update = bool(validation_issues(cue.text, str(record.get('text') or ''), rules))
            current[cue.id] = (key, expected, needs_update)
            if needs_update:
                result[cue.id] = NEEDS_UPDATE
        # One memo per instance. Exact inputs also detect direct assignments.
        project._translation_status_memo = (signature, current)
    return result


def cue_status(project, cue, *, target: str | None = None) -> str:
    return statuses(project, target=target).get(cue if isinstance(cue, str) else cue.id, UNTRANSLATED)


def ids_with_status(project, wanted: Iterable[str], *, target: str | None = None) -> list[str]:
    wanted = set(wanted)
    states = statuses(project, target=target)
    eligible = _source_cue_ids(project)
    ordered = sorted(project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    return [cue.id for cue in ordered if cue.id in eligible and states[cue.id] in wanted]


def _kept_failure(record: Mapping | None, text: str) -> str:
    """Why the last attempt at this caption failed, when its earlier translation was kept.

    apply_translation_result leaves such a record's status alone and only notes ``last_error``.
    The note is about the text of that attempt: an edited caption has not failed yet.
    """
    if not isinstance(record, Mapping) or record.get("source_sha") != source_sha(text):
        return ""
    return str(record.get("last_error") or "")


def failed_translations(project, *, target: str | None = None, attempted: Iterable[str] = ()) -> dict[str, str]:
    """Cue id -> error of every caption whose last translation attempt failed, in timeline order.

    Wider than the FAILED status: a retry that failed on a caption which needs an update keeps the old
    text and stays NEEDS_UPDATE. ``attempted`` adds captions of a run just made whose old text is still good.
    """
    records, attempted = records_of(project), set(attempted)
    texts = {cue.id: cue.text for cue in project.cues}
    states = statuses(project, target=target)
    wanted = {cue_id for cue_id, state in states.items()
              if state == FAILED or ((state == NEEDS_UPDATE or cue_id in attempted)
                                     and _kept_failure(records.get(cue_id), texts[cue_id]))}
    eligible = _source_cue_ids(project)
    ordered = sorted(project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    return {cue.id: str((records[cue.id].get("error") if states[cue.id] == FAILED
                         else records[cue.id].get("last_error")) or "")
            for cue in ordered if cue.id in wanted and cue.id in eligible}


def status_counts(project, *, target: str | None = None) -> dict[str, int]:
    counts = {name: 0 for name in STATUSES}
    states = statuses(project, target=target)
    eligible = _source_cue_ids(project)
    for cue in project.cues:
        if cue.id in eligible:
            counts[states[cue.id]] += 1
    return counts


@measured('translation_view')
def translation_view(project, *, target: str | None = None, include_status=True, cue_ids=None) -> dict[str, dict]:
    """{cue_id: {text, status, origin, target}} for current cues (no mutation).

    Uses the migrated/reconciled records without writing them back, so it is
    safe for export and old projects.
    """
    from ..projects.document_read import read_cues, read_fields, root_of
    meta = read_fields(project, "generation_metadata") or {}
    container = meta.get(RECORDS_KEY)
    wanted = None if cue_ids is None else set(cue_ids)
    root = root_of(project)
    if wanted is not None and not include_status and root is not None:
        from ..timeline.caption_revision import editable
        cues = [editable(row) for key in wanted if (row := root.tree.get_by_id(key)) is not None]
    else:
        cues = list(read_cues(project))
        if wanted is not None and not include_status:
            cues = [c for c in cues if c.id in wanted]
    stored = container['records'] if _valid_container(container) else {}
    records = dict(stored) if wanted is None or include_status else {k:stored[k] for k in wanted if k in stored}
    default_target = container_target_value(container) if _valid_container(container) else DEFAULT_TARGET
    texts = {c.id:c.text for c in cues}
    legacy=meta.get(RENDER_KEY) or {}
    legacy_items=legacy.items() if wanted is None or include_status else ((key,legacy[key]) for key in wanted if key in legacy)
    for cue_id, value in legacy_items:
        text = str(value or '')
        old = records.get(cue_id)
        if text.strip() and (not isinstance(old, Mapping) or
                cue_id in texts and str(old.get('text') or '') != text):
            records[cue_id] = _record(text, texts.get(cue_id,''), origin=ORIGIN_MANUAL,
                target=default_target, legacy=not isinstance(old, Mapping))
    term_states = statuses(project, target=target) if include_status and (_has_term_configuration(meta) or any(r.get('terminology_version') for r in records.values())) else {}
    count('translation_view_scans')
    count('translation_view_full_scans', wanted is None or include_status)
    count('translation_records_observed', len(records))
    view = {}
    for cue in cues:
        if wanted is not None and cue.id not in wanted:continue
        record = records.get(cue.id)
        status = (term_states.get(cue.id) or status_of(record, cue.text, target=target)) if include_status else ''
        record = record if isinstance(record, Mapping) else {}
        view[cue.id] = {
            "text": str(record.get("text") or ""),
            "status": status,
            "origin": str(record.get("origin") or ""),
            "target": str(record.get("target") or default_target),
        }
    return view


def sync_render_view(project) -> dict[str, str]:
    """Rewrite ``translations`` = {cue_id: text} for current cues with text.

    needs_update / failed records keep showing their last text (the UI flags
    them). Records of cue ids that are gone stay stored (undo may bring them
    back) but are excluded from the view. Legacy edits of the view are first
    reconciled into the records (``migrate``).
    """
    migrate(project)
    return _rebuild_view(project)


def _rebuild_view(project) -> dict[str, str]:
    records = records_of(project)
    view = {}
    for cue in project.cues:
        record = records.get(cue.id)
        if isinstance(record, Mapping):
            text = str(record.get("text") or "")
            if text.strip():
                view[cue.id] = text
    meta = _metadata(project)
    if view or _valid_container(meta.get(RECORDS_KEY)) or RENDER_KEY in meta:
        meta[RENDER_KEY] = view
    return view


# ---------------------------------------------------------------------------
# Snapshots (one undo command per change)


def _json_copy(value):
    """Deep copy of JSON-shaped translation state.

    2026-10-22: a split copied the whole translation store five times with
    copy.deepcopy (~0.5 s on 2090 cues); a marshal round trip gives the same
    values about four times faster. Anything marshal cannot keep exactly
    falls back to deepcopy.
    """
    import marshal
    try:
        return marshal.loads(marshal.dumps(value))
    except (TypeError, ValueError):
        return copy.deepcopy(value)


def snapshot(project) -> dict[str, Any]:
    meta = _metadata(project)
    return {key: _json_copy(meta[key]) if key in meta else None for key in (RECORDS_KEY, RENDER_KEY)}


def restore_snapshot(project, state: Mapping[str, Any]) -> None:
    # Replaced below, never mutated in place. Holding the previous mapping
    # suffices for revision comparison; no third full-store copy is needed.
    old_records = records_of(project)
    meta = _metadata(project)
    for key in (RECORDS_KEY, RENDER_KEY):
        value = state.get(key)
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = _json_copy(value)
    new_records = records_of(project)
    for cue_id in old_records.keys() | new_records.keys():
        if old_records.get(cue_id) != new_records.get(cue_id):
            mark_manual_intent(project, cue_id)


def _has_term_configuration(meta):
    value = meta.get('translation_terminology')
    return bool(isinstance(value, Mapping) and value.get('libraries') or meta.get('translation_glossary'))


def _manual_term_version(source, cue_id, target, policy=None):
    from ..glossary.translation_terms import freeze, rule_version
    if source is None: return ''
    if not (source.terminology.get('libraries') or source.inline_pairs): return ''
    cue = source.cue(cue_id)
    if cue is None: return ''
    return rule_version(policy or freeze(source.terminology), source.inline_pairs, source.language, target,
                        cue.text)


def merged_snapshot(project, sources: Sequence, merged) -> tuple[dict, dict]:
    """Prepare a local merge without touching live state or making a request.

    The command installs this snapshot alongside its cue/word receipts, before
    notifying views. Keep each parent's provenance, including missing pieces,
    but remove consumed IDs from the live translation map. Undo owns the exact
    pre-merge snapshot; repeated merges carry missing/stale state forward.
    """
    from types import SimpleNamespace
    before = snapshot(project)
    shadow = SimpleNamespace(generation_metadata=_json_copy(before), cues=list(project.cues))
    container, _ = _migrated_container(shadow.generation_metadata, shadow.cues)
    if container is None:
        return before, _json_copy(before)
    shadow.generation_metadata[RECORDS_KEY] = container
    records = container['records']
    target = container_target_value(container)
    parts, missing, texts = [], [], []
    manual = stale = False
    for cue in sources:
        record = records.get(cue.id) or {}
        text = str(record.get('text') or '')
        if text.strip():
            texts.append(text)
        else:
            missing.append(cue.id)
        missing.extend(record.get('merge_missing') or ())
        stale = stale or bool(text.strip() and status_of(record, cue.text, target=target) not in (DONE, MANUAL))
        manual = manual or record.get('origin') == ORIGIN_MANUAL
        source_part = {
            'cue_id': cue.id, 'source_text': cue.text, 'text': text,
            'origin': record.get('origin', ''), 'target': record.get('target', target),
        }
        if record.get('download_track'):
            source_part['source_text'] = record.get('source_text', cue.text)
            for key in ('download_track', 'download_intervals', 'download_indices'):
                if key in record:
                    source_part[key] = copy.deepcopy(record[key])
        parts.extend(copy.deepcopy(record.get('merge_sources') or [source_part]))
    value = ''
    for text in texts:
        if not value:
            value = text
            continue
        # Preserve existing line breaks/spacing and punctuation, including
        # intentional repetitions. Without punctuation, a space marks the
        # old caption boundary in Chinese/Japanese as well as spaced languages.
        joined = value[-1:].isspace() or text[:1].isspace()
        punctuated = target in ('zh-Hans','zh-Hant','ja') and value[-1:] in '。！？!?，,；;：:、…'
        value += ('' if joined or punctuated else ' ') + text
    rejoined = _rejoined_split(records, sources, merged, target)
    for cue in sources:
        records.pop(cue.id, None)
    records[merged.id] = rejoined or _record(value, merged.text, origin=ORIGIN_MANUAL if manual else 'local_merge',
        target=target, merge_sources=parts, merge_missing=list(dict.fromkeys(missing)), merge_stale=stale)
    removed = {cue.id for cue in sources}
    shadow.cues = [cue for cue in shadow.cues if cue.id not in removed] + [merged]
    if hasattr(project, 'speakers') and status_of(records[merged.id], merged.text) in (DONE, MANUAL):
        # The merged translation counts as current from now on: record what it was read next to,
        # as a manual translation does, instead of leaving that to the next time the file is opened.
        view = copy.copy(project)
        view.cues = shadow.cues
        records[merged.id].update(_observed_context(translation_context_source(view), merged.id))
    _append_history(container, {'kind': 'local_merge', 'cue_ids': [cue.id for cue in sources], 'result_id': merged.id})
    _rebuild_view(shadow)
    return before, snapshot(shadow)


def _rejoined_split(records: Mapping, sources: Sequence, merged, target: str) -> dict | None:
    """Merging back every piece of one split restores that split's translation.

    Only when each source carries the same ``split_from`` and the merged text
    has exactly the content of the text that was split (2026-10-22)."""
    roots = [(records.get(cue.id) or {}).get('split_from') for cue in sources]
    if not roots or not all(isinstance(root, Mapping) for root in roots):
        return None
    first = roots[0]
    if any((root.get('cue_id'), root.get('translation')) != (first.get('cue_id'), first.get('translation'))
           for root in roots[1:]):
        return None
    # Punctuation counts: it may be all that a piece still missing holds.
    if not str(first.get('translation') or '').strip() or ''.join(merged.text.split()) != ''.join(str(first.get('source_text') or '').split()):
        return None
    origin = ORIGIN_MANUAL if first.get('origin') == ORIGIN_MANUAL else str(first.get('origin') or ORIGIN_AI)
    return _record(str(first['translation']), merged.text, origin=origin, target=target, rejoined_split=True)


# Japanese shinjitai whose Chinese form is another code point. The Traditional
# form is given; ``chinese_script.fold`` reaches the Simplified one.
_SHINJITAI = dict(zip(
    "遅対気発図読売続単変険戦実学体来国会広歳号帰当声楽数様薬鉄駅円絵権雑辺霊写処剣戻恵悪払抜択拡挙栄桜歩"
    "満灯焼獣県礼経緑総聴脳蔵覚観訳豊転軽酔釈関隠静顔騒験髪黙竜亀児両争仏価労区医営圧壊将尽届巻廃弾従応恋"
    "拝撃毎沢涙狭盗穏継装賛郷銭闘隣頼鶏麦黒齢渋浅残践伝団辞乱芸糸呉娯帯滞徴恒歴暦剤斉済増稲粋砕姫拠掲揺捜"
    "挿摂効収双囲圏堕塁壌奥嬢宝寝専峡巣庁径徳悩懐戯担挟断昼暁枢検楼横欧殴殻浄浜渇渓温湾湿滝潜炉点犠状独猟"
    "献畳痴禅秘称穂粛縁縄縦繊臓舎荘薫虚虫蚕蛍蛮覇覧触証誉謡譲逓遥醸鋳録陥隷顕駆髄麺黄",
    "遲對氣發圖讀賣續單變險戰實學體來國會廣歲號歸當聲樂數樣藥鐵驛圓繪權雜邊靈寫處劍戾惠惡拂拔擇擴舉榮櫻步"
    "滿燈燒獸縣禮經綠總聽腦藏覺觀譯豐轉輕醉釋關隱靜顏騷驗髮默龍龜兒兩爭佛價勞區醫營壓壞將盡屆卷廢彈從應戀"
    "拜擊每澤淚狹盜穩繼裝贊鄉錢鬥鄰賴雞麥黑齡澀淺殘踐傳團辭亂藝絲吳娛帶滯徵恆歷曆劑齊濟增稻粹碎姬據揭搖搜"
    "插攝效收雙圍圈墮壘壤奧孃寶寢專峽巢廳徑德惱懷戲擔挾斷晝曉樞檢樓橫歐毆殼淨濱渴溪溫灣濕瀧潛爐點犧狀獨獵"
    "獻疊癡禪祕稱穗肅緣繩縱纖臟舍莊薰虛蟲蠶螢蠻霸覽觸證譽謠讓遞遙釀鑄錄陷隸顯驅髓麵黃"))
# A split translation is cut after these rather than inside a phrase.
_CUT_AFTER = "，。！？!?、…；;：:～~」』）)"
_LINE_END_COMMAS = "，,、；;"


def _han_keys(text: str) -> list[str]:
    from .chinese_script import fold
    keys = []
    for char in str(text or ""):
        code = ord(char)
        keys.append(fold(_SHINJITAI.get(char, char)) if _is_han(code) else "")
    return keys


def _chinese_word_interiors(text: str) -> set[int]:
    """Offsets inside a Chinese word of ``text`` (jieba on the Simplified fold; empty if unavailable)."""
    try:
        import warnings
        from .chinese_script import to_simplified
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import jieba
        jieba.setLogLevel(60)
        simplified = to_simplified(text)
        if len(simplified) != len(text):
            simplified = text
        inside, cursor = set(), 0
        for word in jieba.lcut(simplified):
            if len(word) > 1:
                inside.update(range(cursor + 1, cursor + len(word)))
            cursor += len(word)
        return inside
    except Exception:  # noqa: BLE001 - word boundaries only refine the estimate
        return set()


def _source_weight(text: str) -> float:
    """Content length of one source half; kana count half (Chinese is denser than kana)."""
    total = 0.0
    for char in str(text or ""):
        if char.isspace() or unicodedata.category(char).startswith(("P", "Z", "S")):
            continue
        code = ord(char)
        total += 0.5 if _is_hiragana(code) or _is_katakana(code) else 1.0
    return total


def split_translation_text(left_source: str, right_source: str, translation: str,
                           target: str = DEFAULT_TARGET) -> tuple[str, str] | None:
    """Divide ``translation`` between the two halves of a split caption (local estimate).

    2026-10-22 (user report: after a razor split the second half's Chinese
    vanished). Each cut position of the translation is scored by
    - Han characters the halves share with it (日文汉字 / 新字体 folded to
      简繁 keys): ones only in the left half should stay left, and so on;
    - how far its content share is from the left half's share of the source;
    - a small preference for cutting after punctuation, and against cutting
      inside a doubled character (偷偷), a Chinese word (jieba: 第一次, 直觉)
      or a Latin/number run.
    Spaced targets are only cut between words. Returns ``None`` when the
    translation cannot be divided (too short, one word).
    """
    text = clean_translation(translation)
    if len(_content(text)) < 2:
        return None
    total = _source_weight(left_source) + _source_weight(right_source)
    share = _source_weight(left_source) / total if total else 0.5
    spaced = TARGET_LANGUAGE.get(normalize_target(target), "zh") not in ("zh", "ja")
    left_keys = {key for key in _han_keys(left_source) if key}
    right_keys = {key for key in _han_keys(right_source) if key}
    only_left, only_right = left_keys - right_keys, right_keys - left_keys
    keys = _han_keys(text)
    interiors = _chinese_word_interiors(text) if TARGET_LANGUAGE.get(normalize_target(target)) == "zh" else set()
    counts = [0]
    for char in text:
        counts.append(counts[-1] + (1 if _content(char) else 0))
    content_total = counts[-1]
    best = None
    # 2026-10-24 (caption marks, Codex): never cut inside an emoji or a combining sequence.
    from ..caption_style.text_marks import boundaries
    edges = set(boundaries(text))
    for k in range(1, len(text)):
        if k not in edges: continue
        before, after = text[k - 1], text[k]
        if spaced and not (before.isspace() or after.isspace()):
            continue
        if not spaced and (after in _CUT_AFTER or (before.isascii() and before.isalnum() and after.isascii() and after.isalnum())):
            continue
        if not counts[k] or counts[k] == content_total:
            continue
        violations = sum(1 for index, key in enumerate(keys)
                         if key and ((index < k and key in only_right) or (index >= k and key in only_left)))
        score = 0.5 * violations + abs(counts[k] / content_total - share)
        if before in _CUT_AFTER:
            score -= 0.2
        if before == after and not before.isspace():
            score += 0.3
        if k in interiors:
            score += 0.6
        candidate = (round(score, 6), abs(counts[k] / content_total - share), k)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        return None
    k = best[2]
    left, right = text[:k].rstrip(), text[k:].lstrip()
    if not spaced:
        left = left.rstrip(_LINE_END_COMMAS).rstrip() or left
    if not _content(left) or not _content(right):
        return None
    return left, right


def split_snapshot(project, parent, left, right, *, stamp=None) -> tuple[dict, dict]:
    """Translation records for splitting ``parent`` into ``left`` (same id) and ``right``.

    Like ``merged_snapshot``: prepared on a copy, installed by the split
    command with its cues, undone with them, no request. Both halves get a
    piece of the parent's translation (``split_translation_text``) marked
    ``split_estimate`` (status "needs update"); ``split_from`` keeps the whole
    sentence as the reference a later AI update reads. A translation that
    cannot be divided stays on the left half; the right one then waits for a
    translation with the same reference.
    """
    from types import SimpleNamespace
    before = snapshot(project)
    shadow = SimpleNamespace(generation_metadata=_json_copy(before), cues=list(project.cues))
    container, _ = _migrated_container(shadow.generation_metadata, shadow.cues,stamp=stamp)
    if container is None:
        return before, _json_copy(before)
    records = container['records']
    old = records.get(parent.id)
    text = str((old or {}).get('text') or '') if isinstance(old, Mapping) else ''
    if not text.strip():
        if not (isinstance(old, Mapping) and old.get('cleared')):
            return before, _json_copy(before)
        # A person took this translation away: that holds for both halves.
        shadow.generation_metadata[RECORDS_KEY] = container
        records.setdefault(left.id, _json_copy(old))  # sentence refinement gives the left half a new id too
        records[right.id] = _record('', right.text, origin=ORIGIN_MANUAL, target=container_target_value(container),
                                    cleared=True, updated_at=stamp)
        shadow.cues = [cue for cue in shadow.cues if cue.id != parent.id] + [left, right]
        _rebuild_view(shadow)
        return before, snapshot(shadow)
    shadow.generation_metadata[RECORDS_KEY] = container
    target = container_target_value(container)
    reference = copy.deepcopy(old.get('split_from')) if isinstance(old.get('split_from'), Mapping) else {
        'cue_id': parent.id, 'source_text': str(old.get('source_text') or parent.text), 'translation': text,
        'origin': str(old.get('origin') or '')}
    origin = ORIGIN_MANUAL if old.get('origin') == ORIGIN_MANUAL else 'local_split'
    pieces = split_translation_text(left.text, right.text, text, target)
    left_text, right_text = pieces if pieces else (text, '')
    records[left.id] = _record(left_text, left.text, origin=origin, target=target, previous=_pushed_previous(old),
                               split_estimate=True, split_from=reference,updated_at=stamp)
    records[right.id] = _record(right_text, right.text, origin=origin, target=target,
                                split_estimate=True, split_from=copy.deepcopy(reference),updated_at=stamp)
    shadow.cues = [cue for cue in shadow.cues if cue.id != parent.id] + [left, right]
    _append_history(container, {'kind': 'local_split', 'cue_id': parent.id, 'result_ids': [left.id, right.id],
                                'divided': pieces is not None, **({'at':stamp} if stamp else {})})
    _rebuild_view(shadow)
    return before, snapshot(shadow)


def translation_revisions(project) -> dict[str, int]:
    """Session-only monotonic edits; undo must not resurrect an in-flight request."""
    revisions = getattr(project, "_translation_revisions", None)
    if revisions is None:
        revisions = {}
        project._translation_revisions = revisions
    for a,b in vars(project).pop('_pending_translation_intents',()):
        from ..timeline.caption_revision import changed_translation_ids
        for key in changed_translation_ids(a,b):revisions[key]=revisions.get(key,0)+1
    return revisions


def mark_manual_intent(project, cue_id: str) -> None:
    revisions = translation_revisions(project)
    revisions[str(cue_id)] = revisions.get(str(cue_id), 0) + 1


def set_manual(project, cue_id: str, text: str, *, target: str | None = None) -> tuple[dict, dict]:
    """A person's translation of the current Japanese; returns (before, after).

    An empty text clears the translation (status becomes untranslated); the
    replaced text is kept in ``previous``.
    """
    cue_id = str(cue_id)
    cue = next((item for item in project.cues if item.id == cue_id), None)
    if cue is None:
        raise KeyError(cue_id)
    before = snapshot(project)
    if target is not None and normalize_target(target) != container_target(project):
        raise ValueError("译文语言已切换，请重新选择字幕后编辑")
    value = clean_translation(text)
    if not value and not records_of(project).get(cue_id):
        return before, before
    container = _ensure_container(project)
    records = container["records"]
    old = records.get(cue_id)
    if (isinstance(old, Mapping) and old.get("origin") == ORIGIN_MANUAL and str(old.get("text") or "") == value
            and old.get("source_sha") == source_sha(cue.text) and old.get("status") != FAILED
            and old.get("target") == container_target_value(container)
            and not old.get("legacy")):
        _rebuild_view(project)
        return before, snapshot(project)
    records[cue_id] = _record(value, cue.text, origin=ORIGIN_MANUAL, target=container_target_value(container),
                              previous=_pushed_previous(old), cleared=True if not value else None,
                              source_context_identity=context_identity(translation_context_source(project),cue_id,3),
                              source_context_cues=3,source_context_basis='manual_edit_revision')
    version = _manual_term_version(translation_source(project) if _has_term_configuration(_metadata(project)) else None,
                                   cue_id, container_target_value(container))
    from .punctuation_style import punctuation_epoch
    records[cue_id]['manual_punctuation_epoch'] = punctuation_epoch(project.studio_state)
    if version: records[cue_id]['terminology_version'] = version
    mark_manual_intent(project, cue_id)
    _append_history(container, {"kind": "manual", "cue_id": cue_id,
                               "target": container_target_value(container), "cleared": not bool(value)})
    _rebuild_view(project)
    return before, snapshot(project)


def manual_batch_state(project, values, *, source_values=None):
    """Prepare one records/render snapshot without mutating the live document.

    ``values`` is {cue_id: (text, expected_language)}. This is the bulk form
    of set_manual: reconcile once, retain associations, rebuild once. The
    command applies it via restore_snapshot so in-flight AI revisions advance.
    """
    before = snapshot(project)
    cues = {cue.id: cue for cue in project.cues}
    container, _changed = _migrated_container(before, project.cues, copy_records=False)
    if container is None:
        container = _empty_container()
    records = container["records"]
    term_source = translation_text_source(project) if _has_term_configuration(_metadata(project)) else None
    if source_values and term_source is not None:
        term_source = replace(term_source, cues=tuple(replace(cue, text=source_values.get(cue.id, cue.text)) for cue in term_source.cues))
    from ..glossary.translation_terms import freeze
    term_policy = freeze(term_source.terminology) if term_source is not None else None
    context_source=translation_context_source(project)
    if source_values:
        context_source=replace(context_source,cues=tuple(replace(c,text=source_values.get(c.id,c.text)) for c in context_source.cues))
    for cue_id, (text, language) in values.items():
        cue = cues.get(cue_id)
        old = records.get(cue_id)
        expected = str(old.get("target") or container_target_value(container)) if isinstance(old, Mapping) else container_target_value(container)
        if cue is None or normalize_target(language) != normalize_target(expected):
            raise ValueError("译文目标已删除或语言已改变，请重新预览")
        value = clean_translation(text)
        updated = dict(old or {})
        source_text = (source_values or {}).get(cue_id, cue.text)
        updated.update(_record(value, source_text, origin=ORIGIN_MANUAL, target=expected,
                               previous=_pushed_previous(old), cleared=True if not value else None,
                               source_context_identity=context_identity(context_source,cue_id,3),
                               source_context_cues=3,source_context_basis='manual_edit_revision'))
        if value:
            updated.pop("cleared", None)
        updated.pop("last_error", None)
        from .punctuation_style import punctuation_epoch
        updated["manual_punctuation_epoch"] = punctuation_epoch(project.studio_state)
        version = _manual_term_version(term_source, cue_id, expected, term_policy)
        if term_source is not None: updated['terminology_version'] = version
        else: updated.pop('terminology_version', None)
        updated.pop('terminology_warnings', None)
        records[cue_id] = updated
    _append_history(container, {"kind": "manual_batch", "cue_ids": list(values), "records": len(values)})
    view = {cue_id: str(record.get("text") or "") for cue_id, record in records.items()
            if cue_id in cues and isinstance(record, Mapping) and str(record.get("text") or "").strip()}
    return before, {RECORDS_KEY: container, RENDER_KEY: view}


def import_downloaded_translations(project, mapping: Mapping, *, target: str, track: Mapping) -> None:
    """Verified time-interval pairs enter the same records as editing/translation.

    Each pair retains its original track/interval receipt. Existing records are
    protected; edit status still derives from source_sha, so changed source text
    becomes needs_update. Unmatched source rows are not fabricated here.
    """
    container = _ensure_container(project)
    target = str(target or "")
    if not container["records"]:
        container["target"] = target
    cues = {cue.id: cue for cue in project.cues}
    for cue_id, item in mapping.items():
        if cue_id not in cues or cue_id in container["records"]:
            continue
        container["records"][cue_id] = _record(str(item["text"]), cues[cue_id].text,
            origin=ORIGIN_MANUAL, target=target, download_track=dict(track),
            download_intervals=list(item["source_intervals"]), download_indices=list(item["source_indices"]))
    _rebuild_view(project)


# ---------------------------------------------------------------------------
# Split / merge semantic mapping


def _receipts(project) -> Mapping:
    state = getattr(project, "studio_state", None) or {}
    timeline = state.get("caption_timeline") if isinstance(state, Mapping) else None
    instances = timeline.get("instances") if isinstance(timeline, Mapping) else None
    return instances if isinstance(instances, Mapping) else {}


def _parent_entry(cue_id: str, record: Mapping) -> dict:
    reference = record.get('split_from')
    if isinstance(reference, Mapping):
        return {'cue_id': str(reference.get('cue_id') or cue_id),
                'source_text': str(reference.get('source_text') or ''),
                'translation': str(reference.get('translation') or ''),
                'origin': str(reference.get('origin') or record.get('origin') or '')}
    return {"cue_id": cue_id, "source_text": str(record.get("source_text") or ""),
            "translation": str(record.get("text") or ""), "origin": str(record.get("origin") or "")}


def _candidates(cues: Sequence, records: Mapping, receipts: Mapping, *, target: str | None = None) -> list[dict]:
    ordered = sorted(cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    current = {cue.id for cue in ordered}
    split_parents = {match.group("parent") for cue_id in current if (match := _SPLIT_ID.match(cue_id))}

    def has_text(record):
        return isinstance(record, Mapping) and bool(str(record.get("text") or "").strip())

    orphans = [(rid, rec) for rid, rec in records.items()
               if rid not in current and has_text(rec) and normalize_source(rec.get("source_text"))]
    result = []
    for cue in ordered:
        status = status_of(records.get(cue.id), cue.text, target=target)
        if status not in (NEEDS_UPDATE, UNTRANSLATED) or not normalize_source(cue.text):
            continue
        receipt = receipts.get(cue.id) if isinstance(receipts, Mapping) else None
        bound = receipt.get("translation_parent_ids") if isinstance(receipt, Mapping) else None
        own = records.get(cue.id)
        # Current daily merges consume old live records and archive their
        # provenance in merge_sources. Read that archive within the imported
        # clip's explicit ancestry; do not resurrect consumed subtitle IDs.
        archived = own.get("merge_sources") if isinstance(own, Mapping) else None
        if bound and isinstance(archived, list):
            parents = [_parent_entry(str(part.get("cue_id", "")), part)
                       for part in archived if isinstance(part, Mapping)
                       and part.get("cue_id") in bound and has_text(part)]
            if parents:
                result.append(dict(cue_id=cue.id, kind="merge", status=status,
                                   source_text=cue.text, parents=parents))
                continue
        kind, parents = "", []
        match = _SPLIT_ID.match(cue.id)
        origin = (records.get(cue.id) or {}).get("split_from") if isinstance(records.get(cue.id), Mapping) else None
        if isinstance(origin, Mapping) and str(origin.get("translation") or "").strip():
            # 2026-10-22: a divided split keeps the whole sentence as its reference.
            result.append({
                "cue_id": cue.id, "kind": "split", "status": status, "source_text": cue.text,
                "parents": [{"cue_id": str(origin.get("cue_id") or ""),
                             "source_text": str(origin.get("source_text") or ""),
                             "translation": str(origin.get("translation") or ""),
                             "origin": str(origin.get("origin") or "")}],
            })
            continue
        if match:
            ancestor = match.group("parent")
            while ancestor:
                if has_text(records.get(ancestor)):
                    parents.append(ancestor)
                    break
                step = _SPLIT_ID.match(ancestor)
                ancestor = step.group("parent") if step else ""
            kind = "split" if parents else ""
        elif status == NEEDS_UPDATE and cue.id in split_parents:
            kind, parents = "split", [cue.id]
        if not kind:
            # Merge: the current text is exactly the concatenation of the
            # source texts of its own record and of records whose cues are gone.
            own = records.get(cue.id)
            pool = ([(cue.id, own)] if has_text(own) else []) + orphans
            receipt = receipts.get(cue.id) if isinstance(receipts, Mapping) else None
            bound = receipt.get("translation_parent_ids") if isinstance(receipt, Mapping) else None
            if bound:
                pool = [(rid, records[rid]) for rid in dict.fromkeys(bound) if has_text(records.get(rid))]
            remainder, chain = normalize_source(cue.text), []
            while remainder and pool:
                best = None
                for rid, rec in pool:
                    piece = normalize_source(rec.get("source_text"))
                    if piece and remainder.startswith(piece) and rid not in chain and (
                            best is None or len(piece) > len(best[1])):
                        best = (rid, piece)
                if best is None:
                    break
                chain.append(best[0])
                remainder = remainder[len(best[1]):].lstrip()
            if len(chain) >= 2 and not remainder:
                kind, parents = "merge", chain
            else:
                receipt = receipts.get(cue.id) if isinstance(receipts, Mapping) else None
                sources = (receipt.get("translation_parent_ids") or receipt.get("source_cue_ids")) if isinstance(receipt, Mapping) else None
                sources = [str(item) for item in sources or () if str(item)]
                linked = [sid for sid in dict.fromkeys(sources) if has_text(records.get(sid))]
                if len(sources) >= 2 and linked:
                    kind, parents = "merge", linked
        if kind and parents:
            result.append({
                "cue_id": cue.id, "kind": kind, "status": status, "source_text": cue.text,
                "parents": [_parent_entry(pid, records[pid]) for pid in dict.fromkeys(parents)],
            })
    by_parent: dict[str, list[str]] = {}
    for item in result:
        for parent in item["parents"]:
            by_parent.setdefault(parent["cue_id"], []).append(item["cue_id"])
    for item in result:
        item["group"] = list(dict.fromkeys(
            cue_id for parent in item["parents"] for cue_id in by_parent.get(parent["cue_id"], ())))
    return result


def split_merge_candidates(project, *, target: str | None = None) -> list[dict]:
    """needs_update/untranslated cues created by a split or merge.

    Each item: ``{cue_id, kind: "split"|"merge", status, source_text,
    parents: [{cue_id, source_text, translation, origin}], group}``. The parent
    translation is reference only; the caller retranslates these cues (the
    translation is never divided by character ratio nor copied to halves).
    """
    meta = getattr(project, "generation_metadata", None) or {}
    container, _ = _migrated_container(meta, list(project.cues))
    records = container["records"] if container else {}
    return _candidates(list(project.cues), records, _receipts(project), target=target)


# ---------------------------------------------------------------------------
# Snapshot of the project for a worker thread


@dataclass(frozen=True)
class SourceCue:
    id: str
    text: str
    start_ms: int
    end_ms: int
    speaker_id: str
    speaker_name: str
    index: int


@dataclass(frozen=True)
class TranslationSource:
    cues: tuple[SourceCue, ...]
    records: Mapping[str, Mapping]
    references: Mapping[str, tuple[dict, ...]]
    language: str = ""
    math_formulas: bool = False  # 2026-10-16 (ADR 0124): $…$ travels as ⟦Fn⟧ placeholders
    project_id: str = ''
    project_instance: int = 0
    content_revisions: Mapping[str, int] = field(default_factory=dict)
    revisions: Mapping[str, int] = field(default_factory=dict)
    target_at_start: str | None = None
    terminology: dict = field(default_factory=dict)
    inline_pairs: tuple = ()
    source_locale: str = ""

    def cue(self, cue_id: str) -> SourceCue | None:
        return self._index().get(cue_id)

    def _index(self) -> dict[str, SourceCue]:
        index = self.__dict__.get("_by_id")
        if index is None:
            index = {cue.id: cue for cue in self.cues}
            object.__setattr__(self, "_by_id", index)
        return index


def _translation_language(project, policy=None):
    from .language_rules import project_language
    from ..glossary.translation_terms import policy_of
    try: language = project_language(project)
    except Exception: language = ''
    if language not in SOURCE_LANGUAGES:
        tracks = (getattr(project, 'generation_metadata', None) or {}).get('subtitle_imports', {}).get('tracks', {})
        used = {cue.speaker_id for cue in project.cues}
        for role in ('original', 'independent'):
            known = {str(info.get('language') or '').split('-')[0] for identity, info in tracks.items()
                     if identity in used and info.get('role') == role and str(info.get('language') or '').split('-')[0] in SOURCE_LANGUAGES}
            if len(known) == 1:
                language = next(iter(known)); break
    if language not in SOURCE_LANGUAGES:
        policy = policy if policy is not None else policy_of(project)
        if policy['enabled']:
            directions = {lib['source_language'] for lib in policy['libraries']
                          if lib['id'] in policy['selected_ids'] and lib['source_language']}
            if len(directions) == 1: language = next(iter(directions))
    return language


def _source_cue_ids(project, language=None):
    """Known translation/foreign tracks never become new source owners."""
    language = source_language_of(_translation_language(project) if language is None else language)
    tracks = (getattr(project, 'generation_metadata', None) or {}).get('subtitle_imports', {}).get('tracks', {})
    return {cue.id for cue in project.cues if normalize_source(cue.text)
            and tracks.get(cue.speaker_id, {}).get('role') != 'translation'
            and str(tracks.get(cue.speaker_id, {}).get('language') or language).split('-')[0] == language}


def translation_source(project) -> TranslationSource:
    """Immutable copy of what translation needs; call on the UI thread."""
    speakers = {speaker.id: str(speaker.name or "") for speaker in getattr(project, "speakers", ())}
    from ..glossary.translation_terms import policy_of
    term_policy = policy_of(project)
    language = _translation_language(project, term_policy)
    from .segmentation_profiles import project_language_tag
    source_locale=project_language_tag(project)
    eligible = _source_cue_ids(project, language)
    ordered = [cue for cue in sorted(project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
               if cue.id in eligible]
    cues = tuple(SourceCue(cue.id, str(cue.text), int(cue.start_ms), int(cue.end_ms), str(cue.speaker_id),
                           speakers.get(cue.speaker_id, ""), index) for index, cue in enumerate(ordered))
    meta = getattr(project, "generation_metadata", None) or {}
    container, _ = _migrated_container(meta, list(project.cues))
    records = copy.deepcopy(container["records"]) if container else {}
    references = {item["cue_id"]: tuple(item["parents"])
                  for item in _candidates(list(project.cues), records, _receipts(project))}
    from .math_text import project_enabled
    from ..projects.studio_runtime_state import state_for
    editable = hasattr(project, 'render_settings') and hasattr(project, 'project_id')
    revisions = dict(state_for(project).content_revisions) if editable else {}
    return TranslationSource(cues, records, references, language, math_formulas=project_enabled(project),
                             project_id=str(getattr(project, 'project_id', '')), project_instance=id(project) if editable else 0,
                             content_revisions=revisions, revisions=dict(translation_revisions(project)),
                             target_at_start=container_target(project),
                             terminology=term_policy,
                             source_locale=source_locale,
                             inline_pairs=normalize_glossary(meta.get('translation_glossary', ())))


def translation_context_source(project):
    """Small chronological source view; no record/history deep copy."""
    from .segmentation_profiles import project_language_tag
    language=_translation_language(project);eligible=_source_cue_ids(project,language)
    speakers={s.id:s.name for s in project.speakers}
    ordered=sorted((c for c in project.cues if c.id in eligible),key=lambda c:(c.start_ms,c.end_ms,c.id))
    cues=tuple(SourceCue(c.id,c.text,c.start_ms,c.end_ms,c.speaker_id,speakers.get(c.speaker_id,''),i)
               for i,c in enumerate(ordered))
    return TranslationSource(cues,{}, {}, language=language,source_locale=project_language_tag(project))


def _observed_context(source, cue_id):
    """The context a translation is first seen in, for a record that has no request or edit of its own to name."""
    return dict(source_context_identity=context_identity(source,cue_id,3),source_context_cues=3,
                source_context_basis=OBSERVED_CONTEXT)


def prepare_context_dependencies(project):
    """Freeze a first observed context for old records before editing starts.

    It is explicitly not a reconstruction of the original HTTP request. New
    AI writes keep their actual request identity instead. Existing text,
    source version, manual origin and history remain unchanged.

    Only a translation that counts as current can go stale by its context. One that
    already waits for an update (the estimated halves of a split, a merge with a missing
    part) stays as the edit wrote it, or the edit history would meet a changed record.
    """
    records=records_of(project)
    missing=[key for key,record in records.items() if record.get('text') and not record.get('source_context_identity')]
    if not missing:return
    texts={cue.id:cue.text for cue in project.cues}
    missing=[key for key in missing if key in texts and status_of(records[key],texts[key]) in (DONE,MANUAL)]
    if not missing:return
    source=translation_context_source(project);container=_ensure_container(project)
    for key in missing:
        cue=source.cue(key);record=container['records'].get(key)
        if cue is None or status_of(record,cue.text) not in (DONE,MANUAL):continue
        container['records'][key]=dict(record,**_observed_context(source,key))


def translation_text_source(project) -> TranslationSource:
    """Text-only term-version input for manual edits; no provider evidence."""
    from ..glossary.translation_terms import policy_of
    policy=policy_of(project)
    language=_translation_language(project,policy)
    eligible=_source_cue_ids(project,language)
    ordered=sorted((c for c in project.cues if c.id in eligible),key=lambda c:(c.start_ms,c.end_ms,c.id))
    cues=tuple(SourceCue(c.id,str(c.text),int(c.start_ms),int(c.end_ms),str(c.speaker_id),'',i) for i,c in enumerate(ordered))
    return TranslationSource(cues,{}, {},language, terminology=policy,
        inline_pairs=normalize_glossary((project.generation_metadata or {}).get('translation_glossary',())))


def _as_source(project_or_source) -> TranslationSource:
    if isinstance(project_or_source, TranslationSource):
        return project_or_source
    return translation_source(project_or_source)


# ---------------------------------------------------------------------------
# Batching


@dataclass(frozen=True)
class BatchLine:
    id: str
    text: str
    speaker: str
    translate: bool
    translation: str = ""
    reference: tuple[dict, ...] = ()
    gap_before: bool = False
    speaker_id: str = ""


@dataclass(frozen=True)
class TranslationBatch:
    lines: tuple[BatchLine, ...]

    @property
    def items(self) -> tuple[BatchLine, ...]:
        return tuple(line for line in self.lines if line.translate)

    @property
    def target_ids(self) -> tuple[str, ...]:
        return tuple(line.id for line in self.lines if line.translate)

    @property
    def context(self) -> tuple[BatchLine, ...]:
        return tuple(line for line in self.lines if not line.translate)

    @property
    def source_chars(self) -> int:
        return sum(len(line.text) for line in self.items)

    def source_text(self, cue_id: str) -> str:
        return next((line.text for line in self.lines if line.id == cue_id), "")


def _current_translation(source: TranslationSource, cue: SourceCue,
                         known: Mapping[str, str] | None) -> str:
    if known and cue.id in known:
        return str(known[cue.id])
    record = source.records.get(cue.id)
    if status_of(record, cue.text) in (DONE, MANUAL):
        return str(record.get("text") or "")
    return ""


def _speaker_label(cue: SourceCue) -> str:
    name = cue.speaker_name.strip()
    return name if name and name != cue.speaker_id else ""


def plan_batches(project, cue_ids: Iterable[str] | None, *, max_items: int = 40, max_chars: int = 2400,
                 context_cues: int = 3, known_translations: Mapping[str, str] | None = None
                 ) -> list[TranslationBatch]:
    """Timeline-ordered batches of target cues with read-only neighbours.

    Each batch holds at most ``max_items`` targets and ``max_chars`` source
    characters (a single longer cue gets its own batch). Context = up to
    ``context_cues`` non-target cues before/after each target, with their
    existing current translations.
    """
    source = _as_source(project)
    max_items, context_cues = max(1, int(max_items)), max(0, int(context_cues))
    wanted = None if cue_ids is None else {str(item) for item in cue_ids}
    targets = [cue for cue in source.cues if wanted is None or cue.id in wanted]
    groups: list[list[SourceCue]] = []
    chars = 0
    for cue in targets:
        if not groups or len(groups[-1]) >= max_items or (groups[-1] and chars + len(cue.text) > max_chars):
            groups.append([])
            chars = 0
        groups[-1].append(cue)
        chars += len(cue.text)
    batches = []
    for group in groups:
        target_index = {cue.index for cue in group}
        indexes = set(target_index)
        for cue in group:
            indexes.update(range(max(0, cue.index - context_cues),
                                 min(len(source.cues), cue.index + context_cues + 1)))
        lines, previous = [], None
        for index in sorted(indexes):
            cue = source.cues[index]
            is_target = index in target_index
            lines.append(BatchLine(
                id=cue.id, text=cue.text, speaker=_speaker_label(cue), translate=is_target,
                translation="" if is_target else _current_translation(source, cue, known_translations),
                reference=tuple(source.references.get(cue.id, ())) if is_target else (),
                gap_before=previous is not None and index != previous + 1,
                speaker_id=cue.speaker_id,
            ))
            previous = index
        batches.append(TranslationBatch(tuple(lines)))
    return batches


# ---------------------------------------------------------------------------
# Prompt

_SYSTEM_PROMPT = """你是日语游戏实况视频的字幕翻译。把日语口语字幕翻译成自然、地道的{label}字幕。
规则：
1. 只翻译 lines 里 translate 为 true 的行：每个这样的 id 必须输出且只输出一条译文，按 output_ids 的顺序输出。translate 为 false 的行只是上下文（可能附已有译文 translation），不要输出它们。
2. 不要合并、拆分或调换字幕。一句话被拆成几条时，每条只翻译它自己的原文对应的部分。
3. translation 里只写译文本身，不要有时间码、序号、注释、解释、原文或罗马音。
4. 人名、角色名、技能名、道具名等专有名词按 glossary（日文 → 中文）统一译法。glossary 只用于翻译，不表示日文原文有错，不要改写或纠正日文。
5. 保留说话人的语气和情绪（惊叹、吐槽、口头禅），用简短的字幕口吻；语气词意译即可。
6. 译文必须是{label}，不要保留日文假名；无法意译的片假名专有名词可以音译或保留。{script_rule}
7. 带 reference 的行是由一条已翻译字幕拆分或合并而来：reference 给出原来那条（或几条）的日文与译文，只用于保持用词一致；只翻译本行原文的意思，不要照抄整句译文。
只输出 JSON：{{"items":[{{"id":"<原样的 id>","source_head":"<这一行原文的开头>","translation":"<译文>"}}]}}"""

_EN_SYSTEM_PROMPT = """你是英语游戏实况视频的字幕翻译。把英语口语字幕翻译成自然、地道的{label}字幕。
规则：
1. 只翻译 lines 里 translate 为 true 的行：每个这样的 id 必须输出且只输出一条译文，按 output_ids 的顺序输出。translate 为 false 的行只是上下文（可能附已有译文 translation），不要输出它们。
2. 不要合并、拆分或调换字幕。一句英文被拆成几条时，每条只翻译它自己的原文对应的部分，语序可以按中文习惯在本条内调整。
3. translation 里只写译文本身，不要有时间码、序号、注释、解释或英文原文。
4. 人名、角色名、技能名、道具名等专有名词按 glossary（英文 → 中文）统一译法。glossary 只用于翻译，不表示英文原文有错，不要改写或纠正英文。没有对照的游戏名、角色名用通行中文译名，没有通行译名时保留英文。
5. 保留说话人的语气和情绪（惊叹、吐槽、口头禅、梗），用简短的字幕口吻；俚语、脏话按语气意译，不逐词直译。
6. 译文必须是{label}，不要输出英文整句；GG、OK、HP、DPS 之类缩写和专有名词可以保留。{script_rule}
7. 带 reference 的行是由一条已翻译字幕拆分或合并而来：reference 给出原来那条（或几条）的英文与译文，只用于保持用词一致；只翻译本行原文的意思，不要照抄整句译文。
只输出 JSON：{{"items":[{{"id":"<原样的 id>","source_head":"<这一行原文的开头>","translation":"<译文>"}}]}}"""

_KO_SYSTEM_PROMPT = """你是韩语游戏实况视频的字幕翻译。把韩语口语字幕翻译成自然、地道的{label}字幕。
规则：
1. 只翻译 lines 里 translate 为 true 的行：每个这样的 id 必须输出且只输出一条译文，按 output_ids 的顺序输出。translate 为 false 的行只是上下文（可能附已有译文 translation），不要输出它们。
2. 不要合并、拆分或调换字幕。一句韩语被拆成几条时，每条只翻译它自己的原文对应的部分，语序可以按中文习惯在本条内调整。
3. translation 里只写译文本身，不要有时间码、序号、注释、解释、韩文原文或罗马字。
4. 人名、角色名、技能名、道具名等专有名词按 glossary（韩文 → 中文）统一译法。glossary 只用于翻译，不表示韩文原文有错，不要改写或纠正韩文。没有对照的游戏名、角色名用通行中文译名，没有通行译名时音译。
5. 保留说话人的语气和情绪（惊叹、吐槽、口头禅、梗），用简短的字幕口吻；敬语和语气词按语气意译，不逐词直译。
6. 译文必须是{label}，不要保留韩文；GG、OK、HP、DPS 之类缩写可以保留。{script_rule}
7. 带 reference 的行是由一条已翻译字幕拆分或合并而来：reference 给出原来那条（或几条）的韩文与译文，只用于保持用词一致；只翻译本行原文的意思，不要照抄整句译文。
只输出 JSON：{{"items":[{{"id":"<原样的 id>","source_head":"<这一行原文的开头>","translation":"<译文>"}}]}}"""

# 2026-10-19: Spanish / German / French / Portuguese / Italian / Russian -> Chinese.
_WORD_SYSTEM_PROMPT = """你是{source_label}游戏实况视频的字幕翻译。把{source_label}口语字幕翻译成自然、地道的{label}字幕。
规则：
1. 只翻译 lines 里 translate 为 true 的行：每个这样的 id 必须输出且只输出一条译文，按 output_ids 的顺序输出。translate 为 false 的行只是上下文（可能附已有译文 translation），不要输出它们。
2. 不要合并、拆分或调换字幕。一句话被拆成几条时，每条只翻译它自己的原文对应的部分，语序可以按中文习惯在本条内调整。
3. translation 里只写译文本身，不要有时间码、序号、注释、解释或{source_label}原文。
4. 人名、角色名、技能名、道具名等专有名词按 glossary（{source_label} → 中文）统一译法。glossary 只用于翻译，不表示原文有错，不要改写或纠正原文。没有对照的游戏名、角色名用通行中文译名，没有通行译名时保留原文。
5. 保留说话人的语气和情绪（惊叹、吐槽、口头禅、梗），用简短的字幕口吻；俚语、脏话按语气意译，不逐词直译。
6. 译文必须是{label}，不要输出{source_label}整句；GG、OK、HP、DPS 之类缩写和专有名词可以保留。{script_rule}
7. 带 reference 的行是由一条已翻译字幕拆分或合并而来：reference 给出原来那条（或几条）的原文与译文，只用于保持用词一致；只翻译本行原文的意思，不要照抄整句译文。
只输出 JSON：{{"items":[{{"id":"<原样的 id>","source_head":"<这一行原文的开头>","translation":"<译文>"}}]}}"""

_SCRIPT_RULES = {
    "zh-Hans": "使用简体字。",
    "zh-Hant": "直接用繁體字書寫（不要先寫簡體再轉換），用詞符合繁體中文讀者習慣。",
}

# Pairs without a Chinese target (2026-10-14): one prompt, written in English
# so every model reads the rules the same way whatever the two languages are.
_GENERIC_SYSTEM_PROMPT = """You translate the subtitles of {source_name} game live-stream videos into natural, idiomatic {target_name} subtitles.
The original subtitles come from automatic speech recognition and may contain small mistakes; translate the most likely intended meaning.
Rules:
1. Translate only the lines whose "translate" is true: output exactly one translation for each such id, in the order of output_ids. Lines with "translate": false are context only (they may carry an existing "translation"); do not output them.
2. Do not merge, split or reorder subtitles. When one sentence is split over several lines, translate only the part in each line's own text; word order may be adjusted inside a line.
3. Write only the translation itself in "translation": no timecodes, numbers, notes, explanations, romanization or original text.
4. Use the glossary ({source_name} -> {target_name}) for names of people, characters, skills and items. It is only for translation; it does not mean the original is wrong, so never rewrite or correct the original. Without a glossary entry use the established {target_name} name; if there is none, keep the original name or transliterate it.
5. Keep the speaker's tone and emotion (exclamations, banter, catchphrases, memes) in short, spoken subtitle style; translate slang by meaning, not word for word.
6. Write the translation in {target_name}. {target_rule} Abbreviations such as GG, OK, HP, DPS may stay as they are.
7. A line with "reference" was split from or merged with already translated subtitles: the reference gives the original line(s) and their translation only to keep the wording consistent. Translate only this line's own text; do not copy the whole reference translation.
Output JSON only: {{"items":[{{"id":"<id unchanged>","source_head":"<beginning of this line's own text>","translation":"<translation>"}}]}}"""

_TARGET_RULES = {
    "en": "Do not leave Chinese, Japanese or Korean sentences untranslated.",
    "ja": "Write natural Japanese with kana as a Japanese viewer expects; never copy a Chinese sentence as it is.",
    "ko": "Write in Hangul; do not leave Chinese characters or Japanese kana untranslated.",
    **{code: (f"Write natural {name} as a native viewer expects, with its accents and punctuation; "
              "do not leave Chinese, Japanese or Korean untranslated.")
       for code, name in (("es", "Spanish"), ("de", "German"), ("fr", "French"), ("pt", "Portuguese"),
                          ("it", "Italian"))},
    "ru": "Write natural Russian in Cyrillic; do not leave Chinese, Japanese, Korean or Latin-script sentences untranslated.",
}


def _batch_glossary(batch: TranslationBatch, pairs: Sequence[tuple[str, str]], source_language: str = "",
                    target: str = DEFAULT_TARGET) -> list[dict]:
    from ..glossary.translation_terms import matched_pairs
    source_key = source_language_of(source_language)
    target_key = TARGET_LANGUAGE.get(normalize_target(target), "zh")
    current = "\n".join(line.text for line in batch.lines if line.translate)
    context = "\n".join(line.text for line in batch.lines if not line.translate)
    required = matched_pairs(pairs, current, source_language)
    reference = [pair for pair in matched_pairs(pairs, context, source_language) if pair not in required]
    # The soft reference limit must never drop a currently required name.
    selected = required + reference[:max(0, MAX_GLOSSARY_PAIRS_PER_BATCH-len(required))]
    return [{source_key: term, target_key: value} for term, value in selected]



def build_messages(batch: TranslationBatch, *, target: str = DEFAULT_TARGET, game_context: str = "",
                   glossary_pairs: Any = (), speaker_names: Mapping[str, str] | None = None,
                   source_language: str = "", math: bool = False, terminology=None,
                   style_prompt: str = "", official_terms: Any = (), knowledge: str = "") -> list[dict[str, str]]:
    """System + user messages for one batch (JSON user payload).

    ``style_prompt`` (2026-12-08, translation styles) replaces the tone rule
    only; empty keeps the prompt exactly as it was.

    ``math`` (the project's math switch, ADR 0124): every ``$…$`` is sent as
    ⟦Fn⟧ (numbered per line) and the system prompt asks to keep them."""
    from .math_text import FORMULA_RULE, has_placeholders, mask_formulas
    shown = (lambda text: mask_formulas(text)[0]) if math else (lambda text: text)
    target = normalize_target(target)
    source_tag=source_language
    source_language=source_language_of(source_language)
    label = TARGET_LABELS[target]
    pairs = normalize_glossary(glossary_pairs)
    from ..glossary.translation_terms import effective_policy
    terminology = effective_policy(terminology, pairs, source_language, target)
    pairs = tuple((row['source'], row['target']) for library in terminology.value['libraries']
                  if library['id'] == '__inline_translation__' for row in library['terms'])
    names = {str(k): str(v) for k, v in (speaker_names or {}).items() if str(v or "").strip()}
    lines = []
    for line in batch.lines:
        row: dict[str, Any] = {"id": line.id, "text": shown(line.text), "translate": line.translate}
        speaker = names.get(line.speaker_id) or line.speaker
        if speaker:
            row["speaker"] = speaker
        if line.speaker_id:
            row["speaker_id"]=line.speaker_id
        if line.gap_before:
            row["gap_before"] = True
        if not line.translate and line.translation:
            row["translation"] = shown(line.translation)
        if line.translate and line.reference:
            row["reference"] = [{"text": shown(item.get("source_text", "")),
                                 "translation": shown(item.get("translation", ""))}
                                for item in line.reference]
        lines.append(row)
    english = source_language == "en"
    korean = source_language == "ko"
    from .european_text import LABELS as european_labels
    european_label = european_labels.get(source_language, "")
    chinese_target = TARGET_LANGUAGE[target] == "zh"
    source_name = LANGUAGE_NAMES[source_language_of(source_language)]
    target_name = LANGUAGE_NAMES[TARGET_LANGUAGE[target]]
    payload: dict[str, Any] = {
        "task": (f"{'英语' if english else '韩语' if korean else european_label or '日语'}字幕 → {label}字幕"
                 if chinese_target
                 else f"{source_name} subtitles -> {target_name} subtitles"),
        "target_language": label if chinese_target else target_name,
        "target": target,
        "prompt_version": prompt_version_for(source_language, target),
    }
    if str(game_context or "").strip():
        payload["game_context"] = str(game_context).strip()
    glossary = _batch_glossary(batch, pairs, source_language, target)
    if glossary:
        payload["glossary"] = glossary
    from ..glossary.translation_terms import relevant, PROMPT as TERM_PROMPT
    terms = relevant(terminology, source_language, target, '\n'.join(line.text for line in batch.lines if line.translate))
    reference_terms = relevant(terminology, source_language, target, '\n'.join(line.text for line in batch.lines if not line.translate))
    if reference_terms:
        payload['context_terminology'] = reference_terms[:MAX_GLOSSARY_PAIRS_PER_BATCH]
    payload['required_terms_by_id'] = {line.id: relevant(terminology, source_language, target, line.text)
                                      for line in batch.lines if line.translate}
    if terms:
        payload['translation_terminology'] = terms
    official_terms = list(official_terms or ())
    if official_terms:
        # 2026-12-09: Top-K names from installed official dictionaries (read-only).
        payload['official_dictionary'] = official_terms
    payload["lines"] = lines
    payload["output_ids"] = list(batch.target_ids)
    from .segmentation_profiles import profile_for,language_tag,VERSION
    source_profile=profile_for(source_tag or source_language)
    target_profile=profile_for(target)
    payload['language_policies']={
        'version':VERSION,
        'source':{'language':language_tag(source_tag or source_language),'rules':source_profile.fingerprint,'unit':source_profile.unit},
        'target':{'language':language_tag(target),'rules':target_profile.fingerprint,'unit':target_profile.unit,
                  'line_max':target_profile.line_max,'max_lines':target_profile.lines,'display_only':True}}
    if chinese_target:
        if european_label:
            system = _WORD_SYSTEM_PROMPT.format(source_label=european_label, label=label,
                                                script_rule=_SCRIPT_RULES[target])
        else:
            system = (_EN_SYSTEM_PROMPT if english else _KO_SYSTEM_PROMPT if korean
                      else _SYSTEM_PROMPT).format(label=label, script_rule=_SCRIPT_RULES[target])
    else:
        system = _GENERIC_SYSTEM_PROMPT.format(source_name=source_name, target_name=target_name,
                                               target_rule=_TARGET_RULES[TARGET_LANGUAGE[target]])
    if style_prompt:
        from .translation_styles import apply_style
        system = apply_style(system, style_prompt, chinese=chinese_target)
    if terms:
        system += '\n' + TERM_PROMPT
    if official_terms:
        from ..glossary.official_dictionary import TRANSLATION_RULE
        system += '\n' + TRANSLATION_RULE
    if knowledge:
        system += knowledge          # 2026-12-09: bound knowledge-base profiles
    if math and any(has_placeholders(row["text"]) for row in lines):
        system += "\n" + FORMULA_RULE
    system += ('\nKeep exactly the supplied output IDs and one translation record per ID. '
        'Never resegment or retime the source, pair by array position, or truncate meaning to meet a line width. '
        f'Target display wrapping uses {target_profile.unit}, at most {target_profile.lines} lines of {target_profile.line_max:g} units; '
        'the application handles display wrapping separately from timed-cue segmentation.')
    system += HEAD_RULE
    system += ('\nPreserve speaker identity, referents, negation, intention, actions, tone and established names. '
               'Context lines are read-only evidence for understanding; never copy their extra facts into an output line. '
               'Do not reinterpret a name or intentional self-correction as filler or silently remove a meaningful repetition.')
    from .translation_fidelity import source_quantities
    if any(source_quantities(row["text"], source_language) for row in lines if row["translate"]):
        system += ('\nPreserve the exact value, sign, percentage and specified currency for each output ID. '
                   'Equivalent localized numeral units are allowed (100億 = 100亿 = 10 billion); do not convert '
                   'currencies or borrow quantities from context. An independent number still needs a string translation.')
    if target in ('pt-BR','pt-PT'):system+='\nUse the selected Portuguese locale '+target+' without changing source spelling.'
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": whole(json.dumps(payload, ensure_ascii=False))},
    ]


def _max_tokens(batch: TranslationBatch) -> int:
    from ..providers.subtitle_request_policy import DEFAULT_OUTPUT_TOKENS
    return DEFAULT_OUTPUT_TOKENS


# ---------------------------------------------------------------------------
# Validation


def _letters(text: str) -> dict[str, int]:
    """Script counts plus Hangul syllables/jamo and ASCII letters."""
    counts = script_counts(text)
    counts["hangul"] = sum(1 for char in text if 0xAC00 <= ord(char) <= 0xD7A3 or 0x1100 <= ord(char) <= 0x11FF
                           or 0x3130 <= ord(char) <= 0x318F)
    counts["latin"] = sum(1 for char in text if char.isalpha() and (char.isascii() or 0xC0 <= ord(char) <= 0x24F))
    counts["cyrillic"] = sum(1 for char in text if 0x400 <= ord(char) <= 0x4FF)
    return counts


def _source_technical_latin_tokens(text: str) -> tuple[set[str], bool]:
    """Recognize source identifiers and multiword names for script validation.

    This only exempts spelling already present in the source; it does not
    claim that a translation is semantically correct.
    """
    matches = list(re.finditer(r'[A-Za-z][A-Za-z0-9]*', text))
    words = [match.group() for match in matches]
    stop = {'the', 'and', 'for', 'but', 'not', 'this', 'that', 'with', 'from',
            'you', 'your', 'our', 'are', 'was', 'were', 'have', 'has', 'will', 'can',
            'we', 'to', 'of', 'in', 'is', 'it', 'do', 'get', 'need', 'ready', 'be',
            'as', 'an', 'or', 'on', 'at', 'up', 'by', 'my', 'me', 'he', 'she', 'next',
            'grab', 'first', 'make', 'choose', 'select', 'want', 'go', 'know', 'about'}
    stop.update('ciao grazie buongiorno buonasera salve ragazzi il lo gli le la un una non sono che per con al del della quindi poi di da se'
                ' je tu nous vous les des et est pas une der die das und ist nicht ich du ein eine de que não para'.split())
    proper = [len(word) > 1 and word[0].isupper() and any(c.islower() for c in word[1:])
              and word.casefold() not in stop for word in words]
    intrinsic = [any(c.isdigit() for c in word) or
                 (len(word) > 1 and any(c.isupper() for c in word[1:]) and not word.isupper()) or
                 (2 <= len(word) <= 6 and word.isupper() and word.casefold() not in stop)
                 for word in words]
    allowed = set()
    for index, word in enumerate(words):
        adjacent_name = False
        if proper[index]:
            for other in (index - 1, index + 1):
                if 0 <= other < len(matches) and proper[other]:
                    left, right = sorted((index, other))
                    gap = text[matches[left].end():matches[right].start()]
                    adjacent_name |= bool(re.fullmatch(r'[\s-]+', gap))
        if intrinsic[index] or adjacent_name or proper[index]:
            allowed.add(word.casefold())
    return allowed, any(intrinsic)


def _nontechnical_latin_letters(output: str, allowed: set[str]) -> int:
    total = _letters(output)['latin'] + _letters(output)['cyrillic']
    exempt = sum(sum(char.isalpha() for char in match.group())
                 for match in re.finditer(r'[A-Za-z][A-Za-z0-9]*', output)
                 if match.group().casefold() in allowed)
    return max(0, total - exempt)


def validate_translation(source_text: str, text: str, target: str = DEFAULT_TARGET,
                         source_language: str = "", *, terms=()) -> str | None:
    """Reason a single translation is unusable, or None when acceptable."""
    output = clean_translation(text)
    if not output:
        return "empty"
    if _TIMESTAMP.search(output):
        return "timestamp"
    from ..glossary.translation_terms import validation_issues
    missing = validation_issues(source_text, output, terms)
    if missing:
        return 'terminology_mismatch:' + '; '.join(f"{row['source']} → {row['target']}" for row in missing)
    source = normalize_source(source_text)
    target_language = TARGET_LANGUAGE.get(normalize_target(target), "zh")
    if (target_language=='zh' and source.casefold().strip(' .!?') in {'no','not','never','non','mai'}
            and script_counts(output)['han'] and not re.search(r'不|没|否|无|未|非|别|勿|假|错',output)):
        return 'negation_mismatch'
    from .translation_fidelity import equivalent_standalone, quantity_mismatch
    numeric_source_language = source_language_of(source_language) if source_language else ""
    if quantity_mismatch(source, output, numeric_source_language, target_language):
        return 'number_mismatch'
    # Some subtitle rows are only one number. A valid equivalent does not
    # need target-script letters (e.g. 100億 -> 10000000000).
    if equivalent_standalone(source, output, numeric_source_language, target_language):
        return None
    if target_language != "zh":
        issue = _validate_foreign(source, output, target_language, source_language_of(source_language))
        if issue is None and target_language in {'en', 'de', 'it', 'fr', 'es', 'pt'}:
            from ..recognition.language_guard import conflict
            detected = conflict(output, target_language)
            if detected:
                from ..recognition.cache import record_run_event
                record_run_event('language_guard_stage_conflict', stage='translation', requested_language=target_language,
                                 language=detected)
                return f'not_{LANGUAGE_NAMES[target_language].lower()}'
        return issue
    if len(output) > 4 * len(source) + 20:
        return "too_long"
    if _letters(source)["hangul"]:
        # Korean -> Chinese (2026-10-19): Hangul must not come back.
        out = _letters(output)
        if _content(output) == _content(source):
            return "echo_source"
        if not out["han"]:
            return "korean_output" if out["hangul"] else "no_chinese"
        return "korean_output" if out["hangul"] > out["han"] else None
    src = script_counts(source)
    src_kana = src["hiragana"] + src["katakana"]
    if not src_kana and not src["han"]:
        # Latin / Cyrillic / digits / symbols only. A short token (GG, OK, a name)
        # may stay as it is; an English (2026-10-14) or European (2026-10-19)
        # sentence must come back as Chinese.
        letters = _letters(source)
        latin = letters["latin"] + letters["cyrillic"]
        if latin < 12 or len(source.split()) < 3:
            technical, _ = _source_technical_latin_tokens(source)
            if _content(output)==_content(source) and latin:
                tokens=re.findall(r'[^\W\d_]+',source,re.UNICODE)
                ordinary={'ciao','grazie','buongiorno','buonasera','salve','ragazzi','non','si','sì',
                          'hello','thanks','thank','you','yes','no','please','bueno','bonjour','merci'}
                if any(word.casefold() in ordinary for word in tokens) and not all(
                        word.casefold() in technical for word in tokens):
                    return 'echo_source'
            name=lambda value:bool(re.fullmatch(r'[A-Z][a-z]{3,}',value.strip(' .!?')))
            if (name(source) and name(output) and source.casefold()!=output.casefold()
                    and source.casefold() not in {'hello','thanks','grazie','buongiorno','buonasera'}):
                return 'entity_mismatch'
            return None
        out = script_counts(output)
        technical, has_identifier = _source_technical_latin_tokens(source)
        residual_latin = _nontechnical_latin_letters(output, technical)
        if not out["han"]:
            if (has_identifier and not residual_latin and len(source.split()) <= 8
                    and _content(output) == _content(source)):
                return None
            return "echo_source" if _content(output) == _content(source) else "no_chinese"
        if residual_latin > 2 * out["han"] and residual_latin >= 12:
            return "english_output"
        return None
    katakana_name = src["katakana"] > 0 and not src["hiragana"] and not src["han"]
    # A kanji-only word is often the same word in Chinese (期待, 反省, 注意).
    kanji_word = src["han"] > 0 and not src_kana
    out = script_counts(output)
    out_kana = out["hiragana"] + out["katakana"]
    source_content, output_content = _content(source), _content(output)
    if output_content == source_content:
        return None if katakana_name or kanji_word else "echo_source"
    if src_kana and len(source_content) >= 4 and source_content in output_content:
        return "echo_source"
    if not out["han"]:
        if katakana_name and not out["hiragana"]:
            return None
        return "japanese_output" if out_kana else "no_chinese"
    if out["hiragana"] >= 2 or out_kana / max(1, out_kana + out["han"]) > 0.5:
        return "japanese_output"
    return None


def _validate_foreign(source: str, output: str, target_language: str, source_language: str) -> str | None:
    """English / Japanese / Korean targets (2026-10-14); European targets (2026-10-19)."""
    src, out = _letters(source), _letters(output)
    src_cjk = src["han"] + src["hiragana"] + src["katakana"] + src["hangul"]
    # Chinese/Japanese -> English grows about three times in characters.
    factor = 8 if target_language in ("en", *EUROPEAN) and src_cjk else 4
    if len(output) > factor * len(source) + 30:
        return "too_long"
    out_kana = out["hiragana"] + out["katakana"]
    # A short Latin token (GG, OK, a name) may stay as it is.
    latin_token = not src_cjk and (src["latin"] + src["cyrillic"] < 12 or len(source.split()) < 3)
    if _content(output) == _content(source):
        if latin_token:
            return None
        # A short kanji word is often the same word in Japanese (注意, 期待).
        if target_language == "ja" and source_language == "zh" and src["han"] <= 4 and not src["latin"]:
            return None
        return "echo_source"
    if target_language == "en":
        # A kept name (I love 原神) is fine; untranslated phrases are not.
        cjk = out["han"] + out_kana + out["hangul"]
        if cjk > out["latin"] or (cjk >= 3 and cjk >= 0.3 * (cjk + out["latin"])):
            return "not_english"
        return None
    if target_language == "ko":
        if not out["hangul"]:
            return None if latin_token or not (src_cjk or src["latin"]) else "not_korean"
        if out["han"] + out_kana > out["hangul"]:
            return "not_korean"
        return None
    if target_language == "ru":
        # Russian is written in Cyrillic; a kept Latin name is fine, untranslated phrases are not.
        other = out["han"] + out_kana + out["hangul"] + out["latin"]
        if out["cyrillic"] == 0 and not latin_token:
            return "not_russian"
        if other > out["cyrillic"] and other >= 3:
            return "not_russian"
        return None
    if target_language in EUROPEAN:
        cjk = out["han"] + out_kana + out["hangul"]
        if cjk > out["latin"] or (cjk >= 3 and cjk >= 0.3 * (cjk + out["latin"])) or out["cyrillic"] > out["latin"]:
            return f"not_{LANGUAGE_NAMES[target_language].lower()}"
        return None
    # Japanese
    if out["hangul"] > out_kana + out["han"]:
        return "not_japanese"
    if not out_kana and not out["han"]:
        if latin_token or not (src_cjk or src["latin"]):
            return None
        return "not_japanese"
    if out["latin"] > 2 * (out_kana + out["han"]) and out["latin"] >= 12:
        return "not_japanese"
    if source_language == "zh" and not out_kana and out["han"] >= 8:
        return "chinese_output"
    return None


def _strip_fences(text: str) -> str:
    value = str(text or "").strip()
    if value.startswith("```"):
        rows = value.splitlines()
        if rows and rows[0].strip().startswith("```"):
            rows = rows[1:]
        if rows and rows[-1].strip() == "```":
            rows = rows[:-1]
        value = "\n".join(rows).strip()
    start, end = value.find("{"), value.rfind("}")
    if value[:1] != "[" and start >= 0 and end > start:
        value = value[start:end + 1]
    return value


def _payload_items(payload: Any) -> list | None:
    if isinstance(payload, (str, bytes)):
        try:
            payload = json.loads(_strip_fences(payload.decode("utf-8") if isinstance(payload, bytes) else payload))
        except (ValueError, UnicodeDecodeError):
            return None
    payload = whole(payload)
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, Mapping):
        return None
    for key in ("items", "translations", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    if payload and all(isinstance(value, str) for value in payload.values()):
        return [{"id": key, "translation": value} for key, value in payload.items()]
    return None


def answer_heads(batch: TranslationBatch, payload: Any, *, math=False) -> dict[str, str]:
    """{answered id: own / other / unknown}: whose beginning each translation was given."""
    from .math_text import mask_formulas
    wanted = set(batch.target_ids)
    heads: dict[str, Any] = {}
    for raw in _payload_items(payload) or ():
        if isinstance(raw, Mapping) and str(raw.get("id") or "").strip() in wanted:
            heads.setdefault(str(raw["id"]).strip(), raw.get(HEAD_KEY))
    return head_states([(line.id, mask_formulas(line.text)[0] if math else line.text) for line in batch.lines], heads)


def validate_response(batch: TranslationBatch, payload: Any, target: str = DEFAULT_TARGET,
                      source_language: str = "", *, terminology=None, math=False, merged=False,
                      doubt=False) -> tuple[dict[str, str], dict[str, str]]:
    """``(accepted {id: text}, problems {id: reason})`` for one batch.

    Unknown ids are reported under their own id; batch-level notes (order,
    identical duplicates, malformed rows) under ``BATCH_PROBLEM_KEY``. A
    reordered answer is accepted by id. A translation that belongs to another line is
    ``misaligned``; ``merged`` / ``doubt`` ask for more care (translation_alignment.out_of_place).
    """
    expected = list(batch.target_ids)
    expected_set = set(expected)
    accepted: dict[str, str] = {}
    problems: dict[str, str] = {}
    notes: list[str] = []
    items = _payload_items(payload)
    if items is None:
        return {}, {**{cue_id: "malformed_response" for cue_id in expected}, BATCH_PROBLEM_KEY: "malformed_response"}
    seen: dict[str, str] = {}
    order: list[str] = []
    conflicts: set[str] = set()
    for raw in items:
        if not isinstance(raw, Mapping):
            notes.append("malformed_item")
            continue
        identifier=raw.get('id')
        cue_id=str(identifier).strip() if identifier is not None and not isinstance(identifier,bool) else ''
        value = raw.get("translation", raw.get("text"))
        if isinstance(value,(dict,list,bool)):
            problems[cue_id]='malformed_translation_type'
            continue
        text = "" if value is None else str(value)
        if cue_id not in expected_set:
            problems[cue_id or "?"] = "unknown_id"
            continue
        if cue_id in seen:
            if clean_translation(seen[cue_id]) != clean_translation(text):
                conflicts.add(cue_id)
            else:
                notes.append("duplicate_id")
            continue
        seen[cue_id] = text
        order.append(cue_id)
    for cue_id in expected:
        if cue_id in conflicts:
            problems[cue_id] = "duplicate_id"
        elif cue_id not in seen:
            problems.setdefault(cue_id, "missing")
        else:
            from ..glossary.translation_terms import relevant
            source_text = batch.source_text(cue_id)
            terms = relevant(terminology, source_language, target, source_text)
            if math:
                from .math_text import mask_formulas
                source_text = mask_formulas(source_text)[0]
                terms = relevant(terminology, source_language, target, source_text)
            reason = validate_translation(source_text, seen[cue_id], target, source_language, terms=terms)
            if reason:
                problems[cue_id] = reason
            else:
                accepted[cue_id] = clean_translation(seen[cue_id])
    for cue_id in out_of_place(expected, answer_heads(batch, payload, math=math), merged=merged, doubt=doubt):
        accepted.pop(cue_id, None)
        problems[cue_id] = MISALIGNED
    if order != [cue_id for cue_id in expected if cue_id in seen]:
        notes.append("order_mismatch")
    if notes:
        problems[BATCH_PROBLEM_KEY] = ";".join(dict.fromkeys(notes))
    return accepted, problems


# ---------------------------------------------------------------------------
# Cache


def cache_key(source_text: str, context_texts: Sequence[str], *, target: str, model: str, provider: str,
              glossary_digest: str = "", prompt_version: str = PROMPT_VERSION, extra: str = "",
              validation_version: str | None = None) -> str:
    """sha256 over every input that can change a translation."""
    parts = {
        "source": normalize_source(source_text),
        "context": [normalize_source(text) for text in context_texts],
        "target": normalize_target(target),
        "model": str(model or ""),
        "provider": str(provider or ""),
        "prompt_version": str(prompt_version or ""),
        "validation_version": VALIDATION_VERSION if validation_version is None else str(validation_version),
        "glossary": str(glossary_digest or ""),
        "extra": str(extra or ""),
    }
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def context_texts(source: TranslationSource, cue_id: str, context_cues: int = 3) -> list[str]:
    cue = source.cue(cue_id)
    if cue is None:
        return []
    before = source.cues[max(0, cue.index - context_cues):cue.index]
    after = source.cues[cue.index + 1:cue.index + 1 + context_cues]
    return [item.text for item in before] + ["␞"] + [item.text for item in after]


def context_identity(source: TranslationSource,cue_id: str,context_cues: int=3):
    cue=source.cue(cue_id)
    if cue is None:return ''
    window=source.cues[max(0,cue.index-context_cues):cue.index+context_cues+1]
    return _digest({'version':'translation-context-v2-speakers-locale','source_language':source.language,
        'source_locale':getattr(source,'source_locale',''),
        'lines':[(c.id,c.text,c.speaker_id,c.speaker_name,c.start_ms,c.end_ms) for c in window]})


def _cache_extra(source: TranslationSource, cue_id: str, game_context: str, context_cues: int=3) -> str:
    references = [[item.get("source_text", ""), item.get("translation", "")]
                  for item in source.references.get(cue_id, ())]
    return _digest({"game_context": str(game_context or "").strip(), "reference": references,
                    "context_identity":context_identity(source,cue_id,context_cues)})


def cache_lookup(cache: Mapping | None, key: str) -> str:
    if not isinstance(cache, Mapping):
        return ""
    value = cache.get(key)
    if isinstance(value, Mapping):
        value = value.get("text")
    return str(value or "") if isinstance(value, str) else ""


# ---------------------------------------------------------------------------
# Translation run


@dataclass
class TranslatedItem:
    cue_id: str
    text: str
    source_text: str
    source_sha: str
    context_sha: str
    cached: bool = False


@dataclass
class TranslationResult:
    target: str
    model: str
    provider: str
    prompt_version: str = PROMPT_VERSION
    glossary_digest: str = ""
    term_versions: dict[str, str] = field(default_factory=dict)
    terms_bound: bool = False
    inline_pairs_at_start: tuple | None = None
    request_pairs: tuple = ()
    source_language_at_start: str | None = None
    terminology_warnings: dict[str, list] = field(default_factory=dict)
    overwrite_manual: bool = False
    overwrite_legacy: bool = False
    requested: tuple[str, ...] = ()
    translations: dict[str, TranslatedItem] = field(default_factory=dict)
    suggestions: dict[str, TranslatedItem] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    rejected_responses: dict[str, dict] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    skipped_manual: tuple[str, ...] = ()
    cache_hits: list[str] = field(default_factory=list)
    pending: tuple[str, ...] = ()
    requests: int = 0
    cancelled: bool = False
    fatal_error: str = ""
    problems: list[dict] = field(default_factory=list)
    project_id: str = ''
    project_instance: int = 0
    content_revisions: dict[str, int] = field(default_factory=dict)
    revisions: dict[str, int] = field(default_factory=dict)
    baseline_records: dict | None = None
    source_bounds: dict[str, tuple] = field(default_factory=dict)
    context_identities: dict[str,str] = field(default_factory=dict)
    context_cues: int = 3
    target_at_start: str | None = None
    discarded: dict[str, str] = field(default_factory=dict)
    diagnostic: Any = field(default=None, repr=False)
    mode: str = "single"          # 2026-12-09: "refined" = 直译 → 反思 → 润色
    refine: Any = None             # refined_translation.RefineReport when mode is refined

    @property
    def succeeded(self) -> tuple[str, ...]:
        return tuple(self.translations)

    def summary(self) -> dict[str, Any]:
        return {
            "target": self.target, "model": self.model, "provider": self.provider,
            "requested": len(self.requested), "succeeded": len(self.translations),
            "suggestions": len(self.suggestions), "failed": len(self.failed),
            "skipped_manual": len(self.skipped_manual), "cache_hits": len(self.cache_hits),
            "pending": len(self.pending), "requests": self.requests, "cancelled": self.cancelled,
            "fatal_error": self.fatal_error,
            "discarded": len(self.discarded),
        }


def _protected(record: Mapping | None, overwrite_manual: bool, overwrite_legacy: bool) -> bool:
    if overwrite_manual or not isinstance(record, Mapping):
        return False
    if record.get("origin") != ORIGIN_MANUAL:
        return False
    return not (overwrite_legacy and record.get("legacy"))


_SPLIT_CATEGORIES = frozenset({"request_too_large", "payload_too_large", "transport_length"})
_TRUNCATED_CATEGORIES = frozenset({"structured_output_truncated", "structured_output_truncated_before_answer"})


def _restore_formulas(source: TranslationSource, accepted: Mapping[str, str],
                      problems: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Put each line's formulas back into its translation (ADR 0124); a translation
    that dropped, repeated or invented a ⟦Fn⟧ placeholder becomes a problem (retried)."""
    from .math_text import has_placeholders, mask_formulas, unmask_formulas
    kept, issues = {}, dict(problems)
    for cue_id, text in accepted.items():
        cue = source.cue(cue_id)
        formulas = mask_formulas(cue.text)[1] if cue is not None else ()
        restored = unmask_formulas(text, formulas) if formulas or has_placeholders(text) else text
        if restored is None:
            issues[cue_id] = "formula_lost"
        else:
            kept[cue_id] = restored
    return kept, issues


def _call_provider(provider, messages, *, max_tokens: int, timeout: float, cancel_check, batch_id=None):
    from ..providers.subtitle_request_policy import provider_policy
    kwargs = dict(max_tokens=max_tokens, temperature=0.2, timeout=timeout, stage=PROVIDER_STAGE,
                  batch_index=batch_id,
                  cancel_check=cancel_check, operation_kind=BUDGET_OPERATION,
                  enable_thinking=provider_policy(provider)["enable_thinking"],
                  thinking_protocol=provider_policy(provider)["thinking_protocol"])
    if callable(getattr(provider, "structured_complete", None)):
        return provider.structured_complete(messages, RESPONSE_SCHEMA, **kwargs)
    return provider.complete(messages, response_format={"type": "json_object"}, json_schema=RESPONSE_SCHEMA,
                             **kwargs)


def _knowledge_context(game_context: str, media: str) -> list[str]:
    from pathlib import Path
    from ..glossary.knowledge_base import context_strings
    extra = [game_context]
    if media:
        extra += [Path(media).stem, Path(media).parent.name]
    return context_strings(extra=extra)


def translate(project, cue_ids: Iterable[str] | None, provider, *, target: str, game_context: str = "",
              glossary_pairs: Any = (), cancel_check: Callable[[], bool] | None = None,
              progress: Callable[[int, int, str], None] | None = None,
              cache: MutableMapping[str, Any] | None = None, overwrite_manual: bool = False,
              overwrite_legacy: bool = False, suggest_for_manual: bool = True,
              max_items: int = 40, max_chars: int = 2400, context_cues: int = 3, timeout: float = 180.0,
              retry_wait: Callable[[float], bool] | None = None,
              event: Callable[[dict], None] | None = None, workers: int = 1, entrypoint: str = "translate",
              style_prompt: str = "", official_terms: bool = True, knowledge: bool = True,
              mode: str = "single") -> TranslationResult:
    """Translate cues in timeline-ordered batches; never mutates the project.

    ``workers`` > 1 sends that many first-round batches at once (2026-10-22:
    recognition sent 10 batches of a 24-minute episode one after another,
    26 s); prompts do not change, a batch's retries stay in its own thread.

    ``project`` may be a ``SubtitleProject`` or a ``TranslationSource`` (build
    it with ``translation_source`` on the UI thread before starting a worker).
    ``cue_ids=None`` means every cue with text. Manual records are protected:
    their AI output goes to ``suggestions`` (or is skipped when
    ``suggest_for_manual`` is False) unless ``overwrite_manual``;
    ``overwrite_legacy`` lets AI replace migrated legacy records only.
    Failed/missing items are retried once in half-size batches; successes of a
    batch are kept even when siblings fail. Cancellation keeps finished items.
    At most four first-round batches are admitted; no whole-task future queue
    is created. Each worker owns a client facade and its diagnostic receipt.
    """
    from ..providers.provider_input_budget import (DETERMINISTIC_FAILURES, InputBudgetError, failure_category,
                                        prepare_input, retry_delay, wait_retry)

    source = _as_source(project)
    math = bool(getattr(source, "math_formulas", False))
    target = normalize_target(target)
    source_language = str(getattr(source, "language", "") or "")
    prompt_version = prompt_version_for(source_language, target)
    from . import hymt_translation as hymt
    plain = hymt.is_hymt(getattr(provider, "model", ""))
    if plain:      # 2026-12-20: a translation-only model has its own prompt and takes no other instructions
        provider = hymt.HyMTTranslator(provider)
        prompt_version, style_prompt, mode = hymt.PROMPT_VERSION, "", "single"
        official_terms = knowledge = False
        max_items, workers = min(max_items, hymt.MAX_ITEMS), min(int(workers or 1), hymt.WORKERS)
        timeout = max(timeout, hymt.TIMEOUT)
    from .translation_styles import clean_prompt, style_digest
    style_prompt = clean_prompt(style_prompt)
    style_key = style_digest(style_prompt)   # "" for the standard style: cache keys stay as they were
    # 2026-12-09: installed official dictionaries bound to this game (None when
    # there are none: requests and cache keys stay exactly as before).
    official = None
    if official_terms:
        from ..glossary.official_dictionary import translation_recall
        official = translation_recall(source_language, target, game_context)
    official_key = official.identity if official is not None else ""
    knowledge_block = ""
    if knowledge:
        from ..glossary.knowledge_base import background_block, block_identity
        media = str(getattr(getattr(project, 'media', None), 'path', '') or '')
        knowledge_block = background_block(_knowledge_context(game_context, media))
    knowledge_key = block_identity(knowledge_block) if knowledge_block else ""
    check = cancel_check or (lambda: False)
    pairs = normalize_glossary(glossary_pairs or source.inline_pairs)
    from ..glossary.translation_terms import relevant, rule_version, validation_issues, review_warnings, freeze
    from ..glossary.translation_terms import effective_policy, digest as terms_digest
    terminology = effective_policy(source.terminology, pairs, source_language, target)
    digest = terms_digest(terminology.value)
    model = str(getattr(provider, "model", "") or "")
    provider_id = str(getattr(provider, "provider_id", "") or "")
    speaker_names = {cue.speaker_id: cue.speaker_name for cue in source.cues if cue.speaker_name}
    wanted = None if cue_ids is None else {str(item) for item in cue_ids}
    requested = [cue.id for cue in source.cues if wanted is None or cue.id in wanted]
    result = TranslationResult(target=target, model=model, provider=provider_id, glossary_digest=digest,
                               prompt_version=prompt_version,
                               overwrite_manual=bool(overwrite_manual), overwrite_legacy=bool(overwrite_legacy),
                               requested=tuple(requested))
    result.inline_pairs_at_start = source.inline_pairs
    result.request_pairs = pairs
    result.terms_bound = True
    result.diagnostic = event
    result.source_language_at_start = source.language
    result.sources = {cue_id: source.cue(cue_id).text for cue_id in requested}
    result.project_id = source.project_id
    result.project_instance = source.project_instance
    result.content_revisions = dict(source.content_revisions)
    result.revisions = dict(source.revisions)
    result.baseline_records = _json_copy(dict(source.records))
    result.source_bounds = {cue.id: (cue.start_ms, cue.end_ms, cue.speaker_id) for cue in source.cues}
    result.context_cues=context_cues
    result.context_identities={cue_id:context_identity(source,cue_id,context_cues) for cue_id in requested}
    result.target_at_start = source.target_at_start
    protected = [cue_id for cue_id in requested
                 if _protected(source.records.get(cue_id), overwrite_manual, overwrite_legacy)]
    result.skipped_manual = tuple(protected)
    protected_set = set(protected)
    work = [cue_id for cue_id in requested if cue_id not in protected_set or suggest_for_manual]
    total = len(work)
    keys: dict[str, str] = {}
    contexts: dict[str, str] = {}
    fresh: dict[str, str] = {}
    lock = threading.RLock()
    local = threading.local()

    from ..providers.subtitle_request_policy import provider_policy
    request_policy = provider_policy(provider)

    def client():
        if not hasattr(local, 'client'):
            fork = getattr(provider, 'concurrent_client', None)
            local.client = fork() if callable(fork) else provider
        return local.client

    def request_cancelled():
        return check() or bool(result.fatal_error)

    def emit(kind: str, **fields) -> None:
        if event is not None:
            from ..providers.provider_diagnostics import redact_diagnostics
            try:
                with lock:
                    event(redact_diagnostics(dict(event=kind, at=_now(), provider=provider_id,
                                                 model=model, target=target, **fields)))
            except Exception:
                pass  # Diagnostics must never discard a finished translation.

    def evidence(exc=None) -> dict:
        from .translation_diagnostics import provider_evidence
        return provider_evidence(client(), exc)

    emit("started", requested=len(requested), source_language=source_language,
         prompt_version=prompt_version, entrypoint=entrypoint, glossary_digest=digest,
         selected_ids=terminology.value["selected_ids"], enabled=terminology.value["enabled"],
         **({"style": style_key} if style_key else {}))

    def report(message: str) -> None:
        if progress is not None:
            with lock:
                done = len(result.translations) + len(result.suggestions) + len(result.failed)
                progress(done, total, message)

    def succeed(cue_id: str, text: str, cached: bool) -> None:
        item = TranslatedItem(cue_id, text, result.sources[cue_id], source_sha(result.sources[cue_id]),
                              contexts[cue_id], cached)
        with lock:
            (result.suggestions if cue_id in protected_set else result.translations)[cue_id] = item
            warnings = review_warnings(text, relevant(terminology, source_language, target, result.sources[cue_id]))
            if warnings:
                result.terminology_warnings[cue_id] = warnings
                emit('terminology_review', id=cue_id, warnings=warnings)
            fresh[cue_id] = text
            if cached:
                result.cache_hits.append(cue_id)
            elif cache is not None:
                cache[keys[cue_id]] = {"text": text, "target": target, "model": model, "provider": provider_id,
                                       "prompt_version": prompt_version, "at": _now()}

    for cue_id in work:
        window = context_texts(source, cue_id, context_cues)
        contexts[cue_id] = _digest(window)
        term_context = result.sources[cue_id]
        result.term_versions[cue_id] = rule_version(terminology, pairs, source_language, target, term_context)
        key_inputs=dict(target=target,model=model,provider=provider_id,glossary_digest=result.term_versions[cue_id],
                        prompt_version=prompt_version,extra=_digest([_cache_extra(source,cue_id,game_context,context_cues),request_policy]
                                                                    + ([{'style': style_key}] if style_key else [])
                                                                    + ([{'official': official_key}] if official_key else [])
                                                                    + ([{'knowledge': knowledge_key}] if knowledge_key else [])))
        keys[cue_id] = cache_key(result.sources[cue_id],window,**key_inputs)
        previous=source.records.get(cue_id,{})
        rejected=previous.get('rejected_response') or {}
        candidate=rejected.get('rejected_translation')
        if (rejected.get('validation_version')!=VALIDATION_VERSION and isinstance(candidate,str) and candidate
                and rejected.get('source_sha')==source_sha(result.sources[cue_id])
                and rejected.get('request_key')==cache_key(result.sources[cue_id],window,**key_inputs,
                    validation_version=str(rejected.get('validation_version') or ''))
                and validate_translation(result.sources[cue_id],candidate,target,source_language,
                    terms=relevant(terminology, source_language, target, result.sources[cue_id])) is None):
            succeed(cue_id,clean_translation(candidate),True)
            emit('recovered_rejected_response',id=cue_id,previous_rule_version=rejected.get('validation_version'),
                 rule_version=VALIDATION_VERSION)
            continue
        hit = cache_lookup(cache, keys[cue_id])
        if (hit and validate_translation(result.sources[cue_id], hit, target, source_language) is None
                and not validation_issues(result.sources[cue_id], hit, relevant(terminology, source_language, target, result.sources[cue_id]))):
            succeed(cue_id, clean_translation(hit), True)
    if result.cache_hits:
        report(f"缓存命中 {len(result.cache_hits)} 条")
        emit("cache", count=len(result.cache_hits))

    def resolved(cue_id: str) -> bool:
        return cue_id in result.translations or cue_id in result.suggestions or cue_id in result.failed

    def note(batch_no: int, problems: Mapping[str, str]) -> None:
        with lock:
            for cue_id, reason in problems.items():
                result.problems.append({"batch": batch_no, "id": cue_id, "reason": reason})

    batch_counter = [0]
    fitting = [0]          # most captions per request once the service refused a bigger one; 0 = not known
    kept_failures = {cue_id:_kept_failure(source.records.get(cue_id), result.sources[cue_id]) for cue_id in work}
    validation_repairs = {cue_id:{'reason':str(source.records[cue_id].get('error') or kept_failures[cue_id] or 'previous_validation_failed'),
        'rejected_translation':str((source.records[cue_id].get('rejected_response') or {}).get('rejected_translation') or '')}
        for cue_id in work if source.records.get(cue_id,{}).get('status')==FAILED or kept_failures[cue_id]}

    # Lines asked again because an answer stood on the wrong line: enough for the odd stumble, not
    # for a model that stumbles everywhere (at most three times the ordinary number of requests).
    recheck = [max(20, 2 * (-(-total // max(1, max_items))))]

    def run(batch: TranslationBatch, retries_left: int, output_floor: int = 0, again: bool = False) -> None:
        if result.cancelled or result.fatal_error:
            return
        if check():
            result.cancelled = True
            return
        ids = list(batch.target_ids)
        if 0 < fitting[0] < len(ids):
            split(batch, ids, retries_left, "request_too_large")
            return
        official_rows = (official.terms([line.text for line in batch.lines if line.translate])
                         if official is not None else ())
        messages = build_messages(batch, target=target, game_context=game_context, glossary_pairs=pairs,
                                  speaker_names=speaker_names, source_language=source_language, math=math,
                                  terminology=terminology, style_prompt=style_prompt, official_terms=official_rows,
                                  knowledge=knowledge_block)
        with lock:
            repair_hints=[{'id':cue_id, **validation_repairs[cue_id]}
                          for cue_id in ids if cue_id in validation_repairs]
        for hint in repair_hints:
            required = relevant(terminology, source_language, target, result.sources[hint['id']])
            if required:
                repair_source = result.sources[hint['id']]
                if math:
                    from .math_text import mask_formulas
                    repair_source = mask_formulas(repair_source)[0]
                hint.update(source=repair_source, required_terms=required)
        if repair_hints:
            from .translation_fidelity import source_quantities
            for hint in repair_hints:
                if hint['reason']=='number_mismatch':
                    repair_source = result.sources[hint['id']]
                    if math:
                        from .math_text import mask_formulas
                        repair_source = mask_formulas(repair_source)[0]
                    hint['preserve_quantities']=[{'kind':kind,'value':str(value),'count':count}
                        for (kind,value),count in source_quantities(repair_source, source_language).items()]
            body=json.loads(messages[-1]['content'])
            body['validation_repairs']={'instruction':'只修复这些ID的校验错误，保留原文归属；勿重复相同无效译文。',
                                        'items':repair_hints}
            if any('preserve_quantities' in hint for hint in repair_hints):
                body['validation_repairs']['quantity_instruction']='逐条保留原文同一ID的数值、百分比和明确货币，不换算货币，不从邻句挪数字。允许等值数字单位（如100億→100亿）；独立数字同样返回字符串。'
            messages=[*messages[:-1],{**messages[-1],'content':json.dumps(body,ensure_ascii=False,separators=(',',':'))}]
        max_tokens = request_policy["max_output_tokens"]
        try:
            prepare_input(messages, schema=RESPONSE_SCHEMA, max_tokens=max_tokens, operation=BUDGET_OPERATION)
        except InputBudgetError:
            split(batch, ids, retries_left, "request_too_large")
            return
        with lock:
            batch_counter[0] += 1
            batch_no = batch_counter[0]
            result.requests += 1
        report(f"第 {batch_no} 批：请求翻译 {len(ids)} 条，等待模型返回…")
        emit("request", batch=batch_no, ids=ids, max_tokens=max_tokens,
             timeout=timeout, messages=messages, schema=RESPONSE_SCHEMA, glossary_digest=digest,
             matched_entries=sum(len(rows) for rows in json.loads(messages[-1]['content']).get('required_terms_by_id', {}).values()))
        started = time.monotonic()
        retry_output_floor = output_floor
        delay = None
        try:
            payload = _call_provider(client(), messages, max_tokens=max_tokens, timeout=timeout,
                                     cancel_check=request_cancelled, batch_id=batch_no)
        except Exception as exc:  # noqa: BLE001 - classified below, reported per cue
            category = failure_category(exc)
            emit("error", batch=batch_no, category=category, error=str(exc),
                 elapsed_seconds=round(time.monotonic() - started, 3), **evidence(exc))
            if category == "cancelled" or check():
                if check():
                    result.cancelled = True
                return
            from ..providers.provider_diagnostics import redact_diagnostics
            reason = f"provider_error:{category}: {str(redact_diagnostics(str(exc)))[:600]}"
            if category in _SPLIT_CATEGORIES and len(ids) > 1:
                with lock:     # 2026-12-20: learned once, not refused again by every later batch
                    fitting[0] = min(fitting[0] or len(ids), max(1, len(ids) // 2))
                split(batch, ids, retries_left, category)
                return
            if category in _SPLIT_CATEGORIES:
                # One ordinary caption and the rules do not fit: nothing smaller is left to send.
                # An unusually long caption is its own problem; the others may still fit.
                if len(result.sources[ids[0]]) <= 200:
                    result.fatal_error = reason
                result.failed[ids[0]] = reason
                note(batch_no, {ids[0]: reason})
                return
            if category in DETERMINISTIC_FAILURES:
                result.fatal_error = reason
                for cue_id in ids:
                    result.failed[cue_id] = reason
                note(batch_no, {cue_id: reason for cue_id in ids})
                return
            accepted, problems = {}, {cue_id: reason for cue_id in ids}
            delay = retry_delay(exc, 1)
            if category in _TRUNCATED_CATEGORIES:
                # Keep the user's output ceiling; retry fewer affected cues.
                # A retry never silently increases or shrinks that ceiling.
                retry_output_floor = max_tokens
                delay = None
        else:
            emit("response", batch=batch_no, output=payload,
                 elapsed_seconds=round(time.monotonic() - started, 3), **evidence())
            validation_started = time.monotonic()
            careful = recheck[0] > 0 and not plain      # Hy-MT answers numbered lines, without source_head
            accepted, problems = validate_response(batch, payload, target, source_language, terminology=terminology,
                                                   math=math, merged=careful, doubt=careful and not again)
            heads = list(answer_heads(batch, payload, math=math).values())
            if math:
                accepted, problems = _restore_formulas(source, accepted, problems)
            for cue_id, text in list(accepted.items()):
                missing = validation_issues(result.sources[cue_id], text,
                    relevant(terminology, source_language, target, result.sources[cue_id]))
                if missing:
                    emit('terminology_conflict', id=cue_id, offered=text, required=missing)
                    problems[cue_id] = 'terminology_mismatch:' + '; '.join(f"{r['source']} → {r['target']}" for r in missing)
                    accepted.pop(cue_id)
            emit("validated", batch=batch_no, accepted=len(accepted), problems=problems,
                 heads={state: heads.count(state) for state in (OWN, OTHER, UNKNOWN)},
                 validation_seconds=time.monotonic()-validation_started)
            candidates={str(row.get('id')):str(row.get('translation',row.get('text',''))) for row in (_payload_items(payload) or ())
                        if isinstance(row,Mapping)}
            for cue_id, reason in problems.items():
                if reason.startswith('terminology_mismatch:'):
                    emit('terminology_conflict', id=cue_id, offered=candidates.get(cue_id,''),
                        cleaned=clean_translation(candidates.get(cue_id,'')),
                        required=relevant(terminology, source_language, target, result.sources.get(cue_id,'')))
            with lock:
                for cue_id in ids:
                    if cue_id not in problems:continue
                    stray=problems[cue_id]==MISALIGNED      # its text is another line's: nothing to repair or keep
                    hint={'reason':problems[cue_id],'rejected_translation':'' if stray else candidates.get(cue_id,'')}
                    result.rejected_responses[cue_id]={**hint,'source_sha':source_sha(result.sources[cue_id]),
                        'validation_version':VALIDATION_VERSION,'request_key':keys[cue_id],
                        'response_scope':'final_translation_only; no_private_reasoning'}
                    if stray:
                        validation_repairs.pop(cue_id,None)
                    elif validation_repairs.get(cue_id)==hint:
                        result.failed[cue_id]=problems[cue_id]
                    else:validation_repairs[cue_id]=hint
        for cue_id, text in accepted.items():
            succeed(cue_id, text, False)
        note(batch_no, problems)
        remaining = [cue_id for cue_id in ids if cue_id not in accepted and cue_id not in result.failed]
        report(f"已完成 {len(result.translations) + len(result.suggestions)}/{total} 条")
        if not remaining:
            return
        # Out of step: the same lines in shorter requests, down to one line, without using up the
        # retry that repairs a wrong number or name.
        moved = MISALIGNED in problems.values() and len(ids) > 1 and recheck[0] > 0
        if retries_left > 0 or moved:
            emit("retry", batch=batch_no, ids=remaining, wait_seconds=delay or 0,
                 output_floor=retry_output_floor)
            if delay:
                waiter = retry_wait or (lambda seconds: wait_retry(seconds, check))
                if not waiter(delay):
                    if check():
                        result.cancelled = True
                        return
            size = 1 if plain else max(1, len(ids) // 2)      # a line alone is what it does best
            with lock:
                known = dict(fresh)
            for sub in plan_batches(source, remaining, max_items=size, max_chars=max_chars,
                                    context_cues=context_cues, known_translations=known):
                if moved:
                    with lock:
                        recheck[0] -= 1
                run(sub, retries_left if moved else retries_left - 1, retry_output_floor, True)
            return
        for cue_id in remaining:
            result.failed[cue_id] = problems.get(cue_id) or "missing"
        report(f"失败 {len(result.failed)} 条")

    def split(batch: TranslationBatch, ids: list[str], retries_left: int, reason: str) -> None:
        emit("split", ids=ids, reason=reason)
        if len(ids) <= 1:
            for cue_id in ids:
                result.failed[cue_id] = reason
            return
        with lock:
            known = dict(fresh)
        size = max(1, len(ids) // 2)
        for sub in plan_batches(source, ids, max_items=min(size, fitting[0] or size), max_chars=max_chars,
                                context_cues=context_cues, known_translations=known):
            run(sub, retries_left)

    pending = [cue_id for cue_id in work if not resolved(cue_id)]
    report(f"共 {total} 条，待请求 {len(pending)} 条")
    batches = iter(plan_batches(source, pending, max_items=max_items, max_chars=max_chars,
                               context_cues=context_cues))
    workers = max(1, min(32, int(workers or 1)))
    emit('scheduling', workers=workers)
    if workers == 1:
        for batch in batches:
            if result.cancelled or result.fatal_error:
                break
            run(batch, 1)
    else:
        from concurrent.futures import wait, FIRST_COMPLETED
        from ..recognition.run_context import ContextExecutor as ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='subtitle-translation') as pool:
            active = set()
            exhausted = False
            while active or not exhausted:
                while len(active) < workers and not exhausted and not request_cancelled():
                    batch = next(batches, None)
                    if batch is None:
                        exhausted = True
                    else:
                        active.add(pool.submit(run, batch, 1))
                if not active:
                    break
                finished, active = wait(active, return_when=FIRST_COMPLETED)
                for future in finished:
                    future.result()
                if request_cancelled():
                    exhausted = True
            if check():
                result.cancelled = True
    # 2026-12-09 精翻: reflect on and polish the finished lines (literal lines stay on any failure).
    if (mode == "refined" and not math and not result.fatal_error and not result.cancelled
            and (result.translations or result.suggestions)):
        from .refined_translation import refine_result
        result.mode = "refined"
        result.refine = refine_result(
            result, client, target=target, source_language=source_language, keys=keys, cache=cache,
            cancel_check=check, progress=progress, emit=emit,
            terms=lambda cue_id: relevant(terminology, source_language, target, result.sources[cue_id]),
            style_prompt=style_prompt, knowledge=knowledge_block, workers=workers, timeout=timeout)
        result.cancelled = result.cancelled or result.refine.cancelled
    # Completion order must never change the public timeline order.
    result.translations = {i:result.translations[i] for i in requested if i in result.translations}
    result.suggestions = {i:result.suggestions[i] for i in requested if i in result.suggestions}
    leftover = [cue_id for cue_id in work if not resolved(cue_id)]
    if result.fatal_error and not result.cancelled:
        for cue_id in leftover:
            result.failed[cue_id] = result.fatal_error
        leftover = []
    result.pending = tuple(leftover)
    report("已取消" if result.cancelled else "完成")
    emit("finished", summary=result.summary(), failed=result.failed)
    return result


# ---------------------------------------------------------------------------
# Applying a result (one undo step)


def _locked_translations(project, cue_ids, cues) -> set[str]:
    """The captions whose translation is locked now: by themselves, by their track or by the translation track.

    A caption can be locked while its request is running; locked means unchanged."""
    if getattr(project, 'studio_state', None) is None:  # a recognition result that is not a project yet
        return set()
    from ..studio.studio_text_tools import split_locked
    return {cue.id for cue in split_locked(project, cue_ids, lookup=cues, translation=True)[1]}


def _discard_stale(project, result, *, current_source=None):
    """A response owns one project instance and one revision of each cue.

    Selection changes are harmless. Edit/undo/delete/merge-and-undo are not:
    even identical text restored by undo has a newer content revision.
    """
    from ..projects.studio_runtime_state import state_for
    revisions = state_for(project).content_revisions if result.project_instance else {}
    cues = {cue.id: cue for cue in project.cues}
    wrong_project = ((result.project_id and result.project_id != str(getattr(project, 'project_id', '')))
                     or (result.project_instance and result.project_instance != id(project)))
    wrong_language = (result.source_language_at_start is not None
                      and result.source_language_at_start != _translation_language(project))
    current_source=(current_source or translation_source(project)) if result.context_identities else None
    locked = _locked_translations(project, {**result.translations, **result.suggestions, **result.failed}, cues)
    for cue_id in set(result.translations) | set(result.suggestions) | set(result.failed):
        item = result.translations.get(cue_id) or result.suggestions.get(cue_id)
        source = item.source_text if item is not None else result.sources.get(cue_id, '')
        cue = cues.get(cue_id)
        reason = ('project_changed' if wrong_project else 'source_language_changed' if wrong_language else 'cue_removed' if cue is None else
                  'locked' if cue_id in locked else
                  'source_changed' if source_sha(cue.text) != source_sha(source) else
                  'revision_changed' if result.project_instance and
                  revisions.get(cue_id, 0) != result.content_revisions.get(cue_id, 0) else
                  'context_changed' if current_source is not None and result.context_identities.get(cue_id)!=context_identity(current_source,cue_id,result.context_cues) else '')
        if reason:
            result.discarded[cue_id] = reason
            result.translations.pop(cue_id, None)
            result.suggestions.pop(cue_id, None)
            result.failed.pop(cue_id, None)


def _discard_translation_edits(project, result):
    """Extend the existing per-cue stale-result gate to manual drafts and language changes."""
    effective, _ = _migrated_container(_metadata(project), list(project.cues))
    records = effective["records"] if effective else {}
    revisions = translation_revisions(project)
    cues = {cue.id: cue for cue in project.cues}
    def content(record):
        return {key: value for key, value in record.items() if key != "updated_at"} if isinstance(record, Mapping) else record
    for cue_id in set(result.translations) | set(result.suggestions) | set(result.failed):
        cue = cues.get(cue_id)
        bounds = result.source_bounds.get(cue_id)
        reason = ("target_changed" if result.target_at_start is not None and result.target_at_start != container_target(project) else
                  "timing_changed" if cue is not None and bounds is not None and bounds != (cue.start_ms, cue.end_ms, cue.speaker_id) else
                  "translation_revision_changed" if result.baseline_records is not None and revisions.get(cue_id, 0) != result.revisions.get(cue_id, 0) else
                  "translation_record_changed" if result.baseline_records is not None and content(records.get(cue_id)) != content(result.baseline_records.get(cue_id)) else "")
        if reason:
            result.discarded[cue_id] = reason
            item = result.translations.pop(cue_id, None)
            # A direct record edit (without a Studio transaction) may retain
            # the candidate for inspection, never apply it. The existing
            # content-revision gate already discards stale committed UI work.
            if (item is not None and reason in {"translation_revision_changed", "translation_record_changed"}
                    and records.get(cue_id, {}).get("origin") == ORIGIN_MANUAL
                    and cue is not None and source_sha(cue.text) == item.source_sha):
                result.suggestions.setdefault(cue_id, item)
            else:
                result.suggestions.pop(cue_id, None)
            result.failed.pop(cue_id, None)


def _discard_terminology_changes(project, result, *, current_source=None):
    if result.terms_bound:
        from ..glossary.translation_terms import rule_version, freeze
        current_source = current_source or translation_source(project)
        current_policy = freeze(current_source.terminology)
        current_pairs = current_source.inline_pairs
        if result.inline_pairs_at_start is not None and current_pairs == result.inline_pairs_at_start:
            current_pairs = result.request_pairs
        for cue_id in set(result.translations) | set(result.suggestions) | set(result.failed):
            expected = rule_version(current_policy, current_pairs,
                current_source.language, result.target, result.sources.get(cue_id, ''))
            if result.term_versions.get(cue_id) != expected:
                result.discarded[cue_id] = 'terminology_changed'
                result.translations.pop(cue_id, None)
                result.suggestions.pop(cue_id, None)
                result.failed.pop(cue_id, None)


def apply_translation_result(project, result: TranslationResult, *, commit=True) -> tuple[dict, dict]:
    """Write a run's results into records + render view; returns (before, after).

    Records that became manual while the run was in flight are not replaced;
    their AI text is moved to ``result.suggestions``. A failed retranslation of
    a cue that still has a current translation keeps it (``last_error`` only).
    """
    before = snapshot(project)
    current_source=translation_source(project) if result.terms_bound or result.context_identities else None
    _discard_terminology_changes(project, result,current_source=current_source)
    _discard_stale(project, result,current_source=current_source)
    _discard_translation_edits(project, result)
    if result.discarded and not (result.translations or result.failed):
        if result.diagnostic is not None:
            try:
                result.diagnostic(dict(event='writeback', glossary_digest=result.glossary_digest,
                    applied=[], failed={}, discarded=dict(result.discarded), summary=result.summary()))
            except Exception:
                pass
        return before, before
    if not commit:
        # Check live project/instance/content revisions first, then prepare only
        # independent metadata. The GUI command owns the eventual transaction.
        from types import SimpleNamespace
        project = SimpleNamespace(generation_metadata=_json_copy(_metadata(project)), cues=project.cues)
    container = _ensure_container(project)
    records = container["records"]
    container["target"] = result.target
    meta_common = dict(target=result.target, model=result.model, provider=result.provider,
                       prompt_version=result.prompt_version, glossary=result.glossary_digest)
    applied = 0
    for cue_id, item in list(result.translations.items()):
        old = records.get(cue_id)
        if _protected(old, result.overwrite_manual, result.overwrite_legacy):
            result.suggestions.setdefault(cue_id, item)
            result.translations.pop(cue_id)
            continue
        records[cue_id] = _record(item.text, item.source_text, origin=ORIGIN_AI, context_sha=item.context_sha,
                                  previous=_pushed_previous(old),
                                  source_context_identity=result.context_identities.get(cue_id,''),
                                  source_context_cues=result.context_cues,source_context_basis='request_snapshot', **meta_common)
        if result.terms_bound:
            records[cue_id]['terminology_version'] = result.term_versions.get(cue_id, '')
            if result.terminology_warnings.get(cue_id):
                records[cue_id]['terminology_warnings'] = copy.deepcopy(result.terminology_warnings[cue_id])
        applied += 1
    for cue_id, reason in list(result.failed.items()):
        old = records.get(cue_id)
        if _protected(old, result.overwrite_manual, result.overwrite_legacy):
            result.failed.pop(cue_id)
            continue
        source_text = result.sources.get(cue_id, "")
        if (isinstance(old, Mapping) and str(old.get("text") or "").strip() and old.get("status") != FAILED
                and old.get("source_sha") == source_sha(source_text)):
            updated = dict(old)
            updated["last_error"] = reason
            records[cue_id] = updated
            continue
        if isinstance(old, Mapping):
            updated = dict(old)
            updated.update(status=FAILED, error=reason, failed_source_sha=source_sha(source_text),
                           updated_at=_now())
            records[cue_id] = updated
        else:
            records[cue_id] = _record("", source_text, origin=ORIGIN_AI, status=FAILED, error=reason,
                                      **meta_common)
    for cue_id, candidate in result.rejected_responses.items():
        if cue_id in result.failed and cue_id in records:
            records[cue_id]['rejected_response']=copy.deepcopy(candidate)
    _append_history(container, {"kind": "ai", **result.summary(), "applied": applied})
    _rebuild_view(project)
    if result.diagnostic is not None:
        try:
            result.diagnostic(dict(event='writeback', glossary_digest=result.glossary_digest,
                applied=list(result.translations), failed=dict(result.failed), discarded=dict(result.discarded), summary=result.summary()))
        except Exception:
            pass
    return before, snapshot(project)


def accept_suggestions(project, result: TranslationResult, cue_ids: Iterable[str] | None = None
                       ) -> tuple[dict, dict]:
    """The person accepts AI suggestions for protected (manual) cues.

    Explicit user action: the chosen suggestions replace the manual records
    (old text kept in ``previous``). Returns (before, after).
    """
    chosen = None if cue_ids is None else {str(item) for item in cue_ids}
    before = snapshot(project)
    current_source=translation_source(project) if result.terms_bound or result.context_identities else None
    _discard_terminology_changes(project, result,current_source=current_source)
    _discard_stale(project, result,current_source=current_source)
    _discard_translation_edits(project, result)
    container = _ensure_container(project)
    records = container["records"]
    meta_common = dict(target=result.target, model=result.model, provider=result.provider,
                       prompt_version=result.prompt_version, glossary=result.glossary_digest)
    accepted = 0
    for cue_id, item in result.suggestions.items():
        if chosen is not None and cue_id not in chosen:
            continue
        cue = next((cue for cue in project.cues if cue.id == cue_id), None)
        if cue is None or cue.text != item.source_text or result.target != container_target(project):
            continue
        old = records.get(cue_id)
        records[cue_id] = _record(item.text, item.source_text, origin=ORIGIN_MANUAL, context_sha=item.context_sha,
                                  previous=_pushed_previous(old),
                                  source_context_identity=result.context_identities.get(cue_id,''),
                                  source_context_cues=result.context_cues,source_context_basis='request_snapshot', **meta_common)
        if result.terms_bound:
            records[cue_id]['terminology_version'] = result.term_versions.get(cue_id, '')
        mark_manual_intent(project, cue_id)
        accepted += 1
    if accepted:
        _append_history(container, {"kind": "accept_suggestions", "accepted": accepted})
    _rebuild_view(project)
    return before, snapshot(project)


__all__ = [
    "BATCH_PROBLEM_KEY", "DEFAULT_TARGET", "DONE", "FAILED", "MANUAL", "NEEDS_UPDATE", "PROMPT_VERSION",
    "RECORDS_KEY", "RENDER_KEY", "RESPONSE_SCHEMA", "STATUSES", "UNTRANSLATED",
    "BatchLine", "SourceCue", "TranslatedItem", "TranslationBatch", "TranslationResult", "TranslationSource",
    "accept_suggestions", "apply_translation_result", "build_messages", "cache_key", "cache_lookup", "clean_translation",
    "container_target", "context_texts", "cue_status", "glossary_digest", "ids_with_status", "migrate",
    "normalize_glossary", "normalize_target", "plan_batches", "records_of", "restore_snapshot", "set_manual",
    "snapshot", "source_sha", "split_merge_candidates", "status_counts", "status_of", "statuses",
    "sync_render_view", "translate", "translation_source", "translation_view", "validate_response",
    "validate_translation",
]
