"""Real-window check: the AI 词库校对 page (2026-10-23, 2026-12-22).

User (10-23): add viewing captions by speaker so narration can be screened
out, and join the search and the batch replace. 2026-12-22 the page became
one sentence one block (word library and find bar are called for; captions can
be cut, joined and deleted here): the checks below are for that page.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=proofread-redesign``
(isolated data, from ``scripts/verify_proofread_redesign_headed.py``; source
or frozen). The scenario writes its own library 「原神」 and a 16-caption
project with three speakers (主播 / 旁白 / 队友) into the isolated folder,
opens the page the way the result page does, and in the runner's theme and
in 「grape」 checks the layout, hides 旁白, searches and replaces, and grabs
the window at each step (also narrow, and in other interface languages).
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

CUES = [("c12", 36600, 39000, "有一个倒计时", "S01"), ("c13", 39000, 42300, "三十天", "S01"),
        ("c14", 42300, 49000, "哎 真像那个格式化都被数据清除了", "S01"), ("c15", 49000, 52000, "风丹的水下藏着古老的秘密", "S02"),
        ("c16", 52100, 55000, "这个风丹的剧情还挺长的", "S01"), ("c17", 55000, 58400, "快快快 那边有宝箱", "S03"),
        ("c18", 58400, 61000, "我我我们先去找芙宁那吧", "S01"), ("c19", 61000, 64000, "欢迎来到风丹廷", "S02"),
        ("c20", 64000, 68000, "旅行者 你终于来了", "S02"), ("c21", 68800, 72000, "那维来特说的那个预言是真的吗", "S01"),
        ("c22", 72300, 75000, "欧庇克莱那边是不是监狱啊", "S01"), ("c23", 75000, 78400, "好 我们先去歌剧院", "S01"),
        ("c24", 78400, 82900, "风丹廷晚上好漂亮啊", "S01"), ("c25", 82900, 86100, "去风丹的路上有个宝箱", "S03"),
        ("c26", 86100, 89800, "六十个原石 还行吧", "S01"), ("c27", 89800, 93000, "所以风丹人是不是都不能哭", "S01")]
SPEAKERS = [("S01", "主播"), ("S02", "旁白"), ("S03", "队友")]
TERMS = [("风丹", "枫丹", "地点"), ("芙宁那", "芙宁娜", "角色"), ("那维来特", "那维莱特", "角色"),
         ("歌剧院", "歌剧院", "地点"), ("原石", "原石", "物品")]


def _project(output: Path) -> Path:
    import subtitle_core as legacy
    from ..projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    for source, target, category in TERMS:
        legacy.add_learned_mapping("原神", target, target, category=category, origin="手动")
        if source != target:
            legacy.add_learned_mapping("原神", source, target, category=category, origin="手动")
    library = next(str(row["id"]) for row in legacy.glossary_catalog() if row["name"] == "原神")
    project = SubtitleProject(media=StudioMedia(path="", duration_ms=95000),
                              cues=[StudioCue(cue_id, a, b, text, speaker_id=speaker) for cue_id, a, b, text, speaker in CUES],
                              speakers=[StudioSpeaker(identity, name) for identity, name in SPEAKERS])
    project.glossary_ids = [library]
    path = output / "projects" / "10月23日" / "10月23日.2byteproj"
    path.parent.mkdir(parents=True, exist_ok=True)
    return save_project(project, path)


def start(window, output: Path):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QPushButton
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], skipped=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  executable=os.path.realpath(__import__('sys').executable))

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def wait(test, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            settle(50)
            if test():
                return True
        return False

    def grab(name):
        try:
            window.grab().save(str(output / f'{name}.png'))
        except Exception as exc:  # noqa: BLE001
            result['errors'].append(f'grab {name}: {exc!r}')

    def click(widget, point=None):
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         point if point is not None else widget.rect().center())
        settle(250)

    def listed(page):
        return [page._rows[index]["cue_id"] for index in page.list.visible]

    def layout(page, tag):
        """Several sentences to a line, none over another or cut off; every button whole and inside the page."""
        lst = page.list
        rects = {key: lst.rect_of(key) for key in listed(page)}
        _times, left, wide = lst._columns()
        check(f'{tag}: every sentence stands inside the column', all(
            rect.left() >= left - 1 and rect.right() <= left + wide + 1 for rect in rects.values()),
            {key: [rect.left(), rect.right()] for key, rect in rects.items()} | dict(column=[left, left + wide]))
        blocks = list(rects.items())
        over = [(one, two) for at, (one, a) in enumerate(blocks) for two, b in blocks[at + 1:]
                if a.adjusted(1, 1, -1, -1).intersects(b)]
        check(f'{tag}: no sentence lies over another', not over, over)
        lines = {round(rect.top()) for rect in rects.values()}
        check(f'{tag}: sentences share their lines', len(lines) < len(rects), [len(lines), len(rects)])
        size = lst._fonts[0].top.pixelSize()
        check(f'{tag}: the words are large', size >= 25 * (lst._zoom or 1) - 1, size)
        shown = [button for button in page.findChildren(QPushButton) if button.isVisible()]
        short = {button.text(): [button.width(), button.sizeHint().width()] for button in shown
                 if button.text() and button.width() + 1 < button.sizeHint().width()}
        check(f'{tag}: no button is narrower than its text', not short, short)
        right = max((button.mapTo(page, button.rect().topRight()).x() for button in shown), default=0)
        check(f'{tag}: every button stays inside the page', right <= page.width(), [right, page.width()])
        result['metrics'][tag] = dict(window=[window.width(), window.height()], page=page.width(),
                                      list=[lst.width(), lst.height()], visible=len(lst.visible), lines=len(lines))

    def flow(theme, page):
        page._reveal_speakers(None)   # the choice is kept per project; start from everyone shown
        page.filter_buttons["all"].click()
        settle(300)
        check(f'{theme}: the page opens with the sentences alone (word library and find bar are called for)',
              not page.replace_bar.isVisible() and not page.left_panel.isVisible() and page.dock.isVisible())
        speakers = [(key, name, count) for key, name, _color, count in page._speakers()]
        check(f'{theme}: the speakers are 主播 / 旁白 / 队友 with their captions',
              speakers == [("S01", "主播", 11), ("S02", "旁白", 3), ("S03", "队友", 2)], speakers)
        layout(page, f'{theme}_open')
        grab(f'{theme}_01_open')
        # The word library beside the sentences.
        click(page.library_button)
        settle(400)
        side = page.left_panel
        check(f'{theme}: 词库 opens beside the sentences, on at most a third of the page', side.isVisible()
              and side.width() <= page.width() / 3 and page.term_list.isVisible(), [side.width(), page.width()])
        layout(page, f'{theme}_library')
        grab(f'{theme}_02_library')
        click(page.library_button)
        check(f'{theme}: and goes again', not side.isVisible())
        # Without narration.
        page._set_speaker_shown("S02", False)
        settle(300)
        check(f'{theme}: 旁白 can be hidden (list, button, note)', "c15" not in listed(page) and len(listed(page)) == 13
              and "1" in page.speaker_button.text(), dict(listed=listed(page), button=page.speaker_button.text()))
        layout(page, f'{theme}_hidden')
        # Find and replace.
        page.show_find(True)
        page.search.insert("风丹")
        settle(500)
        hits = len(page._hits)
        check(f'{theme}: searching lists the hits of the shown speakers', hits == 4 and "4" in page.hit_label.text(),
              dict(hits=hits, label=page.hit_label.text()))
        page.replace_input.insert("枫丹")
        settle(500)
        plan = page.replace_plan()
        check(f'{theme}: the plan leaves the hidden narration alone and both buttons are ready',
              plan["hits"] == 4 and page.replace_one.isEnabled() and page.replace_go.isEnabled()
              and "4" in page.replace_go.text(), dict(plan=plan["hits"], button=page.replace_go.text()))
        click(page.replace_one)     # the first press only shows which one it would be
        page.list.repaint()
        previews = [rect for rect, action, _cue, _start in page.list._hit_boxes if action == "find"]
        check(f'{theme}: the first 换这一处 frames a hit, with 枫丹 under it', bool(previews) and len(page._hits) == 4)
        grab(f'{theme}_03_find')
        steps, first = page._stack.index(), page._hits[0][0]
        before = page._by_id[first]["base"]
        click(page.replace_one)
        check(f'{theme}: 换这一处 replaces one hit in one step', page._by_id[first]["base"] == before.replace("风丹", "枫丹", 1)
              and len(page._hits) == 3 and page._stack.index() == steps + 1,
              dict(text=page._by_id[first]["base"], left=len(page._hits)))
        page._undo()
        settle(300)
        check(f'{theme}: one undo brings it back', page._by_id[first]["base"] == before)
        page.show_find(False)
        settle(300)
        # One sentence cut, joined again and deleted, each taken back.
        kept = [page._by_id[key]["base"] for key in listed(page)]
        page._cut_at("c14", 7)
        settle(200)
        check(f'{theme}: C makes two sentences of one', len(listed(page)) == 14)
        grab(f'{theme}_04_cut')
        page.list.current = "c14"
        page._join_neighbour(False)
        settle(200)
        check(f'{theme}: and they join again', [page._by_id[key]["base"] for key in listed(page)] == kept,
              [page._by_id[key]["base"] for key in listed(page)])
        page.list.current = "c17"
        page._delete_captions()
        settle(200)
        check(f'{theme}: Del takes one away', "c17" not in listed(page) and len(listed(page)) == 12)
        for _step in range(3):
            page._undo()
        settle(300)
        check(f'{theme}: three steps back and everything is as before',
              [page._by_id[key]["base"] for key in listed(page)] == kept)

    def run_all():
        try:
            from ..design.theme_manager import apply_theme
            from ..projects.studio_project import load_project
            theme = os.environ.get('TWOBYTEASR_PROOFREAD_THEME', 'sand')
            for dialog in [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]:
                QDialog.done(dialog, 0)
            window.showNormal()
            size = [int(v) for v in os.environ.get('TWOBYTEASR_PROOFREAD_SIZE', '1600x900').split('x')]
            window.resize(*size)
            path = _project(output)
            settle(800)
            for index, name in enumerate(dict.fromkeys([theme, 'grape'])):
                apply_theme(name, app)
                settle(800)
                window._show_glossary_proofread(str(path), load_project(path))
                page = window.glossary_proofread_page
                check(f'{name}: the page opens and matches locally', wait(lambda: not page.checks_running(), 60)
                      and page.list.isVisible(), page.status_label.text())
                settle(800)
                if index == 0:
                    suggested = [row["cue_id"] for row in page._rows if page._groups(row)]
                    check('the library 「原神」 proposes 风丹 / 芙宁那 / 那维来特', {"c16", "c18", "c21"} <= set(suggested),
                          suggested)
                flow(name, page)
                settle(400)
                grab(f'{name}_05_hidden_review')
                window.resize(1366, 760)
                settle(1200)
                layout(page, f'{name}_compact')
                grab(f'{name}_06_compact')
                window.resize(*size)
                settle(800)
                # Back to the result page, as the user would; reopened for the next theme.
                page._back()
                settle(600)
            # Other interface languages: longer button words.
            page = window.glossary_proofread_page
            for code in [c for c in os.environ.get('TWOBYTEASR_PROOFREAD_LANGS', '').split(',') if c]:
                index = window.language_combo.findData(code)
                if index < 0:
                    result['skipped'].append(f'language {code}')
                    continue
                window.language_combo.setCurrentIndex(index)
                settle(2500)
                window._show_glossary_proofread(str(path), load_project(path))
                wait(lambda: not page.checks_running(), 60)
                settle(800)
                layout(page, f'{code}')
                grab(f'{code}_07_open')
                window.resize(1366, 760)
                settle(1200)
                layout(page, f'{code}_compact')
                grab(f'{code}_08_compact')
                window.resize(*size)
                settle(800)
                page._back()
                settle(600)
            if os.environ.get('TWOBYTEASR_PROOFREAD_LANGS'):
                window.language_combo.setCurrentIndex(max(0, window.language_combo.findData('zh')))
                settle(1500)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(2500, run_all)
