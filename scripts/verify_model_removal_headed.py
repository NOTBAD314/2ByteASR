"""Headed permanent-uninstall acceptance using owned fixtures only under tmp.

  python -X utf8 scripts/verify_model_removal_headed.py [--language zh|en|ja] [--zoom PERCENT] [--out FOLDER] [--keep]

Runs itself (``--child``) on a private Windows desktop through ``isolated_windows_desktop``: the
user's desktop, mouse and keyboard are never touched; buttons are pressed with Qt's own events.
Every model, runtime, data and settings folder is a fixture in a folder of this run's own
(``tempfile.mkdtemp``: two runs never share or delete each other's data); the only thing read from
the real ``%LOCALAPPDATA%/2ByteASR`` is the pinned ``uv.exe`` (run offline, never written).

Where that folder is made, and what becomes of it:
  without --out   under ``tmp/model-removal-headed-20261004/`` of this tree, or under a local tmp
                  folder when the tree is on a network share (uv cannot make its link folder on
                  one). Deleted when the run ends, unless --keep.
  --out FOLDER    inside FOLDER (a new ``model-removal-headed-*`` folder each run, never FOLDER
                  itself), and kept. FOLDER must not be on a network share.
The pictures and result.json are in its ``run-*`` folder; the last lines printed say where.

``--zoom`` (2026-12-10, review round 4) runs at that interface zoom: written to this run's own
settings and applied the way the app's start does (``ui_zoom.install``). At every zoom each
question and result is checked, with 「看清单」 open, for a tile title or tick that is cut short.

2026-12-10: the preamble from October (cloud Qwen presets, the API tab's navigation, Filetrans and
MAI card copy) is gone: it tested the cloud cards, not removal, and its preset check was stale.
"""
from __future__ import annotations
import ctypes
import argparse
import json
import os
from pathlib import Path
import sys
import shutil
import tempfile
import threading
import time
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def child(args) -> int:
    OUT=args.out.absolute()
    OUT.mkdir(parents=True,exist_ok=True)
    PROFILE=OUT/('run-'+str(time.time_ns()))
    PROFILE.mkdir()
    MODELS=PROFILE/'models';MODELS.mkdir()
    original_contract=json.loads((ROOT/'dependencies.lock.json').read_text('utf8'))
    ACTUAL_UV=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'2ByteASR/runtimes/tools'/('uv-'+original_contract['managed_bootstrap']['uv_version'])/'uv.exe'
    for key,value in {'TWOBYTEASR_TEST_ROOT':str(PROFILE),'TWOBYTEASR_USER_DATA_ROOT':str(PROFILE/'local'),
                      'TWOBYTEASR_MODEL_ROOT':str(MODELS),'PYTHONIOENCODING':'utf-8'}.items():os.environ[key]=value
    os.environ.pop('QT_QPA_PLATFORM',None)
    sys.path.insert(0,str(ROOT))

    from PySide6.QtCore import QSettings,QTimer,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QCheckBox,QLabel,QMainWindow,QMessageBox,QPlainTextEdit,QPushButton,QScrollArea
    from twobyteasr.local_models import model_removal
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage
    from twobyteasr.runtime_paths import MODEL_ROOT_ENV,USER_DATA_ENV,reset_runtime_paths

    os.environ[MODEL_ROOT_ENV]=str(MODELS);os.environ[USER_DATA_ENV]=str(PROFILE/'local');reset_runtime_paths()
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(PROFILE/'qsettings'))
    lock=json.loads((ROOT/'dependencies.lock.json').read_text('utf8'))
    names=['model.pt','config.json']+[f'owned-fixture-{i:04d}.bin' for i in range(64)]
    spec=dict(lock['models']['sensevoice']);spec.update(required_files=names,sha256={})
    (PROFILE/'dependencies.lock.json').write_text(json.dumps({'models':{'sensevoice':spec},'managed_bootstrap':original_contract['managed_bootstrap']}),'utf8')
    folder=MODELS/Path(spec['path']).name;folder.mkdir()
    for name in names:(folder/name).write_bytes(b'owned fixture\n'*1024)
    (PROFILE/'original.mp4').write_bytes(b'untouched source')

    app=QApplication([])
    from twobyteasr.i18n import save_language, tr, current_language
    save_language(args.language)
    from twobyteasr.design.theme_manager import apply_application_theme
    apply_application_theme(app)
    window=QMainWindow();window.setWindowTitle('2ByteASR 模型永久删除实测 · tmp 归属沙箱')
    window._run_in_progress=False;window.worker=None
    page=ModelWorkshopPage(PROFILE,{'models':{'primary_asr_backend':'moss','firered_asr_backend':'off','qwen_asr_backend':'off','speaker_source':'single'}},window)
    window.setCentralWidget(page);window.resize(1640,900)   # 2026-12-10: below 1520 the details move behind 「模型详情」
    if args.zoom!=100:
        from twobyteasr.app import ui_zoom
        ui_zoom.set_zoom_percent(args.zoom)          # this run's own settings (QSettings path above)
        window._ui_zoom=ui_zoom.install(app,window)  # as the app's start does
    window.show()
    report={'profile':str(PROFILE),'actual_ui':True,'language':current_language(),'zoom':args.zoom,'checks':[],'screenshots':[],'results':[]}
    heartbeat=[0];ticks=QTimer();ticks.timeout.connect(lambda:heartbeat.__setitem__(0,heartbeat[0]+1));ticks.start(1)
    real_execute=model_removal.execute_removal;thread_checks=[]
    fixture_roots=[folder]
    def observed_execute(*a,**kw):
        begin=heartbeat[0];worker_thread=threading.get_ident()
        result=real_execute(*a,**kw)
        thread_checks.append({'worker_thread':worker_thread,'gui_thread':gui_thread,'ui_ticks_during_delete':heartbeat[0]-begin})
        return result
    model_removal.execute_removal=observed_execute
    gui_thread=threading.get_ident();messages=[];results=[];external_choice=['unlink']
    page.removal_finished.connect(results.append)

    def check(name,passed):
        report['checks'].append({'name':name,'passed':bool(passed)})
        if not passed:raise AssertionError(name)

    def shot(name):
        path=PROFILE/(name+'.png');window.grab().save(str(path));report['screenshots'].append(str(path))

    def pump_until(predicate,timeout=90):
        end=time.monotonic()+timeout
        while not predicate():
            if time.monotonic()>end:raise TimeoutError('headed fixture deadline')
            QTest.qWait(25)

    def cleanup_guard(modal):
        """Storage management draft A (2026-12-10): one checklist, then one summary, both candy windows."""
        tiles={b.title.text():b for b in modal.findChildren(QPushButton) if hasattr(b,'title')}
        if tr('清掉这些文件') in tiles:
            texts=' '.join(label.text() for label in modal.findChildren(type(modal.chrome.title)))
            check('cleanup checklist says the deletion is permanent',tr('这些文件会直接删掉，不进回收站，删了就找不回来。') in texts)
            target=tiles[tr('清掉这些文件')]
        else:
            target=tiles.get(tr('知道了'))
        if target is None or not target.isEnabled():return
        messages.append(target.title.text())
        modal.grab().save(str(PROFILE/('cleanup-'+str(len(messages))+'.png')))
        QTest.mouseClick(target,Qt.LeftButton)

    def cut(widget):
        """Shows less than its words: too narrow or too low, or wrapped into more lines than it holds."""
        if getattr(widget,'wordWrap',lambda:False)():
            return widget.heightForWidth(widget.width())>widget.height() or widget.minimumSizeHint().width()>widget.width()
        return widget.width()<widget.sizeHint().width() or widget.height()<widget.sizeHint().height()

    def removal_guard(modal):
        """The uninstall questions and results are candy windows (2026-12-10): tiles, 看清单, plain words."""
        tiles={b.title.text():b for b in modal.findChildren(QPushButton) if hasattr(b,'title')}
        for button in modal.findChildren(QPushButton):
            if button.objectName()=='cleanupListButton' and button.text()==tr('看清单'):QTest.mouseClick(button,Qt.LeftButton)
        # Review round 4: at a zoom other than 100 % the tiles lost the end of their titles once 「看清单」 was open.
        short=[w.text() for w in [*(b.title for b in tiles.values()),*modal.findChildren(QCheckBox)] if w.isVisible() and cut(w)]
        frame=modal.chrome.root
        inside=frame.x()>=0 and frame.x()+frame.width()<=modal.width() and modal.width()<=modal.screen().availableGeometry().width()
        report.setdefault('windows',[]).append({'tiles':{text:[b.title.width(),b.title.sizeHint().width()] for text,b in tiles.items()},
            'frame':frame.width(),'window':modal.width(),'cut':short})
        check('every tile title and the tick shows in full, in a window that fits the screen',not short and inside)
        listing=' '.join(edit.toPlainText() for edit in modal.findChildren(QPlainTextEdit))
        text=' '.join(label.text() for label in modal.findChildren(QLabel))+' '+listing
        messages.append(text);index=str(len(messages))
        if tr('取消') in tiles:
            check('confirmation contains actual isolated path',any(str(p) in listing for p in fixture_roots))
            check('deleting is never the default answer',tiles[tr('取消')].isDefault())
            if tr('删除这些文件…') in tiles:
                check('external association offers unlinking, deleting only as its own choice',
                      tr('解除关联') in tiles and tiles[tr('删除这些文件…')].property('tone')=='drop')
                modal.grab().save(str(PROFILE/('external-confirmation-'+index+'.png')))
                target=tiles[tr('删除这些文件…')] if external_choice[0]=='delete' else tiles[tr('解除关联')]
            elif tr('删除这些文件') in tiles:
                check('external permanent delete requires second explicit confirmation',tiles[tr('删除这些文件')].property('tone')=='drop')
                target=tiles[tr('删除这些文件')]
            elif tr('解除关联') in tiles:
                target=tiles[tr('解除关联')]
            else:
                check('managed permanent delete explicit wording',tr('卸载') in tiles and tiles[tr('卸载')].property('tone')=='drop'
                      and (args.language!='zh' or ('共用的运行环境' in text and '回收站' in text)))
                target=tiles[tr('卸载')]
            modal.grab().save(str(PROFILE/('confirmation-'+index+'.png')))
        else:
            check('completion provides a normal acknowledgement',tr('知道了') in tiles)
            modal.grab().save(str(PROFILE/('completion-'+index+'.png')))
            target=tiles[tr('知道了')]
        QTest.mouseClick(target,Qt.LeftButton)

    def modal_guard():
        modal=QApplication.activeModalWidget()
        if modal is not None and modal.objectName()=='storageCleanupPrompt':cleanup_guard(modal);return
        if modal is not None and modal.objectName()=='removalPrompt':removal_guard(modal);return
        if not isinstance(modal,QMessageBox):return
        text=modal.text();messages.append(text)
        if modal.standardButtons() & QMessageBox.Yes:
            title=modal.windowTitle()
            check('confirmation contains actual isolated path',any(str(p) in text for p in fixture_roots))
            if title==tr('解除外部模型关联'):
                check('external association defaults to detach and zero release',modal.button(QMessageBox.Yes).text()==tr('仅解除关联') and '0 B' in text)
                if external_choice[0]=='delete':
                    destructive=next(b for b in modal.buttons() if b.text()==tr('永久删除外部模型文件…'))
                    modal.grab().save(str(PROFILE/('external-confirmation-'+str(len(messages))+'.png')))
                    QTest.mouseClick(destructive,Qt.LeftButton);return
            elif title==tr('永久删除外部模型文件'):
                check('external permanent delete requires second explicit confirmation',modal.button(QMessageBox.Yes).text()==tr('永久删除外部模型文件'))
            elif title==tr('永久删除模型文件'):
                check('managed permanent delete explicit wording',modal.button(QMessageBox.Yes).text()==tr('永久删除模型文件') and '共享运行环境' in text)
            modal.grab().save(str(PROFILE/('confirmation-'+str(len(messages))+'.png')))
            QTest.mouseClick(modal.button(QMessageBox.Yes),Qt.LeftButton)
        else:
            check('completion provides a normal acknowledgement',modal.button(QMessageBox.Ok) is not None)
            modal.grab().save(str(PROFILE/('completion-'+str(len(messages))+'.png')))
            modal.accept()
    def guarded():
        # A check failed inside a question: close it (nothing chosen), so the run ends with that
        # failure instead of waiting on the open window until it is killed.
        try:modal_guard()
        except AssertionError:
            modal=QApplication.activeModalWidget()
            if modal is not None:modal.reject()
    guard=QTimer();guard.timeout.connect(guarded);guard.start(40)

    def click_delete():
        page._view_model('sensevoice');QApplication.processEvents()
        check('real uninstall control enabled',page.detail_uninstall.isEnabled())
        # A normal user scrolls the detail pane to its management actions, notably
        # after a partial failure introduces extra (bounded) diagnostic text.
        scroller=page.detail_uninstall.parentWidget()
        while scroller is not None and not isinstance(scroller,QScrollArea):scroller=scroller.parentWidget()
        if scroller is not None:scroller.ensureWidgetVisible(page.detail_uninstall,0,12)
        QTest.qWait(50)
        point=page.detail_uninstall.mapTo(window,page.detail_uninstall.rect().center())
        check('real uninstall control visible within window',window.rect().contains(point) and page.detail_uninstall.isVisible())
        before=len(results)
        QTest.mouseClick(page.detail_uninstall,Qt.LeftButton)
        pump_until(lambda:len(results)>before and not page._removing)
        QApplication.processEvents();QTest.qWait(100)
        result=results[-1][1];check('production deletion result delivered',result is not None)
        report['results'].append({'removed':len(result.removed),'failures':result.failures,
                                 'logical_bytes':result.logical_bytes,'exclusive_bytes':result.exclusive_bytes,
                                 'disk_free_delta':result.disk_free_delta,'retained':result.retained})
        report['results'][-1]['detached']=result.detached
        return result

    handle=None
    try:
        QTest.qWait(700)
        button=next(b for b in page.tab_group.buttons() if b.property('role')=='review')
        QTest.mouseClick(button,Qt.LeftButton);page._view_model('sensevoice');QTest.qWait(150);shot('before')
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateFileW.argtypes=[ctypes.c_wchar_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p]
        kernel.CreateFileW.restype=ctypes.c_void_p;kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=kernel.CreateFileW(str(folder/'model.pt'),0x80000000,1,None,3,0,None)
        check('real Windows fixture file held without delete sharing',handle!=ctypes.c_void_p(-1).value)
        first=click_delete()
        check('partial failure keeps occupied file and reports it',len(first.failures)==1 and (folder/'model.pt').exists())
        check('remaining partial model can still be uninstalled',page.detail_uninstall.isEnabled())
        shot('partial-failure')
        kernel.CloseHandle(handle);handle=None
        second=click_delete();check('retry permanently removes final occupied file',second.completed and not folder.exists())
        check('source and cloud accounts not part of deletion', (PROFILE/'original.mp4').read_bytes()==b'untouched source')
        check('no trash or hidden backup created',not (PROFILE/'.bin').exists() and not (PROFILE/'model_trash').exists())
        check('backend runs outside GUI thread',all(x['worker_thread']!=gui_thread for x in thread_checks))
        check('GUI events continue during actual permanent deletion',thread_checks[0]['ui_ticks_during_delete']>0)
        check('model registry refreshes actual missing state','sensevoice' not in page._installed)
        shot('permanent-complete')
        from twobyteasr.local_models.model_storage import ModelStorageDialog
        trash=PROFILE/'.bin'/folder.name;trash.mkdir(parents=True)
        fixture_roots.append(trash)
        for name in ('model.pt','config.json'):(trash/name).write_bytes(b'owned historical model fixture')
        (trash/'unknown.bin').write_bytes(b'unknown file kept')
        unknown=PROFILE/'.bin'/'unrelated';unknown.mkdir();(unknown/'weights.bin').write_bytes(b'not managed')
        storage=ModelStorageDialog(PROFILE,[c.model for c in page._cards.values()],lambda:set(),lambda *a:None,lambda *a:None,parent=window)
        storage.show();QTest.qWait(250)
        def clean_up(done):
            storage.refresh()
            pump_until(lambda:storage._scanner is None and storage._leftovers is not None)
            if not storage.cleanup_button.isEnabled():   # say what the window found, for whoever reads the failure
                report['cleanup_button']={'text':storage.cleanup_button.text(),'tooltip':storage.cleanup_button.toolTip(),
                    'found':{kind:[item.offered,str(item.error)] for kind,item in (storage._leftovers or {}).items()}}
            check('the one cleanup control offers the leftovers',storage.cleanup_button.isEnabled())
            QTest.mouseClick(storage.cleanup_button,Qt.LeftButton)   # the guard answers the checklist and the summary
            pump_until(lambda:storage._action_worker is None and done())
        clean_up(lambda:not (trash/'model.pt').exists())
        QTest.qWait(100)
        check('historical registered files permanently removed',not (trash/'model.pt').exists() and not (trash/'config.json').exists())
        check('historical unknown files and unrelated bin directory preserved',(trash/'unknown.bin').read_bytes()==b'unknown file kept' and (unknown/'weights.bin').read_bytes()==b'not managed')
        storage.grab().save(str(PROFILE/'historical-cleanup-complete.png'))
        from twobyteasr.local_models.model_download_cache import write_transaction
        # The workshop page clears finished downloads' leftovers by itself, one minute after it shows
        # and every minute after. This step comes about 58 seconds in: in 3 runs of 9 (2026-12-10)
        # the leftover made below was gone before the storage window looked, and its button said
        # there was nothing to clean. The button under test is the storage window's, so the page's
        # own round is stopped first (and one already under way is let finish).
        page._temp_cleanup_timer.stop()
        pump_until(lambda:not page._temp_cleanup_running)
        stage=MODELS/'.downloads/sensevoice/hf_official/fixture';stage.mkdir(parents=True)
        (stage/'model.pt.part.owned.000').write_bytes(b'published staging duplicate')
        (stage/'user-note.mp4').write_bytes(b'unknown asset retained')
        write_transaction(stage,model_key='sensevoice',destination=folder,files=['model.pt'],state='published')
        fixture_roots.append(stage)
        clean_up(lambda:not (stage/'model.pt.part.owned.000').exists())
        check('normal residual control removes receipted duplicate only',(stage/'user-note.mp4').read_bytes()==b'unknown asset retained')
        storage.grab().save(str(PROFILE/'download-residual-complete.png'))

        # Normal unused-runtime control with actual offline uv health checks. The
        # tool's location alone is substituted to avoid duplicating its large EXE.
        from twobyteasr.system import runtime_download_cache
        from twobyteasr.local_models import model_runtime_cleanup
        from twobyteasr.runtime_paths import user_data_root
        managed=user_data_root()/'runtimes';managed.mkdir(parents=True,exist_ok=True)
        current=managed/'main/0123456789abcdef';old=managed/'main/fedcba9876543210'
        check('local pinned uv available without acquisition',ACTUAL_UV.is_file())
        runtime_calls=[]
        def offline_uv(argv,cancel):
            runtime_calls.append([str(x) for x in argv])
            completed=subprocess.run([str(ACTUAL_UV),*map(str,argv[1:])],stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf8',errors='replace',timeout=45,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if completed.returncode:raise RuntimeError(completed.stdout)
            return completed.stdout.strip()
        runtime_download_cache._run=offline_uv
        for environment in (current,old):
            offline_uv([ACTUAL_UV,'--no-config','--offline','--cache-dir',managed/'download-cache','venv',
                        '--python',sys._base_executable,'--no-python-downloads',environment],lambda:False)
            (environment/'managed-runtime.json').write_text(json.dumps({'role':'main','models':['fixture']}),'utf8')
            model_runtime_cleanup.write_runtime_inventory(environment)
        (managed/'registry.json').write_text(json.dumps({'runtimes':{'main':{'python_executable':str(current/'Scripts/python.exe')}}}),'utf8')
        uvstub=managed/'tools'/('uv-'+original_contract['managed_bootstrap']['uv_version'])/'uv.exe'
        uvstub.parent.mkdir(parents=True);uvstub.write_bytes(b'only executable location substituted')
        fixture_roots.extend([current,old])
        clean_up(lambda:not old.exists())
        check('normal runtime control removes unused inventoried environment after offline health',not old.exists() and (current/'Scripts/python.exe').exists())
        check('runtime cleanup never removes model weights or original user output',(PROFILE/'original.mp4').exists())
        report['runtime_commands']=runtime_calls
        storage.grab().save(str(PROFILE/'unused-runtime-complete.png'))
        storage.close();app.processEvents()

        # Reconfigure only this owned fixture to simulate a manually linked model.
        external_parent=PROFILE/'user-associated';external_parent.mkdir()
        external=external_parent/folder.name;external.mkdir()
        for name in names:(external/name).write_bytes(b'external fixture')
        fixture_roots.append(external)
        os.environ[MODEL_ROOT_ENV]=str(external_parent);reset_runtime_paths();page.refresh()
        detached=click_delete()
        check('normal external default action leaves every file intact',detached.detached==[str(external)] and all((external/name).exists() for name in names))
        check('detached external model remains unavailable after registry refresh','sensevoice' not in page._installed)
        shot('external-detached')
        from twobyteasr.local_models.model_associations import restore_model_association
        restore_model_association(external);page.refresh();external_choice[0]='delete'
        removed=click_delete()
        check('normal external permanent action has separate confirmation and real file deletion',removed.completed and not external.exists())
        shot('external-permanent-complete')
        # A check that failed inside a window was recorded there and the window closed: it still fails the run.
        failed=[item['name'] for item in report['checks'] if not item['passed']]
        report['status']='FAIL' if failed else 'PASS'
        if failed:report['error']='failed checks: '+'; '.join(dict.fromkeys(failed))
    except Exception as exc:
        report.update(status='FAIL',error=str(exc));shot('failure')
    finally:
        if handle is not None:kernel.CloseHandle(handle)
        report['threads']=thread_checks;report['messages']=messages
        (PROFILE/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
        print(json.dumps({'status':report['status'],'result':str(PROFILE/'result.json'),'checks':len(report['checks'])},ensure_ascii=False))
        guard.stop();ticks.stop();window.close();app.processEvents()
    return 0 if report['status']=='PASS' else 1

def _on_network_share(path: Path) -> bool:
    text = str(path)
    if text.startswith('\\\\'):
        return True
    if os.name != 'nt' or len(text) < 2 or text[1] != ':':
        return False
    return ctypes.windll.kernel32.GetDriveTypeW(text[:2] + '\\') == 4      # DRIVE_REMOTE


def _local_tmp() -> Path:
    dev = Path.home() / '2ByteASR-dev' / 'tmp'
    return dev if dev.is_dir() else Path(tempfile.gettempdir())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--language', choices=('zh', 'en', 'ja'), default='zh')
    parser.add_argument('--zoom', type=int, default=100, choices=(80, 90, 100, 110, 120, 135, 150, 175, 200),
                        help='interface zoom, percent (this run\'s own settings only)')
    parser.add_argument('--out', type=Path, help='make this run\'s folder inside FOLDER and keep it')
    parser.add_argument('--timeout', type=int, default=420, help='whole run, seconds')
    parser.add_argument('--keep', action='store_true', help='keep this run\'s folder (with --out it always is)')
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        return child(args)
    if os.name != 'nt':
        raise SystemExit('the private desktop needs Windows')
    local = args.out is None and _on_network_share(ROOT)
    base = (_local_tmp() if local else (args.out or ROOT / 'tmp' / 'model-removal-headed-20261004')).absolute()
    base.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix='model-removal-headed-', dir=base))   # this run's own: never shared
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(('2BYTEASR_', 'TWOBYTEASR_'))}
    env.update(QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1', TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--out', str(out),
               '--language', args.language, '--zoom', str(args.zoom)]
    try:
        code = run_on_desktop(command, cwd=ROOT, env=env, output=out / 'process', timeout=max(60, args.timeout))
    except TimeoutError as stop:
        code, timed_out = None, str(stop)
    else:
        timed_out = ''
    results = sorted(out.glob('run-*/result.json'), key=lambda path: path.stat().st_mtime)
    report = json.loads(results[-1].read_text('utf8')) if results else {'status': 'FAIL', 'checks': [],
                                                                          'error': f'no result (exit code {code})'}
    if not results:
        log = out / 'process' / 'stderr.log'
        print(log.read_text('utf-8', 'replace')[-3000:] if log.is_file() else 'no child log')
    for item in report.get('checks', []):
        print(('PASS ' if item['passed'] else 'FAIL ') + item['name'])
    if report.get('status') != 'PASS':
        print('FAIL ' + str(report.get('error') or timed_out or 'no status'))
    if report.get('cleanup_button'):
        print('     cleanup button: ' + json.dumps(report['cleanup_button'], ensure_ascii=False))
    for path in report.get('screenshots', []):
        print('     picture: ' + path)
    print(f'exit code {code}; data under {out}')
    if args.out is None and not args.keep:            # the folder this run made, nothing else
        shutil.rmtree(out, ignore_errors=True)
        print(f'removed {out}')
    passed = (code == 0 and not timed_out and report.get('status') == 'PASS' and bool(report.get('checks'))
              and all(item['passed'] for item in report['checks']))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
