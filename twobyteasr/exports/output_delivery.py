"""Render cut lists through the same snapshot, queue and runner as Studio."""
from pathlib import Path
from dataclasses import replace
from threading import Event

from .studio_render_queue import ACTIVE_STATUSES, get_render_queue
from .export_timeline import export_project_snapshot
from ..system.processes import run_hidden_subprocess


def ranges(s):
    return [(s["start"], s["end"]), *s.get("more", [])]


def length_ms(s):
    if "story" in s:
        from .story_chapters import span_ms
        return sum(span_ms(part) for part in s["story"]["parts"])
    return sum(b-a for a, b in ranges(s))


def cover_ms(s):
    offset = s["cover"]-s["start"]
    if "story" not in s:
        return offset
    from .story_chapters import span_ms
    length = span_ms(s["story"]["parts"][0])
    return min(length-1, offset*length//(s["end"]-s["start"]))


def compose(project, s):
    from ..timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence, sequence_of
    from ..timeline.studio_media_pool import sync_primary_video_track_from_sequence
    from ..projects.project_range import validated_range

    project.validate()
    origin = sequence_of(project)
    if not origin.is_identity() or len(project.video_tracks) != 1:
        raise ValueError("仅支持单一原始录播及其链接音轨，请勿使用已重排工程")
    media = project.media
    seq = EditSequence(source_path=media.path, source_duration_ms=media.duration_ms)
    pos = 0
    parts = s.get("story", {}).get("parts")
    if parts:
        from .story_chapters import span_ms
    for n, (start, end) in enumerate(ranges(s)):
        finish = pos + (span_ms(parts[n]) if parts else end-start)
        segment = VideoSegment(f"film-{n}", media.path, start, end, pos, finish)
        seq.segments.append(segment)
        seq.segment_lineage[segment.id] = [origin.segments[0].id]
        pos = finish
    # The identity timeline of a single recording and its source have the same
    # clock. Reproject these rows once against the new sequence, even when the
    # Studio writer has materialised timeline captions for the original.
    if project.render_settings.pop("_cue_domain", None) == "timeline":
        project.generation_metadata.pop("timeline_recognition", None)
    # Independent audio lives on the original timeline. Re-cut each overlap,
    # retaining its stream, playback rate, gain, mute and authored gaps.
    for track in project.audio_tracks:
        if track.linked_video_track_id:
            continue
        clips = []
        for index, part in enumerate(seq.segments):
            for clip in track.clips:
                a = max(clip.timeline_in_ms,part.source_in_ms)
                b = min(clip.timeline_out_ms,part.source_out_ms)
                if b <= a:
                    continue
                scale = part.duration_ms / part.source_duration_ms
                start = part.timeline_in_ms + round((a-part.source_in_ms)*scale)
                finish = part.timeline_in_ms + round((b-part.source_in_ms)*scale)
                if finish<=start:
                    continue
                if not .01<=clip.playback_rate/scale<=8:
                    raise ValueError("片段速度超出独立音轨的可用范围，请先调整速度")
                left = clip.source_in_ms+round((a-clip.timeline_in_ms)*clip.playback_rate)
                right = min(clip.source_out_ms,clip.source_in_ms+round((b-clip.timeline_in_ms)*clip.playback_rate))
                if right > left:
                    clips.append(replace(clip,id=f"output-{index}-{clip.id}",
                                         source_in_ms=left,source_out_ms=right,
                                         timeline_in_ms=start,timeline_out_ms=finish,
                                         playback_rate=clip.playback_rate/scale))
        track.clips = clips
    store_sequence(project, seq)
    sync_primary_video_track_from_sequence(project, seq)
    if s.get("story", {}).get("bar"):
        from ..playback.chapter_progress_bar import clean_chapters
        from .story_chapters import rows_for
        setting = project.studio_state.setdefault("chapter_bar", {})
        if not setting.get("chapters"):
            setting.setdefault("avoid_captions", True)
        setting.update(enabled=True, chapters=clean_chapters(rows_for(s["story"], seq)))
    for track in project.audio_tracks:
        for clip in track.clips:
            clip.gain_db = max(-60, min(24, clip.gain_db+s["gain"]))
    project.validate()
    mode = s.get("layout","inherit")
    canvas = project.studio_state.get("portrait_canvas", {})
    if canvas.get("mode") == "dual":
        from ..caption_style.dual_view import parameters
        if mode not in ("inherit","dual") or s["width"]*16 != s["height"]*9:
            raise ValueError("主播双视口需先在工程中重排为目标画幅")
        assets = {asset.asset_id: asset for asset in project.media_pool}
        for clip in project.video_tracks[0].clips:
            if not clip.enabled:
                continue
            meta = assets[clip.asset_id].video_metadata
            if clip.effects.get("dual_view",{}).get("version") != 1:
                raise ValueError("双视口缺少有效蒙版，请重新框选")
            size = (int(meta.get("width",0)),int(meta.get("height",0)))
            if min(size)<=0:
                raise ValueError("找不到双视口来源尺寸")
            spec = parameters(clip.effects,size,clip.source_in_ms)
            if spec["size"][0]*s["height"] != spec["size"][1]*s["width"]:
                raise ValueError("双视口与成片比例不同，请先重新构图")
        # The captured effects already contain the time-varying masks.
        mode = "inherit"
    elif mode == "inherit" and canvas and project.media.width*s["height"]!=project.media.height*s["width"]:
        mode = canvas.get("mode","fit")
    if mode != "inherit":
        from ..projects.caption_canvas import configure_canvas
        from ..caption_style.portrait_layout import SIZES
        ratio = next((key for key,(w,h) in SIZES.items() if w*s["height"]==h*s["width"]), None)
        if not ratio:
            raise ValueError("请选择支持的画幅")
        if mode == "dual":
            import inspect
            if "host" not in inspect.signature(configure_canvas).parameters:
                raise ValueError("双视口需要 LAYOUT-22，请保留设置待整合")
            configure_canvas(project,ratio,mode,host=s["host"])
        else:
            configure_canvas(project,ratio,mode)
    validated_range(project)
    return project


class StudioDelivery:
    """One user-initiated batch. The durable job and its retry belong to StudioRenderQueue."""
    def __init__(self, project_path, ffmpeg, settings, parallel=0, delivery="full", force=True):
        self.delivery = delivery
        self.force = force
        self.settings = replace(settings)
        self.parallel = parallel
        self.project_path = str(project_path)
        self.ffmpeg = ffmpeg
        self.queue = get_render_queue(ffmpeg, start=False)
        self.stop = Event()
        self.current_job = None

    def submit(self, book, key, target, previous, report):
        from .studio_export_ui import _StudioExportRequest
        s = book.settings(key)
        seconds = length_ms(s)/1000
        queue = self.queue
        if queue.read_only:
            raise RuntimeError("另一个工作台正在使用队列")
        if self.stop.is_set():
            raise InterruptedError()
        row = next((r for r in queue.summaries() if r["id"] == previous and
                    r["project_path"] == self.project_path and Path(r["output_path"]) == target), None)
        completed = bool(row and row["status"] == "Completed")
        if row and row["status"] in ("Failed", "Cancelled", "Interrupted", "Paused", "Waiting"):
            retry = queue.resume if row.get("resumable") else queue.retry
            if not retry(previous):
                raise RuntimeError(next(r["error"] for r in queue.summaries() if r["id"] == previous))
            job_id = previous
        elif row and row["status"] in ACTIVE_STATUSES:
            job_id = previous
        elif row and row["status"] == "Completed" and target.is_file():
            job_id = previous
        else:
            if previous:
                raise RuntimeError("队列记录或成片已移走，请复制成片再交付")
            p = book.compose(key)
            snap = export_project_snapshot(p, start_ms=0, end_ms=length_ms(s), render_only=True)
            audio = self.settings.audio_codec
            if audio in ("copy","none"):
                audio = "opus" if self.settings.container=="webm" else "aac"
            settings = replace(self.settings,width=s["width"],height=s["height"],
                               bitrate_kbps=s["bitrate"],
                               max_bitrate_kbps=max(self.settings.max_bitrate_kbps,s["bitrate"]),
                               audio_codec=audio if s["audio"] else "none")
            request = _StudioExportRequest(snap, target, settings, None, seconds, seconds,
                                           self.delivery, False, self.force, self.parallel, self.project_path,
                                           settings.encoder, ffmpeg=str(self.ffmpeg))
            job = request.build(cancelled=self.stop.is_set)
            job.export_context.update(output_collection_id=key, output_ranges=ranges(s), output_layout=s["layout"], output_host=s["host"])
            if self.stop.is_set():
                raise InterruptedError()
            from .output_review import freeze_review
            freeze_review(book, key, job)
            if self.stop.is_set():
                raise InterruptedError()
            job_id = queue.enqueue_id(job)
        self.current_job = job_id
        report(job_id)
        changed = Event()
        queue.add_listener(changed.set)
        try:
            while True:
                changed.clear()
                row = next((r for r in queue.summaries() if r["id"] == job_id), None)
                if not row:
                    raise RuntimeError("队列工作已移除")
                if row["status"] == "Completed":
                    break
                if row["status"] == "Cancelled":
                    raise InterruptedError()
                if row["status"] not in ACTIVE_STATUSES | {"Paused"}:
                    raise RuntimeError(row["error"] or row["status"])
                if self.stop.is_set() and row["status"] != "Cancelling":
                    queue.cancel(job_id)
                changed.wait(.2)
        finally:
            self.current_job = None
            queue.remove_listener(changed.set)
        from ..projects.studio_project import require_private_output
        cover = require_private_output(target.with_suffix(".cover.png"))
        book._check_artifact(key, target, publish=not completed, producer=row.get("film_sha256", ""))
        if cover.exists() or cover.is_symlink():
            book._check_artifact(key, target, cover=True)
        else:
            run_hidden_subprocess([str(self.ffmpeg), "-v", "error", "-nostdin", "-n",
                                   "-ss", str(cover_ms(s)/1000), "-i", str(target),
                                   "-frames:v", "1", "-threads", "1", str(cover)],
                                  purpose="film cover", capture_output=True, check=True, timeout=30)
            book._check_artifact(key, target)
            book._check_artifact(key, target, cover=True, publish=True)
        if not cover.is_file() or not cover.stat().st_size:
            raise RuntimeError("封面截取失败")
