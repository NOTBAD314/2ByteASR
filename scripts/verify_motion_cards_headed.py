"""Real-window check of the 动效 cards and the opening card's backdrop (2026-12-04).

Opens a short video project in a Studio page on the native platform, shows 动效 › 字幕动效 /
画面效果 / 过渡 and checks that the cards in view play on the source picture without hovering
(two grabs a moment apart differ), that the names sit under the pictures, and grabs the opening
card with a cover. 2026-12-04 (user's pick C): the pointer is moved onto a card of each page; the
bar above the cards must tell that card (``*-hover.png``). Usage (development Python, fresh output folder under tmp/):

    python -X utf8 scripts/verify_motion_cards_headed.py --video <short.mp4> --output tmp/<new>
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--video', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--theme', default='')
    parser.add_argument('--cover', type=Path, default=None, help='picture for the opening card (else the video frame)')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('2BYTEASR_USER_DATA_ROOT', str(output / 'user-data'))
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_application_theme, apply_theme
    apply_application_theme(app)
    if args.theme:
        apply_theme(args.theme, app)
        # The theme setting lives in the shared registry; this run reads the chosen one.
        from twobyteasr.design import theme_manager
        theme_manager.theme_key = lambda key=args.theme: key
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.tool_panel_pages import show_effects_library, show_tool_panel

    project = SubtitleProject(StudioMedia(str(args.video.resolve()), duration_ms=8000),
                              cues=[StudioCue('one', 300, 3000, '居然真的有用', 'S00'),
                                    StudioCue('two', 3300, 7000, '第二句字幕', 'S00')],
                              speakers=[StudioSpeaker('S00', 'S00')])
    path = save_project(project, output / 'cards.2byteproj')
    page = SubtitleStudioPage()
    results = {}

    def point_at(widget, point):
        """The real pointer onto ``widget`` (the window in front), so it is hovered as by hand."""
        from PySide6.QtGui import QCursor
        window = widget.window()
        window.raise_()
        window.activateWindow()
        app.processEvents()
        # The page is wider than a small screen: bring the card onto the screen first.
        screen = (window.screen() or app.primaryScreen()).availableGeometry()
        target = widget.mapToGlobal(point)
        dx = min(0, screen.right() - 20 - target.x()) + max(0, screen.left() + 20 - target.x())
        dy = min(0, screen.bottom() - 20 - target.y()) + max(0, screen.top() + 20 - target.y())
        if dx or dy:
            window.move(window.x() + dx, window.y() + dy)
            for _ in range(5):
                app.processEvents()
                QTest.qWait(30)
        QCursor.setPos(widget.mapToGlobal(point) + QPoint(1, 0))
        app.processEvents()
        QCursor.setPos(widget.mapToGlobal(point))
        for _ in range(4):
            app.processEvents()
            QTest.qWait(30)
        under = app.widgetAt(QCursor.pos())
        results.setdefault('pointer', []).append(dict(
            target=[widget.mapToGlobal(point).x(), widget.mapToGlobal(point).y()], cursor=[QCursor.pos().x(), QCursor.pos().y()],
            screen=list((window.screen() or app.primaryScreen()).availableGeometry().getRect()),
            window=list(window.geometry().getRect()), under=type(under).__name__ if under else None,
            active=app.activeWindow() is window))

    def wait(condition, seconds=20):
        for _ in range(int(seconds * 20)):
            app.processEvents()
            if condition():
                return True
            QTest.qWait(50)
        return bool(condition())

    try:
        page.resize(1600, 1250)
        page.show()
        ready = []
        page.open_project(str(path), skip_dirty_guard=True, on_ready=lambda: ready.append(True))
        assert wait(lambda: ready and page.project is not None, 40), 'project did not open'
        page.video.set_paused(True)
        page.timeline.playhead_ms = 1500
        page._show_context_panel_now(True)
        # 字幕动效
        show_tool_panel(page, 'motion')
        page.motion_page.show_segment(0)
        inspector = page.motion_inspector
        assert wait(lambda: inspector.isVisible() and len(inspector._cards) >= 6, 20)
        from twobyteasr.caption_style.motion_backdrop import still_for
        still = still_for(page)
        assert wait(lambda: still.image is not None, 20), 'no source picture decoded'
        tiles = lambda: [t for t in inspector._cards.values() if t.isVisible() and not t.visibleRegion().isEmpty()]
        assert wait(lambda: sum(t.frames_ready() for t in tiles()) >= min(6, len(tiles())), 40), 'loops not rendered'
        panel = page.motion_page
        first = panel.grab().toImage()
        panel.grab().save(str(output / 'captions-a.png'))
        QTest.qWait(420)
        second = panel.grab().toImage()
        panel.grab().save(str(output / 'captions-b.png'))
        moving = sum(1 for t in tiles() if t.frames_ready() and len(t._frames) > 2)
        from twobyteasr.design import card_grid
        names_below = all(t.preview.geometry().bottom() + card_grid.NAME_GAP + card_grid.NAME_HEIGHT <= t.height()
                          for t in tiles())
        # Pick C: the pointer on the third card; the bar tells it and the card is ringed.
        pointed = sorted(tiles(), key=lambda t: (t.mapTo(inspector, QPoint(0, 0)).y(), t.mapTo(inspector, QPoint(0, 0)).x()))[2]
        point_at(pointed, pointed.rect().center())
        wait(lambda: inspector.info.shown == (pointed.stage, pointed.key), 3)
        QTest.qWait(250)
        panel.grab().save(str(output / 'captions-hover.png'))
        results['captions_bar'] = dict(card=pointed.caption.text(), shown=list(inspector.info.shown or ()),
                                       name=inspector.info.name.text(), sentence=inspector.info.sentence(),
                                       tag=inspector.info.tag.text(), told=inspector.info.shown == (pointed.stage, pointed.key))
        point_at(panel, QPoint(4, 4))
        app.processEvents()
        # A contact sheet: six moments of the first cards' loops (what "keeps playing" shows).
        from PySide6.QtGui import QPainter, QPixmap, QColor
        inspector.cards_scroll.verticalScrollBar().setValue(260)
        assert wait(lambda: sum(t.frames_ready() for t in tiles()) >= min(4, len(tiles())), 40)
        QTest.qWait(300)
        inspector.cards_scroll.grab().save(str(output / 'captions-grid.png'))
        ready = [t for t in tiles() if t.frames_ready() and len(t._frames) > 4][:4]
        if ready:
            cell_w, cell_h = ready[0].preview.width(), ready[0].preview.height()
            sheet = QPixmap(6 * (cell_w + 6), len(ready) * (cell_h + 6))
            sheet.fill(QColor('#faf7f1'))
            painter = QPainter(sheet)
            for row, tile in enumerate(ready):
                frames = tile._frames
                for column in range(6):
                    picture = frames[min(len(frames) - 1, column * (len(frames) - 1) // 5)][0]
                    painter.drawPixmap(column * (cell_w + 6), row * (cell_h + 6), cell_w, cell_h, picture)
            painter.end()
            sheet.save(str(output / 'captions-loop-sheet.png'))
            results['sheet_cards'] = [tile.caption.text() for tile in ready]
        results['captions'] = dict(tiles_in_view=len(tiles()), tiles_with_loops=moving, names_below=names_below,
                                   grabs_differ=first != second, backdrop=still.generation is not None,
                                   tile_size=[tiles()[0].preview.width(), tiles()[0].preview.height()])
        # 画面效果 / 过渡
        for kind in ('effect', 'transition'):
            library = show_effects_library(page, kind)
            library.set_kind(kind)
            assert wait(lambda: library.isVisible() and library.cards.count() > 0, 20)
            assert wait(lambda: len(library._card_frames) >= 6, 20), f'{kind} loops not rendered'
            QTest.qWait(300)
            a = panel.grab().toImage()
            panel.grab().save(str(output / f'{kind}-a.png'))
            QTest.qWait(700)                   # (a transition holds each side 0.4 s)
            b = panel.grab().toImage()
            panel.grab().save(str(output / f'{kind}-b.png'))
            item = library.cards.item(0)
            rect = library.cards.visualItemRect(item)
            icon = library.cards.iconSize()
            # Pick C: the pointer on the fifth card; the bar tells it.
            pointed = library.cards.item(min(1, library.cards.count() - 1))
            point_at(library.cards.viewport(), library.cards.visualItemRect(pointed).center())
            wait(lambda: library.info.shown == pointed.data(Qt.ItemDataRole.UserRole), 3)
            QTest.qWait(250)
            panel.grab().save(str(output / f'{kind}-hover.png'))
            results[kind] = dict(cards=library.cards.count(), loops=len(library._card_frames), grabs_differ=a != b,
                                 cell=[rect.width(), rect.height()], icon=[icon.width(), icon.height()],
                                 name_room=rect.height() - icon.height(), first_title=item.text(),
                                 bar=dict(shown=library.info.shown, name=library.info.name.text(),
                                          english=library.info.english.text(), sentence=library.info.sentence(),
                                          tag=library.info.tag.text(),
                                          told=library.info.shown == pointed.data(Qt.ItemDataRole.UserRole)))
            point_at(panel, QPoint(4, 4))
            app.processEvents()
        # The opening card with a cover (the project's own preview picture).
        from PySide6.QtGui import QImage
        from twobyteasr.studio.studio_loading import StudioLoadingView
        cover = output / 'preview' / 'project-cover.jpg'
        cover.parent.mkdir(exist_ok=True)
        if args.cover is not None:
            QImage(str(args.cover)).save(str(cover))
        elif still.image is not None:
            still.image.scaled(960, 540).save(str(cover))
        from PySide6.QtWidgets import QWidget
        host = QWidget()
        host.resize(1600, 900)
        view = StudioLoadingView(host)
        view.setGeometry(0, 0, 1600, 900)
        view.apply_theme()                     # as the opening session does before it shows
        view._fill_poster(output / 'cards.2byteproj', [])
        host.show()
        view.show()
        wait(lambda: view.isVisible(), 3)
        QTest.qWait(300)
        view.grab().save(str(output / 'opening-card.png'))
        results['opening_card'] = dict(glow=view._ambient_pixmap() is not None)
        view.close()
    finally:
        page.undo_stack.setClean()
        page.close_page()
        page.close()
        QTest.qWait(150)
    (output / 'result.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(results, ensure_ascii=False, indent=2))
    from twobyteasr.design import card_grid
    ok = (results['captions']['grabs_differ'] and results['captions']['names_below']
          and results['captions']['tiles_with_loops'] >= 3 and results['captions_bar']['told']
          and all(results[kind]['grabs_differ'] and results[kind]['name_room'] >= card_grid.NAME_ROOM - 4
                  and results[kind]['bar']['told'] for kind in ('effect', 'transition')))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
