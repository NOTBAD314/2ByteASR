"""Real-window check of the 12-15b daily: 兔白 cuts a stretch, remembers it, makes 花字 and takes it back.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261215b`` (isolated data, from
``scripts/verify_daily_20261215b_headed.py``). It asks the real text model through her own chat card. The user's
pointer and keyboard are never used.

* G: the built-in glossaries know 白银之城, also by its English name.
* C: 「剪掉第 8 秒到第 10 秒」 cuts the picture and moves the later captions; her own undo button puts it back.
* M: the next question can refer to what was just said.
* H: 花字 goes confirm, pictures, apply, one undo step; the captions then play, and undo removes them.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], answers={}, passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, kept = sys.excepthook, {}
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def software_video():
        """On a machine whose graphics device cannot start (Tubai2 after some reboots), play through the app's own
        software level. The record says so; a normal machine keeps its normal route."""
        from ..playback import mpv_graphics
        use = os.environ.get('TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO') == '1'
        if use:
            mpv_graphics.remembered = lambda identity, *, now=None: 3
        result['metrics']['video_route'] = 'software (WARP)' if use else 'normal'

    def state(page):
        from .bunny_hands_cases import _project_state
        return _project_state(page.project)

    def opened():
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        page = window.studio_page
        window.open_studio_project(str(path))
        ready = wait(120000, lambda: page.project is not None and page.isVisible()
                     and not window._studio_loading_session.active and page._readiness.ready)
        check('工程在工作台里打开', ready)
        if ready:
            kept['page'] = page
            page.volume_slider.setValue(0)
            wait(3000)
        return page if ready else None

    def glossary(page):
        from ..glossary.catalog_metadata import BUILTIN_GAME_PROFILES, canonicalize_runtime_game_name
        import subtitle_core
        data = json.loads(Path(subtitle_core.GAME_PROFILES_PATH).read_text('utf-8-sig'))['profiles']
        check('G: 内置词库有《白银之城》，英文名也认得', '白银之城' in BUILTIN_GAME_PROFILES and '白银之城' in data
              and canonicalize_runtime_game_name('Silver Palace') == '白银之城', list(data)[:20])

    def open_chat(page):
        from ..app import bunny_chat, bunny_permissions
        from ..app.bunny_chat import NOTICE_KEY
        from ..app.onboarding import load_state, save_state as save_onboarding
        save_onboarding(dict(load_state(), **{NOTICE_KEY: True}))
        bunny_permissions.save(dict(bunny_permissions.DEFAULTS, level='auto', keep_chat=False, see_screen=False,
                                    files_anywhere=False))
        bunny_chat.BunnyChat.FLOATING = False
        from ..providers.llm_config import activate_ai_service
        settings = window.legacy.RUNTIME_SETTINGS                   # this run's own copy; the key comes from the starter
        activate_ai_service(settings, 'deepseek', unified=True)
        settings['models'].update(polish_model='deepseek-flash', group_model='deepseek-flash')
        chat = kept['chat'] = bunny_chat.open_bunny_chat(window)
        chat.reveal_all()
        wait(1500)
        chat._sync_chat_context()
        chat.reveal_all()
        chat.settings = bunny_chat.runtime_settings(window)         # her card may be older than the choice above
        chat.ready, chat.service = bunny_chat.ai_readiness(chat.settings)
        if not check('兔白的聊天打开，文字 AI 可用', chat.ready, chat.service):
            kept.pop('chat').close_chat()

    def ask(question, key, seconds=130):
        chat = kept['chat']
        first, began = len(chat.transcript), time.monotonic()
        chat.ask_now(question)
        quiet = [None]

        def settled():
            if chat.typer.running:
                chat.typer.finish()
            chat.reveal_all()
            if chat.busy or chat._pending:
                quiet[0] = None
                return False
            quiet[0] = quiet[0] or time.monotonic()
            return time.monotonic() - quiet[0] > .8
        done = wait(seconds * 1000, settled)
        said = [text for who, text in chat.transcript[first:] if who != 'user']
        result['answers'][key] = dict(question=question, said=said, seconds=round(time.monotonic() - began, 1), done=done)
        shot(key, chat)
        save_result()
        return done, '\n'.join(map(str, said))

    def cut(page):
        from .bunny_hands_cases import _EXPECT
        before, steps = state(page), page.undo_stack.index()
        done, said = ask('剪掉第 8 秒到第 10 秒，后面接上。', 'cut')
        now = state(page)
        wrong = {k: (now.get(k), v) for k, v in _EXPECT['s07'].items() if now.get(k) != v}
        other = sorted(k for k in before.keys() | now.keys() if k not in _EXPECT['s07'] and before.get(k) != now.get(k))
        check('C: 剪掉 8–10 秒，画面和后面的字幕往前接，只记一步', done and not wrong and not other
              and page.undo_stack.index() == steps + 1, dict(wrong=wrong, other=other, said=said[-300:]))
        shot('cut-window')
        done, said = ask('我刚才让你剪掉的是几秒到几秒？', 'memory', 60)
        check('M: 接着问，她记得刚才剪的是 8 到 10 秒', done and '8' in said and '10' in said, said[-300:])
        chat = kept['chat']
        kept['undo_visible'] = chat.undo_button.isVisible()
        if page.undo_stack.index() == steps + 1:
            (chat.undo_button.click if kept['undo_visible'] else page.undo_stack.undo)()
        wait(1500)
        check('C: 撤销一步就回到原样', state(page) == before and page.undo_stack.index() == steps,
              dict(by_her_button=kept['undo_visible']))

    def huazi(page):
        chat = kept['chat']
        before, steps = state(page), page.undo_stack.index()

        def button(key):
            return next((b for b in chat.thread.findChildren(QPushButton)
                         if b.property('huaziAction') == key and b.isEnabled()), None)
        began = time.monotonic()
        ask('把第 2 句和第 6 句做成花字，吵一点', 'huazi-ask', 90)
        asked = button('confirm')
        check('H: 做花字前先说明会计费，等用户确认', asked is not None, result['answers']['huazi-ask']['said'][-1:])
        if asked is not None:
            asked.click()
            wait(3000, lambda: chat.busy)
        wait(200000, lambda: not chat.busy)
        wait(1500)
        ready = button('apply') is not None
        chat.reveal_all()
        proposal = getattr(chat, '_huazi', None) or {}
        items = (proposal.get('plan') or {}).get('items') or []
        pictures = proposal.get('pictures') or {}
        shot('huazi-cards', chat)
        for number, data in pictures.items():
            (output / f'huazi-{number}.png').write_bytes(data)
        check('H: 挑出几句，每一句都有预览图，工程还没动', ready and items and all(pictures.get(i['id']) for i in items)
              and state(page) == before and page.undo_stack.index() == steps,
              dict(items=[(i['id'], i['word'], i['look'], i['size'], i['position']) for i in items],
                   seconds=round(time.monotonic() - began, 1), last=[t for _, t in chat.transcript[-2:]]))
        if not ready or not items:
            return
        button('apply').click()
        wait(2500)
        chosen = {i['id'] for i in items}
        from ..caption_design.huazi_styles import ordered
        styled = {n for n, c in enumerate(ordered(page.project), 1) if c.style_id.startswith('bunny-huazi-')}
        check('H: 套用只改挑中的那几句，只记一步', styled == chosen and page.undo_stack.index() == steps + 1,
              dict(styled=sorted(styled), chosen=sorted(chosen)))
        first = ordered(page.project)[min(chosen) - 1]
        page._seek((first.start_ms + first.end_ms) / 2000)
        wait(6000)
        shot('huazi-studio')
        page._seek(max(0, first.start_ms / 1000 - .5))
        wait(800)
        at = float(page.video.controller.observed_property('time-pos', 0) or 0)
        page._toggle_playback()
        wait(3000)
        moved = float(page.video.controller.observed_property('time-pos', 0) or 0)
        page.video.set_paused(True)
        check('H: 套上花字后能播放', moved - at > 1.5, dict(before=at, after=moved))
        page.undo_stack.undo()
        wait(1200)
        check('H: 撤销后花字全部拿掉', state(page) == before)

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            software_video()
            wait(2000)
            page = opened()
            for step in (glossary, open_chat, cut, huazi):
                if page is None or (step in (cut, huazi) and not kept.get('chat')):
                    break
                began = time.monotonic()
                try:
                    step(page)
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if kept.get('chat') is not None:
            kept['chat'].close_chat()
        if kept.get('page') is not None:
            kept['page'].undo_stack.setClean()                      # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
