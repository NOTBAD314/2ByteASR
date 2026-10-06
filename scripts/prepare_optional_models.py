# SPDX-License-Identifier: GPL-3.0-only
"""Use existing resumable/atomic model downloads and dedicated hashed runtimes."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

def phase(name,**values):
    print('[2BYTEASR_PHASE] '+json.dumps(dict(phase=name,**values)),flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model-key',choices=('diarizen','vibevoice_1_5b','vibevoice_7b'),required=True)
    parser.add_argument('--source',default='AUTO');parser.add_argument('--sample')
    parser.add_argument('--accept-diarizen-license',action='store_true')
    parser.add_argument('--register-runtime',action='store_true')
    parser.add_argument('--models-root');parser.add_argument('--runtime-root');parser.add_argument('--download-only',action='store_true')
    args=parser.parse_args()
    from twobyteasr.optional_models import component,identity,consented,DIARIZEN_NOTICE,verification_signature
    from twobyteasr.runtime_paths import get_runtime_paths,user_data_root
    from twobyteasr.runtime_registry import stable_runtime_root,runtime_python_path
    key=args.model_key;spec=component(key,ROOT);paths=get_runtime_paths()
    os.environ['UV_CACHE_DIR']=str(user_data_root()/'runtimes'/'download-cache')
    os.environ['UV_LINK_MODE']='hardlink'
    if key=='diarizen':
        print(DIARIZEN_NOTICE,flush=True)
        if not consented(ROOT) and not args.accept_diarizen_license:raise RuntimeError('DiariZen license confirmation required; no download started')
    from twobyteasr.repository_download import download_model
    models=Path(args.models_root or paths.model_root).resolve()
    for model_key in (key,*spec.get('dependencies',())):
        value=component(model_key,ROOT);destination=models/Path(value['path']).name
        phase('downloading',model=model_key,revision=value['revision'],expected_bytes=value['expected_bytes'])
        download_model(model_key=model_key,spec=value,destination=destination,mode=args.source,staging_root=models/'.downloads')
    if args.download_only:return
    role=spec['runtime_environment'];runtime_root=Path(args.runtime_root or stable_runtime_root(role)).resolve()
    python=runtime_python_path(runtime_root);uv=os.environ.get('TWOBYTEASR_OPTIONAL_UV') or shutil.which('uv')
    if not uv:
        contract=json.loads((ROOT/'dependencies.lock.json').read_text('utf8'))
        candidate=user_data_root()/'runtimes'/'tools'/('uv-'+contract['managed_bootstrap']['uv_version'])/'uv.exe'
        if candidate.is_file():uv=str(candidate)
    if not uv:raise RuntimeError('uv executable missing; GUI environment is not used for optional model installation')
    phase('environment',model=key)
    if not python.is_file():subprocess.run([uv,'venv','--python','3.12',str(runtime_root)],check=True)
    lock=ROOT/f'requirements-{role}.lock'
    subprocess.run([uv,'pip','sync','--python',str(python),'--require-hashes',str(lock),
        '--extra-index-url','https://download.pytorch.org/whl/cu128','--index-strategy','unsafe-best-match'],check=True)
    if role=='diarizen':
        source=runtime_root/'fixed-source'/'pyannote-audio'
        shutil.copytree(ROOT/'third_party/DiariZen/pyannote-audio',source,dirs_exist_ok=True)
        subprocess.run([uv,'pip','install','--python',str(python),'--no-deps','--no-build-isolation',str(source)],check=True)
    subprocess.run([uv,'pip','check','--python',str(python)],check=True)
    if args.register_runtime or not args.runtime_root:
        from twobyteasr.runtime_registry import register_runtime
        register_runtime(role,str(python.resolve()),source='optional-model-bootstrap')
    # Worker does not need the whole upstream demo's optional service packages.
    # Sources are pinned and integrity verified, loaded via explicit sys.path.
    env=dict(os.environ)
    receipt_dir=user_data_root()/'model-readiness';receipt_dir.mkdir(parents=True,exist_ok=True)
    receipt=receipt_dir/(key+'.json')
    value=dict(identity=identity(key,ROOT),runtime=str(python),runtime_lock_sha256=__import__('hashlib').sha256(lock.read_bytes()).hexdigest(),
               environment_success=True,status='PENDING',inference_success=False,platform=sys.platform,
               verification_signature=verification_signature(key,ROOT,models))
    if args.sample:
        import numpy as np
        import soundfile as sf
        from scipy.signal import resample_poly
        import math
        from twobyteasr.processes import run_hidden_subprocess
        workspace=receipt_dir/(key+'-verification-'+str(time.time_ns()));workspace.mkdir()
        audio,rate=sf.read(args.sample,dtype='float32',always_2d=True);audio=audio.mean(axis=1)
        divisor=math.gcd(rate,16000);audio=resample_poly(audio,16000//divisor,rate//divisor).astype('float32')
        pcm=workspace/'sample.npy';np.save(pcm,audio)
        output=workspace/'result.json';output.unlink(missing_ok=True)
        worker=ROOT/'workers'/'optional_model_worker.py'
        if not worker.is_file():worker=ROOT/'optional_model_worker.py'
        command=[str(python),'-I','-X','utf8',str(worker),'--model-key',key,
            '--model-dir',str(models/Path(spec['path']).name),'--audio',str(pcm),'--output',str(output),'--task-id','offline-verification']
        if key=='diarizen':command+=['--embedding-dir',str(models/Path(component('diarizen_embedding',ROOT)['path']).name)]
        phase('loading',model=key)
        log=workspace/'worker.log';started=time.perf_counter()
        with log.open('w',encoding='utf8') as stream:
            process=run_hidden_subprocess(command,purpose='optional model offline verification',env=env,stdout=stream,stderr=subprocess.STDOUT)
        value.update(elapsed_seconds=time.perf_counter()-started,worker_returncode=process.returncode,log=str(log),output=str(output),
            status='PASS' if process.returncode==0 and output.is_file() else 'FAIL',inference_success=process.returncode==0 and output.is_file())
        failure=output.with_suffix('.failure.json')
        if failure.is_file():value.update(json.loads(failure.read_text('utf8')))
    temporary=receipt.with_suffix('.tmp');temporary.write_text(json.dumps(value,indent=2),'utf8');os.replace(temporary,receipt)
    if value['status'] in ('FAIL','BLOCKED'):raise RuntimeError('Offline worker '+value['status']+'; see '+str(value['log']))
    phase('completed',model=key,inference_success=value['inference_success'])

if __name__=='__main__':main()
