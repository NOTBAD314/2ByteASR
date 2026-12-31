"""Local voice activity on the exact edited audio graph, with reviewable cuts."""
from __future__ import annotations

import json
import re
import sys
import subprocess
import time
import wave
from pathlib import Path
from types import SimpleNamespace

from ..timeline.studio_clip_edit import merge_ranges, video_track_locked


def pause_candidates(speech, coverage, duration_ms, minimum_ms=1000, padding_ms=200):
    """Protect every detected voice, outer program edges, and intentional gaps."""
    speech = merge_ranges((max(0,a), min(duration_ms,b)) for a,b in speech)
    coverage = merge_ranges(coverage)
    candidates = []
    stats = {'speech_regions':len(speech), 'short_pauses':0, 'protected_pauses':0}
    # No speech is not proof that a whole game sequence is disposable.
    for left,right in zip(speech,speech[1:]):
        a,b = left[1],right[0]
        if b-a < minimum_ms:
            stats['short_pauses'] += 1
            continue
        for lo,hi in coverage:
            start,end = max(a,lo),min(b,hi)
            if end-start < minimum_ms:
                continue
            # Exactly one user-specified guard on each side.
            start += padding_ms
            end -= padding_ms
            if end-start < 250:
                stats['protected_pauses'] += 1
                continue
            candidates.append({'start_ms':start, 'end_ms':end, 'pause_ms':b-a,
                'reason':'本地人声检测：两段人声之间无持续人声；每侧保护已扣除',
                'confidence':'中 · 混合音轨无法区分主播与游戏台词'})
    return candidates,stats


def _sound_label(stream, a, b, *, continuous=False):
    """Bounded PCM observations only. An acoustic hint never authorizes a cut."""
    import numpy as np
    rate = stream.getframerate()
    frames = round((b-a)*rate/1000)
    length = min(frames, rate*2)
    if length < 320:
        return '混合声音未知'
    # Three short probes for long gaps. Never claim an unsampled span is silent.
    starts = sorted({0, (frames-length)//2, frames-length})
    if continuous and frames <= 30*rate:
        starts = sorted(set(range(0,frames-length,length)) | {frames-length})
    chunks = []
    for start in starts:
        stream.setpos(round(a*rate/1000)+start)
        x = np.frombuffer(stream.readframes(length), dtype='<i2')
        chunks.append(x[:len(x)//320*320].reshape(-1,320))
    samples = np.concatenate(chunks).astype('float32')/32768
    if not len(samples):
        return '混合声音未知'
    peak = np.abs(samples).max(axis=1)
    if peak.max() < .003:
        return '近静音' if frames <= 3*length else '抽样低音量'
    active = peak > max(.003, peak.max()*.1)
    if active.mean() < .24:
        return '疑似游戏音效'
    spectrum = np.abs(np.fft.rfft(samples[active] * np.hanning(320)))**2
    power = spectrum.sum(axis=1)
    tonal = spectrum.max(axis=1) / np.maximum(1e-9, power)
    dominant = np.argmax(spectrum,axis=1)
    if continuous:
        # A transient over an otherwise stable backing track may be a laugh
        # or an interjection. Do not treat it as a music-only transition.
        rms = np.sqrt(np.mean(samples**2,axis=1))
        if np.max(rms) > 4 * max(.001, np.median(rms)):
            return '混合声音未知'
    if np.median(tonal) > .22 and np.bincount(dominant).max() > .8*len(dominant):
        return '疑似背景音乐'
    # Sustained notes change pitch. Check local harmonic concentration
    # and spectral continuity within each probe, not a single dominant bin.
    if frames >= rate*3 and len(samples) >= 200 and active.mean() >= .8:
        blocks = samples[:len(samples)//2*2].reshape(-1,640)
        mag = np.abs(np.fft.rfft(blocks*np.hanning(640)))
        energy = np.sum(mag**2,axis=1)
        norm = mag/np.sqrt(np.maximum(energy[:,None],1e-12))
        continuity = (norm[:-1]*norm[1:]).sum(axis=1)
        concentration = np.partition(norm**2,-6,axis=1)[:,-6:].sum(axis=1)
        if (np.median(continuity) > .80 and np.mean(concentration) > .58
                and np.percentile(energy,95) < 7*np.median(energy)):
            return '疑似背景音乐'
    if b-a < 2200 and peak.max() > .3 and np.median(peak) > .05:
        return '疑似短促反应'
    return '混合声音未知'


def _summary(duration, captions, voices, stats, candidates):
    from .ai_rough_cut import _subtract_intervals
    gaps = _subtract_intervals([(0, duration)], captions)
    quiet = _subtract_intervals([(0, duration)], voices) if voices is not None else []
    stats.update(gap_count=len(gaps), gap_ms=sum(b-a for a,b in gaps),
                 longest_gap_ms=max((b-a for a,b in gaps), default=0),
                 longest_no_voice_ms=max((b-a for a,b in quiet), default=0) if voices is not None else None,
                 voice_ms=sum(b-a for a,b in voices) if voices is not None else None,
                 recommended_ms=sum(r['end_ms']-r['start_ms'] for r in candidates if not r.get('review')))
    voice = (f"人声 {stats['voice_ms']/1000:.1f} 秒，最长无人声 {stats['longest_no_voice_ms']/1000:.1f} 秒"
             if voices is not None else "未检测人声")
    return (f"分析 {duration/1000:.1f} 秒，{voice}。无字幕 {len(gaps)} 处共 {stats['gap_ms']/1000:.1f} 秒，"
            f"最长 {stats['longest_gap_ms']/1000:.1f} 秒。保护排除 {stats.get('protected_pauses',0)} 处，"
            f"过短 {stats.get('short_pauses',0)} 处，建议压缩 {stats['recommended_ms']/1000:.1f} 秒。")


def analyze_pause_regions(cues, speech, coverage, duration, minimum, padding, wav,
                          *, live=False, track='', check=lambda: None, policy='smart'):
    """Review the entire program on its edited clock, never bridge a missing picture."""
    from .ai_rough_cut import _subtract_intervals
    from .rough_cut_timeline import REACTION
    from .ai_rough_cut import BACKGROUND_SPEAKER_IDS
    cues = list(cues)
    def background(c):
        return getattr(c, "speaker_id", "") in BACKGROUND_SPEAKER_IDS
    captions = merge_ranges((c.start_ms, min(duration,c.end_ms)) for c in cues)
    foreground = [c for c in cues if not background(c)]
    transitions = sorted(c.end_ms for c in foreground if re.search(
        r"下一[张張页頁]|看下[一个個]|等[待下]加载|等[待下]讀條|等读条|切[换換]画面",c.text))
    voices = merge_ranges((a,min(duration,b)) for a,b in speech)
    # The live mode only surfaces unattributed voices for review. Overlapping
    # host captions, reactions and all known speech remain unselected.
    guards = merge_ranges((c.start_ms-350, c.end_ms+500) for c in cues if REACTION.search(c.text))
    gaps = _subtract_intervals([(0,duration)], captions)
    regions = []
    stats = dict(speech_regions=len(voices), protected_pauses=0, short_pauses=0)
    # Intersect with editable picture coverage and split by voice evidence.
    bounds = [(a,b) for a,b in merge_ranges(coverage) if b>a]
    playable = _subtract_intervals(gaps, _subtract_intervals([(0,duration)],bounds))
    safe = _subtract_intervals(playable, guards)
    stats['protected_pauses'] += len(_subtract_intervals(playable, safe))
    silent = _subtract_intervals(safe, voices)
    unmatched = _subtract_intervals(safe, silent)
    voice_spans = set(unmatched)
    if not live:
        stats['protected_pauses'] += len(unmatched)
    if policy == "gaps":
        for a,b in safe:
            if b-a >= minimum and b-a-2*padding >= 250:
                regions.append(dict(start_ms=a+padding,end_ms=b-padding,pause_ms=b-a,
                    reason="仅依据字幕空白，未验证声音", review=True, audio_type="声音未知",
                    confidence="待确认 · 字幕空白"))
            else:
                stats["short_pauses"] += 1
        return regions, stats, _summary(duration,captions,None,stats,regions), []
    if policy == "host":
        # Only explicit GAME_BACKGROUND labels may relax subtitle protection.
        # Subtract foreground first, including overlapping or interrupted speech.
        others = merge_ranges((c.start_ms,c.end_ms) for c in cues if background(c))
        host = merge_ranges((c.start_ms,c.end_ms) for c in foreground)
        covered = _subtract_intervals(others,_subtract_intervals([(0,duration)],bounds))
        for a,b in _subtract_intervals(covered,merge_ranges([*host,*guards])):
            if b-a >= minimum and b-a-2*padding >= 250:
                regions.append(dict(start_ms=a+padding,end_ms=b-padding,pause_ms=b-a,
                    reason="已有背景说话人标签，无法分离混音，请试听", review=True, has_voice=True,
                    audio_type="已标注背景人声",confidence="待确认 · 已标注背景人声"))
    with wave.open(str(wav), 'rb') as stream:
        for a,b in sorted(silent + (unmatched if live else [])):
            check()
            if b-a < minimum:
                stats['short_pauses'] += 1
                continue
            start, end = a+padding, b-padding
            if end-start < 250:
                stats['protected_pauses'] += 1
                continue
            has_voice = (a,b) in voice_spans
            label = _sound_label(stream,a,b,continuous=policy == "compress")
            if has_voice:
                label = ("疑似背景音乐，人声检测冲突" if label == "疑似背景音乐" else
                         "疑似漏识别人声" if track else "疑似背景人声或漏识别")
            edge = not voices or a == 0 or b == duration
            review = has_voice or bool(track) or edge or label != '近静音'
            reason = ("检测到无字幕人声，可能是主播或游戏对话" if has_voice else
                      "指定轨未检出人声，其他音轨仍可能有发言" if track else "本地检测未发现持续人声")
            transition = False
            if (policy == "compress" and not track and not has_voice and not edge
                    and label == "疑似背景音乐" and 4000 <= b-a <= 30000
                    and any(0 <= a-endpoint <= 1100 for endpoint in transitions)):
                # Require an explicit transition, bounded energy, no detected
                # voice and no subtitle. Leave both sides for the edit.
                transition = True
                review = False
                start, end = a+max(1200,padding), b-max(1200,padding)
                reason = "翻页或等待提示后未检出人声，配乐可压缩，请试听"
            regions.append(dict(start_ms=start, end_ms=end, pause_ms=b-a, reason=reason, transition=transition,
                                review=review, audio_type=label, has_voice=has_voice,
                                confidence=('待确认 · ' if review else '建议压缩 · ') + label))
    regions.sort(key=lambda r:r["start_ms"])
    diagnostic = _summary(duration, captions, voices, stats, regions)
    if policy == "host" and not any(background(c) for c in cues):
        diagnostic += " 未标注背景说话人，按全部人声保护。"
    if not bounds:
        diagnostic += ' 没有可编辑的画面轨。'
    elif not regions and voices:
        diagnostic += ' 当前条件下没有可压缩停顿。'
    elif not voices:
        diagnostic += ' 未检出人声，请先试听。'
    return regions, stats, diagnostic, voices


def _check_cancel(request):
    if request is not None and request.is_cancelled:
        raise RuntimeError('检测已取消')


def _wait_process(command, work, name, request, poll):
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    with (work/(name+'.log')).open('w',encoding='utf8') as log:
        process = popen_hidden_subprocess(command, purpose='studio local speech pauses',
            stdout=log, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                _check_cancel(request)
                poll()
                time.sleep(.15)
            if process.returncode:
                detail = (work/(name+'.log')).read_text('utf8',errors='replace')[-900:]
                raise RuntimeError(f'{name}失败：{detail}')
            poll()
        finally:
            if process.poll() is None:
                stop_process_tree(process)


def _render_audio(snapshot, work, ffmpeg, request, progress):
    from ..exports.audio_export import audio_mix_arguments
    total = snapshot['duration_ms']/1000
    job = SimpleNamespace(start_seconds=0, duration_seconds=total,
                          video_graph={'duration_ms':snapshot['duration_ms']})
    args = audio_mix_arguments(str(ffmpeg), job, snapshot['audio_graph']['segments'])
    if args == ['-an']:
        raise ValueError('当前范围没有可分析音频')
    wav = work/'timeline.wav'
    progress_file = work/'decode-progress.txt'
    command = [str(ffmpeg),'-hide_banner','-nostdin','-y','-f','lavfi','-i',
        f'anullsrc=r=16000:cl=mono:d={total:.6f}',*args,'-t',f'{total:.6f}',
        '-ac','1','-ar','16000','-c:a','pcm_s16le','-progress',str(progress_file),str(wav)]
    (work/'decode-command.json').write_text(json.dumps(command,ensure_ascii=False),'utf8')
    def poll():
        if progress_file.exists():
            values=[line.split('=',1)[1] for line in progress_file.read_text(errors='replace').splitlines() if line.startswith('out_time_us=')]
            if values:
                progress('解码当前时间轴音频',min(total,max(0,int(values[-1])/1e6)),total)
    _wait_process(command,work,'audio-read',request,poll)
    with wave.open(str(wav),'rb') as stream:
        if abs(stream.getnframes()-round(total*16000)) > 1:
            raise RuntimeError('音轨读取失败：解码长度与当前时间轴不一致')
    return wav


def analyze_speech_pauses(project, work, *, mode='smart', minimum_s=1.0, padding_s=.2,
                          audio_track_id='', request=None, progress=lambda *args: None,
                          host_reference=None, audio_cache=None, locked_auditions=False, stretches=''):
    """Project is a detached snapshot; original files and settings are read-only.

    ``locked_auditions``: look at the locked picture tracks as well. A locked track says what may not be cut now,
    not what is worth cutting; whoever applies the result asks ``check_rough_cut``.
    ``stretches``: the strength (``cut_stretches.POLICIES``) for the long stretches without a caption, '' for none."""
    from ..recognition.recognition_input import _digest, _graph_sources
    from ..playback.audio_graph import capture_audio_graph
    from ..runtime_paths import detect_install_root, resolve_model_dir
    from ..system.runtime_registry import resolve_runtime_python
    from ..timeline.studio_edit_sequence import projected_cues, sequence_of, timeline_duration_ms
    started=time.monotonic()
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    if mode == 'gaps':
        snapshot = dict(duration_ms=timeline_duration_ms(project), fingerprint=None)
    else:
        # Same v2 identity as recognition_input, without a second deep copy and
        # serialization of the detached project's full recognition evidence.
        graph = capture_audio_graph(project)
        snapshot = dict(version=2,duration_ms=timeline_duration_ms(project),audio_graph=graph,
                        sequence=sequence_of(project).to_dict(),sources=_graph_sources(graph))
        snapshot['fingerprint'] = _digest(snapshot)
    if mode != 'gaps' and audio_track_id:
        snapshot['audio_graph']['segments']=[s for s in snapshot['audio_graph']['segments'] if s['audio_track_id']==audio_track_id]
    if mode != 'gaps' and not snapshot['audio_graph']['segments']:
        raise ValueError('当前范围没有可分析音频；检查目标音轨、静音与独听状态')
    root=detect_install_root()
    use_vad = mode in ('smart', 'live', 'host', 'compress')
    if use_vad:
        model=resolve_model_dir('FireRedVAD')
        python=resolve_runtime_python('main',register=False)
        worker=root/'workers/firered_vad_worker.py'
        if not worker.is_file():worker=root/'firered_vad_worker.py'
        source_worker = Path(__file__).resolve().parents[2]/'firered_vad_worker.py'
        if not getattr(sys,'frozen',False) and source_worker.is_file():
            worker = source_worker
        if not (model/'VAD/model.pth.tar').is_file() or not python or not worker.is_file():
            raise RuntimeError('模型未准备好：智能口播需要本地 FireRedVAD 和主运行库；可到模型工坊准备，或手动选择“仅静音”。不会自动启动 MOSS 或云端识别。')
    progress('准备当前时间轴音频',0,snapshot['duration_ms']/1000)
    from ..system.platform_media import ffmpeg_tool
    from .studio_host_audio import file_stamp, host_analysis
    cache = audio_cache if audio_cache is not None else {}
    hit = False
    if use_vad:
        key = (snapshot['fingerprint'], audio_track_id, file_stamp(model/'VAD/model.pth.tar'),
               file_stamp(worker), file_stamp(ffmpeg_tool()))
        if cache.get('key') == key:
            try:
                wav = Path(cache['wav'][0])
                hit = file_stamp(wav) == cache['wav']
            except OSError:
                pass
    if not hit:
        wav = '' if mode == 'gaps' else _render_audio(snapshot,work,ffmpeg_tool(),request,progress)
    _check_cancel(request)
    duration=snapshot['duration_ms']
    coverage=merge_ranges((c.timeline_in_ms,c.timeline_out_ms) for t in project.video_tracks
                          if (locked_auditions or not video_track_locked(project,t)) and t.enabled
                          for c in t.clips if c.enabled)
    cues = projected_cues(project)
    voices = []
    host_evidence, long_gaps = [], []
    if use_vad and not hit:
        progress_file=work/'vad-progress.json'
        result_file=work/'voice-regions.json'
        def poll():
            if progress_file.exists():
                try:
                    data=json.loads(progress_file.read_text('utf8'))
                    progress('本地人声活动检测',data['processed_seconds'],data['total_seconds'])
                except (OSError,ValueError,KeyError):
                    pass  # Progress is advisory; the final result is mandatory.
        progress('准备本地 FireRedVAD',0,duration/1000)
        _wait_process([python,'-I','-u',str(worker),'--wav',str(wav),'--model-dir',str(model/'VAD'),
            '--output',str(result_file),'--chunk-seconds','30','--speech-padding-frames','0',
            '--progress-file',str(progress_file)],work,'voice-detect',request,poll)
        detected=json.loads(result_file.read_text('utf8'))
    if use_vad:
        if hit:
            progress('复用当前混音与人声检测',duration/1000,duration/1000)
            detected = cache['detected']
        from ..recognition.vad import decode
        detected_regions=decode(detected)
        if not hit:
            cache.clear()
            cache.update(key=key,wav=file_stamp(wav),detected=detected,local={})
        speech=[(round(s['start']*1000),round(s['end']*1000)) for s in detected_regions]
        candidates,stats,diagnostic,voices = analyze_pause_regions(
            cues, speech, coverage, duration, round(minimum_s*1000), round(padding_s*1000), wav,
            live=mode=='live' and not audio_track_id, track=audio_track_id, check=lambda:_check_cancel(request), policy=mode)
        host_evidence, long_gaps, note = host_analysis(
            cues, voices, duration, wav, host_reference or {}, audio_track_id,
            cache['local'], lambda:_check_cancel(request), progress)
        review = [span for gap in long_gaps for span in gap["review_ms"]]
        for item in candidates:
            a,b = item["start_ms"], item["end_ms"]
            if mode in ("live","host") and not item.get("has_voice"):
                for x,y in review:
                    if min(b,y) - max(a,x) >= 250:
                        item.update(start_ms=max(a,x),end_ms=min(b,y),review=True,
                                    confidence="待确认 · 配乐中段",
                                    reason="配乐连续，未检出持续人声。已避开两端，需试听确认画面及背景声音")
                        break
            if any(x<b and y>a and label in ("无字幕疑似主播","疑似主播反应","高相似主播发言","已确认主播发言")
                   for x,y,label in host_evidence):
                item.update(review=True,transition=False,confidence="待确认 · 可能有主播声音",
                            reason="主播参考或短促反应与此处重叠，需试听")
        if host_evidence:
            diagnostic = _summary(duration,merge_ranges((c.start_ms,c.end_ms) for c in cues),voices,stats,candidates)
            diagnostic += f" 已检查 {len(long_gaps)} 处长空白。" + note
            if review:
                diagnostic += f" 配乐中段 {sum(b-a for a,b in review)/1000:.1f} 秒待复核。"
            if not coverage:
                diagnostic += " 没有可编辑的画面轨，仅供试听。"
    elif mode == 'gaps':
        candidates,stats,diagnostic,voices = analyze_pause_regions(
            cues, [], coverage, duration, round(minimum_s*1000), round(padding_s*1000), wav, policy=mode)
    else:
        from .studio_autocut import compute_silence_ranges_wav
        progress('检测低音量区间',duration/1000,duration/1000)
        ranges=compute_silence_ranges_wav(wav,min_silence_s=minimum_s,padding_s=padding_s,
                                        check=lambda:_check_cancel(request))
        candidates=[{'start_ms':max(a,lo),'end_ms':min(b,hi),'reason':'仅静音：自适应低能量检测（不等于无口播）',
            'confidence':'低 · 仅按音量'} for a,b in ranges for lo,hi in coverage if min(b,hi)-max(a,lo)>=250]
        stats={}
        diagnostic=_summary(duration, merge_ranges((c.start_ms,c.end_ms) for c in cues),None,stats,candidates)
        if not candidates:
            diagnostic += ' 没有检出符合阈值的低音量停顿。'
    _check_cancel(request)
    found = []
    if stretches and mode != 'gaps':
        from . import cut_stretches
        progress('分析没有字幕的长段',0,duration/1000)
        found = cut_stretches.find(cues, voices if use_vad else None, duration, wav, coverage, level=stretches,
            minimum_ms=round(minimum_s*1000), padding_ms=round(padding_s*1000),
            partial=bool(audio_track_id), host_evidence=host_evidence,
            stem=cut_stretches.separated_voice(project,ffmpeg_tool()), picture=cut_stretches.picture_jump(project,ffmpeg_tool()),
            check=lambda:_check_cancel(request),
            say=lambda share:progress('分析没有字幕的长段',share*duration/1000,duration/1000))
    linked_audio={g.audio_track_id for g in project.av_track_groups if g.linked}
    fixed_end=max([c.timeline_out_ms for t in project.video_tracks if video_track_locked(project,t) for c in t.clips]
        + [c.timeline_out_ms for t in project.audio_tracks for c in t.clips
           if t.id not in linked_audio or not c.linked_video_clip_id]+[0])
    editable_end=max((hi for lo,hi in coverage),default=0)
    from ..recognition.vad import receipt
    execution=detected['execution'] if use_vad else receipt('lightweight_vad','lightweight_vad',duration/1000)
    if mode == 'gaps':
        execution = receipt('subtitle_gaps','subtitle_gaps',duration/1000)
    result={'vad_execution':execution,'mode':mode,'candidates':candidates,'stats':stats,'diagnostic':diagnostic,
        'duration_ms':duration,'removed_ms':stats['recommended_ms'], 'voices':voices,
        'fixed_end_ms':fixed_end,'editable_end_ms':editable_end,
        'elapsed_seconds':round(time.monotonic()-started,3),'audio_track_id':audio_track_id,
        'audio_path':str(wav),'work_dir':str(work), 'fingerprint':snapshot['fingerprint'],
        'host_evidence':host_evidence,'long_gaps':long_gaps,'audio_cache_hit':hit,'stretches':found}
    (work/'analysis.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    return result


def make_seam_preview(audio_path, start_ms, end_ms):
    """Save original edges, a 0.6s separator, then the actual proposed join."""
    import numpy as np
    path=Path(audio_path)
    with wave.open(str(path),'rb') as wav:
        rate=wav.getframerate()
        if wav.getnchannels()!=1 or wav.getsampwidth()!=2:
            raise ValueError('试听需要单声道 PCM16')
        def read(a,b):
            lo,hi=max(0,round(a*rate/1000)),min(wav.getnframes(),round(b*rate/1000))
            wav.setpos(lo)
            return np.frombuffer(wav.readframes(max(0,hi-lo)),dtype='<i2').copy()
        original=read(start_ms-1200,end_ms+1200)
        joined=np.concatenate((read(start_ms-1200,start_ms),read(end_ms,end_ms+1200)))
        samples=np.concatenate((original,np.zeros(round(.6*rate),dtype='<i2'),joined))
    target=path.with_name(f'seam-{start_ms}-{end_ms}.wav')
    with wave.open(str(target),'wb') as wav:
        wav.setparams((1,2,rate,0,'NONE','not compressed'))
        wav.writeframes(samples.astype('<i2').tobytes())
    return target
