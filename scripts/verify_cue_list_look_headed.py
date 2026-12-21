"""Real-window check of the subtitle list's look and the 「本片术语」 row (2026-12-20, boards 6 and 10 甲).

User, 12-20: 「左邊的字幕列表這些字幕白色框也有些單薄不過顯眼，字幕列表本身標題的字感覺也能大一些」,
「本片術語也應該在更重要的地方 現在卻很難找到」, and on picking 甲: 「改後要確定就算不收下也不會擋住字幕列表
這些預覽」.

A Studio page from this source tree on a private desktop (the user's desktop and mouse are never touched),
with its own data folder. Two projects of fourteen subtitles each, one with three newly learned names
and one with none. It looks at the left panel with the row open, put away with ×, and with nothing learned,
in 砂色, a dark theme and 兔白's two; counts the subtitles in view; times one repaint of the page in view;
opens the review window from the row and from the 「术语」 button; and squeezes the list to its narrow widths.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_cue_list_look_headed.py \
      --output <a tmp folder> [--shots <folder for the screenshots>] [--label before]
"""
from pathlib import Path
import argparse
import json
import os
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
LINES = ('有人问现在是哪一关', '这种少女音的士兵啊', '我们先回去啊', '等一下那边好像有宝箱', '要不要先回去吗',
         '这个机关怎么又关上了', '迪莫出场了，这波稳了', '高帽鹦者来了', '冰霜新星放出来', '好，这一关过了',
         '弹幕说左边还有一条路', '那就去左边看看', '下一集见', '记得点个关注')
LEARNED = (('迪摩出场了，这波稳了', '迪莫出场了，这波稳了', 'c7'),
           ('高冒英者来了', '高帽鹦者来了', 'c8'),
           ('冰双新星放出来', '冰霜新星放出来', 'c9'))
EXTRA = ('银翼兽助战', '音羽兽助战', 'c10')


def run_window(output, shots, label):
    import time
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QSplitter
    import subtitle_core as legacy
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    result = dict(label=label, checks=[], screenshots=[], notes={})

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def wait(predicate, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(50)
        return bool(predicate())

    def settle(ms=400):
        app.processEvents()
        QTest.qWait(ms)
        app.processEvents()

    def shot(widget, name):
        settle()
        path = output/f'{name}.png'
        widget.grab().save(str(path))
        result['screenshots'].append(str(path))
        if shots is not None:
            shutil.copy2(path, shots/f'{label}-{name}.png')
        return path

    shared = legacy.create_learned_content('洛克王国', 'game', create_new=True)
    store = GlossaryLearningStore()

    def project_of(name, *, learned):
        speakers = [StudioSpeaker(id='S00', name='S00', color='#d98aa5'), StudioSpeaker(id='S01', name='小K', color='#5f8dd3')]
        cues = [StudioCue(f'c{i + 1}', 2_000 + i * 3_500, 2_000 + i * 3_500 + 3_000, text, speaker_id='S01' if i in (2, 9) else 'S00',
                          original_text=text) for i, text in enumerate(LINES)]
        project = SubtitleProject(media=StudioMedia(str(output/f'{name}.mp4'), name, 60_000, 'main', width=1280, height=720),
                                  speakers=speakers, cues=cues)
        project.studio_state['cue_statuses'] = {'c5': 'done', 'c7': 'done'}
        project.glossary_ids = [shared]
        if learned:
            for before, after, cue in LEARNED:
                learn(project, before, after, cue)
        project.validate()
        return project

    def learn(project, before, after, cue):
        for token in range(2):
            store.record_manual_edit(before, after, origin='user_edit', token=f'{project.project_id}-{cue}-{token}',
                                     glossary_id=shared, glossary_ids=[shared],
                                     evidence_details={'project_id': project.project_id,
                                                       'contexts': [{'cue': cue, 'text': after}]})

    apply_theme('sand', app)
    page = SubtitleStudioPage()
    page.resize(2000, 1076)
    page.show()
    settle(1500)
    harvest = page._term_harvest
    table = page.cue_table
    panel = page.cue_list_panel

    def use(project, select='c5'):
        page.project = project
        page.project_path = output/f'{Path(project.media.path).stem}.2byteproj'
        page._cue_lookup = {cue.id: cue for cue in project.cues}
        page._manual_text_baselines = {cue.id: cue.text for cue in project.cues}
        page.cue_model.set_project(project)
        page.timeline.set_project(project)
        page._populate_speakers()
        page.select_cue(select)
        page.undo_stack.clear()
        page.undo_stack.setClean()
        page._project_view_state = 'open'      # as after a project is opened: a theme change keeps the editor up
        page._set_hub_toolbar_mode(False)
        page._refresh_cue_list_summary()
        harvest.sync()
        settle(300)

    def entry():
        return getattr(page, 'term_entry', None)

    def strip_shown():
        item = entry()
        return bool(item is not None and item.strip.isVisible())

    def rows_in_view():
        """(whole cards, cards showing at all, row height, list height)."""
        table.scrollToTop()
        settle(150)
        model, view = table.model(), table.viewport()
        whole = partly = 0
        for row in range(model.rowCount()):
            rect = table.visualRect(model.index(row, 3))
            if rect.bottom() < 0 or rect.top() >= view.height():
                continue
            partly += 1
            if rect.top() >= 0 and rect.bottom() <= view.height() - 1:
                whole += 1
        top = table.mapTo(panel, QPoint(0, 0)).y()
        return dict(whole=whole, showing=partly, row=table.rowHeight(0), list=view.height(), panel=panel.width(),
                    panel_height=panel.height(), above_list=top, below_list=panel.height() - top - table.height())

    def spread(times):
        times = sorted(times)
        return dict(median=round(times[len(times) // 2], 3), best=round(times[0], 3), p90=round(times[int(len(times) * .9)], 3))

    def paint_ms(rounds=200):
        """One repaint of the list as it stands (``grab`` of its viewport), and the delegate alone drawing
        the same rows into a picture."""
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
        view, model = table.viewport(), table.model()
        for _ in range(10):
            view.grab()
        whole = []
        for _ in range(rounds):
            start = time.perf_counter()
            view.grab()
            whole.append((time.perf_counter() - start) * 1000)
        delegate = table.itemDelegateForColumn(3) or table.itemDelegate()
        options = []
        chosen = {index.row() for index in table.selectionModel().selectedRows()}
        for row in range(model.rowCount()):
            index = model.index(row, 3)
            rect = table.visualRect(index)
            if rect.bottom() < 0 or rect.top() >= view.height():
                continue
            option = QStyleOptionViewItem()
            table.initViewItemOption(option)
            option.rect = rect
            if row in chosen:
                option.state |= QStyle.StateFlag.State_Selected
            options.append((option, index))
        image = QImage(view.size(), QImage.Format.Format_ARGB32_Premultiplied)
        alone = []
        for _ in range(rounds):
            painter = QPainter(image)
            start = time.perf_counter()
            for option, index in options:
                delegate.paint(painter, option, index)
            alone.append((time.perf_counter() - start) * 1000)
            painter.end()
        return dict(rows=len(options), delegate=type(delegate).__name__, repaint=spread(whole), delegate_only=spread(alone))

    def set_left(width):
        splitter = panel.parentWidget()
        while splitter is not None and not isinstance(splitter, QSplitter):
            splitter = splitter.parentWidget()
        if splitter is None:
            return False
        sizes = splitter.sizes()
        sizes[1] -= width - sizes[0]
        sizes[0] = width
        splitter.setSizes(sizes)
        settle(500)
        return True

    def click(widget):
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        settle(300)

    def close_window():
        window = harvest.panel
        if window is not None:
            window.close()
        settle(300)

    first = project_of('第一集', learned=True)
    second = project_of('第二集', learned=False)
    use(first)
    set_left(500)        # the width of the list in the user's own 2000 x 1076 screenshot
    wait(lambda: len(harvest.result.cards) >= 3, 20)
    settle(600)
    result['notes']['learned'] = [card.term for card in harvest.result.cards]
    check('三个新学到的专名', len(harvest.result.cards) == 3, result['notes']['learned'])

    # ------------------------------------------------------------ 砂色: open, closed, nothing learned
    item = entry()
    check('the row is there while names are new', strip_shown())
    if item is not None:
        strip, chip = item.strip, item.chip
        check('the row is at most 36 px tall', strip.height() <= 36, strip.height())
        check('the row is an item of the list\'s own layout, above the list',
              strip.parentWidget() is table.parentWidget() and strip.parentWidget().layout().indexOf(strip) >= 0
              and strip.geometry().bottom() < table.geometry().top(),
              [strip.geometry().getRect(), table.geometry().getRect()])
        check('the row says how many', '3' in strip.pill.text(), strip.pill.text())
        check('the 「术语」 button shows the number', chip.isVisible() and '3' in chip.text(), chip.text())
    badge = getattr(harvest, 'badge', None)
    bar = getattr(page, '_studio_command_layout', None)
    check('the title bar no longer carries 「本片术语」',
          badge is None or bar is None or bar.indexOf(badge) < 0,
          badge.text() if badge is not None else None)
    title = next((label for label in panel.findChildren(QLabel, 'sectionTitle') if label.text() == '字幕列表'), None)
    result['notes']['title_px'] = title.fontInfo().pixelSize() if title is not None else None
    check('「字幕列表」 is 20 px', title is not None and title.fontInfo().pixelSize() == 20, result['notes']['title_px'])
    result['notes']['open'] = rows_in_view()
    result['notes']['paint_open_ms'] = paint_ms()
    shot(panel, 'sand-1-open')
    shot(page, 'sand-window-open')
    if item is not None:
        click(item.strip.close_button)
        check('× puts the row away and the button stays', not strip_shown() and item.chip.isVisible() and '3' in item.chip.text())
    result['notes']['closed'] = rows_in_view()
    result['notes']['paint_closed_ms'] = paint_ms()
    shot(panel, 'sand-2-closed')
    use(second)
    wait(lambda: harvest.reading is None and not harvest.debounce.isActive(), 10)
    settle(500)
    check('nothing learned: no row', not strip_shown())
    if item is not None:
        check('nothing learned: the button stays, without a number', item.chip.isVisible() and item.chip.text() == '术语',
              item.chip.text())
    result['notes']['none'] = rows_in_view()
    shot(panel, 'sand-3-none')
    use(first)
    wait(lambda: len(harvest.result.cards) >= 3, 20)
    settle(500)
    check('back in the first project the row is still put away', not strip_shown())
    learn(first, *EXTRA)
    harvest.dirty()
    wait(lambda: len(harvest.result.cards) >= 4, 20)
    settle(500)
    check('a fourth name: the row comes back', strip_shown() and item is not None and '4' in item.strip.pill.text(),
          len(harvest.result.cards))

    # ------------------------------------------------------------ both entries open the review window
    if item is not None:
        click(item.strip)
        check('a click on the row opens the review window', harvest.panel is not None and harvest.panel.isVisible())
        if harvest.panel is not None:
            shot(harvest.panel, 'sand-review-window')
        close_window()
        click(item.chip)
        check('the 「术语」 button opens the same window', harvest.panel is not None and harvest.panel.isVisible())
        close_window()

    # ------------------------------------------------------------ narrow lists
    for width in (380, 320, 280):
        if not set_left(width):
            break
        shot(panel, f'sand-narrow-{width}')
        if item is not None:
            row = page.cue_ai_button.parentWidget()
            inside = all(w.geometry().right() <= row.width() and w.geometry().left() >= 0
                         for w in (item.chip, page.cue_ai_button, page.review_entry_button) if w.isVisible())
            check(f'{panel.width()} px wide: the buttons stay inside the panel', inside,
                  [item.chip.geometry().getRect(), page.cue_ai_button.geometry().getRect(),
                   page.review_entry_button.geometry().getRect(), row.width()])
    set_left(500)

    # ------------------------------------------------------------ other themes
    for theme in ('plum', 'bunny_day', 'bunny_night', 'graphite'):
        apply_theme(theme, app)
        settle(1200)
        shot(panel, f'{theme}-1-open')
        if theme == 'plum':
            shot(page, 'plum-window-open')
            if item is not None:
                click(item.strip.close_button)
                shot(panel, 'plum-2-closed')
                use(second)
                wait(lambda: harvest.reading is None and not harvest.debounce.isActive(), 10)
                settle(500)
                shot(panel, 'plum-3-none')
                use(first)
                wait(lambda: len(harvest.result.cards) >= 4, 20)
                learn(first, '派出银翼受', '派出音羽兽', 'c11')
                harvest.dirty()
                wait(lambda: len(harvest.result.cards) >= 5, 20)
                settle(500)
    result['passed'] = all(row['passed'] for row in result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--shots', type=Path)
    parser.add_argument('--label', default='after')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts and 'Temp' not in output.parts:
        raise ValueError('Output must be under a tmp/ folder')
    output.mkdir(parents=True, exist_ok=True)
    shots = args.shots.resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    if args.child:
        os.environ.update(TWOBYTEASR_TEST_ROOT=str(output/'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                          TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        import faulthandler
        fault = open(output/'fault.log', 'w', encoding='utf-8')
        faulthandler.enable(fault, all_threads=True)
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, shots, args.label)
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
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
    folder = output/'run'
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(folder), '--child',
               '--label', args.label]
    if shots is not None:
        command += ['--shots', str(shots)]
    code = run_on_desktop(command, cwd=ROOT, env=env, output=folder/'process', timeout=420)
    path = folder/'result.json'
    print(path.read_text('utf-8') if path.exists() else 'No result')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
