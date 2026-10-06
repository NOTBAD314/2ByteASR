# SPDX-License-Identifier: GPL-3.0-only
"""One offline, task-owned process; no GUI Torch imports or hidden model fetches."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

def event(phase, **values):
    print('[2BYTEASR_SPEAKER] '+json.dumps(dict(phase=phase,last_activity=time.time(),**values),ensure_ascii=False),flush=True)

def verify(folder,spec):
    for name,expected in spec['sha256'].items():
        path=folder/name
        if not path.is_file():raise RuntimeError('Missing offline model file: '+str(path))
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(8*1024*1024),b''):digest.update(block)
        if digest.hexdigest()!=expected:raise RuntimeError('Model integrity mismatch: '+str(path))

def diarizen(args,spec,root,audio,rate):
    import torch
    import torchaudio
    import soundfile as sf
    if args.device=='cuda' and not torch.cuda.is_available():raise RuntimeError('CUDA unavailable; DiariZen CPU execution unverified')
    from unittest.mock import patch
    source=root/'third_party/DiariZen'
    sys.path.insert(0,str(source))
    # Retained compatibility adapter for the fixed fork on modern Torchaudio.
    # Only worker-local, soundfile WAV decode, no effect on the GUI or ASR audio.
    if not hasattr(torchaudio,'list_audio_backends'):torchaudio.list_audio_backends=lambda:['soundfile']
    if not hasattr(torchaudio,'get_audio_backend'):torchaudio.get_audio_backend=lambda:'soundfile'
    import types
    if not hasattr(torchaudio,'AudioMetaData'):
        torchaudio.AudioMetaData=type('AudioMetaData',(),{'__init__':lambda self,sample_rate,num_frames,num_channels,bits_per_sample,encoding:self.__dict__.update(locals())})
    def info(path,**kwargs):
        value=sf.info(path);return torchaudio.AudioMetaData(value.samplerate,value.frames,value.channels,16,'PCM_S')
    torchaudio.info=info
    def load(path,frame_offset=0,num_frames=-1,**kwargs):
        value,sr=sf.read(path,start=frame_offset,frames=num_frames,dtype='float32',always_2d=True)
        return torch.from_numpy(value.T.copy()),sr
    torchaudio.load=load
    from pyannote.audio import Model
    from diarizen.pipelines.inference import DiariZenPipeline
    model_dir=Path(args.model_dir); embedding_dir=Path(args.embedding_dir)
    verify(embedding_dir,args.manifest['components']['diarizen_embedding'])
    original_load=torch.load
    def trusted_load(*a,**kw):
        kw['weights_only']=False
        return original_load(*a,**kw)
    # All weights were SHA256-verified against fixed official LFS metadata.
    with patch('torch.load',trusted_load):
        embedding=Model.from_pretrained(str(embedding_dir/'pytorch_model.bin'))
        pipeline=DiariZenPipeline(model_dir,embedding,rttm_out_dir=str(Path(args.output).parent))
        pipeline.to(torch.device(args.device))
    event('loaded',model=args.model_key,embedding_revision=args.manifest['components']['diarizen_embedding']['revision'])
    wav=Path(args.audio).with_suffix('.diarizen.wav');sf.write(wav,audio,rate,subtype='FLOAT')
    try:
        event('inference',model=args.model_key)
        annotation=pipeline(str(wav),sess_name='native-speakers')
    finally:wav.unlink(missing_ok=True)
    raw=[dict(start=segment.start,end=segment.end,speaker=label) for segment,track,label in annotation.itertracks(yield_label=True)]
    from twobyteasr.optional_speaker_evidence import normalize_intervals
    intervals=normalize_intervals(raw,task_id=args.task_id,source='diarizen',duration=len(audio)/rate,clip_to_audio=True)
    return dict(intervals=intervals,native_intervals=raw,rttm=annotation.to_rttm(),results=[],
                local_capacity=4,global_cluster_limit=pipeline.max_speakers,license=spec['weights_license'],
                peak_allocated_vram_bytes=torch.cuda.max_memory_allocated() if torch.cuda.is_available() else None)

def vibevoice(args,spec,root,audio,rate):
    import numpy as np
    import torch
    from scipy.signal import resample_poly
    import math
    sys.path.insert(0,str(root/'third_party/VibeVoice'))
    from vibevoice.modular.modeling_vibevoice_asr import VibeVoiceASRForConditionalGeneration
    from vibevoice.processor.vibevoice_asr_processor import VibeVoiceASRProcessor
    folder=Path(args.model_dir)
    cfg=json.loads((folder/'preprocessor_config.json').read_text('utf8'))
    target=int(cfg['target_sample_rate']); ratio=int(cfg['speech_tok_compress_ratio'])
    chunk=float(cfg['chunk_frames'])*ratio/target;delay=float(cfg['lookahead_frames'])*ratio/target
    if target!=rate:
        divisor=math.gcd(target,rate);audio=resample_poly(audio,target//divisor,rate//divisor).astype(np.float32)
    processor=VibeVoiceASRProcessor.from_pretrained(str(folder),local_files_only=True)
    if processor.tokenizer.text_chunk_end_id is None:raise RuntimeError('Missing native streaming end token')
    device=args.device
    if device=='cuda' and not torch.cuda.is_available():raise RuntimeError('CUDA unavailable; no silent backend fallback')
    resources={}
    if device=='cuda':
        free,total=torch.cuda.mem_get_info(); resources=dict(free_vram_bytes=free,total_vram_bytes=total)
        # This is a lower bound based on downloaded BF16 tensor files, not a
        # made-up hardware promise. Activations/KV cache still need headroom.
        weights=0
        for name in spec['integrity_provenance']['files']:
            if not name.endswith('.safetensors'):continue
            with (folder/name).open('rb') as stream:
                header=json.loads(stream.read(int.from_bytes(stream.read(8),'little')))
            for tensor_name,tensor in header.items():
                if tensor_name=='__metadata__':continue
                if tensor['dtype'] in ('F64','F32','F16','BF16'):
                    import math
                    weights+=math.prod(tensor['shape'])*2
                else:weights+=tensor['data_offsets'][1]-tensor['data_offsets'][0]
        resources['bf16_tensor_lower_bound_bytes']=weights
        args.resource_details=resources
        if free<weights:raise RuntimeError(f'Insufficient free VRAM even for BF16 tensor lower bound: free={free}; weights={weights}')
    event('loading',model=args.model_key,**resources)
    model=VibeVoiceASRForConditionalGeneration.from_pretrained(str(folder),local_files_only=True,
        dtype=torch.bfloat16 if device=='cuda' else torch.float32,attn_implementation='sdpa').to(device).eval()
    event('loaded',model=args.model_key)
    chunks=[]
    with torch.inference_mode():
        for index,total,text in model.streaming_generate(audio_tensor=torch.from_numpy(audio),tokenizer=processor.tokenizer,
                chunk_duration=chunk,text_audio_delay=delay,sample_rate=target,max_new_tokens_per_chunk=256,
                temperature=0.0,context_info=args.context_info or None):
            if int(index)!=len(chunks):raise RuntimeError('Native streaming chunk sequence is incomplete')
            chunks.append(dict(index=int(index),total=int(total),text=str(text),state='confirmed_chunk'))
            event('confirmed_chunk',model=args.model_key,index=int(index),total=int(total))
    if not chunks or len(chunks)!=chunks[-1]['total']:raise RuntimeError('Incomplete native streaming session')
    from twobyteasr.optional_speaker_evidence import parse_streaming_chunks
    rows=parse_streaming_chunks(chunks,duration=len(audio)/target,chunk_seconds=chunk,source=args.model_key)
    return dict(results=rows,chunks=chunks,raw_text=''.join(c['text'] for c in chunks),session_complete=True,
                frame_config=cfg,derived_audio=dict(original_sample_rate=rate,sample_rate=target,samples=len(audio),method='scipy.resample_poly' if rate!=target else 'none'),
                timing_precision='chunk',native_word_timestamps=False,resources=resources,
                peak_allocated_vram_bytes=torch.cuda.max_memory_allocated() if device=='cuda' else None)

def main():
    parser=argparse.ArgumentParser()
    for flag in ('model-key','model-dir','audio','output','task-id'):parser.add_argument('--'+flag,required=True)
    parser.add_argument('--embedding-dir');parser.add_argument('--context-info',default='');parser.add_argument('--device',default='cuda',choices=('cuda','cpu'))
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    if root.name=='workers':root=root.parent
    sys.path.append(str(root))
    for key in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_DATASETS_OFFLINE'):os.environ[key]='1'
    # A network request in model inference is an error, not an installation.
    import socket
    def deny(*a,**kw):raise RuntimeError('Network disabled in optional model worker')
    socket.socket.connect=deny;socket.create_connection=deny
    import numpy as np
    args.manifest=json.loads((root/'licenses/optional-models/manifest.json').read_text('utf8'))
    spec=args.manifest['components'][args.model_key]
    source=root/'third_party'/('DiariZen' if args.model_key=='diarizen' else 'VibeVoice')
    provenance=json.loads((source/'UPSTREAM_SOURCE.json').read_text('utf8'))
    for name,expected in provenance['files'].items():
        if hashlib.sha256((source/name).read_bytes()).hexdigest()!=expected:raise RuntimeError('Vendored source integrity mismatch: '+name)
    verify(Path(args.model_dir),spec)
    audio=np.load(args.audio,allow_pickle=False);rate=16000
    if audio.ndim!=1 or not len(audio) or not np.isfinite(audio).all():raise ValueError('Expected finite mono task PCM')
    started=time.perf_counter();event('loading',model=args.model_key,revision=spec['revision'])
    import psutil,shutil
    memory=psutil.virtual_memory();disk=shutil.disk_usage(Path(args.output).parent)
    host_resources=dict(free_ram_bytes=memory.available,total_ram_bytes=memory.total,free_disk_bytes=disk.free)
    try:
        result=(diarizen if args.model_key=='diarizen' else vibevoice)(args,spec,root,audio,rate)
    except Exception as exc:
        failure=dict(model_key=args.model_key,revision=spec['revision'],error=f'{type(exc).__name__}: {exc}',
            resources=getattr(args,'resource_details',{}),download_success=True,environment_success=True,
            inference_success=False,status='BLOCKED' if 'Insufficient free VRAM' in str(exc) else 'FAIL',network_disabled=True)
        Path(args.output).with_suffix('.failure.json').write_text(json.dumps(failure,indent=2),'utf8')
        raise
    result.update(model_key=args.model_key,revision=spec['revision'],elapsed_seconds=time.perf_counter()-started,
        input_audio_sha256=hashlib.sha256(audio.tobytes()).hexdigest(),input_samples=len(audio),input_sample_rate=rate,
        weights_license=spec['weights_license'],application_sessions=1,network_disabled=True)
    import importlib.metadata
    result['runtime_versions']={name:importlib.metadata.version(name) for name in ('torch','torchaudio','numpy')}
    result['code_revision']=provenance['revision']
    result.setdefault('resources',{}).update(host_resources,process_rss_bytes=psutil.Process().memory_info().rss)
    output=Path(args.output);temporary=output.with_suffix('.tmp');temporary.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');os.replace(temporary,output)
    event('completed',model=args.model_key)

if __name__=='__main__':main()
