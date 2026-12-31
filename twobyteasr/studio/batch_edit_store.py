"""User-named local plans live outside projects, recognition jobs and Studio settings."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ..storage.atomic_files import write_text_atomic
from .batch_edit_rules import Rule, MAX_RULES, MODES, KINDS, Program


@dataclass(frozen=True)
class Scheme:
    name: str
    mode: str
    rules: tuple[Rule, ...]

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 80:
            raise ValueError('请填写 1 到 80 个字符的方案名称。')
        if any(ord(char) < 32 for char in self.name) or self.name != self.name.strip():
            raise ValueError('请移除名称首尾空格、换行或控制字符。')
        if self.mode not in MODES or not 1 <= len(self.rules) <= MAX_RULES:
            raise ValueError('请检查处理顺序和规则数量。')
        for row in self.rules:
            if (row.kind not in KINDS or not isinstance(row.enabled, bool) or
                    not all(isinstance(v, str) and len(v) <= 4096 for v in (row.find, row.replace))):
                raise ValueError('方案中的规则格式不正确。')


class SchemeStore:
    """Compare the prior entry while holding the file lock. Never replace unreadable data."""

    def __init__(self, path=None):
        if path is None:
            from ..projects.studio_project import studio_data_root
            path = studio_data_root() / 'batch-edit-plans.json'
        self.path = Path(path)

    def read(self):
        try:
            if self.path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError('方案文件超过 8 MB。')
            payload = json.loads(self.path.read_text('utf8'))
            if payload['version'] != 1 or not isinstance(payload['plans'], list):
                raise ValueError('未知的方案格式。')
            schemes = {}
            for item in payload['plans']:
                entry = Scheme(item['name'], item['mode'], tuple(Rule(**r) for r in item['rules']))
                if entry.name in schemes:
                    raise ValueError('方案文件中有重名记录。')
                schemes[entry.name] = entry
            return schemes
        except FileNotFoundError:
            return {}
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise ValueError('无法读取本地方案，请检查文件。原文件已保留。') from exc

    def save(self, item, previous=None):
        if any(r.enabled for r in item.rules):
            Program(item.rules, item.mode)
        return self._change(item.name, item, previous)

    def delete(self, previous):
        return self._change(previous.name, None, previous)

    def _change(self, name, item, expected):
        from PySide6.QtCore import QLockFile

        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.path) + '.lock')
        if not lock.tryLock(0):
            raise ValueError('另一窗口正在保存方案，请稍后再试。')
        try:
            entries = self.read()
            if entries.get(name) != expected:
                raise ValueError('同名方案已存在或已经更改，请重新载入或换一个名称。')
            if item is None:
                del entries[name]
            else:
                entries[name] = item
            payload = {'version': 1, 'plans': [asdict(v) for v in entries.values()]}
            data = json.dumps(payload, ensure_ascii=False, indent=2) + '\n'
            if len(data.encode('utf8')) > 8 * 1024 * 1024:
                raise ValueError('方案文件超过 8 MB，请先清理不用的方案。')
            write_text_atomic(self.path, data)
            return entries
        finally:
            lock.unlock()
