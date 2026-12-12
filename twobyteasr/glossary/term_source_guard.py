"""Anti-degradation checks for term sources that are fetched or re-imported.

An upstream page can move, return an error page, or silently drop half of its
entries; writing that over a good copy degrades every later AI request without
any visible failure. Before an automatic fetch or a pack update replaces what
is stored, ``evaluate`` compares the new snapshot with the last accepted one:

* alive: the caller passes ``unreachable=...`` when the fetch failed; the old
  copy is kept and the reason is shown;
* migration: the share of upstream keys that still match the expected pattern
  (``hit_rate``) falls below ``min_hit_rate`` - the format probably changed;
* two metrics together: hit rate *and* an absolute entry count
  (``min_entries``); a tiny response with a perfect rate is not accepted;
* drift: the entry count dropped by more than ``max_drop`` (10 %) against the
  last accepted snapshot, or the empty-value ratio grew by more than
  ``max_empty_increase`` (or above ``max_empty_ratio``).

A refusal never deletes the old data; the accepted baseline is only updated by
``record`` after a passing verdict. Baselines live in
``%LOCALAPPDATA%\\2ByteASR\\term_source_guard.json``.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

_LOCK = threading.Lock()


@dataclass
class SourceStats:
    entries: int                 # usable entries after parsing
    empty: int = 0               # matched keys whose value was empty / unusable
    recognized: int = 0          # upstream keys matching the expected pattern
    total_keys: int = 0          # upstream keys looked at
    version: str = ''
    fetched_at: float = field(default_factory=time.time)

    @property
    def hit_rate(self) -> float:
        return self.recognized / self.total_keys if self.total_keys else (1.0 if self.entries else 0.0)

    @property
    def empty_ratio(self) -> float:
        whole = self.entries + self.empty
        return self.empty / whole if whole else 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict | None) -> 'SourceStats | None':
        if not isinstance(value, dict):
            return None
        try:
            return cls(entries=int(value.get('entries', 0)), empty=int(value.get('empty', 0)),
                       recognized=int(value.get('recognized', 0)), total_keys=int(value.get('total_keys', 0)),
                       version=str(value.get('version', '')), fetched_at=float(value.get('fetched_at', 0) or 0))
        except (TypeError, ValueError):
            return None


@dataclass
class GuardPolicy:
    min_entries: int = 1
    min_hit_rate: float = 0.0
    max_drop: float = 0.10
    max_empty_increase: float = 0.05
    max_empty_ratio: float = 0.30


@dataclass
class GuardVerdict:
    accepted: bool
    reasons: list[str] = field(default_factory=list)     # why it was refused
    notes: list[str] = field(default_factory=list)       # passing observations

    @property
    def message(self) -> str:
        return '；'.join(self.reasons or self.notes)


def evaluate(previous: SourceStats | None, current: SourceStats | None, policy: GuardPolicy | None = None,
             *, unreachable: str = '') -> GuardVerdict:
    policy = policy or GuardPolicy()
    if unreachable or current is None:
        return GuardVerdict(False, [f'上游不可用，保留现有数据：{unreachable or "没有取得内容"}'])
    reasons: list[str] = []
    notes: list[str] = []
    if current.total_keys and current.hit_rate < policy.min_hit_rate:
        reasons.append(f'上游格式可能已迁移：可识别的键只占 {current.hit_rate:.0%}'
                       f'（至少 {policy.min_hit_rate:.0%}）')
    if current.entries < policy.min_entries:
        reasons.append(f'条目只有 {current.entries} 条，低于下限 {policy.min_entries}')
    if current.empty_ratio > policy.max_empty_ratio:
        reasons.append(f'空值占 {current.empty_ratio:.0%}，超过 {policy.max_empty_ratio:.0%}')
    if previous is not None and previous.entries:
        drop = 1 - current.entries / previous.entries
        if drop > policy.max_drop:
            reasons.append(f'条目从 {previous.entries} 降到 {current.entries}（减少 {drop:.0%}，'
                           f'超过 {policy.max_drop:.0%}），拒绝覆盖')
        elif drop > 0:
            notes.append(f'条目减少 {drop:.1%}')
        if current.empty_ratio - previous.empty_ratio > policy.max_empty_increase:
            reasons.append(f'空值比例从 {previous.empty_ratio:.0%} 升到 {current.empty_ratio:.0%}，拒绝覆盖')
    return GuardVerdict(not reasons, reasons, notes)


def state_path() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'term_source_guard.json'


def _load() -> dict:
    try:
        value = json.loads(state_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def baseline(source_id: str) -> SourceStats | None:
    with _LOCK:
        return SourceStats.from_dict(_load().get(source_id))


def record(source_id: str, stats: SourceStats) -> None:
    with _LOCK:
        data = _load()
        data[source_id] = stats.to_dict()
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, path)


def check_and_record(source_id: str, stats: SourceStats | None, policy: GuardPolicy | None = None,
                     *, unreachable: str = '') -> GuardVerdict:
    verdict = evaluate(baseline(source_id), stats, policy, unreachable=unreachable)
    if verdict.accepted and stats is not None:
        record(source_id, stats)
    return verdict
