"""Thin adapters to Studio's verified subtitle writers and movie renderer."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from .queue_store import read_json, save_json
from .report import reason


def render_preset(key):
    from ..exports.export_presets import PRODUCT_PRESETS, load_user_presets
    from ..exports.studio_render import CONTAINER_CODECS
    for group in (PRODUCT_PRESETS, None):
        for preset in group or load_user_presets():
            if preset.get("id") == key:
                if preset.get("container") not in CONTAINER_CODECS:
                    raise ValueError("此预设没有可用的视频容器")
                return preset
    raise ValueError(f"本机没有成片预设 {key}")


def _settings(preset, ffmpeg):
    from ..exports.studio_render import RenderSettings, select_encoder, SVT_AV1_SPEED_PRESETS
    values = {k: preset[k] for k in RenderSettings.__dataclass_fields__ if k in preset}
    settings = RenderSettings(**values)
    if "resolution" in preset:
        settings.width, settings.height = preset["resolution"]
        if settings.width < 0:
            settings.width = int(preset["custom_resolution_width"])
            settings.height = int(preset["custom_resolution_height"])
    if settings.fps < 0:
        settings.fps = float(preset["custom_fps"])
    if settings.audio_codec == "separate":
        raise ValueError("此预设需要另存独立音轨，请选用含混音的成片预设")
    if settings.container == "webm" and settings.audio_codec != "none":
        settings.audio_codec = "opus"
    encoder = settings.encoder = select_encoder(ffmpeg, settings)
    if encoder.startswith("lib") and settings.quality_mode == "cq":
        settings.quality_mode = "crf"
    if "preset_speed" in preset:
        speed = preset["preset_speed"]
        if speed == "turbo" and not encoder.endswith("_nvenc"):
            speed = "fast"
        if encoder.endswith("_nvenc"):
            speeds = dict(fastest="p1", turbo="p2", fast="p3", balanced="p4", quality="p6", best="p7")
        elif encoder.endswith("_amf"):
            speeds = dict(fastest="speed", fast="speed", balanced="balanced", quality="quality", best="quality")
        elif encoder == "libsvtav1":
            speeds = SVT_AV1_SPEED_PRESETS
        elif encoder == "libaom-av1":
            speeds = {}
        else:
            speeds = dict(fastest="ultrafast", fast="fast", balanced="medium", quality="slow", best="slower")
        settings.preset = speeds.get(speed, "")
    settings.validate()
    return settings


def _movie(project, item, preset_id, target, control, progress):
    from ..exports.export_timeline import write_export_ass
    from ..exports.studio_render import RenderJob, run_render_job, validate_export_config
    from ..exports.video_export import capture_video_graph
    from ..rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
    from ..system.platform_media import ffmpeg_tool
    from ..timeline.studio_edit_sequence import sequence_of, timeline_duration_ms
    from ..timeline.studio_sequence_mapper import export_source_slices

    ffmpeg = Path(ffmpeg_tool())
    settings = _settings(render_preset(preset_id), ffmpeg)
    control.raise_if_cancelled()
    duration = timeline_duration_ms(project)
    sequence = sequence_of(project)
    slices = () if sequence.is_linear_source() else tuple(export_source_slices(sequence, None, duration))
    advanced = project_requires_advanced(project, start_ms=0, end_ms=duration)
    backend = AdvancedRendererBackend() if advanced else None
    if backend:
        backend.require_available()

    def update(*values):
        for value in values:
            if isinstance(value, dict):
                for key in ("fallback", "recovery_reason", "notice"):
                    if value.get(key) and reason(value[key]) not in item.fallbacks:
                        item.fallbacks.append(reason(value[key]))
                if value.get("percent") is not None:
                    progress("压制成片", float(value["percent"]), 100)
            elif isinstance(value, (int, float)):
                progress("压制成片", value, 100)

    with TemporaryDirectory(dir=target.parent, prefix=".render-") as work:
        ass = Path(work) / "subtitles.ass"
        snapshot = write_export_ass(project, ass, fps=settings.fps or None)
        job = RenderJob(project.media.path, str(ass), str(target), settings, duration_seconds=duration / 1000,
                        edit_segments=slices, video_graph=capture_video_graph(project),
                        export_project_data=snapshot.to_dict(),
                        export_context={"project_path": item.outputs["project"], "parallel_segments": 1})
        validate_export_config(job)
        control.raise_if_cancelled()
        if backend:
            backend.render(snapshot, ffmpeg, job, progress=update, cancelled=control.is_set)
        else:
            run_render_job(ffmpeg, job, progress=update, cancelled=control.is_set)
        item.notes.append(f"压制预设 {preset_id}，编码器 {settings.encoder}")


def export(store, item, kind, stage, control, progress):
    from ..diagnostics.subtitle_export_work import SubtitleExportWork
    from ..exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from ..projects.studio_project import load_project
    project = load_project(item.outputs["project"])
    destination = Path(store.paths(item)[kind])
    if kind == "video":
        _movie(project, item, store.profile.render_preset, stage / destination.name, control, progress)
        return
    options = SubtitleExportOptions(formats=frozenset([kind]),
                                    jianying_mode="bilingual" if store.profile.translation != "off" else "speaker")
    with SubtitleExportWork(control).activate():
        artifact, = export_subtitle_artifacts(project, stage, item.stem, options)
    if kind == "jianying":
        # Studio records the target's absolute location. Only the final folder is portable.
        meta = artifact.path.with_name("draft_meta_info.json")
        content = read_json(artifact.path)
        details = read_json(meta)
        # Recover a missing member using its surviving, validated sibling's ID.
        existing = destination.with_name(meta.name)
        if destination.is_file():
            content["id"] = read_json(destination)["id"]
        elif existing.is_file():
            content["id"] = read_json(existing)["draft_id"]
            save_json(artifact.path, content)
        save_json(meta, {**details, "draft_id": content["id"], "draft_fold_path": str(destination.parent)})
