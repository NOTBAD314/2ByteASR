"""Bounded A/B over the *same* S6 project copy, fonts, shadow, PCM mix and encoder."""
from pathlib import Path
from time import perf_counter
import argparse
import hashlib
import json
import os
import subprocess
import sys


REFERENCE = '91d311f23a029e028c1271c2ce98ea97eb4cae75'


def reference_modules(folder):
    """Load the nine previous engine modules only, without changing any checkout."""
    import twobyteasr.exports as package
    tree = Path(__file__).resolve().parents[1]
    modules = ('export_media','export_validation','gpu_caption_layers','parallel_audio_export',
               'parallel_video_export','static_caption_cuda','static_caption_export','studio_render','video_export')
    previous = folder/'previous-engine'
    previous.mkdir()
    for name in modules:
        assert 'twobyteasr.exports.'+name not in sys.modules
        raw = subprocess.run(['git','show',f'{REFERENCE}:twobyteasr/exports/{name}.py'],
                             cwd=tree,check=True,timeout=5,capture_output=True,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
        (previous/(name+'.py')).write_bytes(raw)
    package.__path__.insert(0,str(previous))


def main():
    root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser()
    parser.add_argument('project', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--start', type=float, default=115.)
    parser.add_argument('--duration', type=float, default=24.)
    parser.add_argument('--runs', type=int, default=2)
    parser.add_argument('--reference', action='store_true', help='Run the engine before this patch.')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--inspect', action='store_true')
    parser.add_argument('--glyph', action='store_true')
    parser.add_argument('--black-gaps', action='store_true', help='Introduce head, middle and tail blanks in the private export graph.')
    parser.add_argument('--stack', action='store_true', help='Overlap a small picture from the same recording.')
    parser.add_argument('--full-raster', action='store_true', help='Force the original Qt raster + FFmpeg route.')
    parser.add_argument('--renderer', type=Path, help='Existing production renderer dependencies, read only.')
    parser.add_argument('--raster-clock', action='store_true', help='Match the archived tail probe which pinned raster preflight.')
    opts = parser.parse_args()
    if not os.environ.get('TWOBYTE_UNIFIED_HOME') or not 0 < opts.duration <= 60:
        raise ValueError('Use unified_sandbox.py and a short range')
    if not opts.project.resolve().is_relative_to(root/'tmp') or not any(
            opts.folder.resolve().is_relative_to(root/'tmp'/run/'d') for run in ('rust8', 'rust9','rust10')):
        raise ValueError('Use private copies in tmp')
    opts.folder.mkdir(parents=True)
    if opts.reference:
        reference_modules(opts.folder)
    os.environ['QT_QPA_PLATFORM'] = 'windows'
    os.environ['TWOBYTEASR_EXPORT_LOG_ROOT'] = str(opts.folder/'logs')
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    configure_gui_settings_profile()
    app = QApplication([])
    from twobyteasr.design.font_warmup import register_bundled_fonts
    from twobyteasr.design.typography import install_application_fonts
    register_bundled_fonts()
    install_application_fonts(app)
    assert app.platformName() == 'windows'
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.studio_render import RenderSettings
    from twobyteasr.exports.studio_export_ui import _StudioExportRequest
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.exports.smart_render import render_studio_job
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
    from twobyteasr.exports.static_caption_export import static_graph_project
    manifest = json.loads(opts.manifest.read_text(encoding='utf8'))
    ffmpeg = root/'tools/ffmpeg/bin/ffmpeg.exe'
    import shutil
    private = Path(os.environ['TWOBYTE_UNIFIED_HOME'])/'probe.2byteproj'
    shutil.copyfile(opts.project, private)
    for sibling in opts.project.parent.glob('recognition_evidence.*.json.gz'):
        if sibling.is_file() and sibling.resolve().parent==opts.project.resolve().parent:
            shutil.copyfile(sibling,private.parent/sibling.name)
    project = load_project(private, defer_caption_index=True)
    backend = AdvancedRendererBackend(opts.renderer)
    graph = capture_video_graph(project)
    print(backend.root, backend.status(), len(graph['audio_mix']), graph['fps'], len(project.cues),
          graph['duration_ms'], static_graph_project(project), flush=True)
    if opts.inspect:
        return
    from PIL import Image
    def ink_digest(path):
        with Image.open(path) as image:
            pixels = image.convert('RGBA')
            ink = pixels.crop(pixels.getchannel('A').getbbox())
            return hashlib.sha256(ink.tobytes()).hexdigest()
    evidence = root/'artifacts/rust-studio-2-dev/evidence/media'
    master = json.loads((evidence/'master.json').read_text(encoding='utf8'))
    archived = evidence/master['pixels'][0]['overlay']
    if opts.glyph:
        from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
        from twobyteasr.rendering.advanced_live_renderer import render_live_snapshot
        details = []
        for i, sample in enumerate(master['pixels']):
            source = next(c for c in project.cues if c.start_ms <= sample['time']*1000 < c.end_ms)
            snap = build_visual_cue_snapshot(project, source.id, width=1920, height=1080, fps=60, resolved_cue=source)
            path = opts.folder/f'glyph{i}.png'
            assert render_live_snapshot(snap, width=1920, height=1080).save(str(path))
            details.append(dict(time=sample['time'], font=snap.font_family,
                                actual=ink_digest(path), expected=ink_digest(evidence/sample['overlay'])))
            print(details[-1],flush=True)
        (opts.folder/'glyphs.json').write_text(json.dumps(details,indent=2),encoding='utf8')
        assert all(item['actual']==item['expected'] for item in details)
        return
    backend.require_available()
    rows = []
    from twobyteasr.exports import static_caption_export
    if opts.raster_clock:
        from twobyteasr.exports import export_filtergraph
        export_filtergraph.simple_video_clips = lambda graph: None
        print('This test pins only the raster preflight selection.', flush=True)
    assert Path(static_caption_export.__file__).is_relative_to(opts.folder) == opts.reference
    timeline = static_caption_export.build_caption_timeline

    def check_timeline(*args, **kwargs):
        sparse = timeline(*args, **kwargs)
        digest = hashlib.sha256(str(sparse['bounds']).encode())
        for first, last, png in sparse['spans']:
            digest.update(str((first, last)).encode())
            digest.update(Path(png).read_bytes())
        row['caption_pixels_and_spans'] = digest.hexdigest()
        if opts.start == 0 and sparse['spans']:
            first, last, png = sparse['spans'][0]
            row['first_scene'] = dict(first=first, last=last, ink=ink_digest(png),
                                      archived_ink=ink_digest(archived))
            assert ink_digest(png) == ink_digest(archived)
        return sparse

    static_caption_export.build_caption_timeline = check_timeline
    mode = 'baseline' if opts.reference else 'auto'
    if not 1 <= opts.runs <= 3:
        raise ValueError('Use short, bounded comparisons')
    for i in range(opts.runs):
        settings = RenderSettings(**manifest['requested_settings'])
        path = opts.folder/f'{i}-{mode}.mp4'
        row = dict(mode=mode, start=opts.start, duration=opts.duration, settings=vars(settings).copy(),
                   qt=app.platformName(), engine=REFERENCE if opts.reference else 'working-tree',
                   pinned_raster_clock=opts.raster_clock)
        def progress(data):
            if int(data.get('frame') or 0) > 0:
                row.setdefault('first_frame_s', perf_counter()-began)
        began = perf_counter()
        snapshot = export_project_snapshot(project, start_ms=round(opts.start*1000),render_only=True,burn=True,
                                           end_ms=round((opts.start+opts.duration)*1000))
        request = _StudioExportRequest(project=snapshot,output=path,settings=settings,start=opts.start,
                    duration=opts.duration,effective=opts.duration,delivery=manifest['delivery_mode'],
                    separate_audio=manifest['preserve_audio_streams'],needs_encoding=manifest['force_video_encode'],
                    parallel=manifest['parallel_segments'],project_path=str(private),encoder=settings.encoder,
                    accept_soft_shadow_ass=manifest['accept_soft_shadow_ass'],preview=lambda *args:None)
        job = request.build(cancelled=lambda: perf_counter()-began > 60)
        if opts.full_raster:
            job.export_context['caption_layers'] = False
        if opts.black_gaps:
            # Preserve every caption and the entire continuous audio graph.
            # Trim only the detached video tracks, on both sides of each hole.
            first, last = round(opts.start*1000), round((opts.start+opts.duration)*1000)
            centre = (first+last)//2
            assert last-first >= 4000
            for track in job.video_graph['video_tracks']:
                parts = []
                for clip in track['clips']:
                    for a, b in ((first+350, centre-325), (centre+425, last-700)):
                        left = max(a, clip['timeline_in_ms'])
                        right = min(b, clip['timeline_out_ms'])
                        if left >= right:
                            continue
                        assert clip.get('playback_rate', 1) == 1
                        delta = clip['source_in_ms'] - clip['timeline_in_ms']
                        parts.append(dict(clip, id=f"{clip['id']}-{a}", timeline_in_ms=left,
                            timeline_out_ms=right, source_in_ms=left+delta, source_out_ms=right+delta))
                track['clips'] = parts
            row['black_gaps'] = True
        if opts.stack:
            assert opts.black_gaps
            tracks = job.video_graph['video_tracks']
            base = max((c for t in tracks for c in t['clips']), key=lambda c:c['timeline_out_ms']-c['timeline_in_ms'])
            span = min(800, base['timeline_out_ms']-base['timeline_in_ms'])
            assert span >= 100
            overlay = dict(base, id='overlapping-picture', source_out_ms=base['source_in_ms']+span,
                           timeline_out_ms=base['timeline_in_ms']+span,
                           transform=dict(base.get('transform') or {}, scale_x=.30, scale_y=.30))
            tracks.append(dict(tracks[0], id='test-overlay', z_index=10, clips=[overlay]))
            row['overlap_ms'] = span
        assert request.advanced and request.static_captions and not request.accept_soft_shadow_ass
        payload = SubtitleProject.from_dict(job.export_project_data)
        row['prepare_s'] = perf_counter()-began
        row['ass_sha256'] = job.export_context['ass_sha256']
        row['cues'] = len(payload.cues)
        if opts.prepare_only:
            print(row)
            return
        render_studio_job(ffmpeg, job, lambda *a, **k: backend.render(payload, *a, **k),
                          advanced=True, progress=progress, cancelled=lambda: perf_counter()-began > 115)
        row['wall'] = perf_counter()-began
        row['speed'] = opts.duration/row['wall']
        folder = Path(job.completion_metadata['diagnostics_path'])
        for line in (folder/'processes.jsonl').read_text(encoding='utf8').splitlines():
            event = json.loads(line)
            if event['event'] in ('static_caption_timings','static_cuda','static_cuda_failure','raster_cuda_plan',
                                   'timestamp_index','export_route','video_composition_timings','mp4_timing_boxes',
                                   'raster_pcm','transition_cuda_finished','transition_cuda_fallback'):
                row[event['event']] = dict(at=event['monotonic_seconds'], **event['payload'])
            elif event['event'] == 'phase_finished':
                row[event['payload']['name']] = event['payload']['seconds']
        row['assets'] = job.completion_metadata.get('caption_assets')
        row['caption_route'] = job.completion_metadata.get('caption_route')
        row['render_coverage'] = job.completion_metadata.get('render_coverage')
        row['timing_scope'] = 'export_project_snapshot through _StudioExportRequest.build, payload restore and render_studio_job return'
        import av
        with av.open(str(path)) as mux:
            video, = mux.streams.video
            sound, = mux.streams.audio
            row['output'] = dict(frames=video.frames, width=video.width, height=video.height,
                                 rate=str(video.average_rate), audio=sound.codec_context.name,
                                 sample_rate=sound.rate, audio_s=float(sound.duration*sound.time_base))
            assert video.frames == round(opts.duration*60) and video.average_rate == 60
            assert (video.width, video.height) == (1920,1080) and sound.rate == 48000
            assert abs(float(sound.duration*sound.time_base)-opts.duration) < .025
        print(row, flush=True)
        rows.append(row)
        (opts.folder/'timing.json').write_text(json.dumps(rows,indent=2),encoding='utf8')


if __name__ == '__main__':
    main()
