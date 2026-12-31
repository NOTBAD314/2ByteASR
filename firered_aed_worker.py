"""Canonical isolated FireRedASR2-AED launcher used by source and frozen runs."""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import sys
import time
import threading
from pathlib import Path


_event_lock = threading.Lock()


def _emit(event: str, **payload: object) -> None:
    with _event_lock:
        print("[2BYTEASR_FIRERED_AED] " + json.dumps({"event": event, **payload}, ensure_ascii=False), flush=True)


def _recheck_degenerate_audio(model, job, progress=None):
    """Re-decode bounded pieces of the actual window; retain evidence separately."""
    from twobyteasr.recognition.worker_pcm import firered_samples
    rate, pcm = firered_samples(job)
    result = []
    for first in range(0, len(pcm), 10*rate):
        if progress: progress(first/rate)
        part = pcm[first:first+10*rate]
        name = str(first)
        decoded = model.transcribe([name],[(rate,part)])
        row = decoded[0] if decoded and str(decoded[0].get('uttid')) == name else {}
        result.append(dict(start=job['offset']+first/rate, end=job['offset']+(first+len(part))/rate,
            text=str(row.get('text') or ''), stop=row.get('decode_stop', 'failed'),disposition='evidence_only',
            time_domain='packed_window' if job.get('piece_map') else 'source_seconds'))
    return result


def _result_row(value, segment_id, receipts):
    """One decoded utterance as the worker's row: text, word times and how they were measured."""
    timestamps=[]
    for item in value.get('timestamp') or []:
        if len(item)<3:continue
        token,start,end=item[0],float(item[1]),float(item[2])
        if str(token).strip() and end>start:timestamps.append({'text':str(token),'start':start,'end':end})
    row={'segment_id':int(segment_id),'text':str(value.get('text') or ''),
         'confidence':float(value.get('confidence',0.) or 0.),'timestamp':timestamps}
    row.update(receipts.get(id(value.get('timestamp')),dict(
        transcription_status='success',alignment_status='unknown',
        timestamp_source='unknown',timestamp_reliability='unknown')))
    row.update(decode_stop=value.get('decode_stop'), decode_steps=value.get('decode_steps'))
    return row


def _recheck_silence(model, job, row, receipts, progress):
    """Listen again, in short pieces, to a window that came back as <sil> alone."""
    from twobyteasr.recognition.firered_silence_recheck import merge, piece_bounds
    from twobyteasr.recognition.worker_pcm import firered_samples
    rate, pcm = firered_samples(job)
    bounds = piece_bounds(pcm, rate)
    if not bounds:
        return row
    def listen(indexes):
        # transcribe() swallows a CUDA failure and returns [].
        values = model.transcribe([str(i) for i in indexes], [(rate, pcm[slice(*bounds[i])]) for i in indexes])
        return {int(value['uttid']): _result_row(value, value['uttid'], receipts) for value in values or ()}
    progress(0.)
    heard = listen(range(len(bounds)))
    for index, (first, _) in enumerate(bounds):
        if index not in heard:
            progress(first/rate)
            heard.update(listen([index]))
    return merge(row, bounds, [heard.get(index) for index in range(len(bounds))], rate)


def _install_timestamp_receipts(model):
    """Observe the pre-fallback hypothesis for the exact returned timestamp list.

    FireRed catches forced_align errors, then _get_and_fix_timestamp creates
    uniform times. Inspecting the hypothesis here also avoids relying on batch
    position: its feature extractor may sort utterances before decoding.
    """
    from twobyteasr.recognition.firered_checkpoints import VERSION
    original=model._get_and_fix_timestamp
    receipts={}
    def observed(hyp,hyp_ids,duration):
        result=original(hyp,hyp_ids,duration)
        reason = hyp.get("timestamp_geometry", "missing_geometry_receipt")
        raw = hyp.get("timestamp")
        measured = reason == "validated"
        if measured and any(token not in {"<sil>", "<blank>"} and end-start > 3.0
                            for token, start, end in result):
            measured = False
            reason = "long_non_silence_token"
        def finite_values(values):
            return [float(value) if math.isfinite(float(value)) else None for value in values]

        receipts[id(result)] = dict(evidence_version=VERSION, transcription_status='success',
            alignment_status='aligned' if measured else 'failed_or_unavailable',
            timestamp_source='ctc_forced_alignment' if measured else (
                'ctc_untrusted' if reason == "long_non_silence_token" else 'uniform_window_estimate'),
            timestamp_reliability='measured' if measured else 'estimated',
            timestamp_geometry=reason,
            raw_ctc=dict(token_ids=list(hyp_ids), starts=finite_values(raw[0]), ends=finite_values(raw[1]),
                         clock='window_seconds_before_shift') if raw is not None else None)
        return result
    model._get_and_fix_timestamp=observed
    return receipts


def _install_forced_align_dtype_probe(torch):
    """Record and repair the real torchaudio forced_align boundary when present."""
    try:
        import torchaudio.functional as functional
    except Exception:
        return None
    original = getattr(functional, "forced_align", None)
    last_geometry = None
    if not callable(original):
        return None

    def wrapped(log_probs, targets, *args, **kwargs):
        payload = {
            "log_probs_dtype": str(getattr(log_probs, "dtype", "")),
            "log_probs_device": str(getattr(log_probs, "device", "")),
            "targets_dtype": str(getattr(targets, "dtype", "")),
            "targets_device": str(getattr(targets, "device", "")),
        }
        nonlocal last_geometry
        if payload != last_geometry:
            _emit("align_dtype", **payload)
            last_geometry = payload
        allowed = {torch.float16, torch.float32, torch.float64}
        if getattr(log_probs, "dtype", None) not in allowed:
            log_probs = log_probs.float()
            _emit("align_dtype_cast", from_dtype=payload["log_probs_dtype"], to_dtype=str(log_probs.dtype))
        device = getattr(log_probs, "device", None)
        if getattr(device, "type", "") == "mps":
            # torchaudio forced_align has no MPS kernel (2026-10-14): align on
            # the CPU and hand the result back on the model's device.
            result = original(log_probs.float().cpu(), targets.cpu(), *args, **kwargs)
            return tuple(item.to(device) if hasattr(item, "to") else item for item in result)
        return original(log_probs, targets, *args, **kwargs)

    functional.forced_align = wrapped
    return functional, original


def _resolve_device(torch, requested: str) -> str:
    """cuda | mps | cpu for ``--device`` (2026-10-14).

    ``auto`` keeps "requires CUDA" off macOS; on macOS it prefers the Apple GPU
    (MPS) and falls back to the CPU.
    """
    requested = str(requested or "auto").lower()
    if requested in ("auto", "cuda") and torch.cuda.is_available():
        return "cuda"
    if requested == "cuda" or (requested == "auto" and sys.platform != "darwin"):
        raise RuntimeError("FireRedASR2-AED requires CUDA")
    mps = getattr(torch.backends, "mps", None)
    if requested in ("auto", "mps") and mps is not None and mps.is_available():
        return "mps"
    if requested == "mps":
        raise RuntimeError("FireRedASR2-AED: Apple GPU (MPS) is not available to PyTorch on this computer")
    return "cpu"


def _atomic_write(path: Path, payload: object) -> None:
    from twobyteasr.storage.atomic_files import write_text_atomic
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False))


def main(cache=None) -> None:
    # numpy and scipy each load OpenBLAS, which commits about 24 MB per CPU
    # thread at import (1.5 GB on a 32-thread CPU). Features come from
    # kaldi_native_fbank and the model runs in torch; nothing here uses that BLAS.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument('--beam-size', type=int, choices=range(1, 9), default=3)
    parser.add_argument('--batch-size', type=int, default=0)
    parser.add_argument('--device', default=os.environ.get('TWOBYTEASR_FIRERED_DEVICE', 'auto'),
                        choices=('auto', 'cuda', 'mps', 'cpu'))
    # Apple GPU precision (2026-10-14): float16, as on CUDA. On a 7 GB GitHub Mac it gave
    # the same text and 866 word times as float32 (one word 40 ms apart) and decoded
    # 2.6x faster (4-minute clip 412 s instead of 803 s). float32 stays selectable.
    parser.add_argument('--mps-dtype', default=os.environ.get('TWOBYTEASR_FIRERED_MPS_DTYPE', 'float16'),
                        choices=('float32', 'float16'))
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if root.name == 'workers':
        root = root.parent
    if str(root) not in sys.path:
        sys.path.append(str(root))
    source = root / "third_party" / "FireRedASR2S"
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    import torch
    from twobyteasr.recognition.native_tokenizer_paths import prepare_sentencepiece_unicode_paths
    prepare_sentencepiece_unicode_paths()
    from twobyteasr import read_only_weights
    from twobyteasr.model_integrity import verify_model_files
    from fireredasr2s.fireredasr2 import FireRedAsr2, FireRedAsr2Config
    from inspect import getfile
    from hashlib import sha256
    engine = Path(getfile(FireRedAsr2)).resolve()
    _emit("timestamp_engine", python=str(Path(sys.executable).resolve()), worker=str(Path(__file__).resolve()),
          module=str(engine), module_sha256=sha256(engine.read_bytes()).hexdigest())

    if cache is None or cache.key is None:
        verify_model_files("firered_aed", Path(args.model_dir), root=root)
    kind = _resolve_device(torch, args.device)
    cuda = kind == "cuda"
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if cache is not None:
        from twobyteasr.recognition.resident_protocol import apply_windows
        apply_windows(manifest)
    jobs = manifest.get('jobs', [])
    checkpoint_root = manifest.get('checkpoint_root')
    checkpoint_identity = manifest.get('checkpoint_identity')
    if checkpoint_identity and checkpoint_identity.get('beam_size', 3) != args.beam_size:
        raise ValueError('checkpoint and decoder beam sizes differ')
    from twobyteasr.recognition.firered_checkpoints import read_row, save_row, batch_budget
    all_jobs=list(jobs)
    reused={}
    if checkpoint_root and checkpoint_identity:
        for job in jobs:
            row=read_row(checkpoint_root,job,checkpoint_identity)
            if row is not None:reused[str(job['segment_id'])]=row
        jobs=[job for job in jobs if str(job['segment_id']) not in reused]
        _emit('checkpoints_reused', completed_chunks=len(reused), total_chunks=len(all_jobs))
        if reused:
            ready=[{k:v for k,v in dict(reused[str(job['segment_id'])],offset=job['offset'],duration=job['duration']).items()
                    if k!='sound_frames'} for job in all_jobs if str(job['segment_id']) in reused]
            _emit('batch_completed',completed_chunks=len(reused),total_chunks=len(all_jobs),
                elapsed_ms=0.,reused=True,rows=[] if all_jobs[0].get('piece_map') else ready)
        if not jobs:
            _atomic_write(Path(args.output),dict(results=[reused[str(j['segment_id'])] for j in all_jobs],
                load_ms=0.,inference_ms=0.,reused_chunks=len(reused)))
            return
    if not all_jobs:
        raise RuntimeError("FireRedASR2-AED manifest is empty")
    silence_rows = {str(job['segment_id']): dict(segment_id=job['segment_id'], text='',
        timestamp=[], transcription_status='skipped_silence') for job in jobs if job.get('silent')}
    reused.update(silence_rows)
    jobs = [job for job in jobs if str(job['segment_id']) not in silence_rows]
    if not jobs:
        _atomic_write(Path(args.output), dict(results=[reused[str(job['segment_id'])] for job in all_jobs]))
        return
    model = None
    dtype_probe = None
    original_bf16_check = None
    telemetry = {'audio_read_ms':0., 'features_ms':0., 'cpu_to_gpu_ms':0.,
                 'encoder_ms':0., 'decode_ms':0., 'alignment_ms':0., 'batches':[],
                 'warmup':'first_batch_included', 'oom_retries':0,'batch_retries':0}
    profile_gpu = os.environ.get('TWOBYTEASR_PROFILE_FIRERED_GPU') == '1'
    telemetry['gpu_synchronised_timing'] = profile_gpu
    prefetch = None
    take_sound = None
    restores=[]
    heartbeat_stop=threading.Event()
    heartbeat_state=dict(began=time.monotonic(),phase='loading',completed_chunks=len(reused),total_chunks=len(all_jobs),
                         review_scope='gap_only' if all_jobs[0].get('piece_map') else 'full')
    def pulse():
        while not heartbeat_stop.wait(5):
            state=heartbeat_state.copy()
            if state:
                began=state.pop('began')
                _emit('batch_heartbeat',elapsed_ms=round((time.monotonic()-began)*1000),**state)
    heartbeat=threading.Thread(target=pulse,name='firered-progress',daemon=True)
    heartbeat.start()
    def synchronize():
        if kind == "cuda":
            torch.cuda.synchronize()
        elif kind == "mps":
            torch.mps.synchronize()
    def measure(owner, name, key, *, cuda=False):
        original=getattr(owner,name)
        def measured(*args,**kwargs):
            if cuda and profile_gpu:synchronize()
            tick=time.perf_counter()
            try:return original(*args,**kwargs)
            finally:
                if cuda and profile_gpu:synchronize()
                telemetry[key]+=(time.perf_counter()-tick)*1000
        setattr(owner,name,measured);restores.append((owner,name,original))
    try:
        if cuda:
            torch.cuda.reset_peak_memory_stats()
        load_started = time.perf_counter()
        _emit("loading", python=sys.executable, model_path=str(Path(args.model_dir).resolve()), pid=os.getpid())
        # FireRed's config selects BF16 on newer CUDA cards, while torchaudio
        # forced_align accepts FP16/FP32/FP64 log-probabilities only.
        original_bf16_check = getattr(torch.cuda, "is_bf16_supported", None)
        if callable(original_bf16_check):
            torch.cuda.is_bf16_supported = lambda *args, **kwargs: False
        dtype_probe = _install_forced_align_dtype_probe(torch)
        # The library only knows CUDA or CPU: MPS loads on the CPU in float32
        # and is moved to the Apple GPU below (2026-10-14).
        config = FireRedAsr2Config(
            use_gpu=cuda, use_half=cuda, beam_size=args.beam_size, nbest=1,
            decode_max_len=0, softmax_smoothing=1.25,
            aed_length_penalty=0.6, eos_penalty=1.0, return_timestamp=True,
        )
        # 2026-10-15: on Windows the 4.4 GB checkpoint is mapped read-only
        # instead of read into private memory (twobyteasr/read_only_weights.py).
        def load_weights():
            return read_only_weights.load(
                torch, lambda: FireRedAsr2.from_pretrained("aed", str(args.model_dir), config),
                lambda loaded: [loaded.model], torch_load_mmap=True,
                report=lambda error_type, detail: _emit("read_only_load_failed", error_type=error_type, detail=detail))
        key = (args.model_dir,kind,args.mps_dtype,args.beam_size)
        model_reused = cache is not None and cache.key is not None
        model, weights_loader = cache.acquire(key, load_weights) if cache is not None else load_weights()
        _emit("device", kind=kind, requested=args.device)
        if kind == "mps" and not model_reused:
            if args.mps_dtype == "float16":
                model.model.half()
            model.model.to("mps")
        try:
            parameter = next(model.model.parameters())
            _emit("model_dtype", dtype=str(parameter.dtype), device=str(parameter.device))
        except Exception:
            pass
        load_ms=(time.perf_counter()-load_started)*1000
        _emit("loaded", elapsed_ms=round(load_ms,3), weights_loader=weights_loader)
        decoder=model.model.decoder
        previous_progress=getattr(decoder,'progress_callback',None)
        decoder.progress_callback=lambda steps,active:heartbeat_state.update(decode_steps=steps,active_windows=active)
        restores.append((decoder,'progress_callback',previous_progress))
        import kaldiio
        measure(kaldiio,'load_mat','audio_read_ms')
        measure(model.model.encoder,'forward','encoder_ms',cuda=True)
        measure(model.model.decoder,'batch_beam_search','decode_ms',cuda=True)
        measure(model.model,'get_token_timestamp_torchaudio','alignment_ms',cuda=True)
        restores.append((model,"_get_and_fix_timestamp",model._get_and_fix_timestamp))
        timestamp_receipts=_install_timestamp_receipts(model)
        # What the encoder heard in every frame, kept from this same pass: it answers later
        # whether a word was really said without decoding anything twice (sound_evidence.py).
        # Pieces packed together for gaps have no clock of the recording, so nothing is kept.
        take_sound=None
        if not all_jobs[0].get('piece_map'):
            from twobyteasr.recognition.sound_evidence import capture
            take_sound,release_sound=capture(model)
        if cuda and profile_gpu:
            measure(torch.Tensor,'cuda','cpu_to_gpu_ms',cuda=True)
        extractor=model.feat_extractor
        half_on_mps=kind=='mps' and args.mps_dtype=='float16'   # read here: __call__'s *args shadows args
        class TimedFeatures:
            def __call__(self,*args,**kwargs):
                tick=time.perf_counter();reading=telemetry['audio_read_ms']
                try:
                    out=extractor(*args,**kwargs)
                    if kind=='mps' and isinstance(out,tuple) and len(out)>=2 and out[0] is not None:
                        moved=time.perf_counter()
                        feats=out[0].to('mps')
                        if half_on_mps:feats=feats.half()
                        out=(feats,out[1].to('mps'))+tuple(out[2:])
                        telemetry['cpu_to_gpu_ms']+=(time.perf_counter()-moved)*1000
                    return out
                finally:telemetry['features_ms']+=(time.perf_counter()-tick)*1000-(telemetry['audio_read_ms']-reading)
        restores.append((model,"feat_extractor",extractor))
        model.feat_extractor=TimedFeatures()
        results = list(reused.values())
        from twobyteasr.recognition.firered_silence_recheck import silence_only
        recheck_silence = bool(manifest.get('silence_recheck')) and not all_jobs[0].get('piece_map')
        inference_started = time.perf_counter()
        import psutil
        def available_vram():
            if not cuda:
                return 0
            reusable = max(0, torch.cuda.memory_reserved() - torch.cuda.memory_allocated())
            return torch.cuda.mem_get_info()[0] + reusable

        retry_limit = args.batch_size
        maximum=(16 if args.beam_size==1 else 12 if args.batch_size or
                 (args.beam_size<=3 and not all_jobs[0].get('piece_map')) else 8 if args.beam_size<=3 else 4)
        free_vram = available_vram()
        batch_size=batch_budget(free_vram,psutil.virtual_memory().available,requested=args.batch_size, maximum=maximum)
        _emit('batch_budget', batch_size=batch_size, free_vram_bytes=free_vram,
              available_ram_bytes=psutil.virtual_memory().available)
        from concurrent.futures import ThreadPoolExecutor
        from twobyteasr.recognition.worker_pcm import firered_samples
        def prepare(batch):
            if cache is None and all(Path(job['path']).suffix.lower() != ".npy" for job in batch):
                audio_inputs = [str(job['path']) for job in batch]
            else:
                read_at = time.perf_counter()
                audio_inputs = [firered_samples(job) for job in batch]
                telemetry['audio_read_ms'] += (time.perf_counter()-read_at)*1000
            ids = [str(job['segment_id']) for job in batch]
            return model.feat_extractor(audio_inputs, ids)
        if cuda and args.beam_size == 1:
            prefetch = ThreadPoolExecutor(1, thread_name_prefix='firered-features')
        pending = None
        offset=0
        while offset<len(jobs):
            prior_stages = dict(telemetry)
            batch_size = batch_budget(available_vram(), psutil.virtual_memory().available,
                                      requested=retry_limit, maximum=maximum)
            batch=jobs[offset:offset+batch_size];tick=time.perf_counter()
            heartbeat_state=dict(began=time.monotonic(),phase='decoding',completed_chunks=offset+len(reused),
                                 total_chunks=len(all_jobs),batch_windows=len(batch),decode_steps=0,active_windows=len(batch),
                                 review_scope='gap_only' if batch[0].get('piece_map') else 'full')
            _emit('batch_started',**{k:v for k,v in heartbeat_state.items() if k!='began'})
            try:
                if pending is not None:
                    prepared = pending[2].result()
                    if pending[:2] != (offset, len(batch)):
                        prepared = prepare(batch)
                    pending = None
                else:
                    prepared = prepare(batch)
                next_offset = offset + len(batch)
                if prefetch and next_offset < len(jobs):
                    upcoming = jobs[next_offset:next_offset+batch_size]
                    pending = (next_offset, len(upcoming), prefetch.submit(prepare, upcoming))
                if prepared[0] is None:
                    raise RuntimeError('missing input features')
                if take_sound:take_sound(())     # nothing left over from a recheck of the batch before
                with torch.inference_mode():
                    values=model.transcribe_features(prepared)
                if len(values)!=len(batch) or {str(v.get('uttid')) for v in values}!={str(j['segment_id']) for j in batch}:
                    raise RuntimeError('FireRed inference did not return every input chunk (possible caught CUDA failure)')
            except (torch.cuda.OutOfMemoryError, RuntimeError) as exc:
                if pending is not None:
                    pending[2].cancel()
                    pending = None
                if len(batch)<=1:raise
                batch_size=max(1,len(batch)//2);retry_limit=batch_size;telemetry['batch_retries']+=1
                if 'out of memory' in str(exc).lower():telemetry['oom_retries']+=1
                gc.collect()
                if cuda:torch.cuda.empty_cache()
                elif kind=='mps':torch.mps.empty_cache()
                _emit('concurrency_reduced',batch_size=batch_size,error_type=type(exc).__name__)
                continue
            by_id={str(value.get('uttid')):value for value in values}
            frames=take_sound(prepared[4]) if take_sound and len(prepared)>4 else {}
            batch_rows=[]
            for index,job in enumerate(batch):
                value=by_id[str(job['segment_id'])]
                row=_result_row(value,job['segment_id'],timestamp_receipts)
                def checking(seconds):
                    heartbeat_state.update(phase='local_audio_recheck',segment_id=job['segment_id'],piece_offset=seconds)
                    _emit('recheck_started',**{k:v for k,v in heartbeat_state.items() if k!='began'})
                if row['decode_stop'] in {'degenerate', 'length_limit'}:
                    row['transcription_status'] = 'rejected_degenerate'
                    row['local_audio_recheck'] = _recheck_degenerate_audio(model, job, checking)
                elif recheck_silence and silence_only(row):
                    row = _recheck_silence(model, job, row, timestamp_receipts, checking)
                if str(job['segment_id']) in frames:row['sound_frames']=frames[str(job['segment_id'])]
                results.append(row)
                if checkpoint_root and checkpoint_identity and 'silence_recheck' not in row:
                    saved=save_row(checkpoint_root,job,checkpoint_identity,row)
                    _emit('checkpoint_saved' if saved else 'checkpoint_not_reusable',
                        path=saved, segment_id=job['segment_id'],alignment_status=row['alignment_status'],
                        timestamp_source=row['timestamp_source'])
                batch_rows.append({k:v for k,v in dict(row,offset=job['offset'],duration=job['duration']).items()
                                   if k!='sound_frames'})
            offset+=len(batch)
            elapsed_ms=(time.perf_counter()-tick)*1000
            telemetry['batches'].append({'size':len(batch),'elapsed_ms':round(elapsed_ms,3),
                **{k:round(telemetry[k]-prior_stages[k],3) for k in ('encoder_ms','decode_ms','alignment_ms')}})
            _emit('batch_completed',completed_chunks=offset+len(reused),total_chunks=len(all_jobs),
                review_scope='gap_only' if batch[0].get('piece_map') else 'full',decode_steps=heartbeat_state.get('decode_steps',0),
                processed_start=round(float(batch[0].get('source_start',batch[0]['offset'])),3),
                processed_end=round(float(batch[-1].get('source_end',float(batch[-1]['offset'])+float(batch[-1]['duration']))),3),
                elapsed_ms=round(elapsed_ms,3),rows=batch_rows if not batch[0].get('piece_map') else [])
        if not all_jobs[0].get("piece_map") and not any(item.get("timestamp") or item.get("text") for item in results):
            raise RuntimeError("FireRedASR2-AED returned no parsed output")
        results.sort(key=lambda row:int(row['segment_id']))
        telemetry['reused_chunks']=len(reused)
        telemetry.update(device=str(next(model.model.parameters()).device),dtype=str(next(model.model.parameters()).dtype),
            batch_size=batch_size,beam_size=args.beam_size,coverage='vad_gap_pieces' if all_jobs[0].get('piece_map') else 'full_audio_overlapping_windows',chunk_count=len(all_jobs),computed_chunks=len(jobs),
            chunk_seconds=[round(float(job['duration']),3) for job in jobs],
            device_kind=kind,
            peak_allocated_bytes=(torch.cuda.max_memory_allocated() if cuda else
                                  int(torch.mps.driver_allocated_memory()) if kind == 'mps' else None),
            peak_reserved_bytes=torch.cuda.max_memory_reserved() if cuda else None,
            first_result_ms=round(load_ms+telemetry['batches'][0]['elapsed_ms'],3))
        _atomic_write(Path(args.output), {"results": results, "load_ms":round(load_ms,3),
            "inference_ms":round((time.perf_counter()-inference_started)*1000,3),'telemetry':telemetry})
        _emit("completed", raw_result_count=len(results), parsed_segment_count=sum(bool(item.get("timestamp") or item.get("text")) for item in results))
    finally:
        heartbeat_stop.set();heartbeat.join(timeout=1)
        if prefetch is not None:
            prefetch.shutdown(wait=True, cancel_futures=True)
        if take_sound:release_sound()
        for owner,name,original in reversed(restores):setattr(owner,name,original)
        if dtype_probe is not None:
            functional, original = dtype_probe
            functional.forced_align = original
        if original_bf16_check is not None:
            torch.cuda.is_bf16_supported = original_bf16_check
        if model is not None:
            del model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        elif getattr(getattr(torch, "mps", None), "empty_cache", None) and sys.platform == "darwin":
            try:
                torch.mps.empty_cache()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        if "--resident" in sys.argv:
            worker_root = Path(__file__).resolve().parent
            sys.path.append(str(worker_root.parent if worker_root.name == "workers" else worker_root))
            from twobyteasr.recognition.resident_protocol import serve
            serve(main)
        else:
            main()
    except Exception as exc:
        _emit("failed", error_type=type(exc).__name__, detail=str(exc))
        raise SystemExit(1)
