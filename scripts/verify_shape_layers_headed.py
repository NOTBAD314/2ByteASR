"""Real-window check: shape layers, the 形状 card's pen, path keys, trim and speed (2026-12-10, M1).

Builds a project with one 1080p test video, starts the real app from this source tree on a private
desktop with an isolated data folder and runs the ``shape-layers`` scenario
(``twobyteasr/acceptance/shape_layer_audit.py``): a shape layer from 「新建 → 形状图层」, the 形状 card
in two themes, the layer with a transform, multiply, an object mask, a parent, 3D and a nest
(M1-2), the pen in the real window (M1-3), path keys and a keyed trim, a timed handle drag and 6 s of
playback (M1-10). Then every picture the scenario kept with a copy of its project is drawn again
through the film export (graph, painter, FFmpeg) and compared with what mpv showed: the whole canvas,
and the part the shape layer changes (export with the shape against export of the plain video). The
pointer is not moved.

    python -X utf8 scripts/verify_shape_layers_headed.py --output <a new folder under a tmp/ folder>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 12
AT_MS = 2000
PATH_KEY_MS = (1000, 3000, 2000)        # first key, second key, the moment between
TRIM_MS = (500, 4500)                   # 修剪结束 0 % and 100 %
TRIM_SHOTS_MS = (1000, 2500, 4000)
PLAIN_MS = sorted({AT_MS, PATH_KEY_MS[2], *TRIM_SHOTS_MS})


def fixture(data: Path, movie: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=SECONDS * 1000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '形状图层')])
    project.validate()
    project.video_tracks[0].locked = False
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=30.)
    project.validate()
    path = data / 'project' / 'shape-layers.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def region_facts(monitor, film, film_plain, monitor_plain):
    """The part of the picture the shape layer changes in the export (export against the export of the
    plain video): how close mpv's picture is to the export inside it, and outside it next to how close
    the plain video's two pictures are over the same part (mpv draws the plain video itself)."""
    in_film = np.abs(film - film_plain).max(axis=2) > 40
    gap, plain_gap = np.abs(monitor - film), np.abs(monitor_plain - film_plain)
    over, plain_over = gap.max(axis=2) > 40, plain_gap.max(axis=2) > 40
    outside = ~in_film
    return dict(changed_share_export=round(float(in_film.mean()), 4),
                mean_inside=round(float(gap[in_film].mean()), 2) if in_film.any() else None,
                share_inside_over_40=round(float(over[in_film].mean()), 4) if in_film.any() else None,
                mean_outside=round(float(gap[outside].mean()), 2) if outside.any() else None,
                share_outside_over_40=round(float(over[outside].mean()), 4) if outside.any() else None,
                plain_mean_outside=round(float(plain_gap[outside].mean()), 2) if outside.any() else None,
                plain_share_outside_over_40=round(float(plain_over[outside].mean()), 4) if outside.any() else None,
                # a see-through shape (光晕 at 35 %, 半透明) lets the video through, and mpv draws that part itself
                plain_mean_inside=round(float(plain_gap[in_film].mean()), 2) if in_film.any() else None,
                plain_share_inside_over_40=round(float(plain_over[in_film].mean()), 4) if in_film.any() else None)


def colour_at(film, box):
    """Median RGB of the export inside ``box`` (fractions of the picture)."""
    height, width = film.shape[:2]
    x0, y0, x1, y1 = (round(v * s) for v, s in zip(box, (width, height, width, height)))
    return [int(v) for v in np.median(film[y0:y1, x0:x1].reshape(-1, 3), axis=0)]


def main() -> int:
    from verify_crop_shapes_headed import compare, media, side_by_side
    from verify_overlay_playback_headed import launch
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--scratch', type=Path, help='where the test video and the run\'s data go (default: the temp folder)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=480)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or 'tmp' not in out.parts[:-1]:
        raise ValueError('A fresh output directory under a tmp/ folder is required')
    out.mkdir(parents=True)
    invoker = ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    base = (args.scratch or Path(tempfile.gettempdir()) / '2byteasr-shape-layers').resolve()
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
    (data / 'cases.json').write_text(json.dumps(dict(
        project=str(project), keep=str(keep), at_ms=AT_MS, plain_ms=PLAIN_MS, path_key_ms=list(PATH_KEY_MS),
        trim_ms=list(TRIM_MS), trim_shots_ms=list(TRIM_SHOTS_MS), play_from_ms=5500, play_s=6., star_ms=SECONDS * 1000,
        window=[int(v) for v in args.window.split('x')],
        sample_gui=bool(os.environ.get('TWOBYTEASR_SHAPE_AUDIT_SAMPLE'))), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('shape-layers', data, profile, project, out, tools, ffmpeg, scratch, args.timeout)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False, default=str)[:1500]}' if facts else ''))

    # The same frames from the film export, with the project as the scenario had it.
    from PIL import Image
    from twobyteasr.projects.studio_project import SubtitleProject, load_project
    from verify_layer3d_preview_headed import exported_frame
    compared, problems, plain_films, plain_monitors = {}, [], {}, {}

    def resized(picture, shape):
        image = Image.fromarray(picture.astype('uint8')) if isinstance(picture, np.ndarray) else Image.open(picture)
        return np.asarray(image.convert('RGB').resize((shape[1], shape[0]), Image.LANCZOS)).astype(int)
    for ms in PLAIN_MS:
        shown = out / f'00-plain-{ms}.png'
        if not shown.is_file() or f'00-plain-{ms}' not in result.get('shots', {}):
            continue
        folder = keep / f'plain-{ms}'
        folder.mkdir()
        picture = exported_frame(load_project(keep / project.name), ffmpeg, folder, ms)
        plain_films[ms] = out / f'00-plain-{ms}-export.png'
        shutil.copy2(picture, plain_films[ms])
        compared[f'00-plain-{ms}'], plain_monitors[ms], _film = compare(shown, result['shots'][f'00-plain-{ms}']['canvas'], picture)
    for row in result.get('exports') or []:
        name = row['name']
        try:
            payload = json.loads((out / row['project']).read_text('utf-8'))
            loaded = SubtitleProject.from_dict(payload)
            folder = keep / name
            folder.mkdir()
            picture = exported_frame(loaded, ffmpeg, folder, row['at_ms'])
            shutil.copy2(picture, out / f'{name}-export.png')
            facts, monitor, film = compare(out / row['shown'], row['canvas'], picture)
            side_by_side(monitor, film, out / f'{name}-preview-vs-export.png')
            if row['at_ms'] in plain_films:
                facts.update(region_facts(monitor, film, resized(plain_films[row['at_ms']], film.shape),
                                          resized(plain_monitors[row['at_ms']], film.shape)))
            if name == '01-rect':
                facts['export_centre_rgb'] = colour_at(film, (.47, .47, .53, .53))
                facts['monitor_centre_rgb'] = colour_at(monitor, (.47, .47, .53, .53))
            compared[name] = facts
        except Exception as error:  # noqa: BLE001
            problems.append(f'{name}: the export could not be compared ({error!r})')
    # The plain video is drawn by mpv itself (its own colour conversion: about 10 levels from the export on
    # this test video), a composed picture by the app, as in the export. So the whole canvas is measured
    # against that floor, and the shape layer's own part (where it changes the export) on its own.
    plain = [facts for key, facts in compared.items() if key.startswith('00-plain')]
    floor = max([facts['mean'] for facts in plain] or [0.])
    floor_share = max([facts['share_over_40'] for facts in plain] or [0.])
    for name, facts in compared.items():
        if name.startswith('00-plain'):
            continue
        if facts['mean'] > max(3., floor + 1.) or facts['share_over_40'] > max(.02, floor_share + .01):
            problems.append(f'{name}: monitor and export {facts["mean"]} apart ({facts["share_over_40"]:.1%} of pixels by more than 40)')
        if facts.get('changed_share_export') is None:
            problems.append(f'{name}: no plain export at {name} to find the shape layer\'s part')
            continue
        if facts['changed_share_export'] < .002:
            problems.append(f'{name}: the shape layer changed nothing in the export')
            continue
        if facts['mean_inside'] > max(8., facts['plain_mean_inside'] + 1.) or \
                facts['share_inside_over_40'] > max(.05, facts['plain_share_inside_over_40'] + .01):
            problems.append(f'{name}: inside the shape layer\'s part monitor and export are {facts["mean_inside"]} apart '
                            f'({facts["share_inside_over_40"]:.1%} by more than 40)')
        if facts['share_outside_over_40'] > max(.02, facts['plain_share_outside_over_40'] + .01) or \
                facts['mean_outside'] > max(3., facts['plain_mean_outside'] + 1.):
            problems.append(f'{name}: outside the shape layer\'s part monitor and export {facts["mean_outside"]} apart, '
                            f'{facts["share_outside_over_40"]:.1%} by more than 40 (plain video: {facts["plain_mean_outside"]}, '
                            f'{facts["plain_share_outside_over_40"]:.1%})')
    rect = compared.get('01-rect') or {}
    if rect:
        red = rect.get('export_centre_rgb') or [0, 0, 0]
        if not (red[0] > 200 and red[1] < 110 and red[2] < 100):
            problems.append(f'01-rect: the export\'s centre is not the red fill ({red})')
        if not .10 <= (rect.get('changed_share_export') or 0) <= .17:
            problems.append(f'01-rect: the rectangle covers {rect.get("changed_share_export")} of the picture (expected about 0.135)')
    shutil.rmtree(keep, ignore_errors=True)
    shutil.rmtree(data, ignore_errors=True)          # loading the project again wrote to the isolated profile
    (out / 'preview-vs-export.json').write_text(json.dumps(dict(compared=compared, problems=problems, floor=[floor, floor_share]),
                                                           ensure_ascii=False, indent=1), 'utf-8')
    print(json.dumps(dict(exit=code, passed=result['passed'], timing=result.get('timing'), preview_against_export=compared,
                          problems=problems, errors=[e[-2500:] for e in result['errors']]),
                     ensure_ascii=False, indent=1, default=str))
    expected = 1 + 6 + 1 + 1 + len(TRIM_SHOTS_MS) + 2      # + 06-neon, 06-drawon (step 2)
    return 0 if result['passed'] and code == 0 and not problems and len(compared) >= expected + len(PLAIN_MS) else 1


if __name__ == '__main__':
    raise SystemExit(main())
