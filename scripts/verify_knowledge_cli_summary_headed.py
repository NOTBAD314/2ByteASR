"""Real-window check for milestone 3 (2026-12-09).

On a private Windows desktop: the AI service list offers Claude Code / Gemini /
CodeBuddy CLI; the 知识库 window edits and saves a profile; 提炼到知识库 shows
proposals, a diff and writes back; 选片汇总表 generates, previews and exports;
the Studio AI page lists both new actions. Text AI answers come from a local
stand-in (no network); screenshots and a JSON of the checks are saved.

    python -X utf8 scripts/verify_knowledge_cli_summary_headed.py --output <dir>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class _FakeProvider:
    def structured_complete(self, messages, schema, **kwargs):
        props = schema.get('properties', {})
        if 'items' in props:
            return {'items': [
                {'kind': 'name', 'term': '琥珀港', 'note': '星槎物语里的港口', 'evidence': '我们到琥珀港了',
                 'verified': 'unknown', 'source': ''},
                {'kind': 'meme', 'term': '上大分', 'note': '赢了的意思', 'evidence': '这把上大分', 'verified': 'unknown',
                 'source': ''}]}
        payload = json.loads(messages[1]['content'])
        ids = [line.split('|')[0][1:] for line in payload['subtitles']]
        half = len(ids) // 2
        return {'segments': [
            {'start_ref': ids[0], 'end_ref': ids[half - 1], 'category': '聊天', 'topic': '开场聊天',
             'summary': '和观众打招呼，说今天要打第三章。', 'cut_points': []},
            {'start_ref': ids[half], 'end_ref': ids[-1], 'category': '游戏', 'topic': 'Boss 战',
             'summary': '和第三章 Boss 苦战，最后极限反杀。', 'cut_points': [{'ref': ids[-3], 'note': '极限反杀'}]}]}


def _child(out: Path) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    apply_theme(theme_key(), app)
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
        # 1. AI service list
        import copy
        from twobyteasr.providers.endpoint_editor_ui import EndpointEditor
        from twobyteasr.storage.settings import DEFAULT_SETTINGS
        editor = EndpointEditor('字幕校对模型', '#e39a73', 'polish', copy.deepcopy(DEFAULT_SETTINGS))
        labels = [editor.service.itemText(i) for i in range(editor.service.count())]
        check('service list offers the three CLIs', all(any(name in label for label in labels) for name in
                                                        ('Claude Code CLI', 'Gemini CLI', 'CodeBuddy CLI')), labels=labels)
        editor.service.setCurrentIndex(editor.service.findData('claude_code_cli'))
        editor.resize(760, 640)
        editor.show()
        wait(600)
        check('CLI page and login button', editor.settings_stack.currentWidget() is editor.cli_page
              and 'Claude Code' in editor.login_button.text(), text=editor.login_button.text())
        editor.grab().save(str(out / '01-service-claude-code.png'))
        editor.close()

        # 2. knowledge base window
        from twobyteasr.glossary import knowledge_base as kb
        from twobyteasr.glossary.knowledge_base_ui import KnowledgeBaseDialog
        profile = kb.create('streamer', '小云', summary='常玩星槎物语的主播，说话快。')
        dialog = KnowledgeBaseDialog(None)
        dialog.show()
        wait(500)
        check('profile listed', dialog.list.count() == 1 and '小云' in dialog.list.item(0).text())
        text = dialog.editor.toPlainText().replace('## 名称\n', '## 名称\n- 阿白 — 小云的猫\n')
        dialog.editor.setPlainText(text)
        wait(100)
        check('save enabled after edit', dialog.save_button.isEnabled())
        dialog.save_current()
        wait(200)
        check('saved to the Markdown file', '- 阿白 — 小云的猫' in profile.path.read_text('utf-8')
              and '名称 1 条' in dialog.details.text(), details=dialog.details.text())
        dialog.grab().save(str(out / '02-knowledge-base.png'))
        dialog.close()

        # 3. extraction with diff and write-back
        from twobyteasr.studio.knowledge_extract_ui import KnowledgeExtractionDialog
        lines = ['大家好我是小云', '我们到琥珀港了', '这把上大分', '阿白又在睡觉']
        extract = KnowledgeExtractionDialog(None, lines=lines, context=['【小云直播】第三章'],
                                            provider_factory=lambda: _FakeProvider())
        extract.show()
        wait(400)
        check('bound profile preselected', '小云' in extract.target.currentText() and '匹配' in extract.target.currentText(),
              text=extract.target.currentText())
        extract.start()
        check('proposals arrive', wait_for(lambda: extract._job is None and extract.table.rowCount() == 2))
        wait(200)
        diff_text = extract.diff_view.toPlainText()
        check('diff preview shows new lines', '+- 琥珀港 — 星槎物语里的港口' in diff_text and '+- 上大分 — 赢了的意思' in diff_text,
              diff=diff_text)
        extract.grab().save(str(out / '03-extract-preview.png'))
        from PySide6.QtCore import Qt
        extract.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
        wait(100)
        check('unticking updates the diff', '上大分' not in extract.diff_view.toPlainText())
        extract.write()
        wait(200)
        written = profile.path.read_text('utf-8')
        check('written incrementally', '- 琥珀港 — 星槎物语里的港口' in written and '上大分' not in written
              and '- 阿白 — 小云的猫' in written)
        extract.grab().save(str(out / '04-extract-written.png'))
        extract.close()

        # 4. summary table and the Studio AI page
        from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
        from twobyteasr.studio.highlight_summary_ui import HighlightSummaryDialog
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        cues = [StudioCue(f'c{i}', i * 10_000, i * 10_000 + 8_000, f'第{i}句字幕内容', speaker_id='S01') for i in range(60)]
        project = SubtitleProject(media=StudioMedia(path=str(out / 'stream.mp4'), duration_ms=600_000), cues=cues)
        path = save_project(project, out / 'summary.2byteproj')
        page = SubtitleStudioPage()
        page.video.load = lambda *_a, **_k: None
        page._generate_waveform = lambda *_a, **_k: None
        page.resize(1500, 900)
        page.open_project(path)
        page.show()
        wait(1500)
        from twobyteasr.studio.ai_actions_page import show_ai_actions_page
        show_ai_actions_page(page)
        wait(600)
        panel = page.ai_actions_page
        from PySide6.QtWidgets import QLabel
        titles = [label.text() for label in panel.findChildren(QLabel) if label.objectName() == 'aiActionTitle']
        check('AI page lists the new actions', any('提炼到知识库' in t for t in titles) and any('选片汇总表' in t for t in titles),
              titles=titles)
        page.grab().save(str(out / '05-ai-page.png'))
        summary = HighlightSummaryDialog(page, project=page.project, provider_factory=lambda: _FakeProvider(),
                                         seek=lambda ms: None)
        summary.chunk.setValue(5)
        summary.show()
        summary.start()
        check('summary generated', wait_for(lambda: summary._job is None and summary.table.rowCount() >= 2))
        wait(300)
        first = [summary.table.item(0, c).text() for c in range(summary.table.columnCount())]
        check('rows show times, category, topic', first[1] == '0:00:00' and first[4] == '聊天', row=first)
        summary.grab().save(str(out / '06-summary-table.png'))
        from twobyteasr.studio import highlight_summary as hs
        hs.write_xlsx(summary.rows, out / 'summary.xlsx')
        from twobyteasr.glossary.term_import_files import read_xlsx
        sheet = read_xlsx((out / 'summary.xlsx').read_bytes())
        check('xlsx export readable', sheet[0][0] == '序号' and len(sheet) == summary.table.rowCount() + 1)
        summary.copy_tsv()
        check('TSV on the clipboard', app.clipboard().text().startswith('序号\t开始'))
        summary.close()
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
