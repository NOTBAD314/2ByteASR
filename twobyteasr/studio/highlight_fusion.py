"""Combine source-aligned evidence before the existing shortlist and edit checks."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from statistics import median

from .highlight_evidence import clock, comment_key
from .highlight_links import Episode, file_identity, event_trace
from .highlight_quality import FILLER, clean

NAMES = {
    "text":"字幕", "speaker":"说话人", "semantic":"语义词向量", "waveform":"波形",
    "audio":"原声", "emotion":"情绪", "laughter":"笑声", "sound_event":"声音事件",
    "danmaku":"弹幕", "video":"画面变化",
}


def _modality(total, checked, used, note="", *, available=True):
    if not available:
        state = "unavailable"
    elif not checked:
        state = "failed" if total else "not_sampled"
    elif checked < total:
        state = "partial"
    else:
        state = "active" if used else "no_support"
    return dict(state=state,selected=total,checked=checked,used=used,note=note)


def modalities(project, signals, ranked):
    """Checked, supported and unavailable are different states; used counts ranked clips."""
    receipts = [event_trace(c).get("weights",{}) for c in ranked]
    def used(key):
        return sum(bool(r.get(key)) for r in receipts)
    speech = signals["local_review"]
    visual = signals["visual_review"]
    discourse = signals["discourse"]
    count = len(project.cues)
    speakers = {c.speaker_id for c in project.cues if c.speaker_id}
    named = sum(bool(c.speaker_id) for c in project.cues) if len(speakers)>1 else 0
    n = int(speech.get("selected",0))
    decoded = int(speech.get("checked",0))
    classified = int(speech.get("classified",sum(speech.get("emotions",{}).values())))
    model = speech.get("model","未运行")
    audible = speech.get("audible", decoded)
    sound_uses = sum(any(w.get(k) for k in ("audio","laughter","emotion","sound_event")) for w in receipts)
    peaks = signals["audio_bins"]
    comments = signals["comments"]
    vectors = discourse["vectors"]
    result = {
        "text": _modality(count,count,used("text"),discourse["tokenizer"],available=bool(count)),
        "speaker": _modality(count,named,used("speaker"),"按字幕角色编号核对" if named else "没有可区分的角色",available=bool(named)),
        "semantic": _modality(vectors,vectors,used("semantic"),discourse["semantics"],available=bool(vectors)),
        "waveform": _modality(peaks,peaks,used("waveform"),signals["audio_note"],available=bool(peaks)),
        "audio": _modality(n,decoded,sound_uses,speech.get("note",""),available=bool(n)),
        "danmaku": _modality(comments,comments,used("danmaku"),"只采纳去重后的延迟反应",available=bool(comments)),
        "video": _modality(visual["selected"],visual["checked"],used("video"),visual["note"],
                           available=bool(visual["selected"] and (visual["checked"] or not visual["note"]))),
    }
    for key in ("emotion","laughter","sound_event"):
        evidence = max(classified,used(key))
        observed = decoded if key != "emotion" else evidence
        note = "SenseVoice "+model
        if key != "emotion":
            note += " · 同时核对声学特征"
        result[key] = _modality(audible if key=="emotion" else n,observed,used(key),note,available=bool(observed))
    return result


def _crowd(comments,times,t):
    left,right = bisect_left(times,t+500),bisect_right(times,t+8000)
    sample = comments[left:min(left+64,right)]
    if len({comment_key(c.text) for c in sample if comment_key(c.text)}) < 3:
        return None
    return int(median(c.time_ms for c in sample))-t


def _voices(cues, event, audio):
    detail = audio.get(event.key,{})
    following = {}
    if event.key < event.last:
        i = event.key+1
        if (0<=cues[i].start_ms-cues[event.key].end_ms<1500 and
                (FILLER.fullmatch(clean(cues[i].text)) or len(clean(cues[i].text))<3)):
            following = audio.get(i,{})
    return detail, following


def _weights(event, detail, following, onset, delay, frame):
    scores = dict.fromkeys(NAMES,0.)
    scores.update(text=event.score, speaker=min(.028,event.turns*.012),
                  semantic=round(.042*event.semantic,5), waveform=.014 if onset is not None else 0.,
                  danmaku=.043 if delay is not None else 0.,video=.025 if frame.get("sustained") else 0.)
    why = [event.reason]
    obs = {}
    if event.turns:
        obs["speaker"]=f"{event.turns} 次换人"
    if event.relation:
        why.append(event.relation)
    if detail.get("broadband") and detail.get("event") not in ("背景音乐","音乐"):
        scores["audio"] = .024
        obs["audio"] = "短时宽频声响，来源待核"
    if onset is not None:
        obs["waveform"] = f"{clock(onset)} 附近音量上升"
    if delay is not None:
        obs["danmaku"] = f"观众反应约晚 {delay/1000:.1f} 秒"
    emotion = detail.get("emotion")
    if emotion and emotion not in ("未知","中性"):
        scores["emotion"] = .027
        obs["emotion"] = "语气推测为"+emotion
        why.append(obs["emotion"])
    for sample,prefix in ((detail,""),(following,"随后")):
        kind = sample.get("event")
        pattern = sample.get("pattern","")
        if kind in ("音乐","背景音乐"):
            scores["sound_event"] = -.022
            obs["sound_event"] = prefix+"可能有背景音乐，降低声音权重"
            continue
        if kind in ("笑声","掌声","哭声"):
            key = "laughter" if kind=="笑声" else "sound_event"
            scores[key] = .069
            obs[key] = prefix+"SenseVoice 推测有"+kind
        elif pattern:
            key = "laughter" if "笑" in pattern else "sound_event"
            if scores[key]:
                continue
            scores[key] = .049
            obs[key] = prefix+pattern
        else:
            continue
        why.append(obs[key])
    if frame.get("sustained"):
        obs["video"] = f"转折前后画面变化持续到 {clock(frame['times_ms'][-1])}"
    return scores, obs, "，".join(why)


def enrich(project, plan, old, sounds, audio, comments, times, scenes):
    """Extend existing moments and introduce independently supported distant links."""
    from .studio_highlight_analyzer import LocalCandidate

    cues = project.cues
    posts = dict(plan.episodes)
    by_time = {c.start_ms:i for i,c in enumerate(cues)}
    boundaries = {c.end_ms:i for i,c in enumerate(cues)}
    occupied = {i for e in posts.values() for i in range(e.first,e.last+1)}
    for m in old:
        key = by_time.get(m.anchor)
        first,last = by_time.get(m.start_ms),boundaries.get(m.end_ms)
        if key is None or first is None or last is None or key in occupied or key in plan.rejected:
            continue
        if not 0<=first<=key<=last<len(cues):
            continue
        if any(j in plan.rejected for j in range(first,last+1)):
            continue
        detail = audio.get(key,{})
        confirmed = bool(detail.get("pattern") or detail.get("event") in ("笑声","掌声"))
        # An isolated volume change with no dialogue turn, reaction or crowd
        # is not a punchline. Keep P9's short laugh following the key line.
        next_sound = audio.get(key+1,{}) if key<last else {}
        if not (confirmed or m.delay is not None or next_sound.get("event") in ("笑声","掌声")
                or next_sound.get("pattern") or m.sound is None):
            continue
        labels = [c.speaker_id for c in cues[first:last+1]]
        turns = sum(bool(a and b and a!=b) for a,b in zip(labels,labels[1:]))
        posts[key] = Episode(first,key,last,"对白附近有反应，建议试听",.615,turns=turns)
    moments = []
    stamp = file_identity(project.media.path)
    for key,event in posts.items():
        if key in plan.rejected:
            continue
        cue = cues[key]
        anchor = cue.start_ms
        j = bisect_left(sounds,anchor-249)
        onset = sounds[j] if j < len(sounds) and sounds[j]<cue.end_ms+500 else None
        delay = _crowd(comments,times,anchor)
        detail,following = _voices(cues,event,audio)
        weights,observations,reason = _weights(event,detail,following,onset,delay,scenes.get(key,{}))
        # Compress the upper end smoothly. Independent evidence must still
        # have a marginal effect when the old sum would have saturated.
        score = sum(weights.values())
        if score>.9:
            score = .9 + .095*(score-.9)/(.095+score-.9)
        start,end = cues[event.first].start_ms,cues[event.last].end_ms
        m = LocalCandidate(start,end,round(score,6),[reason])
        m.episode = event
        m.local_reason = reason
        m.anchor,m.sound,m.delay = anchor,onset,delay
        if key in scenes and not weights["video"]:
            observations["video"] = "已核对，未见持续的明显变化"
        if key in audio and not weights["audio"]:
            observations["audio"] = "解码正常" if detail.get("audible") else "本窗静音"
        if detail.get("emotion") in ("未知","中性"):
            observations["emotion"] = "本窗"+detail["emotion"]+"，未加分"
        if detail.get("event") in ("语音","未知") and not weights["sound_event"]:
            observations["sound_event"] = "模型标签"+detail["event"]+"，未加分"
        m.contributions,m.observations,m.source_stamp = weights,observations,stamp
        moments.append(m)
    return moments


def distinct_exchanges(ranked, cues):
    """Suppress an exact replay only when the whole exchange and voice roles recur.

    A repeated greeting, catchphrase or even a second use of the setup with a
    different payoff does not identify a duplicate. Keep the better supported
    instance in the existing score order.
    """
    seen = set()
    for item in ranked:
        event = getattr(item,"episode",None)
        if event:
            excerpt = [cues[i] for i in event.members()]
            lines = tuple(clean(c.text) for c in excerpt)
            if len(lines)>=3 and len(set(lines))>=2 and sum(map(len,lines))>=16:
                signature = (lines, tuple(c.speaker_id for c in excerpt),
                             bool(item.contributions.get("video")))
                if signature in seen:
                    continue
                seen.add(signature)
        yield item
