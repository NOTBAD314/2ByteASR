"""Offline closed-GOP experiment on a synthetic film. Writes only in a fresh temp directory."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.exports.gop_incremental_render import Dependency, GopSettings, plan_gops, render_incremental
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def _digest(path, *, sound_only=False):
    """Hash each decoded frame and preserve all PTS, DTS, durations and packet boundaries."""
    import av
    from fractions import Fraction
    video = []
    audio = sha256()
    samples = 0
    packets = [sha256(), sha256()]
    with av.open(str(path)) as box:
        assert len(box.streams.video) == len(box.streams.audio) == 1
        v, a = box.streams.video[0], box.streams.audio[0]
        v.codec_context.thread_count = 2
        rate = v.average_rate
        for packet in box.demux(*([a] if sound_only else [v, a])):
            if packet.size:
                assert not packet.is_corrupt
                h = packets[packet.stream.type == 'audio']
                h.update(f'{packet.pts}:{packet.dts}:{packet.time_base}:{packet.duration}:{packet.size}|'.encode())
                h.update(packet)
            for frame in packet.decode():
                assert not frame.is_corrupt and frame.pts is not None
                if packet.stream.type == 'audio':
                    assert frame.pts * frame.time_base == Fraction(samples, frame.sample_rate)
                    samples += frame.samples
                    audio.update(frame.to_ndarray().tobytes())
                else:
                    assert frame.pts * frame.time_base == len(video) / rate
                    video.append(sha256(frame.to_ndarray().tobytes()).digest())
        assert samples and (sound_only or len(video) == v.frames)
        return dict(video=video, audio=audio.hexdigest(), samples=samples,
                    video_packets=packets[0].hexdigest(), audio_packets=packets[1].hexdigest(),
                    duration_us=box.duration, audio_end=str(a.duration*a.time_base),
                    video_end=str(v.duration*v.time_base))


def run(work, seconds, spacing=10, hd=False):
    fps, step, width, height = (25, 50, 1920, 1080) if hd else (12, 60, 384, 216)
    source = work/'master.mp4'
    settings = GopSettings(gop=step, preset='medium', crf=18)
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise FileNotFoundError('Place ffmpeg on PATH')
    run_hidden_subprocess(
        [ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
         f'testsrc2=size={width}x{height}:rate={fps}:duration={seconds}', '-f', 'lavfi', '-i',
         f'sine=duration={seconds}:sample_rate=48000', '-c:v', 'libx264', '-g', str(step),
         '-sc_threshold', '0', '-pix_fmt', 'yuv420p', '-preset', 'veryfast', '-threads', '2',
         '-c:a', 'aac', '-b:a', '96k', str(source)],
        check=True, timeout=360, capture_output=True, purpose='W18 synthetic master')
    cues = [StudioCue(str(s), (s+1)*1000, (s+2)*1000, f'Chapter {i+1}')
            for i, s in enumerate(range(0, seconds, spacing))]
    project = SubtitleProject(StudioMedia(str(source), width=width, height=height,
                                         duration_ms=seconds*1000),
                              speakers=[StudioSpeaker('S00', 'Narrator')], cues=cues)
    project.validate()
    middle = len(cues)//2
    start = (middle*spacing+1)*fps
    edge = start//step*step
    stop = start+fps
    before = plan_gops(3600*30, '0'*64, dependencies=[Dependency('caption', 54010, 54040, 'A')])
    after = plan_gops(3600*30, '0'*64, dependencies=[Dependency('caption', 54010, 54040, 'B')])
    assert len(before) == 1800 and sum(a != b for a, b in zip(before, after)) == 1
    print(f'master ready {source.stat().st_size} bytes', flush=True)
    receipts = {}

    def render(label, text, full=False):
        SetCueFieldsCommand(project, project.cues[middle].id, {'text': text}, 'Edit').redo()
        output = work/(label+'.mp4')
        t = perf_counter()
        result = render_incremental(source, output, work/('reference' if full else 'target'),
                                    project=project, settings=settings, full=full)
        receipts[label] = dict(seconds=perf_counter()-t, reused=len(result.reused), encoded=len(result.encoded),
                               ratio=result.reuse_ratio, reason=result.reason)
        print(label, receipts[label], flush=True)
        if label.startswith('incremental'):
            assert result.encoded == ((edge, edge+step),) and result.reuse_ratio >= .95
        else:
            assert not result.reused
        return output

    seed = render('seed', 'Original name')
    edited = render('incremental_B', 'Corrected name')
    full_b = render('full_B', 'Corrected name', True)
    full_a = render('full_A', 'Original name', True)
    reverted = render('incremental_A', 'Original name')
    old, new = _digest(seed), _digest(edited)
    assert old == _digest(full_a) == _digest(reverted)
    assert new == _digest(full_b)
    sound = _digest(source, sound_only=True)
    for key in ('audio', 'samples', 'audio_packets', 'audio_end', 'video_end', 'duration_us'):
        assert old[key] == new[key] == sound[key], key
    assert new['audio_end'] == new['video_end'] == str(seconds)
    changed = [i for i, (a, b) in enumerate(zip(old['video'], new['video'])) if a != b]
    assert any(start <= i < stop for i in changed)
    assert all(edge <= i < edge+step for i in changed)
    speed = {k: receipts['full_'+k]['seconds']/receipts['incremental_'+k]['seconds'] for k in 'BA'}
    return dict(resolution=[width, height], fps=fps, seconds=seconds, gop=step, cues=len(cues),
                source_bytes=source.stat().st_size, simulated=dict(gops=1800, reused=1799),
                changed_frames=[min(changed), max(changed), len(changed)], video_frames=len(new.pop('video')),
                receipts=receipts, speedup=speed, exact_match=True, verified=new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--seconds', default=3600, type=int)
    parser.add_argument('--spacing', default=10, choices=(2, 10), type=int,
                        help='One ordinary caption every 2 or 10 seconds')
    parser.add_argument('--hd', action='store_true', help='Use a 1920x1080 25fps input with two-second GOPs')
    args = parser.parse_args()
    if not 100 <= args.seconds <= 3600 or args.seconds % 10:
        parser.error('Use a multiple of 10 between 100 and 3600 seconds')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    args.work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='gop-check-', dir=args.work) as folder:
        result = run(Path(folder), args.seconds, spacing=args.spacing, hd=args.hd)
    print(json.dumps(result, indent=2), flush=True)
    assert min(result['speedup'].values()) >= 10, result['speedup']
    return app


if __name__ == '__main__':
    main()
