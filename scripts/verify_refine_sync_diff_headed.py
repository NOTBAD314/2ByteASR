"""Real-window check for milestone 4 (2026-12-09).

On a private Windows desktop, with a real Studio page: the translation window
offers 精翻 and runs literal → reflection → polish (text AI answers come from a
local stand-in); the subtitle track menu lists 字幕时间同步 / 与外部字幕比较;
the sync window detects a 1.8 s offset from a generated WAV (decoded by the
app's own ffmpeg path), applies it and one undo restores it; the diff window
reads an external SRT, shows each kind with character diffs, applies the
chosen rows and one undo restores the track. Screenshots and a JSON of the
checks are saved.

    python -X utf8 scripts/verify_refine_sync_diff_headed.py --output <dir>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JA = ["行くぞ！", "ちょっと待って、まだ準備できてない", "やばい", "マジで", "このボス強すぎる",
      "回復して！", "ナイス！", "えっ、何それ", "もう一回やろう", "おつかれさまでした", "左に敵がいる", "勝った！"]
LITERAL = dict(zip(JA, ["去吧！", "等一下，我还没准备好", "危险", "真的吗", "这个Boss太强了", "快回血！", "好的！",
                        "诶，那是什么", "再来一次吧", "辛苦了", "左边有敌人", "胜利了！"]))
POLISHED = {"行くぞ！": "走了！", "やばい": "糟了", "ナイス！": "漂亮！", "勝った！": "赢了！"}
STARTS = [2000, 5200, 9800, 12100, 17400, 20600, 26300, 29000, 34800, 38200, 43900, 47100]
ENDS = [3900, 8700, 11000, 15600, 19200, 24800, 27900, 32600, 37000, 41900, 45600, 49800]
OFFSET_MS = 1800


class _Provider:
    provider_id = "stand-in"
    model = "stand-in"

    def structured_complete(self, messages, schema, **kwargs):
        from twobyteasr.subtitle_rules import refined_translation as rt
        from twobyteasr.subtitle_rules import subtitle_translation as st
        payload = json.loads(messages[-1]["content"])
        time.sleep(0.2)
        if schema is st.RESPONSE_SCHEMA:
            return {"items": [{"id": line["id"], "translation": LITERAL[line["text"]]}
                              for line in payload["lines"] if line["translate"]]}
        if schema is rt.REFLECT_SCHEMA:
            return {"items": [{"id": row["id"], "issues": ["太生硬，换成口语"] if row["source"] in POLISHED else []}
                              for row in payload["items"]]}
        return {"items": [{"id": row["id"], "translation": POLISHED.get(row["source"], row["draft"])}
                          for row in payload["items"]]}


def _wav(path: Path, intervals, rate=16000):
    import numpy as np
    rng = np.random.default_rng(7)
    total = max(end for _s, end in intervals) + 6000
    samples = rng.normal(0, 0.005, int(total * rate / 1000))
    for start, end in intervals:
        a, b = int(start * rate / 1000), int(end * rate / 1000)
        ramp = np.minimum(1.0, np.minimum(np.arange(b - a), np.arange(b - a)[::-1]) / (0.02 * rate))
        samples[a:b] += rng.normal(0, 0.25, b - a) * ramp          # 20 ms fade in / out
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data)


def _srt(path: Path, rows):
    def stamp(ms):
        return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    blocks = [f"{index}\n{stamp(s)} --> {stamp(e)}\n{text}\n" for index, (s, e, text) in enumerate(rows, 1)]
    path.write_text("\n".join(blocks), encoding="utf-8")


def _child(out: Path) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    from PySide6.QtCore import QPoint, Qt, QTimer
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
        media = out / 'speech.wav'
        _wav(media, [(s + OFFSET_MS, e + OFFSET_MS) for s, e in zip(STARTS, ENDS)])
        cues = [StudioCue(f'c{i}', STARTS[i], ENDS[i], text, speaker_id='T1') for i, text in enumerate(JA)]
        project = SubtitleProject(media=StudioMedia(path=str(media), duration_ms=60_000), cues=cues,
                                  speakers=[StudioSpeaker('T1', '日语')])
        project.generation_metadata['language'] = {'code': 'ja'}
        path = save_project(project, out / 'm4.2byteproj')
        page = SubtitleStudioPage()
        page.video.load = lambda *_a, **_k: None
        page._generate_waveform = lambda *_a, **_k: None
        page.resize(1500, 900)
        page.open_project(path)
        page.show()
        wait(1500)

        # 1. 精翻 in the translation window
        import twobyteasr.providers.ai_providers as ai_providers
        import twobyteasr.providers.llm_config as llm_config
        import twobyteasr.studio.studio_translation_dialog as dialog_module
        ai_providers.provider_for_stage = lambda *_a, **_k: _Provider()
        llm_config.text_ai_key_missing = lambda *_a, **_k: False
        dialog_module.load_cache = lambda: {}
        dialog_module.save_cache = lambda _cache: None
        translation = dialog_module.SubtitleTranslationDialog(page, scope='all')
        translation.show()
        wait(600)
        check('精翻 offered, off by default', translation.refine_check.isVisible()
              and not translation.refine_check.isChecked(), text=translation.refine_check.text())
        translation.refine_check.setChecked(True)
        translation._start()
        check('translation finished', wait_for(lambda: translation._thread is None, 60000))
        wait(500)
        status = translation.status.text()
        check('status reports the polish step', '成功 12 条' in status and '精翻润色 4 条，8 条直译已合适' in status, status=status)
        translation.grab().save(str(out / '01-translation-refined.png'))
        check('mode remembered on the project', page.project.generation_metadata.get('translation_mode') == 'refined')
        from twobyteasr.subtitle_rules.subtitle_translation import records_of
        records = records_of(page.project)
        polished = {cue.id: records.get(cue.id, {}).get('text') for cue in page.project.cues}
        check('polished lines written', polished.get('c0') == '走了！' and polished.get('c2') == '糟了',
              sample={k: polished[k] for k in ('c0', 'c1', 'c2')})
        translation.close()
        wait(300)

        # 2. the track menu lists both entries
        from twobyteasr.timeline.studio_track_delete import track_menu
        seen = []

        def grab_menu():
            popup = QApplication.activePopupWidget()
            if popup is not None:
                seen.extend(action.text() for action in popup.actions())
                popup.grab().save(str(out / '02-track-menu.png'))
                popup.close()
        QTimer.singleShot(500, grab_menu)
        track_menu(page, 'subtitle', 'T1', page.mapToGlobal(QPoint(300, 600)))
        check('track menu lists sync and compare', any('字幕时间同步' in t for t in seen)
              and any('与外部字幕比较' in t for t in seen), actions=seen)

        # 3. sync against the generated audio
        from twobyteasr.studio.subtitle_sync_ui import open_subtitle_sync
        before = [(c.id, c.start_ms, c.end_ms) for c in page.project.cues]
        sync = open_subtitle_sync(page, 'T1')
        wait(400)
        sync.detect_button.click()
        check('detection finished', wait_for(lambda: sync._job is None and sync.auto_map is not None, 60000),
              label=sync.auto_label.text())
        wait(300)
        offset = sync.auto_map.offset_ms if sync.auto_map else None
        check('detected the 1.8 s offset', offset is not None and abs(offset - OFFSET_MS) <= 80
              and abs(sync.auto_map.scale - 1.0) < 1e-6, offset=offset, label=sync.auto_label.text())
        sync.grab().save(str(out / '03-sync-detected.png'))
        sync.apply_button.click()
        wait(300)
        moved = {c.id: c.start_ms for c in page.project.cues}
        check('applied to the track', abs(moved['c0'] - (STARTS[0] + OFFSET_MS)) <= 80, c0=moved['c0'])
        page.undo_stack.undo()
        wait(200)
        check('one undo restores the times', [(c.id, c.start_ms, c.end_ms) for c in page.project.cues] == before)

        # 4. compare with an external SRT
        rows = []
        for i, text in enumerate(JA):
            start, end = STARTS[i], ENDS[i]
            if i == 2:
                text = 'やばいって'
            if i == 4:
                start, end = start + 500, end + 400
            if i == 7:
                continue
            rows.append((start, end, text))
        rows.append((52_000, 53_500, '（拍手）'))
        external = out / 'external.srt'
        _srt(external, rows)
        from twobyteasr.studio.subtitle_diff_ui import FILTERS, open_subtitle_diff
        diff = open_subtitle_diff(page, 'T1', path=str(external))
        wait(600)
        from twobyteasr.subtitle_rules import subtitle_diff as sd
        counts = sd.counts(diff.items)
        check('diff finds each kind', counts[sd.TEXT] == 1 and counts[sd.TIME] == 1 and counts[sd.DELETED] == 1
              and counts[sd.ADDED] == 1, counts=counts)
        check('row shows a character diff', bool(diff.table.item(0, 5).data(Qt.ItemDataRole.UserRole + 1)))
        diff.grab().save(str(out / '04-diff-all.png'))
        keys = [key for key, _label in FILTERS]
        diff.filter.setCurrentIndex(keys.index(sd.TIME))
        wait(200)
        check('time filter shows the delta', diff.table.rowCount() == 1 and '+0.500' in diff.table.item(0, 3).text(),
              delta=diff.table.item(0, 3).text() if diff.table.rowCount() else '')
        diff.accept_visible.click()
        diff.filter.setCurrentIndex(keys.index(sd.TEXT))
        diff.accept_visible.click()
        diff.filter.setCurrentIndex(keys.index('changes'))
        wait(200)
        diff.grab().save(str(out / '05-diff-chosen.png'))
        before = [(c.id, c.start_ms, c.end_ms, c.text) for c in page.project.cues]
        diff.apply_button.click()
        wait(300)
        texts = {c.id: (c.start_ms, c.text) for c in page.project.cues}
        check('merge applied', texts['c2'][1] == 'やばいって' and texts['c4'][0] == STARTS[4] + 500
              and 'c7' in texts, c2=texts['c2'], c4=texts['c4'])
        page.undo_stack.undo()
        wait(200)
        check('one undo restores the track', [(c.id, c.start_ms, c.end_ms, c.text) for c in page.project.cues] == before)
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
