"""Real-window benchmark of playback with picture effects, transitions and caption motions (2026-12-09).

Builds a 1080p60 project (one case after another on V1), starts the real app from this source tree
on a private desktop with an isolated data folder and runs the ``effect-playback`` scenario
(``twobyteasr/acceptance/effect_playback_audit.py``): each case plays at 1.0x and the speed, the
pictures per second, composition p50 / p95 and the audio-to-picture difference at the end are
written down. Offline; nothing is read from or written to the real user data.

    python -X utf8 scripts/verify_effect_playback_headed.py --output <project>/tmp/<task>/<new folder>
    ... --cases wave_warp,captions_letters --seconds 10 --profile
    ... --exe <a packaged 2ByteASR.exe>   (the same scenario in the package instead of this tree)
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
CASE_MS = 14_000
TRANSITIONS = ('impact_whip', 'spin_3d', 'blur_dissolve', 'impact_glitch', 'radial_wipe', 'liquid')
LETTERS = dict(entry=dict(type='char_wave'), exit=dict(type='char_drop_out'), loop=dict(type='loop_wave'))
LINE = dict(entry=dict(type='jelly_in'), exit=dict(type='soft_fade'), loop=dict(type='loop_float'))
# 2026-12-09: the new 画面效果, 过渡 and 字幕入场 together.
NEW_TRANSITIONS = ('turbulent_dissolve', 'film_burn', 'iris_punch', 'rgb_whip', 'blinds_switch', 'elastic_zoom_cut')
NEW_LETTERS = dict(entry=dict(type='char_bounce'), exit=dict(type='char_drop_out'), loop=dict(type='loop_wave'))
NEW_LINE = dict(entry=dict(type='glitch_tear_in'), exit=dict(type='soft_fade'), loop=dict(type='loop_float'))
# name, effects on the clip, cut every 2 s with transitions, caption motion, open tool panel
CASES = [
    ('plain', (), False, None, 'video'),
    ('gaussian_blur', ('gaussian_blur',), False, None, 'video'),
    ('wave_warp', ('wave_warp',), False, None, 'video'),
    ('vhs', ('vhs',), False, None, 'video'),
    ('stack_of_three', ('teal_orange', 'bloom', 'film_grain'), False, None, 'video'),
    ('stack_library_open', ('teal_orange', 'bloom', 'film_grain'), False, None, 'fx'),
    ('transitions', (), True, None, 'video'),
    ('captions_line', (), False, LINE, 'video'),
    ('captions_letters', (), False, LETTERS, 'video'),
    ('captions_motion_page', (), False, LETTERS, 'motion'),
    ('everything', ('wave_warp', 'bloom'), True, LETTERS, 'video'),
    ('new_everything', ('turbulent_displace', 'wave_warp_pro'), NEW_TRANSITIONS, NEW_LETTERS, 'video'),
    ('new_effects', ('glow_pro', 'edge_glow', 'old_film'), False, NEW_LINE, 'video'),
]


def media(ffmpeg: Path, seconds: int) -> Path:
    """1080p60 with sound on the local disk (kept between runs: the bytes never change)."""
    target = Path(tempfile.gettempdir()) / '2byteasr-effect-playback' / f'v1-{seconds}s.mp4'
    if target.is_file():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix('.partial.mp4')
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r=60:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}', '-c:v', 'libx264', '-preset', 'veryfast',
                    '-b:v', '12M', '-g', '120', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(partial)],
                   check=True, timeout=400, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    partial.replace(target)
    return target


def fixture(data: Path, ffmpeg: Path, chapter_bar: bool = False, chapter_look: str = '') -> Path:
    from twobyteasr.caption_style.effect_dsl import validate_effect
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_edit_sequence as seq, studio_media_pool as pool
    from twobyteasr.timeline.studio_transitions import KEY, set_transition
    total = CASE_MS * len(CASES) + 4000
    source = media(ffmpeg, total // 1000)
    cues, effects = [], {}
    for index, (name, _fx, _cut, motion, _panel) in enumerate(CASES):
        if motion:
            effects[name] = validate_effect(dict(motion, motion_override=True))
        for step in range(0, CASE_MS - 1000, 2000):
            at = index * CASE_MS + step + 100
            cues.append(StudioCue(f'{name}-{step}', at, at + 1800, f'第 {step // 2000 + 1} 句，画面和字幕要一起走', 'S00',
                                  effect_id=name if motion else 'none'))
    project = SubtitleProject(StudioMedia(str(source), duration_ms=total, width=1920, height=1080), cues=cues)
    project.effects.update(effects)
    project.validate()
    project.video_tracks[0].locked = False
    sequence = seq.ensure_edit_sequence(project)
    for index, (_name, _fx, cut, _motion, _panel) in enumerate(CASES):
        for at in (range(index * CASE_MS, (index + 1) * CASE_MS, 2000) if cut else (index * CASE_MS,)):
            sequence = seq.split_at_playhead(sequence, at)
    sequence = seq.split_at_playhead(sequence, len(CASES) * CASE_MS)
    seq.replace_runtime_sequence(project, sequence)
    pool.sync_primary_video_track_from_sequence(project, sequence)
    track = project.video_tracks[0]
    looks = {index: iter((cut if isinstance(cut, tuple) else TRANSITIONS) * 8)
             for index, (_name, _fx, cut, _motion, _panel) in enumerate(CASES)}
    for position, clip in enumerate(track.clips):
        index = clip.timeline_in_ms // CASE_MS
        if index >= len(CASES):
            continue
        _name, fx, cut, _motion, _panel = CASES[index]
        if fx:
            clip.effects = dict(clip.effects or {}, fxStack=[dict(instance=f'{clip.id}-{i}', id=key, params={}, keyframes={})
                                                            for i, key in enumerate(fx)])
        if cut and clip.timeline_in_ms % CASE_MS:
            look = dict(id=next(looks[index]), params={})
            record = set_transition(project, 'video', track.id, track.clips[position - 1].id, clip.id, 'seam', 1000)
            stored = next(r for r in project.studio_state[KEY] if r['id'] == record['id'])
            stored['look'] = look
    if chapter_bar:
        # 章节进度条 (2026-12-09): one chapter per case, glass plate, titles above, a glowing dot.
        project.studio_state['chapter_bar'] = dict(
            enabled=True, plate='glass', title_mode='above', playhead='dot', played_end='#7ef9ff',
            chapters=[dict(id=f'case{index}', start_ms=index * CASE_MS, end_ms=(index + 1) * CASE_MS, title=name)
                      for index, (name, *_rest) in enumerate(CASES)])
        if chapter_look:
            # A whole built-in look (2026-12-09): played with it on, to measure the playback speed.
            from twobyteasr.playback.chapter_bar_looks import builtin
            project.studio_state['chapter_bar'].update(builtin(chapter_look))
    project.validate()
    path = data / 'project' / 'effect-playback.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def windows(index, fx, cut):
    """The media time (ms) of a case whose pictures the app itself has to compose."""
    low = index * CASE_MS
    if fx:
        return [[low, low + CASE_MS]]
    return [[at - 500, at + 500] for at in range(low + 2000, low + CASE_MS, 2000)] if cut else []


def main() -> int:
    from verify_smooth_dialogs_bunny_headed import SETTINGS, _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--cases', default='', help='comma-separated names; default: all')
    parser.add_argument('--seconds', type=float, default=10.)
    parser.add_argument('--window', default='1920x1080')
    parser.add_argument('--profile', action='store_true', help='also sample where the threads spend their time')
    parser.add_argument('--timeout', type=int, default=420)
    parser.add_argument('--chapter-bar', action='store_true', help='turn the 章节进度条 on and take pictures of its card and window')
    parser.add_argument('--chapter-look', default='', help='play with this built-in 章节进度条 look on (implies --chapter-bar)')
    parser.add_argument('--chapter-looks', action='store_true',
                        help='click looks, AI 设计 (model stubbed) and 存为我的外观 in the window; pictures of each')
    parser.add_argument('--new-cards', action='store_true', help='take pictures of the 2026-12-09 cards on the 动效 pages')
    parser.add_argument('--media-pool', action='store_true', help='take pictures of the 素材库 grid at three panel widths')
    parser.add_argument('--motion-split', action='store_true',
                        help='drag the 变换页 divider, then start the app again and take a picture of what held')
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    parser.add_argument('--favourites', action='store_true',
                        help='star and customise cards, then start the app again and take pictures of what held')
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    # The app writes every picture it hands to mpv into its data folder: keep that on the local disk
    # (the project's tmp/ may be a network share, which a user's %LOCALAPPDATA% never is).
    scratch = Path(tempfile.gettempdir()) / '2byteasr-effect-playback' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    args.chapter_bar = args.chapter_bar or bool(args.chapter_look) or args.chapter_looks
    project = fixture(data, ffmpeg, args.chapter_bar, args.chapter_look)
    wanted = [name for name in args.cases.split(',') if name]
    cases = [dict(name=name, panel=panel, start_ms=index * CASE_MS + 600, seconds=min(args.seconds, CASE_MS / 1000 - 2.5), shot=True,
                  windows=windows(index, fx or args.chapter_bar, cut))
             for index, (name, fx, cut, _motion, panel) in enumerate(CASES) if not wanted or name in wanted]
    shots = ((['chapter_bar'] if args.chapter_bar and not args.chapter_looks else [])
             + (['chapter_looks'] if args.chapter_looks else []) + (['favourites'] if args.favourites else [])
             + (['new_cards'] if args.new_cards else []) + (['media_pool'] if args.media_pool else [])
             + (['motion_split'] if args.motion_split else []))
    (data / 'cases.json').write_text(json.dumps(dict(project=str(project), cases=cases, profile=args.profile,
        ui_shots=shots, window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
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
               TWOBYTEASR_ACCEPTANCE_DIR=str(data), TWOBYTEASR_ACCEPTANCE_SCENARIO='effect-playback',
               TWOBYTEASR_INVOKER_CWD=str(scratch.parent), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    command, cwd = [sys.executable, '-B', str(ROOT / 'quick_start.py')], ROOT
    if args.exe is not None:                           # a package isolates with 2BYTEASR_USER_DATA_ROOT
        command, cwd = [str(args.exe.resolve())], args.exe.resolve().parent
        env.pop('TWOBYTEASR_TEST_ROOT', None)
        (local / '2ByteASR').mkdir()
        (local / '2ByteASR' / settings.name).write_text(settings.read_text('utf-8'), 'utf-8')
    from isolated_windows_desktop import run_on_desktop
    try:
        code = run_on_desktop(command, cwd=cwd, env=env,
                              output=out / 'process', timeout=args.timeout)
        if args.favourites or args.motion_split:
            # A second start with the same profile: the stars, custom cards and divider must still be there.
            for item in data.iterdir():
                if item.suffix in ('.json', '.png'):
                    shutil.copy2(item, out / item.name)
            (data / 'result.json').unlink(missing_ok=True)
            (data / 'cases.json').write_text(json.dumps(dict(project=str(project), cases=[], profile=False,
                ui_shots=(['favourites_restart'] if args.favourites else [])
                + (['motion_split_restart'] if args.motion_split else []),
                window=[int(v) for v in args.window.split('x')]),
                ensure_ascii=False, indent=1), 'utf-8')
            again = run_on_desktop(command, cwd=cwd, env=env,
                                   output=out / 'process-restart', timeout=args.timeout)
            restarted = data / 'result.json'
            if restarted.exists():
                shutil.move(str(restarted), str(out / 'result-restart.json'))
            print('restart exit', again)
    finally:
        for item in data.iterdir():
            if item.suffix in ('.json', '.png'):
                shutil.copy2(item, out / item.name)
        shutil.rmtree(data, ignore_errors=True)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], cases=[])
    show = lambda value, key='p95': '-' if not value else f"{value['p50']:g}/{value[key]:g}"  # noqa: E731
    age = lambda value: '-' if not value else f"{value['p50']:.0f}/{value['p95']:.0f}/{value['max']:.0f}"  # noqa: E731
    print(f"{'case':22}{'speed':>7}{'fps':>6}{'compose p50/p95':>18}{'age p50/p95/max':>19}{'end a-v':>9}"
          f"{'cap fps':>8}{'cap lag':>13}{'gui p95/max':>14}")
    for row in result['cases']:
        gui = row.get('gui_gap_ms') or {}
        print(f"{row['name']:22}{row.get('picture_speed') or row.get('clock_speed') or 0:>7.3f}{row.get('picture_fps', 0):>6}"
              f"{show(row.get('compose_ms')):>18}{age(row.get('picture_age_ms')):>19}{row.get('end_av_ms') or 0:>9}"
              f"{row.get('caption_fps') or 0:>8}{show(row.get('caption_lag_ms')):>13}{gui.get('p95', 0):>7}/{gui.get('max', 0)}")
    print(json.dumps(dict(exit=code, passed=result['passed'], shutdown=result.get('gui_shutdown'), canvas=result.get('canvas'),
                          frozen=result.get('frozen'), executable=result.get('executable'),
                          errors=[e[-1500:] for e in result['errors']]), ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
