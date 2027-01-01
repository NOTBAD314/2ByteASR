"""Lazy entry point for the opt-in project-time player.

Only the canvas factory opens the extension. No background job, global media
session, project migration or fallback command is installed at import time.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import logging
import os
import sys
from functools import lru_cache
from pathlib import Path

SWITCH = "TWOBYTEASR_NATIVE_PLAYBACK"


@lru_cache(maxsize=1)
def extension():
    """Load only our local build. Do not search the current directory or PATH."""
    name = "tb_playback"
    if sys.platform != "win32":
        raise ImportError("Windows playback is not available on this platform")
    root = Path(__file__).resolve().parents[2] / "native" / name
    bundle = getattr(sys, "_MEIPASS", None)
    # Python's extension loader also accepts the Cargo-built DLL by explicit path.
    locations = (
        [Path(bundle) / "native" / f"{name}.pyd"]
        if bundle
        else [root / "target" / "release" / f"{name}{suffix}" for suffix in (".dll", ".pyd")]
    )
    for path in locations:
        if not path.is_file():
            continue
        loader = importlib.machinery.ExtensionFileLoader(name, str(path))
        spec = importlib.util.spec_from_file_location(name, path, loader=loader)
        if spec is None:
            continue
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        if getattr(module, "API_VERSION", None) != 1:
            raise ImportError("tb_playback ABI mismatch")
        return module
    raise ImportError("Build native/tb_playback with cargo build --release --features python")


def create_engine(*, ffmpeg=None):
    if ffmpeg is None:
        from .audio_engine import studio_ffmpeg_path

        ffmpeg = studio_ffmpeg_path()
        checkout = Path(__file__).resolve().parents[2]
        if (
            not getattr(sys, "frozen", False)
            and checkout.parent.name == "tmp"
            and (checkout / ".git").is_file()
            and (checkout.parents[1] / "sources" / "CURRENT.json").is_file()
        ):
            bundled = checkout.parents[1] / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
            if bundled.is_file():
                ffmpeg = bundled
    from . import native_media_runtime
    if native_media_runtime.enabled():
        return native_media_runtime.Playback(os.fspath(ffmpeg))
    return extension().PlaybackEngine(os.fspath(ffmpeg))


class InProcessCaptions:
    """Select the scene's existing in-process renderer while native canvases live.

    Studio's caption worker switch is process-wide. Canvas lifetimes can
    overlap when a new project opens before the old window is retired.
    """

    key = "TWOBYTEASR_CAPTION_PROCESS"
    users = 0
    previous = None

    def __init__(self):
        self.closed = False
        if not InProcessCaptions.users:
            InProcessCaptions.previous = os.environ.get(self.key)
            os.environ[self.key] = "0"
        InProcessCaptions.users += 1

    def release(self, *_):
        if self.closed:
            return
        self.closed = True
        InProcessCaptions.users -= 1
        if not InProcessCaptions.users and os.environ.get(self.key) == "0":
            if self.previous is None:
                os.environ.pop(self.key, None)
            else:
                os.environ[self.key] = self.previous


def canvas_type(original):
    from . import native_media_runtime
    runtime = native_media_runtime.enabled()
    if not runtime and os.environ.get(SWITCH) != "1":
        return original
    try:
        native_media_runtime.extension() if runtime else extension()
    except (ImportError, OSError) as exc:
        logging.getLogger(__name__).warning("Native preview unavailable, retaining mpv: %s", exc)
        return original
    from .native_canvas import NativeCanvasMixin

    class NativeCanvas(NativeCanvasMixin, original):
        """Studio's existing Qt surface and signals, backed by one Rust session."""

        def __new__(cls, parent=None, *, studio_owner=None):
            if studio_owner is None and parent is not None:
                return original(parent)
            return super().__new__(cls)

    return NativeCanvas
