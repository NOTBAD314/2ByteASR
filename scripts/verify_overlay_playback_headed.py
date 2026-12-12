"""Real-window check: pictures and keyframed layers above the main video while it plays (2026-12-09).

Reported with the 12-09 daily: a PNG on V2 was not drawn during playback (it came back on pause) and
nothing with keyframes moved while playing. This builds a project whose main video is one flat
colour, puts flat-coloured layers above it (a picture, a keyframed picture, a spinning picture, a
keyframed colour matte, a keyframed video, several keyframed pictures at once), starts the real app
from this source tree on a private desktop with an isolated data folder and runs the
``overlay-playback`` scenario (``twobyteasr/acceptance/overlay_playback_audit.py``). While each case
plays, mpv saves what it shows; the layer is then found in those pictures by its colour.

    python -X utf8 scripts/verify_overlay_playback_headed.py --output <project>/tmp/<task>/<new folder>
    ... --cases still,still_keys --exe <a packaged 2ByteASR.exe>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
CASE_MS = 10_000
CLIP_MS = 8_000
SLIDE = dict(position_x=[[0, .2, 'linear'], [CLIP_MS, .8, 'linear']])
SPIN = dict(SLIDE, rotation=[[0, 0., 'linear'], [CLIP_MS, 360., 'linear']],
            opacity=[[0, 1., 'linear'], [CLIP_MS, .5, 'linear']])
# name, what lies above the main video, its keyframes, how many of it, ms of playback before the layer begins
CASES = [
    ('still', 'picture', {}, 1, 0),
    ('still_keys', 'picture', SLIDE, 1, 0),
    ('still_spin', 'picture', SPIN, 1, 0),
    ('matte_keys', 'matte', SLIDE, 1, 0),
    ('video_keys', 'video', SLIDE, 1, 0),
    ('many_keys', 'picture', SPIN, 6, 0),
    # Playback runs into the layer, as it does when a film is simply played through.
    ('enter_still', 'picture', {}, 1, 1500),
    ('enter_keys', 'picture', SLIDE, 1, 1500),
    ('enter_matte', 'matte', SLIDE, 1, 1500),
]
MARK = '#ff00ff'    # no pixel of the main video is close to it


def run(ffmpeg, *arguments):
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', *arguments], check=True, timeout=300,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def media(ffmpeg: Path, folder: Path, seconds: int):
    """A grey 1080p60 main video with sound, a small magenta video and a magenta picture (local disk)."""
    folder.mkdir(parents=True, exist_ok=True)
    main, small, picture = folder / f'grey-{seconds}s.mp4', folder / 'mark-8s.mp4', folder / 'mark.png'
    if not main.is_file():
        run(ffmpeg, '-f', 'lavfi', '-i', f'color=c=0x30343a:s=1920x1080:r=60:d={seconds}',
            '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}', '-c:v', 'libx264', '-preset', 'veryfast',
            '-g', '120', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(main.with_suffix('.partial.mp4')))
        main.with_suffix('.partial.mp4').replace(main)
    if not small.is_file():
        run(ffmpeg, '-f', 'lavfi', '-i', f'color=c={MARK.replace("#", "0x")}:s=480x480:r=30:d={CLIP_MS // 1000}',
            '-c:v', 'libx264', '-preset', 'veryfast', '-g', '30', '-pix_fmt', 'yuv420p',
            str(small.with_suffix('.partial.mp4')))
        small.with_suffix('.partial.mp4').replace(small)
    if not picture.is_file():
        from PIL import Image
        Image.new('RGBA', (480, 480), MARK).save(picture)
    return main, small, picture


def fixture(data: Path, ffmpeg: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.media_generators import GeneratorSpec
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    total = CASE_MS * len(CASES) + 4000
    main, small, picture = media(ffmpeg, Path(tempfile.gettempdir()) / '2byteasr-overlay-playback', total // 1000)
    project = SubtitleProject(StudioMedia(str(main), duration_ms=total, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '叠加层播放')])
    project.validate()
    project.video_tracks[0].locked = False
    still = pool.add_media_asset(project, picture, fingerprint='mark-picture', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=480, height=480, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    film = pool.add_media_asset(project, small, fingerprint='mark-video', duration_ms=CLIP_MS,
                                video_metadata=dict(has_video=True, width=480, height=480, fps=30.),
                                audio_metadata=dict(has_audio=False), materialize_audio=False)
    matte = GeneratorSpec('matte', MARK, width=480, height=480, duration_ms=CLIP_MS).asset(data / 'generated')
    project.media_pool.append(matte)
    assets = dict(picture=still, video=film, matte=matte)
    layers = {}
    for index, (name, kind, keys, count, _lead) in enumerate(CASES):
        asset = assets[kind]
        layers[name] = []
        for number in range(count):
            track = f'V{number + 2}'
            target = track if any(t.id == track for t in project.video_tracks) else 'new'
            selection = SourceSelection(asset.asset_id, 0, min(asset.duration_ms, CLIP_MS), 'video')
            command = SourceInsertCommand(project, selection, index * CASE_MS, target)
            command.redo()
            track_id, clip = next((t.id, c) for t in project.video_tracks[1:] for c in t.clips
                                  if c.timeline_in_ms == index * CASE_MS and c.id not in layers[name])
            if clip.timeline_out_ms - clip.timeline_in_ms < CLIP_MS:     # a picture: dragged longer, as the user does
                pool.trim_video_clip_edges(project, track_id, clip.id, timeline_out_ms=index * CASE_MS + CLIP_MS)
            size = .25 if count == 1 else .1     # several at once: one row each, clear of its neighbours when turned
            pool.update_video_clip_transform(project, track_id, clip.id, dict(
                scale_x=size, scale_y=size, position_y=.2 if count == 1 else .1 + .16 * number))
            if keys:
                pool.set_clip_effect_keys(project, track_id, clip.id, dict(video_keyframes=keys))
            layers[name].append(clip.id)
    project.validate()
    path = data / 'project' / 'overlay-playback.2byteproj'
    path.parent.mkdir(parents=True)
    (data / 'layers.json').write_text(json.dumps(layers), 'utf-8')
    return save_project(project, path)


def launch(scenario, data, profile, project, out, tools, ffmpeg, scratch, timeout, exe=None):
    """Start the app on a private desktop with only ``data`` as its user folders, run ``scenario``,
    copy what it wrote (.json / .png) to ``out`` and delete ``data``; the app's exit code."""
    from verify_smooth_dialogs_bunny_headed import SETTINGS
    local, roaming = data / 'local', data / 'roaming'
    local.mkdir()
    roaming.mkdir()
    settings = profile / 'local' / '2ByteASR' / '2byteasr_settings.json'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=2), 'utf-8')
    path = os.pathsep.join([str(tools / 'mpv'), str(ffmpeg.parent), os.environ.get('PATH', '')])
    env = {k: v for k, v in os.environ.items() if not k.startswith('TWOBYTEASR_')}
    env.update(LOCALAPPDATA=str(local), APPDATA=str(roaming), **{'2BYTEASR_USER_DATA_ROOT': str(local)},
               PATH=path, TWOBYTEASR_STARTUP_PROJECT=str(project), TWOBYTEASR_TEST_ROOT=str(profile),
               PYTHONUTF8='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONFAULTHANDLER='1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(data), TWOBYTEASR_ACCEPTANCE_SCENARIO=scenario,
               TWOBYTEASR_INVOKER_CWD=str(scratch.parent), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    command, cwd = [sys.executable, '-B', str(ROOT / 'quick_start.py')], ROOT
    if exe is not None:
        command, cwd = [str(exe.resolve())], exe.resolve().parent
        env.pop('TWOBYTEASR_TEST_ROOT', None)
        (local / '2ByteASR').mkdir()
        (local / '2ByteASR' / settings.name).write_text(settings.read_text('utf-8'), 'utf-8')
    from isolated_windows_desktop import run_on_desktop
    try:
        return run_on_desktop(command, cwd=cwd, env=env, output=out / 'process', timeout=timeout)
    finally:
        for item in data.iterdir():
            if item.suffix in ('.json', '.png'):
                shutil.copy2(item, out / item.name)
        shutil.rmtree(data, ignore_errors=True)


def main() -> int:
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--cases', default='', help='comma-separated names; default: all')
    parser.add_argument('--seconds', type=float, default=6.)
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=300)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    scratch = Path(tempfile.gettempdir()) / '2byteasr-overlay-playback' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project = fixture(data, ffmpeg)
    wanted = [name for name in args.cases.split(',') if name]
    layers = json.loads((data / 'layers.json').read_text('utf-8'))
    cases = [dict(name=name, start_ms=index * CASE_MS + 300 - (lead + 300 if lead else 0), case_ms=index * CASE_MS,
                  clip_ms=CLIP_MS, seconds=min(args.seconds, CLIP_MS / 1000 - 1.5) + lead / 1000, keys=keys,
                  clips=layers[name], count=count)
             for index, (name, _kind, keys, count, lead) in enumerate(CASES) if not wanted or name in wanted]
    (data / 'cases.json').write_text(json.dumps(dict(project=str(project), cases=cases, mark=MARK,
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('overlay-playback', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], cases=[])
    print(f"{'case':12}{'seen':>7}{'moved':>7}{'worst px':>10}{'uploads/s':>11}{'compose p50/p95':>18}  problems")
    for row in result['cases']:
        compose = row.get('compose_ms') or {}
        print(f"{row['name']:12}{row['seen']:>4}/{row['shots']:<2}{str(row.get('moved', '-')):>7}{row.get('worst_px', '-'):>10}"
              f"{row.get('uploads_per_s', 0):>11}{compose.get('p50', 0):>10g}/{compose.get('p95', 0):<7g}  "
              f"{'; '.join(row.get('problems', ()))}")
    print(json.dumps(dict(exit=code, passed=result['passed'], canvas=result.get('canvas'),
                          errors=[e[-1500:] for e in result['errors']]), ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
