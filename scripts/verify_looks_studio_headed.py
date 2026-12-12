"""Real-window check of the Looks studio: its own window frame, big picture with the strength pill, film strip, tools
drawer, tool library.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_looks_studio_headed.py --output <tmp dir> [--picture photo.jpg]

A Studio page from source on a private desktop (the user's desktop and mouse are not touched) opens the studio on a
one-second film made from ``--picture`` (a still photo; without it a generated scene). Steps: a look is chosen in
the strip, another is shown by resting the mouse on it; the tool list with tools in three stages and two empty ones
(one card per stage), a tool opened inside its card; the 加工具 page at the top with the mouse resting on a row
(the big picture previews it) and scrolled to the bottom, a tool added from a row, a stage's + opening the page at
that stage with the tick on what the look has; the comparison, the window frame (no Windows title bar, the top bar
is the title area with minimise / maximise / close, a double-click on it maximises, restore, minimise takes the
editor along and the studio comes back with it), 确定 writes one undo step; then the list, an opened tool and the
加工具 page once more in a light theme. Checked: what each step must change, that opening the 加工具 page draws
nothing from the frame, and the largest gap of the event loop while the strip's pictures are drawn on a worker
thread. A screenshot of the whole window (frame and shadow included) after each step, the drawer alone at its own
size for the list and the page, and the two drawings of 主体校正 and 肤色 four times enlarged. Isolated data under the
output folder. Events are sent to the widgets; the real mouse never moves.
"""
from pathlib import Path
import argparse
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]


def write_film(path, picture):
    import av
    import numpy as np
    from PIL import Image
    width, height = 960, 540
    if picture:
        image = Image.open(picture).convert('RGB')
        scale = max(width/image.width, height/image.height)
        image = image.resize((round(image.width*scale), round(image.height*scale)), Image.LANCZOS)
        left, top = (image.width-width)//2, (image.height-height)//2
        frame = np.asarray(image.crop((left, top, left+width, top+height)), np.uint8)
    else:
        y, x = np.mgrid[0:height, 0:width].astype(np.float32)
        sky = np.dstack([90+x/width*60, 120+y/height*40, 200-y/height*80])
        sun = np.exp(-((x-width*.7)**2+(y-height*.35)**2)/(2*60**2))[..., None]*np.array([255, 210, 150])
        ground = (y > height*.62)[..., None]*np.array([-50, -30, -90])
        frame = np.clip(sky+sun+ground, 0, 255).astype(np.uint8)
    with av.open(str(path), 'w') as output:
        stream = output.add_stream('ffv1', rate=25)
        stream.width, stream.height, stream.pix_fmt = width, height, 'bgr0'
        for _ in range(25):
            output.mux(stream.encode(av.VideoFrame.from_ndarray(frame, format='rgb24')))
        output.mux(stream.encode())
    return path, (width, height)


C1_LOOK = dict(tools=dict(diffusion={}, anamorphic={}, grade=dict(grade=dict(temperature=-.15, vibrance=.3, contrast=.12)),
                          halation={}, grain={}))      # the look of the approved draft: three stages, two empty


def run_window(output, picture):
    import time
    import numpy as np
    from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QRect, Qt, QTimer
    from PySide6.QtGui import QColor, QEnterEvent, QFontInfo, QMouseEvent, QPalette, QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel
    from twobyteasr.acceptance.blank_project_audit import _capture
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.playback import color_grading_engine as color
    from twobyteasr.playback import looks_engine as looks
    from twobyteasr.playback import looks_variations as variations
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio import looks_studio_dialog
    from twobyteasr.studio.looks_stage import PILL_INK
    from twobyteasr.studio.looks_tools_ui import _theme
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    apply_application_theme(app, 'plum')               # 炭灰 / 灰绿, the theme of the approved drafts
    result = dict(passed=False, checks=[], screenshots=[], gaps={}, scope=(
        'Standalone Studio page from source on a private desktop, real window; the Looks studio opened on the '
        'selected clip of a one-second film made from a still picture; clicks with QTest, the mouse resting on a '
        'card or library row sent as a move or enter event to that widget.'))

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def shot(name, window=None):
        app.processEvents()
        QTest.qWait(120)
        target = output/f'{name}.png'
        _capture(window or dialog, target)
        result['screenshots'].append(str(target))

    def column_shot(name, window):
        """The drawer alone, at its own size (two device pixels per pixel would be the page's own grab)."""
        app.processEvents()
        target = output/f'{name}.png'
        window.drawer.grab().save(str(target))
        result['screenshots'].append(str(target))

    def shown(window):
        """Windows shows the window (not hidden, not minimised): owned windows are hidden with their owner."""
        import ctypes
        handle = int(window.winId())
        return bool(ctypes.windll.user32.IsWindowVisible(handle)) and not ctypes.windll.user32.IsIconic(handle)

    def wait(predicate, seconds):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(15)
        return bool(predicate())

    def pixels(image):
        return color.rgba_array(image)[..., :3].astype(np.int16)

    def rest_on(widget, point):
        point = QPointF(point)
        QApplication.sendEvent(widget, QMouseEvent(QEvent.MouseMove, point, widget.mapToGlobal(point), Qt.NoButton, Qt.NoButton,
                                                   Qt.NoModifier))

    def enter(widget):
        inside = QPointF(widget.width()/2, widget.height()/2)
        QApplication.sendEvent(widget, QEnterEvent(inside, inside, widget.mapToGlobal(inside)))   # a plain QEvent crashes Qt here

    def leave(widget):
        QApplication.sendEvent(widget, QEvent(QEvent.Leave))

    def inside(widget, outer):
        """``widget``'s rectangle lies within ``outer``'s (both in ``outer``'s coordinates)."""
        box = QRect(widget.mapTo(outer, QPoint(0, 0)), widget.size())
        return outer.rect().contains(box)

    def in_view(widget, scroll):
        top = widget.mapTo(scroll.viewport(), QPoint(0, 0)).y()
        return top >= -1 and top+widget.height() <= scroll.viewport().height()+1

    def cards_report(window):
        tools = window.tools
        cards = list(tools.cards.values())
        separate = all(below.y()-above.geometry().bottom() >= 6 for above, below in zip(cards, cards[1:]))
        empty = all(tools.cards[stage].body.isHidden() and tools.cards[stage].height() == tools.cards[stage].HEAD
                    and tools.cards[stage].count.text() == '未添加' for stage in ('subject', 'matte'))
        homes = all(row.parent() is tools.cards[looks.TOOLS[tool].stage].body for tool, row in tools.rows.items())
        counts = [card.count.text() for card in cards]
        return separate, empty, homes, counts

    def library_report(window):
        library = window.tool_library
        clipped = [tool for tool, row in library.rows.items() if not row.fits()]
        return clipped, library.scroll.widget().height(), library.scroll.viewport().height()

    def open_tool_report(window, tool, stage):
        row = window.tools.rows[tool]
        card = window.tools.cards[stage]
        fields = row.fields
        whole = fields is not None and fields.isVisible() and inside(fields, card)
        wheels = getattr(fields.fields.get('grade'), 'wheels', {}) if fields is not None else {}
        return whole and all(inside(wheel, card) for wheel in wheels.values()), dict(
            fields=None if fields is None else [fields.mapTo(card, QPoint(0, 0)).x(), fields.width()], card=card.width(),
            wheels=len(wheels))

    class Meter:
        """The largest pause of the event loop while something is drawn elsewhere."""
        def __init__(self):
            self.gaps, self.clock, self.timer = [], QElapsedTimer(), QTimer()
            self.timer.setInterval(10)
            self.timer.timeout.connect(lambda: self.gaps.append(self.clock.restart()))

        def __enter__(self):
            self.gaps.clear()
            self.clock.start()
            self.timer.start()
            return self

        def __exit__(self, *_):
            self.timer.stop()

        def largest(self):
            return max(self.gaps) if self.gaps else None

    movie, (width, height) = write_film(output/'film.mkv', picture)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'looks', width=width, height=height),
                              cues=[StudioCue('cue', 0, 900, 'Looks 工作室')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=width, height=height, fps=25)
    path = save_project(project, output/'looks.2byteproj')
    page = SubtitleStudioPage()
    page.resize(1520, 960)
    page.show()
    ready = []
    page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
    if not wait(lambda: ready and hasattr(page, 'layer_cards'), 30):
        raise RuntimeError('the project did not open')
    page.video.set_paused(True)
    page.undo_stack.clear()
    track = page.project.video_tracks[0]
    page.timeline.selected_video_clip_id = track.clips[0].id
    page.timeline.playhead_ms = 400

    clock = QElapsedTimer()
    clock.start()
    dialog = looks_studio_dialog.open_looks_studio(page)
    result['gaps']['open_ms'] = clock.elapsed()
    check('the studio opens on the selected clip', dialog is not None)
    if dialog is None:
        return result
    with Meter() as opening:
        opened = wait(lambda: dialog.picture is not None and dialog.canvas.after is not None, 20)
        drawn = wait(lambda: len(dialog.grid.thumbs) >= len(dialog.library.looks()), 40)
    check('the frame is read and every card of the strip gets its picture', opened and drawn,
          dict(cards=len(dialog.grid.thumbs), looks=len(dialog.library.looks())))
    result['gaps']['thumbnails_ms'] = opening.largest()
    check('the window keeps answering while the cards are drawn (largest gap under 200 ms)',
          (opening.largest() or 0) < 200, opening.largest())
    check('the colour tool is open with temperature and vibrance in view',
          dialog.tools.rows['grade'].fields is not None and dialog.tools.rows['grade'].fields.isVisible()
          and dialog.tools.rows['grade'].fields.fields['grade'].basic['vibrance'].isVisible())
    check('the strength pill floats on the picture', dialog.stage.pill.isVisible()
          and dialog.canvas.picture_rect().contains(QPointF(dialog.stage.pill.geometry().center())))
    heading = dialog.top_bar.findChild(QLabel, 'looksHeading')
    resolved = QFontInfo(heading.font())
    check('the title 「Looks 工作室」 is 16 px bold', heading.font().pixelSize() == 16 and heading.font().bold(),
          dict(px=heading.font().pixelSize(), bold=heading.font().bold(), family=resolved.family(), weight=resolved.weight(),
               resolved_bold=resolved.bold()))
    shot('01-opened')

    grid = dialog.grid
    grid.scrollTo(grid.index_of('teal-orange'))
    app.processEvents()
    QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=grid.visualRect(grid.index_of('teal-orange')).center())
    before = pixels(dialog.canvas.before)
    changed = wait(lambda: dialog.draft.spec.get('preset') == 'teal-orange'
                   and np.abs(pixels(dialog.canvas.after)-before).mean() > 4, 10)
    check('a click on a card applies the look to the picture', changed, dialog.title.text())
    check('the drawer lists the tools of the look', set(dialog.tools.shown()) == set(dialog.draft.spec['tools']) | {'grade'},
          dialog.tools.shown())
    shot('02-look-chosen')

    grid.scrollTo(grid.index_of('noir'))
    app.processEvents()
    rest_on(grid.viewport(), grid.visualRect(grid.index_of('noir')).center())
    grey = wait(lambda: dialog.canvas.tag.startswith('预览') and np.ptp(pixels(dialog.canvas.after), axis=-1).mean() < 12, 10)
    check('resting on a card shows that look on the big picture, the draft stays', grey and dialog.draft.spec.get('preset') == 'teal-orange',
          dialog.canvas.tag)
    shot('03-card-preview')
    grid.hovered.emit('')
    wait(lambda: not dialog.canvas.tag, 5)

    # ---- the tool list: one card per stage
    tools = dialog.tools
    dialog.draft.load(C1_LOOK)
    tools.open('grade', False)
    tools.scroll.verticalScrollBar().setValue(0)
    wait(lambda: False, .3)
    separate, empty, homes, counts = cards_report(dialog)
    check('each stage is a card of its own, top to bottom in the order of the chain, with a gap between cards; '
          'each tool sits in its stage\'s card', separate and homes and list(tools.cards) == [s for s, _n in looks.STAGES],
          dict(counts=counts, tops=[card.y() for card in tools.cards.values()], heights=[card.height() for card in tools.cards.values()]))
    check('a stage without tools is one line saying 未添加', empty, counts)
    check('the five stage circles above the list are gone', not hasattr(tools, 'path'))
    shot('04-tool-list')
    column_shot('04-tool-list-column', dialog)

    tools.open('grade')
    wait(lambda: False, .3)
    whole, detail = open_tool_report(dialog, 'grade', 'camera')
    check('an opened tool shows its fields inside its card, the four wheels not cut off', whole, detail)
    shot('05-opened-tool')
    column_shot('05-opened-tool-column', dialog)
    row = tools.rows['halation']
    row.strength.setValue(60)
    QTest.mouseClick(row.pin, Qt.LeftButton)
    QTest.mouseClick(row.eye, Qt.LeftButton)
    check('a row in a card still sets strength (with its value), pin and eye', dialog.draft.value('halation', 'strength') == .6
          and row.value.text() == '60' and 'halation' in dialog.pinned and dialog.draft.state('halation') == 'off',
          dict(value=row.value.text(), pinned=sorted(dialog.pinned), state=dialog.draft.state('halation')))
    QTest.mouseClick(row.eye, Qt.LeftButton)
    QTest.mouseClick(row.pin, Qt.LeftButton)

    # ---- the 加工具 page
    started = []
    original_start = dialog.thumbnails.start
    dialog.thumbnails.start = lambda *args, **kwargs: started.append(1)
    with Meter() as paging:
        QTest.mouseClick(tools.add_button, Qt.LeftButton)
        wait(lambda: False, .4)
    dialog.thumbnails.start = original_start
    library = dialog.tool_library
    result['gaps']['library_ms'] = paging.largest()
    check('the 加工具 page opens at the top and draws nothing from the frame (no thumbnail work, no tile thread)',
          dialog.drawer.currentIndex() == 1 and library.scroll.verticalScrollBar().value() == 0 and not started
          and not hasattr(dialog, 'tile_pictures') and not hasattr(variations, 'showcase'),
          dict(started=len(started), largest_gap_ms=paging.largest()))
    clipped, content, viewport = library_report(dialog)
    check('every library row shows its name and its line whole, one line each', not clipped and len(library.rows) == len(looks.TOOLS),
          dict(clipped=clipped, content=content, viewport=viewport))
    check('the rows of the tools the look has carry the tick', all(library.rows[tool].added == (tool in C1_LOOK['tools'])
                                                                   for tool in looks.TOOLS))
    target = library.rows['bloom']
    shown_before = pixels(dialog.canvas.after)
    enter(target)
    previewed = wait(lambda: dialog.canvas.tag == '预览：加上高光辉光'
                     and np.abs(pixels(dialog.canvas.after)-shown_before).mean() > 1, 8)
    check('resting on a row shows the tool on the big picture', previewed,
          dict(tag=dialog.canvas.tag, change=float(np.abs(pixels(dialog.canvas.after)-shown_before).mean())))
    shot('06-library-top')
    column_shot('06-library-top-column', dialog)
    leave(target)
    wait(lambda: not dialog.canvas.tag, 5)
    scroll_bar = library.scroll.verticalScrollBar()
    over = library.rows['radial']

    def wheel(widget):
        point = QPointF(widget.width()/2, widget.height()/2)
        event = QWheelEvent(point, widget.mapToGlobal(point), QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                            Qt.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)
        return event.isAccepted()
    # A sent wheel event is not passed on to the parents (Qt 6 propagates only real ones): the row must leave it, and
    # the same notch on the page's viewport scrolls.
    kept = wheel(over)
    wheel(library.scroll.viewport())
    check('the wheel over a row scrolls the page (the rows leave it to the page)', not kept and wait(lambda: scroll_bar.value() > 0, 2),
          dict(row_kept_it=kept, value=scroll_bar.value()))
    frames = []
    for value in range(0, scroll_bar.maximum()+1, 24):
        scroll_bar.setValue(value)
        timer = QElapsedTimer()
        timer.start()
        library.scroll.viewport().repaint()
        frames.append(timer.nsecsElapsed()/1e6)
    result['gaps']['library_scroll_frame_ms'] = dict(largest=round(max(frames), 2), mean=round(sum(frames)/len(frames), 2), frames=len(frames))
    check('scrolling the page repaints quickly (largest frame under 16 ms)', max(frames) < 16, result['gaps']['library_scroll_frame_ms'])
    scroll_bar.setValue(scroll_bar.maximum())
    wait(lambda: False, .3)
    check('the page scrolls inside the column, the header stays', scroll_bar.maximum() > 0 and scroll_bar.value() == scroll_bar.maximum()
          and in_view(library.rows['grain'], library.scroll) and library.back_button.isVisible()
          and library.back_button.mapTo(dialog, QPoint(0, 0)).y() < library.scroll.mapTo(dialog, QPoint(0, 0)).y(),
          dict(maximum=scroll_bar.maximum(), content=content))
    shot('07-library-bottom')
    column_shot('07-library-bottom-column', dialog)

    QTest.mouseClick(library.rows['leak'], Qt.LeftButton)
    check('a click on a row adds the tool, back in the list with its row open in its card', dialog.draft.state('leak') == 'on'
          and 'leak' in tools.open_tools() and dialog.drawer.currentIndex() == 0
          and tools.rows['leak'].parent() is tools.cards['post'].body and tools.cards['post'].count.text() == '3 个',
          dict(state=dialog.draft.state('leak'), count=tools.cards['post'].count.text()))
    QTest.mouseClick(tools.cards['post'].add_button, Qt.LeftButton)
    at_stage = wait(lambda: in_view(library.stages['post'], library.scroll), 3)
    check('a stage\'s + opens the 加工具 page at that stage', dialog.drawer.currentIndex() == 1 and at_stage,
          dict(value=scroll_bar.value(), maximum=scroll_bar.maximum()))
    check('the added tool now has the tick', library.rows['leak'].added and library.rows['halation'].added
          and not library.rows['fade'].added)
    shot('08-library-stage-plus-tick')
    QTest.mouseClick(library.back_button, Qt.LeftButton)
    QTest.mouseClick(tools.cards['matte'].add_button, Qt.LeftButton)
    check('the + of 蒙版 opens the page at 蒙版', wait(lambda: in_view(library.stages['matte'], library.scroll)
                                                   and scroll_bar.value() > 0, 3), scroll_bar.value())
    QTest.mouseClick(library.back_button, Qt.LeftButton)
    check('the back arrow returns to the list', dialog.drawer.currentIndex() == 0)

    QTest.mouseClick(dialog.compare, Qt.LeftButton)
    check('the comparison shows the original left of the line', dialog.canvas.compare)
    shot('09-compare')
    QTest.mouseClick(dialog.compare, Qt.LeftButton)

    bar, buttons = dialog.top_bar, dialog.window_buttons
    controls = (buttons.minimize_button, buttons.maximize_button, buttons.close_button)
    check('the window has the product frame: no Windows title bar, the top bar is the title area with minimise, '
          'maximise and close at its end, no 九宫格 switch',
          bool(dialog.windowFlags() & Qt.FramelessWindowHint) and dialog.chrome.title_areas == [bar]
          and buttons.parent() is bar and bar.layout().indexOf(buttons) == bar.layout().count()-1
          and all(button.isVisible() for button in controls) and not hasattr(dialog, 'mode') and not hasattr(dialog, 'wall'),
          dict(tips=[button.toolTip() for button in controls], size=[dialog.width(), dialog.height()],
               margin=dialog.chrome.margin()))
    normal = dialog.geometry()
    middle = QPointF(bar.width()/2, bar.height()/2)
    QApplication.sendEvent(bar, QMouseEvent(QEvent.MouseButtonDblClick, middle, bar.mapToGlobal(middle), Qt.LeftButton,
                                            Qt.LeftButton, Qt.NoModifier))
    work_area = dialog.screen().availableGeometry()
    maximised = wait(lambda: dialog.geometry() == work_area, 3)
    check('a double-click on the top bar maximises the window to the work area, without the shadow',
          maximised and dialog.chrome.maximized and dialog.chrome.margin() == 0 and buttons.maximize_button.toolTip() == '还原窗口',
          dict(window=dialog.geometry().getRect(), work_area=work_area.getRect()))
    shot('10-maximised')
    QTest.mouseClick(buttons.maximize_button, Qt.LeftButton)
    restored = wait(lambda: dialog.geometry() == normal, 3)
    check('the restore button brings back the size it had', restored and not dialog.chrome.maximized,
          dict(window=dialog.geometry().getRect(), before=normal.getRect()))
    QTest.mouseClick(buttons.minimize_button, Qt.LeftButton)
    hidden = wait(lambda: page.isMinimized() and not shown(dialog), 5)
    page.showNormal()
    back = wait(lambda: not page.isMinimized() and shown(dialog) and dialog.isVisible(), 5)
    wait(lambda: False, .5)
    check('minimise takes the editor along, and the studio comes back with it', hidden and back,
          dict(hidden=hidden, back=back, studio_shown=shown(dialog)))

    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    clip = page.project.video_tracks[0].clips[0]
    check('确定 writes the look as one undo step', page.undo_stack.count() == 1 and bool(clip.effects.get(looks.KEY)),
          dict(steps=page.undo_stack.count(), tools=sorted((clip.effects.get(looks.KEY) or {}).get('tools', {}))))

    # ---- once more in a light theme
    apply_application_theme(app, 'warm')
    wait(lambda: False, 1.)
    light = looks_studio_dialog.open_looks_studio(page)
    ready = light is not None and wait(lambda: light.picture is not None and light.canvas.after is not None
                                       and len(light.grid.thumbs) >= len(light.library.looks()), 40)
    check('in a light theme the studio opens with its frame in that theme', ready and _theme().is_light
          and _theme().app_background in light.styleSheet(), _theme().key)
    if light is not None:
        words = [label for label in light.stage.pill.findChildren(QLabel) if label.objectName() == 'looksPillText']
        check('light theme: the words on the dark strength pill are light', len(words) == 2
              and all(label.palette().color(QPalette.WindowText) == QColor(PILL_INK) for label in words),
              [label.palette().color(QPalette.WindowText).name() for label in words])
        light.draft.load(C1_LOOK)
        light.tools.open('grade', False)
        wait(lambda: False, .3)
        separate, empty, homes, counts = cards_report(light)
        check('light theme: the cards are separate and the empty stages one line each', separate and empty and homes, counts)
        shot('11-light-tool-list', light)
        column_shot('11-light-tool-list-column', light)
        light.tools.open('grade')
        wait(lambda: False, .3)
        whole, detail = open_tool_report(light, 'grade', 'camera')
        check('light theme: the opened colour tool fits its card', whole, detail)
        shot('12-light-opened-tool', light)
        QTest.mouseClick(light.tools.add_button, Qt.LeftButton)
        wait(lambda: False, .4)
        clipped, _content, _viewport = library_report(light)
        check('light theme: the 加工具 page shows every row whole', light.drawer.currentIndex() == 1 and not clipped, clipped)
        enter(light.tool_library.rows['vignette'])
        wait(lambda: light.canvas.tag == '预览：加上暗角', 5)
        shot('13-light-library-top', light)
        column_shot('13-light-library-top-column', light)
        leave(light.tool_library.rows['vignette'])
        light_bar = light.tool_library.scroll.verticalScrollBar()
        light_bar.setValue(light_bar.maximum())
        wait(lambda: False, .3)
        column_shot('14-light-library-bottom-column', light)
        light.reject()
        app.processEvents()
    page.close_page()
    page.close()
    app.processEvents()
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--picture', type=Path)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        raise ValueError('Output must be under a tmp/ folder')
    output.mkdir(parents=True, exist_ok=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output/'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                      TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(ROOT))
    if args.child:
        import faulthandler
        fault = open(output/'fault.log', 'w', encoding='utf-8')
        faulthandler.enable(fault, all_threads=True)
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, args.picture)
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        # End the process at once: mpv's threads may still wait for events (os._exit alone logged access violations).
        import ctypes
        from ctypes import wintypes
        code = 0 if result.get('passed') else 1
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
        os._exit(code)
    sys.path.insert(0, str(ROOT/'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(output), '--child']
    if args.picture:
        command += ['--picture', str(args.picture.resolve())]
    code = run_on_desktop(command, cwd=ROOT, env=env, output=output/'process', timeout=480)
    path = output/'result.json'
    print(path.read_text('utf-8') if path.exists() else 'No result')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
