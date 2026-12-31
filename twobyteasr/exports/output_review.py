"""Last verified output and review marks are scoped to one entry in .outputs.json."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import os
import re

from .output_delivery import length_ms, ranges
from .output_review_map import Reason, Window, capture, changes, digest, windows


def bind_revision(book, project, follow_revision):
    """Opt in only from Studio. Reading a sidecar never rewrites it.

    Keep the legacy exact-version rule for programmatic clients. Never guess
    that an older, unbound sidecar with different captions is this project.
    """
    from ..projects.project_fields import formal
    data = book._data
    owner = digest([project.project_id, os.path.normcase(os.path.abspath(project.media.path))])
    anchored = bool(project.project_id and project.media.path and data.get("review_owner") == owner)
    same = data.get("source") == book._identity
    if (data.get("schema") != 1 or not same and not (follow_revision and anchored)
            or data.get("review_owner", owner) != owner):
        raise ValueError("来源版本不同，请打开原版本或另建清单文件。无法核对时全量待检")
    book._retained_corrections = set()
    if follow_revision and anchored:
        # A removed caption may still have a manual correction in undo history.
        # Keep it there. Do not apply it to a different caption or discard it.
        for film in data["films"].values():
            for state in (film["now"], *film["past"], *film["future"]):
                book._retained_corrections.update(state["corrections"].keys() - book._owners)
    graph = digest([book._identity, project.edit_sequence, project.effects, project.style_recipes,
                    [asdict(x) for x in (*project.video_tracks, *project.audio_tracks,
                                         *project.media_pool, *project.speakers, *project.av_track_groups)],
                    {k: v for k, v in project.studio_state.items()
                     if formal("studio_state", k) and k != "editor_branch_journal_v1" or k == "portrait_canvas"},
                    project.generation_metadata.get("translation_records"),
                    project.generation_metadata.get("translations")])
    book._review_owner, book._graph = owner, graph
    if follow_revision and (not same or data.get("review_graph", graph) != graph):
        for film in data["films"].values():
            # Retain the last proof, but never retry a queued frozen job as the new edit.
            film.update(status="draft", issues=[], output="", job_id="", target="")
    data.update(source=book._identity, review_owner=owner, review_graph=graph)


@dataclass(frozen=True)
class ReviewPlan:
    key: str
    mode: str
    duration: int
    cuts: tuple[tuple[int, int], ...]
    windows: tuple[Window, ...]
    confirmed: frozenset[str]
    trusted: bool
    notice: str
    version: str
    path: str = ""
    file_stamp: tuple = ()

    @property
    def pending(self):
        return tuple(w for w in self.windows if w.token not in self.confirmed)

    @property
    def watch_ms(self):
        return sum(w.end - w.start for w in self.pending)


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _file(path, key, cancelled):
    from ..projects.studio_project import require_private_output
    target = Path(path)
    if (not target.is_absolute() or str(target).replace("\\", "/").startswith("//")
            or not target.parent.name.startswith(key+"-") or target.stem != "film"
            or target.suffix not in (".mp4", ".mov", ".mkv", ".webm", ".flv")
            or target.resolve() != target or not require_private_output(target).is_file()):
        raise ValueError("找不到原成片或位置已变更")
    stamp = _stamp(target.stat())
    if not stamp[2]:
        raise ValueError("成片为空")
    h = sha256()
    with target.open("rb") as f:
        if _stamp(os.fstat(f.fileno())) != stamp:
            raise ValueError("成片已被替换")
        while True:
            if cancelled():
                raise InterruptedError()
            block = f.read(1024*1024)
            if not block:
                break
            h.update(block)
    if _stamp(target.stat()) != stamp:
        raise ValueError("核对中成片有变更")
    return h.hexdigest(), stamp


def _verified(book, key, cancelled):
    saved = book._data["films"][key].get("review")
    if not saved:
        raise ValueError("尚无可核实的输出快照")
    item = dict(saved)
    token = item.pop("checksum")
    if (item["schema"] != 1 or item["owner"] != book._review_owner or item["key"] != key
            or not item["job"] or not re.fullmatch("sha256:[0-9a-f]{64}", item["revision"])
            or token != digest(item)):
        raise ValueError("成片或工程身分不符")
    film = book._data["films"][key]
    if film["status"] == "done" and (
            film["output"] != item["path"] or film["job_id"] != item["job"]):
        raise ValueError("最近的交付记录与快照不符")
    expected, stamp = _file(item["path"], key, cancelled)
    if item["sha256"] != expected:
        raise ValueError("成片内容已变更")
    return saved, stamp


def _duration(view):
    return sum(b-a for a, b in view["cuts"])


def published(book, key, target, job, revision, view):
    """Only after a completed Studio queue job, cover, stream and picture checks."""
    value, _ = _file(target, key, lambda: False)
    try:
        previous, _ = _verified(book, key, lambda: False)
        reasons = changes(previous["view"], view)
    except Exception:
        reasons = [Reason("全量待检", 0, _duration(view), value)]
    item = dict(schema=1, key=key, owner=book._review_owner, job=job, revision=revision,
                path=str(target), sha256=value, view=view,
                playback=[asdict(r) for r in reasons])
    return dict(item, checksum=digest(item))


def freeze_review(book, key, job):
    """Bind to the immutable queue bytes before dispatch. Never block a normal export on review."""
    try:
        view = capture(book, key)
        actual = "sha256:" + sha256(job._render_snapshot.encoded).hexdigest()
        if job.export_context.get("project_revision") == actual:
            job.export_context["output_review"] = digest([key, actual, view])
    except Exception:
        # An unsupported projection means the completed output needs full review.
        return


def delivery_proof(book, key, delivery, target):
    """A retry may finish an older frozen revision. Never label it as today's edit."""
    if delivery is None:
        return None
    job_id = book.receipt(key)["job_id"]
    try:
        row = delivery.queue.completed_output_snapshot(job_id)
        if row is None:
            return None
        snapshot, output, context = row
        view = capture(book, key)
        revision = "sha256:" + sha256(snapshot.encoded).hexdigest()
        if (Path(output) != target or context.get("project_path") != delivery.project_path
                or context.get("output_collection_id") != key
                or context.get("project_revision") != revision
                or context.get("output_review") != digest([key, revision, view])):
            return None
        return published(book, key, target, job_id, revision, view)
    except Exception:
        return None


def _version(book, key, mode):
    film = book._data["films"][key]
    proof = film.get("review")
    receipt = proof.get("checksum") if isinstance(proof, dict) else None
    return digest([book._review_owner, key, receipt, mode, book._graph if mode == "project" else None,
                   film["now"] if mode == "project" else None])


def plan(book, key, mode="project", cancelled=lambda: False):
    if mode not in ("project", "film"):
        raise ValueError("未知复查方式")
    if cancelled():
        raise InterruptedError()
    settings = book.settings(key)
    cuts = tuple((a, b) for a, b in ranges(settings))
    duration = length_ms(settings)
    version = _version(book, key, mode)
    try:
        if book.path.is_symlink() or book.path.read_bytes() != book._raw:
            raise ValueError("成片清单已在别处变更，请重新打开")
        item, stamp = _verified(book, key, cancelled)
        if mode == "project":
            now = capture(book, key, cancelled)
            rows = changes(item["view"], now, cancelled)
            note = "当前工程对照上次输出。片别勘误和导出设置请在成片回读核对。"
            if book._retained_corrections.intersection(settings["corrections"]):
                note += "已删字幕的勘误仍在清单，本版不会应用。"
        else:
            cuts = tuple(tuple(r) for r in item["view"]["cuts"])
            duration = _duration(item["view"])
            rows = [Reason(**row) for row in item["playback"]]
            note = "上次通过验片的实际文件，显示该次交付的改动。之后的编辑尚未导入。"
        if cancelled():
            raise InterruptedError()
        result = windows(rows, duration, (mode, item["checksum"]))
        marks = book._data["films"][key].get("review_marks", {}).get(mode, [])
        confirmed = frozenset(w.token for w in result if w.token in marks)
        return ReviewPlan(key, mode, duration, cuts, result, confirmed, True, note, version,
                          item["path"], stamp)
    except InterruptedError:
        raise
    except Exception as exc:
        # Missing old receipts, an incompatible worker, unreadable files and bad
        # projections all have the same safe scope. Never turn them into zero.
        message = str(exc) if isinstance(exc, ValueError) else "输出快照或版本差异无法核对"
        full = windows([Reason("全量待检", 0, duration, version)], duration, version)
        return ReviewPlan(key, mode, duration, cuts, full, frozenset(), False,
                          "全量待检 · " + message, version)


def require_current(book, result):
    if not result.trusted or result.version != _version(book, result.key, result.mode):
        raise ValueError("复查基准已变更，请重新核对")
    path = Path(result.path)
    if path.resolve() != path or _stamp(path.stat()) != result.file_stamp:
        raise ValueError("成片已变更，请重新核对")


def mark(book, result, token, checked):
    from copy import deepcopy
    require_current(book, result)
    valid = {w.token for w in result.windows}
    if token not in valid or result.key != book.active or book._batch_owner is not None:
        raise ValueError("请先选择当前成片的复查项目")
    data = deepcopy(book._data)
    marks = data["films"][result.key].setdefault("review_marks", {})
    current = valid.intersection(marks.get(result.mode, []))
    if checked:
        current.add(token)
    else:
        current.discard(token)
    marks[result.mode] = sorted(current)
    book._commit(data)
    return frozenset(current)
