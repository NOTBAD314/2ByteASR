"""Bunny owns no pipe, external plans or credentials. Only consented changes can reach Studio."""
import time
from concurrent.futures import Future
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QThread, Signal

from twobyteasr.app import bunny_mcp, bunny_permissions, bunny_tools
from twobyteasr.local_mcp import mcp_bridge, mcp_common, mcp_external_client
from .test_mcp_bridge import application, make_window, run_until


class Worker(QThread):
    gui_call = Signal(object)


@pytest.fixture
def case(application, tmp_path, monkeypatch):
    window, page, _ = make_window(tmp_path)
    external = mcp_bridge.McpBridge(window)
    monkeypatch.setattr(mcp_bridge, '_BRIDGE', external)
    monkeypatch.setattr(mcp_common, 'settings_root', lambda: tmp_path)
    permissions = dict(bunny_permissions.DEFAULTS, folders=[])
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(permissions))
    chat = QObject(window)
    chat.window_, chat._generation = window, 1
    chat._worker = Worker(chat)
    chat.records = []
    chat._hands_record = lambda record, receipt: chat.records.append(record)
    gui = bunny_mcp.GuiCalls(chat, chat._worker)

    def call(method, confirmed=False, **kwargs):
        chat._worker._hands_confirmed = confirmed
        future = Future()
        gui.invoke((future, method, kwargs, time.monotonic()+5))
        return future.result(timeout=1)

    yield SimpleNamespace(**locals())
    if hasattr(window, '_bunny_bridge'):
        window._bunny_bridge.stop()
        if window._bunny_bridge._stack is not None:
            page.undo_stack.indexChanged.disconnect(window._bunny_bridge._bump)
    window.close()


def test_private_access(case):
    c = case
    assert c.call('status')['project']['cues'] == 3
    bridge = c.window._bunny_bridge
    assert bridge is not c.external and not bridge.listening() and not c.external.settings['enabled']
    with pytest.raises(PermissionError):
        bridge.start()
    with pytest.raises(mcp_bridge.BridgeError):
        c.external.op_preview_text_edits(edits=[dict(cue_id='1', text='新句')])
    plan = c.call('preview_text_edits', edits=[dict(cue_id='1', text='新句')])['plan_id']
    assert plan not in c.external.plans and bunny_mcp.plan_kind(c.window, plan) == 'text'
    with pytest.raises(PermissionError):
        c.call('apply_plan', plan_id=plan)
    assert c.call('apply_plan', confirmed=True, plan_id=plan)['status'] == 'applied'
    assert c.page.project.cues[0].text == '新句' and not bridge._dialogs
    c.permissions.update(level='auto')
    plan = c.call('preview_text_edits', edits=[dict(cue_id='2', text='第二')])['plan_id']
    assert c.call('apply_plan', plan_id=plan)['status'] == 'applied'
    assert bunny_tools.undo_records(c.chat.records) == (2, '')
    assert [cue.text for cue in c.page.project.cues[:2]] == ['いい天気', '二行目']
    assert not c.external.settings['enabled'] and not c.external.settings['allow_edits']


def test_recheck_and_files(case, monkeypatch):
    c = case
    c.permissions.update(level='guide')
    with pytest.raises(PermissionError):
        c.call('apply_chapters', confirmed=True)
    with pytest.raises(PermissionError):
        bunny_mcp.dispatch(c.window, 'get_cues', {}, active=lambda:False)
    c.permissions.update(level='auto', read_subtitles=False)
    with pytest.raises(PermissionError):
        c.call('get_cues', confirmed=True)
    c.permissions.update(read_subtitles=True)
    with pytest.raises(PermissionError):
        c.call('puppet_observe_snapshot')
    with pytest.raises(PermissionError):
        c.call('save_project')
    with pytest.raises(bunny_tools.ToolError):
        c.call('export_video', confirmed=True)
    with pytest.raises(PermissionError):
        c.call('apply_cut_sheet', confirmed=True, sheet={'media':{'clip':'../foo.mp4'}})
    with pytest.raises(PermissionError):
        c.call('apply_plan', plan_id=c.window._bunny_bridge._new_plan('glossary', None, {}, '', [])['plan_id'])
    monkeypatch.setattr(mcp_external_client, 'discover', lambda: pytest.fail('unconfirmed server started'))
    c.chat._worker._hands_confirmed = False
    with pytest.raises(PermissionError):
        bunny_mcp.execute(c.chat._worker, 'external_list', {})


@pytest.mark.parametrize('revoke', ['level', 'cancel', 'none'])
def test_late_commit(case, monkeypatch, revoke):
    c = case
    c.permissions.update(level='auto')
    c.call('status')
    service = c.window._bunny_bridge._production
    service.journal_path.parent.mkdir(exist_ok=True)
    service.journal_path.write_bytes(b'protected external history')

    def apply(result, job):
        c.page.cue_controller.set_text('2', '新句')
        return dict(applied=True)

    def operation(**kwargs):
        return service.run_job('test', service.snapshot(c.page, c.page.project),
                               lambda token, progress: {}, apply)

    monkeypatch.setattr(service, 'op_set_caption_style', operation)
    job = c.call('set_caption_style')
    if revoke == 'level':
        c.permissions['level'] = 'guide'
    elif revoke == 'cancel':
        c.chat._generation += 1
    run_until(lambda: not service._workers)
    assert service.journal_path.read_bytes() == b'protected external history'
    assert not c.external.plans
    status = service.jobs[job['job_id']]['status']
    if revoke == 'none':
        assert status == 'completed' and c.page.project.cues[1].text == '新句'
        assert bunny_tools.undo_records(c.chat.records) == (1, '')
    else:
        assert status == 'failed' and not c.chat.records
    assert c.page.project.cues[1].text == '二行目'
