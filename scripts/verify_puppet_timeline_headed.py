"""Real-window check of a puppet on the timeline: made, rigged, played, cut, copied, undone, saved and opened again.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_puppet_timeline_headed.py --out Z:/2ByteASR/tmp/puppet-animation/headed/timeline

Builds the puppet core pack with scripts/build_puppet_pack.py (its local lock override, so no network), then starts a
Studio page from this source tree once per phase, each time on a private Windows desktop with its own data, model and
settings folders under ``<--out>/../runs/<time>/``. The user's desktop, mouse and keyboard are never touched: menus,
notices and buttons are driven with Qt's own events, edits through the handlers the timeline's signals end in.

The character is the app's own picture (assets/2byteasr-icon-transparent.png). Windows are photographed with PrintWindow,
which also sees mpv's film; a dialog is a window of its own, so its picture is laid over the page's at its place.
The page is wider than a small screen: a strip beyond the screen's right edge may still show in a picture what was drawn
there before.

  story   A 1080p film of 45 s on V1, the character (1000 x 1000) on V2 from 0 to 22 s. 「做成木偶」 in its menu; a bend
          pin in the head and a swinging chain along each ear, put in through the puppet's session; the head turns to
          and fro for 22 s. Paused at PAUSED ms, 20 s of playback with four pictures, a split at 10 s, the right half
          lengthened to 25 s, copied 15 s later, everything undone and done again, saved, opened in a new page. The
          canvas is compared with the export's painter at the same time, with and without the swing.
  looks   One project each: the notice that names a changed effect and a changed transition; the list of object masks
          after the making, for a moving soft mask that touches the picture's border; a project without a main film;
          a blurred canvas background made from the puppet; the progress window of a 6000 x 4000 photo and its 取消;
          another project opened in the page of a puppet.
  en, ja  The menu, the progress window and the notice in English and in Japanese.

Prints ``PASS|FAIL <check>`` per check and ``INFO`` lines with the measurements, saves PNGs into --out (named after their
phase; only those are replaced) and exits 0 only when every check passed. The whole run is limited to --timeout seconds
(at most 570); a child still running then is ended with its process tree. A picture still has to be looked at.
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
CORE = 'puppet-core-pack'
LOCK_ENV = 'TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK'
PHASES = ('story', 'looks', 'en', 'ja')
FILM, FPS = (1920, 1080), 30
MAKE, MADE = '做成木偶', '已做成木偶'
SAME = .35                  # of 255, the mean over the canvas: two pictures of one moment in one window
REDUCED = .5                # the same, a picture against the puppet made of it: the preview reads either at 1.25 times the size
                            # it is shown at, and the larger sheet rounds to other whole pixels there
LIKE_EXPORT = 4.            # the same, the window (mpv's film) against the export's painter
PAUSED, CUT, OLD_END, NEW_END, COPIED = 3440, 10_000, 22_000, 25_000, 15_000
HEAD, HEAD_FOLLOWS = (500, 640), '头'
EARS = {'左耳': [(415, 385), (340, 320), (255, 245), (180, 185)], '右耳': [(640, 300), (605, 225), (565, 150), (535, 80)]}
TURN = 14.                  # degrees the head turns each way, a turn every BEAT ms
BEAT = 640


# ---------------------------------------------------------------- pictures and projects

def mascot(side):
    from PIL import Image
    with Image.open(ROOT / 'assets' / '2byteasr-icon-transparent.png') as image:
        return image.convert('RGBA').resize((side, side), Image.Resampling.LANCZOS)


def character(folder):
    """The character alone, clear all round."""
    mascot(1000).save(folder / '兔白.png')
    return folder / '兔白.png'


def photo(folder, size, name, colours=((250, 214, 120), (96, 60, 150)), *, lines=False):
    """An opaque picture up to its border: the character before a gradient. ``lines``: with white ones a pixel wide."""
    import numpy as np
    from PIL import Image
    width, height = size
    top, bottom = np.array(colours, np.float32)
    share = np.linspace(0, 1, height, dtype=np.float32)[:, None, None]
    ground = np.broadcast_to(top*(1-share)+bottom*share, (height, width, 3)).astype(np.uint8).copy()
    if lines:
        ground[:, ::width // 60] = (255, 255, 255)
    image, figure = Image.fromarray(ground), mascot(int(min(size)*.8))
    image.paste(figure, ((width-figure.width)//2, height-figure.height), figure)
    image.save(folder / name, **({'quality': 92} if name.endswith('jpg') else {}))
    return folder / name


def film(folder, seconds):
    """A 1080p H.264 film of slowly moving colours."""
    from twobyteasr.system.platform_media import ffmpeg_tool
    path = folder / 'film.mp4'
    subprocess.run([str(ffmpeg_tool()), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    f'gradients=s={FILM[0]}x{FILM[1]}:r={FPS}:d={seconds}:c0=0x16324f:c1=0x2f6f73:c2=0x5b4b8a:n=3:seed=7:speed=0.008',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '30', '-pix_fmt', 'yuv420p', str(path)],
                   check=True, capture_output=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


def build_project(folder, name, *, film_s=0., pictures=(), arrange=None):
    """``pictures``: (file, start, end in ms, transform, effects), all on V2. ``arrange(project, clips)`` before it is saved."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoTrack, VideoTransform
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip
    if film_s:
        movie = film(folder, film_s)
        project = SubtitleProject(media=StudioMedia(str(movie), movie.name, round(film_s*1000), 'film', width=FILM[0], height=FILM[1]),
                                  cues=[StudioCue('cue', 0, 1500, '木偶动画')])
        project.validate()
        project.media_pool[0].video_metadata.update(has_video=True, width=FILM[0], height=FILM[1], fps=float(FPS))
        project.media_pool[0].audio_metadata.update(has_audio=False)
        project.video_tracks.append(VideoTrack('V2', 'V2', [], z_index=len(project.video_tracks)))
    else:
        project = SubtitleProject(media=StudioMedia('', '', 0, ''),
                                  video_tracks=[VideoTrack(f'V{number}', f'V{number}', [], z_index=number-1) for number in (1, 2)])
    clips, pool = [], {}
    for file, start, end, transform, effects in pictures:
        if file not in pool:
            identity = probe_media_identity(file)
            video, audio = StudioMediaPoolPanel._metadata_dicts(identity)
            pool[file] = add_media_asset(project, file, fingerprint=identity['fingerprint'], duration_ms=identity['duration_ms'],
                                         video_metadata=video, audio_metadata=audio, materialize_audio=False)
        clip = add_video_clip(project, 'V2', pool[file].asset_id, timeline_in_ms=100_000+start, audio_enabled=False)
        clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms = 0, end-start, start, end
        clip.transform, clip.effects = VideoTransform(**transform), dict(clip.effects or {}, **effects)
        clips.append(clip)
    if arrange is not None:
        arrange(project, clips)
    project.validate()
    return save_project(project, folder / f'{name}.2byteproj')


# ---------------------------------------------------------------- the child: one real window

class Window:
    """The app of one phase: its page, what is checked and photographed."""

    def __init__(self, phase, work, out):
        from PySide6.QtWidgets import QApplication
        from twobyteasr.design.theme_manager import apply_application_theme
        self.app = QApplication.instance() or QApplication(['verify-puppet-timeline'])
        from twobyteasr.design.font_warmup import register_bundled_fonts
        register_bundled_fonts()                                # as the app does: the subtitles' own font
        apply_application_theme(self.app, 'grape')
        self.phase, self.work, self.out, self.page = phase, work, out, None
        self.result = dict(phase=phase, passed=False, checks=[], screenshots=[], info={})
        self.info, self.told, self.shown_ms = self.result['info'], [], 10_000       # how much of the timeline is in view
        self._watch_hooks()

    def check(self, name, value, detail=None):
        self.result['checks'].append(dict(name=f'{self.phase}: {name}', passed=bool(value), detail=detail))
        return bool(value)

    def wait(self, predicate, seconds):
        from PySide6.QtTest import QTest
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return True
            QTest.qWait(15)
        return bool(predicate())

    def rest(self, seconds):
        from PySide6.QtTest import QTest
        QTest.qWait(round(seconds*1000))

    # ---- what the painters did
    def _watch_hooks(self):
        """Every call of the picture hook: when, on which thread, at which source time, a frame of the engine or not."""
        import threading
        from twobyteasr.playback import puppet_layer
        self.hooks, layer_picture = [], puppet_layer.layer_picture

        def noting(image, effects, source_ms, **options):
            answer = layer_picture(image, effects, source_ms, **options)
            if puppet_layer.has_puppet(effects):
                self.hooks.append((time.monotonic(), threading.current_thread().name, float(source_ms), answer is not image))
            return answer
        puppet_layer.layer_picture = noting

    def nodes(self):
        import psutil
        found = []
        for child in psutil.Process().children(recursive=True):
            try:
                if 'node' in child.name().lower():
                    found.append(child.pid)
            except psutil.Error:
                pass
        return found

    # ---- the page
    def open(self, path, language=None, *, silent=False):
        """``silent``: 无声预览 is picked now, as its button does it: the private desktop has no sound, the page plays only
        after that, and the line that says so makes the canvas smaller from then on."""
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        if self.page is None:
            self.page = SubtitleStudioPage()
            self.page.resize(1600, 980)
            self.page.show()
        ready = []
        self.page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
        opened = self.wait(lambda: ready and hasattr(self.page, 'layer_cards'), 60)
        if language:
            from twobyteasr.i18n import apply_ui_language
            apply_ui_language(self.page, language)
        self.page.video.set_paused(True)
        self.page.teach_banner.hide()                           # its ✕: only the first page has it, and it takes room
        if silent:
            self.rest(.5)
            self.page._select_silent_preview()
            self.rest(.5)
            self.page._toggle_playback()
        self.rest(1.2)
        return opened

    def close(self):
        try:
            self.page.close_page()
            self.page.close()
            self.app.processEvents()
        except Exception:
            pass
        self.page = None

    def clips(self, track='V2'):
        return sorted((c for t in self.page.project.video_tracks if t.id == track for c in t.clips), key=lambda c: c.timeline_in_ms)

    def spans(self):
        return [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in self.clips()]

    def select(self, clip):
        from twobyteasr.timeline.studio_selection import ClipSelection
        self.page.timeline._publish_clip_selection(ClipSelection(video_ids={clip.id}))
        self.page._video_clip_selected('V2', clip.id)
        self.app.processEvents()

    def seek(self, ms):
        """Paused at ``ms`` with the engine's frame on the canvas, when the clip there is a puppet. Returns the time the
        playhead came to rest at: the film's frame there."""
        self.page._seek(ms/1000)
        self.wait(lambda: abs(self.page.timeline.playhead_ms-ms) <= 1000/FPS, 5)
        self.rest(1.2)
        self.recompose()
        self.settle()
        self.page.timeline.set_visible_window(0, self.shown_ms)
        self.app.processEvents()
        return int(self.page.timeline.playhead_ms)

    def recompose(self, seconds=15):
        from twobyteasr.puppet.clip_binding import KEY
        at = self.page.timeline.playhead_ms
        here = [c for c in self.clips() if c.timeline_in_ms <= at < c.timeline_out_ms and KEY in c.effects]

        def drawn():
            since = len(self.hooks)
            self.page.video_compositor._render_composition()
            mine = self.hooks[since:]
            return not here or bool(mine) and all(row[3] for row in mine)
        found = self.wait(drawn, seconds)
        self.rest(.3)
        return found

    def settle(self, seconds=20):
        """Until the film's area is the same twice, half a second apart: mpv brings its frame when it has it. Not while
        the line 「素材读取较慢」 stands over the canvas: it makes it smaller for as long as a busy disk keeps a file."""
        last, slow = [self.area()], self.page.media_availability.banner

        def same():
            self.rest(.5)
            last.append(self.area())
            if slow.isVisible():
                self.info['slow_media_line'] = True
                return False
            return last[-1].shape == last[-2].shape and not (last[-1] != last[-2]).any()
        return self.wait(same, seconds)

    def timeline(self):
        from tests.test_puppet_timeline_edit import timeline
        return timeline(self.page.project)

    # ---- pictures
    def picture(self):
        """(the window as on the desktop, its left, its top); dialogs laid over it at their places."""
        import ctypes
        import io
        from ctypes import wintypes
        from PIL import Image
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtWidgets import QApplication
        from scripts.capture_process_window import print_window
        window = self.page.window()
        box, hwnd = wintypes.RECT(), int(window.winId())
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(box))
        image = print_window(hwnd, (box.left, box.top, box.right, box.bottom)).convert('RGB')
        for other in QApplication.topLevelWidgets():
            if other is window or not other.isVisible() or other.width() < 120 or other.height() < 40:
                continue
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            other.grab().save(buffer, 'PNG')
            over = Image.open(io.BytesIO(bytes(buffer.data()))).convert('RGBA')
            image.paste(over, (other.x()-box.left, other.y()-box.top), over)
        return image, box.left, box.top

    def shot(self, name, note):
        target = self.out / f'{self.phase}-{name}.png'
        self.picture()[0].save(target)
        self.result['screenshots'].append(dict(path=str(target), note=note))

    def shot_of(self, widget, name, note):
        target = self.out / f'{self.phase}-{name}.png'
        if widget.grab().save(str(target)):
            self.result['screenshots'].append(dict(path=str(target), note=note))

    def area(self):
        """The film's area of the window as it is."""
        import numpy as np
        from PySide6.QtCore import QPoint
        compositor, (image, left, top) = self.page.video_compositor, self.picture()
        corner = compositor.mapToGlobal(QPoint(0, 0))
        x, y = corner.x()-left, corner.y()-top
        return np.asarray(image.crop((x, y, x+compositor.width(), y+compositor.height()))).astype(np.int16)

    def canvas(self):
        """The film's area without the selection's outline and tools."""
        compositor = self.page.video_compositor
        for _again in range(4):
            compositor.set_selected_clip('')
            self.recompose()
            self.settle()
            cut = self.area()
            if not compositor._selected_clip_id:                # else the page put its selection back meanwhile
                break
        compositor.set_selected_clip(self.page.timeline.selected_video_clip_id)
        self.recompose()
        return cut

    def exported(self, ms, shape, *, swing=True):
        """The export's painter at ``ms`` and the canvas's size; ``swing=False``: every chain where the keys put it."""
        import copy
        import numpy as np
        from PySide6.QtGui import QImage
        from tests.test_puppet_timeline_edit import graph_at
        from twobyteasr.exports.frame_export import effect_still
        from twobyteasr.puppet import store
        from twobyteasr.puppet.clip_binding import KEY
        graph = copy.deepcopy(graph_at(self.page.project, ms))
        for clip in (clip for track in graph['video_tracks'] for clip in track['clips']):
            if not swing and KEY in clip['effects']:
                record = clip['effects'][KEY]
                clip['effects'][KEY] = dict(record, baked=[chain['id'] for chain in store.get_document(record['doc'])['chains']])
        image = effect_still(graph, graph, {}, ms, shape[1], shape[0])[0].convertToFormat(QImage.Format.Format_RGB888)
        data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        return data[:, :image.width()*3].reshape(image.height(), image.width(), 3).astype(np.int16)

    def against_export(self):
        """The canvas at the playhead against the export's painter, and against it without the swing where that differs."""
        import numpy as np
        shown, ms = self.canvas(), int(self.page.timeline.playhead_ms)
        with_swing, without = self.exported(ms, shown.shape), self.exported(ms, shown.shape, swing=False)
        moved = np.abs(with_swing-without).sum(-1) > 60
        far = lambda other, where: round(float(np.abs(shown-other)[where].mean()), 2) if where.any() else None   # noqa: E731
        everywhere = np.ones_like(moved)
        return dict(ms=ms, canvas=shown.shape[:2], difference=far(with_swing, everywhere), pixels_the_swing_moves=int(moved.sum()),
                    there_with_the_swing=far(with_swing, moved), there_without_it=far(without, moved))

    @staticmethod
    def like_the_export(row):
        return (row['difference'] <= LIKE_EXPORT and row['pixels_the_swing_moves'] >= 300
                and row['there_with_the_swing'] < row['there_without_it']/2)

    # ---- menus and notices
    def menu(self, clip, name='', note=''):
        """The clip's right-click menu as shown (photographed, then closed): {text: action}."""
        from PySide6.QtCore import QPoint, QTimer
        from PySide6.QtWidgets import QApplication, QMenu
        from PySide6.QtTest import QTest
        page, seen, timeline = self.page, {}, self.page.timeline
        rect = timeline._video_track_rects()['V2']
        x = max(60, min(timeline.width()-420, timeline._time_to_x(clip.timeline_in_ms)+60))

        def inspect():
            popup = QApplication.activePopupWidget()
            if isinstance(popup, QMenu) and popup.isVisible() and not seen:
                seen['menu'] = popup
                QTest.qWait(150)
                if name:
                    self.shot(name, note)
                seen['actions'] = {action.text(): action for action in popup.actions() if action.text()}
                popup.close()
        poll = QTimer()
        poll.setInterval(40)
        poll.timeout.connect(inspect)
        poll.start()
        try:
            page._show_video_track_menu('V2', clip.id, timeline.mapToGlobal(QPoint(round(x), round(rect.center().y()))))
        finally:
            poll.stop()
        return seen.get('actions', {})

    def expect_notice(self, name='', note=''):
        """Photographs the next notice and clicks its button: {heading, detail, button}, empty until then."""
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from twobyteasr.app.candy_message import CandyMessage
        notes, poll = {}, QTimer(self.app)

        def look():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, CandyMessage) and widget.isVisible() and not notes.get('answered'):
                    notes['answered'] = True
                    QTest.qWait(300)
                    if name:
                        self.shot(name, note)
                    notes.update(heading=widget.text(), detail=widget.informativeText(),
                                 button=[tile.title.text() for tile in widget.tiles.values()])
                    self.told.append(notes)
                    QTest.mouseClick(widget.tiles['ok'], Qt.MouseButton.LeftButton)
                    return
        poll.setInterval(50)
        poll.timeout.connect(look)
        poll.start()
        notes['poll'] = poll
        return notes

    def make(self, clip, *, make=MAKE, made=MADE, menu='', notice='', seconds=60):
        """「做成木偶」 from the menu: (what happened, the notice)."""
        page, steps, notes = self.page, self.page.undo_stack.count(), self.expect_notice(notice, 'the notice after the making')
        actions = self.menu(clip, menu, 'the clip\'s menu')
        began = time.monotonic()
        if make in actions:
            actions[make].trigger()
        done = self.wait(lambda: page.undo_stack.count() > steps or notes.get('button'), seconds)
        took = round(time.monotonic()-began, 2)
        self.wait(lambda: page.undo_stack.count() > steps, 1)
        self.rest(.6)
        notes.pop('poll').stop()
        said, clip = page.save_state.text(), next((c for c in self.clips() if c.id == clip.id), None)
        ok = done and make in actions and 'puppet' in clip.effects and page.undo_stack.count() == steps+1 and said == made
        return dict(ok=ok, seconds=took, status_line=said, menu=list(actions), steps=page.undo_stack.count()-steps), notes

    def finish(self):
        from twobyteasr.puppet import picture as puppet_picture
        self.close()
        puppet_picture.close_all()                              # the app does it when it ends
        gone = self.wait(lambda: self.nodes() == [], 10)
        self.check('no node process is left once the window is closed and the painters are', gone, self.nodes())
        self.result['passed'] = bool(self.result['checks']) and all(row['passed'] for row in self.result['checks'])
        return self.result


def mean(first, second):
    import numpy as np
    return round(float(np.abs(first-second).mean()), 3) if first.shape == second.shape else 255.


def rig_character(window, clip):
    """A bend pin in the head, a chain along each ear that goes with it, the head turning to and fro over the clip."""
    import numpy as np
    from PIL import Image
    from twobyteasr.puppet import rig
    from twobyteasr.studio import puppet_session
    with Image.open(window.work / 'project' / '兔白.png') as image:
        alpha = np.asarray(image.convert('RGBA'))[..., 3].copy()
    window.select(clip)
    session, parts = puppet_session.of(window.page), {}

    def pin(document, record):
        document, parts['head'] = rig.add_pin(document, 'bend', HEAD, name=HEAD_FOLLOWS, alpha=alpha)
        return document, record
    done = [session.edit('加图钉', pin)]
    for name, stroke in EARS.items():
        def chain(document, record, name=name, stroke=stroke):
            document, parts[name] = rig.add_chain(document, stroke, name=name, alpha=alpha)
            return rig.with_preset(document, parts[name], 'long_hair'), record
        done.append(session.edit('加摆动链', chain))

    def poses(document, record):
        for number, ms in enumerate(range(0, OLD_END, BEAT)):
            record = rig.dragged(document, record, parts['head'], ms, rotation=0. if not number else TURN*(-1)**number)
        return document, record
    done.append(session.edit('摆姿势', poses))
    return done, parts, {part.id: part.follow for part in session.parts()}


def story(window):
    from twobyteasr.timeline.studio_selection import ClipSelection
    folder, info, check = window.work / 'project', window.info, window.check
    folder.mkdir()
    place = dict(position_x=.36, position_y=.53, scale_x=.9, scale_y=.9)
    path = build_project(folder, 'story', film_s=45, pictures=[(character(folder), 0, OLD_END, place, {})])
    if not check('the project opens', window.open(path, silent=True)):
        return
    page, window.shown_ms = window.page, 45_000
    start = window.timeline()
    window.select(window.clips()[0])
    window.seek(PAUSED)
    plain, ms = window.canvas(), int(page.timeline.playhead_ms)
    plain_row = mean(plain, window.exported(ms, plain.shape))
    window.shot('01-before', 'the picture on V2 before the making')
    happened, notes = window.make(window.clips()[0], menu='02-menu')
    window.recompose()
    made = window.canvas()
    window.shot('03-made', 'right after 「做成木偶」: the same picture, a puppet now')
    info['made'] = dict(happened, menu=None, difference=mean(plain, made), limit=REDUCED,
                        plain_against_export=plain_row, made_against_export=mean(made, window.exported(ms, made.shape)))
    check('「做成木偶」 in the menu makes a puppet in one undo step, said on the status line, with no notice',
          happened['ok'] and not notes, dict(happened, notice=notes))
    check('the canvas looks as before the making', plain.std() > 10 and mean(plain, made) <= REDUCED, info['made'])

    done, parts, follow = rig_character(window, window.clips()[0])
    check('a bend pin and two chains that go with it, and the keys of the head, are four undo steps',
          done == [True]*4 and page.undo_stack.count() == 5 and [follow[parts[ear]] for ear in EARS] == [parts['head']]*2,
          dict(done=done, parts=parts, follow=follow))
    at = window.seek(PAUSED)
    window.shot('04-paused', f'paused at {at} ms: the head turned, the ears swinging')
    info['paused'] = row = window.against_export()
    check('paused, the window shows what the export paints, ears in mid-swing', window.like_the_export(row), row)
    paused = window.canvas()

    info['played'] = played = play(window, 20)
    check('20 s of playback: the playhead keeps time and every picture of the puppet is the engine\'s',
          abs(played['playhead_ms']-1000*played['seconds']) < 1500 and played['hook_calls'] >= 200
          and played['source_shown'] <= played['hook_calls']*.02, played)

    # ---- split, lengthen, copy
    window.select(window.clips()[0])
    window.seek(CUT)
    before = window.canvas()
    page._split_video_at_playhead()
    window.seek(CUT)
    after = window.canvas()
    window.shot('06-split', 'cut at 10 s, the playhead on the right half\'s first frame')
    info['split'] = dict(spans=window.spans(), difference=mean(before, after))
    check('split at 10 s: two halves, the first frame after the cut is the one that was there',
          window.spans() == [(0, CUT, 0, CUT), (CUT, OLD_END, CUT, OLD_END)] and mean(before, after) <= SAME, info['split'])
    right = window.clips()[1]
    window.select(right)
    trimmed = page._commit_clip_edit('V2', 'trim', clip_id=right.id, start=CUT, end=NEW_END)
    window.seek(OLD_END+1500)
    window.shot('07-lengthened', 'the right half ends at 25 s now, the playhead at 23.5 s, past its old end')
    info['lengthened'] = row = dict(spans=window.spans(), **window.against_export())
    check('lengthened past the old end: the puppet is there, as the export paints it',
          trimmed and window.spans()[1] == (CUT, NEW_END, CUT, NEW_END) and row['difference'] <= LIKE_EXPORT, row)
    page._copy_selected_clip_group(ClipSelection(video_ids={right.id}), COPIED)
    window.seek(CUT+PAUSED+COPIED)
    window.shot('08-copied', 'the right half copied 15 s later, the playhead in the copy')
    info['copied'] = row = dict(spans=window.spans(), **window.against_export())
    check('copied with Alt: a third clip with the same source times, as the export paints it, swinging',
          window.spans()[2:] == [(CUT+COPIED, NEW_END+COPIED, CUT, NEW_END)] and window.like_the_export(row), row)

    # ---- undone, done again, saved, opened in a new page
    finished, steps = window.timeline(), page.undo_stack.count()
    while page.undo_stack.canUndo():
        page.undo_stack.undo()
    window.seek(PAUSED)
    undone = window.canvas()
    window.shot('09-undone', f'all {steps} steps undone: the plain picture')
    info['undone'] = dict(steps=steps, difference=mean(plain, undone))
    check('everything undone: the project is as it was and the picture looks so',
          window.timeline() == start and mean(plain, undone) <= SAME, info['undone'])
    while page.undo_stack.canRedo():
        page.undo_stack.redo()
    window.seek(PAUSED)
    again = window.canvas()
    saved = []
    page.save(on_finished=lambda *answer: saved.append(answer))
    window.wait(lambda: saved, 30)
    window.close()
    from twobyteasr.puppet import picture as puppet_picture
    puppet_picture.close_all()                                  # nothing of the first page's frames is left to show
    opened = window.open(path, silent=True)
    window.select(window.clips()[0])
    window.seek(PAUSED)
    reopened = window.canvas()
    window.shot('10-reopened', f'saved, opened in a new page, at {at} ms')
    info['reopened'] = dict(done_again=mean(paused, again), opened_again=mean(paused, reopened), swing_left_out=mean(plain, reopened),
                            canvases=[picture.shape[:2] for picture in (plain, paused, again, reopened)])
    check('done again, saved and opened in a new page: the same timeline and the same picture',
          saved and not saved[0][1] and opened and window.timeline() == finished
          and max(mean(paused, again), mean(paused, reopened)) <= SAME < mean(plain, reopened), dict(info['reopened'], saved=saved))
    check('no notice came up', window.told == [], window.told)


def play(window, seconds):
    """``seconds`` of playback from the start, four pictures on the way."""
    import psutil
    page = window.page
    window.seek(0)
    psutil.cpu_percent()
    since, began = len(window.hooks), time.monotonic()
    page._toggle_playback()
    window.wait(lambda: page.timeline.playhead_ms > 60, 10)
    started = time.monotonic()-page.timeline.playhead_ms/1000
    for at in (4, 9.3, 14.5, 19):
        window.rest(max(0., started+at-time.monotonic()))
        window.shot(f'05-playing-{int(at):02d}s', f'playing, about {at} s')
    window.rest(max(0., started+seconds-time.monotonic()))
    playhead, lasted = int(page.timeline.playhead_ms), time.monotonic()-started
    page._toggle_playback()
    window.wait(lambda: getattr(page.video, '_paused', True), 5)
    rows = [row for row in window.hooks[since:] if row[1] == 'video-raster-compositor']
    return dict(seconds=round(lasted, 2), to_the_first_frame_s=round(started-began, 2), playhead_ms=playhead, hook_calls=len(rows),
                source_shown=sum(not row[3] for row in rows), pictures_per_second=round(len({row[2] for row in rows})/lasted, 1),
                cpu_percent=psutil.cpu_percent(), memory_free_gb=round(psutil.virtual_memory().available/2**30, 1))


# ---------------------------------------------------------------- one look each

def looks_changed():
    """(the vignette as the effects page adds it, what puts the glitch between two clips)."""
    from twobyteasr.playback.video_effects_catalog import CATALOG
    from twobyteasr.timeline.studio_transitions import set_transition

    def arrange(project, clips):
        clips[1].source_in_ms, clips[1].source_out_ms = clips[1].source_in_ms+500, clips[1].source_out_ms+500     # room for it
        set_transition(project, 'video', 'V2', clips[0].id, clips[1].id, 'seam', 600)['look'] = dict(id='glitch', intensity=1.)
    return [dict(id='vignette', enabled=True, params=CATALOG['vignette'].defaults())], arrange


def look_notice(window, folder):
    vignette, arrange = looks_changed()
    first, second = photo(folder, (1200, 1600), '照片一.png', lines=True), photo(folder, (1200, 1600), '照片二.png', ((120, 210, 190), (40, 60, 110)))
    path = build_project(folder, 'notice', film_s=9, arrange=arrange, pictures=[
        (first, 0, 4000, {}, dict(fxStack=vignette)), (second, 4000, 8000, {}, {})])
    window.open(path)
    window.select(window.clips()[0])
    window.seek(2000)
    before = window.canvas()
    window.shot('01-vignette-before', 'a picture with the real vignette and a glitch transition, before the making')
    happened, notes = window.make(window.clips()[0], notice='02-notice')
    window.seek(2000)
    window.shot('03-vignette-after', 'the same after the making and the notice')
    window.info['notice'] = dict(heading=notes.get('heading'), detail=notes.get('detail'), changed=mean(before, window.canvas()))
    window.check('the notice names the changed effect and the changed transition', happened['ok'] and notes.get('heading') == MADE
                 and notes.get('detail') == '「暗角、色散故障」的样子会有变化，不满意可以撤销。', dict(happened, notice=notes))


def look_masks(window, folder):
    import numpy as np
    from PySide6.QtWidgets import QAbstractButton, QLabel
    from twobyteasr.timeline import object_masks
    box = object_masks.Shape.box
    keys = (object_masks.Key(0, box('rect', (.1, .5, .7, 1.)), ease='ease-in-out'),
            object_masks.Key(2500, box('rect', (.4, .3, .95, 1.)), ease='linear'))
    mask = object_masks.ObjectMask('m', keys, use='cover', feather=20., start_ms=0, end_ms=5000).to_dict()
    path = build_project(folder, 'masks', film_s=6, pictures=[(photo(folder, (1200, 1600), '照片.png'), 0, 5000, {}, dict(object_masks=[mask]))])
    window.open(path)
    window.select(window.clips()[0])
    window.seek(1200)
    before, button = window.canvas(), window.page.object_mask_button

    def listed():
        """What the card says, without the pictures."""
        card = window.page.object_masks.panel if hasattr(window.page, 'object_masks') else window.page.video.object_masks.panel
        return [text for kind in (QLabel, QAbstractButton) for widget in card.findChildren(kind) if widget.isVisible()
                for text in [widget.text() or widget.accessibleName()] if text]

    def black():
        """How much of the canvas's upper third is black: the film and the picture are not, and the mask is lower."""
        area = window.area()
        return round(float((area[:area.shape[0]//3].sum(-1) < 30).mean()), 3)

    def opened(name, note):
        button.setChecked(True)
        window.rest(1.2)
        window.shot(name, note)
        texts = listed()
        dark.append(black())
        button.setChecked(False)
        window.rest(.3)
        return texts
    dark = []
    said = opened('04-masks-before', 'the object mask list before the making: one mask that moves along the border')
    happened, _notes = window.make(window.clips()[0])
    window.seek(1200)
    after = window.canvas()
    now = opened('05-masks-after', 'the same list after the making')
    stored = window.clips()[0].effects['object_masks']
    window.info['masks'] = dict(difference=mean(before, after), stored=[{key: row.get(key) for key in (
        'id', 'use', 'start_ms', 'end_ms', 'feather', 'expand', 'invert')} | dict(keys=len(row['keys'])) for row in stored],
        card_before=said, card_after=now)
    window.check('a clip with a moving soft mask at the border looks as before', happened['ok'] and mean(before, after) <= REDUCED,
                 window.info['masks'])
    window.check('with the mask tool on the film shows through the clear border of the picture', max(dark) <= .02, dict(black_share=dark))

    # The box moves while the picture has only one frame: the paused canvas has it where the export has it.
    paused, times = [], (300, 2300)
    for ms in times:
        at = window.seek(ms)
        shown = window.canvas()
        window.shot(f'05-masks-paused-{ms}', f'the tool off, paused at {ms} ms: the mask is at its place of that time')
        here, there = (window.exported(stamp, shown.shape) for stamp in (at, at+times[1]-times[0] if ms == times[0] else at-times[1]+times[0]))
        moved = np.abs(here-there).sum(-1) > 60
        paused.append(dict(ms=at, difference=mean(shown, here), to_this_time=mean(shown[moved], here[moved]),
                           to_the_other_time=mean(shown[moved], there[moved]), pixels=int(moved.sum())))
    window.info['moving mask'] = paused
    window.check('a moving mask of a picture is where the export has it, paused at two times', all(
        row['difference'] <= LIKE_EXPORT and row['pixels'] >= 300 and row['to_this_time'] < row['to_the_other_time']/2 for row in paused), paused)


def look_no_film(window, folder):
    from twobyteasr.exports.video_export import capture_video_graph
    path = build_project(folder, 'no film', pictures=[(photo(folder, (1200, 1600), '照片.png'), 0, 5000, {}, {})])
    window.open(path)
    window.select(window.clips()[0])
    window.seek(1000)

    def size():
        graph, compositor = capture_video_graph(window.page.project), window.page.video_compositor
        return graph['width'], graph['height'], compositor.width(), compositor.height()
    sizes, before = [size()], window.canvas()
    window.shot('06-no-film-before', 'a project without a film, the picture gives the size')
    happened, _notes = window.make(window.clips()[0])
    window.seek(1000)
    sizes.append(size())
    after = window.canvas()
    window.shot('07-no-film-after', 'the same after the making')
    window.info['no film'] = dict(film_and_canvas=sizes, difference=mean(before, after))
    window.check('without a film the film keeps its size and the picture its looks',
                 happened['ok'] and sizes[0] == sizes[1] and mean(before, after) <= REDUCED, window.info['no film'])


def look_background(window, folder):
    from twobyteasr.playback.canvas_background import DEFAULT
    from twobyteasr.studio.canvas_background_ui import CanvasBackgroundCommand
    path = build_project(folder, 'background', film_s=2, pictures=[
        (photo(folder, (1200, 1600), '照片.png'), 0, 6000, dict(scale_x=.8, scale_y=.8), {})])
    window.open(path)
    window.page.undo_stack.push(CanvasBackgroundCommand(window.page, dict(DEFAULT, mode='blur')))
    window.select(window.clips()[0])
    window.seek(4000)
    before = window.canvas()
    window.shot('08-background-before', 'past the film\'s end: the canvas background is blurred from the picture')
    happened, _notes = window.make(window.clips()[0])
    window.seek(4000)
    after = window.canvas()
    window.shot('09-background-after', 'the same, blurred from the puppet')
    still = window.exported(int(window.page.timeline.playhead_ms), after.shape)
    window.info['background'] = dict(difference=mean(before, after), export=mean(after, still), darkest_side=[
        round(float(picture[:, :40].mean()), 1) for picture in (before, after, still)])
    window.check('a blurred canvas background under the puppet looks as under the picture, in the window and in the export',
                 happened['ok'] and before[:, :40].mean() > 8 and mean(before, after) <= 1. and mean(after, still) <= LIKE_EXPORT,
                 window.info['background'])


def progress_of(window):
    from twobyteasr.app.busy_dialog import BusyDialog
    return next((dialog for dialog in window.page.findChildren(BusyDialog) if dialog.isVisible()), None)


def look_progress(window, folder):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    path = build_project(folder, 'large', film_s=6, pictures=[(photo(folder, (6000, 4000), '大照片.jpg'), 0, 5000, {}, {})])
    window.open(path)
    page, start = window.page, window.timeline()
    window.select(window.clips()[0])
    window.seek(1000)
    before, notes = window.canvas(), window.expect_notice()
    actions, began = window.menu(window.clips()[0]), time.monotonic()
    actions[MAKE].trigger()
    appeared = window.wait(lambda: progress_of(window) is not None, 20)
    waited = round(time.monotonic()-began, 2)
    window.rest(.15)
    dialog = progress_of(window)
    if dialog is not None:
        window.shot('10-progress', 'the progress window while a 6000 x 4000 photo is made a puppet')
        text, button = dialog.label.text(), dialog.cancel_button.text()
        QTest.mouseClick(dialog.cancel_button, Qt.MouseButton.LeftButton)
    else:
        text = button = None
    window.rest(6)                                              # longer than the making takes: nothing may come of it
    window.shot('11-cancelled', 'six seconds after 取消: nothing has changed')
    window.info['progress'] = dict(shown_after_s=waited, text=text, button=button)
    window.check('the progress window comes up for a large photo, and 取消 leaves the project as it was',
                 appeared and (text, button) == ('正在做成木偶', '取消') and progress_of(window) is None
                 and page.undo_stack.count() == 0 and window.timeline() == start and mean(before, window.canvas()) <= SAME,
                 dict(window.info['progress'], steps=page.undo_stack.count()))
    notes.pop('poll').stop()
    happened, _notes = window.make(window.clips()[0])
    window.seek(1000)
    window.shot('12-large-made', 'made after all: the photo as a puppet')
    window.info['progress'].update(made_in_s=happened['seconds'], difference=mean(before, window.canvas()))
    window.check('picked again and left alone, the large photo is a puppet and looks as before',
                 happened['ok'] and window.info['progress']['difference'] <= REDUCED, dict(window.info['progress'], menu=None))


def look_next_project(window, folder):
    """A puppet's tools on the canvas, then another project in the same page: they are the first one's."""
    from twobyteasr.studio.puppet_canvas_tools import PuppetToolColumn
    paths = [build_project(folder, name, film_s=6, pictures=[(photo(folder, (1200, 1600), f'{name}.png'), 0, 5000, {}, {})])
             for name in ('puppet', 'next')]
    window.open(paths[0])
    window.select(window.clips()[0])
    window.seek(1200)
    window.make(window.clips()[0])
    window.seek(1200)
    there = lambda: window.page.video.controller.overlay_may_show(PuppetToolColumn.SLOT)     # noqa: E731
    first = there()
    window.open(paths[1])
    window.select(window.clips()[0])
    window.seek(1200)
    window.shot('13-next-project', 'another project opened after one with a puppet: a plain picture, no puppet in it')
    window.check('the tool column of a puppet is gone from the canvas in the next project', first and not there(),
                 dict(in_the_puppet_project=first, in_the_next=there()))


def looks(window):
    for number, look in enumerate((look_notice, look_masks, look_no_film, look_background, look_progress, look_next_project), 1):
        folder = window.work / f'project-{number}'
        folder.mkdir()
        window.told.clear()
        if window.page is not None:
            window.close()                                      # each look in a page of its own
        look(window, folder)
        if look is not look_notice:
            window.check(f'{look.__name__[5:]}: no notice came up', window.told == [], window.told)


def language(window, code):
    """The menu, the progress window and the notice of one making, in ``code``."""
    from twobyteasr.i18n import save_language, translate
    vignette, arrange = looks_changed()
    save_language(code)
    folder = window.work / 'project'
    folder.mkdir()
    path = build_project(folder, 'language', film_s=9, arrange=arrange, pictures=[
        (photo(folder, (6000, 4000), 'photo.jpg'), 0, 4000, {}, dict(fxStack=vignette)),
        (photo(folder, (1200, 1600), 'second.png'), 4000, 8000, {}, {})])
    if not window.check('the project opens', window.open(path, code)):
        return
    page, steps = window.page, window.page.undo_stack.count()
    window.select(window.clips()[0])
    window.seek(1000)
    actions, notes = window.menu(window.clips()[0], '01-menu', 'the clip\'s menu'), window.expect_notice('03-notice', 'the notice')
    make = translate(MAKE, code)
    if make in actions:
        actions[make].trigger()
    window.wait(lambda: progress_of(window) is not None, 20)
    window.rest(.15)
    dialog, texts = progress_of(window), None
    if dialog is not None:
        window.shot('02-progress', 'the progress window')
        texts = dialog.label.text(), dialog.cancel_button.text()
    window.wait(lambda: notes.get('button'), 60)
    window.rest(.5)
    notes.pop('poll').stop()
    label = page.save_state
    from PySide6.QtCore import Qt
    whole = label.fontMetrics().elidedText(label.text(), Qt.TextElideMode.ElideRight, label.contentsRect().width()) == label.text()
    window.shot('04-done', 'the window after the notice')
    window.shot_of(label, '05-status-line', 'the status line')
    chinese = [text for text in (make, *(texts or ()), notes.get('heading', ''), notes.get('detail', ''), *notes.get('button', ()), label.text())
               if code == 'en' and any('一' <= letter <= '鿿' for letter in text)]
    window.info['texts'] = dict(menu=make, progress=texts, notice={key: notes.get(key) for key in ('heading', 'detail', 'button')},
                                status_line=label.text(), status_line_whole=whole, undo=page.undo_stack.undoText(), whole_menu=list(actions))
    window.check('menu, progress window, notice and status line are translated',
                 make in actions and make != MAKE and texts == (translate('正在做成木偶', code), translate('取消', code))
                 and notes.get('heading') == label.text() == translate(MADE, code) != MADE and notes.get('detail') and chinese == []
                 and '样子会有变化' not in notes['detail'] and page.undo_stack.count() == steps+1, window.info['texts'])


def run_window(phase, work, out):
    from twobyteasr.test_isolation import require_isolated_paths
    window, printed = Window(phase, work, out), []
    try:
        require_isolated_paths(phase, emit=printed.append)
    except SystemExit as stop:
        window.check('data, model and settings folders are isolated', False, [str(stop), *printed])
        return window.result
    from twobyteasr.local_models import optional_components
    optional_components.install(CORE)
    window.check('the core pack is installed', optional_components.status(CORE) == 'ready', optional_components.status(CORE))
    try:
        {'story': story, 'looks': looks}.get(phase, lambda window: language(window, phase))(window)
    except Exception:
        import traceback
        window.check('the phase runs to its end', False, traceback.format_exc()[-1400:])
        try:
            window.shot('99-stopped', 'where it stopped')
        except Exception:
            pass
    return window.finish()


def child(phase, work, out):
    import faulthandler
    crash_log = (work / 'python-stack-on-crash.log').open('w', encoding='utf-8')
    faulthandler.enable(crash_log, all_threads=True)
    from twobyteasr.test_isolation import install
    install()
    try:
        result = run_window(phase, work, out)
    except Exception as error:
        import traceback
        result = dict(phase=phase, passed=False, checks=[], error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
    (work / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
    # This child's own descendants first (an engine's Node, ffmpeg): ending this process alone would leave them running.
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

def build_pack(target, seconds):
    done = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'scripts' / 'build_puppet_pack.py'), '--out', str(target)],
                          cwd=target.parent, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=seconds, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if done.returncode != 0:
        raise RuntimeError('build_puppet_pack.py failed: '+(done.stdout+done.stderr)[-2000:])
    return target / 'optional_components.local.json'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True, help='folder for the PNGs, under the checkout\'s tmp/')
    parser.add_argument('--timeout', type=int, default=540, help='whole run, seconds (at most 570)')
    parser.add_argument('--phases', default=','.join(PHASES), help=f'comma-separated, in order (default {",".join(PHASES)})')
    parser.add_argument('--child', choices=PHASES, help=argparse.SUPPRESS)
    parser.add_argument('--work', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    phases = [name.strip() for name in args.phases.split(',') if name.strip()]
    if not phases or any(name not in PHASES for name in phases):
        raise SystemExit(f'--phases: of {",".join(PHASES)}')
    out = args.out.resolve()
    sys.path.insert(0, str(ROOT))
    if args.child:
        child(args.child, args.work.resolve(), out)
        return 1                                                # not reached
    if not out.is_relative_to(CHECKOUT / 'tmp'):
        raise SystemExit(f'--out must be under {CHECKOUT / "tmp"}')
    if os.name != 'nt':
        raise SystemExit('the private desktop needs Windows')
    deadline = time.monotonic()+max(30, min(570, args.timeout))
    out.mkdir(parents=True, exist_ok=True)
    for phase in phases:
        for old in out.glob(f'{phase}-[0-9][0-9]-*.png'):
            old.unlink()
    run = out.parent / 'runs' / time.strftime('%Y%m%d-%H%M%S')
    (run / 'pack').mkdir(parents=True)
    lock = build_pack(run / 'pack', min(60, deadline-time.monotonic()))
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    lines, codes = [], []
    for phase in phases:
        work = run / phase
        work.mkdir()
        env = {key: value for key, value in os.environ.items()
               if key != LOCK_ENV and not key.upper().startswith(('2BYTEASR_', 'TWOBYTEASR_'))}
        env.update(QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1',
                   TWOBYTEASR_TEST_ROOT=str(work / 'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                   TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        env[LOCK_ENV] = str(lock)
        command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--out', str(out), '--child', phase, '--work', str(work)]
        left, began = deadline-time.monotonic(), time.monotonic()
        try:
            if left < 10:
                raise TimeoutError('no time left for this phase')
            codes.append(run_on_desktop(command, cwd=ROOT, env=env, output=work / 'process', timeout=left))
        except TimeoutError as stop:
            codes.append(None)
            lines.append(f'FAIL {phase}: finished within the time limit ({stop})')
            continue
        found, crash = work / 'result.json', work / 'python-stack-on-crash.log'
        crashed = crash.read_text('utf-8', 'replace')[-3000:] if crash.is_file() else ''
        result = (json.loads(found.read_text('utf-8')) if found.is_file()
                  else dict(passed=False, checks=[], error=f'no result (exit code {codes[-1]})', traceback=crashed))
        for item in result['checks']:
            lines.append(f"{'PASS' if item['passed'] else 'FAIL'} {item['name']}")
            if not item['passed']:
                lines.append(f"     {json.dumps(item.get('detail'), ensure_ascii=False, default=str)[:1800]}")
        if result.get('error'):
            lines += [f"FAIL {phase}: {result['error']}", result.get('traceback', '')[-3000:]]
        for key, value in (result.get('info') or {}).items():
            lines.append(f'INFO {phase} {key}: {json.dumps(value, ensure_ascii=False, default=str)[:1800]}')
        lines.append(f'INFO {phase} took {time.monotonic()-began:.0f} s')
        lines += [f"     picture: {row['path']}  ({row['note']})" for row in result.get('screenshots', [])]
    print('\n'.join(lines))
    passed = len(codes) == len(phases) and all(code == 0 for code in codes) and not any(line.startswith('FAIL') for line in lines)
    print(f'exit codes {codes}; data under {run}')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
