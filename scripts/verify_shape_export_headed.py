"""Bounded Windows smoke and profile for the production ASS + vector-shape export route."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(folder, label):
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtGui import QImage, QPixmap
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.timeline_media import TIME_CONTRACT
    from twobyteasr.timeline.content_shapes import new_layer
    from twobyteasr.playback import content_layer
    import av
    import numpy as np
    from PIL import Image

    app = QApplication([])
    assert app.platformName() == 'windows' and content_layer.available()
    window = QLabel('形状图层导出 · 1080p60')
    window.resize(960, 540)
    window.show()
    app.processEvents()
    assert window.windowHandle().isExposed()
    print('windows', window.winId(), flush=True)
    binary = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'
    src = folder / 'source.mp4'
    if not src.exists():
        subprocess.run([str(binary), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=60',
                        '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000', '-t', '7',
                        '-c:v', 'h264_nvenc', '-preset', 'p1', '-g', '60', '-bf', '0',
                        '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                        '-color_range', 'tv', '-c:a', 'aac', str(src)], check=True, timeout=15)
    from twobyteasr.timeline.media_generators import GeneratorSpec
    from twobyteasr.projects.studio_project import normalize_clip_effects
    from twobyteasr.exports import cuda_shape_layers
    if label.endswith('before'):
        cuda_shape_layers.stack = lambda *args: None
    generated = GeneratorSpec('shape', shape='ellipse', duration_ms=6000).asset(folder)
    blank = generated.canonical_source
    ass = folder / 'caption.ass'
    ass.write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,Arial,80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
Dialogue: 0,0:00:00.25,0:00:05.50,Default,,0,0,0,,Shape overlay 1080p60
""", encoding='utf-8-sig')
    settings = RenderSettings(encoder='h264_nvenc', preset='fast', quality=20, width=1920, height=1080,
                              fps=60, audio_codec='aac')
    base = dict(id='film', asset_id='v', timeline_in_ms=0, timeline_out_ms=6000, source_in_ms=0,
                source_out_ms=6000, playback_rate=1., enabled=True, transform={}, effects=normalize_clip_effects({}))
    stats = Counter()

    def instrument(module, name):
        original = getattr(module, name)

        def measured(*a, **kw):
            began = time.perf_counter()
            result = original(*a, **kw)
            stats[name + '_seconds'] += time.perf_counter() - began
            stats[name] += 1
            return result
        setattr(module, name, measured)

    from twobyteasr.exports import video_export, effect_stream
    for module, name in [(content_layer, '_render'), (content_layer, 'frame_bytes'),
                         (video_export, 'paint_layer'), (effect_stream.WindowDecoder, 'read')]:
        instrument(module, name)
    advanced = label.startswith('advanced')
    if advanced:
        from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
        from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
        project = SubtitleProject(media=StudioMedia(str(src), duration_ms=6000, width=1920, height=1080),
                                  cues=[StudioCue('a', 250, 5500, '静态字幕 · 形状图层')])
        project.validate()
        project.style_recipes['default'] = {'name': 'Static', 'engine': 'remotion', 'motion': {'mode': 'none'}}
        renderer = AdvancedRendererBackend()
    for case in ['control', 'static', 'animated']:
        stats.clear()
        content_layer.forget()
        effects = {'contentLayer': new_layer(1920, 1080, 'ellipse')}
        lo, hi = 2000, 4000
        if case == 'animated':
            lo, hi = 0, 6000
            effects['video_keyframes'] = {'position_x': [[0, .3, 'linear'], [6000, .7, 'linear']]}
        top = dict(base, id='vector', asset_id='s', timeline_in_ms=lo, timeline_out_ms=hi, source_out_ms=hi-lo,
                   transform={'opacity': .75}, effects=normalize_clip_effects(effects))
        tracks = [dict(id='V1', z_index=0, clips=[base])]
        if case != 'control':
            tracks.append(dict(id='V2', z_index=1, clips=[top]))
        audio = dict(source_path=str(src), timeline_in_ms=0, timeline_out_ms=6000, source_in_ms=0,
                     source_out_ms=6000, playback_rate=1., gain_db=0, media_time_contract=TIME_CONTRACT)
        graph = dict(width=1920, height=1080, fps=60, duration_ms=6000, media_time_contract=TIME_CONTRACT,
                     audio_mix=[audio], video_tracks=tracks, media_pool=[
                         dict(asset_id='v', canonical_source=str(src), video_metadata=dict(width=1920, height=1080, fps=60)),
                         dict(asset_id='s', canonical_source=str(blank), video_metadata=generated.video_metadata)])
        output = folder / f'{label}-{case}.mp4'
        job = RenderJob(str(src), str(ass), str(output), settings, video_graph=graph,
                        start_seconds=0, duration_seconds=6, export_context=dict(decode_backend='auto'))
        window.setText(f'{case} · 1080p60')
        app.processEvents()
        started = time.perf_counter()
        if advanced:
            renderer.render(project, binary, job, cancelled=lambda: False)
        else:
            run_render_job(binary, job, cancelled=lambda: False)
        wall = time.perf_counter() - started
        info = dict(case=case, wall=wall, speed=6/wall, profile=dict(stats), metadata=job.completion_metadata)
        print(case, round(wall, 3), round(6/wall, 2), stats, job.completion_metadata.get('effects_route'),
              job.completion_metadata.get('caption_route'), flush=True)
        info['mae'] = {}
        with av.open(str(output)) as mux:
            assert mux.streams.audio
            for n, frame in enumerate(mux.decode(video=0)):
                if n in (0, 119, 120, 180, 239, 240, 359):
                    pixels = frame.to_ndarray(format='rgb24')
                    reference = folder / f'reference-{int(advanced)}-{case}-{n}.png'
                    if label.endswith('before'):
                        Image.fromarray(pixels).save(reference)
                    elif reference.exists():
                        info['mae'][n] = float(np.abs(pixels.astype(float)-np.array(Image.open(reference))).mean())
                    if n == 180:
                        window.setPixmap(QPixmap.fromImage(QImage(pixels.data, 1920, 1080, 5760,
                                                                   QImage.Format_RGB888)).scaled(960, 540))
                        app.processEvents()
                        window.grab().save(str(output.with_suffix('.png')))
        info['frames'] = n + 1
        print(n + 1, info['mae'], flush=True)
        output.with_suffix('.json').write_text(json.dumps(info, default=str, indent=2), encoding='utf8')
        assert n == 359
        if case != 'control' and not label.endswith('before'):
            assert info['metadata']['effects_route']['route'] == 'cuda'
            assert info['metadata']['caption_route']['route'] == 'card'
            assert stats['_render'] == 1
            assert len(info['mae']) == 7 and max(info['mae'].values()) < 2.5
    window.close()


if __name__ == '__main__':
    folder = ROOT / 'tmp' / 'shape-profile' / 'generated'
    folder.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == '--worker':
        run(folder, sys.argv[2])
    else:
        env = dict(os.environ, QT_QPA_PLATFORM='windows', TWOBYTEASR_TEST_ROOT=str(folder / 'data'), PYTHONUTF8='1')
        subprocess.run([sys.executable, __file__, '--worker', sys.argv[1]], env=env, timeout=55, check=True)
