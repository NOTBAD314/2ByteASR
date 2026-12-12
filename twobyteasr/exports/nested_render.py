"""Draw a nested sequence into one video (2026-12-09).

The frames come from the film's own painter (``effect_frames.keyed_frames``) on a transparent canvas,
so a nest looks like its layers did on the main timeline; only an adjustment layer inside it now stops
at the nest. The file is named after a digest of everything that goes into the picture: an unchanged
nest is never drawn twice, and undo finds its old file again. A drawing in which a puppet's painter left
some frame undrawn (still starting, failed, too slow) is named ``<digest>-fallback-<random>`` instead,
so the next drawing of that nest does not find it (M1.2, 2026-12-10).

What the file holds depends on the picture (2026-12-09, user: drawing a nest was very slow and the
files very large — a lossless 1080p nest of camera footage was about 90 MB for every second):

* every frame covers the whole canvas (a nest with a full-frame video in it): H.264 at a quality where
  the difference cannot be seen, tagged BT.709 like camera footage. About a sixth of the size or less.
* anything shows through somewhere: FFV1 with an alpha plane, lossless, as before. Such nests are
  mostly empty canvas, which FFV1 stores in almost nothing.

Which one is not known until the frames are drawn, so drawing starts as H.264 and starts over as FFV1
at the first frame that is not opaque (usually the very first). Painting stays on the calling thread;
encoding runs beside it on a thread of its own.

Beside each picture, ``<digest>.json`` lists the files it was drawn from; its modification time is when
the picture was last used (2026-12-09). A missing picture is drawn again from the nest's record
(``studio.nested_sequence_ui.NestedPictures``), so ``prune`` may delete pictures nothing uses any more,
but never one whose footage is gone: then it is the only copy of that picture.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import queue
import threading
import time
import uuid
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

FORMAT = 2        # 2: opaque nests are H.264; a picture is never reused across formats
OPAQUE = dict(preset="ultrafast", crf="13", **{"x264-params": "colorprim=bt709:transfer=bt709:colormatrix=bt709"})
LOSSLESS = dict(level="3", slices="12", slicecrc="0")     # slices: decoded in parallel


def renders_root():
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / "nested-renders"


def nest_graph(project, record):
    """The export graph of a nest: its tracks on the project's canvas, no audio, no backdrop."""
    from ..playback.playback_plan import project_fps
    from .video_export import export_tracks
    tracks = copy.deepcopy(record["video_tracks"])
    used = {clip["asset_id"] for track in tracks for clip in track["clips"]}
    pool = [asset for asset in project.media_pool if asset.asset_id in used]
    reference = next((asset for asset in project.media_pool if asset.canonical_source == project.media.path), None)
    metadata = (reference.video_metadata or {}) if reference else {}
    for index, track in enumerate(tracks):
        track["z_index"] = index
    return dict(media_pool=[asdict(asset) for asset in pool], audio_mix=[], audio_tracks=[],
                clip_transitions=copy.deepcopy(record.get("clip_transitions") or []),
                video_tracks=export_tracks(tracks, pool),
                width=int(project.media.width or metadata.get("width") or 1920),
                height=int(project.media.height or metadata.get("height") or 1080),
                fps=project_fps(project) or 30, duration_ms=int(record["duration_ms"]), transparent=True)


def _digest(graph):
    from ..playback import puppet_layer
    identity = {key: value for key, value in graph.items() if key != "media_pool"}
    identity["media"] = sorted((asset["asset_id"], asset["canonical_source"], asset.get("fingerprint", ""))
                               for asset in graph["media_pool"])
    identity["format"] = FORMAT
    from ..timeline.layer3d import enabled as spatial
    from ..playback.color_grading_engine import has_color
    if any(spatial(c.get("effects")) or has_color(c.get("effects") or {})
           for track in graph["video_tracks"] for c in track.get("clips", ())):
        identity["drawing_quality"] = 1  # older files could contain an unreported flat or failed colour pass
    if puppet_layer.graph_has_puppet(graph):        # the installed core pack draws the picture too
        from ..puppet import picture
        identity["puppet"] = picture.renderer_identity()
    from ..playback import content_layer
    if content_layer.graph_has_content(graph):      # the kernel that draws shape layers
        identity["contentLayer"] = content_layer.identity()
        identity["drawing_quality"] = 1
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _frames(graph, count, cancelled, missed=None):
    """Call ``missed()`` once for each picture drawn with a fallback."""
    from ..timeline.studio_transitions import transition_windows
    from .effect_frames import keyed_frames
    windows = transition_windows(graph, "video")
    assets = {asset["asset_id"]: asset for asset in graph["media_pool"]}
    clips = []
    for track in sorted(graph["video_tracks"], key=lambda item: (item.get("z_index", 0), item["id"])):
        if not track.get("enabled", True):
            continue
        for clip in track["clips"]:
            span = windows.get((track["id"], clip["id"]), windows.get(clip["id"], {}))
            clips.append(dict(clip, track_id=track["id"], **{key: value for key, value in span.items() if key != "id"}))
    plan = dict(width=graph["width"], height=graph["height"], fps=Fraction(str(graph["fps"])), start=0, clips=clips,
                assets=assets, indexes={}, transparent=True)
    if missed is not None:
        plan["picture_fallback"] = missed
    for picture, _guard in keyed_frames(plan, graph, False, cancelled, range(count)):
        yield picture


def picture_path(graph):
    """Where the picture of this graph is (or will be) on this computer."""
    return renders_root() / (_digest(graph) + ".mkv")


def render_record(project, record, *, cancelled=None, progress=None):
    """Draw the nest (or find it already drawn); returns {'path', 'digest', 'width', 'height', 'fps'}."""
    return render_graph(nest_graph(project, record), cancelled=cancelled, progress=progress)


def render_graph(graph, *, cancelled=None, progress=None):
    """The heavy half of ``render_record``. It reads no project, so it can run on a worker thread."""
    digest = _digest(graph)
    folder = renders_root()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (digest + ".mkv")
    fps = Fraction(str(graph["fps"])).limit_denominator(1001)
    result = dict(path=str(path), digest=digest, width=graph["width"], height=graph["height"], fps=float(fps))
    with _LOCK:
        _SESSION.add(digest)
    if path.is_file():
        _write_note(path, graph)
        return result
    count = max(1, math.ceil(graph["duration_ms"] * fps / 1000))
    temporary = folder / (uuid.uuid4().hex + ".tmp")
    # H.264 4:2:0 needs even sides; an odd canvas stays lossless.
    kinds = (["opaque"] if graph["width"] % 2 == 0 and graph["height"] % 2 == 0 else []) + ["alpha"]
    missed = threading.Event()               # one fallback is enough to disqualify this entire file
    try:
        for kind in kinds:
            try:
                missed.clear()
                _write(temporary, graph, fps, count, kind, cancelled, progress, missed=missed.set)
                break
            except _ShowsThrough:
                continue
        if missed.is_set():
            # Never under the nest's own name: that would be found again once the painter draws.
            digest = f"{digest}-fallback-{uuid.uuid4().hex[:12]}"
            path = folder / (digest + ".mkv")
            result.update(path=str(path), digest=digest)
            with _LOCK:
                _SESSION.add(digest)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    _write_note(path, graph)
    return result


class _ShowsThrough(Exception):
    """A frame of a nest being written as opaque video is not opaque."""


def _write(target, graph, fps, count, kind, cancelled, progress, missed=None):
    """Paint here, encode on a thread: ``kind`` 'opaque' is H.264 (raises ``_ShowsThrough`` at the first
    frame with any transparency), 'alpha' is FFV1 with straight alpha. ``missed``: see ``_frames``."""
    import av
    import numpy as np
    from PySide6.QtGui import QImage
    from av.video.reformatter import ColorRange, Colorspace
    opaque = kind == "opaque"
    waiting = queue.Queue(maxsize=6)        # painted frames the encoder has not taken yet (8 MB each at 1080p)
    failure = []
    stop = threading.Event()

    def encode():
        try:
            with av.open(str(target), mode="w", format="matroska") as container:
                stream = container.add_stream("libx264" if opaque else "ffv1", rate=fps)
                stream.width, stream.height = graph["width"], graph["height"]
                stream.pix_fmt = "yuv420p" if opaque else "bgra"
                stream.options = dict(OPAQUE if opaque else LOSSLESS)
                while True:
                    frame = waiting.get()
                    if frame is None or stop.is_set():
                        break
                    if opaque:
                        frame = frame.reformat(format="yuv420p", dst_colorspace=Colorspace.ITU709,
                                               dst_color_range=ColorRange.MPEG)
                    for packet in stream.encode(frame):
                        container.mux(packet)
                if not stop.is_set():
                    for packet in stream.encode():
                        container.mux(packet)
        except BaseException as error:  # noqa: BLE001 - handed to the painting thread
            failure.append(error)
            stop.set()

    def hand(frame):
        while not stop.is_set():
            try:
                waiting.put(frame, timeout=.1)
                return
            except queue.Full:
                continue

    worker = threading.Thread(target=encode, name="nest-encode", daemon=True)
    worker.start()
    try:
        for index, picture in enumerate(_frames(graph, count, cancelled, missed)):
            image = picture.convertToFormat(QImage.Format.Format_ARGB32)    # straight alpha, B G R A in memory
            pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            pixels = pixels[:, :image.width() * 4].reshape(image.height(), image.width(), 4)
            if opaque and int(pixels[:, :, 3].min()) < 255:
                raise _ShowsThrough
            frame = av.VideoFrame.from_ndarray(pixels, format="bgra")       # a copy: the painter reuses its canvas
            frame.pts = index
            hand(frame)
            if failure:
                raise failure[0]
            if progress is not None:
                progress(index + 1, count)
        hand(None)
        worker.join()
        if failure:
            raise failure[0]
    finally:
        stop.set()
        while worker.is_alive():            # let a blocked encoder see the stop
            try:
                waiting.get_nowait()
            except queue.Empty:
                pass
            try:
                waiting.put_nowait(None)
            except queue.Full:
                pass
            worker.join(.05)


# ---------------------------------------------------------------- what a picture was drawn from; cleaning up

_SESSION = set()          # digests drawn or shown since the app started: an undo step may still want them
_LOCK = threading.Lock()
DAY = 86400


def note_of(path):
    """``<digest>.json`` beside the picture: what it was drawn from. Its time says when it was last used."""
    return Path(path).with_suffix(".json")


def _write_note(path, graph):
    """Write the note, or only mark it used now. Never raises: the picture is what matters."""
    note = note_of(path)
    try:
        if note.is_file():
            os.utime(note, None)
            return
        payload = dict(format=FORMAT, sources=sorted({asset["canonical_source"] for asset in graph["media_pool"]}))
        temporary = note.with_name(uuid.uuid4().hex + ".part")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, note)
    except OSError:
        pass


def mark_used(paths):
    """Pictures an opened project shows: kept this session, and their notes say they were used today."""
    folder = renders_root()
    for path in map(Path, paths):
        if path.parent != folder:
            continue
        with _LOCK:
            _SESSION.add(path.stem)
        try:
            os.utime(note_of(path), None)
        except OSError:
            pass


def forget_session():
    with _LOCK:
        _SESSION.clear()


def _redrawable(source, folder, seen):
    """Everything this was drawn from is still on disk (a nest inside: its own sources, recursively)."""
    path = Path(source)
    if path.parent != folder:
        return path.is_file()
    if path.is_file():
        return True
    if path in seen:
        return False
    seen.add(path)
    try:
        sources = json.loads(note_of(path).read_text("utf-8"))["sources"]
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return all(_redrawable(item, folder, seen) for item in sources)


def prune(keep, *, days, now=None, cancelled=None):
    """Delete the pictures nothing uses. Kept: those in ``keep`` (open projects and their undo steps) or
    drawn or shown this session; those used in the last ``days``; those without a note (what they were
    drawn from is unknown); and the only copies, whose footage is gone. Unfinished drawings older than a
    day go too. Returns {'deleted': [paths], 'bytes': n, 'kept_only_copy': n, 'kept_unknown': n}.
    """
    folder = renders_root()
    now = time.time() if now is None else now
    with _LOCK:
        keep = {Path(str(item)).stem for item in keep} | _SESSION
    report = dict(deleted=[], bytes=0, kept_only_copy=0, kept_unknown=0)
    if not folder.is_dir():
        return report
    for path in sorted(folder.iterdir()):
        if cancelled is not None and cancelled():
            break
        try:
            if path.suffix in (".tmp", ".part"):          # a drawing that never finished (crash, power cut)
                if now - path.stat().st_mtime > DAY:
                    path.unlink()
                continue
            if path.suffix != ".mkv" or path.stem in keep:
                continue
            note = note_of(path)
            used = max(path.stat().st_mtime, note.stat().st_mtime if note.is_file() else 0)
            if now - used < days * DAY:
                continue
            if not note.is_file():
                report["kept_unknown"] += 1
                continue
            sources = json.loads(note.read_text("utf-8"))["sources"]
            if not all(_redrawable(item, folder, {path}) for item in sources):
                report["kept_only_copy"] += 1
                continue
            size = path.stat().st_size
            path.unlink()                                 # open elsewhere (PermissionError): next time
            note.unlink(missing_ok=True)
            report["deleted"].append(str(path))
            report["bytes"] += size
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return report
