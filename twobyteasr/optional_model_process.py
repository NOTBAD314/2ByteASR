# SPDX-License-Identifier: GPL-3.0-only
"""Bridge the existing cancellable worker runner to frozen task selections."""
import json
import tempfile
from pathlib import Path

def run_optional(key,audio,*,context_info='',task_id=''):
    import numpy as np
    from .asr import _run_isolated_asr_worker
    from .optional_models import component,model_path,installation_root,consented
    from .runtime_registry import resolve_runtime_python
    from .processes import python_utf8_command
    spec=component(key)
    if key=='diarizen' and not consented():raise RuntimeError('DiariZen revision license consent required in model workshop')
    runtime=resolve_runtime_python(spec['runtime_environment'])
    if not runtime or not Path(runtime).is_file():raise RuntimeError(spec['runtime_environment']+' isolated environment is not prepared')
    worker=installation_root()/'optional_model_worker.py'
    packaged=installation_root()/'workers'/'optional_model_worker.py'
    if packaged.is_file():worker=packaged
    with tempfile.TemporaryDirectory(prefix='2byte-optional-') as directory:
        pcm=Path(directory)/'task.npy';np.save(pcm,np.asarray(audio,dtype=np.float32))
        output=Path(directory)/'result.json'
        command=python_utf8_command([runtime,'-I',str(worker),'--model-key',key,'--model-dir',str(model_path(key)),
            '--audio',str(pcm),'--output',str(output),'--task-id',task_id or 'task'])
        if key=='diarizen':command+=['--embedding-dir',str(model_path('diarizen_embedding'))]
        else:command+=['--context-info',context_info]
        from .optional_models import verification_signature
        launched_signature=verification_signature(key)
        try:
            result=_run_isolated_asr_worker(command,str(output),model_id=key,audio_input='frozen_task_pcm',
                model_path=str(model_path(key)),entrypoint='optional_model_worker.py')
        except Exception:
            failure=output.with_suffix('.failure.json')
            if failure.is_file():
                from .optional_models import identity
                from .runtime_paths import user_data_root
                import os
                value=json.loads(failure.read_text('utf8'))
                value.update(identity=identity(key),runtime=str(Path(runtime).resolve()),verification_signature=launched_signature)
                receipt=user_data_root()/'model-readiness'/(key+'.json');receipt.parent.mkdir(parents=True,exist_ok=True)
                temporary=receipt.with_suffix('.tmp');temporary.write_text(json.dumps(value,indent=2),'utf8');os.replace(temporary,receipt)
            raise
        if result.get('model_key')!=key or result.get('revision')!=spec['revision']:raise RuntimeError('Worker checkpoint identity mismatch')
        from .optional_models import identity,verification_signature
        from .runtime_paths import user_data_root
        import os
        receipt=user_data_root()/'model-readiness'/(key+'.json');receipt.parent.mkdir(parents=True,exist_ok=True)
        value=dict(identity=identity(key),runtime=str(Path(runtime).resolve()),verification_signature=launched_signature,
            status='PASS',inference_success=True,environment_success=True,task_id=task_id,
            resources=result.get('resources',{}),peak_allocated_vram_bytes=result.get('peak_allocated_vram_bytes'))
        temporary=receipt.with_suffix('.tmp');temporary.write_text(json.dumps(value,indent=2),'utf8');os.replace(temporary,receipt)
        return result

def transcribe(key,audio):
    from .runtime import get_runtime_context
    from .terminology import runtime_snapshot
    ctx=get_runtime_context()
    # Confirmed canonical spellings retain case and digits; no alias rewrite.
    snapshot=runtime_snapshot()
    terms=getattr(snapshot,'canonical_terms',())
    if not terms:
        terms=[getattr(item,'canonical','') for item in getattr(snapshot,'terms',())]
    context_info=', '.join(str(term) for term in terms if term)
    result=run_optional(key,audio,context_info=context_info,task_id=ctx.job_id)
    ctx.media_identity.setdefault('optional_models',{})[key]={name:value for name,value in result.items() if name!='results'}
    from .cache import record_run_event
    record_run_event('optional_model_result',model_key=key,revision=result['revision'],weights_license=result['weights_license'],
                     session_complete=result['session_complete'],timing_precision='chunk',input_audio_sha256=result['input_audio_sha256'])
    return result['results']
