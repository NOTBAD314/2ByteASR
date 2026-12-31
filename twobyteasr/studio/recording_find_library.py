"""Read-only projection of explicitly selected saved Studio recordings."""
from dataclasses import replace
from pathlib import Path
import copy
import json
import os

from ..media import shot_cache
from ..media.danmaku_binding import analysis_sources, effective_path, primary_source
from ..projects import project_read_cache
from ..projects.studio_project import SubtitleProject
from ..timeline.cut_ai import footage_dir
from .recording_find import check, from_project
from .studio_danmaku import parse_danmaku_xml


def project_key(path):
    return os.path.normcase(os.path.abspath(path))


def _saved_project(path):
    # load_project can repair files. Decode without opening a session, applying
    # autosaves or sharing a live editor. Avoid stat-only cache hits after replace.
    frozen, _ = project_read_cache.parse_document(path)
    payload = project_read_cache._thaw(frozen, defer_journal=True)
    payload.pop(project_read_cache._EXTENSIONS, None)
    if payload.get("_render_snapshot_only"):
        raise ValueError("渲染快照不可搜索")
    return SubtitleProject.from_dict(payload, owned=True)


def _read_project(path, cancel, warnings):
    from .studio_hub import _allowed_library_path
    if not _allowed_library_path(path):
        raise ValueError("工程不在允许范围")
    dependencies = [shot_cache.source_stamp(path, cancelled=cancel)]
    project = _saved_project(path)
    check(cancel)
    paths = [a.canonical_source for a in analysis_sources(project)] or [primary_source(project)]
    for media in dict.fromkeys(paths):
        check(cancel)
        # Each projection is a separate recording, never join clips across files.
        view = copy.copy(project)
        view.studio_state = dict(project.studio_state, highlight_source_path=media)
        try:
            yield _recording(path, view, list(dependencies), cancel, warnings)
        except InterruptedError:
            raise
        except (OSError, ValueError) as exc:
            check(cancel)
            warnings.append(f"{path.parent.name}/{path.stem} · {Path(media).name} · {exc}")


def _recording(path, project, dependencies, cancel, warnings):
    media = primary_source(project)
    if not media or not Path(media).is_file():
        raise FileNotFoundError("原片离线")
    stamp = shot_cache.source_stamp(media, cancelled=cancel)
    shot_path = shot_cache.location(None, stamp, .30)
    scan = shot_cache.read(shot_path, stamp)
    if scan is not None:
        dependencies.append(shot_cache.source_stamp(shot_path, cancelled=cancel))
    document = None
    xml = effective_path(project)
    if xml:
        try:
            version = shot_cache.source_stamp(xml, cancelled=cancel)
            document = parse_danmaku_xml(xml, cancel_check=cancel)
            dependencies.append(version)
        except (OSError, ValueError, SyntaxError):
            check(cancel)
            warnings.append(f"{path.stem} 弹幕离线或损坏")
    footage = None
    folder = footage_dir(path)
    for manifest in sorted(folder.glob("*/index.json")):
        check(cancel)
        try:
            if not manifest.resolve().is_relative_to(folder.resolve()):
                continue
            version = shot_cache.source_stamp(manifest, cancelled=cancel)
            data = json.loads(manifest.read_bytes())
            if not isinstance(data, dict) or project_key(data["path"]) != project_key(media):
                continue
            from ..media.footage_index import _key
            if not any(data.get("index_key") == _key(media, data["step_ms"], flag, 1000)
                       for flag in (True, False)):
                warnings.append(f"{path.stem} 已忽略旧素材索引")
                continue
            if (not all(isinstance(r, dict) and type(r.get("from_ms")) is int
                        and type(r.get("to_ms")) is int and r["from_ms"] < r["to_ms"]
                        and isinstance(r.get("text"), str) for r in data.get("text", ()))
                    or not all(type(t) is int for t in data.get("cuts_ms", ()))):
                raise ValueError("无效索引字段")
            if footage is None or data.get("text"):
                footage = data
                dependencies.append(version)
            if data.get("text"):
                break
        except (OSError, TypeError, ValueError, KeyError):
            check(cancel)
            warnings.append(f"{path.stem} 素材索引不可用")
    offset = (project.studio_state.get("highlight_analysis") or {}).get("danmaku_offset_ms", 0)
    rec = from_project(project_key(path), path.stem, project, document=document,
                       chat_offset=int(offset or 0), footage=footage, scan=scan, cancel=cancel,
                       revision=project.project_id)
    if rec.stamp != stamp:
        raise ValueError("读取期间原片变动")
    return replace(rec, dependencies=tuple(dependencies))


class LibrarySources:
    """Called only on the panel worker. Never enumerate projects outside the selection."""
    def __init__(self, paths):
        self.paths = tuple(paths)
        self.warnings = []

    def __call__(self, cancel):
        self.warnings = []
        for path in self.paths:
            check(cancel)
            try:
                yield from _read_project(path, cancel, self.warnings)
            except InterruptedError:
                raise
            except Exception as exc:
                check(cancel)
                self.warnings.append(f"{path.parent.name}/{path.name} 读取失败 · {exc}")
