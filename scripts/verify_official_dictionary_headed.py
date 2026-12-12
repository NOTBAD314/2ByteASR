"""Real-window check: official dictionaries (2026-12-09).

On a private Windows desktop: open the 官方辞典 window, import the test pack
(invented game, tests/fixtures/official_dictionary), search, list AI-used names,
promote two to a library; then open the Studio 匹配文稿 wizard and load a quest
through 「官方剧情对话…」. Saves screenshots and a JSON of the checks.

    python -X utf8 scripts/verify_official_dictionary_headed.py --output <dir>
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
    sys.path.insert(0, str(ROOT / 'tests'))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    apply_theme(theme_key(), app)
    import subtitle_core as legacy
    from test_official_dictionary import GAME, make_bundle
    from twobyteasr.glossary import multilingual_terms as m
    from twobyteasr.glossary import official_dictionary as od
    from twobyteasr.glossary.official_dictionary_ui import OfficialDictionaryDialog

    checks = []

    def check(name, ok, **detail):
        checks.append(dict(name=name, passed=bool(ok), **detail))

    def wait(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def wait_for(predicate, ms=20000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not predicate():
            app.processEvents()
            time.sleep(0.02)
        return predicate()

    page = None
    try:
        legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, {'schema': 2, 'games': {'xc': {
            'game': GAME, 'library_id': 'xc', 'mappings': []}}})
        pack = make_bundle(out / 'pack.zip')
        dialog = OfficialDictionaryDialog(None, legacy=legacy, library_id='xc', library_name=GAME)
        dialog.show()
        wait(600)
        dialog.grab().save(str(out / '01-empty.png'))
        check('empty state explains what to do', '还没有官方辞典' in dialog.info.text())
        dialog.import_bundle(str(pack))
        check('import finished', wait_for(lambda: dialog._job is None and dialog.list.count() == 1))
        wait(300)
        dialog.grab().save(str(out / '02-imported.png'))
        check('list shows the pack', '307' in dialog.list.item(0).text(), text=dialog.list.item(0).text())
        check('details show games and languages', GAME in dialog.info.text() and 'zh-Hant' in dialog.info.text())
        od.proofread_hints(['刚才云却说要去琥珀港买星砂'], 'zh-Hans', game_names=[GAME])
        dialog.show_top()
        wait(300)
        check('AI-used names listed', dialog.table.rowCount() >= 2, rows=dialog.table.rowCount())
        dialog.search.setText('云')
        wait(300)
        first = dialog.table.item(0, 0).text() if dialog.table.rowCount() else ''
        check('search shows forms with counts', '云雀 ×120' in first and 'ヒバリ' in first, text=first)
        dialog.grab().save(str(out / '03-search.png'))
        dialog.search.setText('琥珀')
        wait(300)
        dialog.table.selectAll()
        wait(100)
        check('promote button names the library', GAME in dialog.promote_button.text()
              and dialog.promote_button.isEnabled(), text=dialog.promote_button.text())
        dialog.promote_selected()
        wait(200)
        names = {c['names'].get('zh-Hans', {}).get('name') for c in m.read_concepts(legacy, 'xc')}
        check('promoted into the library', {'琥珀港', '琥珀钥匙'} <= names, names=sorted(n for n in names if n))
        dialog.grab().save(str(out / '04-promoted.png'))
        dialog.close()

        # Studio 匹配文稿: the quest table as the script
        from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
        from twobyteasr.studio.studio_script_match import open_script_match_dialog
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        cues = [StudioCue('a', 0, 1500, '我们到琥珀港了', speaker_id='S01'),
                StudioCue('b', 1600, 3000, '先去找星沙吧', speaker_id='S01')]
        project = SubtitleProject(media=StudioMedia(path=str(out / 'missing.mp4'), duration_ms=5000), cues=cues)
        path = save_project(project, out / 'match.2byteproj')
        page = SubtitleStudioPage()
        page.video.load = lambda *_a, **_k: None
        page._generate_waveform = lambda *_a, **_k: None
        page.resize(1400, 860)
        page.open_project(path)
        page.show()
        wait(1500)
        state = {}

        def step_wizard():
            wizard = app.activeModalWidget()
            state['wizard'] = wizard
            button = next((b for b in wizard.findChildren(QPushButton) if b.text().startswith('官方剧情对话')), None)
            check('wizard shows the official dialogue button', button is not None and button.isVisible())
            wizard.grab().save(str(out / '05-wizard.png'))
            if button is None:
                wizard.reject()
                return
            QTimer.singleShot(700, step_pick)
            button.click()
            QTimer.singleShot(500, step_loaded)

        def step_pick():
            picker = app.activeModalWidget()
            picker.grab().save(str(out / '06-quest-picker.png'))
            items = picker.comboBoxItems() if hasattr(picker, 'comboBoxItems') else []
            check('quest picker lists the quest', any('第一章 琥珀港' in item for item in items), items=items)
            picker.accept()

        def step_loaded():
            wizard = state['wizard']
            from PySide6.QtWidgets import QPlainTextEdit
            editor = next((e for e in wizard.findChildren(QPlainTextEdit) if e.objectName() == 'scriptMatchInput'), None)
            text = editor.toPlainText() if editor is not None else ''
            check('quest lines fill the script', text.splitlines() == ['我们到琥珀港了。', '先去找星砂吧。'], text=text)
            wizard.grab().save(str(out / '07-script-loaded.png'))
            wizard.reject()

        QTimer.singleShot(1200, step_wizard)
        open_script_match_dialog(page)
        wait(300)
    except Exception as exc:  # recorded, not raised: the parent reads the JSON
        import traceback
        check('no exception', False, error=repr(exc), trace=traceback.format_exc())
    finally:
        if page is not None:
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
