"""Local, batch-only library preselection. Never recognises, downloads, or saves settings."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import islice
import json
import os
from pathlib import Path
import re
import unicodedata

from PySide6.QtCore import QObject, QTimer


@dataclass(frozen=True)
class Domain:
    id: str
    name: str
    terms: tuple = ()


@dataclass(frozen=True)
class Match:
    id: str
    score: int
    reasons: tuple


_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='glossary-intake')
_generic = frozenset('角色 装备 攻击 技能 等级 游戏 地图 设置 画面 通用 公共 词库 实况 直播 boss game level'.split())


def _normal(text):
    return unicodedata.normalize('NFKC', str(text)).casefold().strip()


def _contains(text, word):
    if len(word) < 2 or word in _generic or word.isdecimal():
        return False
    if word.isascii():
        return bool(re.search(r'(?<![a-z0-9])' + re.escape(word) + r'(?![a-z0-9])', text))
    return word in text


def match_domains(domains, filename, opening_asr='', ocr_text=''):
    """A title or distinctive confirmed vocabulary can qualify several libraries independently."""
    filename, speech, screen = map(_normal, (Path(filename).stem, opening_asr[:2400], ocr_text[:2400]))
    domains = tuple(domains)
    titles = Counter(_normal(domain.name) for domain in domains)
    terms = {domain.id: set(map(_normal, domain.terms)) for domain in domains} if speech or screen else {}
    owners = Counter(term for words in terms.values() for term in words)
    matches = []
    for domain in domains:
        name = _normal(domain.name)
        reasons, score, vocabulary_score = [], 0, 0
        for label, text, weight in (('文件名', filename, 100), ('开头字幕', speech, 75), ('画面', screen, 75)):
            if _contains(text, name):
                score += weight; reasons.append(f'{label}：{domain.name}')
        for term in sorted(terms.get(domain.id, ())):
            if owners[term] != 1 or not term or term == name:
                continue
            in_speech, in_screen = _contains(speech, term), _contains(screen, term)
            if in_speech or in_screen:
                distinctive = len(term) >= (5 if term.isascii() else 3)
                vocabulary_score += (60 if distinctive else 32) + (30 if in_speech and in_screen else 0)
                reasons.append(('字幕＋画面' if in_speech and in_screen else '字幕' if in_speech else '画面') + '：' + term)
        if titles[name] > 1 and not vocabulary_score:
            continue
        score += vocabulary_score
        if score >= 60:
            matches.append(Match(domain.id, score, tuple(reasons[:4])))
    return tuple(sorted(matches, key=lambda item: (-item.score, item.id)))


def _sidecar(path, suffixes):
    for suffix in suffixes:
        try:
            with path.with_suffix(suffix).open('rb') as stream:
                data = stream.read(8192)
            text = data.decode('utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig', errors='ignore')
            lines = (line for line in text.splitlines() if line.strip() and not line.strip().isdigit() and '-->' not in line)
            return '\n'.join(islice(lines, 24))[:1800]
        except (ValueError, OSError):
            continue
    return ''


def _cached_ocr(cache, paths):
    """Use only an already-built local index with matching source, byte size and modification time."""
    signatures, found = {}, {}
    for path in paths:
        try:
            stat = path.stat()
            signatures[(os.path.normcase(str(path.resolve())), stat.st_size, stat.st_mtime_ns)] = path
        except OSError:
            continue
    if not signatures:
        return found
    decoder = json.JSONDecoder()
    try:
        with os.scandir(cache) as entries:
            for entry in islice(entries, 64):
                if not re.fullmatch('[0-9a-f]{64}', entry.name):
                    continue
                try:
                    with (Path(entry.path) / 'index.json').open('rb') as stream:
                        prefix = stream.read(2048).decode('utf-8', errors='ignore')
                        header = re.match(r'\s*\{\s*"identity"\s*:\s*', prefix)
                        if not header:
                            continue
                        ident, _ = decoder.raw_decode(prefix, header.end())
                        if not isinstance(ident, list) or len(ident) != 8 or ident[0] != 3:
                            continue
                        path = signatures.get(tuple(ident[1:4]))
                        if path is None or len(found.get(path, '')) >= 1800:
                            continue
                        stream.seek(0)
                        text = stream.read(32768).decode('utf-8', errors='ignore')
                    start = re.search(r'"frames"\s*:\s*\[\s*', text)
                    if not start:
                        continue
                    pos = start.end()
                    for _ in range(18):
                        row, pos = decoder.raw_decode(text, pos)
                        lines = ' '.join(line['text'] for line in row['lines'] if isinstance(line.get('text'), str))
                        found[path] = (found.get(path, '') + '\n' + lines)[:1800]
                        more = re.match(r'\s*,\s*', text[pos:])
                        if not more or len(found[path]) >= 1800:
                            break
                        pos += more.end()
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    continue
    except OSError:
        pass
    return found


def _batch(legacy, paths, domains):
    from ..runtime_paths import get_runtime_paths
    from .terminology import snapshot_glossaries
    paths = tuple(map(Path, paths))
    cached = _cached_ocr(get_runtime_paths().cache_root / 'visual-ocr-v1', paths)
    inputs = [(path, _sidecar(path, ('.asr.txt', '.srt', '.vtt')), _sidecar(path, ('.ocr.txt',)) or cached.get(path, ''))
              for path in paths]
    if any(speech or screen for _, speech, screen in inputs):
        snap = snapshot_glossaries(legacy, [domain.id for domain in domains])
        domains = tuple(Domain(lib.id, lib.name, tuple(term.canonical for term in lib.terms if term.confirmed))
                        for lib in snap.libraries if lib.found)
    return _strongest(match_domains(domains, path, speech, screen) for path, speech, screen in inputs)


def _strongest(groups):
    results = sorted((match for group in groups for match in group), key=lambda item: (-item.score, item.id))
    return tuple(dict.fromkeys(match.id for match in results))


def saved_ids(legacy):
    values = legacy.RUNTIME_SETTINGS.get('glossary', {}).get('enabled_glossary_ids') or ()
    return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


class IntakeMatcher(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.scope = self.recommended = ()
        self.catalog_key = None
        self.manual, self.pending = False, None
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.poll)

    def effective(self, saved):
        return list(dict.fromkeys((*saved, *(() if self.manual else self.recommended))))

    def override(self):
        self.manual = bool(self.scope)

    def update(self, paths, catalog):
        scope = tuple(dict.fromkeys(map(str, paths)))
        if self.scope == scope and self.catalog_key == catalog:
            return
        prior = self.effective(saved_ids(self.window.legacy))
        if self.pending is not None:
            self.pending.cancel(); self.pending = None
        self.timer.stop()
        if not set(scope).intersection(self.scope):
            self.manual = False
        self.scope, self.catalog_key = scope, catalog
        domains = tuple(Domain(identity, name) for identity, name, _ in catalog)
        self.recommended = _strongest(match_domains(domains, path) for path in scope) if not self.manual else ()
        if scope and domains and not self.manual:
            self.pending = _pool.submit(_batch, self.window.legacy, scope, domains)
            self.timer.start()
        self._refresh(prior)

    def _refresh(self, prior):
        if prior != self.effective(saved_ids(self.window.legacy)):
            self.window._refresh_glossary_chips(selection_receipt=True)

    def poll(self):
        if self.pending is None or not self.pending.done():
            return
        future, self.pending = self.pending, None
        self.timer.stop()
        if not self.manual:
            prior = self.effective(saved_ids(self.window.legacy))
            try:
                self.recommended = future.result()
            except (OSError, ValueError, TypeError, RuntimeError):
                return
            self._refresh(prior)


def sync_intake(window):
    matcher = getattr(window, '_domain_matcher', None)
    if matcher is None:
        if not window.media_paths or not isinstance(window, QObject):
            return
        matcher = window._domain_matcher = IntakeMatcher(window)
    matcher.update(window.media_paths, getattr(window, '_domain_catalog', ()))
