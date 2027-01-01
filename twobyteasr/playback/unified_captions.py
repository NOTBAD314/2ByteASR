"""A generation-bound static subtitle track, shared by both video painters.

The editor retains ownership while the new track is pending, an interaction
is active or the clip needs a different renderer. No GUI-thread FFmpeg work.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
import logging
from pathlib import Path
import threading
from tempfile import TemporaryDirectory

from . import unified_render


@dataclass(frozen=True, slots=True, eq=False)
class CaptionTrack:
    size: tuple
    rate: Fraction
    tiles: tuple
    key: tuple = ()

    def at(self, milliseconds):
        from ..exports.cut_frames import on_grid
        if milliseconds < 0:
            return ()
        instant = on_grid(Fraction(str(milliseconds))/1000, self.rate)
        index = int(instant*self.rate)
        tile = self.tiles[index] if 0 <= index < len(self.tiles) else None
        return (tile,) if tile is not None else ()

    def paint(self, image, milliseconds):
        """Keep captions visible if a previously selected device fails."""
        from PySide6.QtGui import QImage, QPainter
        for (x, y), tile in self.at(milliseconds):
            h, w = tile.shape[:2]
            part = QImage(tile.data, w, h, w*4, QImage.Format_RGBA8888_Premultiplied)
            with QPainter(image) as painter:
                painter.drawImage(x, y, part)


def load_track(ffmpeg, job, size, rate, count, cancelled=None, *, key=()):
    from ..exports.cut_frames import HALF
    from ..exports.unified_export import caption_tiles
    rate = Fraction(str(rate))
    frames = caption_tiles(ffmpeg, job, HALF, rate, count, size, cancelled)
    return CaptionTrack(tuple(size), rate, tuple(frames), key) if frames else None


def _key(page, scene):
    """Only a committed, plain native ASS on the project clock may change owners."""
    store = getattr(page, '_revision_store', None)
    if (not unified_render.enabled() or store is None or not getattr(page, 'project', None)
            or getattr(store, 'project', None) is not page.project or not page.project.cues
            or getattr(store, '_render_pending_revision', None) is not None
            or getattr(page, '_playback_mode', 'source') != 'source'
            or getattr(page, '_advanced_ass_hidden', None) or getattr(page, '_live_edit_text_overrides', None)
            or getattr(page, '_live_transform_overrides', None) or getattr(page, '_caption_transform_preview', None)
            or getattr(page, '_subtitle_transform_interactive', False) or getattr(page, '_style_scrub_frames', None)
            or any(not visible for visible in getattr(page, '_subtitle_track_visibility', {}).values())
            or getattr(getattr(page, 'timeline', None), 'hidden_speakers', None)
            or getattr(getattr(page, '_cue_timing_preview', None), 'active', False)
            or getattr(page, '_subtitle_visibility_ass_pending', None) is not None):
        return None
    revision = store.render
    if revision.project_id != page.project.project_id:
        return None
    return (id(page.project), revision.project_id, id(store), scene.raster_size().toTuple(),
            revision.visual_revision, revision.mapping_revision)


def static_revision(revision):
    """Check timeline cues including independent rows, translation companions
    and per-cue overrides, before the ASS compiler discards their provenance."""
    from ..caption_style.caption_keyframes import animated
    from ..caption_style.caption_parents import summary_refs
    from ..caption_style.onscreen_plate import has_plate
    from ..rendering.advanced_renderer import split_renderer_cues
    from ..rendering.caption_playback_cache import materialize_caption_project
    cues = revision.timeline_cues if revision.timeline_cues is not None else revision.cues
    if not cues:
        return None
    view = replace(revision, cues=cues)
    project = materialize_caption_project(view)
    if (split_renderer_cues(project)[1] or any(summary_refs(project, (cue.id for cue in project.cues)))
            or any(animated(cue) or has_plate(cue) for cue in project.cues)):
        return None
    return view


def from_revision(ffmpeg, revision, size, rate, count, stopped, *, key=()):
    """Render the immutable project-time view, never a player's source-time projection."""
    from ..exports.studio_render import RenderJob
    from ..exports.unified_export import timed_ass
    from ..rendering.ass_compiler import compile_ass_revision
    view = static_revision(revision)
    if stopped() or view is None:
        return None
    with TemporaryDirectory(prefix='wgpu-ass-') as folder:
        ass = Path(folder)/'project.ass'
        ass.write_text(compile_ass_revision(view), 'utf-8-sig')
        if timed_ass(ass) or stopped():
            return None
        job = RenderJob('', str(ass), '')
        result = load_track(ffmpeg, job, size, rate, count, stopped, key=key)
        return result if result and any(result.tiles) else None


def for_page(page, scene, plan, rows):
    """At most one cancellable raster worker per compositor; only the GUI adopts its result."""
    key = _key(page, scene)
    pending = getattr(scene, '_caption_pending', None)
    if pending is not None and pending[0] != key:
        pending[1].set()
        return None
    if (not key or not rows or not rows[0].get('render_fps') or not any(r.get('render_source') for r in rows)
            or scene._backdrop or scene._chapter_bar or any(row.get('render_edit') for row in rows)):
        return None
    if getattr(scene, '_caption_key', None) == key:
        return getattr(scene, '_prepared_captions', None)
    if pending is not None:
        return None
    from ..exports.cut_frames import frame_count
    rate = Fraction(str(rows[0]['render_fps']))
    count = frame_count(Fraction(plan.duration_ms, 1000), rate)
    stop = threading.Event()
    scene._caption_pending = (key, stop)
    done = scene._caption_tiles_ready.emit
    revision = page._revision_store.render

    def build():
        track = None
        try:
            from ..system.platform_media import ffmpeg_tool
            track = from_revision(ffmpeg_tool(), revision, key[3], rate, count, stop.is_set, key=key)
        except InterruptedError:
            pass
        except Exception as error:
            logging.getLogger(__name__).info('unified_wgpu native caption fallback: %s', error)
        finally:
            try:
                done((key, track))
            except RuntimeError:
                pass  # the owner was destroyed

    threading.Thread(target=build, name='wgpu-static-captions', daemon=True).start()
    return None


def accept(scene, result):
    key, track = result
    pending = getattr(scene, '_caption_pending', None)
    if not pending or key != pending[0]:
        return
    scene._caption_pending = None
    owner = scene.parentWidget()
    page = getattr(owner, '_studio_page', lambda: None)()
    if (pending[1].is_set() or page is None or getattr(page, '_close_requested', False)
            or _key(page, scene) != key):
        return
    scene._caption_key, scene._prepared_captions = key, track
    if track is not None and scene._paused and scene.isVisible():
        page._sync_video_compositor(scene._project_ms)


def owns(page, cues, milliseconds):
    """Never publish another copy over the static tiles in the video slot."""
    scene = getattr(page, 'video_compositor', None)
    track = getattr(scene, '_caption_track', None)
    if track is None or not scene.isVisible() or track.key != _key(page, scene):
        return False
    if bool(cues) != bool(track.at(milliseconds)):
        return False
    if scene._caption_posted is not track:
        return None  # The old slot continues to own the picture until submission.
    from ..rendering.visual_runtime import VisualOwner
    previous = getattr(page, '_caption_scene', None)
    if previous is not None and previous.active:
        previous.yield_to_video()
    canvas = getattr(page, 'advanced_cue_overlay', None)
    if canvas is not None and canvas.isVisible():
        canvas.hide()
    page.video.set_native_subtitle_visible(False)
    page._visual_ownership.commit(VisualOwner.COMPOSED if cues else VisualOwner.NONE,
                                  cue_id=cues[0].id if cues else '')
    page._sync_canvas_selection()
    return True
