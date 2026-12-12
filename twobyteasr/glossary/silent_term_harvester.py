"""Ordered Studio evidence writes. The editor never waits for segmentation or disk."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from threading import Lock, local

from ..subtitle_rules.text_similarity import phonetic_text


_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix='term-evidence')
_lock = Lock()
_worker = local()
_tails = {}


def enqueue(path, operation, *args, **kwargs):
    key = Path(path)

    def run():
        _worker.writing = True
        try:
            return operation(*args, **kwargs)
        finally:
            _worker.writing = False

    with _lock:
        future = _writer.submit(run)
        _tails[key] = future

    def forget(done):
        with _lock:
            if _tails.get(key) is done:
                _tails.pop(key)

    future.add_done_callback(forget)
    return future


def settle(path):
    """Read-your-writes barrier for explicit review; never used on the typing path."""
    if getattr(_worker, 'writing', False):
        return
    with _lock:
        tail = _tails.get(Path(path))
    if tail is not None:
        from concurrent.futures import wait
        wait((tail,))


@lru_cache(maxsize=12)
def _vocabulary(path, stamp, ids):
    from .glossary_autosave import applied_terms
    snapshot, terms = applied_terms(ids)
    existing = {(alias, term.canonical) for library in snapshot.libraries for term in library.terms
                if term.confirmed for alias in term.aliases} if snapshot else set()
    return tuple(terms), existing


def vocabulary(ids):
    import subtitle_core as legacy
    path = Path(legacy.LEARNED_TERMS_PATH)
    try:
        stat = path.stat()
        stamp = stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        stamp = None
    return _vocabulary(path, stamp, tuple(ids))


@lru_cache(maxsize=4096)
def sound_similarity(source, target):
    left, right = phonetic_text(source), phonetic_text(target)
    return round(SequenceMatcher(None, left, right, autojunk=False).ratio(), 3) if left and right else 0.0


def _change_core(source, target):
    """The two forms without their shared head and tail (个武器技 / 个武系技 -> 器 / 系)."""
    head, limit = 0, min(len(source), len(target))
    while head < limit and source[head] == target[head]:
        head += 1
    tail = 0
    while tail < limit - head and source[-1 - tail] == target[-1 - tail]:
        tail += 1
    return source[head:len(source) - tail], target[head:len(target) - tail]


@lru_cache(maxsize=4096)
def term_sound_score(source, target):
    """Sound similarity that shared context cannot inflate (2026-12-09).

    The whole-string ratio of 个武器技 / 个武系技 is 0.875 although 器 and 系
    only half match, and 奖金×3 / 奖金x3 scored 0.947 for a symbol swap. The
    score averages the whole ratio with the changed core's own ratio."""
    whole = sound_similarity(source, target)
    core_source, core_target = _change_core(source, target)
    if not core_source or not core_target or (core_source, core_target) == (source, target):
        return whole
    return round(min(whole, (whole + sound_similarity(core_source, core_target)) / 2), 3)


def _hits(before, after, source, target):
    if not source or source == target or before == after:
        return 0
    delta = len(target) - len(source)
    if delta:
        count, remainder = divmod(len(after) - len(before), delta)
        if remainder == 0 and 0 < count <= before.casefold().count(source.casefold()):
            return count
    return max(1, after.casefold().count(target.casefold()) - before.casefold().count(target.casefold()))


def capture(store, before, after, *, project_id, ids, cue_id='', batch=None, visual=None, **metadata):
    terms, existing = vocabulary(ids)
    contexts = []
    hits = 0
    if batch is not None:
        originals, replacements = batch
        for identity, text in replacements.items():
            old = originals.get(identity, text)
            if old != text:
                hits += _hits(old, text, before, after)
                if len(contexts) < 4:
                    contexts.append({'cue': identity, 'text': text[:240]})
        if not hits:
            return []
    else:
        contexts.append({'cue': cue_id, 'text': (metadata.get('context') or after)[:240]})
    details = {'project_id': str(project_id), 'contexts': contexts, 'hits': hits or 1}
    if visual:
        details['visual'] = visual
    return store.record_manual_edit(before, after, glossary_id=ids[0] if len(ids) == 1 else '',
                                    glossary_ids=ids, canonical_terms=terms, existing_pairs=existing,
                                    evidence_details=details, **metadata)


def project_tokens(row, project_id):
    return tuple(sorted(token for token, event in row.get('evidences', {}).items()
                        if event.get('project_id') == project_id))


def selection_stamp(row, project_id):
    return (row['original_term'], row['corrected_term'], row.get('glossary_id', ''),
            tuple(sorted(row.get('glossary_ids', ()))), row.get('language', 'und'),
            row.get('scope', 'original'), project_tokens(row, project_id))
