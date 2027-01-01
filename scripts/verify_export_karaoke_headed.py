"""Real-window check for milestone 5 (2026-12-09).

On a private Windows desktop, with a real Studio page: the subtitle card's
right-click menu offers K 轴编辑; the K-axis window splits by kana, a boundary
is dragged with the mouse, the fill follows the playhead, 保存 writes the K axis
and one undo removes it; a caption edited after timing shows the mismatch
warning; the 导出字幕 window offers WebVTT / B 站 BCC / FCPXML / 剪映草稿 and
the ASS karaoke tags, exports them through the write → read-back path, and the
files are parsed back. Screenshots and a JSON of the checks are saved.

    python -X utf8 scripts/verify_export_karaoke_headed.py --output <dir>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JA = ["きょうはいい天気", "ちょっと待って", "やばい", "マジで", "このボス強すぎる", "回復して", "ナイス", "勝った"]
ZH = dict(zip(JA, ["今天天气真好", "等一下", "糟了", "真的假的", "这个Boss太强了", "快回血", "漂亮", "赢了"]))


class _Provider:
    provider_id = "stand-in"
    model = "stand-in"

    def structured_complete(self, messages, schema, **kwargs):
        payload = json.loads(messages[-1]["content"])
        return {"items": [{"id": line["id"], "translation": ZH[line["text"]]}
                          for line in payload["lines"] if line["translate"]]}


def _child(out: Path) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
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
            # No running event loop here: deleteLater() needs an explicit flush.
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.01)

    def wait_for(predicate, ms=30000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not predicate():
            app.processEvents()
            time.sleep(0.02)
        return predicate()

    page = None
    try:
        from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                                        save_project)
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        from twobyteasr.subtitle_rules import karaoke_timing as kt
        from twobyteasr.subtitle_rules import subtitle_translation as st
        cues = [StudioCue(f'c{i}', 1000 + i * 3000, 3500 + i * 3000, text, speaker_id='S00' if i % 2 == 0 else 'S01')
                for i, text in enumerate(JA)]
        project = SubtitleProject(media=StudioMedia(path=str(out / 'synthetic.mp4'), duration_ms=30_000,
                                                    width=1920, height=1080),
                                  cues=cues, speakers=[StudioSpeaker('S00', '主播'), StudioSpeaker('S01', '嘉宾')])
        project.generation_metadata['language'] = {'code': 'ja'}
        project.validate()
        st.apply_translation_result(project, st.translate(project, [c.id for c in cues], _Provider(), target='zh-Hans'))
        path = save_project(project, out / 'm5.2byteproj')
        page = SubtitleStudioPage()
        page.video.load = lambda *_a, **_k: None
        page._generate_waveform = lambda *_a, **_k: None
        page.resize(1500, 900)
        page.open_project(path)
        page.show()
        wait(1500)
        # Measured words for the first caption (the stand-in for recognition word times).
        words = [kt.WordTime(0, 4, 100, 900), kt.WordTime(4, 6, 1000, 1400), kt.WordTime(6, 8, 1500, 2300)]
        original_words = kt.recognition_words
        kt.recognition_words = lambda _p, cue: list(words) if cue.text == JA[0] else original_words(_p, cue)

        # 1. right-click menu on the subtitle card
        from twobyteasr.studio.studio_translation_edit import show_cue_list_context_menu
        seen = []

        def grab_menu():
            popup = QApplication.activePopupWidget()
            if popup is not None:
                seen.extend(action.text() for action in popup.actions())
                popup.grab().save(str(out / '01-cue-menu.png'))
                popup.close()
        table = page.cue_table
        rect = table.visualRect(page.cue_model.index(0, 0))
        QTimer.singleShot(600, grab_menu)
        show_cue_list_context_menu(page, rect.center())
        check('card menu offers K 轴编辑', 'K 轴编辑…' in seen, actions=seen)

        # 2. the K-axis window
        from twobyteasr.studio.karaoke_editor_ui import apply_timing, open_karaoke_editor
        editor = open_karaoke_editor(page, 'c0', exec_dialog=False)
        editor.resize(760, 330)
        editor.show()
        wait(500)
        check('timing from measured words', editor.timing['source'] == 'words', source=editor.timing['source'])
        editor.split_segments.buttons[editor.split.findData('kana')].click()
        wait(200)
        units = [editor.cue.text[a:b] for a, b in editor.timing['spans']]
        check('kana split joins small kana', units[0] == 'きょ' and len(units) == 7, units=units)
        lane = editor.lane
        y = int(lane.height() / 2)
        x0 = int(lane.x_of(lane.marks[1]))
        target = int(lane.x_of(650))
        QTest.mousePress(lane, Qt.MouseButton.LeftButton, pos=QPoint(x0, y))
        for step in range(1, 6):
            QTest.mouseMove(lane, QPoint(x0 + (target - x0) * step // 5, y))
            wait(30)
        QTest.mouseRelease(lane, Qt.MouseButton.LeftButton, pos=QPoint(target, y))
        wait(200)
        check('boundary dragged with the mouse', abs(editor.timing['marks'][1] - 650) <= 15
              and editor.timing['source'] == 'manual', marks=editor.timing['marks'])
        page.timeline.playhead_ms = page.project.cues[0].start_ms + 1300
        wait(200)
        check('fill follows the playhead', lane.playhead == 1300, playhead=lane.playhead)
        editor.grab().save(str(out / '02-karaoke-editor.png'))
        check('ASS tag preview', editor.ass_preview.text().startswith('{\\k10}{\\kf'), preview=editor.ass_preview.text())
        editor._save()
        apply_timing(page, 'c0', editor.result)
        wait(300)
        check('K axis saved', kt.status(page.project.cues[0]) == 'ok')
        page.undo_stack.undo()
        wait(200)
        check('one undo removes it', kt.timing_of(page.project.cues[0]) is None)
        page.undo_stack.redo()
        wait(200)
        check('redo restores it', kt.status(page.project.cues[0]) == 'ok')

        # 3. a caption edited after timing
        second = open_karaoke_editor(page, 'c2', exec_dialog=False)
        second._save()
        apply_timing(page, 'c2', second.result)
        second.close()
        from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
        page.undo_stack.push(SetCueFieldsCommand(page.project, 'c2', {'text': 'やばいって'}, '改字'))
        wait(300)
        stale = open_karaoke_editor(page, 'c2', exec_dialog=False)
        stale.resize(760, 330)
        stale.show()
        wait(400)
        check('mismatch warning shown', stale.warning.isVisible() and '不匹配' in stale.warning.text(),
              warning=stale.warning.text())
        stale.grab().save(str(out / '03-karaoke-mismatch.png'))
        stale.close()
        editor.close()
        # The card list grows the selected card, so build the menu for c2 directly.
        from twobyteasr.design.studio_theme import create_studio_menu
        from twobyteasr.studio.studio_translation_edit import build_cue_list_menu
        menu = create_studio_menu(table)
        build_cue_list_menu(page, menu, 'c2')
        labels = [action.text() for action in menu.actions()]
        menu.popup(page.mapToGlobal(QPoint(400, 300)))
        wait(300)
        menu.grab().save(str(out / '03b-cue-menu-realign.png'))
        menu.close()
        check('menu marks the caption for re-alignment', 'K 轴编辑（需重新对齐）…' in labels, actions=labels)

        # 4. the 导出字幕 window
        from twobyteasr.exports.studio_export_ui import SubtitleExportDialog
        from twobyteasr.exports import subtitle_formats_extra as extra
        dialog = SubtitleExportDialog(page.project, page.project_path, page, export_on_accept=True, base_name='里程碑5')
        dialog.resize(720, 900)
        dialog.show()
        wait(600)
        names = list(dialog.format_checks)
        check('format cards', names == ['srt', 'ass', 'txt', 'json', 'vtt', 'bcc', 'fcpxml', 'jianying'], names=names)
        dialog.destination_modes['project'].click()
        for name, card in dialog.format_checks.items():
            card.setChecked(name in {'ass', 'vtt', 'bcc', 'fcpxml', 'jianying'})
        wait(300)
        check('剪映 track choice shown', dialog.text_options.jianying_row.isVisible())
        dialog.text_options.jianying.buttons['bilingual'].click()
        check('karaoke tag choice shown', dialog.text_options.karaoke_row.isVisible()
              and '1 条字幕' in dialog.text_options.karaoke_hint.text(), hint=dialog.text_options.karaoke_hint.text())
        dialog.text_options.karaoke.buttons['kf'].click()
        dialog._refresh_preview()
        wait(300)
        dialog.setup_scroll.verticalScrollBar().setValue(0)
        dialog.grab().save(str(out / '04-export-formats.png'))
        dialog.setup_scroll.verticalScrollBar().setValue(dialog.setup_scroll.verticalScrollBar().maximum())
        wait(200)
        dialog.grab().save(str(out / '05-export-options.png'))
        QTest.mouseClick(dialog.export_button, Qt.MouseButton.LeftButton)
        check('export finished', wait_for(lambda: bool(getattr(dialog, 'artifacts', ())), 60000))
        wait(400)
        dialog.grab().save(str(out / '06-export-done.png'))
        files = {a.format: a.path for a in dialog.artifacts}
        check('five formats written', set(files) == {'ass', 'vtt', 'bcc', 'fcpxml', 'jianying'},
              files={k: str(v) for k, v in files.items()})
        vtt = extra.parse_vtt(files['vtt'].read_text('utf-8'))
        bcc = extra.parse_bcc(files['bcc'].read_text('utf-8'))
        fcp, _frame = extra.parse_fcpxml(files['fcpxml'].read_text('utf-8'))
        draft = extra.parse_jianying(files['jianying'].read_text('utf-8'))
        check('vtt / bcc / fcpxml read back', len(vtt) == len(bcc) == len(fcp) == 8, counts=[len(vtt), len(bcc), len(fcp)])
        tracks = sorted({row.track for row in draft})
        check('剪映 draft has 原文 and 译文 tracks', tracks == ['原文', '译文'] and len(draft) == 16, tracks=tracks)
        check('剪映 meta written', (files['jianying'].parent / 'draft_meta_info.json').is_file())
        ass = files['ass'].read_text('utf-8')
        karaoke_lines = [line for line in ass.splitlines() if line.startswith('Dialogue:') and '\\kf' in line]
        check('ASS carries \\kf for the matching caption only', len(karaoke_lines) == 1 and 'きょ' in karaoke_lines[0],
              lines=karaoke_lines)
        dialog.close()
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
