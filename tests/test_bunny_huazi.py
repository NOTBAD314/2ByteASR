"""Offline UI regression, independent of paid model and renderer acceptance."""
import time
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from twobyteasr.app import bunny_chat, bunny_huazi, bunny_permissions, bunny_tools, bunny_vision
from .test_huazi_commands import project, plan


@pytest.fixture
def chat(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(bunny_chat.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bunny_chat, 'ai_readiness', lambda _: (True, '离线界面检查'))
    monkeypatch.setattr(bunny_vision, 'support', lambda _: (False, '文字模型'))
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS))
    monkeypatch.setattr(bunny_chat, 'current_page', lambda _: '字幕工作台')
    page = SimpleNamespace(project=project(), undo_stack=QUndoStack())
    window = QWidget()
    window.built_page = lambda name: page if name == 'studio' else None
    window.resize(1100, 720)
    window.show()
    chat = bunny_chat.open_bunny_chat(window)
    chat._question = '把重点做成花字'
    chat._asked_at = time.monotonic()
    try:
        yield chat
    finally:
        chat.close_chat()
        window.close()
        app.processEvents()


def packet():
    image = BytesIO()
    Image.new('RGB', (480,270), 'green').save(image,'PNG')
    return plan(), {2:image.getvalue(), 3:image.getvalue()}


def buttons(chat, name):
    QApplication.processEvents()
    return [b for b in chat.thread.findChildren(QPushButton)
            if b.property('huaziAction') == name and b.isVisible()]


def test_review(chat):
    page = bunny_tools._studio(chat.window_)
    before = page.project.to_dict()
    bunny_huazi.show(chat, packet(), bunny_tools.edit_context(chat.window_))
    assert len(buttons(chat,'drop')) == 2
    chat.set_mode('dialog',persist=False)
    chat.set_mode('thread',persist=False)
    buttons(chat,'drop')[0].click()
    assert len(buttons(chat,'drop')) == 1
    assert page.project.to_dict() == before
    buttons(chat,'apply')[0].click()
    assert page.undo_stack.index() == 1
    chat.reveal_all()
    assert chat.undo_button.isVisible()
    chat.undo_button.click()
    assert page.project.to_dict() == before
    buttons(chat,'apply')[0].click()
    assert page.undo_stack.index() == 1
    from twobyteasr.timeline.ai_review_commands import writes
    done = writes(page.project)
    assert done                                             # what she did, so that a note about it counts as answered
    chat._question = '把花字都拿掉'
    bunny_huazi.start(chat, 'remove')
    deadline = time.monotonic() + 3
    while chat.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    assert chat._huazi['plan']['remove'] == [3]
    assert page.project.style_recipes
    buttons(chat,'apply')[0].click()
    assert not page.project.style_recipes and writes(page.project) == done + 1


def test_stale_and_revoked(chat, monkeypatch):
    bunny_huazi.show(chat, packet(), bunny_tools.edit_context(chat.window_))
    page = bunny_tools._studio(chat.window_)
    page.project.cues[1].text = 'changed'
    buttons(chat,'apply')[0].click()
    assert not page.undo_stack.count()
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, level='guide'))
    with pytest.raises(PermissionError):
        bunny_huazi.apply_reviewed(chat, chat._huazi)


def test_cancel(chat, monkeypatch):
    def pending(progress, cancel):
        deadline = time.monotonic() + 1
        while not cancel() and time.monotonic() < deadline:
            time.sleep(.01)
        return packet()

    monkeypatch.setattr(bunny_huazi, 'prepare', lambda *_: pending)
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, level='auto', allow_paid=True))
    bunny_huazi.start(chat, 'plan')
    worker = chat._worker
    chat._cancel_reply()
    assert worker.wait(2000)
    QApplication.processEvents()
    assert not chat.busy and not getattr(chat, '_huazi', None)


def test_studio_snapshot(chat, tmp_path, monkeypatch):
    from .studio_layers import studio
    from twobyteasr.projects.studio_project import StudioCue
    cues = [StudioCue('a',0,2000,'普通'), StudioCue('b',7000,9500,'反杀了'), StudioCue('c',14000,16200,'突然起飞')]
    with studio(tmp_path, monkeypatch, cues=cues) as page:
        chat.window_.built_page = lambda name: page if name == 'studio' else None
        work = bunny_huazi.prepare(chat, page, 'plan', bunny_permissions.load())
        assert callable(work)
        bunny_huazi.show(chat, packet(), bunny_tools.edit_context(chat.window_))
        buttons(chat,'apply')[0].click()
        assert page.undo_stack.index() == 1, chat.transcript[-2:]
        chat.reveal_all()
        chat.undo_button.click()
        assert page.undo_stack.index() == 0
        buttons(chat,'apply')[0].click()
        assert page.undo_stack.index() == 1, chat.transcript[-2:]


def test_protected_name():
    source = [dict(id=1,text='帮我'), dict(id=2,text='反杀'), dict(id=3,text='反杀了')]
    assert bunny_huazi.named_ids('帮我挑反杀了的句子做花字',source) == []
    assert bunny_huazi.named_ids('给「反杀了」和第 1 句做花字',source) == [1,3]


@pytest.mark.parametrize('action', ['plan','again','revise'])
def test_paid(chat, monkeypatch, action):
    calls = []

    def approved(*args):
        calls.append(action)
        return lambda *_: packet()

    monkeypatch.setattr(bunny_huazi, 'prepare', approved)
    if action != 'plan':
        bunny_huazi.show(chat, packet(), bunny_tools.edit_context(chat.window_))
    bunny_huazi.start(chat, action)
    assert not calls and not chat.busy
    buttons(chat, 'decline')[0].click()
    assert not calls
    bunny_huazi.start(chat, action)
    assert not calls
    buttons(chat, 'confirm')[0].click()
    assert calls == [action]
    deadline = time.monotonic()+3
    while chat.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    assert not chat.busy and buttons(chat, 'apply')


def test_changed_before_paid(chat, monkeypatch):
    monkeypatch.setattr(bunny_huazi, 'prepare', lambda *_: pytest.fail('stale consent'))
    bunny_huazi.start(chat, 'plan')
    bunny_tools._studio(chat.window_).project.cues[0].text = '已编辑'
    buttons(chat, 'confirm')[0].click()
    assert not chat.busy
