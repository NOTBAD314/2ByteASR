"""Real-window check: edit captions in place in the caption list (2026-12-09).

Runs the Studio page on a private Windows desktop (the user's screen is not
touched), double-clicks list rows, types, uses Enter / Ctrl+Enter / Tab / Esc,
and saves page screenshots plus a JSON of the checks.

    python -X utf8 scripts/verify_cue_list_inline_edit_headed.py --output <dir>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _child(out: Path) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QStyleOptionViewItem
    app = QApplication.instance() or QApplication([])
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.subtitle_rules import subtitle_translation as st

    checks = []

    def check(name, ok, **detail):
        checks.append(dict(name=name, passed=bool(ok), **detail))

    def wait(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    lines = [('今天我们来打第三关的守门员', 'Today we take on the third gatekeeper'),
             ('先把背包里的药水整理一下', 'Let me sort the potions in my bag first'),
             ('这个boss会在血量一半的时候狂暴', 'This boss enrages at half health'),
             ('记得躲开地上的红圈', 'Remember to dodge the red circles'),
             ('好，我们开始吧', 'Okay, let us begin')] * 6
    cues = [StudioCue(f'c{i}', 1000 + i * 2400, 3200 + i * 2400, zh, speaker_id='S01' if i % 2 == 0 else 'S02')
            for i, (zh, _en) in enumerate(lines)]
    project = SubtitleProject(media=StudioMedia(path=str(out / 'missing.mp4'), duration_ms=90_000), cues=cues)
    path = save_project(project, out / 'inline.2byteproj')
    page = SubtitleStudioPage()
    page.video.load = lambda *_a, **_k: None
    page._generate_waveform = lambda *_a, **_k: None
    page.resize(1500, 900)
    page.open_project(path)
    page.show()
    wait(1500)
    page._set_cue_list_view('reading', remember=False)
    page.timeline.set_subtitle_layer('original')
    wait(300)

    def grab(name):
        page.grab().save(str(out / f'{name}.png'))

    def row_point(cue_id, where='center'):
        index = page.cue_model.index(page.cue_model.row_for_cue_id(cue_id), 3)
        page.cue_table.scrollTo(index)
        wait(80)
        rect = page.cue_table.visualRect(index)
        if where == 'center':
            return rect.center()
        option = QStyleOptionViewItem()
        option.rect = rect
        option.font = page.cue_table.font()
        layout = page.cue_reading_delegate._bilingual_layout(option, page.cue_model, page.cue_model.cue_at(index.row()))
        top = layout['primary_top'] if where == 'primary' else layout['secondary_top']
        return QPointF(rect.left() + 40, top + 4).toPoint()

    def double_click(cue_id, where='center'):
        point = row_point(cue_id, where)
        QTest.mouseClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseDClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        wait(150)
        return page._list_inline_editor

    try:
        grab('01-list-before')
        editor = double_click('c2')
        check('double-click opens the in-row editor', editor is not None and editor.is_open and editor.cue_id == 'c2')
        check('canvas card stays closed', getattr(page, '_caption_draft', None) is None)
        field = editor.fields['original']
        check('field shows the caption', field.toPlainText() == cues[2].text, text=field.toPlainText())
        check('field has the keyboard', QApplication.focusWidget() is field)
        grab('02-editor-open')
        QTest.keyClicks(field, ' edited')
        field.insertPlainText('（已改）')  # QTest cannot synthesise CJK key presses on Windows
        wait(100)
        grab('03-typed')
        QTest.keyClick(field, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        wait(250)
        check('Ctrl+Enter committed c2', page.project.cues[2].text.endswith('（已改）'), text=page.project.cues[2].text)
        check('Ctrl+Enter moved to c3', editor.is_open and editor.cue_id == 'c3')
        check('selection follows', page.session.selected_cue_id == 'c3')
        grab('04-next-caption')
        QTest.keyClick(editor.fields['original'], Qt.Key.Key_Escape)
        wait(150)
        check('Esc closes and returns focus to the list', not editor.is_open and QApplication.focusWidget() is page.cue_table)
        check('global keys are live again', not page._editing_has_focus())
        undo_before = page.undo_stack.index()
        page.undo_stack.undo()
        check('one undo step restores c2', page.project.cues[2].text == cues[2].text)
        page.undo_stack.redo()
        check('redo restores the edit', page.undo_stack.index() == undo_before)

        page.project.generation_metadata['language'] = 'zh'
        page.project.generation_metadata['translations'] = {cue.id: en for cue, (_zh, en) in zip(cues, lines)}
        st.migrate(page.project)
        page.cue_model.set_project(page.project)
        page._set_cue_list_view('reading', remember=False)
        from twobyteasr.studio.studio_bilingual import sync_cue_list_layer_controls
        sync_cue_list_layer_controls(page)
        wait(400)
        grab('05-bilingual-list')
        editor = double_click('c4', 'primary')
        check('bilingual card shows two fields', editor.is_open and editor.fields['translation'].isVisible()
              and editor.fields['original'].isVisible())
        check('primary line focuses the translation', editor.focus_layer == 'translation')
        grab('06-bilingual-editor')
        QTest.keyClick(editor.fields['translation'], Qt.Key.Key_Tab)
        wait(80)
        check('Tab moves to the original', editor.focus_layer == 'original' and QApplication.focusWidget() is editor.fields['original'])
        grab('07-bilingual-tab')
        QTest.keyClick(editor.fields['original'], Qt.Key.Key_Escape)
        wait(100)
    except Exception as exc:  # recorded, not raised: the parent reads the JSON
        import traceback
        check('no exception', False, error=repr(exc), trace=traceback.format_exc())
    finally:
        try:
            page.close_page()
        except Exception:
            pass
        wait(300)
    passed = all(row['passed'] for row in checks)
    (out / 'result.json').write_text(json.dumps(dict(passed=passed, checks=checks), ensure_ascii=False, indent=2), 'utf-8')
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    if args.child:
        return _child(out)
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM='windows', PYTHONUTF8='1')
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--output', str(out)],
                          cwd=ROOT, env=env, output=out / 'process', timeout=300)
    result = out / 'result.json'
    print(result.read_text('utf-8') if result.exists() else f'no result, exit code {code}')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
