import os,sys,json,time,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
os.environ.update(LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),QT_QPA_PLATFORM='windows')
from PySide6.QtCore import QSettings,Qt
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,str(out/'settings'))
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from unittest.mock import patch
from twobyteasr.studio_project import load_project
from twobyteasr.studio_export_ui import StudioExportWorkspace
from twobyteasr.studio_render import RenderJob
from twobyteasr.export_validation import validate_output
app=QApplication([])
from twobyteasr.theme_manager import apply_theme
apply_theme('slate',app)
p=load_project(root/'tmp/preset-export-20260911/source/project.2byteproj')
video=root/'tmp/preset-export-20260911/native.mp4';cover=out/'cover.jpg'
receipt=validate_output(root/'tools/ffmpeg/bin/ffmpeg.exe',video,duration=57.55,fps=60,preview_path=cover)
ui=StudioExportWorkspace(p,str(root/'tmp/preset-export-20260911/native.ass'))
ui._last_job=RenderJob(p.media.path,'',str(video),completion_preview_path=str(cover),completion_metadata=receipt)
ui._started_at=time.monotonic()-32.14
ui.resize(1600,850);ui.show();ui._show_success(str(video))
ui.success_name.setText('录制-企鹅带带北极熊-2026_09_11-14_05_19-洛克S4新赛季第二天！_1_成片@3得43这.mp4')
available=app.primaryScreen().availableGeometry()
result={'dpr':ui.devicePixelRatioF(),'available':[available.width(),available.height()],'geometry':[],'checks':{}}
def pump():
 for _ in range(25):app.processEvents();time.sleep(.01)
for size in ((min(1600,available.width()-40),min(850,available.height()-70)),(min(1050,available.width()-40),min(760,available.height()-70)),(710,min(820,available.height()-70))):
 ui.resize(*size);pump();panel=ui.success_page
 ui.grab().save(str(out/f'completion-{size[0]}.png'))
 result['geometry'].append({'requested':size,'window':[ui.width(),ui.height()], 'card':[panel.card.x(),panel.card.y(),panel.card.width(),panel.card.height()], 'preview':[panel.preview.width(),panel.preview.height()], 'scroll_max':panel.scroll.verticalScrollBar().maximum(),'overflow':[w.objectName() for w in panel.findChildren(__import__('PySide6.QtWidgets',fromlist=['QPushButton']).QPushButton) if w.isVisible() and not panel.card.rect().contains(w.rect().translated(w.mapTo(panel.card,w.rect().topLeft())))]})
 panel.scroll.ensureWidgetVisible(panel.again);pump();ui.grab().save(str(out/f'completion-{size[0]}-actions.png'))
ui.resize(1600,850);pump();panel=ui.success_page
result['checks']['preview_loaded']=not panel.preview.image.isNull()
result['checks']['long_name_elided']='…' in panel.name.text()
QTest.mouseClick(panel.copy,Qt.MouseButton.LeftButton);result['checks']['copy']=app.clipboard().text()==str(video.parent)
with patch('twobyteasr.studio_export_ui.QDesktopServices.openUrl',return_value=False) as opened:
 panel.play.setFocus();QTest.keyClick(panel.play,Qt.Key.Key_Return);pump()
 result['checks']['enter']=opened.call_count==1
 result['checks']['player_failure']=panel.error.isVisible() and '播放器' in panel.error.text()
with patch('twobyteasr.processes.popen_hidden_subprocess') as reveal:
 QTest.mouseClick(panel.reveal,Qt.MouseButton.LeftButton)
 result['checks']['reveal_select']=reveal.call_args.args[0]==['explorer.exe','/select,',str(video)]
ui._success_output=out/'moved.mp4';QTest.mouseClick(panel.play,Qt.MouseButton.LeftButton)
result['checks']['missing_file']=panel.error.isVisible() and '移动' in panel.error.text()
back=[];ui.back_requested.connect(lambda:back.append(True));QTest.keyClick(panel.play,Qt.Key.Key_Escape);pump()
result['checks']['escape']=len(back)==1
result['passed']=all(result['checks'].values()) and all(not v['overflow'] for v in result['geometry'])
(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=False));ui.close()
