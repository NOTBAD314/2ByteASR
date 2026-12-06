"""Presentation of the words available to a run, separate from its saved snapshot."""
from __future__ import annotations

from dataclasses import dataclass

from ..i18n import join_text, tr


def recorded_term_count(value):
    """Historical reports may omit the count. Only a recorded zero means zero."""
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal():
        try:
            return int(value)
        except ValueError:
            pass
    return None


def recorded_glossary_counts(profile, events=()):
    snapshot = profile.get('terminology_snapshot')
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    effective = recorded_term_count(snapshot.get('effective_terms'))
    ids = profile.get('enabled_glossary_ids')
    libraries = snapshot.get('libraries')
    if effective is None or not (ids or libraries):
        for event in events:
            if not isinstance(event, dict) or event.get('event') != 'terminology_snapshot_loaded':
                continue
            if snapshot.get('snapshot_digest') and event.get('snapshot_digest') != snapshot['snapshot_digest']:
                continue
            if effective is None:
                effective = recorded_term_count(event.get('effective_terms'))
            libraries = libraries or event.get('libraries')
            break
    if not isinstance(ids, (list, tuple)) or not ids:
        ids = [row.get('id') for row in libraries if isinstance(row, dict)] if isinstance(libraries, list) else []
    count = len({str(identity) for identity in ids if identity and str(identity).strip()})
    if not count and profile.get('domain_terms') and str(profile.get('game') or '').strip():
        count = 1
    return count, effective


def recorded_glossary_label(count, effective):
    if count and effective == 0:
        return tr('{count} 个词库（0 词未生效）', count=count)
    if count and effective is not None:
        return tr('{count} 个词库（有效词 {terms} 个）', count=count, terms=effective)
    return tr('{count} 个词库', count=count)


def excluded_entries(legacy, ids):
    """Distinguish a new library from one containing only excluded entries."""
    wanted = set(ids)
    if not wanted:
        return {}
    payload = getattr(legacy, 'load_learned_term_payload', lambda: {})() or {}
    states = {}
    games = payload.get('games', {})
    for key, entry in games.items():
        if not isinstance(entry, dict):
            continue
        identity = entry.get('library_id') or key
        if identity not in wanted:
            continue
        mappings = [row for row in entry.get('mappings', ()) if isinstance(row, dict) and row.get('to')]
        concepts = entry.get('concepts', ())
        if (any('ignored' not in (row.get('status'), row.get('review_status')) for row in mappings)
                or any(concept.get('names') or any(concept.get('candidates', {}).values()) for concept in concepts)):
            states[identity] = 'pending'
        elif mappings or entry.get('hidden_reference_terms') or entry.get('hidden_references'):
            states[identity] = 'hidden'
    return states


@dataclass(frozen=True)
class SelectionFeedback:
    selected: int
    effective: int
    empty: int
    reference_only: int
    missing: int
    conflicts: bool
    hidden_only: int

    @classmethod
    def from_summary(cls, summary, *, legacy=None, excluded=None):
        libraries = summary['libraries']
        without_entries = [row['id'] for row in libraries
                           if row['found'] and not row['confirmed_terms'] and not row['reference_terms']]
        if excluded is None:
            excluded = excluded_entries(legacy, without_entries)
        empty = sum(identity not in excluded for identity in without_entries)
        hidden = sum(excluded.get(identity) == 'hidden' for identity in without_entries)
        missing = sum(not row['found'] for row in libraries)
        without_confirmed = sum(row['found'] and not row['confirmed_terms'] for row in libraries)
        return cls(len(libraries), summary['effective_terms'], empty, without_confirmed - empty - hidden,
                   missing, bool(summary['conflicts']), hidden)

    @property
    def warns(self):
        return self.selected > 0 and bool(not self.effective or self.empty or self.reference_only
                                          or self.missing or self.conflicts or self.hidden_only)

    def description(self):
        if self.selected and self.empty == self.selected:
            return tr('所选词库还没有词（0 词），本次不会按词库修正。')
        if self.selected and self.reference_only == self.selected:
            return tr('只有参考或待确认词，有效词为 0。请先确认词条。')
        if self.selected and self.missing == self.selected:
            return tr('所选词库已不存在，有效词为 0。请重新选库。')
        parts = [tr('有效词 {count} 个', count=self.effective)]
        if self.empty:
            parts.append(tr('{count} 个空词库', count=self.empty))
        if self.reference_only:
            parts.append(tr('{count} 个库只有参考或待确认词', count=self.reference_only))
        if self.missing:
            parts.append(tr('{count} 个词库已不存在', count=self.missing))
        if self.hidden_only:
            parts.append(tr('{count} 个库的词条均已隐藏或忽略', count=self.hidden_only))
        if self.conflicts:
            parts.append(tr('有词条冲突，请检查术语库'))
        elif not self.effective and self.selected > self.empty + self.reference_only + self.missing + self.hidden_only:
            parts.append(tr('请检查词条的纠错开关'))
        return join_text(parts)

    def picker_label(self):
        if self.empty:
            return tr('空词库（0 词）')
        if self.reference_only:
            return tr('有效词 0 个（待确认）')
        if self.missing:
            return tr('词库已不存在（有效词 0 个）')
        if self.hidden_only:
            return tr('有效词 0 个（已隐藏或忽略）')
        return tr('有效词 {count} 个', count=self.effective)
