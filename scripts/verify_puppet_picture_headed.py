"""Real-window check: a clip bound to a puppet shows the engine's picture in the Studio (M1.2 task 6, 2026-12-10).

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_puppet_picture_headed.py

Builds the puppet core pack with scripts/build_puppet_pack.py (its local lock override, so no
network), then starts a Studio page from this source tree once per phase, each time on a private Windows
desktop (``scripts/isolated_windows_desktop.run_on_desktop``) with its own data, model and settings
folders under ``<--out>/../runs/<time>/``. The user's desktop, mouse and keyboard are never touched:
seeking, playing and the colour page are driven through the page's own methods and Qt events.

The project is made by the script: a generated 1080p film (30 fps, 3 s) on V1 and a second generated
1080p film on V2, bound to a hand-made puppet (768 x 432 texture, a generated mesh of about 2000
triangles, a fixed pin and a position pin keyed between 400 and 2400 ms with an eased segment). The
puppet is bound to the V2 clip, not to the V1 film: the primary film is played by mpv directly and
never goes through the picture hooks, so a puppet on it would never show (docs/architecture/puppet.md).

  drawn    The pack installed. Opening the project: the first paused picture may show the source while
           the engine starts and repaints to the puppet by itself (time reported). Paused at 400, 1400
           and 2400 ms the preview shows the deformed puppet; about two seconds of playback show puppet
           frames (frames that fell back to the source counted); the colour page's snapshot shows the
           puppet; an export of 1.0-2.0 s decodes to the puppet. No Node process is left once the window
           is closed and the script has called ``picture.close_all()`` (the app calls it only at exit).
  sway     The pack installed; the same project, except that the puppet has three more position pins
           below the red block and a sway chain over the four (preset long_hair), and the clip's keys
           move the root handle (root.x, root.rotation, 0 to 2.8 s) instead of the position pin. About
           two seconds of playback show the chain's swaying frames while the root moves, not the same
           pose without the chain; paused after seeking back to a frame that was played (about 1.1 s,
           neither a frame the engine kept a state for nor the one after), the engine catches up to it
           and the view equals the frame decoded from an export of 0-2 s at that time; the app started
           one engine per lane it used (preview, export), never more at once, and none is left as above.
  missing  The same project with the pack offered but not installed: the preview shows the source
           picture, no Node process starts and no message window opens.

Measurements, only when --phases names them (a phase may be named more than once):

  jump     The sway puppet on two flat-colour films of 610 s, its root keyed to the end (SWAY_KEYS every
           3 s). For frames 1,801 and 17,999 (not multiples of 30: the engine keeps a state every 30
           frames): 'cold', the script closes the picture lanes, the paused preview draws frame 0 with a
           new engine, then the page seeks to the frame; 'again', a seek to frame 0 and back. Each prints
           the time from the seek to the hook's first picture there (the source while the engine catches
           up) and to the puppet, and the engine requests between (from which frame, how many poses).
  pace-chain, pace-unchained
           The sway puppet, or the same document without its chain (same pins, same root keys), on 8 s
           films: PACE_PLAY_S of playback, pictures per second, the hook's and the painter's medians and
           the engine's own reply time. Name them alternately to compare like with like.

"Shows the puppet" is measured against a reference: a third engine process asked directly for the
pose ``engine_renderer.pose_at`` gives, its frame put in the project in place of the puppet clip's
picture and drawn by the export painter (``effect_still``) at the compared picture's size. The
comparison covers the puppet's own pixels: where the reference frame is opaque (its alpha, scaled to
the compared size) and the reference project differs from the same project showing the source
picture. The V2 film is opaque over the whole frame, so outside the puppet the two projects differ
only because V1 shows through around the puppet; those pixels are left out. On the puppet's pixels
the compared picture must be within TOLERANCE (mean, of 255) of the reference and at least SOURCE_GAP
away from the source picture there, and, where the pose moved the puppet, SOURCE_GAP away from the
rest pose. TOLERANCE allows the preview's scaling: the preview's engine draws the stage at the size
the preview decodes the clip (the hook's size, below 1920 x 1080), the reference at 1920 x 1080, and
both are then scaled to the monitor by different painters (and, for the window picture, by mpv).
Without the pack the window and the raster are compared the same way with the source picture's
project (within TOLERANCE over the canvas) and must be SOURCE_GAP away from the film alone (V1
without the clip), so a clip that drew nothing cannot pass for the source.

With the chain, the third engine draws each compared frame twice: with ``sim`` from frame 0 (the
poses ``pose_at`` gives for every frame up to it), the swaying frame, and with that frame's pose alone,
which simulates no chain: the same pose without the sway. The chain's own pixels are where the two
references' projects differ (sum of |RGB| above 60); there a picture must be within TOLERANCE of the
swaying reference and SOURCE_GAP away from the one without the chain, on at least CHAIN_PIXELS pixels.
The paused view after the seek is compared with the exported frame scaled to the view's size, on the
puppet's own pixels as above.

No check can pass on a step that did not run: each needs evidence that the thing it judges happened
(hook calls counted, frames compared, the engine's Node process seen starting, the message watch
seeing a probe window); the observers run for the whole phase, not as one late look.

Prints ``PASS|FAIL <check>`` per check and ``INFO`` lines with the measurements, saves PNGs into --out
and exits 0 only when every check passed. The whole run is limited to --timeout seconds (at most
570); a child still running then is ended with its process tree. --phases picks phases and their order.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT
DEFAULT_OUT = CHECKOUT / 'tmp' / 'verify_puppet_picture_headed'
CORE = 'puppet-core-pack'
LOCK_ENV = 'TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK'
PHASES = ('drawn', 'sway', 'missing')
MEASURES = ('jump', 'pace-chain', 'pace-unchained')     # run only when --phases names them
SIZE = 1920, 1080
FPS = 30
TEXTURE = 768, 432                  # stage 1152 x 648 (margin 0.25): 16:9 like the clip
TIP, BASE = (600, 140), (150, 330)  # the position pin (red block) and the fixed pin (blue block)
KEYS = {'pin:tip.x': [[400, 560, 'ease-in-out'], [2400, 700, 'linear']],
        'pin:tip.y': [[400, 180, 'linear'], [2400, 60, 'linear']]}
TIMES = (400, 1400, 2400)           # first key, mid-segment, last key
TOLERANCE = 4.0
SOURCE_GAP = 25.0
REST = {'root': {'x': 0., 'y': 0., 'rotation': 0., 'scale': 1.}, 'pins': {}}
CHAIN = (('h1', (600, 210)), ('h2', (600, 280)), ('h3', (600, 350)))     # below the red block; 'tip' is the root
SWAY_PRESET = 'long_hair'
SWAY_KEYS = {'root.x': [[0, 0, 'linear'], [500, 60, 'ease-in-out'], [1000, -40, 'ease-in-out'], [1600, 50, 'ease-in-out'],
                        [2200, -30, 'ease-in-out'], [2800, 0, 'linear']],
             'root.rotation': [[0, 0, 'linear'], [700, 8, 'ease-in-out'], [1400, -6, 'ease-in-out'], [2100, 6, 'ease-in-out'],
                               [2800, 0, 'linear']]}
SWAY_PERIOD_MS = 3000               # a longer clip repeats SWAY_KEYS every 3 s: its root moves to the end
SWAY_BACK_MS = 1100                 # the sway phase seeks back to the played frame nearest this
CHAIN_PIXELS = 300                  # the least of the chain's own pixels a sway comparison counts on
JUMP_SECONDS = 610                  # the jump measurement's clip: frames 0..18300
JUMP_FRAMES = (1801, 17999)         # not multiples of 30: the engine keeps a state every 30 frames
PACE_SECONDS, PACE_PLAY_S = 8.0, 6.0    # the pace measurement's clip, and how long it plays


# ---------------------------------------------------------------- media and puppet

def write_film(path: Path, kind: str, seconds: float = 3.0) -> Path:
    """A 1080p ffv1 film at 30 fps, no alpha. ``background`` (V1): a dark ramp with a white block that
    walks right. ``clip`` (V2, the clip bound to the puppet): a bright ramp, a yellow block with a
    magenta corner top left, a green block bottom right and a cyan block that walks down."""
    import av
    import numpy as np
    width, height = SIZE
    x, y = np.meshgrid(np.linspace(0, 1, width, dtype=np.float32), np.linspace(0, 1, height, dtype=np.float32))
    if kind == 'background':
        base = np.stack([30 + 60 * x, 50 + 60 * y, 90 + 40 * x * y], -1).astype(np.uint8)
    else:
        base = np.stack([60 + 150 * x, 30 + 70 * y, 210 - 150 * x * y], -1).astype(np.uint8)
        base[height // 8:height * 3 // 8, width // 8:width * 3 // 8] = (250, 230, 40)
        base[height // 8:height // 4, width // 8:width // 5] = (200, 30, 160)
        base[height * 5 // 8:height * 7 // 8, width * 5 // 8:width * 7 // 8] = (0, 255, 0)
    with av.open(str(path), 'w') as output:
        stream = output.add_stream('ffv1', rate=FPS)
        stream.width, stream.height, stream.pix_fmt = width, height, 'bgr0'
        for index in range(int(seconds * FPS)):
            rgb = base.copy()
            if kind == 'background':
                rgb[800:900, 100 + index * 12:260 + index * 12] = (230, 230, 230)
            else:
                rgb[100 + index * 9:200 + index * 9, 1500:1600] = (20, 230, 230)
            output.mux(stream.encode(av.VideoFrame.from_ndarray(rgb, format='rgb24')))
        output.mux(stream.encode())
    return path


def write_long_film(path: Path, colour: str, seconds: float) -> Path:
    """A 1080p H.264 film at 30 fps of one flat colour, every frame a key frame (a seek decodes one
    frame, so a jump's time is the puppet's, not the decoder's)."""
    from twobyteasr.system.platform_media import ffmpeg_tool
    subprocess.run([str(ffmpeg_tool()), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    f'color=c={colour}:s={SIZE[0]}x{SIZE[1]}:r={FPS}:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-g', '1', '-pix_fmt', 'yuv420p', str(path)], check=True, capture_output=True, timeout=240,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


def sway_keys(seconds: float) -> dict:
    """``SWAY_KEYS`` repeated every SWAY_PERIOD_MS over ``seconds``."""
    keys = {channel: [] for channel in SWAY_KEYS}
    for offset in range(0, max(1, round(seconds * 1000)), SWAY_PERIOD_MS):
        for channel, points in SWAY_KEYS.items():
            keys[channel] += [[offset + at, value, curve] for at, value, curve in points]
    return keys


def texture_png() -> bytes:
    """768 x 432 RGBA: transparent 24 px margin; a colour ramp, a yellow L, a red block at the position
    pin and a blue block at the fixed pin."""
    import io
    import numpy as np
    from PIL import Image
    width, height = TEXTURE
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    rgba = np.stack([90 + 140 * x, 70 + 130 * y, 200 - 120 * x * y, np.full_like(x, 255)], -1).astype(np.uint8)
    rgba[50:90, 50:260] = rgba[50:250, 50:90] = (250, 220, 40, 255)
    rgba[TIP[1] - 30:TIP[1] + 30, TIP[0] - 30:TIP[0] + 30] = (230, 20, 20, 255)
    rgba[BASE[1] - 30:BASE[1] + 30, BASE[0] - 30:BASE[0] + 30] = (20, 40, 230, 255)
    rgba[:24], rgba[-24:], rgba[:, :24], rgba[:, -24:] = 0, 0, 0, 0
    buffer = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(buffer, format='PNG')
    return buffer.getvalue()


PUPPETS = ('pin', 'chain', 'unchained')


def make_project(folder: Path, *, puppet: str = 'pin', seconds: float = 3.0) -> tuple[Path, str, dict, str]:
    """The background film on V1, a second generated film on V2 bound to the puppet; returns (project
    file, document sha, binding, the V2 clip's id). ``puppet``: 'pin', the position pin keyed (KEYS);
    'chain', three more position pins and the sway chain over the four, the root handle keyed
    (``sway_keys``); 'unchained', that document without its chain, keyed the same. Longer than 10 s: two
    flat-colour films."""
    assert puppet in PUPPETS, puppet
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.puppet import store
    from twobyteasr.puppet.document import new_document
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    folder.mkdir(parents=True, exist_ok=True)
    if seconds > 10:
        film = write_long_film(folder / 'film.mp4', '0x3c5a78', seconds)
        bound_film = write_long_film(folder / 'clip.mp4', '0xb48c50', seconds)
    else:
        film = write_film(folder / 'film.mkv', 'background', seconds)
        bound_film = write_film(folder / 'clip.mkv', 'clip', seconds)
    duration = round(seconds * 1000)
    texture = store.put_texture(texture_png())
    document = new_document(puppet_id='p-headed', name='验收木偶', width=TEXTURE[0], height=TEXTURE[1], texture_sha=texture)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 16, 'simplify': 1}}]
    document['pins'] = [{'id': 'tip', 'mesh': 'm0', 'position': list(TIP), 'kind': 'position'},
                        {'id': 'base', 'mesh': 'm0', 'position': list(BASE), 'kind': 'fixed'}]
    if puppet != 'pin':
        document['pins'] += [{'id': name, 'mesh': 'm0', 'position': list(at), 'kind': 'position'} for name, at in CHAIN]
    if puppet == 'chain':
        document['chains'] = [{'id': 'hair', 'name': '头发', 'kind': 'pins', 'nodes': ['tip', *(name for name, _ in CHAIN)],
                               'preset': SWAY_PRESET, 'seed': 7}]
    sha = store.put_document(document)
    project = SubtitleProject(media=StudioMedia(str(film), film.name, duration, 'puppet-picture', width=SIZE[0], height=SIZE[1]),
                              cues=[])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    asset = pool.add_media_asset(project, bound_film, fingerprint='puppet-source', duration_ms=duration,
                                 video_metadata=dict(has_video=True, width=SIZE[0], height=SIZE[1], fps=float(FPS)),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    SourceInsertCommand(project, SourceSelection(asset.asset_id, 0, duration, 'video'), 0, 'new').redo()
    binding = {'id': 'p-headed', 'doc': sha, 'fps': float(FPS), 'keys': KEYS if puppet == 'pin' else sway_keys(seconds)}
    clip = next(c for t in project.video_tracks for c in t.clips if c.asset_id == asset.asset_id)
    clip.effects = dict(clip.effects or {}, puppet=json.loads(json.dumps(binding)))
    project.validate()
    return save_project(project, folder / 'puppet-picture.2byteproj'), sha, binding, str(clip.id)


# ---------------------------------------------------------------- the child: one real window

def run_window(phase: str, work: Path, out: Path) -> dict:
    import numpy as np
    import psutil
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.test_isolation import require_isolated_paths
    app = QApplication.instance() or QApplication(['verify-puppet-picture'])
    apply_application_theme(app, 'grape')
    result = dict(phase=phase, passed=False, checks=[], screenshots=[], info={})
    info = result['info']

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def capture(widget):
        """(PIL picture of the whole window as on the private desktop, window left, window top):
        PrintWindow with PW_RENDERFULLCONTENT, which includes mpv's native video surface that
        ``QWidget.grab()`` cannot see."""
        import ctypes
        from ctypes import wintypes
        from scripts.capture_process_window import print_window
        hwnd = int(widget.window().winId())
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        return print_window(hwnd, (rect.left, rect.top, rect.right, rect.bottom)), rect.left, rect.top

    def shot(widget, name, note):
        """Two PNGs of the window: ``<name>-qt.png``, ``QWidget.grab()`` (Qt's own picture: the panels,
        the timeline and the compositor's overlay; mpv's native film surface is black there), and
        ``<name>.png``, PrintWindow, which also shows mpv's surface: the window as on the desktop."""
        grabbed = out / f'{name}-qt.png'
        widget.window().grab().save(str(grabbed))
        result['screenshots'].append(dict(path=str(grabbed), note=note + ' (QWidget.grab: no mpv film)'))
        target = out / f'{name}.png'
        try:
            capture(widget)[0].save(target)
            result['screenshots'].append(dict(path=str(target), note=note + ' (PrintWindow)'))
        except Exception as exc:
            info.setdefault('capture_fallbacks', []).append(f'{name}: {exc!r}')
        return target

    def keep(image, name, note):
        """A picture the check compared (QImage or RGB array), as it was compared."""
        target = out / f'{name}.png'
        if isinstance(image, QImage):
            image.save(str(target))
        else:
            from PIL import Image
            Image.fromarray(np.asarray(image, np.uint8)).save(target)
        result['screenshots'].append(dict(path=str(target), note=note))

    def wait(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(15)
        return bool(predicate())

    def nodes():
        found = []
        try:
            children = psutil.Process().children(recursive=True)
        except psutil.Error:
            return found
        for child in children:
            try:
                if 'node' in child.name().lower():
                    found.append(child)
            except psutil.Error:            # it ended (or cannot be read) while the tree was walked
                pass
        return found

    def no_play_pending():
        """Before the dialog watch's last look: a play request still pending could open its window after it."""
        return wait(lambda: not getattr(page.video, '_buffered_play_pending', False), 10)

    def messages():
        from PySide6.QtWidgets import QMessageBox
        from twobyteasr.app.candy_message import CandyMessage
        return [f'{type(w).__name__}: {w.windowTitle()} | {getattr(w, "text", lambda: "")()}'
                for w in QApplication.topLevelWidgets() if w.isVisible() and isinstance(w, (CandyMessage, QMessageBox))]

    printed = []
    try:
        require_isolated_paths(phase, emit=printed.append)
        check(f'{phase}: data, model and settings folders are isolated', True, printed)
    except SystemExit as stop:
        check(f'{phase}: data, model and settings folders are isolated', False, [str(stop), *printed])
        return result

    from twobyteasr.local_models import optional_components as oc
    installed = phase != 'missing'
    if installed:
        oc.install(CORE)
    check(f'{phase}: the core pack is {"installed" if installed else "offered, not installed"}',
          oc.status(CORE) == ('ready' if installed else 'missing'), oc.status(CORE))

    # Observers for the whole phase. Every process this child starts (any ``subprocess.Popen``, as
    # tests/optional_component_locks.py counts them; the engine's Node is started that way too), and
    # twice a second the message windows on screen and the Node processes below this one. The watch
    # must see a probe message window first, so "no message window" cannot pass with a blind watch.
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    started = []
    execute = subprocess.Popen._execute_child

    def noting_execute(self, args, *rest, **options):
        started.append(dict(t=time.monotonic(), args=[str(a) for a in args] if isinstance(args, (list, tuple)) else [str(args)]))
        return execute(self, args, *rest, **options)
    subprocess.Popen._execute_child = noting_execute

    def node_starts(until=None):
        return [row['args'] for row in started
                if Path(row['args'][0].strip('"')).stem.lower() == 'node' and (until is None or row['t'] <= until)]
    watched = dict(ticks=0, messages=[], nodes=set(), measuring=False, most_nodes=0)

    def look():
        watched['ticks'] += 1
        for text in messages():
            if text not in watched['messages']:
                watched['messages'].append(text)
        if not watched['measuring']:            # psutil walks every process: not while frames are counted
            found = nodes()
            watched['nodes'].update(p.pid for p in found)
            watched['most_nodes'] = max(watched['most_nodes'], len(found))
    watch = QTimer()
    watch.timeout.connect(look)
    watch.start(500)
    probe = QMessageBox(QMessageBox.Icon.Information, 'watch probe', 'the message watch must see this window')
    probe.show()
    seen = wait(lambda: any('watch probe' in text for text in watched['messages']), 3)
    probe.close()
    app.processEvents()
    watch_works = seen and wait(lambda: messages() == [], 2)
    watched['messages'].clear()

    # Instrumentation: every call of the layer hook (which thread, which source time, drawn or not) and,
    # with the pack, every frame the painter asked the engine for (size, seconds, engine timing).
    from twobyteasr.playback import puppet_layer
    import threading
    hooked, asked = [], []
    layer_picture = puppet_layer.layer_picture

    def noting_layer(image, effects, source_ms, **options):
        began = time.perf_counter()
        answer = layer_picture(image, effects, source_ms, **options)
        if puppet_layer.has_puppet(effects):
            hooked.append(dict(t=time.monotonic(), thread=threading.current_thread().name, ms=float(source_ms),
                               drawn=answer is not image, size=(image.width(), image.height()),
                               seconds=time.perf_counter() - began))
        return answer
    puppet_layer.layer_picture = noting_layer
    if installed:
        from twobyteasr.puppet import engine_process, engine_renderer
        render = engine_renderer.EngineRenderer.render

        def noting_render(self, request):
            began = time.perf_counter()
            answer = render(self, request)
            asked.append(dict(t=time.monotonic(), purpose=request.purpose, frame=request.frame,
                              shape=list(request.pixels.shape), drew=answer is not None, seconds=time.perf_counter() - began,
                              engine=list(getattr(self._engine, 'last_timing', (0., 0.))) if self._engine else None))
            return answer
        engine_renderer.EngineRenderer.render = noting_render

    sims = []
    if installed:
        call, call_frame = engine_process.Engine.call, engine_process.Engine.call_frame

        def noting_sim(original):
            """Every engine request carrying ``sim`` (render, step, simulate): who asked, which frame from
            which, how many poses, how long, and how it ended."""
            def wrapper(self, op, **params):
                sim = params.get('sim')
                if not isinstance(sim, dict):
                    return original(self, op, **params)
                row = dict(t=time.monotonic(), thread=threading.current_thread().name, pid=self.pid, op=op,
                           frame=sim.get('frame'), start=sim.get('from'), poses=len(sim.get('poses') or ()), outcome='sent')
                sims.append(row)
                began = time.perf_counter()
                try:
                    answer = original(self, op, **params)
                except engine_process.EngineUnavailable as exc:
                    row['outcome'] = exc.remote_code if exc.code == 'remote' else exc.code
                    raise
                finally:
                    row['seconds'] = round(time.perf_counter() - began, 4)
                row['outcome'] = 'ok'
                return answer
            return wrapper
        engine_process.Engine.call, engine_process.Engine.call_frame = noting_sim(call), noting_sim(call_frame)

    project_path, sha, binding, clip_id = make_project(
        work / 'project', puppet={'sway': 'chain', 'jump': 'chain', 'pace-chain': 'chain', 'pace-unchained': 'unchained'}.get(phase, 'pin'),
        seconds=JUMP_SECONDS if phase == 'jump' else PACE_SECONDS if phase.startswith('pace') else 3.0)
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    page.resize(1520, 960)
    page.show()
    ready = []
    opened_at = time.monotonic()
    page.open_project(project_path, skip_dirty_guard=True, on_ready=lambda: ready.append(time.monotonic()))
    if not wait(lambda: ready and hasattr(page, 'layer_cards'), 60):
        check(f'{phase}: the project opens', False)
        return result
    page.video.set_paused(True)
    compositor = page.video_compositor
    gui = threading.main_thread().name

    def gui_hooks():
        return [row for row in hooked if row['thread'] == gui]

    def canvas_rect():
        """The project's canvas in compositor coordinates: the V2 clip covers it (1920 x 1080
        film, 1920 x 1080 project, no transform)."""
        polygon = compositor._layer_polygons.get(clip_id)
        if polygon is None:
            return None
        box = polygon.boundingRect()
        return round(box.left()), round(box.top()), round(box.right()), round(box.bottom())

    def opaque_rgb(image):
        """(RGB int16 array, mask of fully opaque pixels) of a QImage."""
        argb = image.convertToFormat(QImage.Format.Format_ARGB32)
        data = np.frombuffer(argb.constBits(), np.uint8).reshape(argb.height(), argb.bytesPerLine())
        bgra = data[:, :argb.width() * 4].reshape(argb.height(), argb.width(), 4)
        return bgra[..., [2, 1, 0]].astype(np.int16), bgra[..., 3] == 255

    def raster_canvas(image, box):
        """The compositor raster cut to the canvas (the raster may be smaller than the widget)."""
        if image is None or box is None:
            return None
        sx, sy = image.width() / max(1, compositor.width()), image.height() / max(1, compositor.height())
        pixels, opaque = opaque_rgb(image)
        cut = (slice(round(box[1] * sy), round(box[3] * sy)), slice(round(box[0] * sx), round(box[2] * sx)))
        return pixels[cut], opaque[cut]

    def window_canvas(box):
        """The window as PrintWindow sees it (mpv's picture included), cut to the canvas."""
        from PySide6.QtCore import QPoint
        picture, left, top = capture(page)
        origin = compositor.mapToGlobal(QPoint(box[0], box[1]))
        x, y = origin.x() - left, origin.y() - top
        return np.asarray(picture.convert('RGB').crop((x, y, x + box[2] - box[0], y + box[3] - box[1]))).astype(np.int16)

    def paused_picture(ms):
        """Paused at ``ms``, recomposed: (compositor raster cut to the canvas, window picture of the canvas, box)."""
        compositor._render_composition()
        app.processEvents()
        box = canvas_rect()
        frames = compositor._rendered_frames
        image = None if not frames or frames[0].isNull() else frames[0].copy()
        return raster_canvas(image, box), window_canvas(box) if box else None, box

    # The project as the export painter draws it (``effect_still``), for the comparisons; its graph is
    # taken at the first comparison, when the page has finished loading.
    from twobyteasr.exports.frame_export import effect_still
    from twobyteasr.exports.video_export import capture_video_graph
    graphs = []
    clear_png = work / 'clear.png'
    from PIL import Image
    Image.new('RGBA', SIZE, (0, 0, 0, 0)).save(clear_png)

    def rgb(image):
        image = image.convertToFormat(QImage.Format.Format_RGB888)
        data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        return data[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(np.int16)

    def still(ms, size, picture=None):
        """The project drawn by the export painter at ``size``: the puppet clip showing ``picture`` (a
        PNG: an engine reference, or ``clear_png`` for the film alone) instead of its puppet, or its
        source picture when None."""
        import copy
        if not graphs:
            graphs.append(capture_video_graph(page.project))
        copied = copy.deepcopy(graphs[0])
        for track in copied['video_tracks']:
            for item in track['clips']:
                (item.get('effects') or {}).pop('puppet', None)
        if picture is not None:
            for asset in copied['media_pool']:
                if str(asset['canonical_source']).endswith('clip.mkv'):
                    asset['canonical_source'] = str(picture)
        return rgb(effect_still(copied, copied, {}, ms, size[0], size[1])[0])

    def play(seconds, label, snap=None):
        """Silent-preview playback from 0 for ``seconds``: (summary, [(source ms, raster) of drawn frames],
        when it ended); ``snap`` (name, note): a shot of the window just before it stops.
        The private desktop has no audio output: the page then plays only after the user picks 无声预览
        (silent preview) in its audio bar or dialog; the script picks it the way that button does."""
        page._seek(0.)
        wait(lambda: abs(page.timeline.playhead_ms) <= 1, 5)
        QTest.qWait(400)
        sampled, published = [], []

        def sampling(publish):
            def wrapped(image, rect, context):
                published.append(time.monotonic())
                mine = [row for row in hooked[-8:] if row['thread'] == threading.current_thread().name]
                if len(sampled) < 60 and mine and mine[-1]['drawn']:
                    sampled.append((mine[-1]['ms'], image.copy()))
                return publish(image, rect, context)
            return wrapped
        info[f'messages_before_{label}'] = messages()
        watched['measuring'] = True
        played_from = time.monotonic()
        page._select_silent_preview()
        wait(lambda: getattr(compositor, '_async_compositor', None) is not None, 5)
        started = time.monotonic() - played_from
        worker = compositor._async_compositor
        original = worker.publish if worker is not None else None
        if worker is not None:
            worker.publish = sampling(original)
        QTest.qWait(int(seconds * 1000))
        played_until = time.monotonic()
        playhead = int(page.timeline.playhead_ms)
        if snap is not None:
            shot(page, *snap)
        page._toggle_playback()
        wait(lambda: getattr(page.video, '_paused', True), 5)
        if worker is not None:
            worker.publish = original
        watched['measuring'] = False
        playing = [row for row in hooked if row['thread'] == 'video-raster-compositor' and played_from <= row['t'] <= played_until]
        window = [t for t in published if played_from + .3 <= t <= played_until]
        summary = dict(seconds=round(played_until - played_from, 3), start_s=round(started, 3), playhead_after_ms=playhead,
                       publications=len(published),
                       publications_per_second=round(len(window) / max(.1, played_until - played_from - .3), 1),
                       hook_calls=len(playing), drawn=sum(row['drawn'] for row in playing),
                       fell_back=sum(not row['drawn'] for row in playing),
                       hook_ms_median=round(1000 * float(np.median([row['seconds'] for row in playing])), 2) if playing else None,
                       sizes=sorted({tuple(row['size']) for row in playing}), samples=len(sampled))
        return summary, sampled, played_until

    def engine_modules():
        return sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet.engine'))

    if phase == 'missing':
        def compare_source(got, ms, label, *, opaque=None):
            """Mean difference to the source picture's project and to the film alone (the clip showing
            a clear picture), over the canvas (the raster: its opaque pixels)."""
            size = got.shape[1], got.shape[0]
            area = np.ones(got.shape[:2], bool) if opaque is None else opaque
            if area.sum() < 500:
                return dict(label=label, size=size, pixels=int(area.sum()))
            source, film = still(ms, size), still(ms, size, clear_png)
            return dict(label=label, size=size, pixels=int(area.sum()),
                        source=round(float(np.abs(got - source)[area].mean()), 2),
                        film_alone=round(float(np.abs(got - film)[area].mean()), 2))

        shown = wait(lambda: gui_hooks(), 20)
        page._seek(1.4)
        at_time = wait(lambda: any(abs(row['ms'] - 1400) <= 40 for row in gui_hooks()), 10)
        QTest.qWait(1500)
        raster, region, box = paused_picture(1400)
        shot(page, '07-not-installed-source', 'pack not installed, paused at 1400 ms: the source picture (no puppet)')
        rows = gui_hooks()
        compared = []
        if region is not None:
            compared.append(compare_source(region, 1400, 'window picture (PrintWindow, mpv) of the canvas'))
        if raster is not None:
            compared.append(compare_source(raster[0], 1400, 'compositor raster handed to mpv (opaque pixels)', opaque=raster[1]))
        info['source_1400'] = dict(rows=compared, hook_calls=len(rows), canvas=box)
        check('missing: paused at 1400 ms the preview shows the source picture (hook called, none drew; '
              'the canvas matches the source picture\'s project, not the film alone)',
              shown and at_time and bool(rows) and not any(row['drawn'] for row in rows) and len(compared) == 2
              and all(row.get('source', 255.) <= TOLERANCE and row.get('film_alone', 0.) >= SOURCE_GAP for row in compared),
              info['source_1400'])
        info['playback_without_engine'] = played = play(2.0, 'playback_without_engine')[0]
        check('missing: about two seconds of playback show the source (at least 20 hook calls, none drew)',
              played['hook_calls'] >= 20 and played['drawn'] == 0 and played['fell_back'] == played['hook_calls'], played)
        settled = no_play_pending()
        QTest.qWait(1500)                       # a window opened by the last step has time to show
        look()
        # Recorded starts must not be empty for "no Node" to mean anything: the app starts other processes
        # (ffmpeg, ffprobe, mpv helpers) in this phase, so an empty record means the recorder saw nothing.
        check('missing: no Node process starts (every process start recorded, Node processes sampled, whole phase)',
              bool(started) and node_starts() == [] and not watched['nodes'] and watched['ticks'] >= 10,
              dict(recorded_starts=len(started), node_starts=node_starts(), sampled_nodes=sorted(watched['nodes']),
                   ticks=watched['ticks'], other_starts=sorted({Path(row['args'][0].strip('"')).name for row in started})))
        check('missing: no message window opens (watched for the whole phase)',
              watch_works and settled and watched['messages'] == [] and messages() == [],
              dict(watch_saw_probe=watch_works, play_request_settled=settled, shown=watched['messages']))
        info['missing_loaded_engine_modules'] = loaded = engine_modules()
        check('missing: no engine module is loaded', loaded == [], loaded)
        result['passed'] = all(item['passed'] for item in result['checks'])
        watch.stop()
        _close(page, app)
        return result

    def export_film(start_s, duration_s, name):
        """The page's project exported as the app does (libx264, lossless) from ``start_s`` for
        ``duration_s``: (file, seconds it took, error)."""
        from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
        from twobyteasr.system.platform_media import ffmpeg_tool
        target, error, began = work / name, None, time.perf_counter()
        try:
            settings = RenderSettings(encoder='libx264', preset='ultrafast', quality=0, fps=FPS, audio_codec='none')
            run_render_job(str(ffmpeg_tool()), RenderJob(str(page.project.media.path), '', str(target), settings,
                                                        video_graph=capture_video_graph(page.project),
                                                        start_seconds=start_s, duration_seconds=duration_s))
        except Exception as exc:
            error = repr(exc)
        return target, round(time.perf_counter() - began, 2), error

    def decoded_at(path, seconds):
        """(RGB int16 array, its time) of the first frame of ``path`` at or after ``seconds``."""
        import av
        with av.open(str(path)) as container:
            for frame in container.decode(video=0):
                if frame.time is not None and frame.time >= seconds - 1e-3:
                    return frame.to_ndarray(format='rgb24').astype(np.int16), float(frame.time)
        return None, None

    def last_checks(name, lanes_used, app_node_starts, closed_by_script=0):
        """The phase's closing checks: one engine per lane used (and one more for each time the script
        closed the lanes itself), never more at once, none left once the window is closed and the script has
        closed the lanes (``picture.close_all``, which the app runs only at exit); no message window opened."""
        from twobyteasr.puppet import picture as puppet_picture
        settled = no_play_pending()
        QTest.qWait(1000)                       # a window opened by the last step has time to show
        look()
        watch.stop()
        _close(page, app)
        puppet_picture.close_all()
        gone = wait(lambda: nodes() == [], 10)
        check(f'{name}: the app started one engine per lane it used ({", ".join(lanes_used)})'
              + (f', and one more after each of the {closed_by_script} times the script closed the lanes' if closed_by_script else '')
              + ', never more at once; none is left once the window is closed and the script has called '
              'picture.close_all() (the app calls it only at exit)',
              bool(lanes_used) and len(app_node_starts) == len(lanes_used) + closed_by_script
              and 0 < watched['most_nodes'] <= len(lanes_used) and gone,
              dict(lanes=lanes_used, app_node_starts=len(app_node_starts), most_at_once=watched['most_nodes'],
                   sampled_nodes=sorted(watched['nodes']), left=[p.pid for p in nodes()]))
        check(f'{name}: no message window opened (watched for the whole phase)',
              watch_works and settled and watched['messages'] == [] and messages() == [],
              dict(watch_saw_probe=watch_works, play_request_settled=settled, shown=watched['messages']))
        result['passed'] = all(item['passed'] for item in result['checks'])
        return result

    def sway_phase():
        """Playing, a seek back and an export of the puppet with the chain (see the module's text)."""
        from twobyteasr.puppet import store
        from twobyteasr.puppet.engine_renderer import pose_at
        first = wait(lambda: any(row['drawn'] for row in gui_hooks()), 40)
        check('sway: the first paused picture shows the puppet (the source may show while the engine starts)',
              first, dict(hook_calls=len(gui_hooks()), drawn=sum(row['drawn'] for row in gui_hooks())))
        info['playback'], sampled, played_until = play(
            2.0, 'playback', snap=('11-sway-playing', 'playing with the chain, about 2 s in: the chain mid-swing'))
        check('sway: about two seconds of playback show puppet frames, none fell back to the source',
              info['playback']['drawn'] >= 20 and not info['playback']['fell_back'], info['playback'])

        # ---- paused, back to a frame the playback drew; not one the engine kept a state for (every 30th
        # frame) nor the frame after one, so that it must catch up over at least two frames
        played = sorted({round(row['ms'] * FPS / 1000) for row in hooked
                         if row['thread'] == 'video-raster-compositor' and row['drawn'] and row['t'] <= played_until})
        candidates = [n for n in played if n % 30 > 1]
        back = (min(candidates, key=lambda n: abs(n * 1000 / FPS - SWAY_BACK_MS)) if candidates
                else round(SWAY_BACK_MS * FPS / 1000))
        back_ms = back * 1000 / FPS
        sought = time.monotonic()
        page._seek(back_ms / 1000)
        wait(lambda: abs(page.timeline.playhead_ms - back_ms) <= 1, 5)
        hit = wait(lambda: any(abs(row['ms'] - back_ms) <= 20 and row['drawn'] and row['t'] > sought for row in gui_hooks()), 15)
        QTest.qWait(600)
        raster, region, box = paused_picture(back_ms)
        shot(page, '12-sway-paused-after-seek', f'paused after seeking back to {back_ms:.0f} ms (frame {back}), a frame playback drew')
        seek_requests = [dict(op=row['op'], start=row['start'], poses=row['poses'], outcome=row['outcome'])
                         for row in sims if row['t'] > sought and row['frame'] == back]

        # ---- an export of 0-2 s, decoded at that time
        exported_file, export_s, export_error = export_film(0.0, 2.0, 'export-sway.mp4')
        info['export'] = dict(seconds=export_s, error=export_error,
                              export_frames=sum(1 for row in asked if row['purpose'] == 'export'))
        exported_frame, frame_time = decoded_at(exported_file, back_ms / 1000) if exported_file.is_file() else (None, None)
        if exported_frame is not None:
            info['export']['frame_time'] = frame_time
            keep(exported_frame, '13-sway-export-frame',
                 f'the export of 0-2 s decoded at {frame_time:.3f} s (1920 x 1080), as compared')
        app_node_starts = node_starts()        # the app's own engines, before the reference engine below
        lanes_used = sorted({row['purpose'] for row in asked})
        app_sims = list(sims)
        from collections import Counter
        info['simulated_requests'] = dict(Counter(f"{row['thread']} {row['op']} {row['outcome']}" for row in app_sims))

        # ---- the references: a third engine, the swaying frame (sim from 0) and the same pose without the chain
        document = store.get_document(sha)
        plain = store.put_document(dict(document, chains=[]))
        candidates = [(at, image) for at, image in sampled if 150 <= at <= 2700]
        chosen = candidates[1::max(1, len(candidates) // 6)][:6]
        frames = sorted({round(at * FPS / 1000) for at, _ in chosen} | {back})
        references = {}
        watched['measuring'] = True                # the reference engine is not the app's: not counted
        with engine_process.start(timeout=30) as engine:
            for doc_sha in (sha, plain):
                opened = store.get_document(doc_sha)
                engine.call('open', timeout=30, doc=doc_sha, document=opened, textures=[
                    {'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
                    for row in opened['textures']])
            for n in frames:
                poses = [pose_at(document, binding, k * 1000 / FPS) for k in range(n + 1)]
                for name, doc_sha, what in (
                        ('swaying', sha, dict(sim={'key': 'reference', 'fps': float(FPS), 'frame': n, 'from': 0, 'poses': poses})),
                        ('without', plain, dict(pose=poses[-1]))):
                    _answer, data = engine.call_frame('render', timeout=30, doc=doc_sha, width=SIZE[0], height=SIZE[1],
                                                      deform='arap', **what)
                    frame = np.frombuffer(data, np.uint8).reshape(SIZE[1], SIZE[0], 4)
                    references[name, n] = work / f'reference-{name}-{n}.png'
                    Image.fromarray(np.ascontiguousarray(frame[..., [2, 1, 0, 3]]), 'RGBA').save(references[name, n])
        watched['measuring'] = False

        def chain_compare(got, n, label, *, opaque=None):
            """On the chain's own pixels (where the swaying reference's project differs from the one
            without the chain): mean difference to each."""
            size, ms = (got.shape[1], got.shape[0]), n * 1000 / FPS
            want, without = still(ms, size, references['swaying', n]), still(ms, size, references['without', n])
            chain = np.abs(want - without).sum(-1) > 60
            if opaque is not None:
                chain &= opaque
            row = dict(label=label, frame=n, size=size, chain_pixels=int(chain.sum()))
            if chain.sum() >= CHAIN_PIXELS:
                row.update(swaying=round(float(np.abs(got - want)[chain].mean()), 2),
                           without_chain=round(float(np.abs(got - without)[chain].mean()), 2))
            return row

        def swaying(row):
            return row.get('swaying') is not None and row['swaying'] <= TOLERANCE and row['without_chain'] >= SOURCE_GAP

        box_now = canvas_rect() or box
        sample_rows = []
        for at, image in chosen:
            cut = raster_canvas(image, box_now)
            if cut is not None:
                sample_rows.append(dict(source_ms=at, **chain_compare(cut[0], round(at * FPS / 1000),
                                                                      'raster published while playing', opaque=cut[1])))
        counted = [row for row in sample_rows if row.get('swaying') is not None]
        info['sway_playback_samples'] = sample_rows
        check('sway: sampled playback pictures while the root moves (at least 3 with the chain\'s own pixels in view) '
              'are the swaying frames, not the same pose without the chain',
              len(counted) >= 3 and all(swaying(row) for row in counted)
              and any(row['op'] == 'render' and row['outcome'] == 'ok' for row in app_sims), sample_rows)

        def against_export(got, label, *, opaque=None):
            """The chain comparison, and on the puppet's own pixels (opaque in the swaying reference,
            where its project differs from the source picture's) the mean difference to the exported
            frame scaled to ``got``'s size."""
            size = got.shape[1], got.shape[0]
            scaled = Image.fromarray(exported_frame.astype(np.uint8)).resize(size, Image.Resampling.BILINEAR)
            scaled = np.asarray(scaled).astype(np.int16)
            want, source = still(back_ms, size, references['swaying', back]), still(back_ms, size)
            alpha = np.asarray(Image.open(references['swaying', back]).getchannel('A').resize(size, Image.Resampling.BILINEAR)) >= 250
            area = (np.abs(want - source).sum(-1) > 60) & alpha
            if opaque is not None:
                area &= opaque
            row = chain_compare(got, back, label, opaque=opaque)
            row.update(puppet_pixels=int(area.sum()),
                       exported=round(float(np.abs(got - scaled)[area].mean()), 2) if area.sum() >= 500 else None)
            return row

        seek_rows = []
        if exported_frame is not None:
            if region is not None:
                seek_rows.append(against_export(region, 'window picture (PrintWindow, mpv) of the canvas'))
            if raster is not None:
                seek_rows.append(against_export(raster[0], 'compositor raster handed to mpv (opaque pixels)', opaque=raster[1]))
        same_time = frame_time is not None and abs(frame_time - back_ms / 1000) < 1e-3
        caught_up = any(row['op'] == 'render' and row['outcome'] == 'ok' and row['start'] < back for row in seek_requests)
        info['seek_back'] = dict(frame=back, ms=round(back_ms, 2), played_frames=len(played), hook_drew=hit,
                                 caught_up=caught_up, export_frame_time=frame_time, rows=seek_rows,
                                 engine_requests=seek_requests, canvas=box)
        check(f'sway: paused after seeking back to {back_ms:.0f} ms (a frame playback drew), the engine caught up to it '
              'from an earlier frame, and the view equals the frame decoded from the export at that time and is the '
              'swaying frame',
              hit and caught_up and back in played and same_time and len(seek_rows) == 2
              and all(row['exported'] is not None and row['exported'] <= TOLERANCE and swaying(row) for row in seek_rows),
              info['seek_back'])
        export_row = chain_compare(exported_frame, back, 'exported frame') if exported_frame is not None else {}
        info['export_frame'] = export_row
        check('sway: the export of 0-2 s decodes to the swaying frames', export_error is None and swaying(export_row),
              dict(export_row, **info['export']))
        return last_checks('sway', lanes_used, app_node_starts)

    def timed_seek(n):
        """Seek the paused page to frame ``n``: (seconds to the hook's first picture there, whether that
        was the source, seconds to the puppet, hook calls, the engine requests until the puppet)."""
        ms = n * 1000 / FPS
        sought = time.monotonic()
        page._seek(ms / 1000)
        wait(lambda: any(abs(row['ms'] - ms) <= 20 and row['drawn'] and row['t'] > sought for row in gui_hooks()), 40)
        calls = [row for row in gui_hooks() if row['t'] > sought and abs(row['ms'] - ms) <= 20]
        shown = next((row for row in calls if row['drawn']), None)
        until = shown['t'] if shown else time.monotonic()
        return dict(frame=n, playhead_ms=int(page.timeline.playhead_ms),
                    to_first_picture_s=round(calls[0]['t'] - sought, 3) if calls else None,
                    first_was_source=bool(calls) and not calls[0]['drawn'],
                    to_puppet_s=round(shown['t'] - sought, 3) if shown else None, hook_calls=len(calls),
                    engine=[dict(op=row['op'], frame=row['frame'], start=row['start'], poses=row['poses'],
                                 seconds=row.get('seconds'), outcome=row['outcome'])
                            for row in sims if sought < row['t'] <= until])

    def jump_phase():
        """A measurement: from the seek to the puppet shown, for each of JUMP_FRAMES twice. 'cold': the
        script closes the lanes, then the paused preview draws frame 0 again (a new engine, holding frame 0's
        state only), then the page seeks to the frame. 'again': after that, a seek to frame 0, then the frame
        once more (the engine has kept a state every 30 frames on the way)."""
        from twobyteasr.puppet import picture as puppet_picture
        first = wait(lambda: any(row['drawn'] for row in gui_hooks()), 60)
        check('jump: the first paused picture shows the puppet', first, dict(hook_calls=len(gui_hooks())))
        rows, closed = [], 0
        for n in JUMP_FRAMES:
            timed_seek(15)                          # somewhere else, drawn: the seek to 0 below repaints
            puppet_picture.close_all()
            closed += 1
            warm = timed_seek(0)                    # the new engine starts and draws frame 0
            QTest.qWait(800)
            rows.append(dict(timed_seek(n), time='cold: a new engine holding frame 0 only', engine_start=warm))
            QTest.qWait(800)
            timed_seek(0)
            QTest.qWait(800)
            rows.append(dict(timed_seek(n), time='again: after a seek to frame 0, the same engine'))
        info['jumps'] = rows
        check('jump: every jump, and every new engine\'s frame 0, ends with the puppet shown',
              all(row['to_puppet_s'] is not None for row in rows)
              and all(row['engine_start']['to_puppet_s'] is not None for row in rows if 'engine_start' in row), rows)
        return last_checks('jump', sorted({row['purpose'] for row in asked}), node_starts(), closed_by_script=closed)

    def pace_phase():
        """A measurement: PACE_PLAY_S of playback of the PACE_SECONDS clip (the chain's puppet, or that
        document without its chain, keyed the same), after the first paused picture; the preview painter's
        and the engine's own times over the frames played."""
        first = wait(lambda: any(row['drawn'] for row in gui_hooks()), 60)
        check(f'{phase}: the first paused picture shows the puppet', first, dict(hook_calls=len(gui_hooks())))
        info['wall_clock'] = time.strftime('%H:%M:%S')
        began = time.monotonic()
        info['playback'], _sampled, played_until = play(PACE_PLAY_S, 'playback')
        rows = [row for row in asked if row['purpose'] == 'preview' and row['drew'] and began <= row['t'] <= played_until
                and row['engine']]

        def median_ms(values):
            return round(1000 * float(np.median(values)), 2) if values else None
        from collections import Counter
        info['stages'] = dict(frames=len(rows), painter_ms_median=median_ms([row['seconds'] for row in rows]),
                              engine_reply_ms_median=median_ms([row['engine'][0] for row in rows]),
                              read_back_ms_median=median_ms([row['engine'][1] for row in rows]),
                              simulated_requests=dict(Counter(f"{row['op']} {row['outcome']}" for row in sims
                                                              if began <= row['t'] <= played_until)))
        check(f'{phase}: {PACE_PLAY_S:.0f} s of playback show puppet frames, none fell back to the source',
              info['playback']['drawn'] >= 60 and not info['playback']['fell_back'], info['playback'])
        return last_checks(phase, sorted({row['purpose'] for row in asked}), node_starts())

    if phase == 'sway':
        return sway_phase()
    if phase == 'jump':
        return jump_phase()
    if phase.startswith('pace'):
        return pace_phase()

    # ---- the first paused picture after opening: source while the engine starts, then the puppet by itself
    first = wait(lambda: gui_hooks(), 30)
    before_rows = list(gui_hooks())
    if first and not before_rows[0]['drawn']:
        QTest.qWait(150)                # the source picture reaches mpv's overlay
        early = [row for row in gui_hooks() if row['drawn']]
        shot(page, '01-first-frame-source', 'just after opening, paused at 0 ms: the source picture while the engine starts')
        info['first_shot_after_puppet'] = bool(early)
    repainted = wait(lambda: any(row['drawn'] for row in gui_hooks()), 40)
    drawn_rows = [row for row in gui_hooks() if row['drawn']]
    QTest.qWait(500)
    shot(page, '02-first-frame-repainted', 'the same paused frame after it repainted by itself: the puppet')
    info['first_frame'] = dict(
        open_to_first_source_s=round(before_rows[0]['t'] - opened_at, 3) if before_rows else None,
        first_was_source=bool(before_rows) and not before_rows[0]['drawn'],
        open_to_puppet_s=round(drawn_rows[0]['t'] - opened_at, 3) if drawn_rows else None,
        open_to_ready_s=round(ready[0] - opened_at, 3), calls_before_puppet=sum(1 for row in gui_hooks()
                                                                               if drawn_rows and row['t'] < drawn_rows[0]['t']))
    check('drawn: the first paused picture repaints to the puppet without any input', repainted, info['first_frame'])

    # ---- paused at three times
    paused_at = {}
    for number, ms in enumerate(TIMES, 3):
        page._seek(ms / 1000)
        wait(lambda: abs(page.timeline.playhead_ms - ms) <= 1, 5)
        hit = wait(lambda: any(abs(row['ms'] - ms) <= 20 and row['drawn'] for row in gui_hooks()), 15)
        QTest.qWait(600)
        raster, region, box = paused_picture(ms)
        paused_at[ms] = dict(raster=raster, region=region, hit=hit, box=box,
                             hook=next((row for row in reversed(gui_hooks()) if abs(row['ms'] - ms) <= 20), None))
        shot(page, f'{number:02d}-paused-{ms}ms', f'paused at {ms} ms: the deformed puppet over the film')

    # ---- playing for about two seconds
    info['playback'], sampled, played_until = play(
        2.0, 'playback', snap=('06-playing', 'during playback, about 2 s after it started: a puppet frame'))
    info['memory_after_playback'] = dict(
        python_rss_mib=round(psutil.Process().memory_info().rss / 2 ** 20, 1),
        engines=[dict(pid=p.pid, rss_mib=round(p.memory_info().rss / 2 ** 20, 1)) for p in nodes()])
    check('drawn: about two seconds of playback show puppet frames, none fell back to the source',
          info['playback']['drawn'] >= 20 and not info['playback']['fell_back'], info['playback'])

    # ---- the colour page's snapshot
    from twobyteasr.studio.color_grading_ui import open_color_panel
    page._seek(1.4)
    wait(lambda: abs(page.timeline.playhead_ms - 1400) <= 1, 5)
    panel = open_color_panel(page)
    snap = wait(lambda: getattr(panel, 'snapshot', None) is not None and any(
        row['thread'] != gui and row['drawn'] and abs(row['ms'] - 1400) <= 20 and row['t'] > played_until for row in hooked), 20)
    QTest.qWait(800)
    snapshot = panel.snapshot.copy() if getattr(panel, 'snapshot', None) is not None else None
    shot(page, '08-colour-page', 'the colour page open at 1400 ms: its waveform is taken from the snapshot')
    if snapshot is not None:
        keep(snapshot, '09-colour-snapshot', 'the colour page\'s snapshot at 1400 ms (480 x 270), as compared: the puppet over the film')

    # ---- an export of a second of the clip
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.system.platform_media import ffmpeg_tool
    exported_file = work / 'export.mp4'
    export_error = None
    began = time.perf_counter()
    try:
        settings = RenderSettings(encoder='libx264', preset='ultrafast', quality=0, fps=FPS, audio_codec='none')
        run_render_job(str(ffmpeg_tool()), RenderJob(str(page.project.media.path), '', str(exported_file), settings,
                                                    video_graph=capture_video_graph(page.project),
                                                    start_seconds=1.0, duration_seconds=1.0))
    except Exception as exc:
        export_error = repr(exc)
    info['export'] = dict(seconds=round(time.perf_counter() - began, 2), error=export_error,
                          export_frames=sum(1 for row in asked if row['purpose'] == 'export'))
    exported_frame = None
    if exported_file.is_file():
        import av
        with av.open(str(exported_file)) as container:
            for frame in container.decode(video=0):
                if frame.time is not None and frame.time >= .5 - 1e-3:     # 1.5 s on the timeline
                    exported_frame = frame.to_ndarray(format='rgb24').astype(np.int16)
                    info['export']['frame_time'] = float(frame.time)
                    keep(exported_frame, '10-export-frame', 'the exported file decoded at 1.5 s on the timeline (1920 x 1080), as compared')
                    break

    # ---- the references: a third engine process, the export painter
    from twobyteasr.puppet import store
    from twobyteasr.puppet.engine_renderer import pose_at

    app_node_starts = node_starts()            # the app's own engines, before the reference engine below
    info['drawn_loaded_engine_modules'] = engine_modules()
    document = store.get_document(sha)
    references = {}
    with engine_process.start(timeout=30) as engine:
        engine.call('open', timeout=30, doc=sha, document=document, textures=[
            {'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
            for row in document['textures']])

        def baked(pose, name):
            from PIL import Image
            answer, data = engine.call_frame('render', timeout=30, doc=sha, width=SIZE[0], height=SIZE[1], pose=pose, deform='arap')
            frame = np.frombuffer(data, np.uint8).reshape(SIZE[1], SIZE[0], 4)
            path = work / f'reference-{name}.png'
            Image.fromarray(np.ascontiguousarray(frame[..., [2, 1, 0, 3]]), 'RGBA').save(path)
            return path
        chosen = sampled[3::max(1, len(sampled) // 4)][:4]
        for ms in sorted(set(TIMES) | {1500} | {at for at, _ in chosen}):
            frame_ms = round(ms * FPS / 1000) * 1000 / FPS
            references[ms] = baked(pose_at(document, binding, frame_ms), f'{ms:.0f}')
        references['rest'] = baked(REST, 'rest')

    def puppet_mask(path, size):
        """Where the engine's reference frame is opaque, scaled to ``size``: the puppet's own pixels."""
        alpha = Image.open(path).getchannel('A').resize(size, Image.Resampling.BILINEAR)
        return np.asarray(alpha) >= 250

    def compare(got, ms, label, *, opaque=None):
        """On the puppet's own pixels (opaque in the reference frame, and where the reference project
        differs from the source picture's project): mean difference to the reference and to the source
        picture; where the pose moved the puppet, to the rest pose."""
        size = got.shape[1], got.shape[0]
        want, source = still(ms, size, references[ms]), still(ms, size)
        area = (np.abs(want - source).sum(-1) > 60) & puppet_mask(references[ms], size)
        if opaque is not None:
            area &= opaque
        if area.sum() < 500:
            return dict(label=label, size=size, pixels=int(area.sum()))
        rest = still(ms, size, references['rest'])
        moved = (np.abs(want - rest).sum(-1) > 60) & (np.ones_like(area) if opaque is None else opaque)
        return dict(label=label, size=size, pixels=int(area.sum()),
                    reference=round(float(np.abs(got - want)[area].mean()), 2),
                    source=round(float(np.abs(got - source)[area].mean()), 2),
                    moved_pixels=int(moved.sum()),
                    rest=round(float(np.abs(got - rest)[moved].mean()), 2) if moved.sum() else None,
                    reference_on_moved=round(float(np.abs(got - want)[moved].mean()), 2) if moved.sum() else None)

    def good(row, tolerance=TOLERANCE):
        return (row.get('reference') is not None and row['reference'] <= tolerance and row['source'] >= SOURCE_GAP
                and row['rest'] is not None and row['rest'] >= SOURCE_GAP and row['reference_on_moved'] <= tolerance)

    for ms in TIMES:
        held = paused_at[ms]
        rows = []
        if held['region'] is not None:
            rows.append(compare(held['region'], ms, 'window picture (PrintWindow, mpv) of the canvas'))
        if held['raster'] is not None:
            pixels, opaque = held['raster']
            rows.append(compare(pixels, ms, 'compositor raster handed to mpv (opaque pixels)', opaque=opaque))
        info[f'paused_{ms}'] = dict(rows=rows, hook=held['hook'], canvas=held['box'])
        check(f'drawn: paused at {ms} ms the preview shows the deformed puppet, not the source',
              held['hit'] and len(rows) == 2 and all(good(row) for row in rows), rows)
    sample_rows = []
    box = canvas_rect() or paused_at[TIMES[-1]]['box']
    for at, image in chosen:
        cut = raster_canvas(image, box)
        if cut is not None:
            sample_rows.append(dict(source_ms=at, **compare(cut[0], at, 'raster published while playing', opaque=cut[1])))
    info['playback_samples'] = sample_rows
    check('drawn: sampled playback pictures (at least 3) are the engine\'s frames for their times',
          len(sample_rows) >= 3 and all(good(row) for row in sample_rows), sample_rows)
    if snapshot is not None:
        row = compare(rgb(snapshot), 1400, 'colour page snapshot')
        info['colour_snapshot'] = row
        check('drawn: the colour page\'s snapshot shows the puppet', snap and good(row), row)
    else:
        check('drawn: the colour page\'s snapshot shows the puppet', False, 'no snapshot')
    if exported_frame is not None:
        row = compare(exported_frame, 1500, 'exported frame at 1.5 s')
        info['export_frame'] = row
        check('drawn: the export of 1.0-2.0 s decodes to the puppet', export_error is None and good(row),
              dict(row, **info['export']))
    else:
        check('drawn: the export of 1.0-2.0 s decodes to the puppet', False, info['export'])

    sizes = sorted({tuple(row['shape']) for row in asked if row['purpose'] == 'preview'})
    preview_rows = [row for row in asked if row['purpose'] == 'preview' and row['drew']]
    info['asked'] = dict(preview_sizes=sizes, preview_frames=len(preview_rows),
                         export_sizes=sorted({tuple(row['shape']) for row in asked if row['purpose'] == 'export'}),
                         preview_engine_ms_median=round(1000 * float(np.median([row['engine'][0] for row in preview_rows if row['engine']])), 2) if preview_rows else None,
                         preview_transfer_ms_median=round(1000 * float(np.median([row['engine'][1] for row in preview_rows if row['engine']])), 2) if preview_rows else None,
                         preview_render_ms_median=round(1000 * float(np.median([row['seconds'] for row in preview_rows])), 2) if preview_rows else None,
                         compositor_size=(compositor.width(), compositor.height()))
    from twobyteasr.puppet import picture as puppet_picture
    settled = no_play_pending()
    QTest.qWait(1000)                           # a window opened by the last step has time to show
    look()
    watch.stop()
    _close(page, app)
    puppet_picture.close_all()
    gone = wait(lambda: nodes() == [], 10)
    check('drawn: the app\'s engine Node process was seen starting, and none is left once the window is closed and '
          'the script has called picture.close_all() (the app calls it only at exit)',
          bool(app_node_starts) and gone, dict(app_node_starts=app_node_starts, left=[p.pid for p in nodes()],
                                               sampled_nodes=sorted(watched['nodes'])))
    check('drawn: no message window opened (watched for the whole phase)',
          watch_works and settled and watched['messages'] == [] and messages() == [],
          dict(watch_saw_probe=watch_works, play_request_settled=settled, shown=watched['messages']))
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def _close(page, app) -> None:
    try:
        page.close_page()
        page.close()
        app.processEvents()
    except Exception:
        pass


def child(phase: str, work: Path, out: Path) -> None:
    import faulthandler
    crash_log = (work / 'python-stack-on-crash.log').open('w', encoding='utf-8')
    faulthandler.enable(crash_log, all_threads=True)
    from twobyteasr.test_isolation import install
    install()
    try:
        result = run_window(phase, work, out)
    except Exception as error:
        import traceback
        result = dict(phase=phase, passed=False, checks=[], error=f'{type(error).__name__}: {error}',
                      traceback=traceback.format_exc())
    (work / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
    # This child's own descendants first (an engine's Node, a pre-render worker, ffmpeg), on every path:
    # ending this process alone would leave them running.
    try:
        import psutil
        family = psutil.Process().children(recursive=True)
        for process in family:
            try:
                process.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(family, timeout=5)
    except Exception:
        pass
    # End at once: mpv's threads may still wait for events (as in verify_nested_restore_headed.py).
    import ctypes
    from ctypes import wintypes
    code = 0 if result.get('passed') else 1
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
    os._exit(code)


# ---------------------------------------------------------------- the parent: build, run, report

def build_pack(target: Path, seconds: float) -> Path:
    done = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'scripts' / 'build_puppet_pack.py'), '--out', str(target)],
                          cwd=target.parent, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=seconds, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if done.returncode != 0:
        raise RuntimeError('build_puppet_pack.py failed: ' + (done.stdout + done.stderr)[-2000:])
    return target / 'optional_components.local.json'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, default=DEFAULT_OUT, help='folder for the PNGs, under the checkout\'s tmp/')
    parser.add_argument('--timeout', type=int, default=480, help='whole run, seconds (at most 570)')
    parser.add_argument('--phases', default=','.join(PHASES),
                        help=f'comma-separated, in order (default {",".join(PHASES)}; also: {",".join(MEASURES)})')
    parser.add_argument('--child', choices=PHASES + MEASURES, help=argparse.SUPPRESS)
    parser.add_argument('--work', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    phases = [name.strip() for name in args.phases.split(',') if name.strip()]
    if not phases or any(name not in PHASES + MEASURES for name in phases):
        raise SystemExit(f'--phases: of {",".join(PHASES + MEASURES)}')
    out = args.out.resolve()
    sys.path.insert(0, str(ROOT))
    if args.child:
        child(args.child, args.work.resolve(), out)
        return 1                                   # not reached
    if not out.is_relative_to(CHECKOUT / 'tmp'):
        raise SystemExit(f'--out must be under {CHECKOUT / "tmp"}')
    if os.name != 'nt':
        raise SystemExit('the private desktop needs Windows')
    deadline = time.monotonic() + max(30, min(570, args.timeout))
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('[0-9][0-9]-*.png'):
        old.unlink()
    run = out.parent / 'runs' / time.strftime('%Y%m%d-%H%M%S')
    run.mkdir(parents=True)
    (run / 'pack').mkdir()
    lock = build_pack(run / 'pack', min(60, deadline - time.monotonic()))
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    lines, codes, infos = [], [], {}
    for index, phase in enumerate(phases):
        work = run / (phase if phases.count(phase) == 1 else f'{index + 1:02d}-{phase}')
        work.mkdir()
        env = {key: value for key, value in os.environ.items()
               if key != LOCK_ENV and not key.upper().startswith(('2BYTEASR_', 'TWOBYTEASR_'))}
        env.update(QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1',
                   TWOBYTEASR_TEST_ROOT=str(work / 'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                   TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        env[LOCK_ENV] = str(lock)
        command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--out', str(out),
                   '--child', phase, '--work', str(work)]
        left = deadline - time.monotonic()
        try:
            if left < 10:
                raise TimeoutError('no time left for this phase')
            codes.append(run_on_desktop(command, cwd=ROOT, env=env, output=work / 'process', timeout=left))
        except TimeoutError as stop:
            codes.append(None)
            lines.append(f'FAIL {phase}: finished within the time limit ({stop})')
            continue
        found = work / 'result.json'
        crash = work / 'python-stack-on-crash.log'
        crashed = crash.read_text('utf-8', 'replace')[-3000:] if crash.is_file() else ''
        result = (json.loads(found.read_text('utf-8')) if found.is_file()
                  else dict(passed=False, checks=[], error=f'no result (exit code {codes[-1]})', traceback=crashed))
        for item in result['checks']:
            lines.append(f"{'PASS' if item['passed'] else 'FAIL'} {item['name']}")
            if not item['passed']:
                lines.append(f"     {json.dumps(item.get('detail'), ensure_ascii=False, default=str)[:1500]}")
        if result.get('error'):
            lines.append(f"FAIL {phase}: {result['error']}")
            lines.append(result.get('traceback', '')[-3000:])
        for key, value in (result.get('info') or {}).items():
            lines.append(f'INFO {phase} {key}: {json.dumps(value, ensure_ascii=False, default=str)[:1500]}')
        for row in result.get('screenshots', []):
            lines.append(f"     picture: {row['path']}  ({row['note']})")
        infos[phase] = result.get('info')
    print('\n'.join(lines))
    passed = (len(codes) == len(phases) and all(code == 0 for code in codes)
              and not any(line.startswith('FAIL') for line in lines))
    print(f'exit codes {codes}; data under {run}')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
