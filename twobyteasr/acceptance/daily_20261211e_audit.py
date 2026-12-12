"""Real-window check of the fifth 12-11 daily: 兔白's picked purr and glossary names written into the subtitles.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261211e`` (isolated data, offline, from
``scripts/verify_daily_20261211e_headed.py``; source or frozen). Pointer and keyboard are never used.

* imports: every module changed since the 21:43 daily (4ea20744) imports.
* B1-B3: ``bunny_sound_audit``: the packaged bank, her audio process, the 「兔白声音风格」 setting.
* B4: the bank holds the picked purr (what the recipes make now): about 360 Hz, 4 to 8 soft rolls a second.
* B5: kept stroking her goes purr, deep purr, sleepy purr; each breath reaches her audio process.
* B6: walking and button sounds are 5 dB down in the bank, and her errands play the shared sounds 5 dB down.
* G1: a confirmed alias is written into the subtitle, a risky one stays a suggestion.
* G2: 「AI 词库校对」 shows what was heard, lists the waiting suggestions unticked, restores and undoes.
* G3: the completion summary says how many names were written and how many suggestions wait.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = ('app.bunny_errands', 'app.bunny_sfx', 'app.bunny_sound_recipes', 'app.completion_summary',
           'glossary.glossary_proofread', 'glossary.recognition_review_import', 'glossary.source_review_policy',
           'glossary.terminology', 'providers.asr_provider_snapshot', 'recognition.recognition_outcome',
           'subtitle_rules.polishing')
HEARD = '名朝のあの羅針ロイ人に星の光を'
WRITTEN = '鳴潮のあの羅針ロイ人に星の光を'


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def shot(name):
        base = window.grab()
        painter = QPainter(base)
        origin = window.mapToGlobal(QPoint(0, 0))
        for top in QApplication.topLevelWidgets():
            if top is not window and top.isVisible() and top.width() > 1:
                painter.drawPixmap(top.mapToGlobal(QPoint(0, 0)) - origin, top.grab())
        painter.end()
        base.save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def bunny():
        from .bunny_sound_audit import run
        run(window, output, check, settle, result)

    def picked_purr():
        import zipfile
        import numpy as np
        from ..app import bunny_sfx, bunny_sound_recipes as recipes
        with zipfile.ZipFile(bunny_sfx._bank_path()) as bank:
            names = [(style, name) for style in recipes.STYLES for name in (*recipes.PURRS, 'snore', 'hop')
                     if recipes.own(name, style)]
            stale = [f'{style}/{name}/{variant}' for style, name in names for variant in range(recipes.VARIANTS)
                     if bank.read(bunny_sfx.bank_key(name, style, variant))
                     != np.frombuffer(bunny_sfx._synthesize(name, variant, 1.0, style), '<i2')[0::2].tobytes()]
        purr = np.concatenate([np.frombuffer(bunny_sfx.sound_pcm('purr', v), '<i2')[0::2].astype(float)
                               for v in range(recipes.VARIANTS)])
        power = np.convolve(np.abs(np.fft.rfft(purr)) ** 2, np.ones(9), mode='same')
        pitch = float(np.fft.rfftfreq(len(purr), 1 / bunny_sfx.RATE)[np.argmax(power)])
        envelope = np.convolve(np.abs(purr), np.ones(480) / 480, mode='same')[::48]
        envelope -= envelope.mean()
        power = np.abs(np.fft.rfft(envelope * np.hanning(len(envelope)))) ** 2
        freqs = np.fft.rfftfreq(len(envelope), .001)
        band = (freqs > 3) & (freqs < 35)
        rolls = float((freqs[band] * power[band]).sum() / power[band].sum())
        check('B4: 声音包里的呼噜是选定的那版（约 360 Hz，每秒 4 到 8 个「噜」）',
              not stale and 290 < pitch < 400 and 4 < rolls < 8,
              dict(stale=stale[:6], sounds=len(names), strongest_hz=round(pitch), rolls_per_s=round(rolls, 1)))

    def stroking():
        from ..app.bunny_sfx import BunnySfx
        from ..app.tour_mascot import MascotVoice, set_voice_enabled
        os.environ['TWOBYTEASR_BUNNY_ENTRY_AUDIT'] = '1'
        set_voice_enabled(True)
        voice = MascotVoice()
        live, sfx, got = voice._audio, BunnySfx(voice, warm=False), []
        try:
            voice.warm_up()
            settle(12000, until=lambda: live.device_status is not None or live._failed)
            until = time.monotonic() + 11.5
            while time.monotonic() < until:
                sfx.purr.keep(1.0)
                settle(40)
                if live.last_pcm is not None and (not got or got[-1] is not live.last_pcm):
                    got.append(live.last_pcm)
            sent = sfx.purr.last
            live.last_fade = None
            quiet = settle(4000, until=lambda: live.last_fade is not None and not sfx.purr.active)
            kinds = [row.get('effect') for row in got]
            check('B5: 一直摸她，呼噜由浅到深再到困，每口气都送到播放进程；停手后淡出',
                  list(dict.fromkeys(kinds)) == ['purr', 'purr_deep', 'purr_sleepy'] and len(kinds) >= 6 and quiet,
                  dict(breaths=kinds, last=sent, faded=dict(live.last_fade or {})))
        finally:
            voice.close()
            settle(600)

    def quieter():
        from ..app import bunny_sfx, bunny_sound_recipes as recipes
        ratio = recipes.STEP_AND_PART_GAIN
        check('B6: 走路和碰零件的声音小 5 dB，她说话、玩闹的声音不变',
              abs(ratio - 10 ** (-5 / 20)) < 1e-9 and {'hop', 'plop', 'knock', 'tap', 'pop'} <= recipes.STEPS_AND_PARTS
              and 'giggle' not in recipes.STEPS_AND_PARTS and abs(bunny_sfx.part_volume('bonk') - ratio) < 1e-9,
              dict(gain=round(ratio, 3), sounds=sorted(recipes.STEPS_AND_PARTS), bonk=bunny_sfx.part_volume('bonk')))

    def glossary_project():
        """A Japanese stream line as recognition delivers it, with a confirmed alias and a withheld AI edit."""
        from copy import deepcopy
        from ..glossary.source_review_policy import preserve_source_for_delivery
        from ..glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry, apply_to_segments
        from ..projects.studio_project import StudioCue, StudioMedia, SubtitleProject
        from ..recognition.run_context import RuntimeContext, activate_runtime_context
        from ..recognition.transcript_data import SpeechSegment, WordUnit
        names = GlossarySnapshot((GlossaryLibrary('鳴潮', '鳴潮', '1', (
            TermEntry('鳴潮', ('名朝',), language='ja'), TermEntry('ラハイロイ', ('ラファエロイ',), language='ja'),
            TermEntry('スカー', ('スカ',), language='ja'))),))
        context = RuntimeContext(task_language='ja', requested_language='ja', enable_domain_terms=True,
                                 glossary_snapshot=names, asr_settings_snapshot={'models': {}, 'switches': {
                                     'enable_ai_polish': True, 'prefer_arabic_numbers': True}})
        journal, segments, cues, spans, evidence = [], [], [], {}, {}
        withheld = {'from': '羅針ロイ', 'to': 'ラハイロイ', 'start': 5, 'end': 9, 'glossary_term': True,
                    'rule_id': 'japanese_semantic_needs_listening'}
        for number, (text, held) in enumerate(((HEARD, [withheld]), ('どうせスカってなるんだろう', [])), 1):
            source = SpeechSegment(number, 0, len(text), text, .8,
                                   [WordUnit(i, i + 1, c, .8) for i, c in enumerate(text)])
            with activate_runtime_context(context):
                analysis = apply_to_segments([deepcopy(source)], names)
                analysis[0].caption_arbitration['terminology_polish'] = dict(
                    input_text=analysis[0].text, final_text=analysis[0].text, withheld_japanese_edits=held)
                preserve_source_for_delivery([source], analysis, summary={'term_context': {}},
                                             record=lambda name, **row: journal.append(dict(row, event=name)))
            segments.append(source)
            key = f'final-{number}'
            cues.append(StudioCue(key, number * 10000, number * 10000 + 9000, source.text, 'S1'))
            spans[key] = {'parts': [{'source_id': number, 'char_start': 0, 'char_end': len(source.text),
                                     'raw_text': source.text, 'index_unit': 'python_unicode_codepoint'}]}
            evidence[f'segment:{number}'] = {'caption_arbitration': source.caption_arbitration}
        project = SubtitleProject(StudioMedia('missing.mp4', duration_ms=40000), cues=cues)
        project.generation_metadata['language'] = {'code': 'ja'}
        project.generation_metadata['segmentation_source_spans'] = {'cues': spans}
        project.asr_evidence = evidence
        return project, segments, journal

    def glossary():
        project, segments, journal = glossary_project()
        written = segments[0].caption_arbitration['terminology_polish'].get('delivered_aliases') or []
        check('G1: 词库确认过的别名直接写进字幕；「スカ」这种太短的只留作建议',
              segments[0].text == WRITTEN and [(r['from'], r['to']) for r in written] == [('名朝', '鳴潮')]
              and segments[1].text == 'どうせスカってなるんだろう',
              dict(texts=[s.text for s in segments], written=written))
        window._show_glossary_proofread(str(output / 'glossary.2byteproj'), project)
        page = window.glossary_proofread_page
        settle(15000, until=lambda: {'final-1', 'final-2'} <= set(page._by_id))
        settle(1500)
        row = page._by_id['final-1']
        waiting = {key: [(i['original'], i['replacement'], bool(i['checked'])) for i in page._by_id[key]['issues']
                         if i.get('recognition_import')] for key in ('final-1', 'final-2')}
        shot('glossary-proofread')
        check('G2: 校对页显示原来听到的字，没采用的两条建议列出来、不勾选',
              page.isVisible() and (row['origin'], row['base']) == (HEARD, WRITTEN)
              and waiting == {'final-1': [('羅針ロイ', 'ラハイロイ', False)], 'final-2': [('スカ', 'スカー', False)]},
              dict(origin=row['origin'], base=row['base'], waiting=waiting))
        page._revert('final-1')
        settle(500)
        restored = project.cues[0].text
        shot('glossary-restored')
        page._stack.undo()
        settle(500)
        undone = project.cues[0].text
        check('G2: 「还原这句」换回听到的字，撤销后又是词库的名字',
              (restored, undone) == (HEARD, WRITTEN), dict(restored=restored, undone=undone))
        settle(3000, until=lambda: not page._save_timer.isActive())
        from ..app.completion_summary import completion_summary
        from ..recognition.recognition_outcome import normalize_recognition_outcome
        payload = {'status': 'success', 'result': {'cue_count': 2}, 'events': journal,
                   'polishing_summary': {'success_batches': 1, 'success_cues': 2, 'term_context': {'accepted_edits': 1}}}
        summary = completion_summary(payload, normalize_recognition_outcome(payload))
        chips = [text for text, tone in summary.chips if tone == 'warning']
        check('G3: 完成页写明词库写入 1 处、还有 2 处建议没采用',
              any(value.startswith('1') and caption == '词库写入字幕' for value, caption in summary.tiles)
              and any('2 处尚未采用' in text for text in chips), dict(tiles=summary.tiles, chips=chips))

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            settle(2000)
            for step in (imports, bunny, picked_purr, stroking, quieter, glossary):
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = (bool(result['checks']) and not result['errors']
                            and all(c['passed'] for c in result['checks']))
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
