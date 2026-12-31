"""Source-clock highlight evidence. Never retime a quotation or infer a visual event."""
from bisect import bisect_left, bisect_right
from collections import defaultdict, deque, OrderedDict
from copy import copy
from statistics import median
from pathlib import Path
import re

from .highlight_quality import SETUP, TURN, ROUTINE, FILLER, clean
from .highlight_evidence import comment_key

EXPECT = re.compile(r'以為|說好|只要|保證|本來|要是|絕對|應該|明明')
CHANGE = re.compile(r'結果|卻|沒想到|原來|竟然|居然|才發現|反轉|輸了|翻車')


# Procedural bookends plus an incidental sound lack a narrative turn.
INSTRUCTION = re.compile(r'^(?:大家|我们|我們|请|請|先把|首先|现在|現在|接下来|接下來|第一步|let.s|first\b)', re.I)
RESUME = re.compile(r'^(?:继续|繼續|下一[步页頁]|接下[来來]|然后|然後|回到|再把|再点|再點|next\b|continue\b)', re.I)


def waveform_snapshot(cache):
    # Keep the publication and its leases alive, isolate mutable tile state.
    view = copy(cache)
    view._owner = cache
    view._tiles = OrderedDict()
    view._maps = {}
    view.stats = dict(cache.stats)
    return view


def read_peaks(cache, project, checkpoint):
    import numpy as np
    from ..media.danmaku_binding import normalized_source
    if cache is None:
        return [], '无源波形缓存'
    meta = cache.metadata
    if (meta.incomplete or meta.audio_stream != 0 or
            normalized_source(meta.source_path) != normalized_source(project.media.path)):
        return [], '波形未完成或来源不符'
    # Relinking to a new recording at the same path retains the asset id.
    if hasattr(meta, 'source_size') and hasattr(meta, 'source_mtime_ns'):
        source = Path(meta.source_path)
        stat = source.stat()
        if (stat.st_size, stat.st_mtime_ns) != (meta.source_size, meta.source_mtime_ns):
            return [], '素材已改变，忽略旧波形'
    peaks = []
    read = 0
    duration = int(project.media.duration_ms or 0)
    for start in range(0, duration, 60000):
        checkpoint('正在核对源音频波形', 25 + int(12 * start / duration))
        end = min(duration, start + 60000)
        level, pairs = cache.read_window(start, end, 600)
        step = level.milliseconds_per_frame
        if step > 500:
            return [], '波形精度不足'
        origin = cache.window_first_ms(level, start)
        if (not np.isfinite(step) or step <= 0 or not np.isfinite(origin)
                or pairs.ndim != 2 or pairs.shape[1] != 2 or not np.isfinite(pairs).all()):
            return [], '波形数据损坏，未使用音频'
        values = np.abs(pairs).max(axis=1)
        times = origin + step * np.arange(len(values))
        buckets = np.zeros(240)
        valid = (times >= start) & (times < end)
        read += int(valid.sum())
        np.maximum.at(buckets, ((times[valid]-start)//250).astype(int), values[valid])
        peaks.extend((start+i*250, float(x)) for i, x in enumerate(buckets) if start+i*250 < end)
    if not read:
        return [], '源音轨无有效波形'
    return peaks, ''


def checked_peaks(raw, duration):
    """Reject malformed or cross-clock direct inputs just like a damaged cache."""
    from math import isfinite
    result = []
    try:
        for ms,value in raw:
            if (type(ms) is not int or ms<0 or (duration and ms>=duration)
                    or (result and ms<=result[-1][0]) or not isfinite(value) or value<0):
                raise ValueError
            result.append((ms,float(value)))
    except (ValueError,OverflowError,TypeError):
        return [], "源波形时间或数值异常，已忽略"
    return result, "" if result else "无波形数据"


def bursts(peaks):
    # Two adjacent elevated bins reject isolated clicks. No laughter classifier.
    result = []
    for i in range(8, len(peaks)-1):
        t, v = peaks[i]
        if result and t-result[-1] < 2500:
            continue
        floor = median(x for _, x in peaks[max(0, i-24):i])
        if 0 < peaks[i+1][0]-t <= 500 and min(v, peaks[i+1][1]) >= max(.15, floor*2.4):
            result.append(t)
    return result


def thin(document):
    if not document:
        return None
    recent = defaultdict(deque)
    result = copy(document)
    result.events = []
    for e in document.events:
        q = recent[comment_key(e.text)]
        while q and e.time_ms-q[0] >= 10000:
            q.popleft()
        if len(q) < 4:
            q.append(e.time_ms)
            result.events.append(e)
    return result


def fuse(project, document, locals_, peaks, note, *, matches=None, sounds=None, plan=None, scenes=None):
    from .studio_highlight_analyzer import LocalCandidate, diverse_signals
    from .studio_danmaku import _is_promotional, _is_routine
    audio = sounds or {}
    matches = matches or {}
    sounds = bursts(peaks)
    comments = [e for e in document.events if not _is_promotional(e.text)
                and not _is_routine(e.text)] if document else []
    times = [e.time_ms for e in comments]
    cues = project.cues
    moments = []
    incidental = 0
    for i, cue in enumerate(cues):
        if ROUTINE.search(cue.text) or len(clean(cue.text)) < 3 or FILLER.fullmatch(clean(cue.text)):
            continue
        before = [c for c in cues[max(0, i-5):i] if cue.start_ms-c.start_ms <= 14000
                  and not ROUTINE.search(c.text)]
        setup = next((c for c in reversed(before) if SETUP.search(c.text) or EXPECT.search(c.text)), None)
        turn = bool(TURN.search(cue.text) or CHANGE.search(cue.text))
        j = bisect_left(sounds, cue.start_ms)
        sound = j < len(sounds) and sounds[j] < cue.end_ms+500
        contrast = matches.get(i)
        detail = audio.get(i, {})
        event = detail.get('event')
        emotion = detail.get('emotion')
        pattern = detail.get('pattern')
        # A short "ha" often has its own cue. Keep the preceding spoken
        # punchline as the key moment, and label the reaction separately.
        following = ''
        if i+1 in audio and i+1 < len(cues) and 0 <= cues[i+1].start_ms-cue.end_ms < 1500:
            extra = audio[i+1]
            text = clean(cues[i+1].text)
            if (len(text)<3 or FILLER.fullmatch(text) or (contrast and '哈哈' in text)) and not ROUTINE.search(cues[i+1].text):
                if extra['event'] in ('笑声', '掌声'):
                    following = '随后 SenseVoice 推测有'+extra['event']
                elif extra['pattern'] and extra['event'] not in ('音乐', '背景音乐'):
                    following = '随后有'+extra['pattern']
        reaction = following or event in ('笑声', '掌声') or (pattern and event not in ('音乐', '背景音乐'))
        if not before or not (contrast or (setup and turn) or
                              (sound or reaction) and cue.start_ms-before[-1].end_ms < 2000):
            continue
        if len({clean(c.text) for c in [*before, cue] if not FILLER.fullmatch(clean(c.text))}) < 2:
            continue
        first = before[-1] if contrast else (setup if setup and turn else before[-1])
        if any(b.start_ms-a.end_ms >= 2000 for a, b in zip(before, before[1:]+[cue])
               if a.start_ms >= first.start_ms):
            continue
        last = cue
        for c in cues[i+1:i+4]:
            if c.start_ms-last.end_ms >= 2000 or ROUTINE.search(c.text):
                break
            last = c
        if ((sound or reaction) and not contrast and not (setup and turn) and first is not last
                and INSTRUCTION.search(first.text.strip()) and RESUME.search(last.text.strip())
                and not re.search(r'[!?！？]|哈哈|笑死|不对|不對', cue.text)):
            incidental += 1
            continue
        start, end = first.start_ms, last.end_ms
        if (end-start < 2500 or end > project.media.duration_ms or
                last.text.rstrip().endswith(('，', ',', '因为', '然后', '但是', '所以'))):
            continue
        left, right = bisect_left(times, cue.start_ms+500), bisect_right(times, cue.start_ms+8000)
        crowd = comments[left:min(right, left+64)]
        delay = None
        if len({comment_key(e.text) for e in crowd if comment_key(e.text)}) >= 3:
            delay = int(median(e.time_ms for e in crowd))-cue.start_ms
        score = (.86 if turn and setup else .68) + .07*sound + .06*(delay is not None)
        reasons = []
        if contrast:
            score = max(score, contrast.score)
            reasons.append(contrast.reason)
        if reaction:
            score += .08 if event in ('笑声', '掌声') else .035
        if pattern and event not in ('音乐', '背景音乐'):
            reasons.append(pattern)
        if event in ('笑声', '掌声', '哭声', '背景音乐', '音乐'):
            reasons.append('SenseVoice 推测：'+event)
        if emotion and emotion != '未知':
            reasons.append('关键句语气推测：'+emotion)
            if emotion != '中性':
                score += .035
        if following:
            reasons.append(following)
        item = LocalCandidate(start, end, min(.99, score), reasons or ['对话铺垫与转折' if setup and turn else '对话附近音量突升'])
        item.local_reason = '；'.join(reasons)
        item.anchor = cue.start_ms
        item.sound = sounds[j] if sound else None
        item.delay = delay
        moments.append(item)

    if plan is not None:
        from .highlight_fusion import enrich
        moments = enrich(project,plan,moments,sounds,audio,comments,times,scenes or {})

    # Match the reaction to a preceding source event, preserving the XML clock.
    merged = []
    anchors = sorted(m.anchor for m in moments)
    for old in locals_:
        if old.danmaku:
            delayed = [m for m in moments if m.delay is not None and
                       old.start_ms <= m.anchor+m.delay < old.end_ms]
            if delayed:
                m = max(delayed, key=lambda x: x.score)
                m.danmaku, m.cluster, m.quotes = old.danmaku, old.cluster, old.quotes
                if plan is None:
                    m.score = max(m.score, old.score)
                continue
        elif bisect_left(anchors, old.start_ms) < bisect_left(anchors, old.end_ms):
            continue
        if plan is not None and not old.danmaku:
            # A rejected tease or routine must not be resurrected by the legacy trigger shortlist.
            if any(old.start_ms <= cues[i].start_ms < old.end_ms for i in plan.rejected):
                continue
        merged.append(old)
    combined = sorted(moments+merged, key=lambda m: -m.score)
    distinct = combined
    if plan is not None:
        from .highlight_fusion import distinct_exchanges
        distinct = list(distinct_exchanges(combined,cues))
    ranked = diverse_signals(distinct, 50)
    return ranked, dict(replays=len(combined)-len(distinct),subtitles=len(cues), comments=len(times), audio_bins=len(peaks), contrasts=len(matches),
                        audio_events=len(sounds), audio_note=note, stories=len(moments), incidental=incidental,
                        delay_ms=[m.delay for m in ranked if getattr(m, 'delay', None) is not None],
                        suppressed=len(combined)-len(ranked))


def summary(s, status, error):
    audio = f"源音轨 1 音量突升 {s['audio_events']} 处" if s['audio_bins'] else s['audio_note']
    if s['incidental']:
        audio += f"（排除步骤说明中的突响 {s['incidental']} 处）"
    timing = f"反应约晚 {median(s['delay_ms'])/1000:.1f} 秒，按对白定位" if s['delay_ms'] else '未匹配反应延迟'
    ai = {'local_only': '仅本机', 'completed': 'AI 已返回', 'no_topic': 'AI 未确认主题', 'local_fallback': 'AI 不可用，使用本地结果',
          'no_signal': '线索不足，未请求 AI', 'not_needed': '缺少可引用内容，未请求 AI'}[status]
    if status == 'local_fallback':
        if 'API Key' in error:
            ai = '未配置 AI 密钥，使用本地结果'
        elif 'timeout' in error.lower() or '超时' in error:
            ai = 'AI 超时，使用本地结果'
        else:
            ai += '（详情见分析设置）'
    review = s.get('local_review')
    if review:
        parts = [f"已解码 {review.get('checked',0)}/{review.get('selected',0)} 窗"
                 f"（{review.get('audible',0)} 窗有声，{review.get('classified',0)} 窗获得标签）",
                 f"SenseVoice {review['model']}"]
        for key in ('events', 'emotions'):
            if review.get(key):
                parts.append('、'.join(f'{name} {count}' for name,count in review[key].items()))
        if review.get('patterns'):
            parts.append(f"节奏线索 {review['patterns']} 处")
        if review.get('note'):
            parts.append(review['note'])
        audio += ' · '+' · '.join(parts)
    elif s['subtitles']:
        audio += ' · 未启用离线听辨'
    if s.get("discourse"):
        info = s["discourse"]
        video = s["visual_review"]
        audio += (f" · 跨段关联 {info['linked']} 处 · {info['semantics']}"
                  f" · 画面 {video['checked']}/{video['selected']} 窗，持续变化 {video['changes']} 处")
        if video["note"]:
            audio += "（"+video["note"]+"）"
        if not review.get("classified"):
            audio += " · 情绪分析降级，未获得模型标签"
    return (f"字幕 {s['subtitles']} 条 · 对话线索 {s['stories']} 条（反差 {s.get('contrasts',0)}） · {audio} · "
            f"弹幕 {s['comments']} 条（抑制重复 {s['spam']} 条） · {timing} · {ai}")
