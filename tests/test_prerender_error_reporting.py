import json
from pathlib import Path
from types import SimpleNamespace as NS
from threading import Event
import pytest

from twobyteasr.studio import studio_prerender as render


@pytest.mark.parametrize('mode', ['manual','lookup','automatic'])
@pytest.mark.parametrize('reported', [True,False])
def test_worker_exit_does_not_hide_specific_reason_or_interrupt_background(monkeypatch, mode, reported):
    from twobyteasr.system import processes
    def launch(cmd,**kwargs):
        if reported:
            Path(cmd[-2]).write_text(json.dumps(dict(error='模拟磁盘写入失败'))+'\n',encoding='utf8')
        return NS(poll=lambda:1,returncode=1)
    monkeypatch.setattr(processes,'popen_hidden_subprocess',launch)
    messages,finished,hints,tips=[],[],[],[]
    render.supervise(dict(lookup=mode=='lookup',automatic=mode=='automatic'),Event(),Event(),None,messages.append,finished.append)
    assert finished==[False]
    assert len(messages)==1
    token=Event(); project=object()
    area=NS(page=NS(project=project,_show_studio_hint=hints.append), project=project, retire=token,
            manual=mode=='manual', lookup=mode=='lookup', error='',action=NS(setToolTip=tips.append))
    for message in messages:
        render.WorkArea._progress(area,token,message)
    if mode=='manual':
        assert len(hints)==1
        assert ('模拟磁盘写入失败' if reported else '退出码 1') in hints[0]
        assert hints[0]==area.error
    else:
        assert not hints
        if mode=='lookup':
            assert not area.error


def test_studio_status_only_changes_for_manual_render(studio, tmp_path):
    from PySide6.QtWidgets import QApplication
    studio.show()
    area=studio._render_work_area
    area.project=studio.project
    original=studio.save_state.text()
    for mode in ('automatic','lookup'):
        area._progress(area.retire,dict(error='模拟后台错误',worker_exit=True,request_mode=mode))
        assert studio.save_state.text()==original
    area._progress(area.retire,dict(error='分块写入失败',request_mode='manual'))
    QApplication.processEvents()
    assert studio.save_state.text()=='分块写入失败' and area.action.toolTip()=='分块写入失败'
    assert studio.grab().save(str(tmp_path/'manual-render-error.png'))


from .test_w2b_effects_render_and_drag import app, sample, studio  # noqa: F401 - real page fixtures
