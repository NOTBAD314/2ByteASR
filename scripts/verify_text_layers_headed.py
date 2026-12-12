"""Real-window check: text layers, the 「文字」 card and typing on the picture (2026-12-11, motion workbench M2).

Builds a project with one 1080p test video, starts the real app from this source tree on a private desktop with
an isolated data folder and runs the ``text-layers`` scenario (``twobyteasr/acceptance/text_layer_audit.py``).
Then every picture the scenario kept with a copy of its project is drawn again through the film export (graph,
painter, FFmpeg) and compared with what mpv showed: the whole canvas, and the part the title changes. The pointer
is not moved. ``TWOBYTEASR_GPU_ENGINE`` picks another build of the kernel.

    python -X utf8 scripts/verify_text_layers_headed.py --output <a new folder under a tmp/ folder>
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
AT_MS, LATE_MS = 2000, 5000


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
    parser.add_argument('--languages', default='', help='more languages to picture the card in, such as en,ja')
    parser.add_argument('--strings', type=Path, help='a batch for i18n_locales.py that is not in the catalogs yet')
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
    base = (args.scratch or Path(tempfile.gettempdir()) / '2byteasr-text-layers').resolve()
    scratch = base / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project = fixture(data, media(ffmpeg, base))
    keep = Path(tempfile.mkdtemp(prefix='export-', dir=scratch))      # ``launch`` deletes ``data`` when the app ends
    shutil.copy2(project, keep / project.name)
    batch = json.loads(args.strings.read_text('utf-8')) if args.strings else {}
    strings = {name: {source: pair[name] for source, pair in batch.items()} for name in ('en', 'ja')} if batch else {}
    (data / 'cases.json').write_text(json.dumps(dict(
        project=str(project), keep=str(keep), at_ms=AT_MS, late_ms=LATE_MS, plain_ms=[AT_MS, LATE_MS], play_s=5.,
        themes=args.themes.split(','), window=[int(v) for v in args.window.split('x')],
        languages=[name for name in args.languages.split(',') if name], strings=strings), ensure_ascii=False, indent=1), 'utf-8')
    more = {name: value for name, value in (('TWOBYTEASR_GPU_ENGINE', os.environ.get('TWOBYTEASR_GPU_ENGINE')),
                                            ('QT_SCALE_FACTOR', args.scale)) if value}
    if more:                               # ``launch`` starts the app without this process's TWOBYTEASR_ variables
        import isolated_windows_desktop as desktop
        run = desktop.run_on_desktop
        desktop.run_on_desktop = lambda command, *, env, **rest: run(command, env={**env, **more}, **rest)
    code = launch('text-layers', data, profile, project, out, tools, ffmpeg, scratch, args.timeout)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False, default=str)[:1800]}' if facts else ''))

    from PIL import Image
    from twobyteasr.projects.studio_project import SubtitleProject, load_project
    compared, problems, floor = {}, [], 0.

    def resized(picture, shape):
        image = Image.fromarray(picture.astype('uint8')) if isinstance(picture, np.ndarray) else Image.open(picture)
        return np.asarray(image.convert('RGB').resize((shape[1], shape[0]), Image.LANCZOS)).astype(int)

    def alike(shown, canvas, picture, bare):
        """``compare``, the title taken the preview's way: above 100 % interface scale the layers of a paused frame are
        painted in logical pixels and enlarged, while the video under them stays sharp. So only what the title changes
        (the film against ``bare``, the film without it) is softened."""
        facts, monitor, film = compare(shown, canvas, picture)
        if canvas[4] > 1:
            small = Image.fromarray(resized(film, (round(canvas[3]), round(canvas[2]))).astype('uint8'))
            soft = np.asarray(small.resize((monitor.shape[1], monitor.shape[0]), Image.BILINEAR)).astype(int)
            titled = np.abs(film - resized(bare, film.shape)).max(axis=2, keepdims=True) > 8
            film = np.where(titled, soft, film)
            gap = np.abs(monitor - film)
            facts.update(mean=round(float(gap.mean()), 2), share_over_40=round(float((gap.max(axis=2) > 40).mean()), 4))
        return facts, monitor, film
    rows = result.get('exports') or []
    for row in rows:
        name = row['name']
        try:
            folder = keep / name
            folder.mkdir()
            picture = exported_frame(SubtitleProject.from_dict(json.loads((out / row['project']).read_text('utf-8'))), ffmpeg, folder, row['at_ms'])
            (folder / 'plain').mkdir()              # the same moment without the title, through the same export
            bare = exported_frame(load_project(keep / project.name), ffmpeg, folder / 'plain', row['at_ms'])
            facts, monitor, film = alike(out / row['shown'], row['canvas'], picture, bare)
            side_by_side(monitor, film, out / f'{name}-preview-vs-export.png')
            shown = out / f'00-plain-{row["at_ms"]}.png'
            if shown.is_file():
                _facts, plain_monitor, _film = alike(shown, result['shots'][shown.stem]['canvas'], bare, bare)
                facts.update(region_facts(monitor, film, resized(bare, film.shape), resized(plain_monitor, film.shape)))
                if facts['mean_inside'] > max(8., facts['plain_mean_inside'] + 1.) or \
                        facts['share_inside_over_40'] > max(.05, facts['plain_share_inside_over_40'] + .01):
                    problems.append(f'{name}: on the title preview and export are {facts["mean_inside"]} apart ({facts["share_inside_over_40"]:.1%} over 40)')
                floor = max(floor, _facts['share_over_40'])
            else:                                   # no plain picture of this moment: the whole canvas, next to what the plain video differs by
                facts['changed_share_export'] = round(float((np.abs(film - resized(bare, film.shape)).max(axis=2) > 40).mean()), 4)
                if facts['share_over_40'] > max(.02, floor + .01):
                    problems.append(f'{name}: preview and export {facts["share_over_40"]:.1%} over 40')
            if facts['changed_share_export'] < .002:
                problems.append(f'{name}: the title changed nothing in the export')
            compared[name] = facts
        except Exception as error:  # noqa: BLE001
            problems.append(f'{name}: the export could not be compared ({error!r})')
    shutil.rmtree(keep, ignore_errors=True)
    shutil.rmtree(data, ignore_errors=True)          # loading the project again wrote to the isolated profile
    (out / 'preview-vs-export.json').write_text(json.dumps(dict(compared=compared, problems=problems), ensure_ascii=False, indent=1), 'utf-8')
    print(json.dumps(dict(exit=code, passed=result['passed'], kernel=result.get('kernel'), timing=result.get('timing'),
                          preview_against_export=compared, problems=problems, errors=[e[-2500:] for e in result['errors']]),
                     ensure_ascii=False, indent=1, default=str))
    return 0 if result['passed'] and code == 0 and not problems and len(compared) == len(rows) >= 5 else 1


if __name__ == '__main__':
    raise SystemExit(main())
