"""Small comparison harness for the PyAV LGPL-build proposal.

Run with the Python environment being compared; creates only NEW tmp outputs.
Uses the preserved candidate FFmpeg to generate synthetic inputs, then PyAV for
decode/seek/stream-copy. Does not install or replace any library, access user
media, or certify a proposed build. Hardware, GUI and quality gates are separate.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--opaque-template', action='store_true', help='Probe proposed remux API only; does not edit application')
    args = ap.parse_args(); out = args.output.resolve()
    assert out.is_relative_to(ROOT / 'tmp') and not out.exists()
    out.mkdir(parents=True)
    import av
    base = ROOT / 'dist/brand-review-20260930/2ByteASR'
    ffmpeg = base / 'tools/ffmpeg/bin/ffmpeg.exe'
    libdir = Path(av.__file__).parent.parent / 'av.libs'
    actual = {p.name: sha(p) for p in libdir.glob('*.dll')}
    baseline = {p.name: sha(p) for p in (base / 'av.libs').glob('*.dll')}
    receipt = {'pyav_version': av.__version__, 'library_versions': av.library_versions,
        'dlls': actual, 'same_as_baseline_dlls': actual == baseline,
        'fixture_generator_sha256': sha(ffmpeg), 'samples': [], 'template_opaque': args.opaque_template,
        'encoding_calls_in_harness': [],
        'limits': ['synthetic software decode/seek/remux only', 'no hardware/GUI/new Setup qualification']}
    cases = [('h264', 'libx264', 'yuv420p', 'mp4', []),
             ('hevc10', 'libx265', 'yuv420p10le', 'mp4', ['-x265-params','pools=1:frame-threads=1']),
             ('av1', 'libaom-av1', 'yuv420p', 'mkv', ['-cpu-used','8']),
             ('vp9', 'libvpx-vp9', 'yuv420p', 'mkv', ['-deadline','realtime']),
             ('prores_alpha', 'prores_ks', 'yuva444p10le', 'mov', ['-profile:v','4444']),
             ('raw_nut', 'rawvideo', 'bgra', 'nut', [])]
    for name, codec, pix, ext, extra in cases:
        p = out / (name + '.' + ext)
        run = subprocess.run([str(ffmpeg), '-nostdin', '-hide_banner', '-loglevel', 'error',
            '-f','lavfi','-i','testsrc2=size=160x96:rate=12:duration=2',
            '-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=2',
            '-c:v',codec,'-pix_fmt',pix,'-threads','2',*extra,'-c:a','pcm_s16le' if ext in {'mov','nut'} else 'aac',
            '-shortest',str(p)], capture_output=True, timeout=90)
        row = {'name': name, 'encoder_in_external_ffmpeg': codec, 'fixture_exit': run.returncode}
        if run.returncode:
            row['error'] = run.stderr.decode(errors='replace')[-1200:]; receipt['samples'].append(row); continue
        try:
            with av.open(str(p)) as c:
                frames = list(c.decode(video=0)); row.update(frames=len(frames), pixel_format=frames[0].format.name,
                    pts_ms=[round(float(f.pts*f.time_base)*1000,3) for f in frames])
                row['bgra_sha256'] = sha_bytes(frames[0].to_ndarray(format='bgra').tobytes())
            with av.open(str(p)) as c:
                c.seek(1000000, backward=True); row['seek_frame_ms'] = round(float(next(c.decode(video=0)).time)*1000,3)
            with av.open(str(p)) as c:
                row['audio_samples'] = sum(f.samples for f in c.decode(audio=0))
            # Matches the application's add_stream_from_template packet-copy API.
            if name in {'h264','hevc10','av1','vp9'}:
                target = out / (name + '-copy.mkv')
                with av.open(str(p)) as src, av.open(str(target),'w',format='matroska') as dst:
                    streams = {s.index: dst.add_stream_from_template(s, **({'opaque':True} if args.opaque_template else {})) for s in src.streams}
                    row['template_codecs'] = {str(k):{'name':v.codec_context.codec.name,
                        'is_encoder':v.codec_context.codec.is_encoder} for k,v in streams.items()}
                    for packet in src.demux():
                        if packet.dts is None: continue
                        packet.stream = streams[packet.stream.index]; dst.mux(packet)
                with av.open(str(target)) as c: row['remux_frames'] = sum(1 for f in c.decode(video=0))
            row['passed'] = row['frames'] == 24 and row['audio_samples'] >= 96000 and row.get('remux_frames',24) == 24
        except Exception as exc:
            row.update(passed=False,error=type(exc).__name__+': '+str(exc))
        receipt['samples'].append(row)
    receipt['passed'] = all(r.get('passed',False) for r in receipt['samples'])
    (out/'result.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'passed':receipt['passed'],'same_as_baseline_dlls':actual==baseline,
        'samples':[{k:v for k,v in s.items() if k in {'name','passed','error'}} for s in receipt['samples']]}))
    return 0 if receipt['passed'] else 1


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


if __name__ == '__main__':
    raise SystemExit(main())
