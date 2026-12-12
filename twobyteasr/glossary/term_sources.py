"""Structured multilingual term sources (official or community) behind one interface.

An adapter knows how to *fetch* a source's public files and how to *parse*
them into concepts aligned by a stable key; it never ships the text itself.
``run_source`` fetches, parses, applies ``term_source_guard`` and, when the
snapshot passes, installs it as an official dictionary (``official_dictionary``)
so recall, search and promotion work exactly like an imported pack.
``to_multilingual_concepts`` gives the same concepts in the user-glossary
concept model (``multilingual_terms``) for an explicit import.

Adding a source: subclass ``TermSourceAdapter``, implement ``fetch`` (returns
raw payloads per locale) and ``parse`` (returns ``SourceSnapshot``), register
it in ``ADAPTERS``.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from .corpus_bundle import Concept
from .term_source_guard import GuardPolicy, GuardVerdict, SourceStats


@dataclass
class SourceSnapshot:
    concepts: dict[str, Concept]
    stats: SourceStats
    version: str = ''
    scope: str = ''
    urls: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class TermSourceAdapter:
    source_id = ''
    title = ''
    game_names: tuple[str, ...] = ()
    locales: tuple[str, ...] = ()
    policy = GuardPolicy()

    def fetch(self, board, emit: Callable[[str, str], None]) -> dict:
        raise NotImplementedError

    def parse(self, fetched: dict) -> SourceSnapshot:
        raise NotImplementedError


# ------------------------------------------------------------ Minecraft
MINECRAFT_KINDS = {'entity': '实体', 'block': '方块', 'item': '物品', 'enchantment': '附魔',
                   'effect': '状态效果', 'biome': '群系'}
MINECRAFT_LOCALES = {'en_us': 'en', 'ja_jp': 'ja', 'zh_tw': 'zh-Hant', 'zh_cn': 'zh-Hans'}


class MinecraftJavaSource(TermSourceAdapter):
    """Mojang's public language assets, aligned by registry key.

    ``en_us.json`` is packed inside the client JAR, which this app never
    downloads; when the asset index has no ``en_us`` the adapter reads
    ``en_gb`` for English and says so in the snapshot notes.
    """
    source_id = 'minecraft-java'
    title = 'Minecraft Java 官方多语名称'
    game_names = ('Minecraft', '我的世界', '我的世界 Java 版', 'マインクラフト', '當個創世神')
    locales = tuple(MINECRAFT_LOCALES)
    policy = GuardPolicy(min_entries=500, min_hit_rate=0.02, max_drop=0.10, max_empty_increase=0.05,
                         max_empty_ratio=0.20)

    def fetch(self, board, emit):
        from .minecraft_catalogs import json_fetcher, language_asset, release_assets
        get_json = json_fetcher(board, emit)
        version, entry, objects = release_assets(get_json)
        tables: dict[str, dict] = {}
        urls: dict[str, str] = {}
        notes: list[str] = []
        for locale in self.locales:
            name = locale
            if 'minecraft/lang/' + locale + '.json' not in objects and locale == 'en_us':
                name = 'en_gb'
                notes.append('en_us 在客户端 JAR 内（不下载 JAR），英文改用资源索引里的 en_gb')
            try:
                payload, url, _digest = language_asset(get_json, objects, name)
            except KeyError:
                notes.append(f'资源索引里没有 {name}')
                continue
            tables[locale] = payload
            urls[locale] = url
        return dict(version=version, tables=tables, urls=urls, notes=notes, release_url=entry.get('url', ''))

    def parse(self, fetched):
        from .minecraft_catalogs import key_statistics, translation_terms
        tables = fetched.get('tables') or {}
        base = tables.get('zh_cn') or next(iter(tables.values()), {})
        concepts: dict[str, Concept] = {}
        for row in translation_terms(base):
            key = row['registry_key']
            concepts[key] = Concept(key=key, kind='terms', category=row['category'])
        import re
        valid = re.compile(r'[%{}§\r\n]')
        for locale, payload in tables.items():
            lang = MINECRAFT_LOCALES[locale]
            for key, concept in concepts.items():
                value = payload.get(key)
                if isinstance(value, str) and 1 <= len(value.strip()) <= 64 and not valid.search(value):
                    concept.add(lang, value.strip(), 1, primary=True)
        concepts = {k: c for k, c in concepts.items() if c.names}
        total, recognized, empty = key_statistics(base) if base else (0, 0, 0)
        stats = SourceStats(entries=len(concepts), empty=empty, recognized=recognized, total_keys=total,
                            version=str(fetched.get('version') or ''))
        missing = [loc for loc in self.locales if loc not in tables]
        notes = list(fetched.get('notes') or ())
        if missing:
            notes.append('缺少语言：' + '、'.join(missing))
        return SourceSnapshot(concepts=concepts, stats=stats, version=stats.version,
                              scope=f'Java {stats.version} 官方语言资源（{"、".join(sorted(tables))}）；按注册键对齐',
                              urls=dict(fetched.get('urls') or {}), notes=notes)


ADAPTERS: dict[str, TermSourceAdapter] = {MinecraftJavaSource.source_id: MinecraftJavaSource()}


# ------------------------------------------------------------ running
@dataclass
class SourceRun:
    verdict: GuardVerdict
    snapshot: SourceSnapshot | None = None
    installed: object | None = None        # official_dictionary.InstallResult

    @property
    def message(self) -> str:
        parts = [self.verdict.message] if self.verdict.message else []
        if self.installed is not None and getattr(self.installed, 'message', ''):
            parts.append(self.installed.message)
        if self.snapshot is not None:
            parts.extend(self.snapshot.notes)
        return '；'.join(p for p in parts if p)


def run_source(adapter: TermSourceAdapter, board, emit=lambda *_: None, *, install: bool = True) -> SourceRun:
    """Fetch → parse → guard → (install). A refusal keeps the stored copy untouched."""
    from .term_source_guard import baseline, evaluate, record
    try:
        fetched = adapter.fetch(board, emit)
    except Exception as exc:   # upstream down, moved or blocked
        from ..providers.provider_diagnostics import redact_diagnostics
        return SourceRun(evaluate(baseline(adapter.source_id), None, adapter.policy,
                                  unreachable=redact_diagnostics(str(exc))[:200]))
    snapshot = adapter.parse(fetched)
    verdict = evaluate(baseline(adapter.source_id), snapshot.stats, adapter.policy)
    run = SourceRun(verdict, snapshot)
    if not verdict.accepted:
        emit('资料抓取', f'{adapter.title}：{verdict.message}')
        return run
    if install:
        from .official_dictionary import install_concepts
        run.installed = install_concepts(adapter.source_id, adapter.title, concepts=snapshot.concepts,
                                         game_names=adapter.game_names, languages=list(MINECRAFT_LOCALES.values())
                                         if isinstance(adapter, MinecraftJavaSource) else (),
                                         origin='source:' + adapter.source_id, version=snapshot.version,
                                         source=snapshot.scope, empty_values=snapshot.stats.empty, force=True)
    record(adapter.source_id, snapshot.stats)
    return run


def to_multilingual_concepts(source_id: str, snapshot: SourceSnapshot) -> list[dict]:
    """The snapshot in ``multilingual_terms`` concept rows (stable ids per source key)."""
    from .multilingual_terms import name_record
    rows = []
    for key, concept in snapshot.concepts.items():
        names = {}
        for lang, bucket in concept.names.items():
            if not bucket:
                continue
            top = concept.primary.get(lang) or max(bucket, key=bucket.get)
            names[lang] = name_record(top, sources=[f'{source_id}:{key}'], origin='官方来源')
        if names:
            stable = uuid.uuid5(uuid.NAMESPACE_URL, f'2byteasr-source:{source_id}:{key}').hex
            category = concept.category or '其他'
            rows.append(dict(id='concept:' + stable, names=names, category=category, categories=[category],
                             candidates={}, description=f'{source_id} {snapshot.version}'.strip(),
                             registry_key=key, fetched_at=time.time()))
    return rows
