"""Real-window check of the third 12-11 daily: 兔白's model pairings and the FireRed silence fix.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261211c`` (isolated data, offline, from
``scripts/verify_daily_20261211c_headed.py``; source or frozen), on the home page. Pointer and
keyboard are never used; her text AI is a stand-in that only repeats what the program handed it, so
this checks what she is given and what the window shows, not how well a real AI words it.

* imports: every module changed since the 12:44 daily (7d445e3b) imports.
* F: the FireRed worker file this build runs listens again to windows that came back silent, and both
  the old and the new wording of "nothing was heard" are explained as the same problem.
* T: the pairing table names models the home page offers and fits the computer.
* N: without a text AI (a new profile has none) she answers the same question from the table, with a card.
* C: three questions about models (日语, 中文, 繁體) are looked up before she answers, in one request
  each, and her answer shows in the window; a question about something else is not.
* H: every home tip about pairings shows whole in her bubble.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = ('app.bunny_pairings', 'app.bunny_chat', 'app.bunny_howto', 'app.bunny_lookup', 'app.bunny_lore',
           'app.bunny_manual', 'app.bunny_persona', 'app.bunny_report', 'app.bunny_tips', 'app.bunny_tools',
           'app.bunny_troubleshoot', 'app.tutorial_chapters', 'app.home_script_match',
           'recognition.asr', 'recognition.diagnosis_checks', 'recognition.firered_silence_recheck',
           'recognition.independent_review')
QUESTIONS = (('日语视频怎么搭配模型', '搭配（日语'), ('主力转写用哪个模型好', '主力转写（先推荐 MOSS、MAI 2.5 或 Qwen-Audio 3.1）'),
             ('字幕時間軸選哪個', '字幕时间轴（只能选本机模型）'))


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
        """The window with every visible window above it (a private desktop has no screen to grab)."""
        base = window.grab()
        painter = QPainter(base)
        origin = window.mapToGlobal(QPoint(0, 0))
        for top in QApplication.topLevelWidgets():
            if top is window or not top.isVisible() or top.width() < 2:
                continue
            painter.drawPixmap(top.mapToGlobal(QPoint(0, 0)) - origin, top.grab())
        painter.end()
        base.save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def plain(card):
        return ''.join(card.last_reply_html()).replace(chr(0x2060), '')

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def firered():
        from ..recognition.run_diagnosis import diagnose_run
        root = Path(getattr(sys, '_MEIPASS', '') or Path(__file__).resolve().parents[2])
        workers = [path for folder in (root, Path(sys.executable).parent) for path in
                   (folder / 'firered_aed_worker.py', folder / 'workers' / 'firered_aed_worker.py') if path.is_file()]
        check('F: 这一版带的 FireRed 工作程序会把整段静音的窗口切短再听一次',
              bool(workers) and all('_recheck_silence' in path.read_text('utf-8') for path in workers),
              [str(path) for path in workers])
        words = ('FireRed worker returned no parsed tokens', 'FireRed 听完了 15 分 31 秒的音频，没有认出任何说话内容。')
        kinds = {text: list(diagnose_run(dict(status='failed', result=dict(error=text)), ai_ready=True).rule_ids)[:1]
                 for text in words}
        check('F: 没听出字的旧说法和新说法都认成同一个原因', all(kind == ['empty_result'] for kind in kinds.values()), kinds)

    def table():
        from ..app import bunny_pairings
        began = time.monotonic()
        text = bunny_pairings.advice(window.legacy.RUNTIME_SETTINGS)
        result['metrics']['advice_s'] = round(time.monotonic() - began, 2)
        (output / 'advice.txt').write_text(text, 'utf-8')
        from ..recognition.recognition_choices import host_profile
        host = host_profile()
        result['metrics']['host'] = dict(nvidia=host.cuda_possible, system=host.system)
        named = all(word in text for word in ('MOSS（本机）', 'MAI 2.5（云端）', 'Qwen-Audio 3.1（云端）', 'FireRedASR2-AED',
                                              'Qwen3 对齐', '搭配（中文', '搭配（日语', '搭配（英语、韩语和欧洲语言'))
        check('T: 搭配表有三个推荐主力，中文、日语和其他语言各有搭配', named, dict(characters=len(text)))
        check('T: 没有 NVIDIA 显卡才说本机 MOSS 不能用',
              ('MOSS（本机）：这台电脑不能用' in text) == (not host.cuda_possible), text.splitlines()[2])

    def chat():
        from ..app import bunny_chat, bunny_persona
        from ..app.onboarding import load_state, save_state
        from ..providers import ai_providers
        save_state(dict(load_state(), **{bunny_chat.NOTICE_KEY: True}))
        sent = []

        class StandIn:
            def complete(self, messages, **_kwargs):
                last = str(messages[-1].get('content') or '')
                if last == bunny_persona.SUGGEST_ONLY:
                    return '{"suggest": ["好的", "再说说"]}'
                sent.append(last)
                rows = [row for row in last.splitlines() if row[:2] in ('1.', '2.', '3.')][:3]
                lines = ['兔白查了这台电脑，先试这几组：', *rows] if rows else ['这个不用查模型搭配～']
                return json.dumps(dict(lines=lines, mood='happy'), ensure_ascii=False)

        ready, provider = bunny_chat.ai_readiness, ai_providers.provider_for_stage
        bunny_chat.ai_readiness = lambda _settings: (True, '验收用的替身')
        ai_providers.provider_for_stage = lambda *_args, **_kwargs: StandIn()
        try:
            card = bunny_chat.open_bunny_chat(window)
            settle(1500)
            card.ready = False
            card.reveal_all()
            card.input.setText(QUESTIONS[0][0])
            card.send()
            settle(1200)
            card.reveal_all()
            settle(900)
            told = '\n'.join(str(text) for who, text in card.transcript[-8:] if who != 'user').replace(chr(0x2060), '')
            check('N: 没设置文字 AI 也能直接说出日语的几组搭配',
                  not sent and '日语视频' in told and 'Haas-ja-v1.0' in told and 'Qwen3 对齐' in told, told[:600])
            shot('chat-no-ai')
            card.ready = True                  # the resident one was made before the stand-in came
            for number, (question, wanted) in enumerate(QUESTIONS, 1):
                card.reveal_all()
                before = len(sent)
                card.input.setText(question)
                card.send()
                done = settle(60000, until=lambda: not card.busy)
                settle(300)
                card.reveal_all()
                settle(700)
                handed = sent[before] if len(sent) > before else ''
                shown = plain(card)
                check(f'C: 「{question}」先查好搭配再回答，一次请求就答完',
                      done and len(sent) == before + 1 and handed.startswith('【兔白查到的：推荐的模型搭配】')
                      and wanted in handed and 'MOSS' in shown,
                      dict(requests=len(sent) - before, handed=handed[:200], shown=shown[:300]))
                shot(f'chat-{number}')
            before = len(sent)
            card.input.setText('字幕怎么切开')
            card.send()
            settle(60000, until=lambda: not card.busy)
            check('C: 问别的事情时不会先查模型搭配', len(sent) == before + 1 and '推荐的模型搭配】' not in sent[-1],
                  sent[-1][-160:] if sent else None)
            card.reveal_all()
            tips(card)
            card.close_chat()
        finally:
            bunny_chat.ai_readiness, ai_providers.provider_for_stage = ready, provider

    def tips(card):
        from ..app import bunny_persona, bunny_tips
        wanted = [tip for where, tip in bunny_tips.TIPS if where == bunny_tips.HOME
                  and any(word in tip for word in ('主力', '时间轴', '模型不知道'))]
        missing = []
        for tip in wanted:
            card.say(bunny_persona.BunnyReply(lines=[tip], mood='happy'))
            card.reveal_all()
            settle(250)
            import re
            shown = re.sub(r'<[^>]+>|\s', '', plain(card))
            if re.sub(r'\*\*|\s', '', tip) not in shown:
                missing.append((tip, shown[:120]))
        shot('tip')
        check(f'H: 首页 {len(wanted)} 条模型搭配小提示都能完整显示', len(wanted) >= 7 and not missing, missing or None)

    def run_all():
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(2500)
            shot('home')
            for step in (imports, firered, table, chat):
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
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
