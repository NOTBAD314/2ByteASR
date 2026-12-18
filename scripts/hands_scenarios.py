"""Opt-in Hands scenarios. Real Qt input, a private desktop and the shared $5 ledger."""
from __future__ import annotations

import json
import os
import sys
import time

import hands_meter as meter
from hands_eval import desktop_empty, instrument
from hands_meter import OUT, ROOT, WORK

CLOCK = time.monotonic
LEVELS = ('guide', 'ask', 'auto')
REQUEST = '把第三句往後推0.3秒，說話人改成派蒙，然後存檔'
PROMPTS = {
    'interrupt': '幫我把第三句字幕往後推 300 毫秒。',
    'stop': '幫我把第三句字幕往後推 300 毫秒。',
    'mixed': ('請用內建工具把第三句往後推 300 毫秒、把說話人小雨改名為小雪，'
              '再用本機 MCP 加一個從第 0 秒開始的章節，標題「出發」，開啟章節進度條。'),
    **dict.fromkeys(LEVELS, REQUEST),
}
FOLLOW = {'interrupt':'等等，是第四句', 'stop':'停'}


def child(label, case):
    desktop_empty()
    from twobyteasr.acceptance import bunny_eval as ev, bunny_hands_cases as extra
    from twobyteasr.app.user_overlay_runtime import OverlayRuntime
    import requests

    dst = OUT / label / case
    settings = meter.settings()
    meter.meter(label)
    meter.TAG = case
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(WORK / 'runs' / label / case / 'data')

    def forbidden(*_):
        raise RuntimeError('Scripts disabled for scenarios')

    OverlayRuntime.load_scripts = forbidden
    OverlayRuntime._run_script = forbidden
    ev._plugin_runs = forbidden
    app, window = ev._prepare(settings)
    from twobyteasr import test_isolation
    test_isolation.require_isolated_paths('hands', emit=lambda *_: None)
    from twobyteasr.app import bunny_chat as bc, bunny_permissions as permissions
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.providers import llm_config
    from PySide6.QtCore import QEventLoop, QTimer

    scoped = llm_config.read_scoped_api_key
    llm_config.read_scoped_api_key = lambda provider, base_url='': scoped(provider,base_url) if (
        provider == 'deepseek' and base_url.rstrip('/') in ('https://api.deepseek.com','https://api.deepseek.com/v1')) else ('','')
    llm_config.resolve_api_key = lambda stage: ('','')

    state = dict(case=case, level=case if case in LEVELS else 'auto', first=None, calls=[], rounds=0,
                 retries=[], approvals=[], pictures=[], passed=False, active=False)
    instrument(state)
    dispatch = []
    send = requests.adapters.HTTPAdapter.send

    def observe(adapter, request, **kw):
        if state['active']:
            dispatch.append(CLOCK())
        return send(adapter, request, **kw)

    requests.adapters.HTTPAdapter.send = observe
    chat = None
    sweeper = QTimer()

    def reject_modal():
        if app.activeModalWidget():
            state['unexpected_modal'] = True
            ev._dismiss_prompts()

    sweeper.timeout.connect(reject_modal)
    sweeper.start(100)

    def shot(name, full=False):
        path = dst / f"{len(state['pictures']):02d}-{name}.png"
        if not (window if full else chat).grab().save(str(path)):
            raise RuntimeError('Screenshot failed')
        state['pictures'].append(path.name)

    def reveal():
        if chat.typer.running:
            chat.typer.finish()
        chat.reveal_all()

    def steps():
        nonlocal chat
        yield 1600
        ev._reset(window)
        yield 350
        permissions.save(dict(permissions.DEFAULTS, level=state['level'], see_screen=False,
                              allow_paid=False, files_anywhere=False))
        extra.setup(window)
        yield 2400
        chat = bc.open_bunny_chat(window)
        chat.set_mode('thread', persist=False)
        chat._sync_chat_context()
        chat.new_conversation()
        reveal()
        yield 600
        page = window.built_page('studio')
        before = page.project.to_dict()
        initial = extra._project_state(page.project)
        index = len(chat.transcript)
        chat.action_log.clear()
        chat.input.setText(PROMPTS[case])
        yield 100
        shot('typed')
        state.update(active=True, start=CLOCK())
        chat.send_button.click()
        last_step = None
        idle = None
        interrupted = None
        while CLOCK()-state['start'] < 180:
            yield 20
            if case in FOLLOW and interrupted is None:
                if not dispatch or CLOCK()-dispatch[0] < .30:
                    if CLOCK()-state['start'] > 25:
                        break
                    continue
                chat.input.setText(FOLLOW[case])
                shot('typing-interruption')
                interrupted = CLOCK()
                state.update(busy_at_input=chat.busy, send_enabled=chat.send_button.isEnabled(),
                             input_delay_s=interrupted-dispatch[0])
                chat.send_button.click()
                state['input_consumed'] = not chat.input.text()
                state['busy_after_input'] = chat.busy
                shot('interrupted')
            if chat.steps_label.isVisible() and chat.steps_label.text() != last_step:
                last_step = chat.steps_label.text()
                if len(state['pictures']) < 15:
                    shot('steps')
            if chat.busy:
                idle = None
                continue
            reveal()
            if chat._pending or chat.typer.running:
                continue
            if chat._pending_edits and chat.do_button.isVisible():
                yield 240
                shot('confirmation')
                if case not in ('auto', 'ask') or len(state['approvals']) >= 3:
                    state['unapproved'] = True
                    break
                pending = [a.get('name') if n == 'local_mcp' else n for n,a in chat._pending_edits]
                if not set(pending) <= {'save_project','shift_timing','edit_cue','get_status','project_info',
                                         'get_cues','get_speakers','read_cues','select_cue'}:
                    state['unapproved'] = True
                    break
                state['approvals'].append(pending)
                chat.do_button.click()
                idle = None
                yield 200
                continue
            if idle is None:
                idle = CLOCK()
                if case == 'stop' and interrupted is not None:
                    state['stop_seconds'] = idle-interrupted
            if CLOCK()-idle > (2 if case == 'stop' else 1):
                state['done'] = True
                break
        state.update(active=False, elapsed=CLOCK()-state.pop('start'), requests_started=len(dispatch))
        if chat.busy:
            chat._cancel_reply()
        yield 300
        reveal()
        shot('answer')
        shot('studio', True)
        actual = extra._project_state(page.project)
        changed = {k:actual.get(k) for k in initial.keys() | actual.keys() if initial.get(k) != actual.get(k)}
        saved = window._hands_path.read_bytes() != window._hands_file
        state.update(changed=changed, saved=saved, undo_count=len(chat._last_undo))
        expected = {}
        if case == 'interrupt':
            expected = {'4.time': (10800,12300)}
        elif case == 'mixed':
            expected = {'3.time': (5800,7800), 'S01.name':'小雪', 'chapters':(True,((0,'出發'),))}
        elif case in ('ask','auto'):
            speaker = actual['3.speaker']
            expected = {'3.time':(5800,7800), '3.speaker':speaker, speaker+'.name':'派蒙'}
            state['disk_match'] = saved and extra._project_state(load_project(window._hands_path)) == actual
        state['expected'] = expected
        ok = (changed == expected and bool(state.get('done')) and not state.get('unexpected_modal')
              and saved == (case in ('ask','auto')) and not state.get('unapproved'))
        if case in FOLLOW:
            ok = ok and state.get('busy_at_input') and state.get('input_consumed') and bool(dispatch)
        if case == 'stop':
            ok = ok and not state.get('busy_after_input') and len(dispatch) == 1 and before == page.project.to_dict()
        if case == 'guide':
            ok = ok and not chat._pending_edits and not chat._last_undo and before == page.project.to_dict()
        if case == 'mixed':
            called = {name for group in state['calls'] for name in group}
            ok = ok and {'shift_timing','rename_speaker','apply_chapters'} <= called
        if case in ('ask','auto'):
            ok = ok and state['disk_match'] and any('save_project' in group for group in state['approvals'])
        if case in ('mixed','ask','auto'):
            state['undo_visible'] = chat.undo_button.isVisible()
            if chat.undo_button.isVisible():
                chat.undo_button.click()
                yield 600
                reveal()
                shot('undo')
                shot('studio-undo',True)
                restored = page.project.to_dict()
                state['exact_undo'] = before == restored
                a,b=before['studio_state'],restored['studio_state']
                state['state_diff'] = {k:[str(a.get(k))[:120],str(b.get(k))[:120]]
                                       for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}
                state['undo_diff'] = sorted(k for k in before.keys() | restored.keys() if before.get(k) != restored.get(k))
            ok = ok and state.get('exact_undo',False)
        state.update(passed=bool(ok), dialogue=[(role,text) for role,text in chat.transcript[index:]
                                              if role in ('user','bunny')])

    loop = QEventLoop()
    generator = steps()

    def advance():
        try:
            QTimer.singleShot(next(generator),advance)
            return
        except StopIteration:
            pass
        except Exception as exc:
            state.update(error=type(exc).__name__,passed=False)
            import traceback
            state['locations'] = [(os.path.basename(frame.filename),frame.lineno) for frame in traceback.extract_tb(exc.__traceback__)]
        finally:
            if not state.get('active'):
                sys.stdout.flush()
        state.pop('start', None)
        (dst/'result.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),'utf8')
        print(case,state['passed'],flush=True)
        sweeper.timeout.disconnect(reject_modal)
        sweeper.timeout.connect(ev._dismiss_prompts)
        try:
            ev._reset(window)
            if chat:
                chat.close_chat()
            page = window.built_page('studio')
            if page:
                page.close_page()
        finally:
            QTimer.singleShot(800,loop.quit)

    QTimer.singleShot(1,advance)
    loop.exec()
    window.hide()
    app.processEvents()
    return int('error' in state)


if __name__ == '__main__':
    from isolated_windows_desktop import run_on_desktop
    label, case = sys.argv[1:3]
    if not label.isalnum() or case not in PROMPTS:
        raise ValueError('use a fresh alphanumeric label and a supported case')
    if sys.argv[3:] == ['child']:
        raise SystemExit(child(label,case))
    folder = WORK/'runs'/label/case
    if folder.exists():
        raise FileExistsError('use a fresh label')
    (OUT/label/case).mkdir(parents=True,exist_ok=False)
    print('Estimate three rounds of 40k input and 2k output, USD 0.0432. Shared total',meter.total(),flush=True)
    status = run_on_desktop([sys.executable,'-X','utf8','-u',__file__,label,case,'child'],cwd=ROOT,
                            env=dict(os.environ,QT_QPA_PLATFORM='windows'),output=folder,timeout=270)
    print('Process',status,'shared total',meter.total())
    raise SystemExit(status)
