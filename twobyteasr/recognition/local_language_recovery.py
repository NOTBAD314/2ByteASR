"""Bounded, offline ASR attempts for a rejected language range.

The existing Qwen worker owns one model instance for all windows. Raw cloud
responses stay untouched; this cache records a separate selectable attempt.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import time
import uuid

VERSION = 'local-language-range-v1'
MODEL = 'Qwen3-ASR-1.7B'


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode('utf8')).hexdigest()


def _save(path, value):
    from ..storage.atomic_files import write_text_atomic
    write_text_atomic(Path(path), json.dumps(value, ensure_ascii=False, indent=2))


def plan_windows(audio, start_sample, end_sample, *, sample_rate=16000, max_seconds=26, target_seconds=22):
    """Contiguous sample-exact windows, cut at quiet 40ms frames near target.

    Every input sample is retained, including speech a VAD may have missed.
    There is no accumulating timestamp rounding or textual overlap dedupe.
    """
    import numpy as np
    start, end = int(start_sample), int(end_sample)
    if not 0 <= start < end <= len(audio):
        raise ValueError('替代识别范围超出音频')
    rows = []
    frame = max(1, int(sample_rate * .04))
    cap = int(sample_rate * max_seconds)
    target = int(sample_rate * target_seconds)
    while end-start > cap:
        lo, hi = start+target-int(2*sample_rate), min(end, start+cap)
        count = (hi-lo)//frame
        x = np.asarray(audio[lo:lo+count*frame], dtype=np.float64).reshape(count, frame)
        energy = np.mean(x*x, axis=1)
        # Prefer a quiet 160ms interval, rather than a zero crossing in speech.
        smooth = np.convolve(energy, np.ones(4)/4, mode='valid')
        cut = lo+(int(np.argmin(smooth))+2)*frame
        rows.append((start, cut))
        start = cut
    rows.append((start, end))
    return rows


def acoustic_windows(samples):
    plans = []
    for fraction in (.05, .5, .9):
        left = max(0, min(samples - 8*16000, round(samples*fraction)))
        right = min(samples, left + 12*16000)
        if right-left >= 6*16000 and (left, right) not in plans:
            plans.append((left, right))
    return plans


def _jobs(source, windows, probes, requested):
    import numpy as np
    jobs = []
    for index, (start, end) in enumerate([*windows, *probes], 1):
        if not 0 <= start < end <= len(source):
            raise ValueError('声学核对样本超出音频')
        pcm = np.ascontiguousarray(source[start:end], dtype='<f4')
        jobs.append(dict(segment_id=index, samples=len(pcm), start=start/16000, end=end/16000,
                         pcm_sha256=hashlib.sha256(pcm.tobytes()).hexdigest(),
                         language=requested if index <= len(windows) else None))
    return jobs


def _usable(row, job):
    from .qwen_generation import generation_incomplete
    if not isinstance(row, dict) or job is None:
        return False
    receipt = row.get('generation')
    return (all(row.get(k) == job[k] for k in ('segment_id', 'samples', 'pcm_sha256', 'start', 'end'))
            and 'request_language' in row and row['request_language'] == job['language']
            and isinstance(row.get('text'), str) and bool(row['text'].strip())
            and isinstance(receipt, dict) and receipt.get('token_limit_reached') is False
            and not generation_incomplete(receipt) and not receipt.get('repetition_loop')
            and receipt.get('eos_observed') is not False)


def _validate(values, jobs):
    if len(values) != len(jobs) or not all(_usable(row, job) for row, job in zip(values, jobs)):
        raise RuntimeError('本地识别窗口缺失、音频身份不一致、空返或生成未完成；保留原稿和检查点，请重试未完成范围')


def validate_candidate(candidate, audio, language):
    """A previously selected artifact has no trusted in-memory manifest. Rebuild it from PCM."""
    import numpy as np
    from ..subtitle_rules.language_rules import qwen_language_name
    requested = qwen_language_name(language)
    identity = candidate.get('identity') or {}
    windows = plan_windows(audio, 0, len(audio))
    probes = acoustic_windows(len(audio))
    if (candidate.get('status') != 'accepted' or candidate.get('model') != MODEL
            or identity.get('language') != requested or (candidate.get('policy') or {}).get('language') != requested
            or identity.get('range_samples') != [0, len(audio)]
            or identity.get('windows') != [list(pair) for pair in windows]
            or identity.get('pcm_sha256') != hashlib.sha256(np.asarray(audio, dtype='<f4').tobytes()).hexdigest()
            or len(candidate.get('rows') or []) != len(windows)):
        raise RuntimeError('已有替代结果与当前音频或语言不符，保留原稿')
    _validate([*candidate['rows'], *(candidate.get('acoustic_samples') or [])],
              _jobs(audio, windows, probes, requested))


def recognize_range(audio, start_sample, end_sample, *, language, cache_root, token=None,
                    progress=None, acoustic_samples=(), source_identity=None, retry=False):
    """Run or replay one local attempt. Failed/cancelled attempts need explicit retry.

    No model download, HTTP fallback, global language mutation or automatic
    repeated attempt is permitted here. Callers keep the pending range on error.
    """
    import numpy as np
    from . import asr
    from ..subtitle_rules.language_rules import qwen_language_name
    requested = qwen_language_name(language)
    if not requested:
        raise ValueError('本地替代识别需要明确的受支持源语言')
    source = np.asarray(audio)
    if source.ndim != 1 or not np.isfinite(source).all():
        raise ValueError('替代识别输入必须是有限的单声道PCM')
    windows = plan_windows(source, start_sample, end_sample)
    probes = list(dict.fromkeys((int(a), int(b)) for a, b in acoustic_samples))
    jobs = _jobs(source, windows, probes, requested)
    model_path = asr.resolve_qwen_asr_local_source()
    runtime = asr._main_worker_python()
    worker = Path(asr.SCRIPT_DIR)/'qwen_asr_worker.py'
    if not model_path or not runtime or not Path(runtime).is_file() or not worker.is_file():
        raise RuntimeError('本地Qwen3-ASR或运行环境未就绪；已保留正常字幕和待处理范围，请选择已有可用方案')
    model_config = Path(model_path)/'config.json'
    identity = dict(version=VERSION, model=MODEL, language=requested,
        range_samples=[int(start_sample), int(end_sample)], sample_rate=16000,
        pcm_sha256=hashlib.sha256(np.asarray(source[start_sample:end_sample], dtype='<f4').tobytes()).hexdigest(),
        windows=[list(w) for w in windows], source_identity=source_identity or {},
        worker_sha256=hashlib.sha256(worker.read_bytes()).hexdigest(),
        model_config_sha256=hashlib.sha256(model_config.read_bytes()).hexdigest())
    if probes:
        identity['acoustic_windows'] = [list(pair) for pair in probes]
    root = Path(cache_root)/_sha(identity)
    root.mkdir(parents=True, exist_ok=True)
    state_path, result_path = root/'state.json', root/'accepted.json'
    reusable = []
    if result_path.is_file():
        try:
            result = json.loads(result_path.read_text('utf8'))
            if (result.get('identity') != identity or result.get('status') != 'accepted'
                    or result.get('model') != MODEL or result['policy'].get('language') != requested
                    or len(result['rows']) != len(windows)):
                raise RuntimeError('本地恢复缓存身份不符')
            reusable = [*result['rows'], *result['acoustic_samples']]
            _validate(reusable, jobs)
        except (KeyError, AttributeError, ValueError, RuntimeError, TypeError) as exc:
            if not retry:
                raise RuntimeError('已有恢复缓存未通过窗口与生成验收，保留原稿，请明确重试') from exc
        else:
            if progress:
                progress({'event': 'cache_hit', 'completed': len(jobs), 'total': len(jobs)})
            return result
    state = json.loads(state_path.read_text('utf8')) if state_path.exists() else {}
    if state and not retry:
        raise RuntimeError('该范围的本地恢复尚未完成；保留原回执，请在恢复入口明确重试')
    attempt_id = uuid.uuid4().hex
    attempt = root/attempt_id
    attempt.mkdir()
    production_count = len(windows)
    for job, (start, end) in zip(jobs, [*windows, *probes]):
        if token:
            token.raise_if_cancelled()
        path = attempt / f"window-{job['segment_id']:04d}.npy"
        np.save(path, np.ascontiguousarray(source[start:end], dtype=np.float32), allow_pickle=False)
        job['path'] = str(path)
    policy = dict(version='qwen-worker-shared-float32-v1', audio_format='float32-mono-npy-v1',
                  batch_size=4, max_new_tokens=512, sample_rate=16000, language=requested,
                  checkpoint=True, generation_evidence=True)
    resume_path=root/'resume.json'
    resumed = []
    if retry and resume_path.is_file():
        previous = json.loads(resume_path.read_text('utf8'))
        if previous.get('identity') == identity:
            reusable.extend(previous.get('results') or [])
    wanted = {j['segment_id']: j for j in jobs}
    for row in reusable:
        if isinstance(row, dict) and type(row.get('segment_id')) is int and _usable(row, wanted.get(row['segment_id'])):
            resumed.append(row)
            del wanted[row['segment_id']]
    done={r['segment_id'] for r in resumed}
    remaining=[j for j in jobs if j['segment_id'] not in done]
    manifest, output = attempt/'manifest.json', attempt/'worker-result.json'
    _save(manifest, dict(jobs=remaining, policy=policy))
    state = dict(status='running', attempt_id=attempt_id, identity=identity, started_at=time.time(),
                 production_windows=production_count, acoustic_windows=len(jobs)-production_count,
                 resumed_windows=len(resumed))
    _save(state_path, state)
    started = time.perf_counter()
    values = []
    try:
        def note(event):
            if progress:
                value=dict(event)
                if event.get('event')=='batch_completed':
                    value.update(completed=len(resumed)+int(event['completed']),total=len(jobs))
                progress(value)
        payload = asr._run_isolated_asr_worker(
            [runtime, '-I', '-u', str(worker), '--manifest', str(manifest), '--output', str(output),
             '--model-dir', str(model_path)], str(output), model_id='QWEN3-ASR', audio_input='shared_audio',
            model_path=str(model_path), entrypoint='qwen_asr_worker.py', event_handler=note,
            timeout_seconds=max(600, (end_sample-start_sample)/16000*4)) if remaining else {'results':[]}
        values = [*resumed, *(payload.get('results') or [])]
        if not all(isinstance(row, dict) and type(row.get('segment_id')) is int for row in values):
            raise RuntimeError('本地识别窗口缺少有效编号，已保留原稿')
        values.sort(key=lambda row: row['segment_id'])
        _validate(values, jobs)
        rows = values[:production_count]
        from .language_diagnostics import transcript_language_sample
        observed = transcript_language_sample(r.get('text') for r in rows)
        text_warning=observed.get('language') not in {None, language}
        # This helper requires an explicit source choice. Text observations do
        # not overrule it; the owning audit presents the mismatch once. Empty,
        # truncated, invalid and input-mismatched results still fail above.
        result = dict(status='accepted', attempt_id=attempt_id, identity=identity, rows=rows,
                      acoustic_samples=values[production_count:], raw_payload=str(output),
                      elapsed_seconds=time.perf_counter()-started, language_evidence=observed,
                      text_language_warning=text_warning,processing_language=language,
                      model=MODEL, backend='qwen_local', policy=policy, production_windows=production_count)
        result['resumed_windows']=len(resumed)
        _save(result_path, result)
        _save(state_path, dict(state, status='accepted', elapsed_seconds=result['elapsed_seconds']))
        return result
    except BaseException as exc:
        partial=output.with_suffix('.partial.json')
        if values:
            _save(resume_path, {'identity': identity, 'results': values})
        elif partial.is_file():
            try:
                rows=json.loads(partial.read_text('utf8')).get('results') or []
                _save(resume_path,{'identity':identity,'results':[*resumed,*rows]})
            except (OSError,ValueError,TypeError):
                pass
        cancelled = bool(token and token.is_cancelled)
        _save(state_path, dict(state, status='cancelled' if cancelled else 'failed', error=str(exc)[:1200],
                              elapsed_seconds=time.perf_counter()-started))
        raise
