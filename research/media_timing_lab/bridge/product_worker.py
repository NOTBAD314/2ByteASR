"""Runs inside the product's own Python: builds projects, exports them and writes its mpv EDL.

This is the only file of the laboratory that imports ``twobyteasr``. It changes nothing in the
product and keeps every file it causes in the job folder. One JSON job list in, one JSON result
list out; the laboratory judges the files afterwards in its own process.

    <product python> product_worker.py jobs.json results.json
"""
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback


def prepare_process(jobs):
    """Paths and the Qt application, before anything of the product is imported."""
    HOME = Path(jobs['home'])
    HOME.mkdir(parents=True, exist_ok=True)
    for name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', '2BYTEASR_USER_DATA_ROOT'):
        os.environ[name] = str(HOME)
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    if jobs.get('ffmpeg'):                                      # a tool folder of our own; the checkout stays untouched
        root = HOME / 'install'
        folder = root / 'tools' / 'ffmpeg' / 'bin'
        folder.mkdir(parents=True, exist_ok=True)
        for tool in ('ffmpeg', 'ffprobe'):
            found = Path(jobs[tool])
            target = folder / (tool + found.suffix)
            if not target.exists():
                try:
                    target.symlink_to(found)
                except OSError:
                    shutil.copy2(found, target)
        os.environ['2BYTEASR_INSTALL_ROOT'] = str(root)
    sys.path.insert(0, jobs['repo'])

    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def project_for(job):
    from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, SubtitleStyle, VideoClip,
                                                    VideoTrack)
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.timeline.studio_media_pool import add_media_asset
    width, height = job['size']
    first = next(iter(job['media'].values()))
    style = SubtitleStyle('lab', 'lab', font_family='DejaVu Sans', font_size=job['font_size'], bold=True, outline_width=1.0, shadow=0.0,
                          margin_v=job['margin_v'], margin_l=2, margin_r=2)
    project = SubtitleProject(StudioMedia(first['path'], duration_ms=first['duration_ms'], width=width, height=height),
                              styles=[style], render_settings={'_cue_domain': 'timeline'})
    assets = {}
    for name, item in job['media'].items():
        # What the product itself learns about a file on import, late sound and container start included.
        found = dict(probe_media_identity(item['path']))
        assets[name] = add_media_asset(
            project, item['path'], duration_ms=int(found['duration_ms']), fingerprint=str(found.get('fingerprint') or ''),
            materialize_audio=False,
            video_metadata={k: found.get(k) for k in ('width', 'height', 'fps', 'has_video')},
            audio_metadata={**{k: found.get(k) for k in ('has_audio', 'sample_rate', 'channels', 'source_start_ms',
                                                         'sample_timeline_origin_ms')},
                            'streams': list(found.get('audio_streams') or ()), 'stream_index': 0}).asset_id
    lanes, stream, layer = {}, {}, {}
    for i, clip in enumerate(job['clips']):
        lanes.setdefault(clip['layer'], []).append(
            VideoClip(id=f'v{i}', asset_id=assets[clip['source']], source_in_ms=clip['media'][0], source_out_ms=clip['media'][1],
                      timeline_in_ms=clip['timeline'][0], timeline_out_ms=clip['timeline'][1], playback_rate=clip['rate']))
        stream[f'v{i}'], layer[f'v{i}'] = clip['stream'], clip['layer']
    project.video_tracks = [VideoTrack(f'V{n + 1}', f'V{n + 1}', clips, z_index=n) for n, clips in sorted(lanes.items())]
    project.audio_tracks, project.av_track_groups = [], []
    project.validate()                                      # the product adds the linked sound itself
    for track in project.audio_tracks:
        for clip in track.clips:
            clip.stream_index = stream[clip.linked_video_clip_id]
            # The standard answer takes sound from the bottom layer only.
            track.muted = layer[clip.linked_video_clip_id] > 0
    project.cues = [StudioCue(f'c{i}', c['timeline'][0], c['timeline'][1], c['text'], style_id='lab') for i, c in enumerate(job['cues'])]
    project.validate()
    return project


def one(job):
    from dataclasses import asdict
    from twobyteasr.exports.export_timeline import write_export_ass
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job, validate_export_config
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    folder = Path(job['folder'])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'export.mp4').unlink(missing_ok=True)          # of an earlier run of ours; the product never overwrites
    project, out = project_for(job), dict(id=job['id'])
    out['project'] = str(save_project(project, folder / 'project.2byteproj'))
    if 'edl' in job['want']:
        try:
            from twobyteasr.playback.playback_plan import playback_plan
            from twobyteasr.playback.project_edl import describe, prepare
            spec = describe(project, playback_plan(project))
            if spec is None:
                out['edl_reason'] = '產品對這個時間軸不使用 EDL 預覽'
            else:
                out['edl'] = str(prepare(spec, folder))
        except Exception as error:                          # reported beside the export, which still runs
            out['edl_error'] = f'{type(error).__name__}: {error}'[:500]
    if 'export' in job['want']:
        duration = timeline_duration_ms(project)
        settings = RenderSettings(encoder=job['encoder'], codec=job['codec'], quality_mode='cq', quality=18, width=job['size'][0],
                                  height=job['size'][1], fps=job['fps'], audio_codec=job['audio'],
                                  preset='p4' if job['encoder'].endswith('_nvenc') else 'ultrafast')
        ass = folder / 'captions.ass'
        snapshot = write_export_ass(project, ass, fps=settings.fps or None, skip_empty=True)
        task = RenderJob(project.media.path, str(ass) if project.cues else '', str(folder / 'export.mp4'), settings,
                         duration_seconds=duration / 1000, video_graph=capture_video_graph(project),
                         export_project_data=snapshot.to_dict(), export_context={'project_path': out['project']})
        validate_export_config(task)
        began = time.monotonic()
        out['export'] = str(run_render_job(Path(ffmpeg_tool()), task))
        meta = task.completion_metadata
        out |= dict(seconds=round(time.monotonic() - began, 2), encoder=meta.get('actual_encoder', job['encoder']),
                    ass=str(ass) if project.cues else None, settings=asdict(settings),
                    route={k: str(v)[:200] for k, v in meta.items() if 'route' in k or 'encoder' in k or 'fallback' in k})
    return out


def main():
    jobs, rows = json.loads(Path(sys.argv[1]).read_text('utf8')), []
    app = prepare_process(jobs)                             # noqa: F841  kept alive for the whole run
    for job in jobs['jobs']:
        try:
            rows.append(one(job))
        except Exception as error:
            rows.append(dict(id=job['id'], error=f'{type(error).__name__}: {error}'[:900], trace=traceback.format_exc()[-1800:]))
        Path(sys.argv[2]).write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str), 'utf8')


if __name__ == '__main__':                                  # the product starts helper processes that import this file again
    main()
