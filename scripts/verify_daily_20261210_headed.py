"""Real-window check of the 2026-12-10 workbench batch (on top of the daily of 12-10 00:19, 4dc4a15f).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261210_audit.py`` on the 3D demo
scene (``twobyteasr/acceptance/layer3d_demo.py``, 1280x720) plus a sixth 3D card, 方向卡: the
changed modules import, the 3D engine loads, V1 hidden still plays the 3D layers, the colour scopes,
the 素材库 page and grids, the source monitor's transport, the transform card (方向, ×, 恢复默认值),
the parent chip, a picture file dropped on the timeline, the guided dividers, translation-only
subtitles and the Looks studio. Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261210_headed.py --output <project>/tmp/<new folder> --timeout 480
    python -X utf8 scripts/verify_daily_20261210_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from verify_caption_transform_keyframes_headed import main

FACING_CARD = '方向卡'


def _facing_card(path: Path, generated: Path, duration_ms: int) -> None:
    """Add 方向卡 to the saved demo: a 3D picture turned 30° about Y with 方向 alone (X / Y 旋转 and
    旋转 are 0 without keys), 位置 X keyed .30 -> .70 over the film, the commands the workbench uses."""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.timeline import layer3d, space_math, studio_media_pool as pool
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    project = load_project(path)
    before = {clip.id for track in project.video_tracks for clip in track.clips}
    tracks = {track.id for track in project.video_tracks}
    stack = QUndoStack()
    spec = GeneratorSpec('matte', '#2E7D32', '#A5D6A7', width=640, height=360, duration_ms=duration_ms)
    stack.push(CreateGeneratorCommand(project, spec, 0, '', directory=generated))
    track, clip = next((t, c) for t in project.video_tracks for c in t.clips if c.id not in before)
    if track.id not in tracks:
        track.name = FACING_CARD
    pool.update_video_clip_transform(project, track.id, clip.id,
                                     dict(position_x=.3, position_y=.78, scale_x=.2, scale_y=.2))
    space = layer3d.cleaned({'enabled': True, 'position_z': .2,
                             layer3d.ORIENTATION: list(space_math.from_euler(0., 30., 0.))})
    keys = {'position_x': [[0, .3, 'linear'], [duration_ms, .7, 'linear']]}
    pool.set_clip_effect_keys(project, track.id, clip.id, {layer3d.KEY: space, 'video_keyframes': keys})
    _picture_pair(project, path.parent, duration_ms)
    project.validate()
    save_project(project, path)


def _picture_pair(project, folder: Path, at: int) -> None:
    """After the film (V1 ends at ``at``): two PNG pictures in space, the child bound to the parent,
    turning and moving for 4 s. Nothing under them is a file mpv plays, so the canvas runs on its
    own clock there (``_clock_only``), the path 72af159d fixed (scripts/verify_parent3d_playback_headed.py)."""
    import math
    from PySide6.QtGui import QColor, QImage
    from twobyteasr.media.animated_gif import STILL_IMAGE_DURATION_MS, STILL_IMAGE_FPS
    from twobyteasr.timeline import layer3d, parenting, studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    length = 4000

    def turn_y(degrees):
        half = math.radians(degrees) / 2
        return [0., math.sin(half), 0., math.cos(half)]
    made = {}
    for name, colour, transform, video_keys, space in (
            ('图片父', '#ff00ff', dict(position_x=.35, position_y=.5, scale_x=.22, scale_y=.22),
             {'position_x': [[0, .35, 'linear'], [length, .6, 'linear']]},
             dict(enabled=True, keys=dict(orientation=[[0, turn_y(0.)], [length, turn_y(120.)]]))),
            ('图片子', '#00ffff', dict(position_x=.35, position_y=.22, scale_x=.12, scale_y=.12), {},
             dict(enabled=True, keys=dict(rotation_x=[[0, 0.], [length, 70.]])))):
        picture = folder / f'{name}.png'
        image = QImage(400, 400, QImage.Format.Format_ARGB32)
        image.fill(QColor(colour))
        image.save(str(picture))
        # Registered as the workbench registers a picture (5 s at 30 fps): one frame for the whole clip.
        asset = pool.add_media_asset(project, picture, fingerprint=f'daily-20261210-{name}',
                                     duration_ms=STILL_IMAGE_DURATION_MS,
                                     video_metadata=dict(has_video=True, width=400, height=400, fps=STILL_IMAGE_FPS),
                                     audio_metadata=dict(has_audio=False), materialize_audio=False)
        before = {clip.id for track in project.video_tracks for clip in track.clips}
        SourceInsertCommand(project, SourceSelection(asset.asset_id, 0, length, 'video'), at, 'new').redo()
        track, clip = next((t, c) for t in project.video_tracks for c in t.clips if c.id not in before)
        track.name = name
        if clip.timeline_out_ms - clip.timeline_in_ms < length:
            pool.trim_video_clip_edges(project, track.id, clip.id, timeline_out_ms=at + length)
        pool.update_video_clip_transform(project, track.id, clip.id, transform)
        effects = {layer3d.KEY: layer3d.cleaned(space)}
        if video_keys:
            effects['video_keyframes'] = video_keys
        pool.set_clip_effect_keys(project, track.id, clip.id, effects)
        made[name] = clip.id
    parenting.bind(project, made['图片子'], made['图片父'], at)


def _fixture(out: Path, tools: Path) -> Path:
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QGuiApplication
    from make_layer3d_demo import main_film
    from twobyteasr.acceptance import layer3d_demo
    _fixture.app = QGuiApplication.instance() or QGuiApplication(['verify'])
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261210'
    folder.mkdir(parents=True)
    size = 1280, 720
    film = main_film(ffmpeg, folder / 'backdrop.mp4', layer3d_demo.DURATION_MS // 1000, size)
    path, _made = layer3d_demo.build(folder, film, size=size)
    _facing_card(path, folder / 'generated', layer3d_demo.DURATION_MS)
    return path


def _data_on_drive_letter(argv):
    """Hand the app its data folder (still ``--output``/local and /roaming) by the drive letter it was given.

    The shared harness resolves ``--output``; on a mapped network drive (here Z:) that gives the
    share's own name, and the picture frame cache then cannot open: ``animated_gif`` opens its SQLite
    file by ``Path.as_uri()``, ``file://host/...`` for a share, and SQLite refuses that ("invalid uri
    authority"), so pictures never reach the playback compositor (``file:///Z:/...`` opens). On such
    a drive a source run also leaves out ``TWOBYTEASR_TEST_ROOT``, which would resolve the data folder
    again: like a packaged run it is isolated by LOCALAPPDATA / APPDATA / 2BYTEASR_USER_DATA_ROOT,
    and the harness has already pointed TEMP, USERPROFILE and the model caches into ``--output``."""
    raw = next((argv[i + 1] for i, a in enumerate(argv[:-1]) if a == '--output'),
               next((a.split('=', 1)[1] for a in argv if a.startswith('--output=')), None))
    if raw is None:
        return
    given = Path(os.path.abspath(raw))
    if str(given).startswith('\\') or not str(given.resolve()).startswith('\\'):
        return                                           # a local disk, or a share named directly
    import isolated_windows_desktop
    run = isolated_windows_desktop.run_on_desktop

    def by_drive_letter(command, *, env, output, **kwargs):
        env = dict(env)
        if env.pop('TWOBYTEASR_TEST_ROOT', None):        # source: its settings are under profile/
            settings = given / 'profile' / 'local' / '2ByteASR'
            if settings.is_dir() and not (given / 'local' / '2ByteASR').exists():
                shutil.copytree(settings, given / 'local' / '2ByteASR')
        env.update(LOCALAPPDATA=str(given / 'local'), APPDATA=str(given / 'roaming'),
                   **{'2BYTEASR_USER_DATA_ROOT': str(given / 'local')})
        return run(command, env=env, output=output, **kwargs)
    isolated_windows_desktop.run_on_desktop = by_drive_letter


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261210', _fixture, __doc__))
