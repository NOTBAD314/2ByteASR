"""Real-window check: paint layers, the 「画笔」 card and drawing on the picture (2026-12-11, motion workbench M3).

Builds a project with one 1080p test video, starts the real app from this source tree on a private desktop with
an isolated data folder and runs the ``paint-layers`` scenario (``twobyteasr/acceptance/paint_layer_audit.py``):
made-up tablet events and mouse events drawing, paused and playing. Then every picture the scenario kept with a
copy of its project is drawn again through the film export and compared with what mpv showed; the frame-by-frame
one was drawn with the onion skin on, and the export must not have it. The pointer is not moved.

``--adapter`` gives this run's player another graphics adapter (``Microsoft Basic Render Driver``, ...) when the
machine's driver is ill; the app's own choice does not change.

    python -X utf8 scripts/verify_paint_layers_headed.py --output <a new folder under a tmp/ folder>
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
AT_MS = 2000
PLAIN_MS = [AT_MS, AT_MS + 900, AT_MS + 400]      # every moment a drawing is compared at, without it


def main() -> int:
    from verify_crop_shapes_headed import compare, media, side_by_side
    from verify_layer3d_preview_headed import exported_frame
    from verify_overlay_playback_headed import launch
    from verify_shape_layers_headed import fixture, region_facts
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--scratch', type=Path, help='where the test video and the run\'s data go (default: the temp folder)')
    parser.add_argument('--window', default='1600x1000')
    parser.add_argument('--themes', default='plum,warm')
    parser.add_argument('--film', type=Path, help='a video for pictures to show people (default: a test pattern)')
    parser.add_argument('--adapter', default='', help='--d3d11-adapter for the player of this run')
    parser.add_argument('--scale', default='', help='the interface scale Windows would give the window, such as 1.5')
    parser.add_argument('--timeout', type=int, default=480)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or 'tmp' not in out.parts[:-1]:
        raise ValueError('A fresh output directory under a tmp/ folder is required')
    out.mkdir(parents=True)
    invoker = ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    base = (args.scratch or Path(tempfile.gettempdir()) / '2byteasr-paint-layers').resolve()
    scratch = base / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project = fixture(data, args.film or media(ffmpeg, base))
    keep = Path(tempfile.mkdtemp(prefix='export-', dir=scratch))      # ``launch`` deletes ``data`` when the app ends
    shutil.copy2(project, keep / project.name)
    (data / 'cases.json').write_text(json.dumps(dict(
        project=str(project), keep=str(keep), at_ms=AT_MS, plain_ms=PLAIN_MS, adapter=args.adapter,
        themes=args.themes.split(','), window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    more = {name: value for name, value in (('TWOBYTEASR_GPU_ENGINE', os.environ.get('TWOBYTEASR_GPU_ENGINE')),
                                            ('TWOBYTEASR_STALL_SAMPLE_MS', os.environ.get('TWOBYTEASR_STALL_SAMPLE_MS')),
                                            ('QT_SCALE_FACTOR', args.scale)) if value}
    if more:                               # ``launch`` starts the app without this process's TWOBYTEASR_ variables
        import isolated_windows_desktop as desktop
        run = desktop.run_on_desktop
        desktop.run_on_desktop = lambda command, *, env, **rest: run(command, env={**env, **more}, **rest)
    code = launch('paint-layers', data, profile, project, out, tools, ffmpeg, scratch, args.timeout)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False, default=str)[:1800]}' if facts else ''))

    from PIL import Image
    from twobyteasr.playback import paint_store
    from twobyteasr.projects.studio_project import SubtitleProject, load_project
    if (keep / 'paints').is_dir():
        shutil.copytree(keep / 'paints', paint_store.library_root(), dirs_exist_ok=True)
    compared, problems, floor = {}, [], 0.

    def resized(picture, shape):
        image = Image.fromarray(picture.astype('uint8')) if isinstance(picture, np.ndarray) else Image.open(picture)
        return np.asarray(image.convert('RGB').resize((shape[1], shape[0]), Image.LANCZOS)).astype(int)
    for row in result.get('exports') or []:
        name = row['name']
        try:
            folder = keep / name
            folder.mkdir()
            picture = exported_frame(SubtitleProject.from_dict(json.loads((out / row['project']).read_text('utf-8'))), ffmpeg, folder, row['at_ms'])
            (folder / 'plain').mkdir()              # the same moment without the drawing, through the same export
            bare = exported_frame(load_project(keep / project.name), ffmpeg, folder / 'plain', row['at_ms'])
            facts, monitor, film = compare(out / row['shown'], row['canvas'], picture)
            side_by_side(monitor, film, out / f'{name}-preview-vs-export.png')
            shown = out / f'00-plain-{row["at_ms"]}.png'
            if shown.is_file():
                _facts, plain_monitor, _film = compare(shown, result['shots'][shown.stem]['canvas'], bare)
                facts.update(region_facts(monitor, film, resized(bare, film.shape), resized(plain_monitor, film.shape)))
                if facts['mean_inside'] > max(8., facts['plain_mean_inside'] + 1.) or \
                        facts['share_inside_over_40'] > max(.05, facts['plain_share_inside_over_40'] + .01):
                    problems.append(f'{name}: on the drawing preview and export are {facts["mean_inside"]} apart ({facts["share_inside_over_40"]:.1%} over 40)')
                floor = max(floor, _facts['share_over_40'])
            else:                                   # no plain picture of this moment: the whole canvas, next to what the plain video differs by
                facts['changed_share_export'] = round(float((np.abs(film - resized(bare, film.shape)).max(axis=2) > 40).mean()), 4)
                if facts['share_over_40'] > max(.02, floor + .01):
                    problems.append(f'{name}: preview and export {facts["share_over_40"]:.1%} over 40')
            if facts['changed_share_export'] < .002:
                problems.append(f'{name}: the drawing changed nothing in the export')
            compared[name] = facts
        except Exception as error:  # noqa: BLE001
            problems.append(f'{name}: the export could not be compared ({error!r})')
    shutil.rmtree(keep, ignore_errors=True)
    shutil.rmtree(data, ignore_errors=True)          # loading the project again wrote to the isolated profile
    (out / 'preview-vs-export.json').write_text(json.dumps(dict(compared=compared, problems=problems), ensure_ascii=False, indent=1), 'utf-8')
    print(json.dumps(dict(exit=code, passed=result['passed'], kernel=result.get('kernel'), timing=result.get('timing'),
                          preview_against_export=compared, problems=problems, errors=[e[-2500:] for e in result['errors']]),
                     ensure_ascii=False, indent=1, default=str))
    return 0 if result['passed'] and code == 0 and not problems and len(compared) == 4 else 1


if __name__ == '__main__':
    raise SystemExit(main())
