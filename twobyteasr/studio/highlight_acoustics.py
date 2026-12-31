"""Bounded local sound review for highlights; no edits or service calls."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import wave

from .highlight_semantics import sample_indices

RATE = 16000
EMOTIONS = {'HAPPY': '开心', 'SAD': '悲伤', 'ANGRY': '生气', 'SURPRISED': '惊讶',
            'FEARFUL': '恐惧', 'DISGUSTED': '厌恶', 'NEUTRAL': '中性', 'EMO_UNKNOWN': '未知'}
EVENTS = {'Laughter': '笑声', 'Applause': '掌声', 'Speech': '语音',
          'BGM': '背景音乐', 'Music': '音乐', 'Cry': '哭声', 'Cough': '咳嗽'}


def tags(raw):
    # Read the worker's control prefix only. Neither the transcript nor text
    # resembling a control code inside it can become an event or leave here.
    prefix = re.match(r'^(?:<\|[A-Za-z0-9_]+\|>)+', raw.strip())
    labels = re.findall(r'<\|([A-Za-z0-9_]+)\|>', prefix[0]) if prefix else []
    return (next((EMOTIONS[x] for x in labels if x in EMOTIONS), '未知'),
            next((EVENTS[x] for x in labels if x in EVENTS), '未知'))


def pulse_pattern(pcm):
    """Detect rhythmic, voiced bursts and clusters of broadband impacts.

    These are acoustic descriptions, not verified sound classes. A short
    isolated transient, steady tone or flat noise is insufficient.
    """
    import numpy as np
    samples = np.asarray(pcm, dtype=np.float64)
    n = len(samples)//320
    if n < 30 or not np.isfinite(samples).all():
        return ''
    # Silence surrounding a short event must not drive the upper quantile
    # to zero. Overlap longer buffers at the same scale as a reviewed cue.
    if n > 200:
        for start in range(0, len(samples), 2*RATE):
            hit = pulse_pattern(samples[start:start+4*RATE])
            if hit:
                return hit
        return ''
    frames = samples[:n*320].reshape(n,320)
    frames = frames-frames.mean(axis=1,keepdims=True)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    floor, high = np.percentile(rms,[15,90])
    if high < max(.0015, floor*2.2):
        return ''
    active = rms > max(floor*1.8, high*.36)
    edges = np.flatnonzero(np.diff(active,prepend=False,append=False)).reshape(-1,2)
    onsets, profiles = [], []
    for start,end in edges:
        if not 3 <= end-start <= 10:
            continue
        x = frames[start+np.argmax(rms[start:end])]
        corr = np.correlate(x,x,'full')[319:]
        if corr[36:145].max() > .40*corr[0]:
            # Consecutive syllables often share a rhythm but change vowels.
            # Require a similar spectral envelope and reject single-note beeps.
            spectrum = np.abs(np.fft.rfft(frames[start:end]*np.hanning(320),axis=1))[:,1:].sum(axis=0)
            if np.partition(spectrum, -3)[-3:].sum() > .88*spectrum.sum():
                continue
            bands = np.add.reduceat(spectrum,[0,6,13,21,33,55,79])
            profiles.append(bands/np.linalg.norm(bands))
            onsets.append(start)
    for i in range(len(onsets)-3):
        delta = np.diff(onsets[i:i+4])
        if min(delta)>=6 and max(delta)<=17 and max(delta)-min(delta)<=5:
            block = np.array(profiles[i:i+4])
            if (block @ block.T).min() >= .92:
                return '疑似连笑节奏（连续短促有声脉冲）'
    spectrum = np.abs(np.fft.rfft(frames*np.hanning(320),axis=1))[:,1:]+1e-10
    flatness = np.exp(np.log(spectrum).mean(axis=1))/spectrum.mean(axis=1)
    attacks = np.flatnonzero(active & (flatness>.65) & (rms>np.r_[0.,rms[:-1]]*1.65))
    if len(attacks)>=8 and attacks[-1]-attacks[0]>=28 and np.median(flatness[active])>.65:
        return '疑似掌声（密集宽频冲击）'
    return ''


class _NoAudioStream(RuntimeError):
    """The requested first audio stream is absent in this recording."""


def _run(command, cwd, env, deadline, checkpoint, pct):
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    process = popen_hidden_subprocess(command, purpose='highlight offline analysis',
            env=env, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, own_process_tree=True)
    try:
        while True:
            try:
                data, error = process.communicate(timeout=.35)
                if process.returncode:
                    # A map mismatch is definitive for the source, unlike a
                    # corrupt or timed-out window. Never persist raw diagnostics.
                    if ('0:a:0' in command and isinstance(error,bytes)
                            and b'0:a:0' in error and b'matches no streams' in error.lower()):
                        raise _NoAudioStream('原片没有音轨')
                    raise RuntimeError('本地声音工具退出异常')
                return data
            except subprocess.TimeoutExpired:
                checkpoint('正在本地核对声音',pct)
                if time.monotonic()>=deadline:
                    raise TimeoutError('声音复核超时')
    finally:
        if process.poll() is None:
            stop_process_tree(process)


def _sensevoice(folder, jobs, model, checkpoint):
    from ..system.processes import external_python_environment
    from ..runtime_paths import get_runtime_paths
    runtime = sys.executable
    root = Path(__file__).resolve().parents[2]
    if getattr(sys,'frozen',False):
        from ..system.runtime_registry import main_worker_python
        runtime = main_worker_python()
        root = get_runtime_paths().install_root
    worker = root/'sensevoice_worker.py'
    if not worker.is_file():
        raise FileNotFoundError('SenseVoice worker')
    output, manifest = folder/'results.json',folder/'jobs.json'
    manifest.write_text(json.dumps({'language':'auto','jobs':jobs}),encoding='utf8')
    env = external_python_environment()
    env.update(HF_HUB_OFFLINE='1',MODELSCOPE_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
               PYTHONDONTWRITEBYTECODE='1',CUDA_VISIBLE_DEVICES='-1',OMP_NUM_THREADS='2',
               MKL_NUM_THREADS='2')
    cmd = [runtime,'-B','-X','utf8',str(worker),'--model-key','sensevoice',
           '--model-dir',str(model),'--manifest',str(manifest),'--output',str(output),
           '--diagnostics-dir',str(folder/'diagnostics')]
    _run(cmd,folder,env,time.monotonic()+75,checkpoint,51)
    rows = json.loads(output.read_text(encoding='utf8'))['results']
    ids = [j['segment_id'] for j in jobs]
    if (not isinstance(rows,list) or len(rows)!=len(ids)
            or any(not isinstance(r,dict) or type(r.get('segment_id')) is not int
                   or not isinstance(r.get('text'),str) for r in rows)
            or sorted(r['segment_id'] for r in rows)!=sorted(ids)):
        raise ValueError('声音窗口编号不匹配')
    return {r['segment_id']:tags(r['text']) for r in rows}


def review_priorities(cues, peaks, episodes, matches, rejected):
    """Shortlist onsets (including soft, sustained ones) before spatial coverage.

    The waveform only steers sampling. A single spike cannot count as laughter.
    Prefer the response itself over an earlier lead-in. Keep a small verification
    sample of otherwise uninteresting peaks so failed filters are observable.
    """
    from bisect import bisect_left
    from statistics import median
    from .highlight_quality import FILLER, clean

    times = [t for t,_ in peaks]
    scores = {}
    for i,c in enumerate(cues):
        if c.end_ms-c.start_ms < 250:
            continue
        a = bisect_left(times,c.start_ms-249)
        b = bisect_left(times,min(c.end_ms,c.start_ms+4000))
        points = [amp for _,amp in peaks[a:b]]
        floor = median([amp for _,amp in peaks[max(0,a-12):a]] or [0.])
        active = sum(x > max(.002, floor*1.35) for x in points)
        rank = 0.
        if active >= 2:
            rank = 2. + min(active,6)/10
        if i in matches:
            rank += 1.8
        if i in episodes:
            rank += 1. + episodes[i].score
        if i-1 in episodes and FILLER.fullmatch(clean(c.text)):
            rank += 1.7
        if i in rejected:
            rank *= .24
        if rank:
            scores[i] = rank
    ranked = sorted(scores,key=lambda i:(-scores[i],cues[i].start_ms))
    if len(ranked)<=12:
        return ranked
    # Do not spend an entire long broadcast's budget in the first noisy
    # chapter. Select the best actual opportunity in each active eighth.
    stop = max(1,cues[-1].end_ms)
    diverse = {}
    for i in ranked:
        if scores[i]>=1.:
            diverse.setdefault(min(7,8*cues[i].start_ms//stop),i)
    return list(dict.fromkeys([*diverse.values(),*ranked]))


def review(project, matches, checkpoint, priorities=()):
    """Decode at most 12 four-second source windows, in the analysis worker."""
    from ..media.vocal_studio_bridge import media_tool
    from ..runtime_paths import resolve_model_dir
    import numpy as np
    ids = sample_indices(project.cues,matches,priorities=priorities)
    info = dict(checked=0, eligible=len(project.cues), selected=len(ids), emotions={}, events={},
                model='未运行', note='', patterns=0, classified=0, audible=0, windows=[])
    if not ids:
        info['note']='没有可定位的对白'
        return {},info
    path = Path(project.media.path)
    if ("://" in str(project.media.path) or str(project.media.path).replace("\\","/").startswith("//")
            or not path.is_file()):
        info['note']='本地原片不可读'
        return {},info
    source = path.resolve()
    stamp = source.stat()
    ffmpeg = media_tool('ffmpeg')
    deadline = time.monotonic()+30
    evidence = {}
    with TemporaryDirectory(prefix='highlight-audio-') as temporary:
        folder = Path(temporary)
        jobs = []
        for slot,i in enumerate(ids):
            pct = 44+round(6*slot/len(ids))
            checkpoint('正在核对原片声音',pct)
            cue = project.cues[i]
            row = dict(start_ms=int(cue.start_ms), end_ms=int(cue.end_ms), state="not_read")
            info["windows"].append(row)
            if time.monotonic()>=deadline:
                row["state"] = "timeout"
                info['note']='声音抽样超时'
                break
            start = int(cue.start_ms)
            end = min(int(cue.end_ms),start+4000,int(project.media.duration_ms))
            row["end_ms"] = end
            if end-start<250:
                row["state"] = "too_short"
                continue
            cmd = [ffmpeg,'-nostdin','-v','error','-protocol_whitelist','file,pipe','-ss',f'{start/1000:.3f}',
                   '-i',str(source),'-map','0:a:0','-t',f'{(end-start)/1000:.3f}',
                   '-ac','1','-ar',str(RATE),'-f','s16le','pipe:1']
            try:
                raw = _run(cmd,folder,None,deadline,checkpoint,pct)
            except _NoAudioStream:
                if info['checked']:
                    row['state'] = 'decode_failed'
                    info['note'] = '部分声音窗口无法读取'
                    continue
                info['note'] = '原片没有音轨，保留字幕和其他线索'
                row['state'] = 'no_track'
                for rest in ids[slot+1:]:
                    later = project.cues[rest]
                    info['windows'].append(dict(start_ms=int(later.start_ms),state='no_track',
                        end_ms=min(int(later.end_ms),int(later.start_ms)+4000,int(project.media.duration_ms))))
                break
            except (OSError,RuntimeError,TimeoutError):
                checkpoint('正在保留可用声音窗口',pct)
                row['state'] = 'decode_failed'
                info['note']='部分声音窗口无法读取'
                continue
            if len(raw)<8000 or len(raw)%2 or len(raw) < (end-start-60)*RATE*2//1000:
                row['state'] = 'too_short'
                info['note']='部分声音窗口过短'
                continue
            samples = np.frombuffer(raw,'<i2')/32768.
            pattern = pulse_pattern(samples)
            info['checked'] += 1
            info['patterns'] += int(bool(pattern))
            voiced = bool(np.max(np.abs(samples)) >= .001)
            # A sustained, non-tonal burst is weak corroboration only. It is not
            # a sound class. A single impulse or a loud test tone is insufficient.
            cells = samples[:len(samples)//320*320].reshape(-1,320)
            energy = np.sqrt(np.mean(cells**2,axis=1))
            active = energy > max(.002, float(energy.max())*.21)
            texture = False
            if 8 <= active.sum() <= len(active)*.68:
                magnitude = np.abs(np.fft.rfft(cells[active]*np.hanning(320),axis=1))[:,1:]+1.e-9
                texture = bool(np.median(np.exp(np.log(magnitude).mean(axis=1))/magnitude.mean(axis=1))>.55)
            row.update(state='decoded' if voiced else 'silent', duration_ms=round(len(samples)/RATE*1000),
                       pattern=pattern, broadband=texture)
            evidence[i] = dict(start=start,end=end,pattern=pattern,emotion='',event='',
                               broadband=texture, audible=voiced)
            if not voiced:
                continue
            target = folder/f'{i}.wav'
            with wave.open(str(target),'wb') as f:
                f.setparams((1,2,RATE,0,'NONE','not compressed'))
                f.writeframes(raw)
            jobs.append(dict(path=str(target),segment_id=i,start=start/1000,end=end/1000))
            info['audible'] += 1
        if not info['checked'] and all(r['state'] in ('too_short','decode_failed') for r in info['windows']):
            info['note'] = ('全部声音窗口过短' if all(r['state']=='too_short' for r in info['windows'])
                            else '全部声音窗口未能读出完整音频')
        elif info['checked']==len(ids) and not info['audible']:
            info['note'] = '已解码的窗口均为静音'
        try:
            explicit = os.environ.get('2BYTEASR_SENSEVOICE_DIR','').strip()
            model = Path(explicit) if explicit else resolve_model_dir('SenseVoiceSmall')
            if not (model/'configuration.json').is_file() or not (model/'model.pt').is_file():
                info['model']='未安装'
            elif not jobs:
                info['model']='无可用声音'
            else:
                checkpoint('正在离线分析情绪与事件',51)
                labels = _sensevoice(folder,jobs,model.resolve(),checkpoint)
                for i,(emotion,event) in labels.items():
                    evidence[i].update(emotion=emotion,event=event)
                info['classified'] = len(labels)
                for i, row in zip(ids, info['windows']):
                    if i in labels:
                        row['emotion'],row['event'] = labels[i]
                info['model']=f'已分析 {len(labels)} 窗'
                info['emotions']=dict(Counter(e for e,_ in labels.values()))
                info['events']=dict(Counter(e for _,e in labels.values()))
        except TimeoutError:
            info['model']='超时，保留本地特征'
        except Exception:
            checkpoint('正在保留声音特征',52)
            info['model']='不可用，保留本地特征'
        checkpoint('正在核对原片身份',53)
        now = source.stat()
        if (stamp.st_size,stamp.st_mtime_ns)!=(now.st_size,now.st_mtime_ns):
            raise ValueError('分析中原片已更换')
    return evidence, info
