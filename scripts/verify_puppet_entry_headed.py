"""Real-window check of 「做成木偶」 and the core pack behind it (2026-12-10).

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_puppet_entry_headed.py --out Z:/2ByteASR/tmp/puppet-animation/headed/shots

Builds the puppet core pack with scripts/build_puppet_pack.py (its local lock override, so no
network), then starts a Studio page from this source tree twice, each time on a private Windows
desktop with its own data, model and settings folders under ``<--out>/../runs/<time>/``. The
user's desktop, mouse and keyboard are never touched: menus, questions and buttons are driven with
Qt's own events. Pictures are taken with ``QWidget.grab()``, those of the making with PrintWindow, which
also sees mpv's film.

  offered  TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK names the local lock. The picture on V2 has 做成木偶 on
           its menu, the picture on the main track has it off with the reason, the film has none.
           Picking it asks; 以后再说 leaves the pack 'missing'; picked again, 下载 shows the
           progress window and ends with 木偶核心包已就绪 shown whole on the status line and no
           notice; picked once more, the picture is made a puppet: 已做成木偶 on the status line, one
           undo step, and the film's area of the window looks as before (CHANGED at most, mean of
           255, without the selection's outline), right away and once the real engine draws, and
           after undo. With the installed entry file changed, a notice says it cannot start and to
           download it again; no node process is left. The local install takes a fraction of a
           second, so it is held 1.5 s before it starts to photograph the window.
  workshop The same override, the model workshop alone at 1600 px: 扩展组件 shows one card per
           offered component (未安装, 下载); the search box, 排序与筛选, 模型详情 and the detail
           column are hidden while it shows and come back as they were with the first speech tab;
           下载 on the card installs the pack (已就绪, 卸载).
  storage  The same override with the pack installed first: storage management lists it as
           扩展组件 with its size; 卸载 asks, then the pack is gone from the disk and the list.
  shipped  No override: the menus have no entry, nothing of twobyteasr.puppet is loaded, and
           the model workshop has no 扩展组件 tab.

Prints ``PASS|FAIL <check>`` per check, saves PNGs into --out and exits 0 only when every check
passed. The whole run is limited to --timeout seconds (at most 300); a child still running then is
ended with its process tree.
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
MAKE, MADE = '做成木偶', '已做成木偶'
CHANGED = .35           # as tests/test_puppet_make.py
PHASES = ('offered', 'workshop', 'storage', 'shipped')


# ---------------------------------------------------------------- the child: one real window

def run_window(phase: str, work: Path, out: Path) -> dict:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMenu
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.test_isolation import require_isolated_paths
    app = QApplication.instance() or QApplication(['verify-puppet-entry'])
    apply_application_theme(app, 'grape')
    result = dict(phase=phase, passed=False, checks=[], screenshots=[])

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def shot(widget, name):
        target = out / f'{name}.png'
        if widget is not None and widget.grab().save(str(target)):
            result['screenshots'].append(str(target))
        return target

    def wait(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(15)
        return bool(predicate())

    def answer_question(choice, name, notes):
        """Click ``choice`` on the next question or notice window (知道了 is 'ok'), after photographing it."""
        from twobyteasr.app.candy_message import CandyMessage

        def look():
            if notes.get('answered'):
                return
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, CandyMessage) and widget.isVisible():
                    notes['answered'] = True       # before waiting: the timer fires again meanwhile
                    QTest.qWait(250)
                    if name:
                        shot(widget, name)
                    notes.update(heading=widget.text(), detail=widget.informativeText(),
                                 tiles=[tile.title.text() for tile in widget.tiles.values()])
                    QTest.mouseClick(widget.tiles[choice], Qt.MouseButton.LeftButton)
                    return
        poll = QTimer()
        poll.setInterval(50)
        poll.timeout.connect(look)
        poll.start()
        return poll

    printed = []
    try:
        require_isolated_paths(phase, emit=printed.append)
        check(f'{phase}: data, model and settings folders are isolated', True, printed)
    except SystemExit as stop:
        check(f'{phase}: data, model and settings folders are isolated', False, [str(stop), *printed])
        return result
    if phase == 'workshop':
        _workshop_window(app, check, shot, wait)
        result['passed'] = all(item['passed'] for item in result['checks'])
        return result
    if phase == 'storage':
        _storage_window(app, check, shot, wait, answer_question)
        result['passed'] = all(item['passed'] for item in result['checks'])
        return result

    from twobyteasr.local_models import optional_components as oc
    from twobyteasr.studio import puppet_entry
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    project_path = _project(work / 'project')
    page = SubtitleStudioPage()
    page.resize(1520, 960)
    page.show()
    ready = []
    page.open_project(project_path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
    if not wait(lambda: ready and hasattr(page, 'layer_cards'), 60):
        check(f'{phase}: the project opens', False)
        return result
    page.video.set_paused(True)
    picture = next(a for a in page.project.media_pool if a.canonical_source.endswith('portrait.png'))
    film_track, picture_track = page.project.video_tracks
    picture_clip = picture_track.clips[0]
    main_picture = next(c for c in film_track.clips if c.asset_id == picture.asset_id)

    def plus_menu(name):
        button = page.timeline_add_track_button
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        menu = button.menu()
        wait(menu.isVisible, 5)
        QTest.qWait(150)
        if name:
            shot(menu, name)
        actions = {action.text(): action for action in menu.actions() if action.text()}
        menu.close()
        app.processEvents()
        return actions

    def clip_menu(track, clip, name):
        """The clip's right-click menu as shown (photographed, then closed): its texts and actions."""
        seen = {}

        def inspect():
            popup = QApplication.activePopupWidget()
            if isinstance(popup, QMenu) and popup.isVisible() and not seen:
                seen['menu'] = popup
                QTest.qWait(100)
                if name:
                    shot(popup, name)
                seen['actions'] = {action.text(): action for action in popup.actions() if action.text()}
                popup.close()
        poll = QTimer()
        poll.setInterval(50)
        poll.timeout.connect(inspect)
        poll.start()
        try:
            page._show_video_track_menu(track.id, clip.id, page.mapToGlobal(page.rect().center()))
        finally:
            poll.stop()
        actions = seen.get('actions', {})
        return list(actions), actions

    if phase == 'shipped':
        actions = plus_menu('11-plus-menu-without-pack')
        check('shipped: the "+" menu has nothing of puppets', bool(actions) and not any('木偶' in text for text in actions), sorted(actions))
        texts, _actions = clip_menu(picture_track, picture_clip, '12-picture-menu-without-pack')
        check('shipped: the picture clip menu has no 做成木偶', bool(texts) and MAKE not in texts, texts)
        loaded = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))
        check('shipped: nothing of twobyteasr.puppet is loaded', loaded == [] and not puppet_entry.entry_visible(), loaded)
        workshop = _open_workshop(app, wait)
        shot(workshop, '13-workshop-without-pack')
        tabs = [button.text() for button in _workshop_tabs(workshop)]
        loaded = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet')
                        or name.endswith('optional_components_ui'))
        check('shipped: the model workshop has no 扩展组件 tab and loads nothing for components',
              bool(tabs) and '扩展组件' not in tabs and loaded == [], dict(tabs=tabs, loaded=loaded))
        _close(workshop, app)
        result['passed'] = all(item['passed'] for item in result['checks'])
        _close(page, app)
        return result

    actions = plus_menu('01-plus-menu')
    check('offered: the "+" menu has nothing of puppets', bool(actions) and not any('木偶' in text for text in actions), sorted(actions))
    texts, _actions = clip_menu(picture_track, picture_clip, '02-picture-menu')
    check('offered: the picture clip menu has 做成木偶', MAKE in texts, texts)
    film, _actions = clip_menu(film_track, film_track.clips[0], '')
    check('offered: the film clip menu has no 做成木偶', bool(film) and MAKE not in film, film)

    texts, actions = clip_menu(film_track, main_picture, '09-main-track-picture-menu')
    off = next((action for text, action in actions.items() if text.startswith(MAKE)), None)
    check('offered: on the main track 做成木偶 is off and says why', off is not None and not off.isEnabled()
          and off.text() == '做成木偶（先把图片移到上层轨道）', texts)

    notes = {}
    texts, actions = clip_menu(picture_track, picture_clip, '')
    poll = answer_question('later', '03-question', notes)
    if MAKE in actions:
        actions[MAKE].trigger()                    # blocks while the question is open
    poll.stop()
    check('offered: picking 做成木偶 asks first', notes.get('answered') and notes.get('tiles') == ['下载', '以后再说']
          and '木偶动画要先下载核心包' in notes.get('detail', ''), notes)
    app.processEvents()
    check('offered: after 以后再说 the pack is still missing', oc.status(CORE) == 'missing'
          and not (oc.components_root() / '.downloads' / CORE).exists(), oc.status(CORE))

    real_install = oc.install

    def photographed_install(component_id, *, progress, cancelled):
        progress(0, 1)
        held = time.monotonic() + 1.5
        while time.monotonic() < held and not cancelled():
            time.sleep(.05)
        real_install(component_id, progress=progress, cancelled=cancelled)
    oc.install = photographed_install
    notes = {}
    poll = answer_question('download', '04-question-again', notes)
    texts, actions = clip_menu(picture_track, picture_clip, '')
    if MAKE in actions:
        actions[MAKE].trigger()                    # the entry of the menu just shown; blocks while asking
    poll.stop()
    check('offered: picking 做成木偶 asks again and 下载 is chosen', notes.get('answered') and MAKE in texts, notes)
    from twobyteasr.app.busy_dialog import BusyDialog

    def progress_window():
        return next((w for w in page.findChildren(BusyDialog) if w.isVisible()), None)
    appeared = wait(lambda: progress_window() is not None, 10)
    if appeared:
        QTest.qWait(300)
        window = progress_window()
        shot(window, '05-progress')
        check('offered: the progress window shows while downloading',
              window is not None and window.label.text() == '正在下载木偶动画核心包', window.label.text() if window else None)
    else:
        check('offered: the progress window shows while downloading', False)
    unexpected = {}
    poll = answer_question('ok', 'unexpected-notice-after-download', unexpected)   # would block the wait below
    finished = wait(lambda: page.save_state.text() == '木偶核心包已就绪', 60)
    QTest.qWait(400)
    poll.stop()
    oc.install = real_install
    shot(page.window(), '06-downloaded')
    label = page.save_state
    shot(label, '06-status-line')
    room = label.contentsRect().width()
    whole = label.fontMetrics().elidedText(label.text(), Qt.TextElideMode.ElideRight, room) == label.text()
    check('offered: the download ends with 木偶核心包已就绪, shown whole, and no notice',
          finished and whole and not unexpected and oc.status(CORE) == 'ready' and progress_window() is None,
          dict(line=label.text(), room=room, needed=label.fontMetrics().horizontalAdvance(label.text()),
               notice=unexpected, status=oc.status(CORE)))

    import numpy as np
    import psutil
    compositor, shown = page.video_compositor, {}

    def nodes():
        return [child.pid for child in psutil.Process().children(recursive=True) if 'node' in child.name().lower()]

    def window(name=''):
        """(the window with mpv's film, the film's area in it), by PrintWindow; saved when named."""
        import ctypes
        from ctypes import wintypes
        from PySide6.QtCore import QPoint
        from scripts.capture_process_window import print_window
        box, hwnd = wintypes.RECT(), int(page.window().winId())
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(box))
        picture = print_window(hwnd, (box.left, box.top, box.right, box.bottom)).convert('RGB')
        if name:
            picture.save(out / f'{name}.png')
            result['screenshots'].append(str(out / f'{name}.png'))
        corner = compositor.mapToGlobal(QPoint(0, 0))
        x, y = corner.x() - box.left, corner.y() - box.top
        return np.asarray(picture.crop((x, y, x + compositor.width(), y + compositor.height()))).astype(np.int16)

    def settled(name):
        """The film's area without the selection's outline, whose size follows the clip's sheet."""
        QTest.qWait(400)
        window(name)
        compositor.set_selected_clip('')
        compositor._render_composition()
        QTest.qWait(250)
        shown[name] = window()
        compositor.set_selected_clip(page.timeline.selected_video_clip_id)
        app.processEvents()

    def differs(name):
        return round(float(np.abs(shown[name] - shown['07-before-making']).mean()), 3)

    def clip_now():
        return next(c for t in page.project.video_tracks for c in t.clips if c.id == picture_clip.id)
    from twobyteasr.puppet.engine_renderer import EngineRenderer
    drawn, render = [], EngineRenderer.render

    def noting_render(self, request):
        frame = render(self, request)
        if frame is not None:
            drawn.append(request.purpose)
        return frame
    EngineRenderer.render = noting_render
    page._video_clip_selected(picture_track.id, picture_clip.id)
    page._seek(.4)
    QTest.qWait(1500)                                          # mpv's frame at 400 ms, for good
    settled('07-before-making')
    plain = shown['07-before-making']
    unexpected = {}
    poll = answer_question('ok', 'unexpected-notice-after-making', unexpected)
    steps, started = page.undo_stack.count(), time.monotonic()
    texts, actions = clip_menu(picture_track, clip_now(), '')
    if MAKE in actions:
        actions[MAKE].trigger()
    made = wait(lambda: page.save_state.text() == MADE, 30)
    took = round(time.monotonic() - started, 2)
    label = page.save_state
    shot(label, '07-status-line')
    whole = label.fontMetrics().elidedText(label.text(), Qt.TextElideMode.ElideRight, label.contentsRect().width()) == label.text()
    check('offered: picked with the pack installed, the picture is a puppet, in one undo step, said on the status line',
          made and whole and not unexpected and 'puppet' in clip_now().effects and page.undo_stack.count() == steps + 1
          and page.undo_stack.undoText() == MAKE, dict(line=label.text(), seconds=took, notice=unexpected))
    settled('07-made')
    wait(lambda: drawn, 15)                                    # the engine's own frame, given to the preview
    QTest.qWait(500)
    asked = len(drawn)
    settled('07-made-engine-draws')
    asked = len(drawn) - asked
    check('offered: the picture stays as it was, from the still and from the engine, and the clip stays selected',
          plain.std() > 10 and asked and max(differs('07-made'), differs('07-made-engine-draws')) <= CHANGED
          and page.timeline.selected_video_clip_id == picture_clip.id,
          dict(still=differs('07-made'), engine=differs('07-made-engine-draws'), engine_frames_for_the_last_picture=asked, limit=CHANGED))
    result['measured'] = dict(seconds_from_menu_to_done=took, still=differs('07-made'), engine=differs('07-made-engine-draws'),
                              engine_frames_for_the_last_picture=asked)
    texts, _actions = clip_menu(picture_track, clip_now(), '07-puppet-menu')
    check('offered: the puppet has no 做成木偶 any more', bool(texts) and not any(text.startswith(MAKE) for text in texts), texts)
    page.undo_stack.undo()
    settled('07-undone')
    poll.stop()
    check('offered: one undo brings the picture back', 'puppet' not in clip_now().effects and differs('07-undone') <= CHANGED,
          dict(changed=differs('07-undone')))
    result['measured'].update(undone=differs('07-undone'))
    from twobyteasr.puppet import picture as puppet_picture
    puppet_picture.close_all()                                 # the app does it when it ends

    entry = oc.install_dir(CORE) / 'engine' / 'index.ts'
    data = bytearray(entry.read_bytes())
    data[0] ^= 0x01
    entry.write_bytes(bytes(data))                 # the installed engine no longer matches the registry
    notes = {}
    poll = answer_question('ok', '08-cannot-start-notice', notes)
    texts, actions = clip_menu(picture_track, clip_now(), '')
    if MAKE in actions:
        actions[MAKE].trigger()
    wait(lambda: notes.get('answered'), 30)
    QTest.qWait(200)
    poll.stop()
    check('offered: a changed engine file gives a notice that says to download it again',
          notes.get('heading') == '木偶动画核心包不能启动' and '请重新下载' in notes.get('detail', ''), notes)
    QTest.qWait(300)
    left = nodes()
    check('offered: no node process is left', left == [], left)
    result['passed'] = all(item['passed'] for item in result['checks'])
    _close(page, app)
    return result


def _open_workshop(app, wait):
    """The model workshop as the app shows it, at a desktop width (detail column beside the list)."""
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage
    page = ModelWorkshopPage(ROOT, {'models': {}})
    page.resize(1600, 900)
    page.show()
    wait(lambda: False, .6)                        # let it lay out
    return page


def _workshop_tabs(page):
    from PySide6.QtWidgets import QPushButton
    return [button for button in page.findChildren(QPushButton, 'workshopTab') if button.isVisible()]


def _workshop_window(app, check, shot, wait) -> None:
    """扩展组件: one card per offered component; the model list's tools and detail column hide while it
    shows and come back with 主力转写; 下载 on the card installs it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.local_models import optional_components as oc
    page = _open_workshop(app, wait)
    try:
        tabs = {button.text(): button for button in _workshop_tabs(page)}
        check('workshop: the 扩展组件 tab is there', '扩展组件' in tabs, sorted(tabs))
        if '扩展组件' not in tabs:
            return
        tools = dict(search=page.search, sort=page.sort_filter_button, details=page.compact_details_button,
                     column=page._responsive_detail)

        def shown():
            return {name: widget.isVisible() for name, widget in tools.items()}
        before, sizes = shown(), page._responsive_split.sizes()
        shot(page, '21-workshop-models')
        QTest.mouseClick(tabs['扩展组件'], Qt.MouseButton.LeftButton)
        wait(lambda: page.__dict__.get('components_panel') is not None and page.components_panel.isVisible(), 10)
        QTest.qWait(300)
        shot(page, '22-workshop-components')
        panel = page.components_panel
        from twobyteasr.local_models.optional_components_ui import available_ids
        cards = panel._cards
        states = {key: (card.state.text(), card.action.text()) for key, card in cards.items()}
        check('workshop: one card per offered component, each 未安装 with 下载',
              panel.card_ids() == available_ids() and CORE in cards
              and all(state == ('未安装', '下载') for state in states.values()), states)
        check('workshop: the search box, 排序与筛选, 模型详情 and the detail column are hidden',
              shown() == dict(search=False, sort=False, details=False, column=False), dict(before=before, now=shown()))
        left = {button.text(): (button.width(), button.sizeHint().width())
                for button in (page.ai_segmentation_button, page.task_settings_button)}
        check('workshop: the two buttons left keep their own width',
              all(button.isVisible() for button in (page.ai_segmentation_button, page.task_settings_button))
              and all(width <= hint + 2 for width, hint in left.values()), left)
        primary = next(button for button in page.tab_group.buttons() if button.property('role') == 'primary')
        QTest.mouseClick(primary, Qt.MouseButton.LeftButton)
        wait(lambda: not panel.isVisible(), 5)
        QTest.qWait(300)
        shot(page, '23-workshop-models-again')
        check(f'workshop: {primary.text()} brings the model list and its tools back as they were',
              shown() == before and page._responsive_split.sizes() == sizes and page._drag_scroll.scroll.isVisible(),
              dict(before=before, now=shown(), sizes=(sizes, page._responsive_split.sizes())))
        QTest.mouseClick(tabs['扩展组件'], Qt.MouseButton.LeftButton)
        wait(panel.isVisible, 5)
        card = cards[CORE]
        QTest.mouseClick(card.action, Qt.MouseButton.LeftButton)
        installed = wait(lambda: card.worker is None and oc.status(CORE) == 'ready', 60)
        QTest.qWait(300)
        shot(page, '24-workshop-installed')
        check('workshop: 下载 on the card installs the pack and the card shows 已就绪 with 卸载',
              installed and (card.state.text(), card.action.text()) == ('已就绪', '卸载') and card.note.isHidden(),
              dict(status=oc.status(CORE), state=card.state.text(), action=card.action.text(), note=card.note.text()))
    finally:
        _close(page, app)


def _storage_window(app, check, shot, wait, answer_question) -> None:
    """Storage management lists the installed pack as 扩展组件 with its size; 卸载 asks, then removes it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel, QPushButton
    from twobyteasr.local_models import optional_components as oc
    from twobyteasr.local_models.model_storage import ModelStorageDialog
    from twobyteasr.local_models.storage_leftovers import size_text
    oc.install(CORE)
    size = size_text(oc.installed_size(CORE))
    dialog = ModelStorageDialog(ROOT, (), lambda: set(), lambda *a: None, lambda *a: None)
    dialog.show()
    try:
        def texts():
            return [label.text() for label in dialog.findChildren(QLabel) if label.isVisible()]

        def pack_row():     # storage management draft A (2026-12-10): name, tag 扩展组件, size in its own column
            return next((row for row in dialog.listed_rows() if row.kind == 'component' and row.key == CORE), None)
        listed = wait(lambda: dialog._scanner is None and pack_row() is not None and '木偶动画核心包' in texts(), 60)
        QTest.qWait(300)
        shot(dialog, '31-storage-row')
        row = pack_row()
        shown = (row.name_label.text(), row.tag.text(), row.size_label.text()) if row else None
        check('storage: the installed pack is listed as 扩展组件 with its size',
              listed and shown == ('木偶动画核心包', '扩展组件', size), dict(expected=size, shown=shown, texts=texts()))
        buttons = [button for button in dialog.findChildren(QPushButton) if button.text() == '卸载' and button.isVisible()]
        check('storage: the row has one 卸载 button', len(buttons) == 1, [button.text() for button in buttons])
        if len(buttons) != 1:
            return
        notes = {}
        poll = answer_question('remove', '32-storage-confirm', notes)
        QTest.mouseClick(buttons[0], Qt.MouseButton.LeftButton)   # blocks while the question is open
        poll.stop()
        check('storage: 卸载 asks first', notes.get('answered') and notes.get('tiles') == ['卸载', '取消']
              and '木偶动画核心包' in notes.get('heading', ''), notes)
        removed = wait(lambda: dialog._action_worker is None and oc.status(CORE) == 'missing'
                       and '木偶动画核心包' not in texts(), 60)
        QTest.qWait(300)
        shot(dialog, '33-storage-removed')
        check('storage: after 卸载 the pack is gone from the disk and from the list',
              removed and not oc.install_dir(CORE).exists(), dict(status=oc.status(CORE), texts=texts()))
    finally:
        _close(dialog, app)


def _project(folder: Path) -> Path:
    """A short generated film on V1 with a still picture after it, and the picture above the film on V2."""
    from PIL import Image, ImageDraw
    from tests.layer_parity import FPS, SIZE, write_movie
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    folder.mkdir(parents=True, exist_ok=True)
    movie = write_movie(folder / 'film.mkv', frames=75)
    picture = folder / 'portrait.png'
    image = Image.new('RGBA', (240, 320), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((60, 20, 180, 140), fill=(250, 210, 170, 255))
    draw.rectangle((50, 140, 190, 310), fill=(90, 120, 220, 255))
    image.save(picture)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 3000, 'puppet-entry', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 2500, '木偶入口')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    still = pool.add_media_asset(project, picture, fingerprint='portrait', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=240, height=320, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    selection = SourceSelection(still.asset_id, 0, 3000, 'video')
    SourceInsertCommand(project, selection, 0, 'new').redo()
    SourceInsertCommand(project, selection, 3000, project.video_tracks[0].id).redo()
    project.validate()
    return save_project(project, folder / 'puppet-entry.2byteproj')


def _close(page, app) -> None:
    try:
        if hasattr(page, 'close_page'):            # the Studio page; the workshop and the dialog just close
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
    (work / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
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
    parser.add_argument('--out', type=Path, required=True, help='folder for the PNGs, under the checkout\'s tmp/')
    parser.add_argument('--timeout', type=int, default=280, help='whole run, seconds (at most 300)')
    parser.add_argument('--child', choices=PHASES, help=argparse.SUPPRESS)
    parser.add_argument('--work', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    sys.path.insert(0, str(ROOT))
    if args.child:
        child(args.child, args.work.resolve(), out)
        return 1                                   # not reached
    if not out.is_relative_to(CHECKOUT / 'tmp'):
        raise SystemExit(f'--out must be under {CHECKOUT / "tmp"}')
    if os.name != 'nt':
        raise SystemExit('the private desktop needs Windows')
    deadline = time.monotonic() + max(30, min(300, args.timeout))
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('[0-9][0-9]-*.png'):
        old.unlink()
    run = out.parent / 'runs' / time.strftime('%Y%m%d-%H%M%S')
    run.mkdir(parents=True)
    (run / 'pack').mkdir()
    lock = build_pack(run / 'pack', min(60, deadline - time.monotonic()))
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    lines, codes = [], []
    for phase in PHASES:
        work = run / phase
        work.mkdir()
        env = {key: value for key, value in os.environ.items()
               if key != LOCK_ENV and not key.upper().startswith(('2BYTEASR_', 'TWOBYTEASR_'))}
        env.update(QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1',
                   TWOBYTEASR_TEST_ROOT=str(work / 'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                   TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        if phase != 'shipped':
            env[LOCK_ENV] = str(lock)
        if phase == 'storage':
            env['TWOBYTEASR_MFA_PREFIX'] = str(work / 'no-mfa')   # no aligner row to scan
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
                lines.append(f"     {json.dumps(item.get('detail'), ensure_ascii=False)[:1500]}")
        if result.get('error'):
            lines.append(f"FAIL {phase}: {result['error']}")
            lines.append(result.get('traceback', '')[-3000:])
        if result.get('measured'):
            lines.append(f"     measured: {json.dumps(result['measured'])}")
        for path in result.get('screenshots', []):
            lines.append(f'     picture: {path}')
    print('\n'.join(lines))
    passed = (len(codes) == len(PHASES) and all(code == 0 for code in codes)
              and not any(line.startswith('FAIL') for line in lines))
    print(f'exit codes {codes}; data under {run}')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
