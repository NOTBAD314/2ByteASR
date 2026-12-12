"""Real-window check: the crop as an ellipse or a pen path, drawn on the picture (2026-12-10).

Builds a project with one 1080p test video, starts the real app from this source tree on a private
desktop with an isolated data folder and runs the ``crop-shapes`` scenario
(``twobyteasr/acceptance/crop_shape_audit.py``): 椭圆 with a circle dragged on the picture, feather,
反转, a 钢笔 path drawn point by point and edited, pictures of the card and of what mpv shows. Then
the same frame is exported through the film export (graph, painter, FFmpeg) with the values the
scenario stored and compared with mpv's picture, next to the same comparison for the uncropped clip.
The pointer is not moved.

    python -X utf8 scripts/verify_crop_shapes_headed.py --output <project>/tmp/<task>/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 12
AT_MS = 4000


def media(ffmpeg: Path, folder: Path) -> Path:
    from verify_overlay_playback_headed import run
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'testsrc-{SECONDS}s.mp4'
    if not path.is_file():
        partial = path.with_suffix('.partial.mp4')
        run(ffmpeg, '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r=30:d={SECONDS}',
            '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}',
            '-c:v', 'libx264', '-preset', 'veryfast', '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
            str(partial))
        partial.replace(path)
    return path


def fixture(data: Path, movie: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=SECONDS * 1000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '形状裁剪')])
    project.validate()
    project.video_tracks[0].locked = False
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=30.)
    project.validate()
    path = data / 'project' / 'crop-shapes.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def compare(shown: Path, canvas, exported: Path):
    """Mean level gap, share of pixels more than 40/255 apart, and how well the dark (cut) parts agree."""
    import numpy as np
    from PIL import Image
    x, y, width, height, ratio = canvas
    with Image.open(shown) as image:
        box = tuple(round(value * ratio) for value in (x, y, x + width, y + height))
        monitor = np.asarray(image.convert('RGB').crop(box)).astype(int)
    with Image.open(exported) as image:
        film = np.asarray(image.convert('RGB').resize((monitor.shape[1], monitor.shape[0]), Image.LANCZOS)).astype(int)
    gap = np.abs(monitor - film)
    dark_a, dark_b = monitor.max(axis=2) < 16, film.max(axis=2) < 16
    union = (dark_a | dark_b).sum()
    return dict(mean=round(float(gap.mean()), 2), share_over_40=round(float((gap.max(axis=2) > 40).mean()), 4),
                dark_share=[round(float(dark_a.mean()), 4), round(float(dark_b.mean()), 4)],
                dark_agreement=round(float((dark_a & dark_b).sum() / union), 4) if union else None), monitor, film


def side_by_side(monitor, film, path: Path):
    import numpy as np
    from PIL import Image
    gap = np.full((monitor.shape[0], 12, 3), 128)
    Image.fromarray(np.concatenate([monitor, gap, film], axis=1).astype('uint8')).save(path)


def main() -> int:
    from verify_overlay_playback_headed import launch
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--scratch', type=Path, help='where the test video and the run\'s data go (default: the temp folder)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=420)
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    base = (args.scratch or Path(tempfile.gettempdir()) / '2byteasr-crop-shapes').resolve()
    scratch = base / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    movie = media(ffmpeg, base)
    project = fixture(data, movie)
    keep = Path(tempfile.mkdtemp(prefix='export-', dir=scratch))      # ``launch`` deletes ``data`` when the app ends
    shutil.copy2(project, keep / project.name)
    (data / 'cases.json').write_text(json.dumps(dict(project=str(project), at_ms=AT_MS,
                                                     window=[int(v) for v in args.window.split('x')]),
                                                ensure_ascii=False, indent=1), 'utf-8')
    code = launch('crop-shapes', data, profile, project, out, tools, ffmpeg, scratch, args.timeout)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False)}' if facts else ''))

    # The same frame from the film export, with the values the scenario stored.
    from twobyteasr.projects.studio_project import load_project
    from verify_layer3d_preview_headed import exported_frame
    compared, problems = {}, []
    rows = list(result.get('exports') or [])
    if (out / '01-preview-uncropped.png').is_file() and '01-preview-uncropped' in result.get('shots', {}):
        rows.insert(0, dict(name='01-uncropped', crop={}, at_ms=AT_MS, canvas=result['shots']['01-preview-uncropped']['canvas'],
                            shown='01-preview-uncropped.png'))
    for row in rows:
        loaded = load_project(keep / project.name)
        item = loaded.video_tracks[0].clips[0]
        item.effects = dict(item.effects or {})
        if row['crop']:
            item.effects['crop'] = row['crop']
        folder = keep / row['name']
        folder.mkdir()
        picture = exported_frame(loaded, ffmpeg, folder, row['at_ms'])
        shutil.copy2(picture, out / f"{row['name']}-export.png")
        facts, monitor, film = compare(out / row.get('shown', f"{row['name']}-preview.png"), row['canvas'], picture)
        side_by_side(monitor, film, out / f"{row['name']}-preview-vs-export.png")
        compared[row['name']] = facts
    # The uncropped clip is drawn by mpv itself (its own colour conversion, the selection box on top),
    # so it is shown for reference only; a cropped clip is composed by the app, as in the export.
    for name, facts in compared.items():
        if name == '01-uncropped':
            continue
        if facts['mean'] > 3. or facts['share_over_40'] > .02:
            problems.append(f'{name}: monitor and export {facts["mean"]} apart ({facts["share_over_40"]:.1%} of pixels by more than 40)')
        if facts['dark_agreement'] is not None and facts['dark_agreement'] < .9:
            problems.append(f'{name}: the cut parts agree on only {facts["dark_agreement"]:.0%}')
    shutil.rmtree(keep, ignore_errors=True)
    shutil.rmtree(data, ignore_errors=True)          # loading the project again wrote to the isolated profile
    (out / 'preview-vs-export.json').write_text(json.dumps(dict(compared=compared, problems=problems), ensure_ascii=False,
                                                           indent=1), 'utf-8')
    print(json.dumps(dict(exit=code, passed=result['passed'], drag_timing=result.get('timing'),
                          preview_against_export=compared, problems=problems,
                          errors=[e[-2500:] for e in result['errors']]), ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 and not problems and len(compared) >= 4 else 1


if __name__ == '__main__':
    raise SystemExit(main())
