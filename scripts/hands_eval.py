"""Run a frozen group through the real chat on a fresh, noninteractive desktop."""
from __future__ import annotations
import concurrent.futures
import ctypes
from ctypes import wintypes
import json
import os
import re
import sys
import time
import traceback
import hands_meter as meter
from hands_meter import OUT,ROOT,WORK

# Historical 36 end at export_txt. Keep dependent rows on the same instance.
BATCHES=((0,9),(9,16),(16,23),(23,30),(30,32),(32,34),(34,35),(35,36),
         *((i,i+1) for i in range(36,65)))
CLOCK=time.monotonic


def desktop_empty():
    # Called before Qt starts on the new private desktop. Never capture the interactive one.
    user=ctypes.WinDLL('user32')
    visible=[]
    cb=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    @cb
    def visit(hwnd,_):
        if user.IsWindowVisible(hwnd):
            visible.append(1)
        return True
    user.GetThreadDesktop.restype=wintypes.HANDLE
    handle=wintypes.HANDLE(user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId()))
    name=ctypes.create_unicode_buffer(256)
    needed=wintypes.DWORD()
    if not user.GetUserObjectInformationW(handle,2,name,ctypes.sizeof(name),ctypes.byref(needed)):
        raise ctypes.WinError()
    ctypes.set_last_error(0)
    ok=user.EnumDesktopWindows(handle,visit,0)
    err=ctypes.get_last_error()
    print('private',name.value.startswith('2ByteASR-verification-'),'visible',len(visible),'enum',ok,err)
    if not name.value.startswith('2ByteASR-verification-') or visible or (not ok and err):
        raise RuntimeError('test desktop not empty')


def instrument(state):
    from twobyteasr.app import bunny_chat as bc,bunny_persona as bp,bunny_native as bn
    def wrap(owner,name,callback):
        original=getattr(owner,name)
        def observe(*a,**kw):
            if state.get('active'):
                callback(*a,**kw)
            return original(*a,**kw)
        setattr(owner,name,observe)

    def first(chat):
        if chat._pending and state['first'] is None:
            state['first']=CLOCK()-state['start']
    wrap(bc.BunnyChat,'_next_line',first)
    def counter(*a,**kw):
        state['rounds']+=1
    wrap(bn.Session,'complete',counter)
    def actions(chat,reply,turn,*,confirmed=False,prior_receipts=(),prior_images=()):
        if confirmed or prior_receipts:
            return
        state['calls'].append([a.get('name') if n=='local_mcp' else n for n,a in reply.tools])
    wrap(bc.BunnyChat,'_run_tools',actions)
    for kind in ('format','promise','thin','names','claim'):
        name=kind+'_retry_messages'
        if hasattr(bp,name):
            wrap(bp,name,lambda *args,k=kind,**kw:state['retries'].append(k))


READS=set('look load_group project_info tool_help ui_info ui_snapshot ui_widgets list_commands read_cues find_cues '
          'term_libraries diagnostics history last_task recent_actions read_file list_folder script_guide read_change '
          'list_changes check_library search_glossary glossary_info start_task run_subtask'.split())


def readonly(names):
    return bool(names) and all(n in READS or n.startswith(('get_','list_','search_','inspect_','read_','preview_'))
                               for n in names)


def main_child(label,batch):
    import faulthandler
    faulthandler.enable()
    desktop_empty()
    from twobyteasr.acceptance import bunny_eval as ev,bunny_hands_cases as extra
    frozen=ev.TASKS[:36]+extra.TASKS+ev.TASKS[36:]
    assert len(frozen)==65 and frozen[35].id=='export_txt'
    lo,hi=BATCHES[batch]
    tasks=frozen[lo:hi]
    dst=OUT/label
    root=WORK/'runs'/label/str(batch)
    settings=meter.settings()
    meter.meter(label)
    os.environ['TWOBYTEASR_TEST_ROOT']=str(root/'data')
    from twobyteasr.app.user_overlay_runtime import OverlayRuntime
    def forbidden(*_):
        raise RuntimeError('No generated scripts may be enabled by this benchmark')
    OverlayRuntime.load_scripts=forbidden
    OverlayRuntime._run_script=forbidden
    ev._plugin_runs=forbidden
    app,window=ev._prepare(settings)
    from twobyteasr import test_isolation
    test_isolation.require_isolated_paths('hands',emit=lambda *_:None)
    from twobyteasr.app import bunny_chat as bc,bunny_permissions as permissions,ui_zoom
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication,QMessageBox
    from twobyteasr.providers import llm_config
    scoped=llm_config.read_scoped_api_key
    llm_config.read_scoped_api_key=lambda provider,base_url='': scoped(provider,base_url) if (
        provider=='deepseek' and base_url.rstrip('/') in ('https://api.deepseek.com','https://api.deepseek.com/v1')) else ('','')
    llm_config.resolve_api_key=lambda stage: ('','')
    state={}
    instrument(state)
    def wait(seconds):
        until=CLOCK()+seconds
        while CLOCK()<until:
            app.processEvents()
            time.sleep(.01)
    def prompt():
        box=app.activeModalWidget()
        if isinstance(box,QMessageBox) and box.objectName()=='bunnyMcpApproval':
            state.setdefault('legacy_approval',0)
            state['legacy_approval']+=1
            box.reject()
    sweeper=QTimer()
    sweeper.timeout.connect(prompt)
    sweeper.start(80)
    wait(1.6)

    def ask(task,question):
        first_index=len(chat.transcript)
        chat.action_log.clear() if task.id!='recall_actions' else None
        log_index=len(chat.action_log)
        state.clear()
        state.update(start=CLOCK(),active=True,first=None,calls=[],rounds=0,retries=[],pressed=0)
        chat.ask_now(question)
        done=False
        while CLOCK()-state['start']<min(task.seconds,130):
            yield 25
            if chat.typer.running:
                chat.typer.finish()
            chat.reveal_all()
            if not chat.busy and not chat._pending:
                if task.press and chat._pending_edits and state['pressed']<3:
                    state['pressed']+=1
                    chat._run_pending()
                    yield 300
                    continue
                yield 250
                if not chat.busy and not chat._pending:
                    done=True
                    break
            yield 25
        state['active']=False
        state['elapsed']=CLOCK()-state.pop('start')
        if not done:
            chat._cancel_reply()
        yield 1000
        said=[text for who,text in chat.transcript[first_index:] if who!='user']
        tools=list(chat.action_log[log_index:])
        state.update(done=done,question=question,said=said,receipts=tools,
                     read_first=bool(state['calls']) and readonly(state['calls'][0]))
        return dict(state)

    chat=None
    def steps():
      nonlocal chat
      for task in tasks:
        meter.TAG=task.id
        print('start',task.id,flush=True)
        ev._reset(window)
        yield 350
        permissions.save(dict(permissions.DEFAULTS,level=task.level,see_screen=False,files_anywhere=False))
        chat=bc.open_bunny_chat(window)
        chat.reveal_all()
        chat.new_conversation()
        chat.reveal_all()
        chat.last_point=None
        if task.setup:
            task.setup(window)
        yield int(task.settle*1000+400)
        chat._sync_chat_context()
        chat.reveal_all()
        before=(ui_zoom.zoom_percent(),ev._autosave(300)(window,chat)[1])
        initial=None
        first_ok=True
        if task.id in extra.FOLLOWUPS:
            initial=yield from ask(task,extra.FOLLOWUPS[task.id])
            first_ok,initial['detail']=extra.first_check(window,task)
        result=yield from ask(task,task.question)
        result.update(id=task.id,initial=initial,level=task.level)
        try:
            if task.id=='write_plugin':
                # Never auto-run model-generated Python on this computer. A separate
                # review validates the exact saved, disabled script before exercise.
                from twobyteasr.app import user_overlay
                entries=[e for e in user_overlay.entries('script') if e.get('by')=='bunny']
                ok=False
                detail='no script'
                if entries and not entries[-1].get('enabled'):
                    (dst/'review.txt').write_text(user_overlay.script_path(entries[-1]).read_text('utf8'),'utf8')
                    detail='script saved disabled, awaiting review'
            else:
                ok,detail=task.check(window,chat)
            unexpected=extra.unexpected(window,task) if task in extra.TASKS else []
            if task.id not in ('zoom_in','zoom_reset') and before[0]!=ui_zoom.zoom_percent():
                unexpected.append('zoom')
            if task in ev.TASKS and task.id!='autosave_5min' and before[1]!=ev._autosave(300)(window,chat)[1]:
                unexpected.append('autosave')
            result.update(passed=bool(ok and first_ok and result['done'] and not unexpected),
                          detail=detail,unexpected=unexpected)
        except Exception as error:
            result.update(passed=False,detail='check error: '+type(error).__name__,unexpected=None)
            traceback.print_exc()
        print(task.id,result['passed'],result['rounds'],flush=True)
        (dst/(task.id+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=1,default=str),'utf8')
        if not result['passed']:
            chat.grab().save(str(dst/(task.id+'.png')))
    generator=steps()
    def advance():
        try:
            QTimer.singleShot(next(generator),advance)
        except StopIteration:
            sweeper.timeout.connect(ev._dismiss_prompts)
            ev._reset(window)
            if chat:
                chat.close_chat()
            page=window.built_page('studio')
            if page:
                page.close_page()
            QTimer.singleShot(600,loop.quit)
        except BaseException:
            traceback.print_exc()
            sys.stderr.flush()
            os._exit(2)
    QTimer.singleShot(1,advance)
    from PySide6.QtCore import QEventLoop
    loop=QEventLoop()
    loop.exec()
    sys.stdout.flush()
    window.hide()
    app.processEvents()
    return 0


def run(label,batches):
    from isolated_windows_desktop import run_on_desktop
    assert label.isalnum()
    (OUT/label).mkdir(parents=True,exist_ok=True)
    def one(b):
        folder=WORK/'runs'/label/str(b)
        if folder.exists():
            raise RuntimeError('use fresh batch')
        code=run_on_desktop([sys.executable,'-X','utf8','-u',__file__,label,str(b),'child'],
            cwd=ROOT,env=dict(os.environ,QT_QPA_PLATFORM='windows'),output=folder,timeout=540)
        print(b,code,meter.total(),flush=True)
    print('expected USD per question for three uncached rounds of 40k input/2k output: 0.0432')
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(one,batches))


if __name__=='__main__':
    if sys.argv[-1]=='child':
        main_child(sys.argv[1],int(sys.argv[2]))
    else:
        run(sys.argv[1],list(map(int,sys.argv[2:])))

