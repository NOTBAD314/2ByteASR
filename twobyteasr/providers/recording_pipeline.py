"""Bounded recorded-audio requests within the existing owned worker."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import wave

from .recording_catalog import SERVICES, validate

RATE = 16000


def windows(audio, flash, check):
    """(upload start, upload end, ownership start, ownership end), samples."""
    import numpy as np
    n = len(audio)
    target = (210 if flash else 1140) * RATE
    cuts = [0]
    while n - cuts[-1] > target + 30 * RATE:
        check()
        lo = cuts[-1] + target - 24 * RATE
        samples = np.asarray(audio[lo:lo + 48 * RATE], dtype=np.float32)
        energy = np.mean(samples.reshape(-1, 3200) ** 2, axis=1)
        i = int(np.argmin(energy + np.abs(np.arange(len(energy)) - 120) * 1e-9))
        cuts.append(lo + 3200 * i + 1600)
    pad = 12000 if flash else 0
    return [(max(0, a-pad), min(n, b+pad), a, b) for a, b in zip(cuts, cuts[1:]+[n])]


def split_overlap(previous, following, a, b):
    """Choose one common word boundary for both views of a seam."""
    from ..subtitle_rules.text_rules import content_exact
    seam = a[3] / RATE

    def near(result, window):
        for i, w in enumerate(result['words']):
            lo = window[0]/RATE + w['start']
            hi = window[0]/RATE + w['end']
            text = content_exact(w['text'])
            if text and lo < seam + .75 and hi > seam - .75:
                yield i, text, lo, hi, (lo+hi)*.5

    for result, window in ((previous, a), (following, b)):
        if not result['words'] and any(
                s['start']+window[0]/RATE < seam+.12 and s['end']+window[0]/RATE > seam-.12
                for s in result.get('segments', [])):
            raise ValueError('跨段句子缺少原生词时，请复核两段回执。')
    x, y = list(near(previous, a)), list(near(following, b))
    anchors = []
    for i, text, lo, hi, mid in x:
        for j, other, begin, end, centre in y:
            if text == other and min(hi, end) > max(lo, begin) and abs(mid-centre) <= .24:
                anchors.append((abs(mid-centre)*2 + abs((mid+centre)/2-seam), i, j))
    if anchors:
        _, i, j = min(anchors)
        return i+1, j+1
    if any(lo < seam+.12 and hi > seam-.12 for _, _, lo, hi, _ in x+y):
        raise ValueError('跨段语音冲突，请复核已保留的两段回执。')
    return None, None


def rows_for(result, window, index, total, bounds=(None, None)):
    from ..recognition.asr import _api_transcription_rows
    from ..recognition.speaker_evidence import scope_request_speakers
    from ..recognition.transcript_fidelity import transcript_spans
    start, end, left, right = [v / RATE for v in window]
    text = result['text']
    words = result.get('words', [])
    segments = result.get('segments') or result.get('sentences') or []
    if left != start or right != end:
        spans = transcript_spans(text, [w['text'] for w in words])
        if words and spans is not None:
            # Own token centres. Suppress only a matching seam whose actual
            # time also overlaps. Repeated speech outside that time survives.
            lo, hi = bounds
            keep = [i for i, w in enumerate(words)
                    if (i >= lo if lo is not None else left <= start+(w['start']+w['end'])/2)
                    and (i < hi if hi is not None else start+(w['start']+w['end'])/2 < right)]
            if not keep:
                return []
            a, b = keep[0], keep[-1]+1
            if keep != list(range(a, b)):
                raise ValueError('分段边界时间倒序，请复核。')
            at = lambda i: next((v[0] for v in spans[i:] if v), len(text))
            text = text[at(a) if a else 0:at(b)]
            words = words[a:b]
            segments = []
        elif any(v is not None for v in bounds):
            raise ValueError('词时与原文不匹配，无法自动跨段拼接。')
        elif text.strip():
            # Sentence-only evidence cannot justify chopping words in half.
            if not segments or any(s.get('timestamp_source') == 'request_bounds_coarse' for s in segments):
                raise ValueError('缺少跨段时间依据，已保留原始响应。')
            segments = [s for s in segments if left <= start+(s['start']+s['end'])/2 < right]
            text = ''.join(s['text'] for s in segments)
            words = []
    if not words and not segments and text.strip():
        raise ValueError('缺少转写时间戳。')
    payload = dict(text=text, segments=segments, words=words, timestamp_source='recording_native')
    rows = _api_transcription_rows(payload, dict(start=start, end=end))
    if any(row.get('speaker') is not None for row in rows):
        rows = scope_request_speakers(rows, index, total)
    return rows


def recognize(audio, endpoint, cache, request, progress, check, on_rows, event):
    import numpy as np
    from . import seed_standard, fun_flash, scribe_v3
    from .api_usage import call_payload
    validate(endpoint)
    key = endpoint['protocol']
    service = SERVICES[key]
    adapter = dict(seed_standard=seed_standard, fun_flash=fun_flash, scribe_v3=scribe_v3)[key]
    flash = key == 'fun_flash'
    parts = windows(audio, flash, check)
    language = endpoint.get('asr_request_language') or 'auto'
    terms = endpoint.get('recording_terms') or []
    speakers = service.speakers and endpoint.get('speaker_source') in ('native', 'filetrans')
    options = {}
    context = '' if endpoint.get('language_guard_repair') else endpoint.get('recording_context', '')
    if key == 'seed_standard':
        from .temp_audio_storage import oss_storage_from_settings
        credentials = tuple(request.get('storage_credentials') or ())
        if len(credentials) != 2 or not all(credentials):
            raise ValueError('Seed 标准版需要先配置私有 OSS。')
        options['storage'] = oss_storage_from_settings(request['settings'], credentials=credentials)
        terms = terms[:5000] if language == 'zh' else []
        options['context'] = context
        if endpoint.get('recording_app_id'):
            options['app_id'] = endpoint['recording_app_id']
    elif flash:
        options.update(url=service.url, context=context, record_usage=False)
        models = (request.get('settings') or {}).get('models') or {}
        if models.get('asr_vocabulary_model') == service.model and not endpoint.get('language_guard_repair'):
            options.update(vocabulary_id=models.get('asr_vocabulary_id'), vocabulary_model=service.model)
    else:
        terms = terms[:1000]
        options.update(numbers_format=endpoint.get('numbers_format'),
                       secondary_language_codes=endpoint.get('secondary_language_codes', ()))
    folder = Path(cache) / key
    folder.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def cancelled():
        check()
        return stop.is_set()

    def single(i):
        if cancelled():
            raise InterruptedError()
        a, b, _, _ = parts[i]
        pcm = np.rint(np.clip(np.asarray(audio[a:b]), -1, 1)*32767).astype('<i2')
        identity = [service.model, language, terms, speakers, endpoint['api_key'], endpoint.get('asr_request_generation'),
                    {k: v for k, v in options.items() if k != 'storage'}]
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode())
        digest.update(pcm)
        receipt = folder / (digest.hexdigest()+'.json')
        cached = receipt.exists() and bool(json.loads(receipt.read_text(encoding='utf8')).get('done'))
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp)/'audio.wav'
            with wave.open(str(path), 'wb') as f:
                f.setparams((1, 2, RATE, len(pcm), 'NONE', 'NONE'))
                f.writeframes(pcm.tobytes())
            if cancelled():
                raise InterruptedError()
            result = adapter.transcribe(wav=path, key=endpoint['api_key'], language=language,
                                         terms=terms, speakers=speakers, checkpoint=receipt,
                                         cancel=cancelled, **options)
        if not result.get('was_cached', cached):
            seconds = (b-a)/RATE
            if key == 'scribe_v3' and len(set(terms)) > 100:
                seconds = max(20, seconds)
            price = seconds/3600 * (.12 if key == 'seed_standard' else .24 if terms else .20)
            cost = result.get('estimated_cost') if flash else dict(known=True, currency='USD', low=price, high=price)
            if flash and not (cost or {}).get('known'):
                cost = dict(known=True, currency='CNY', low=seconds*.00022, high=seconds*.00022)
            event('api_usage', call_payload(stage='asr', provider=key, model=service.model,
                  request_mode=key, batch_index=i, estimated_cost=cost, usage=result.get('usage')))
        return result

    workers = min(4, max(1, request.get('workers', 1))) if flash else 1
    output = []
    progress('uploading', 0, len(parts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {i: pool.submit(single, i) for i in range(min(workers, len(parts)))}
        try:
            lower = None
            pending = None
            for i, window in enumerate(parts):
                check()
                result = pending if pending is not None else futures.pop(i).result()
                pending = None
                if i+workers < len(parts):
                    futures[i+workers] = pool.submit(single, i+workers)
                check()
                upper = next_lower = None
                if flash and i+1 < len(parts):
                    pending = futures.pop(i+1).result()
                    upper, next_lower = split_overlap(result, pending, window, parts[i+1])
                rows = rows_for(result, window, i, len(parts), (lower, upper))
                lower = next_lower
                on_rows(i, len(parts), rows)
                output.extend(rows)
                progress('completed' if i+1 == len(parts) else 'recognizing', i+1, len(parts))
        finally:
            stop.set()
    return output
