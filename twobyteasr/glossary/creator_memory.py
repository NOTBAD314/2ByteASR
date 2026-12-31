"""Opt-in, local-only creator suggestions. No listeners, project fields or ASR writes."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import json
import re
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from typing import TYPE_CHECKING
from uuid import uuid4

from .adaptive_intent import LOCAL_ID, applies, clean, digest, safe_text
from .adaptive_memory import Outdated, dumps
from .literal_automaton import LiteralAutomaton
from .project_entity_confirmations import confirmed_entity_occurrences

if TYPE_CHECKING:
    from ..studio.studio_text_tools import TextOccurrence


@dataclass(frozen=True)
class Choice:
    kind: str
    source: str
    target: str
    project: str
    event: str
    scope: str = "project"
    series: str = ""
    person: str = ""

    @property
    def context(self):
        return {"series": self.series} if self.scope == "series" else {"project": self.project}

    @property
    def evidence(self):
        scope = "系列 " + self.series if self.scope == "series" else "仅此工程"
        return f"本人 · {self.project} / {self.event} · {scope}"


@dataclass(frozen=True)
class Row:
    key: str
    choice: Choice
    hit: TextOccurrence
    sources: tuple[str, ...]
    conflicts: tuple[str, ...]


@dataclass(frozen=True)
class Batch:
    revision: str
    project: str
    series: str
    rows: tuple[Row, ...]
    binding: bytes = b""


@dataclass(frozen=True)
class Preference:
    revision: str
    key: str
    project: str
    series: str
    choice: Choice
    current: str
    label: str
    reason: str
    conflicts: tuple[str, ...]


HIGHLIGHT_TYPES = {
    "funny": "搞笑", "chaos": "混乱", "reaction": "反应", "story": "故事",
    "clutch": "逆转", "emotional": "情绪", "tutorial": "教程",
    "direct": "开场即重点", "dialogue": "铺垫型对话", "mixed": "字幕与弹幕", "solo": "单句反应",
}
HIGHLIGHT_ACTIONS = {
    "accept": "喜欢这类", "dislike": "不喜欢这类", "long": "铺垫太长",
    "short": "铺垫不足", "tail": "结尾拖沓",
}


def highlight_label(item):
    if item.target.startswith("trim:"):
        _, lead, tail = item.target.split(":")
        action = f"铺垫 {int(lead)/1000:g} 秒 · 收尾 {int(tail)/1000:g} 秒"
    else:
        action = HIGHLIGHT_ACTIONS[item.target]
    return HIGHLIGHT_TYPES[item.source] + " · " + action


def _validate(item):
    if item.scope not in ("project", "series") or (item.scope == "series") != bool(item.series):
        raise ValueError("请指定工程或具名系列")
    if not item.project or not item.event or not item.source or not item.target:
        raise ValueError("缺少来源或目标")
    for field, value in asdict(item).items():
        # Studio generates UUID4 hex IDs, which may contain long runs of digits.
        if (field in ("project", "event") and isinstance(value, str)
                and re.fullmatch(r"[a-f0-9]{12}4[a-f0-9]{3}[89ab][a-f0-9]{15}", value)):
            continue
        if not isinstance(value, str) or clean(value) != value or "/" in value or "\\" in value:
            raise ValueError("仅接受短文字与本机编号")
    if (item.kind == "name") != bool(item.person) or LOCAL_ID.fullmatch(item.person):
        raise ValueError("需本人指定稳定人物身份")
    if item.kind == "highlight":
        if item.source not in HIGHLIGHT_TYPES or not (
                item.target in HIGHLIGHT_ACTIONS or re.fullmatch(r"trim:[0-9]{1,5}:[0-9]{1,5}", item.target)):
            raise ValueError("精华类型或操作无效")
        return
    if item.kind == "cut":
        if item.target not in {"keep", "remove", "trim"}:
            raise ValueError("无效剪辑取舍")
        return
    if item.kind in ("style", "export"):
        return
    if item.kind not in ("name", "correction") or not safe_text(item.source, item.target, item.kind):
        raise ValueError("不支持的改词")


class CreatorMemory:
    """One dedicated file under an explicitly supplied local profile directory."""

    def __init__(self, directory):
        self.path = Path(directory) / "creator-memory.sqlite3"

    @contextmanager
    def _transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            db.execute("CREATE TABLE IF NOT EXISTS consent(enabled INTEGER, revision TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS choices(id TEXT PRIMARY KEY, item TEXT UNIQUE)")
            db.execute("CREATE TABLE IF NOT EXISTS series_map(project TEXT PRIMARY KEY, series TEXT)")
            yield db

    def series_for(self, project):
        if not self.path.exists():
            return ""
        with self._transaction() as db:
            return self._series(db, project.project_id)

    def bind_series(self, project, series):
        if (not project.project_id or clean(series) != series or "/" in series or "\\" in series):
            raise ValueError("请输入简短的系列名称")
        with self._transaction(True) as db:
            if self._state(db)[0] != 1:
                raise Outdated("请先启用记忆")
            db.execute("DELETE FROM series_map WHERE project=?", (project.project_id,))
            if series:
                db.execute("INSERT INTO series_map VALUES (?,?)", (project.project_id, series))
            db.execute("UPDATE consent SET revision=?", (uuid4().hex,))

    @staticmethod
    def _state(db):
        return db.execute("SELECT enabled,revision FROM consent").fetchone() or (0, "")

    @property
    def enabled(self):
        if not self.path.exists():
            return False
        with self._transaction() as db:
            return self._state(db)[0] == 1

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise TypeError("需明确开关")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction(True) as db:
            db.execute("DELETE FROM consent")
            db.execute("INSERT INTO consent VALUES (?,?)", (enabled, uuid4().hex))

    def learn_edit(self, command, cue_id, span, *, kind, decision, series="", person=""):
        """Call only after a committed literal edit and a separate Remember action."""
        if decision != "remember" or command.origin != "user_edit":
            return None
        from ..projects.document_read import read_records_only
        from ..timeline.studio_commands import BatchReplaceTextCommand, SetCueFieldsCommand

        if kind not in ("name", "correction"):
            raise ValueError("请指定改词类型")
        if isinstance(command, SetCueFieldsCommand) and cue_id == command.cue_id:
            before, after = command.before["text"], command.after["text"]
        elif isinstance(command, BatchReplaceTextCommand):
            before, after = command.before[cue_id], command.after[cue_id]
        else:
            raise ValueError("需已提交的字幕命令")
        left, right = span
        end = right + len(after) - len(before)
        if (not 0 <= left < right <= len(before) or end <= left
                or before[:left] != after[:left] or before[right:] != after[end:]
                or [c.text for c in read_records_only(command.project) if c.id == cue_id] != [after]):
            raise Outdated("请重新选取已提交的改词")
        item = Choice(kind, before[left:right], after[left:end], command.project.project_id,
                      cue_id, "series" if series else "project", series, person)
        return self.record(item, origin=command.origin, decision=decision)

    def record(self, item, *, origin, decision):
        """Trusted manual event boundary. Never infer consent from a selected suggestion."""
        expected = {"cut": "manual_cut", "style": "manual_style", "export": "manual_export"}
        expected["highlight"] = "manual_highlight"
        if (decision != "remember" or origin != expected.get(item.kind, "user_edit")
                or not self.path.exists()):
            return None
        with self._transaction(True) as db:
            if self._state(db)[0] != 1:
                return None
            _validate(item)
            if item.kind == "highlight":
                if self._series(db, item.project) != item.series:
                    raise Outdated("系列已改变，请重新确认")
                if any(c.kind == item.kind and c.event == item.event for _, c in self._items(db)):
                    raise Outdated("这次选择已记住")
            payload = dumps(asdict(item))
            old = db.execute("SELECT id FROM choices WHERE item=?", (payload,)).fetchone()
            if old:
                return old[0]
            key = uuid4().hex
            db.execute("INSERT INTO choices VALUES (?,?)", (key, payload))
            db.execute("UPDATE consent SET revision=?", (uuid4().hex,))
            return key

    @staticmethod
    def _series(db, project_id):
        row = db.execute("SELECT series FROM series_map WHERE project=?", (project_id,)).fetchone()
        return row[0] if row else ""

    def highlight_choices(self, project):
        """Read consent, binding and evidence in the same local transaction."""
        if not self.path.exists() or not project.project_id:
            return ()
        with self._transaction() as db:
            if self._state(db)[0] != 1:
                return ()
            series = self._series(db, project.project_id)
            context = dict(project=project.project_id, series=series)
            return tuple(item for _, item in self._items(db)
                         if item.kind in ("highlight", "cut") and applies(item.context, context))

    def clear_highlights(self, expected_keys, *, confirmed=False):
        """Erase the exact highlight inventory the author reviewed, in one transaction.

        Rough cuts, text, style, series bindings and the enable switch are independent.
        A second window cannot silently add its decisions to the deletion.
        """
        if confirmed is not True or not expected_keys or not self.path.exists():
            return 0
        with self._transaction(True) as db:
            actual = tuple(key for key, item in self._items(db) if item.kind == "highlight")
            if actual != tuple(expected_keys):
                raise Outdated("精华偏好已改变，请重新查看")
            db.executemany("DELETE FROM choices WHERE id=?", ((key,) for key in actual))
            db.execute("UPDATE consent SET revision=?", (uuid4().hex,))
            return len(actual)

    def forget(self, key):
        if not self.path.exists():
            return False
        with self._transaction(True) as db:
            if not db.execute("DELETE FROM choices WHERE id=?", (key,)).rowcount:
                return False
            db.execute("UPDATE consent SET revision=?", (uuid4().hex,))
            return True

    @staticmethod
    def _items(db):
        for key, raw in db.execute("SELECT id,item FROM choices ORDER BY rowid"):
            item = Choice(**json.loads(raw))
            _validate(item)
            yield key, item

    def inventory(self):
        """Allow inspection and forgetting even with suggestions turned off."""
        if not self.path.exists():
            return ()
        with self._transaction() as db:
            return tuple(self._items(db))

    def preview(self, project, **context):
        if not self.path.exists():
            return Batch("", project.project_id, context.get("series", ""), ())
        with self._transaction() as db:
            return self._preview(db, project, **context)

    def _preview(self, db, project, *, glossary, series="", people=None, locked_ids=(), page=None):
        from ..projects.document_read import read_fields, read_records_only
        from ..studio.studio_text_tools import TextOccurrence, cue_locked
        from ..studio.text_search_snapshot import text_key
        from ..timeline.caption_locks import locked_ids as project_locks

        enabled, rev = self._state(db)
        context = dict(project=project.project_id, series=series)
        rules = defaultdict(list)
        if enabled == 1:
            for key, item in self._items(db):
                if item.kind in ("name", "correction") and applies(item.context, context):
                    rules[item.source].append((key, item))
        if not rules:
            return Batch(rev, project.project_id, series, ())
        library = defaultdict(set)
        for alias, target in glossary:
            library[alias].add(target)
        # A canonical form can itself contain the alias. Longest match protects it.
        canonical = {i.target for group in rules.values() for _, i in group if i.source in i.target}
        matcher = LiteralAutomaton(set(rules) | canonical)
        locks = set(locked_ids) | project_locks(project, page)
        cues = read_records_only(project)
        view = SimpleNamespace(project_id=project.project_id, media=project.media, cues=cues,
                               generation_metadata=read_fields(project, "generation_metadata") or {})
        disputed = []
        local = defaultdict(set)
        for hit in confirmed_entity_occurrences(view, diagnostics=disputed):
            local[hit.original].add(hit.replacement)
        rows = []
        if len({c.id for c in cues}) != len(cues):
            raise Outdated("字幕编号重复")
        for cue in cues:
            if cue.id in locks or cue_locked(cue):
                continue
            for span in matcher.finditer(cue.text):
                alias = cue.text[span.left:span.right]
                person = (people or {}).get((cue.id, span.left))
                group = rules.get(alias, ())
                named = any(i.person for _, i in group)
                # A generic rule must never turn a known name into an unscoped edit.
                candidates = defaultdict(list)
                for key, item in group:
                    if named and (not item.person or (person and item.person != person)):
                        continue
                    candidates[item.person, item.target].append((key, item))
                targets = {target for _, target in candidates}
                targets.update(i.target for _, i in group if not i.person)
                for sources in candidates.values():
                    key, item = sources[0]
                    conflicts = []
                    if item.person and not person:
                        conflicts.append("请先确认人物身份")
                    if len(targets) > 1:
                        conflicts.append("记忆冲突 · " + "、".join(sorted(targets)))
                    if alias in disputed or local[alias] - {item.target}:
                        conflicts.append("与本工程的人名确认冲突")
                    other = library[alias] - {item.target}
                    if other:
                        conflicts.append("词库冲突 · " + "、".join(sorted(other)))
                    reason = "同系列" if item.series else "同工程"
                    reason += " · " + (item.person or "人工改词")
                    hit = TextOccurrence(cue.id, cue.start_ms, alias, item.target, span.span(),
                                         reason=reason, source="creator_memory",
                                         evidence="；".join(i.evidence for _, i in sources),
                                         default_selected=False, baseline=cue.text,
                                         proposal_id=digest(rev, project.project_id, key, cue.id, span.left))
                    rows.append(Row(key, item, hit, tuple(k for k, _ in sources), tuple(conflicts)))
        return Batch(rev, project.project_id, series, tuple(rows), text_key(project, mode="original"))

    def confirm(self, project, stack, batch, selected, *, confirmed, changed=None, **context):
        """On the Studio thread, re-read live inputs and push exactly one undo step."""
        from ..studio.studio_text_tools import values_from_occurrences
        from ..timeline.studio_commands import BatchReplaceTextCommand, MutationOrigin

        ids = set(selected)
        if confirmed is not True or not ids:
            return False
        if not self.path.exists() or (context.get("page") is not None and
                                      context["page"].session.project is not project):
            raise Outdated("记忆已移除或工程已切换")
        with self._transaction(True) as db:
            current = self._preview(db, project, **context)
            if current != batch:
                raise Outdated("记忆或字幕已变更，请重新预览")
            hits = [r.hit for r in current.rows if r.hit.proposal_id in ids and not r.conflicts]
            if len(hits) != len(ids):
                raise Outdated("选取内容有冲突或已失效")
            values = values_from_occurrences(project, hits, strict=True)
            page = context.get("page")
            if page is not None:
                from ..studio.studio_find_replace import apply_occurrences

                if stack is not page.session.undo_stack:
                    raise Outdated("工程已切换")
                count, _ = apply_occurrences(page, hits, title="采用创作者记忆")
                if count != len(hits):
                    raise Outdated("未完整应用，请核对当前字幕及撤销记录")
                return True
            stack.push(BatchReplaceTextCommand(project, values, changed=changed,
                                               origin=MutationOrigin.MODEL_ADOPTION))
            return True

    def preferences(self, project, *, series="", current, available, protected=()):
        """current maps (kind, use case) to a live ID. available maps kind to ID/label."""
        if not self.path.exists():
            return ()
        with self._transaction() as db:
            enabled, rev = self._state(db)
            if enabled != 1:
                return ()
            matches = defaultdict(list)
            context = dict(project=project.project_id, series=series)
            for key, item in self._items(db):
                slot = (item.kind, item.source)
                if (item.kind in ("cut", "style", "export") and slot in current
                        and applies(item.context, context)):
                    matches[slot].append((key, item))
            result = []
            for slot, candidates in matches.items():
                targets = {i.target for _, i in candidates}
                for key, item in candidates:
                    if item.target == current[slot] and len(targets) == 1:
                        continue
                    labels = available.get(item.kind, {})
                    conflicts = []
                    if item.target not in labels:
                        conflicts.append("此预设或操作当前不可用")
                    if len(targets) > 1:
                        conflicts.append("不同取舍 · " + "、".join(sorted(targets)))
                    if slot in protected:
                        conflicts.append("本工程已手动指定")
                    reason = ("同系列" if item.series else "同工程") + " · " + item.source
                    result.append(Preference(rev, key, project.project_id, series, item, current[slot],
                                             labels.get(item.target, item.target), reason, tuple(conflicts)))
            return tuple(result)

    def accept_preference(self, project, row, *, confirmed, **context):
        """Return a selection for the host's existing preview. Never execute a cut/export."""
        if confirmed is not True:
            return None
        if row.conflicts or row not in self.preferences(project, **context):
            raise Outdated("偏好已变更或冲突，请重新预览")
        return row.choice.target
