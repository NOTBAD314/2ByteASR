"""Real-window playback benchmark: picture effects, transitions and caption motions (2026-12-09).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=effect-playback`` (isolated data, started by
``scripts/verify_effect_playback_headed.py``). The project has one case after another on V1; each
case is sought to and played for ``seconds`` at 1.0x. What is written down for every case comes
from what mpv acknowledged, not from what was asked for:

* ``picture_speed``   slope of the shown pictures' time against wall time (1.0 = real time),
* ``picture_fps``     different pictures mpv accepted per second of the time that needs composing
  (all of a clip with effects; only the transitions of a clip without),
* ``picture_lag_ms``  playback clock minus the picture on screen when mpv accepted it,
* ``picture_age_ms``  the same sampled all the time, so a picture that stops coming counts too,
* ``end_av_ms``       audio position minus the time of the picture on screen at the end,
* ``compose_ms`` / ``upload_ms``  one picture's composition and its way into mpv,
* ``caption_fps`` / ``caption_lag_ms``  the same for animated captions,
* ``gui_gap_ms``      how long the GUI thread did not answer an 8 ms timer.
"""
from __future__ import annotations

import faulthandler
import io
import tempfile
import json
import os
import sys
import threading
import time
import traceback
from bisect import bisect_left
from collections import Counter
from pathlib import Path


def spread(values):
    values = sorted(float(v) for v in values if v is not None)
    if not values:
        return None
    pick = lambda q: round(values[min(len(values) - 1, int(q * len(values)))], 2)  # noqa: E731
    return dict(n=len(values), p50=pick(.5), p95=pick(.95), max=round(values[-1], 2))


def slope(points):
    """Least-squares slope of (seconds, milliseconds) as a speed: 1.0 is real time."""
    if len(points) < 3:
        return None
    n = len(points)
    mx, my = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    below = sum((p[0] - mx) ** 2 for p in points)
    return round(sum((p[0] - mx) * (p[1] - my) for p in points) / below / 1000, 4) if below else None


def at_time(rows, stamp):
    """Linear value of ``rows`` ((time, value), sorted) at ``stamp``."""
    if not rows:
        return None
    index = bisect_left(rows, (stamp,))
    if index <= 0 or index >= len(rows):
        return rows[0][1] if index <= 0 else rows[-1][1]
    (a, x), (b, y) = rows[index - 1], rows[index]
    return x + (y - x) * (stamp - a) / max(1e-9, b - a)


def ages(clock, shown, windows):
    """For every clock sample inside ``windows`` (media ms): how old the picture on screen was."""
    result, index, pts = [], 0, None
    for stamp, now in clock:
        while index < len(shown) and shown[index][0] <= stamp:
            pts = shown[index][1]
            index += 1
        window = next((w for w in windows if w[0] <= now < w[1]), None)
        if pts is None and stamp - clock[0][0] < .1:
            continue                        # the picture on screen when the measurement began is not known
        if window is not None:
            result.append(now - max(window[0], pts if pts is not None else window[0]))
    return result


def end_difference(clock, shown, audio, windows):
    """Audio position minus the picture on screen, at the last moment a composed picture was needed."""
    last = next((p for p in reversed(clock) if not windows or any(a <= p[1] < b for a, b in windows)), None)
    if last is None or not audio:
        return None
    start = next((a for a, b in windows if a <= last[1] < b), 0)
    pts = [pts for stamp, pts, _ in shown if stamp <= last[0]]
    return round(at_time(audio, last[0]) - max(start, pts[-1] if pts else start), 1)


def summarize(began, ended, uploads, clock, audio, captions, beats, windows=()):
    """One case's numbers. All times are ``perf_counter`` seconds, media times milliseconds."""
    seconds = max(1e-6, ended - began)
    shown = []
    for row in uploads:
        stamp = row.get('applied_at')
        if row.get('accepted') and stamp and began <= stamp <= ended and row.get('layers'):
            shown.append((stamp, max(float(layer['pts_ms']) for layer in row['layers']), row))
    shown.sort(key=lambda item: item[0])
    stamps = [item[0] for item in shown]
    result = dict(seconds=round(seconds, 2), pictures=len(shown),
                  clock_speed=slope([p for p in clock if began <= p[0] <= ended]),
                  audio_speed=slope([p for p in audio if began <= p[0] <= ended]),
                  gui_gap_ms=spread([gap for at, gap in beats if began <= at <= ended]),
                  gui_stalls_over_50ms=sum(gap > 50 for at, gap in beats if began <= at <= ended))
    played = [p for p in clock if began <= p[0] <= ended]
    if windows and played:
        low, high = played[0][1], played[-1][1]
        needed = sum(max(0., min(high, b) - max(low, a)) for a, b in windows) / 1000
        result.update(needed_seconds=round(needed, 2), picture_age_ms=spread(ages(played, shown, windows)),
                      picture_fps=round(len({round(pts, 1) for _, pts, _ in shown
                                             if any(a <= pts < b for a, b in windows)}) / max(.001, needed), 1))
    if shown:
        result.update(
            picture_speed=slope([(at, pts) for at, pts, _ in shown]),
            picture_gap_ms=spread([(b - a) * 1000 for a, b in zip(stamps, stamps[1:])]),
            picture_lag_ms=spread([at_time(clock, at) - pts for at, pts, _ in shown]),
            compose_ms=spread([row.get('composition_ms') for *_, row in shown]),
            upload_ms=spread([row.get('total_ms') for *_, row in shown]),
            raster=(shown[-1][2].get('raster') or {}).get('width'),
            end_av_ms=end_difference(played, shown, audio, windows))
    moving = [c for c in captions if began <= c[0] <= ended]
    if moving:
        gaps = [(b[0] - a[0]) * 1000 for a, b in zip(moving, moving[1:]) if b[0] - a[0] < .5]
        result.update(caption_frames=len(moving), caption_gap_ms=spread(gaps),
                      caption_fps=round(1000 / max(1., sum(gaps) / len(gaps)), 1) if gaps else None,
                      caption_lag_ms=spread([at_time(clock, c[0]) - c[1] for c in moving]))
    return result


class Stacks(threading.Thread):
    """Where the GUI and worker threads spend their time (``--profile``).

    ``faulthandler`` writes the stacks without taking references. Frames from ``sys._current_frames`` keep a
    paintEvent's QPainter alive after it returned and then end it on this thread: Qt crashed (2026-12-09).
    """

    def __init__(self, gui, last):
        super().__init__(name='effect-playback-stacks', daemon=True)
        self.gui, self.last = gui, last     # last[0]: when the GUI thread last ran its timer
        self.stop, self.case = threading.Event(), None
        self.names = {}
        self.file = tempfile.TemporaryFile()

    def run(self):
        while not self.stop.wait(.005):
            if self.case is None:
                continue
            self.names.update((t.ident, t.name) for t in threading.enumerate())
            late = time.perf_counter() - self.last[0] > .04
            os.write(self.file.fileno(), f'\n== {self.case}|{int(late)}\n'.encode())
            faulthandler.dump_traceback(self.file, all_threads=True)

    def report(self):
        self.file.seek(0)
        rows, case, late, name, path = {}, '', False, None, []

        def close():
            if name and path:
                table = rows.setdefault(case, {}).setdefault(name, dict(leaf=Counter(), seen=Counter(), n=0))
                table['n'] += 1
                table['leaf'][path[0]] += 1
                table['seen'].update(set(path))
        for line in io.TextIOWrapper(self.file, 'utf-8', 'replace'):
            if line.startswith('== '):
                close()
                name, path = None, []
                case, late = line[3:].strip().split('|')[0], line.strip().endswith('1')
            elif line.startswith(('Thread 0x', 'Current thread 0x')):
                close()
                ident = int(line.split('0x')[1].split()[0], 16)
                name, path = self.names.get(ident, ''), []
                if ident == self.gui:
                    name = 'gui, over 40 ms late' if late else 'gui'
                elif not name.startswith(('video-raster', 'caption', 'advanced', 'studio-video', 'overlay', 'mpv')):
                    name = None
            elif name and line.startswith('  File ') and len(path) < 40:
                source, _, function = line.strip().rpartition(' in ')
                path.append(f'{Path(source.split(chr(34))[1]).stem}.{function}')
        close()
        return {case: {name: dict(samples=row['n'], leaf=row['leaf'].most_common(20), seen=row['seen'].most_common(60))
                       for name, row in names.items()} for case, names in rows.items()}


def start(window, output: Path):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(cases=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)))
    clock, audio, captions, beats = [], [], [], []
    page = None
    last = [time.perf_counter(), None]
    stacks = Stacks(threading.get_ident(), last) if spec.get('profile') else None

    def beat():
        now = time.perf_counter()
        beats.append((now, max(0., (now - last[0]) * 1000 - 8)))
        last[0] = now
        if page is None or page.video._paused:
            return
        clock.append((now, float(page.video._playback_clock.presentation_position_ms())))
        sound = page.audio_engine.telemetry_snapshot()
        received = sound.get('received_monotonic')
        if sound.get('estimated_source_ms') is not None and received and received != last[1]:
            last[1] = received
            audio.append((now - (time.monotonic() - received), float(sound['estimated_source_ms'])))
        # What mpv confirmed; the drawing times are in the scene's own rows.
        scene = getattr(page, '_caption_scene', None)
        drawn = {row.get('sample_ms'): row for row in list(getattr(scene, 'metrics', ())) if row.get('animated')}
        for row in list(getattr(page.video, '_prepared_caption_publications', ()) or ()):
            detail = drawn.get(row.get('sample_ms'))
            if row.get('applied') and detail and (not captions or row['applied_at'] > captions[-1][0]):
                captions.append((row['applied_at'], float(row['sample_ms']), row['prepared_at'], detail.get('raster_ms'),
                                 detail.get('pixel_pack_ms')))

    timer = QTimer(window)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setInterval(8)
    timer.timeout.connect(beat)

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def panel(name):
        from ..studio.tool_panel_pages import show_tool_panel
        if name == 'fx':
            from ..studio.effects_library_ui import open_library
            open_library(page)
        elif name:
            show_tool_panel(page, name)

    def play(case):
        panel(case.get('panel', 'video'))
        page._seek(case['start_ms'] / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(case.get('settle_ms', 1500))
        for rows in (clock, audio, captions, beats):
            rows.clear()
        page._toggle_playback()
        going = settle(8000, until=lambda: not page.video._paused
                       and page.video._playback_clock.presentation_position_ms() > case['start_ms'] + 300)
        if stacks is not None:
            stacks.case = case['name']
        began = time.perf_counter()
        # The window's own event loop runs here, as it does for the user.
        from PySide6.QtCore import QEventLoop
        loop = QEventLoop()
        QTimer.singleShot(round(case['seconds'] * 1000), loop.quit)
        loop.exec()
        ended = time.perf_counter()
        if stacks is not None:
            stacks.case = None
        if case.get('shot'):
            try:
                # The window grab leaves mpv's native picture black: mpv saves what it shows, overlays included.
                page.video.controller.screenshot_to_file(str(output / f"{case['name']}-mpv.png"), mode='window', fast=True)
                window.grab().save(str(output / f"{case['name']}.png"))
            except Exception:  # noqa: BLE001 - a picture is evidence, not a check
                pass
        if not page.video._paused:
            page._toggle_playback()
        settle(400)
        uploads = [r for r in list(page.video._video_upload_samples.copy()) if began <= (r.get('applied_at') or 0) <= ended]
        row = dict(name=case['name'], panel=case.get('panel', 'video'), started=going,
                   **summarize(began, ended, uploads, clock, audio, captions, beats, case.get('windows') or ()))
        (output / f"uploads-{case['name']}.json").write_text(json.dumps(
            [[round(r['applied_at'] - began, 4), [x['pts_ms'] for x in r.get('layers', ())], round(r.get('composition_ms') or 0, 1),
              round(r.get('total_ms') or 0, 1), bool(r.get('accepted')),
              round((at_time(clock, r['applied_at']) or 0), 1)] for r in uploads]), 'utf-8')
        moving = [c for c in captions if began <= c[0] <= ended]
        if moving:
            row.update(caption_raster_ms=spread([c[3] for c in moving]), caption_pack_ms=spread([c[4] for c in moving]))
        scene = page.video_compositor
        row['preview_scale'] = getattr(scene, '_preview_scale', None)
        row['decoded'] = sorted({(f.width, f.height) for f in scene._async_compositor.frames.values()}) if getattr(scene, '_async_compositor', None) else None
        row['mpv'] = {k: v for k, v in (page.video.controller.observed_properties() or {}).items()
                      if k in ('estimated-vf-fps', 'frame-drop-count', 'decoder-frame-drop-count', 'avsync', 'hwdec-current')}
        result['cases'].append(row)
        (output / 'partial.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def favourites(restarted):
        """2026-12-09 收藏与自定义卡片: star a caption card and an effect card with the mouse, customise
        the caption card, show both pages filtered to favourites; after a restart, show what held."""
        from PySide6.QtCore import QRectF
        from PySide6.QtTest import QTest
        from ..caption_style.motion_card_prefs import prefs
        from ..design.card_grid import star_rect
        from ..studio.effects_library_ui import ROLE, _picture_rect
        from ..studio.tool_panel_pages import show_effects_library, show_tool_panel
        store = prefs()
        record = result.setdefault('favourites', {})
        record['restarted'] = restarted
        record['at_start'] = json.loads(json.dumps(dict(favourites=sorted(store.favourites), cards=store.cards)))
        show_tool_panel(page, 'motion')
        page.motion_page.segments[0].click()
        settle(1500)
        inspector = page.motion_inspector
        tiles = inspector.cards
        settle(1500)
        stage = inspector.stages[inspector.tabs.currentIndex()]
        shown = [tile for (tile_stage, _key), tile in tiles.items() if tile_stage == stage]
        if not restarted:
            tile = shown[1]
            QTest.mouseClick(tile, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             star_rect(QRectF(tile.preview.geometry())).center().toPoint())
            store.customise(tile.card_key, alias='我的入场', sample_text='兔白你好',
                            background=dict(mode='color', color='#2d6cdf'))
        inspector.favourite_chips[stage].setChecked(True)
        settle(3000)
        record['caption_cards_shown'] = [tile.card_key for tile in shown if not tile.isHidden()]
        window.grab().save(str(output / f"favourites-caption{'-restart' if restarted else ''}.png"))
        inspector.favourite_chips[stage].setChecked(False)
        library = show_effects_library(page)
        settle(1500)
        if not restarted:
            item = next(library.cards.item(row) for row in range(library.cards.count())
                        if library.cards.item(row).data(ROLE) == 'vhs')
            library.cards.scrollToItem(item)
            settle(300)
            QTest.mouseClick(library.cards.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             star_rect(_picture_rect(library.cards, library.cards.visualItemRect(item))).center().toPoint())
            store.customise('effect/vhs', alias='我的磁带')
        library.favourite_button.setChecked(True)
        settle(3000)
        record['effect_cards_shown'] = [library.cards.item(row).data(ROLE) for row in range(library.cards.count())]
        window.grab().save(str(output / f"favourites-effects{'-restart' if restarted else ''}.png"))
        library.favourite_button.setChecked(False)
        settle(1500)
        if not restarted:
            # The star of a card that is not a favourite shows while the pointer is on the card
            # (a hover event: the real pointer is left alone), then the right-click menu and its window.
            from PySide6.QtCore import QEvent, QPointF as _Point
            from PySide6.QtGui import QHoverEvent
            from ..caption_style.motion_card_prefs import add_menu_items, customise_card
            from ..design.studio_theme import create_studio_menu
            other = library.cards.item(1)
            centre = _Point(library.cards.visualItemRect(other).center())
            for kind in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
                QApplication.sendEvent(library.cards.viewport(), QHoverEvent(kind, centre, centre, _Point(-1, -1)))
            settle(400)
            library.cards.viewport().grab().save(str(output / 'favourites-hover.png'))
            menu = create_studio_menu(library.cards, theme_on_show=True)
            add_menu_items(menu, 'effect/vhs', 'VHS', parent=library)
            menu.popup(library.cards.viewport().mapToGlobal(library.cards.visualItemRect(other).center()))
            settle(400)
            menu.grab().save(str(output / 'favourites-menu.png'))
            menu.close()

            def shoot(dialog):
                QTimer.singleShot(700, lambda: (dialog.grab().save(str(output / 'favourites-dialog.png')), dialog.reject()))
            customise_card(window, shown[1].card_key, shown[1].label, caption=True, after=shoot)
        record['at_end'] = json.loads(json.dumps(dict(favourites=sorted(store.favourites), cards=store.cards)))

    def new_cards():
        """2026-12-09: the new 画面效果 and 过渡 cards (the end of each list) and the new 字幕入场 tiles."""
        from ..studio.tool_panel_pages import show_effects_library, show_tool_panel
        library = show_effects_library(page)
        for segment, shot in ((1, 'new-cards-effects.png'), (2, 'new-cards-transitions.png')):
            page.motion_page.segments[segment].click()
            settle(800)
            library.cards.scrollToBottom()
            for _ in range(8):                 # the cards' loops render a few pictures each turn
                library._advance_cards()
                settle(300)
            library.cards.viewport().grab().save(str(output / shot))
        show_tool_panel(page, 'motion')
        page.motion_page.segments[0].click()
        settle(1200)
        inspector = page.motion_inspector
        stage = inspector.stages[inspector.tabs.currentIndex()]
        inspector.filter(stage, 'all')
        settle(4000)
        inspector._grid_hosts[stage].grab().save(str(output / 'new-cards-caption.png'))

    def media_pool():
        """2026-12-09: 素材库 cards fill each row with the tool panel narrow, medium and wide."""
        from ..projects.studio_project import MediaAsset
        from ..studio.tool_panel_pages import show_tool_panel
        source = page.project.media_pool[0]
        names = ('开场空镜', '采访-主机位', '采访-侧机位，名字特别长需要省略', 'B-roll 街景', '产品特写', '片尾字幕底',
                 '航拍', '屏幕录制', '手持跟拍', '延时摄影', '慢动作')
        for number, name in enumerate(names):
            page.project.media_pool.append(MediaAsset(
                asset_id=f'audit-pool-{number}', canonical_source=source.canonical_source, display_name=name,
                duration_ms=source.duration_ms, video_metadata=dict(source.video_metadata),
                audio_metadata=dict(source.audio_metadata)))
        pool = page.media_pool_panel
        pool.refresh()
        show_tool_panel(page, 'media')
        splitter = page.upper_splitter
        sizes = splitter.sizes()
        rows = []
        for label, width in (('narrow', 360), ('medium', 560), ('wide', 820)):
            splitter.setSizes([sizes[0], sum(sizes) - sizes[0] - width, width])
            settle(2500)
            view = pool.assets
            rects = [view.visualRect(view.model().index(row, 0)) for row in range(view.model().rowCount())]
            first = [rect for rect in rects if rect.top() == rects[0].top()]
            rows.append(dict(panel=splitter.sizes()[-1], row_width=view.row_width(), viewport=view.viewport().width(),
                             columns=len(first), card=view.card_width, right_gap=view.row_width() - first[-1].right() - 1))
            page.context_panel.grab().save(str(output / f'media-pool-{label}.png'))
        (output / 'media-pool.json').write_text(json.dumps(rows, indent=1), 'utf-8')
        splitter.setSizes(sizes)

    def motion_split(restarted):
        """2026-12-09 变换页: names whole, the divider lights under the mouse and drags, the share holds
        after a restart. The caption's list: the clip's 视频 list has a fixed left column since draft
        A3 (``transform_card_audit``)."""
        from PySide6.QtCore import QPoint, QRect, QSettings
        from PySide6.QtGui import QFont, QFontMetrics
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QScrollArea
        from ..studio.tool_panel_pages import show_tool_panel
        record = result.setdefault('motion_split', {})
        page.select_cue(page.project.cues[0].id)
        show_tool_panel(page, 'video')
        splitter = page.upper_splitter
        sizes = splitter.sizes()
        splitter.setSizes([sizes[0], sum(sizes) - sizes[0] - 640, 640])   # the same width in both starts
        settle(1500)
        handle = window.windowHandle()       # mouse events through the window system: hover, cursor, drag

        def state(listing):
            needed = {}
            for name, row in listing.rows.items():
                font = QFont(row.label.font()); font.setWeight(QFont.Weight.DemiBold)
                needed[name] = (QFontMetrics(font).horizontalAdvance(row.label.text()), row.label.width())
            return dict(name_w=listing.name_w, value_w=listing.value_w, ratio=listing.split_ratio,
                        saved=QSettings('2ByteASR', '2ByteASR').value(listing.split_key), width=listing.width(),
                        names_needed_and_shown=needed, cursor=int(listing.divider.cursor().shape().value),
                        hot=listing.divider.hot)

        def shot(listing, name):
            holder = listing.parentWidget()
            while holder is not None and not isinstance(holder, QScrollArea):
                holder = holder.parentWidget()
            if holder is not None:
                holder.ensureWidgetVisible(listing)
            settle(500)
            corner = listing.mapTo(window, QPoint(0, 0))
            window.grab(QRect(corner.x() - 8, corner.y() - 30, listing.width() + 16, listing.height() + 40)).save(
                str(output / f'{name}.png'))

        listing = page.caption_transform_panel.motion_list
        if restarted:
            record['restart'] = state(listing)
            shot(listing, 'motion-split-restart')
            return
        QSettings('2ByteASR', '2ByteASR').remove(listing.split_key)
        listing.reset_split()
        settle(400)
        record['default'] = state(listing)
        shot(listing, 'motion-split-default')
        divider = listing.divider
        on_handle = lambda dx=0: divider.mapTo(window, QPoint(4 + dx, divider.height() // 2))  # noqa: E731
        # Qt sends enter / leave only between two widgets it saw the mouse over: start on the timeline.
        QTest.mouseMove(handle, page.timeline.mapTo(window, QPoint(40, 40)))
        settle(200)
        QTest.mouseMove(handle, on_handle())
        settle(400)
        record['hover'] = state(listing)
        record['hover']['cursor_under_mouse'] = int(app.widgetAt(divider.mapToGlobal(QPoint(4, 20))) is divider)
        shot(listing, 'motion-split-hover')
        start = on_handle()
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        for step in range(1, 10):
            QTest.mouseMove(handle, start + QPoint(10 * step, 0))
            settle(30)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(90, 0))
        settle(600)
        record['dragged'] = state(listing)
        shot(listing, 'motion-split-dragged')
        QTest.mouseMove(handle, page.timeline.mapTo(window, QPoint(40, 40)))   # off the handle
        settle(300)
        record['left'] = dict(hot=divider.hot)

    def chapter_looks():
        """「外观」 of the 章节进度条 window: looks clicked, AI 设计 and 存为我的外观, the preview of each."""
        from PySide6.QtWidgets import QInputDialog, QScrollArea
        from ..providers import llm_config
        from ..studio import chapter_bar_ai
        from ..studio.chapter_wizard import open_chapter_wizard
        panel('video')
        page._seek(3.5 * 14)                      # paused inside the fourth chapter
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(1500)
        dialog = open_chapter_wizard(page)
        settle(1200)
        cards = dialog.panel.looks
        area = dialog.findChild(QScrollArea)

        def show_card(name):
            if area is not None:
                area.verticalScrollBar().setValue(cards.card.y() - 8)
            settle(500)
            dialog.grab().save(str(output / name))

        state = lambda: dict(page.project.studio_state.get('chapter_bar') or {})  # noqa: E731
        record = dict(looks={})
        show_card('chapter-looks-dialog.png')
        for key in ('neon', 'steps', 'comic', 'bunny', 'sport'):
            cards.tiles[key].click()
            settle(2500)
            page.video.controller.screenshot_to_file(str(output / f'chapter-look-{key}.png'), mode='window', fast=True)
            record['looks'][key] = dict(checked=cards.tiles[key].isChecked(), look=state().get('look'),
                                        shape=state().get('shape'), playhead=state().get('playhead'))
        # AI 设计: the test profile has no API key, so the model is replaced by a fixed answer; the
        # rest (thread, status, one undo step, the preview) is the window's own.
        real = (chapter_bar_ai.design_look, llm_config.text_ai_key_missing, QInputDialog.getText)
        answer = dict(name='赛博霓虹', look=dict(shape='slant', fill='stripes', glow=80, played='#00e5ff',
                                                 played_end='#ff3df2', track='#1a1033', track_opacity=75,
                                                 plate='none', playhead='text', playhead_text='⚡',
                                                 playhead_color='#ffffff', playhead_size=44, height=16))
        chapter_bar_ai.design_look = lambda *_a, **_k: chapter_bar_ai.parse_design(json.dumps(answer, ensure_ascii=False))
        llm_config.text_ai_key_missing = lambda *_a, **_k: False
        QInputDialog.getText = staticmethod(lambda *_a, **_k: ('我的赛博霓虹', True))
        try:
            before = page.undo_stack.count() if hasattr(page, 'undo_stack') else None
            cards.ai_input.setText('赛博朋克霓虹，带闪电')
            cards.ai_button.click()
            settle(5000, until=lambda: cards._job is None)
            settle(2500)
            page.video.controller.screenshot_to_file(str(output / 'chapter-look-ai.png'), mode='window', fast=True)
            record['ai'] = dict(look=state().get('look'), status=cards.status.text(), shape=state().get('shape'),
                                undo_steps=(page.undo_stack.count() - before) if before is not None else None)
            cards.save_button.click()
            settle(800)
            record['mine'] = [tile.text() for tile in cards.mine_tiles]
            record['mine_checked'] = [tile.isChecked() for tile in cards.mine_tiles]
            show_card('chapter-looks-mine.png')
            page.undo_stack.undo()
            settle(1500)
            record['after_undo'] = state().get('look')
        finally:
            chapter_bar_ai.design_look, llm_config.text_ai_key_missing, QInputDialog.getText = real
        bar_of = area.horizontalScrollBar() if area is not None else None
        record['sideways_scroll'] = bool(bar_of is not None and bar_of.maximum() > 0)
        dialog.close()
        (output / 'chapter-looks.json').write_text(json.dumps(record, ensure_ascii=False, indent=1), 'utf-8')

    def ui_shot(name):
        """Pictures of a feature's own controls in the real window (2026-12-09: 章节进度条)."""
        if name == 'chapter_looks':
            chapter_looks()
            return
        if name in ('motion_split', 'motion_split_restart'):
            motion_split(name == 'motion_split_restart')
            return
        if name == 'new_cards':
            new_cards()
            return
        if name == 'media_pool':
            media_pool()
            return
        if name in ('favourites', 'favourites_restart'):
            favourites(name == 'favourites_restart')
            return
        if name != 'chapter_bar':
            return
        from PySide6.QtWidgets import QScrollArea
        from ..studio.chapter_wizard import open_chapter_wizard
        panel('video')
        page._seek(3.5 * 14)                      # paused inside the fourth chapter
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(2000)
        page.video.controller.screenshot_to_file(str(output / 'chapter-bar-paused-mpv.png'), mode='window', fast=True)
        card = getattr(page, 'chapter_bar_card', None)
        if card is not None:
            card.set_expanded(True)
            holder = card.parentWidget()
            while holder is not None and not isinstance(holder, QScrollArea):
                holder = holder.parentWidget()
            settle(300)
            if holder is not None:
                holder.ensureWidgetVisible(card)
        settle(600)
        window.grab().save(str(output / 'chapter-bar-card.png'))
        dialog = open_chapter_wizard(page)
        settle(1200)
        dialog.grab().save(str(output / 'chapter-bar-dialog.png'))
        area = dialog.findChild(QScrollArea)
        if area is not None:
            area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
            settle(400)
            dialog.grab().save(str(output / 'chapter-bar-dialog-2.png'))
        dialog.close()

    def run_all():
        nonlocal page
        try:
            window.showNormal()
            window.resize(*spec.get('window', (1920, 1080)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)      # the PCM transport and its clock still run
            settle(4000)
            result['canvas'] = [page.video.width(), page.video.height(), page.video.devicePixelRatioF()]
            timer.start()
            if stacks is not None:
                stacks.start()
            for case in spec['cases']:
                try:
                    play(case)
                except Exception:  # noqa: BLE001 - keep measuring the rest
                    result['errors'].append(f"{case['name']}\n{traceback.format_exc()}")
            for shot in spec.get('ui_shots', ()):
                try:
                    ui_shot(shot)
                except Exception:  # noqa: BLE001
                    result['errors'].append(f"{shot}\n{traceback.format_exc()}")
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        timer.stop()
        if stacks is not None:
            stacks.stop.set()
            (output / 'stacks.json').write_text(json.dumps(stacks.report(), ensure_ascii=False, indent=1), 'utf-8')
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['cases'] or spec.get('ui_shots')) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
