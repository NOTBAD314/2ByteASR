import os,sys,json,shutil,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root));out=Path(__file__).resolve().parent/'frozen-r6-multitrack';out.mkdir(exist_ok=True)
media=out/'media';media.mkdir(exist_ok=True)
for name in ('V1-440Hz.mp4','V2-880Hz.mp4'):shutil.copy2(root/'tmp/dual-track-provider-recovery/media'/name,media/name)
from twobyteasr.studio_project import SubtitleProject,StudioMedia,save_project
save_project(SubtitleProject(media=StudioMedia(path='',display_name='多轨回归夹具')),out/'fixture.2byteproj')
shutil.copy2(root/'tests/fixtures/polar_bear_f38c393_concepts.json',out/'concepts.json')
os.environ.update(LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),QT_QPA_PLATFORM='windows',QT_SCALE_FACTOR='1',
 TWOBYTEASR_ACCEPTANCE_DIR=str(out),TWOBYTEASR_STARTUP_PROJECT=str(out/'fixture.2byteproj'),
 TWOBYTEASR_ACCEPTANCE_SCENARIO='dual-track-recovery',TWOBYTEASR_STARTUP_OPEN_STUDIO='1',TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
 TWOBYTEASR_RECOVERY_MODE='playback',TWOBYTEASR_RECOVERY_MEDIA_ROOT=str(media),TWOBYTEASR_RECOVERY_UNMUTE='0',TWOBYTEASR_RECOVERY_ABLATION='none',TWOBYTEASR_RECOVERY_BUDGET='160')
from twobyteasr.processes import run_hidden_subprocess
with (out/'process.log').open('w',encoding='utf8') as log:
 r=run_hidden_subprocess([str(root/'dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe')],cwd=root,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,timeout=220,purpose='final frozen multitrack real control matrix')
d=json.loads((out/'ui-operations.json').read_text('utf8'));print(json.dumps({k:d.get(k) for k in ('checks','error','elapsed')},ensure_ascii=False))
raise SystemExit(r.returncode or (0 if not d.get('error') and all(d['checks'].values()) else 1))
