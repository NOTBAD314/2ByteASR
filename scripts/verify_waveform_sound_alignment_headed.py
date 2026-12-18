"""Real-window check of 2026-12-18: the timeline waveform sits where its sound plays and exports.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/waveform_sound_alignment_audit.py``. Offline.

The made project: an MPEG-TS film whose clock starts at 1.4 s, its sound 0.3 s after the picture, and an MP3 on A2
placed at 10 s from 1.777 s into the file. Short clicks sit at uneven times, so a shift of any size shows. Before
2026-12-18 the TS waveform was drawn 1.4 s late, playback from the start played its sound 0.3 s early and the MP3
waveform was 25 ms late.

    python -X utf8 scripts/verify_waveform_sound_alignment_headed.py --output <project>/tmp/<new folder>
    python -X utf8 scripts/verify_waveform_sound_alignment_headed.py --output <project>/tmp/<new folder> --real <file>

``--real <file>``: a film or sound of your own instead, measured by lining the drawn outline up with the sound
(from just before its first sound, and a third and two thirds of the way in).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]
REAL = None
if '--real' in sys.argv:
    at = sys.argv.index('--real')
    REAL = Path(sys.argv[at + 1]).resolve()
    del sys.argv[at:at + 2]

CLICKS_MS = (700, 1450, 2050, 3300, 3700, 4950, 6100, 6650, 7800)     # uneven: no whole-second shift lines them up
BURST_MS = 8
SPAN_MS = 2600
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _run(*command):
    return subprocess.run([str(part) for part in command], check=True, timeout=180, capture_output=True,
                          creationflags=HIDDEN).stdout


def _starts(ffprobe, media):
    """(container start, first audio stream start) in ms, as the file's own timestamps say."""
    data = json.loads(_run(ffprobe, '-v', 'error', '-show_entries', 'format=start_time,duration:stream=codec_type,start_time',
                           '-of', 'json', media))
    audio = next(float(s['start_time']) for s in data['streams'] if s.get('codec_type') == 'audio')
    container = float(data['format'].get('start_time', audio))
    return container * 1000, audio * 1000, float(data['format']['duration']) * 1000


def _clicks_wav(path, seconds=18, rate=48000):
    import wave
    import numpy as np
    pcm = np.zeros(rate * seconds, np.float32)
    burst = rate * BURST_MS // 1000
    tone = .8 * np.sin(2 * np.pi * 1000 * np.arange(burst) / rate)
    for at in CLICKS_MS:
        pcm[at * rate // 1000:at * rate // 1000 + burst] = tone
    with wave.open(str(path), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes((pcm * 32767).astype('<i2').tobytes())


def _fixture(out: Path, tools: Path) -> Path:
    from types import SimpleNamespace
    from twobyteasr.media.media_ingest import ingest_media
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    folder = out / 'projects' / 'waveform'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    ffprobe = ffmpeg.with_name('ffprobe.exe')
    cues = [SimpleNamespace(cue_id='1', start=.5, end=2.0, speaker='S00', text='波形和声音对齐')]
    spans = []
    if REAL is not None:
        main = REAL
        container, audio, duration = _starts(ffprobe, main)
        project = project_from_runtime_cues(main, cues, generation_metadata={'language': {'code': 'zh'}})
        lead = max(0., audio - container)
        froms = ([max(0, round(lead) - 600)] if lead > 600 else []) + [round(duration / 3), round(duration * 2 / 3)]
        spans = [dict(name=f'real-{index}', label=f'{main.name} 从 {start} ms', track='A1', source=str(main),
                      from_ms=start, span_ms=3000) for index, start in enumerate(froms)]
    else:
        wav = folder / 'clicks.wav'
        _clicks_wav(wav)
        main, side = folder / 'main.ts', folder / 'side.mp3'
        _run(ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=0x203040:s=640x360:r=30:d=18',
             '-itsoffset', '0.3', '-i', wav, '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'ultrafast',
             '-pix_fmt', 'yuv420p', '-g', '30', '-c:a', 'aac', '-b:a', '128k', '-f', 'mpegts', main)
        _run(ffmpeg, '-v', 'error', '-y', '-i', wav, '-c:a', 'libmp3lame', '-b:a', '128k', side)
        container, audio, _duration = _starts(ffprobe, main)
        origin = audio - container
        project = project_from_runtime_cues(main, cues, generation_metadata={'language': {'code': 'zh'}})
        result = ingest_media(side, generation=1, project_token=project.project_id, discover_subtitles=False)
        asset = pool.add_media_asset(project, result.source_path, fingerprint=result.fingerprint, materialize_audio=False,
            duration_ms=result.duration_ms, video_metadata=dict(has_video=False, source_start_ms=result.source_start_ms),
            audio_metadata=dict(has_audio=True, sample_rate=result.sample_rate, channels=result.channels, stream_index=0,
                                streams=[dict(row) for row in result.audio_streams],
                                source_start_ms=result.source_start_ms,
                                sample_timeline_origin_ms=result.sample_timeline_origin_ms))
        track = pool.create_audio_track(project)
        pool.add_audio_clip(project, track.id, asset.asset_id, timeline_in_ms=10_000, source_in_ms=1777, source_out_ms=8500)
        main_clicks = [round(origin + at, 1) for at in CLICKS_MS]
        side_clicks = [10_000 + at - 1777 for at in CLICKS_MS if 1777 <= at <= 8500]
        spans = [
            dict(name='ts-head', label='TS 从头播放（画面 1.4 s 起、声音晚 0.3 s）', track='A1', source=str(main),
                 from_ms=0, span_ms=SPAN_MS, clicks=main_clicks),
            dict(name='ts-seek', label='TS 跳到 3.3 s 播放（先把波形缓存改成旧版写法）', track='A1', source=str(main),
                 from_ms=3300, span_ms=SPAN_MS, clicks=main_clicks, old_origin_ms=round(audio, 3),
                 origin_ms=round(origin, 3)),
            dict(name='mp3-clip', label=f'{track.id} 上的 MP3（10 s 处、从文件 1.777 s 起）', track=track.id,
                 source=str(side), from_ms=10_100, span_ms=SPAN_MS, clicks=side_clicks, named=True),
        ]
    project.validate()
    (folder / 'waveform-plan.json').write_text(json.dumps(dict(ffmpeg=str(ffmpeg), spans=spans), ensure_ascii=False,
                                                          indent=2), 'utf-8')
    return Path(save_project(project, folder / ('waveform' + PROJECT_SUFFIX)))


if __name__ == '__main__':
    from verify_caption_transform_keyframes_headed import main
    raise SystemExit(main('waveform-sound-alignment', _fixture, __doc__))
