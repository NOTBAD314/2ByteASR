"""Studio settings recovery distinguishes malformed contents from temporary IO failure."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from twobyteasr.storage.studio_settings import update_settings


def test_transient_io_never_replaces_file(tmp_path,monkeypatch):
    path=tmp_path/'settings.json'
    original=b'{"kept":1}'
    path.write_bytes(original)
    op=Path.open
    def denied(self, mode='r', *args, **kwargs):
        if self==path and 'r' in mode:
            raise PermissionError('sharing violation')
        return op(self,mode,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(Path,'open',denied)
        assert update_settings(path,lambda d:d.clear(),required=False) is False
        with pytest.raises(PermissionError):
            update_settings(path,lambda d:d.clear())
    assert path.read_bytes()==original
    assert not list(tmp_path.glob('*.damaged-*'))


def test_second_read_gives_writer_a_chance(tmp_path,monkeypatch):
    path=tmp_path/'settings.json'
    path.write_bytes(b'{')
    sleep=time.sleep
    def repair(_):
        path.write_bytes(b'{"untouched":123}')
    monkeypatch.setattr(time,'sleep',repair)
    update_settings(path,lambda d:d.update(added=1))
    assert json.loads(path.read_bytes())=={'untouched':123,'added':1}
    assert not list(tmp_path.glob('*.damaged-*'))


def test_side_record_drops_lock_contention_without_stalling_gui(tmp_path):
    path=tmp_path/'settings.json'
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([])
    path.write_text('{"project_root":"keep"}')
    program='''
from pathlib import Path
import sys,os
p=Path(sys.argv[1])
with p.open('a+b') as f:
    f.seek(0)
    if os.name=='nt':
        import msvcrt
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
    else:
        import fcntl
        fcntl.flock(f,fcntl.LOCK_EX)
    print('ready',flush=True)
    sys.stdin.readline()
'''
    proc=subprocess.Popen([sys.executable,'-c',program,str(path)+'.lock'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        assert proc.stdout.readline().strip()=='ready'
        start=time.monotonic()
        assert update_settings(path,lambda d:d.clear(),required=False) is False
        assert time.monotonic()-start < .2
        start=time.monotonic()
        with pytest.raises(TimeoutError):
            update_settings(path,lambda d:d.clear())
        assert time.monotonic()-start < .2
    finally:
        proc.communicate('\n',timeout=5)
    assert json.loads(path.read_text())=={'project_root':'keep'}


def test_gui_shows_worker_recovery_once(tmp_path):
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtTest import QTest
    from twobyteasr.app.settings_recovery_notice import watch_settings_recovery
    from twobyteasr.app.ui import MainWindow
    app=QApplication.instance() or QApplication([])
    path=tmp_path/'settings.json'
    class Window(QWidget):
        def _show_startup_notice(self,text):
            calls.append(text)
            MainWindow._show_startup_notice(self,text)
    calls=[]
    owner=Window()
    owner.resize(640,300)
    owner.show()
    watcher=watch_settings_recovery(owner,path)
    try:
        path.write_bytes(b'bad')
        subprocess.run([sys.executable,'-c',
                        'import sys; from twobyteasr.storage.studio_settings import update_settings; update_settings(sys.argv[1],lambda d:d.update(recent=[]))',
                        str(path)],check=True,timeout=8)
        deadline=time.monotonic()+3
        while not calls and time.monotonic()<deadline:
            QTest.qWait(20)
        assert len(calls)==1 and 'damaged-' in calls[0]
        assert owner._startup_notice_toast.isVisibleTo(owner)
        assert owner.grab().save(str(tmp_path/'repair.png'))
        update_settings(path,lambda d:d.update(shortcuts={}))
        QTest.qWait(300)
        assert len(calls)==1
    finally:
        owner.close()
