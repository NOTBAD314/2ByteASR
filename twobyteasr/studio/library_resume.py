"""Per-copy editing position. Never call capture_view_fields or save a project here."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..i18n import tr
from ..projects.studio_project import studio_settings_path
from ..storage.atomic_files import write_bytes_atomic
from ..storage.studio_settings import _locked


def _store():
    return studio_settings_path().with_name("editing-positions.json")


def _key(path):
    name = os.path.normcase(os.path.abspath(path))
    return hashlib.sha256(os.fsencode(name)).hexdigest()


def _read():
    try:
        data = json.loads(_store().read_text("utf8"))
    except FileNotFoundError:
        return {"enabled": True, "copies": {}}
    if (not isinstance(data, dict) or not isinstance(data.get("copies"), dict)
            or not isinstance(data.get("enabled"), bool)):
        raise ValueError("Invalid editing positions")
    return data


def enabled():
    try:
        return _read()["enabled"]
    except (OSError, ValueError):
        return False


def update(*, recording=None, forget=None, snapshot=None):
    path = _store()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path, True):
        data = _read()
        if recording is not None:
            data["enabled"] = recording
        copies = data["copies"]
        if forget is not None:
            copies.pop(_key(forget), None)
        if snapshot is not None:
            if not data["enabled"]:
                return
            key, state = snapshot
            copies.pop(key, None)
            copies[key] = state
            while len(copies) > 100:
                copies.pop(next(iter(copies)))
        write_bytes_atomic(path, json.dumps(data, ensure_ascii=False).encode("utf8"))


def remember(page):
    project = getattr(page, "project", None)
    path = getattr(page, "project_path", None)
    if (project is None or not path or getattr(page, "working_copy", False)
            or not getattr(page, "_position_owner", None) or page._position_owner() is not project):
        return
    try:
        if not enabled():
            return
        fields = page._live_view_fields()
        state = {k: fields[k] for k in ("last_selected_cue", "playhead_ms", "scroll_ms", "timeline_view")}
        state.update(project_id=project.project_id, updated_at=project.updated_at)
        update(snapshot=(_key(path), state))
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError, KeyError):
        # Optional local view history may never prevent closing/switching.
        return


def notice(page, text):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QToolTip
    QToolTip.showText(page.mapToGlobal(QPoint(24, 56)), tr(text), page)


class LibraryView:
    """The request owns its choice, including through deferred opens and cancellation."""
    def __init__(self, page, path, start):
        self.page, self.path, self.start = page, path, start
        self.library_view = self
        self.reason = ""
        self.prepared = False

    def prepare(self, project, path, saved, cues):
        self.prepared = True
        start = dict(saved, playhead_ms=0, scroll_ms=0, last_selected_cue="")
        if self.start:
            return start
        if _key(self.path) != _key(path):
            self.reason = "这是新的工程副本，已从头打开。"
            return start
        try:
            data = _read()
            row = data["copies"].get(_key(path))
            if not data["enabled"] or row is None:
                self.reason = "没有本机续剪记录，使用工程保存的位置。"
                return saved
            if not row["project_id"] or row["project_id"] != project.project_id:
                self.reason = "工程身份已改变，已从头打开。"
                return start
            timing = row["timeline_view"]
            if (timing["mode"] not in ("manual", "initial", "fit")
                    or not all(type(v) is int and 0 <= v <= 2**53
                               for v in (row["playhead_ms"], row["scroll_ms"], timing["duration_ms"]))
                    or timing["duration_ms"] < 1000):
                raise ValueError
            cue_id = row["last_selected_cue"]
            if cue_id and sum(c.id == cue_id for c in cues) != 1:
                self.reason = "上次选中的字幕已删除或无法唯一定位，已从头打开。"
                return start
            if row["updated_at"] != project.updated_at:
                if not cue_id:
                    self.reason = "工程已改变，缺少字幕定位依据，已从头打开。"
                    return start
                self.reason = "工程已改变，已按字幕 ID 恢复选择，请核对播放位置。"
            return dict(saved, **{k: row[k] for k in ("playhead_ms", "last_selected_cue", "timeline_view", "scroll_ms")})
        except (KeyError, ValueError, OSError, TypeError, OverflowError):
            self.reason = "续剪记录无法读取，已从头打开。"
            return start

    def __call__(self, page=None):
        page = page or self.page
        page.video.set_paused(True)
        if not self.prepared:
            self.reason = "工程已在工作台中打开，保留当前视图。"
        if self.reason:
            notice(page, self.reason)
