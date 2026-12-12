"""Real-window check: adding terms more easily and removing bad ones from AI 词库校对 (2026-12-10).

On a private Windows desktop, with an isolated data folder: a library of about forty terms (some of
them the polluting kind: a common word as a name, a one-letter alias, an AI-made entry) and a
project whose captions trip them. ``--phase before`` only photographs the term library page and the
AI 词库校对 page as they are; ``--phase after`` drives the new controls (pasting a list, importing a
file, the suspicious-term flags, deleting and disabling terms from the proofread page with undo,
deleting several cards on the term library page with undo) and photographs each step. Pointer
actions are direct calls and synthetic events; the real mouse and the user's desktop are not used.

    python -X utf8 scripts/verify_glossary_edit_headed.py --output <local dir> --shots <dir> --phase after
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LIBRARY = '星海测试'
AI = 'AI 联网检索（用户确认）'
# canonical, aliases, category, origin. The last block is the polluting kind the page should flag.
TERMS = [
    ('艾琳娜', ('爱琳娜', '艾林娜'), '角色', '手动'), ('洛克', ('洛克队长',), '角色', '手动'),
    ('米娅', ('米亚', '蜜雅'), '角色', '手动'), ('深渊吞噬者', (), 'Boss', '手动'), ('霜牙狼王', (), 'Boss', '手动'),
    ('晨光港', ('晨光岗',), '地点', '手动'), ('灰烬荒原', (), '地点', '手动'), ('星核引擎', ('星和引擎',), '物品', '手动'),
    ('苍蓝之刃', (), '物品', '手动'), ('雾隐会', ('物隐会',), '阵营', '手动'), ('契约之心', (), '物品', '手动'),
    ('CHICHOO', ('球球',), '选手 ID', '手动'), ('Autumn', ('autumn',), '选手 ID', '手动'), ('倾泻', ('倾斜',), '技能', '手动'),
    ('迪莫', (), '角色', '手动'), ('冰点', (), '技能', '手动'), ('星辰岛', (), '地点', '手动'), ('骨龙', ('古龙',), 'Boss', '手动'),
    ('疫病吐息', (), '技能', '手动'), ('赤焰龙', (), 'Boss', '手动'), ('寒冰箭', (), '技能', '手动'), ('风暴之眼', (), '地点', '手动'),
    ('银月城', ('银月成',), '地点', '手动'), ('暗影步', (), '技能', '手动'), ('圣光术', (), '技能', '手动'),
    ('雷霆一击', (), '技能', '手动'), ('翡翠梦境', (), '地点', '手动'), ('黑石塔', (), '地点', '手动'),
    ('熔火之心', (), '地点', '手动'), ('奥术飞弹', (), '技能', '手动'), ('潮汐神殿', (), '地点', '手动'),
    ('炽天使', (), '角色', '手动'), ('时光沙漏', (), '物品', '手动'), ('星落', (), '技能', '手动'),
    # polluting: an alias that is an everyday word, a one-letter alias, everyday words saved as names
    ('伊夏', ('一下',), '角色', AI), ('石', ('时',), '其他', AI), ('然后', (), '其他', AI),
    ('可以', (), '其他', AI), ('德', ('的',), '其他', '手动'),
]
CAPTIONS = [
    '爱琳娜说我们一下就到晨光港', '然后洛克队长去了灰烬荒原', '这个时候米亚还在星辰岛', '球球这波倾斜打得可以',
    '古龙的疫病吐息要躲一下', '我们先去银月成补给', '物隐会的人在风暴之眼等我们', '星和引擎坏了的话就回黑石塔',
    '然后再看一下熔火之心', '艾林娜的寒冰箭可以减速', '等一下我们打赤焰龙', '那时候炽天使还没出来',
    '晨光岗的商人卖时光沙漏', 'autumn这把暗影步太秀了', '然后蜜雅用了圣光术', '先休息一下再打深渊吞噬者',
    '雷霆一击的伤害可以的', '翡翠梦境的任务做完了', '潮汐神殿要四个人', '奥术飞弹连发三次',
    '霜牙狼王的冰点控制很烦', '苍蓝之刃是最好的武器', '契约之心在迪莫手上', '星落的范围很大',
    '然后我们一下子就赢了', '这时候要小心骨龙', '洛克的星核引擎还能用', '最后一下交给艾琳娜',
]


def _row(source, target, category, origin):
    ai = origin.startswith('AI')   # an AI search result the user accepted in bulk
    return {'from': source, 'to': target, 'category': category, 'confirmed': True,
            'provenance': 'user_confirmed', 'origin': origin,
            'verification': 'ai_web' if ai else 'user_manual', 'sources': ['ai_web' if ai else 'user_manual'],
            'reason': 'AI 更新' if ai else '手动添加', 'updated': '2026-12-10'}


def build_fixture(out: Path):
    """The library (written as the app stores it) and the project; returns (library id, project path)."""
    import subtitle_core as legacy
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    mappings = []
    for canonical, aliases, category, origin in TERMS:
        mappings.append(_row(canonical, canonical, category, origin))
        mappings.extend(_row(alias, canonical, category, origin) for alias in aliases)
    identity = 'xinghai-test'
    legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, {'schema': 2, 'games': {identity: {
        'game': LIBRARY, 'library_id': identity, 'revision': 1, 'mappings': mappings}}})
    cues = [StudioCue(f'c{n}', n * 2000, n * 2000 + 1800, text) for n, text in enumerate(CAPTIONS)]
    project = SubtitleProject(media=StudioMedia(path='', duration_ms=len(cues) * 2000 + 1000), cues=cues)
    project.glossary_ids = [identity]
    path = out / 'proofread-demo.2byteproj'
    save_project(project, path)
    return identity, path


PASTED = '\n'.join((
    '星海, 星孩, 新海',                 # canonical, aliases
    '灰烬之王：灰尽之王、灰烬直王',     # canonical：aliases
    '寒霜巨龙（寒双巨龙）',             # canonical（alias）
    '晨光岗=晨光城',                    # conflicts: 晨光岗 already writes 晨光港
    '一下=伊娜',                        # risky: an everyday word as alias
    '诺德、萨尔、吉安娜',               # three terms
))


def _writes(page):
    return {issue['replacement'] for row in page._rows for issue in row['issues'] if not issue['checked']}


def _select_terms(page, names):
    from PySide6.QtCore import QItemSelectionModel
    model = page.term_list.selectionModel()
    model.clearSelection()
    for name in names:
        item = next(page.term_list.item(i) for i in range(page.term_list.count()) if page.term_list.item(i).text() == name)
        source = page.term_list._source.index(page.term_list._items.index(item))
        index = page.term_list.model().mapFromSource(source)
        model.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        page.term_list.scrollTo(index)


def _run_after(app, legacy, library, proofread, identity, out, shot, check, wait, wait_for):
    """The new controls, step by step, each photographed."""
    from PySide6.QtCore import QItemSelectionModel, QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent, QKeySequence
    from PySide6.QtTest import QTest

    # ---- AI 词库校对: the suspicious marks ---------------------------------------------------
    proofread._refresh_suspicious()
    marked = {name for (_library, name) in proofread.term_list.reasons}
    check('suspicious terms marked in the list', {'伊夏', '石', '然后', '可以', '德'} <= marked, marked=sorted(marked))
    check('regular terms not marked', not marked & {'艾琳娜', '骨龙', '晨光港', '冰点'}, marked=sorted(marked))
    check('proposals of suspicious terms carry 可疑词条', '伊夏' in proofread.list.suspicious_terms)
    first = next(row for row in proofread._rows if any(i['replacement'] == '伊夏' for i in row['issues']))
    index = next(n for n, i in enumerate(first['issues']) if i['replacement'] == '伊夏')
    proofread.list.expanded.add(proofread.list._expansion_key(first, index))
    proofread.list.refresh_row(first['cue_id'])
    proofread.list.ensure_visible(first['cue_id'])
    wait(300)
    proofread.list.repaint()
    flags = [box for box in proofread.list._hit_boxes if box[1] == 'term_flag']
    check('可疑词条 chips and 删除或停用… lines are drawn', len(flags) >= 2, flags=len(flags))
    shot(proofread, '03-proofread-suspicious')

    # the term's actions from the 可疑词条 chip (a popup instead of a blocking menu, to photograph it)
    menus = []

    def popup(menu, pos):
        menus.append(menu)
        menu.popup(pos if pos is not None else proofread.mapToGlobal(QPoint(600, 300)))
    proofread._show_menu = popup
    box = next(box for box in proofread.list._hit_boxes if box[1] == 'term_flag' and box[2] == first['cue_id'])
    QTest.mouseClick(proofread.list, Qt.MouseButton.LeftButton, pos=box[0].center().toPoint())
    wait(400)
    check('the chip opens the term menu', bool(menus))
    if menus:
        menu = menus[-1]
        texts = [a.text() for a in menu.actions()]
        check('menu offers delete / disable / one alias', any(t.startswith('从词库删除「伊夏」') for t in texts)
              and any(t.startswith('停用「伊夏」') for t in texts) and any(t.startswith('只删别名「一下」') for t in texts),
              texts=texts)
        shot(menu, '04-term-flag-menu')
        before = sum(i['replacement'] == '伊夏' for row in proofread._rows for i in row['issues'] if not i['checked'])
        action = next(a for a in menu.actions() if a.text().startswith('从词库删除「伊夏」'))
        menu.hide()
        action.trigger()
        after = sum(i['replacement'] == '伊夏' for row in proofread._rows for i in row['issues'] if not i['checked'])
        check('deleting from the proposal removes its proposals at once', before > 0 and after == 0,
              before=before, after=after, status=proofread.status_label.text())
        wait(300)
        shot(proofread, '05-proofread-after-delete')
        wait_for(lambda: not proofread.checks_running(), 60000)
        check('they stay gone after the rematch', '伊夏' not in _writes(proofread))

    # ---- several at once: only the suspicious ones, delete two, disable two, undo -------------
    proofread._refresh_suspicious()
    proofread.term_suspicious.setChecked(True)
    wait(300)
    shown = [proofread.term_list.item(i).text() for i in range(proofread.term_list.count())
             if not proofread.term_list.item(i).isHidden()]
    # 倾泻 is marked too: its alias 倾斜 is a common word, so every 倾斜 would turn into 倾泻
    marked = {name for (_library, name) in proofread.term_list.reasons}
    check('可疑 shows only the suspicious terms', set(shown) == marked >= {'石', '然后', '可以', '德', '倾泻'},
          shown=shown, marked=sorted(marked))
    _select_terms(proofread, ['然后', '可以'])
    wait(200)
    check('删除 names how many', proofread.term_delete.text() == '删除 2', text=proofread.term_delete.text())
    shot(proofread, '06-suspicious-only-two-selected')
    proofread.term_delete.click()
    check('batch delete removes their proposals', not {'然后', '可以'} & _writes(proofread),
          status=proofread.status_label.text())
    wait(300)
    shot(proofread, '07-after-batch-delete')
    wait_for(lambda: not proofread.checks_running(), 60000)
    proofread.term_suspicious.setChecked(False)
    had = {'石', '德'} & _writes(proofread)
    _select_terms(proofread, ['石', '德'])
    proofread.term_toggle.click()
    wait(300)
    check('batch disable removes their proposals', not {'石', '德'} & _writes(proofread),
          had=sorted(had), status=proofread.status_label.text())
    stored = legacy.learned_mappings_for_game(identity)
    check('disabled rows stay in the library with correction_enabled false',
          all(row.get('correction_enabled') is False for row in stored if row['to'] in {'石', '德'})
          and {row['to'] for row in stored} >= {'石', '德'})
    proofread.term_filter.setText('德')
    wait(300)
    shot(proofread, '08-after-batch-disable')
    proofread.term_filter.clear()
    wait_for(lambda: not proofread.checks_running(), 60000)
    proofread.term_undo.click()
    wait_for(lambda: not proofread.checks_running(), 60000)
    wait(300)
    stored = legacy.learned_mappings_for_game(identity)
    check('undo enables them again', all(row.get('correction_enabled', True) for row in stored if row['to'] in {'石', '德'}),
          status=proofread.status_label.text())
    check('their proposals come back', had <= _writes(proofread), had=sorted(had))
    shot(proofread, '09-after-undo')

    # ---- 术语库: paste a list -----------------------------------------------------------------
    library._notify_library_changed()
    library.refresh_current_game()
    wait(600)
    app.clipboard().setText(PASTED)
    library.term_editor.setFocus()
    QTest.keySequence(library.term_editor, QKeySequence.StandardKey.Paste)
    wait(500)
    sheet = getattr(library, '_import_sheet', None)
    check('a pasted list opens the import sheet', sheet is not None)
    summary = library.import_preview.toPlainText().splitlines()[0] if sheet is not None else ''
    check('preview counts new, conflicts and suspicious rows', '冲突 1' in summary and '可疑 1' in summary, summary=summary)
    shot(library, '10-paste-preview')
    library.import_save_button.click()
    wait(500)
    stored = {(row['from'], row['to']) for row in legacy.learned_mappings_for_game(identity)}
    check('ready rows were imported, conflict and suspicious ones were not',
          {('星孩', '星海'), ('灰尽之王', '灰烬之王'), ('寒双巨龙', '寒霜巨龙'), ('萨尔', '萨尔')} <= stored
          and ('晨光岗', '晨光城') not in stored and ('一下', '伊娜') not in stored)
    check('import offers undo', getattr(library, 'term_undo_toast', None) is not None)
    check('the import sheet closed after saving', getattr(library, '_import_sheet', None) is None)
    shot(library, '11-import-done-undo')
    library.term_undo_button.click()
    wait(500)
    stored = {(row['from'], row['to']) for row in legacy.learned_mappings_for_game(identity)}
    check('undo takes the import back', ('星孩', '星海') not in stored and ('萨尔', '萨尔') not in stored)

    # ---- a file dropped on the page ------------------------------------------------------------
    csv = out / '术语表.csv'
    csv.write_text('术语,别名,分类\n霜之哀伤,双之哀伤,物品\n阿尔萨斯,阿萨斯,角色\n', encoding='utf-8')
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(csv))])
    event = QDropEvent(QPointF(400, 400), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
    library.dropEvent(event)
    wait(500)
    check('a dropped file opens the import sheet with it', getattr(library, '_import_sheet', None) is not None
          and '霜之哀伤' in library.import_editor.toPlainText())
    shot(library, '12-file-drop-import')
    library.import_save_button.click()
    wait(500)
    stored = {(row['from'], row['to']) for row in legacy.learned_mappings_for_game(identity)}
    check('the file was imported', {('双之哀伤', '霜之哀伤'), ('阿萨斯', '阿尔萨斯')} <= stored)

    # ---- 可疑词条 on the term library page -------------------------------------------------------
    library._refresh_suspicious_chip()
    wait(300)
    check('the 待处理 strip names the suspicious terms', not library.suspicious_chip.isHidden(),
          text=library.suspicious_chip.label.text())
    shot(library, '13-library-suspicious-chip')
    library.show_suspicious_terms()
    wait(300)
    names = [library.suspicious_list.item(i).data(Qt.ItemDataRole.UserRole)[1] for i in range(library.suspicious_list.count())]
    check('the sheet lists them', {'石', '德'} <= set(names), names=names)
    shot(library, '14-suspicious-sheet')
    library.suspicious_delete.click()
    wait(500)
    left = {row['to'] for row in legacy.learned_mappings_for_game(identity)}
    check('deleted from the sheet', not {'石', '德'} & left)
    shot(library, '15-after-suspicious-delete')
    library.term_undo_button.click()
    wait(500)
    left = {row['to'] for row in legacy.learned_mappings_for_game(identity)}
    check('undo brings them back', {'石', '德'} <= left)

    # ---- several cards deleted on the term library page, then undone ------------------------------
    model, selection = library._term_model, library.listing.selectionModel()
    selection.clearSelection()
    for row in range(model.rowCount()):
        if model.data_for_row(row).get('target') in {'星辰岛', '翡翠梦境', '黑石塔'}:
            selection.select(model.index(row, 0), QItemSelectionModel.SelectionFlag.Select
                             | QItemSelectionModel.SelectionFlag.Rows)
    wait(300)
    shot(library, '16-library-three-selected')
    library.remove_terms.click()
    wait(600)
    left = {row['to'] for row in legacy.learned_mappings_for_game(identity)}
    check('batch delete on the term library page, no question asked',
          not {'星辰岛', '翡翠梦境', '黑石塔'} & left and app.activeModalWidget() is None)
    shot(library, '17-library-after-batch-delete')
    library.term_undo_button.click()
    wait(600)
    left = {row['to'] for row in legacy.learned_mappings_for_game(identity)}
    check('undo restores the three cards', {'星辰岛', '翡翠梦境', '黑石塔'} <= left)
    shot(library, '18-library-after-undo')


def _child(out: Path, shots: Path, phase: str) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QWidget
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    apply_theme(theme_key(), app)
    import subtitle_core as legacy
    legacy.RUNTIME_SETTINGS.setdefault('glossary', {})['enabled_glossary_ids'] = ['xinghai-test']
    from twobyteasr.glossary import glossary_hub as hub
    hub.fetch_catalog = lambda **_kwargs: (_ for _ in ()).throw(hub.HubError('offline'))

    checks = []

    def check(name, ok, **detail):
        checks.append(dict(name=name, passed=bool(ok), **detail))
        print(('PASS ' if ok else 'FAIL ') + name, detail if not ok else '', flush=True)

    from PySide6.QtCore import QEvent

    def wait(ms):
        # processEvents() alone never runs deleteLater(): flush those too, as the app's event loop does
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.01)

    def wait_for(predicate, ms=20000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not predicate():
            app.processEvents()
            time.sleep(0.02)
        return predicate()

    def shot(widget, name):
        wait(250)
        path = shots / f'{phase}-{name}.png'
        widget.grab().save(str(path))
        return path

    class Owner(QWidget):
        def __init__(self):
            super().__init__()
            self.legacy = legacy
            self.game_box = QComboBox()
            self.game_box.setEditable(True)
            self.terms = QCheckBox()
            self.term_hint = QLabel()

        def _enabled_glossary_ids(self):
            return list(legacy.RUNTIME_SETTINGS.setdefault('glossary', {}).get('enabled_glossary_ids', []))

        def _save_glossary_settings(self):
            pass

        def _refresh_content_choices(self):
            pass

    library = page = proofread = owner = None
    try:
        identity, project_path = build_fixture(out)
        from twobyteasr.glossary.main_ui_glossary import TermLibraryDialog
        owner = Owner()
        library = TermLibraryDialog(owner, page_mode=True)
        library.resize(1440, 900)
        library.show()
        wait(600)
        from PySide6.QtCore import Qt
        mine = next(library.game_list.item(i) for i in range(library.game_list.count())
                    if library.game_list.item(i).data(Qt.ItemDataRole.UserRole + 1) == identity)
        library.game_list.setCurrentItem(mine)
        wait_for(lambda: library._library_key() == identity and library._term_model.rowCount() > 0, 15000)
        wait(800)
        check('term library lists the cards', library._term_model.rowCount() == len(TERMS),
              rows=library._term_model.rowCount())
        shot(library, '01-term-library')

        from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage
        from twobyteasr.projects.studio_project import load_project
        proofread = GlossaryProofreadPage(SimpleNamespace(studio_page=None, _prepare_glossary_for_task=lambda: True))
        proofread.resize(1500, 920)
        proofread.show()
        proofread.open_task(str(project_path), load_project(project_path))
        wait_for(lambda: not proofread.checks_running(), 60000)
        wait(800)
        proposals = sum(len(row['issues']) for row in proofread._rows)
        check('proofread proposes changes', proposals > 0, proposals=proposals)
        check('proofread lists the library terms', proofread.term_list.count() == len(TERMS),
              terms=proofread.term_list.count())
        shot(proofread, '02-proofread')
        if phase == 'after':
            _run_after(app, legacy, library, proofread, identity, out, shot, check, wait, wait_for)
    except Exception as exc:  # recorded, not raised: the parent reads the JSON
        import traceback
        check('no exception', False, error=repr(exc), trace=traceback.format_exc())
    finally:
        for widget in (proofread, library):
            if widget is None:
                continue
            try:
                if widget is proofread:
                    widget.shutdown()
                elif getattr(widget, '_task_manager', None):
                    widget._task_manager.shutdown(wait_ms=300)
                widget.close()
            except Exception:
                pass
        wait(300)
    passed = all(row['passed'] for row in checks)
    (out / f'result-{phase}.json').write_text(json.dumps(dict(passed=passed, checks=checks), ensure_ascii=False,
                                                          indent=2), 'utf-8')
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--shots', type=Path, required=True)
    parser.add_argument('--phase', choices=('before', 'after'), default='after')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    out, shots = args.output.resolve(), args.shots.resolve()
    if args.child:
        sys.path.insert(0, str(ROOT / 'scripts'))
        return _child(out, shots, args.phase)
    out.mkdir(parents=True, exist_ok=True)
    shots.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM='windows', PYTHONUTF8='1')
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--output', str(out),
                           '--shots', str(shots), '--phase', args.phase],
                          cwd=ROOT, env=env, output=out / f'process-{args.phase}', timeout=300)
    result = out / f'result-{args.phase}.json'
    print(result.read_text('utf-8') if result.exists() else f'no result, exit code {code}')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
