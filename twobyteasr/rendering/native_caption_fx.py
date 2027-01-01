"""Opt-in adapters from Studio's live and export contracts to tb_caption_fx.

The application keeps ownership of publication, cancellation and project data.
A missing extension, an unsupported scene or a failed device returns ownership
to the existing renderer. Nothing in this module starts a renderer on import.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import import_module
from importlib.machinery import ExtensionFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile
import threading
import time

from .caption_fx_compiler import (
    CaptionFxSceneIR, compile_caption_fx_project, compile_caption_fx_scene,
    supports_native_caption_fx,
)


_FLAG = "TWOBYTEASR_NATIVE_CAPTION_FX"
_ROOT = Path(__file__).resolve().parents[2]
_LOG = logging.getLogger(__name__)
_BUSY = threading.local()


def enabled():
    return os.environ.get(_FLAG) == "1"


class NativeCaptionFxUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _extension():
    name = "tb_caption_fx"
    file = "tb_caption_fx.dll" if os.name == "nt" else (
        "libtb_caption_fx.dylib" if sys.platform == "darwin" else "libtb_caption_fx.so")
    library = _ROOT/"native"/name/"target"/"release"/file
    if not getattr(sys, "frozen", False) and library.is_file():
        loader = ExtensionFileLoader(name, str(library))
        module = module_from_spec(spec_from_loader(name, loader))
        loader.exec_module(module)
    else:
        module = import_module(name)
    if (getattr(module, "SCENE_VERSION", None) != 1
            or not hasattr(getattr(module, "Renderer", None), "preview_region")):
        raise NativeCaptionFxUnavailable("tb_caption_fx 场景版本不匹配")
    return module


def font_sources(extra=()):
    """The host supplies trusted files/directories. An IR cannot open a path."""
    from ..runtime_paths import detect_install_root
    paths = [Path(p) for p in extra]
    shipped = Path(detect_install_root())/"assets"/"fonts"
    paths.append(shipped if shipped.is_dir() else _ROOT/"assets"/"fonts")
    if os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows"))/"Fonts"
        paths.extend(fonts/name for name in (
            "seguiemj.ttf", "msyh.ttc", "msyhbd.ttc", "msjh.ttc", "msjhbd.ttc", "simsunb.ttf",
            "YuGothM.ttc", "malgun.ttf", "arial.ttf", "arialbd.ttf", "segoeui.ttf", "segoeuib.ttf"))
    return list(dict.fromkeys(str(p.resolve()) for p in paths if p.exists()))


def _check(scene):
    if not enabled():
        raise NativeCaptionFxUnavailable("原生动效字幕未启用")
    supported, reason = supports_native_caption_fx(scene)
    if not supported:
        raise NativeCaptionFxUnavailable(reason)


def _encoded(scene):
    # The caller checks finite numbers and supported channels first. Rust
    # validates the actual serialized value again at the extension boundary.
    try:
        import orjson
        return orjson.dumps(scene._wire()).decode("utf8")
    except (ImportError, TypeError):
        return scene.to_json()


def _cancelled(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("render cancelled")


def _time_us(milliseconds):
    return math.floor(float(milliseconds)*1000+.5)


class NativeCaptionFxRenderer:
    """A single-owner session. Seek and stream both use the original cue clock."""

    def __init__(self, scene: CaptionFxSceneIR, *, fonts=()):
        _check(scene)
        self.scene = scene
        try:
            self._engine = _extension().Renderer(_encoded(scene), font_sources(fonts))
        except (ImportError, ValueError, OSError, RuntimeError) as exc:
            raise NativeCaptionFxUnavailable(str(exc)) from exc

    def set_scene(self, scene):
        _check(scene)
        self._engine.set_scene(_encoded(scene))
        self.scene = scene

    @property
    def adapter(self):
        return self._engine.adapter

    @property
    def glyph_uploads(self):
        return self._engine.uploads

    def preview_us(self, time_us: int, *, format="rgba") -> bytes:
        return self._engine.preview(time_us, format)

    def preview_ms(self, milliseconds: float, *, format="rgba") -> bytes:
        return self.preview_us(_time_us(milliseconds), format=format)

    def preview_frame(self, frame: int, *, format="rgba") -> bytes:
        return self.preview_us(self.scene.frame_time_us(frame), format=format)

    def preview_into(self, target, time_us):
        """Write a whole straight RGBA frame into caller-owned reusable storage."""
        import numpy as np
        width, height = self.scene.width, self.scene.height
        buf = memoryview(target)
        if (not buf.c_contiguous or buf.readonly or buf.itemsize != 1 or buf.format not in ("B", "b", "c")
                or buf.nbytes != width*height*4):
            raise ValueError("需要整张画幅的可写连续 RGBA 缓冲区")
        (x, y, w, h), data = self._engine.preview_region(time_us)
        pixels = np.frombuffer(buf, np.uint8).reshape(height, width, 4)
        pixels.fill(0)
        if w:
            pixels[y:y+h, x:x+w] = np.frombuffer(data, np.uint8).reshape(h, w, 4)

    def frames(self, first=0, count=None, *, format="rgba", cancelled=None):
        """Submit two in advance, always return full, tightly packed frames in order."""
        if self._engine.queued:
            raise RuntimeError("请先结束上一个字幕帧流")
        if count is None:
            count = max(0, _first_frame(self.scene, self.scene.duration_us)-first)
        if first < 0 or count < 0:
            raise ValueError("帧范围不能为负")
        try:
            for n in range(first, first+count):
                _cancelled(cancelled)
                self._engine.submit(self.scene.frame_time_us(n), format)
                if self._engine.queued == 2:
                    yield self._engine.receive()
            while self._engine.queued:
                _cancelled(cancelled)
                yield self._engine.receive()
        finally:
            # Also retire the second mapping on early generator close.
            failed = sys.exc_info()[0] is not None
            while self._engine.queued:
                try:
                    self._engine.receive()
                except RuntimeError:
                    if not failed:
                        raise
                    break


def _first_frame(scene, us):
    """Lower bound of the *rounded* timestamp grid, including fractional fps."""
    den = 1_000_000*scene.fps_den
    return max(0, (us*scene.fps_num-scene.phase-scene.fps_num//2+den-1)//den)


def _image(data, width, height, dpr=1.):
    from PySide6.QtGui import QImage
    image = QImage(data, width, height, width*4, QImage.Format_RGBA8888).copy()
    image.setDevicePixelRatio(dpr)
    return image


def _png(raw, width, height):
    # Only the old HTML session API requires PNGs. Studio's raster API and
    # the export pipe consume RGBA directly.
    from io import BytesIO
    from PIL import Image
    stream = BytesIO()
    Image.frombuffer("RGBA", (width, height), raw, "raw", "RGBA", 0, 1).save(
        stream, "PNG", compress_level=1)
    return stream.getvalue()


class _Preview:
    """Bounded, worker-local compiled-scene cache, independent of the web cache."""
    def __init__(self):
        self.scenes = OrderedDict()
        self.renderer = self.current = None
        self.fault = ""
        self._surfaces = [None, None]
        self._slot = 0

    def place(self, block, width, height):
        """Reuse a cleared Qt surface. Returning an implicitly shared QImage
        preserves earlier frames if the consumer still holds a reference.
        """
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter
        (x, y, w, h), pixels = block
        slot = self._slot
        self._slot ^= 1
        frame = self._surfaces[slot]
        if frame is None or frame[0].width() != width or frame[0].height() != height:
            canvas = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
            if canvas.isNull():
                raise RuntimeError("无法分配字幕画布")
            canvas.fill(0)
            old = None
        else:
            canvas, old = frame
        painter = QPainter(canvas)
        try:
            painter.setCompositionMode(QPainter.CompositionMode_Source)
            if old and old != (x, y, w, h):
                painter.fillRect(*old, Qt.transparent)
            if w:
                tile = QImage(pixels, w, h, w*4, QImage.Format_RGBA8888)
                painter.drawImage(x, y, tile.convertToFormat(QImage.Format_ARGB32_Premultiplied))
        finally:
            painter.end()
        self._surfaces[slot] = (canvas, (x, y, w, h) if w else None)
        frame = QImage(canvas)
        frame._caption_fx_region = (x, y, w, h)
        return frame

    def frame(self, key, build, ms, *, region=False):
        if self.fault:
            raise NativeCaptionFxUnavailable(self.fault)
        scene = self.scenes.get(key)
        if scene is None:
            scene = self.scenes[key] = build()
            if len(self.scenes) > 12:
                self.scenes.popitem(last=False)
        self.scenes.move_to_end(key)
        if scene.reason:
            raise NativeCaptionFxUnavailable(scene.reason)
        try:
            if self.renderer is None:
                self.renderer = NativeCaptionFxRenderer(scene)
            elif self.current != key:
                self.renderer.set_scene(scene)
            self.current = key
            if region:
                return self.renderer._engine.preview_region(_time_us(ms))
            return self.renderer.preview_ms(ms)
        except (ValueError, OSError, RuntimeError) as exc:
            self.renderer = self.current = None
            self.scenes[key] = replace(scene, cues=(), reason=str(exc))
            if isinstance(exc, NativeCaptionFxUnavailable) or "GPU" in str(exc) or "device" in str(exc):
                self.fault = str(exc)
            raise


def _preview():
    if not hasattr(_BUSY, "preview"):
        _BUSY.preview = _Preview()
    return _BUSY.preview


def try_live_snapshot(snapshot, *, width, height, device_pixel_ratio=1., word_time_ms=None,
                      diagnostics=None, premultiply=False):
    """Return None so the existing LIVE raster can draw any unsupported layer."""
    if not enabled() or not snapshot:
        return None
    recipe = snapshot.style_recipe or {}
    if recipe.get("engine") != "remotion":
        # Snapshot layout contains measured fields such as fitLocked. Routing
        # that enriched recipe again would promote ordinary ASS captions.
        fill = snapshot.fill if isinstance(snapshot.fill, dict) else {}
        if not (recipe.get("webTheme") or recipe.get("visualGraph")
                or fill.get("type", "solid") != "solid" or len(snapshot.strokes) > 1
                or (snapshot.glow or {}).get("enabled") or continuous_effect(snapshot)):
            return None
    dpr = max(.5, float(device_pixel_ratio))
    w, h = max(1, round(width*dpr)), max(1, round(height*dpr))
    ms = word_time_ms
    if ms is None:
        # A style swatch with no playhead asks for the reading pose.
        ms = min(900., (snapshot.end_ms-snapshot.start_ms)*.5)
    try:
        key = (snapshot.stable_hash(), w, h)
        data = _preview().frame(key, lambda: compile_caption_fx_scene(snapshot, width=w, height=h), ms)
        image = _image(data, w, h, dpr)
        if diagnostics is not None:
            diagnostics.update(renderer="native-caption-fx", adapter=_preview().renderer.adapter,
                               time_us=_time_us(ms))
        if premultiply:
            image = image.convertToFormat(image.Format_ARGB32_Premultiplied)
        return image
    except (ValueError, RuntimeError, OSError, ImportError) as exc:
        if diagnostics is not None:
            diagnostics["caption_fx_fallback"] = str(exc)
        return None


@dataclass(frozen=True)
class NativeWebDocument:
    """A delayed HTML fallback. Only a validated MotionSpec can construct it."""
    serialized: str


@lru_cache(maxsize=16)
def native_web_document(serialized):
    # No HTML generation (and hence no Node/GSAP file reads) on a native hit.
    theme = json.loads(serialized)
    if theme.get("motionSpec") and supports_native_caption_fx(theme, text="字幕"):
        return NativeWebDocument(serialized)
    return None


class NativeWebPage:
    """Preserve the existing session's generations, seek and PNG publication API."""
    def __init__(self, document, width, height):
        self.document = document
        self.width, self.height = width, height
        self.content = None

    def _build(self):
        from ..caption_design.web_theme_marks import split_marked
        from .caption_fx_compiler import _theme_marks
        text, encoded = split_marked(self.content["text"])
        return compile_caption_fx_scene(
            dict(name="Web", webTheme=json.loads(self.document.serialized),
                 layout={"webPlacement": self.content["placement"]}),
            text=text, marks=list(_theme_marks(json.loads(encoded))) if encoded else [],
            width=self.width, height=self.height, duration_ms=self.content["duration_ms"])

    def request(self, message, still_current):
        kind = message["type"]
        if kind == "live_close":
            self.content = None
            return {}
        if kind == "live_text":
            self.content = dict(message)
            return {"metrics": {"renderer": "native-caption-fx"}}
        if not self.content or not enabled():
            raise NativeCaptionFxUnavailable("字幕内容未绑定或原生渲染已关闭")
        if kind == "live_latest":
            return {"seq": message.get("since_seq", 0), "unchanged": True}
        if kind == "live_selection_geometry":
            return {"geometry": {"subject_rect": [0, 0, self.width, self.height],
                                 "viewport": [self.width, self.height], "dpr": 1.}}
        if kind not in ("live_pause", "live_frame"):
            raise NativeCaptionFxUnavailable(f"网页会话需要 {kind}")
        if still_current and not still_current():
            return {}
        started = time.perf_counter()
        key = ("web", self.document.serialized, self.width, self.height, self.content["text"],
               self.content["duration_ms"], json.dumps(self.content["placement"], sort_keys=True))
        raw = _preview().frame(key, self._build, message["cue_ms"])
        png = _png(raw, self.width, self.height)
        if still_current and not still_current():
            return {}
        return {"native_png": png, "total_ms": (time.perf_counter()-started)*1000}

    def replay(self, session, reason):
        """Rebind the original text and original page before retrying a failed seek."""
        from .live_web_preview import _compiled_theme_page
        _LOG.info("原生字幕回退到网页会话 %s", reason)
        session.live_set(_compiled_theme_page(self.document.serialized), width=self.width, height=self.height)
        if self.content:
            session.live_text(**{k: v for k, v in self.content.items() if k != "type"})


def try_cached_preview(target, snapshot, ms, width, height, *, recipe=None, text="", fps=30,
                       duration=1.2, font=""):
    """Publish atomically under an opt-in identity, never a browser cache key."""
    from uuid import uuid4
    if recipe is not None:
        try:
            style = dict(recipe, typography=dict(recipe.get("typography", {}), fontFamily=font))
            raw = _preview().frame(("card", target.name), lambda: compile_caption_fx_scene(
                style, text=text, width=width, height=height, fps=fps, duration_ms=round(duration*1000)), ms)
            image = _image(raw, width, height)
        except (RuntimeError, ImportError, ValueError, OSError):
            return False
    else:
        span = snapshot.end_ms-snapshot.start_ms
        if ms < 0 or ms >= span:
            ms = min(max(0, ms), max(0, span-1000/max(1., snapshot.fps)))
        image = try_live_snapshot(snapshot, width=width, height=height, word_time_ms=ms)
    if image is None:
        return False
    path = target.with_name(f"{target.stem}.{uuid4().hex}.partial")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not image.save(str(path), "PNG"):
            return False
        os.replace(path, target)
        return True
    finally:
        path.unlink(missing_ok=True)


@dataclass(frozen=True)
class NativeOverlay:
    segments: list
    total_frames: int
    elapsed: float
    adapter: str
    frames: int
    started: float


def _windows(scene):
    spans = sorted((_first_frame(scene, c["start_us"]), _first_frame(scene, c["end_us"]))
                   for c in scene.cues)
    merged = []
    for start, stop in spans:
        if stop <= start:
            continue
        if merged and start <= merged[-1][1]+1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], stop-1))
        else:
            merged.append((start, stop-1))
    return merged


def _encode_interval(renderer, first, last, ffmpeg, target, cancelled, progress):
    """Use the existing lossless RGBA overlay contract. A watchdog also covers
    a blocked Windows pipe write, not just the final wait for FFmpeg.
    """
    from ..system.processes import popen_hidden_subprocess
    from contextlib import closing
    scene = renderer.scene
    count = last-first+1
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
               "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{scene.width}x{scene.height}",
               "-framerate", f"{scene.fps_num}/{scene.fps_den}", "-i", "pipe:0",
               "-frames:v", str(count), "-an", "-c:v", "qtrle", "-pix_fmt", "argb",
               "-threads", "2", "-video_track_timescale", "90000", str(target)]
    stopping = threading.Event()
    aborted = threading.Event()
    timed_out = threading.Event()
    last_write = time.monotonic()
    with TemporaryFile() as log:
        child = popen_hidden_subprocess(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=log, purpose="native caption FX transparent overlay")

        def watchdog():
            while not stopping.wait(.1):
                if cancelled and cancelled():
                    aborted.set()
                elif time.monotonic()-last_write > 60.:
                    timed_out.set()
                else:
                    continue
                if child.poll() is None:
                    child.kill()
                return

        guard = threading.Thread(target=watchdog, daemon=True, name="caption-fx-encoder")
        guard.start()
        try:
            try:
                with closing(renderer.frames(first, count, cancelled=cancelled)) as frames:
                    for i, data in enumerate(frames, 1):
                        _cancelled(cancelled)
                        if child.stdin.write(data) != len(data):
                            raise OSError("字幕透明帧写入不完整")
                        last_write = time.monotonic()
                        if progress and (i == count or i == 1 or i % 6 == 0):
                            progress(i)
                child.stdin.close()
                code = child.wait(timeout=65)
            except (OSError, subprocess.TimeoutExpired) as exc:
                if isinstance(exc, InterruptedError) or aborted.is_set():
                    raise InterruptedError("render cancelled") from exc
                if timed_out.is_set():
                    raise TimeoutError("透明字幕帧写入超时") from exc
                raise
            _cancelled(cancelled)
            if aborted.is_set():
                raise InterruptedError("render cancelled")
            if code or not target.is_file() or not target.stat().st_size:
                log.seek(0, os.SEEK_END)
                log.seek(max(0, log.tell()-800))
                raise RuntimeError("透明字幕编码失败 " + log.read().decode("utf8", "replace"))
        finally:
            stopping.set()
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            guard.join(timeout=2)
            try:
                child.stdin.close()
            except OSError:
                pass


def _preflight(renderer, cancelled, trace):
    """Match HTML's first/longest visible-pixel gate without hiding an empty
    layer behind an overlapping, healthy caption.
    """
    scene = renderer.scene
    captions = [c for c in scene.cues if c["kit"] and
                _first_frame(scene, c["end_us"]) > _first_frame(scene, c["start_us"])]
    if not captions:
        return
    from PIL import Image
    first, longest = captions[0], max(captions, key=lambda c: len(c["text"]))
    for c in ([first] if first is longest else [first, longest]):
        _cancelled(cancelled)
        renderer.set_scene(replace(scene, cues=(c,)))
        frame = max(_first_frame(scene, c["start_us"]),
                    (c["start_us"]+c["end_us"])*scene.fps_num//(2_000_000*scene.fps_den))
        raw = renderer.preview_frame(frame)
        bounds = Image.frombuffer("RGBA", (scene.width, scene.height), raw, "raw", "RGBA", 0, 1).getchannel("A").getbbox()
        if trace:
            trace("native_caption_fx_preflight", {"cue": c["id"], "frame": frame, "alpha_bbox": bounds})
        if bounds is None:
            raise NativeCaptionFxUnavailable(f"原生字幕 {c['id']} 在帧 {frame} 的预检完全透明")
    renderer.set_scene(scene)


def try_export_overlay(project, ffmpeg, job, folder, *, progress=None, trace=None, cancelled=None):
    """Return nothing until *all* windows succeed. No partial Remotion cache writes."""
    from ..exports.studio_render import STAGE_ADVANCED_RENDER, export_progress
    started = time.perf_counter()
    scene = None
    try:
        _cancelled(cancelled)
        start = float(job.start_seconds or 0.)
        duration = float(job.duration_seconds or project.media.duration_ms/1000.-start)
        width = int(job.settings.width or project.media.width or 1920)
        height = int(job.settings.height or project.media.height or 1080)
        fps = float(job.settings.fps or getattr(project.media, "fps", 0.) or 30.)
        scene = compile_caption_fx_project(project, width=width, height=height, fps=fps,
            start_ms=start*1000, duration_ms=duration*1000, advanced_only=True)
        _check(scene)
        spans = _windows(scene)
        if not spans:
            raise NativeCaptionFxUnavailable("导出窗口无可见高级字幕帧")
        renderer = NativeCaptionFxRenderer(scene)
        _preflight(renderer, cancelled, trace)
        total = sum(b-a+1 for a, b in spans)
        done = 0
        segments = []

        def tick(i):
            if progress:
                progress(export_progress(STAGE_ADVANCED_RENDER, percent=100*(done+i)/total,
                    message=f"原生动效字幕 {done+i}/{total}", indeterminate=False))

        for first, last in spans:
            _cancelled(cancelled)
            target = Path(folder)/f"overlay-native-{first}-{last}.mov"
            _encode_interval(renderer, first, last, ffmpeg, target, cancelled, tick)
            segments.append((first, last, target))
            done += last-first+1
        _cancelled(cancelled)
        overlay = NativeOverlay(segments, _first_frame(scene, scene.duration_us),
                                time.perf_counter()-started, renderer.adapter, done, started)
    except InterruptedError:
        raise
    except (ValueError, RuntimeError, OSError, ImportError, subprocess.SubprocessError) as exc:
        _cancelled(cancelled)
        if trace:
            trace("native_caption_fx_fallback", {"reason": str(exc)})
        _LOG.info("原生字幕导出回退 %s", exc)
        return None
    if trace:
        trace("native_caption_fx", {"frames": done, "adapter": renderer.adapter,
                                     "windows": spans, "seconds": overlay.elapsed})
    return overlay


def continuous_effect(snapshot):
    """Cover decoration-only animations that have no word or graph track."""
    recipe = snapshot.style_recipe
    effects = recipe.get("effects") or {}
    if (effects.get("atmosphere") or {}).get("mode", "off") != "off":
        return True
    items = list((recipe.get("background") or {}).get("marks") or [])
    items.extend(effects.get("decorations") or [])
    items.extend((recipe.get("visualGraph") or {}).get("decorationLayers") or [])
    return any(str((d.get("type") or d.get("primitive")) if isinstance(d, dict) else d).lower()
               in ("particles", "particle_lite", "scanline", "scanlines", "scan_sweep") for d in items)


# Preparation runs on the existing caption workers. Store only immutable
# products, never project or widget references. An exact snapshot identity is
# required even after a seek, drag or asynchronous revision change.
_PREPARED = OrderedDict()
_PREPARED_LOCK = threading.Lock()
_PREPARED_BYTES = 24 << 20
_DECLINED_VIEWPORTS = OrderedDict()


def prepare_playback_caption(snapshot, stamp):
    from .caption_fx_compiler import compile_caption_fx_snapshots
    import weakref
    if not enabled() or not stamp or not getattr(snapshot, "style_recipe", None):
        return False
    try:
        w, h = snapshot.resolution
        ir = compile_caption_fx_snapshots([snapshot], width=w, height=h)
        if ir.reason:
            return False
        _extension()
        # Bound the Python container overhead as well as the scalar values.
        cost = 8192 + sum(2048+len(unit["frames"])*800 for unit in ir.cues[0]["units"])
        if cost > _PREPARED_BYTES:
            return False
        ref = weakref.ref(snapshot)
    except (TypeError, ValueError, AttributeError, ArithmeticError, ImportError, OSError, RuntimeError):
        return False  # Preparation is optional. A regular draw can still fall back.
    with _PREPARED_LOCK:
        _PREPARED[stamp] = (ref, ir, cost)
        _PREPARED.move_to_end(stamp)
        while len(_PREPARED) > 96 or sum(v[2] for v in _PREPARED.values()) > _PREPARED_BYTES:
            _PREPARED.popitem(last=False)
    return True


def solo_scene_ready(project, cue):
    """A prepared, moving advanced cue can use the same owner as a bilingual set.

    This runs on the GUI tick. Do not compile a recipe, open a device or wait
    for an in-progress layout here. The prepared item is held by the worker.
    """
    project_id = getattr(project, "project_id", None)
    if not project_id:
        return False
    with _PREPARED_LOCK:
        ready = tuple(_PREPARED.items())
    for stamp, (ref, _, _) in reversed(ready):
        s = ref()
        if s is None or s.cue_id != cue.id or s.project_id != project_id:
            continue
        if (s.start_ms, s.end_ms) != (cue.start_ms, cue.end_ms):
            continue
        if (s.word_animation or s.style_recipe.get("webTheme") or continuous_effect(s)
                or s.motion_recipe.get("mode") == "explicit"):
            with _PREPARED_LOCK:
                return (stamp,) not in _DECLINED_VIEWPORTS
    return False


def native_viewport(items):
    """Only upgrade an already classified, wholly native foreground."""
    if not items or not enabled() or not all(
            getattr(p, "native_fx_ready", False) and p.route.engine == "remotion"
            and not p.preview_error and not p.interaction_transform and not p.follow
            for _, p in items):
        return False
    with _PREPARED_LOCK:
        return tuple(p.snapshot_hash for _, p in items) not in _DECLINED_VIEWPORTS


def cropped_alpha(image, region):
    """Find the exact coverage inside a conservative GPU transfer rectangle."""
    from .alpha_geometry import alpha_metrics
    x, y, w, h = region
    if not w or not h:
        return None, 0
    box, count = alpha_metrics(image.copy(x, y, w, h))
    return ((x+box[0], y+box[1], box[2], box[3]) if box else None), count


def _playback_scene(group, width, height):
    from ..caption_style.collision_layout import shifted_snapshot
    from .caption_fx_compiler import _placed
    with _PREPARED_LOCK:
        ready = [_PREPARED.get(p.snapshot_hash) for _, p, _ in group]
    snapshots = [shifted_snapshot(p.snapshot, dy) for _, p, dy in group]
    prior = [entry[1] if entry and not dy and entry[0]() is p.snapshot else None
             for entry, (_, p, dy) in zip(ready, group)]
    return _placed(snapshots, width, height, prior)


def try_scene_frame(items, layout, ms, width, height, measure):
    """One atomic texture even for multiple speakers and staggered bilingual captions.

    Do not borrow a previously displayed HTML frame on a seek. Gesture and
    parent transforms still belong to the old per-layer compositor.
    """
    if not items or any(getattr(getattr(p, "route", None), "engine", None) != "remotion"
                        or getattr(p, "follow", None) or getattr(p, "interaction_transform", None)
                        or getattr(p, "preview_error", "") for _, p in items):
        return None
    def draw(group):
        key = ("placed", width, height, tuple((p.snapshot_hash, dy) for _, p, dy in group))
        renderer = _preview()
        block = renderer.frame(key, lambda: _playback_scene(group, width, height), ms, region=True)
        return renderer.place(block, width, height)

    try:
        group = [(key, p, layout.offsets.get(p.snapshot.cue_id, 0.)) for key, p in items]
        image = draw(group)
        evidence = []
        for key, p, dy in group:
            s = p.snapshot
            row = dict(cue_id=key, status="rendered", snapshot_hash=p.snapshot_hash,
                       route="native-caption-fx", position=[s.position_x, s.position_y-dy],
                       base_position=[s.position_x, s.position_y], collision_offset_y=dy,
                       layout_warnings=list(layout.warnings), viewport=[width, height],
                       local_ms=float(ms-s.start_ms))
            if measure:
                from .alpha_geometry import alpha_metrics
                layer = image if len(group) == 1 else draw([(key, p, dy)])
                bounds, count = alpha_metrics(layer)
                row.update(alpha_nonzero=count, bounds=list(bounds) if bounds else None)
            evidence.append(row)
        return image, evidence
    except (ValueError, RuntimeError, ImportError, OSError) as exc:
        if width*height > 1_260_000:
            # Don't keep re-requesting a full canvas from the fallback path.
            # Different revisions and cue sets still get their own attempt.
            stamp = tuple(p.snapshot_hash for _, p in items)
            with _PREPARED_LOCK:
                _DECLINED_VIEWPORTS[stamp] = str(exc)[:300]
                _DECLINED_VIEWPORTS.move_to_end(stamp)
                while len(_DECLINED_VIEWPORTS) > 64:
                    _DECLINED_VIEWPORTS.popitem(last=False)
        return None
