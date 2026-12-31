"""Run from the isolated checkout. Only creates synthetic projects in a fresh sandbox."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from time import monotonic
import uuid

tree=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(tree))
from scripts.unified_sandbox import BASE,install as isolate
root=isolate(BASE/"runs"/uuid.uuid4().hex)
print(root,flush=True)
os.environ.update(TWOBYTE_UNIFIED_STUDIO="1",
                  TWOBYTE_DOCUMENT_EXE=os.environ.get("TWOBYTE_DOCUMENT_EXE") or str(tree/"rust-document/target/release/twobyte-document.exe"))
from PySide6.QtWidgets import QApplication,QWidget,QToolButton
from PySide6.QtTest import QTest
from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject,load_project
from twobyteasr.projects.unified_document import bind,release
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.unified_storage import save
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.projects.version_vault import Vault,restore
from twobyteasr.projects.version_service import install,snapshot,startup,_writer
from twobyteasr.projects.version_browser import show_center,Center

app=QApplication([])
page=QWidget()
page.save_button=QToolButton(page)
page.project_path=root/"雨夜訪談.2byteproj"
page.project=p=SubtitleProject(StudioMedia("interview.mp4",duration_ms=180000,width=1280,height=720),
    cues=[StudioCue("a",500,2100,"雨还在下。"),StudioCue("b",3000,5500,"明天见。")])
p.validate()
page.undo_stack=HistoryStack(page)
bind(p)
def wait(fn):
    limit=monotonic()+20
    while not fn():
        if monotonic()>limit: raise TimeoutError("UI did not settle")
        QTest.qWait(30)

def write(page,target,kind):
    f=capture_background(page,page.project,2,storage=True)
    req=SimpleNamespace(revision=f.resolve(),path=target,kind=kind,session_id=uuid.uuid4().hex)
    return save(f,req,SimpleNamespace(exclusive=True))[0]

try:
    install(page)
    write(page,page.project_path,"formal")
    snapshot(page,"第一轮校对",True,"手动").result(30)
    page.undo_stack.push(SetCueFieldsCommand(p,"a",{"text":"外面还在下雨。"},"修改字幕"))
    write(page,page.project_path,"recovery")
    _writer.submit(lambda:None).result(30)
    v=Vault()
    assert len(v.list())==3,v.list()
    startup(page)
    wait(lambda:page.findChild(Center) is not None)
    dlg=page.findChild(Center)
    assert dlg
    wait(lambda: "外面" in dlg.detail.toPlainText())
    assert dlg.isVisible()
    QTest.qWait(220)
    dlg.grab().save(str(root/"startup.png"))
    dlg.close()
    dlg=show_center(page)
    wait(lambda: "外面" in dlg.detail.toPlainText())
    dlg.diff()
    wait(lambda: "字幕文字" in dlg.detail.toPlainText())
    QTest.qWait(220)
    dlg.grab().save(str(root/"diff.png"))
    assert p.cues[0].text=="外面还在下雨。"
    dlg.close()
    dest=restore(v,v.list()[0]["id"],root/"恢复.2byteproj")
    page2=QWidget()
    restored=page2.project=load_project(dest)
    page2.undo_stack=HistoryStack(page2)
    bind(restored)
    try:
        page2.undo_stack.push(SetCueFieldsCommand(restored,"a",{"text":"再次编辑"},"再次编辑"))
        output=write(page2,root/"再次保存.2byteproj","formal")
        assert load_project(output).cues[0].text=="再次编辑"
    finally:
        release(restored)
    assert load_project(page.project_path).cues[0].text=="雨还在下。"
    print("OK",flush=True)
    if "--demo" in sys.argv:
        from PySide6.QtWidgets import QMessageBox
        def preview_copy(path):
            copy=load_project(path)
            QMessageBox.information(page,"已打开隔离副本",f"{path}\n{len(copy.cues)} 条字幕")
        page.open_project=preview_copy
        Center(page).exec()
finally:
    release(p)
    page.close()
