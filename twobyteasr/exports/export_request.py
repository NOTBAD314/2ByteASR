"""One press of 导出: what the window reads at once, and the render job a worker makes of it.

2026-12-23: the window checked the layout of every caption, wrote the subtitle file, copied the
document and hashed it before its own export page could be drawn. It now reads the project once
(``render_snapshot``: the film's captions, clips and styles) and the export's thread does the rest,
step by step (``export_steps``), and can be cancelled between them.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import hashlib
from pathlib import Path
import time
from typing import Callable
import uuid

from .export_steps import enter_step


def submission_versions(project, start_ms, end_ms, check, known=None):
    """Pin external files before the request waits for an export worker.

    Studio does this on the background preflight snapshot. Direct requests
    can reuse versions already observed by the project's reader.
    """
    from ..media.media_availability import export_sources
    from .video_export import _canvas_background, _chapter_bar
    from .export_validation import capture_source_versions

    def lanes(tracks):
        return [dict(enabled=t.enabled, muted=t.muted, clips=[vars(c) for c in t.clips]) for t in tracks]

    graph = dict(media_pool=[vars(a) for a in project.media_pool],
                 video_tracks=lanes(project.video_tracks), audio_tracks=lanes(project.audio_tracks),
                 **_canvas_background(project), **_chapter_bar(project))
    paths = set(map(str, export_sources(graph, start_ms, end_ms)))
    seen = {p: v for p, v in (known or {}).items() if p in paths}
    missing = paths - seen.keys()
    if missing:
        # A direct, non-preflight request may run on the UI thread. If
        # only a full scan could bind these files, decline the later build.
        seen.update(capture_source_versions(missing, check, allow_scan=known is None)['files'])
    return seen


@dataclass
class ExportRequest:
    """Owned by the export's thread once it is made: nothing in it belongs to the window."""
    project: object                     # the render snapshot, on its own design canvas
    output: Path
    settings: object
    start: float | None
    duration: float | None
    effective: float
    delivery: str
    separate_audio: bool
    needs_encoding: bool
    parallel: int
    project_path: str
    encoder: str
    availability: dict = field(default_factory=dict)
    preview: Callable | None = None
    snapshot_seconds: float = 0.
    advanced: bool = False              # known after ``build``
    static_captions: bool = False
    composes: bool = False
    ffmpeg: str = ''

    def __post_init__(self):
        # Copy scalar versions now. The health map and its nested rows can
        # be replaced while a job waits. No volume access in pinned Studio.
        self.availability = {str(path): dict(row) for path, row in self.availability.items()}
        self._observed = {path: row["file_revision"] for path, row in self.availability.items()
                          if row.get("status") == "available" and row.get("file_revision")}
        bound = getattr(self.project, "_export_input_versions", None)
        if bound is not None:
            self._submitted = dict(bound)
        else:
            self._submitted = submission_versions(self.project, *self.range_ms, lambda: None, self._observed)

    @property
    def range_ms(self):
        start = round((self.start or 0) * 1000)
        return start, round(((self.start or 0) + self.effective) * 1000)

    def _refuse_early(self):
        captions = bool(self.project.cues)
        if self.delivery == 'lossless' and (captions or self.needs_encoding):
            raise ValueError('无损视频不能烧录字幕或指定编码参数。请关闭烧录并使用推荐参数，或选择完整重新编码。')
        if self.separate_audio and (captions or self.delivery == 'full' or self.needs_encoding):
            raise ValueError('保留独立音轨仅适用于不烧录、不转换画面的完整源片。')

    def build(self, *, cancelled=None):
        """The render job. Any thread; raises what the export page shows as the reason."""
        from ..media.media_availability import export_sources, require_available
        from ..projects.studio_project import detached_snapshot_payload, studio_data_root
        from ..timeline.studio_edit_sequence import sequence_of
        from ..timeline.studio_sequence_mapper import export_source_slices
        from .export_timeline import output_canvas, write_snapshot_ass
        from .studio_render import RenderJob
        from .studio_render_queue import RenderSnapshot
        from .timeline_media import export_range_graph
        from .video_export import capture_video_graph

        def go_on():
            if cancelled is not None and cancelled():
                raise InterruptedError('render cancelled while preparing')

        self._refuse_early()
        project, media = self.project, self.project.media
        enter_step('clips')
        graph = capture_video_graph(project)
        begin, end = self.range_ms
        from .audio_export import require_export_timing
        layers = graph['audio_mix'] if self.settings.audio_codec != 'none' else ()
        require_export_timing(project, layers, begin, end, video=True)
        health = self.availability
        sources = export_sources(graph, begin, end)
        require_available({path: health[path] for path in sources if path in health})
        from .export_validation import capture_source_versions
        versions = capture_source_versions(sources, go_on)
        if versions["files"] != self._submitted or any(
                self._observed.get(path, version) != version for path, version in versions["files"].items()):
            from .parallel_video_export import SourceChanged
            raise SourceChanged("素材与送出时的快照不一致，请核对素材后重新导出。")
        slices = ()
        sequence = sequence_of(project)
        if not sequence.is_linear_source():
            slices = tuple(export_source_slices(sequence, None if self.start is None else begin,
                                                None if self.duration is None else round(float(self.effective) * 1000)))
        settings = replace(self.settings)
        ranged = export_range_graph(graph, self.start, self.effective)
        if not (settings.width or settings.height) and 0 < media.width < media.height:
            from ..playback.video_effects_engine import portrait_output_settings
            settings = portrait_output_settings(settings, ranged)
        go_on()
        output_canvas(project, settings.width or media.width, settings.height or media.height)
        folder = studio_data_root() / 'cache/export-completion'
        folder.mkdir(parents=True, exist_ok=True)
        subtitles = folder / (uuid.uuid4().hex + '.ass')
        warm = None
        try:
            if (self.ffmpeg and self.effective >= 600 and project.cues and ranged
                    and settings.encoder in ('h264_nvenc', 'hevc_nvenc')):
                from .export_source_warmup import start_warmup
                warm = start_warmup(ranged, self.ffmpeg, cancelled)
            write_snapshot_ass(project, subtitles, fps=settings.fps or None, skip_empty=True, require_layout_fit=True,
                               start_ms=begin, cancelled=cancelled)
            go_on()
            enter_step('snapshot')
            data = detached_snapshot_payload(project)       # one plain copy; the renderer may change its own
            frozen = RenderSnapshot(data)
            job = RenderJob(
                media.path, str(subtitles) if project.cues else '', str(self.output), settings,
                start_seconds=self.start, duration_seconds=self.effective, edit_segments=slices,
                video_graph=capture_video_graph(project), export_project_data=data,
                export_context=dict(
                    job_id=uuid.uuid4().hex, project_revision='sha256:' + hashlib.sha256(frozen.encoded).hexdigest(),
                    source_versions=versions,
                    preserve_audio_streams=self.separate_audio, snapshot_seconds=self.snapshot_seconds,
                    delivery_mode=self.delivery, force_video_encode=self.needs_encoding,
                    parallel_segments=self.parallel, caption_canvas=getattr(project, '_output_canvas', {}),
                    project_path=self.project_path, requested_encoder=self.encoder, requested_settings=asdict(settings)),
                completion_preview_path=str(folder / (uuid.uuid4().hex + '.jpg')), preview_callback=self.preview)
            job._render_snapshot = frozen
            go_on()
            enter_step('plan')
            self._choose_route(job, ranged)
            if warm is not None:
                job.export_context['source_warmup'] = warm.finish()
                go_on()
            return job
        except BaseException:
            subtitles.unlink(missing_ok=True)
            raise
        finally:
            if warm is not None:
                warm.close()

    def _choose_route(self, job, ranged):
        from ..rendering.advanced_renderer import project_requires_advanced
        from .export_filtergraph import simple_video_clips
        from .export_media import identity_video_graph
        from .static_caption_export import static_graph_project
        begin, end = self.range_ms
        self.advanced = project_requires_advanced(self.project, start_ms=begin, end_ms=end)
        self.static_captions = bool(self.advanced and static_graph_project(self.project, start_ms=begin, end_ms=end))
        self.composes = bool(ranged and simple_video_clips(ranged) is None
                             and not identity_video_graph(ranged, job.media_path))
