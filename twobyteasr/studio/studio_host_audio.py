"""Session-local acoustic evidence on the rendered timeline. Never infer identity from a mismatch."""
from __future__ import annotations

import tempfile
import wave
from pathlib import Path

from ..timeline.studio_clip_edit import merge_ranges


def file_stamp(path):
    path = Path(path)
    stat = path.stat()
    return str(path.resolve()), stat.st_size, stat.st_mtime_ns


def _window(stream, a, b):
    """40 ms frames. Report observations, not a probability of the sound source."""
    import numpy as np
    stream.setpos(a * 16)
    x = np.frombuffer(stream.readframes((b-a)*16), dtype="<i2").astype("float32") / 32768
    if len(x) != (b-a)*16:
        raise ValueError("采样范围超出时间轴音频")
    frames = x[:len(x)//640*640].reshape(-1,640)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    mag = np.abs(np.fft.rfft(frames * np.hanning(640)))
    norm = mag / np.maximum(np.linalg.norm(mag, axis=1, keepdims=True), 1e-8)
    continuity = float(np.median((norm[:-1]*norm[1:]).sum(axis=1)))
    harmonic = float(np.mean(np.partition(norm**2, -6, axis=1)[:, -6:].sum(axis=1)))
    floor = max(.002, float(np.median(rms)))
    # Ignore single click impulses, flag a sustained surge in the vocal band.
    vocal = np.sum(norm[:, 4:160]**2, axis=1)
    bursts = (rms > max(.025, floor*2.8)) & (vocal > .55)
    edges = np.flatnonzero(np.diff(np.r_[False, bursts, False])).reshape(-1,2)
    surges = [(a+int(i)*40,a+int(j)*40) for i,j in edges if 3 <= j-i <= 40]
    return dict(continuity=round(continuity,3), harmonic=round(harmonic,3),
                peak=round(float(np.max(abs(x))),5), surge_ms=surges,
                active=round(float(np.mean(rms > .002)),3))


def _describe(f, voice_ms, score, track):
    if score is not None and score >= .65:
        return "无字幕疑似主播", "声纹相似度较高，保护可能漏识别的主播声音"
    if f["surge_ms"] and (not voice_ms or len(f["surge_ms"]) <= 5):
        return "疑似主播反应", "人声频段有短促增强，可能是笑声、惊叫或音效，需试听"
    if track:
        return ("指定轨人声", "指定轨有人声活动") if voice_ms else ("混音待复核", "指定轨未检出，其他轨未知")
    tonal = f["continuity"] >= .80 and f["harmonic"] >= .58 and f["active"] >= .80
    if voice_ms:
        if tonal:
            return "混音待复核", "配乐特征与人声检测重叠，无法区分歌声、解说及主播"
        return "混音待复核", "可能漏识别讲话，无法区分主播、其他参与者、NPC 或背景视频"
    if f["peak"] < .003:
        return "近静音", "低音量且未检出持续人声"
    if tonal:
        return "疑似配乐", "音高成分持续且未检出持续人声，不能排除歌声"
    if f["active"] < .25:
        return "混音待复核", "断续声音，可能是游戏音效或短促反应"
    return "混音待复核", "环境声、音乐与发言无法可靠区分"


def _vectors(wav, windows, cache, check):
    """Feed only bounded VAD-positive snippets to the existing offline CPU worker."""
    import numpy as np
    from ..model_integrity import verify_model_files
    from ..runtime_paths import detect_install_root, resolve_model_dir
    from ..system.processes import run_speaker_embed_worker
    from ..system.runtime_registry import resolve_runtime_python
    model = resolve_model_dir("spkrec-ecapa-voxceleb")
    python = resolve_runtime_python("main", register=False)
    worker = detect_install_root()/"workers/speaker_embed_worker.py"
    if not worker.is_file():
        worker = Path(__file__).resolve().parents[2]/"speaker_embed_worker.py"
    if not python or not worker.is_file():
        raise RuntimeError("主运行库不可用")
    key = tuple(file_stamp(path) for path in (worker, model/"embedding_model.ckpt", model/"hyperparams.yaml"))
    if cache.get("encoder") != key:
        cache.update(encoder=key, vectors={})
    vectors = cache["vectors"]
    missing = sorted(set(windows)-vectors.keys())
    if missing:
        verify_model_files("speaker_embedding", model)
        samples, segments, count = [], [], 0
        with wave.open(str(wav), "rb") as stream:
            for i,(a,b) in enumerate(missing):
                check()
                stream.setpos(a*16)
                pcm = np.frombuffer(stream.readframes((b-a)*16), dtype="<i2")
                if len(pcm) != (b-a)*16:
                    raise ValueError("声纹采样越界")
                samples.append(pcm)
                segments.append(dict(start=count/16000, end=(count+len(pcm))/16000, speaker=str(i)))
                count += len(pcm)
        with tempfile.TemporaryDirectory(prefix="2byte-host-") as folder:
            path = Path(folder)/"probes.npy"
            np.save(path, np.concatenate(samples).astype("float32")/32768, allow_pickle=False)
            manifest = dict(audio_npy=str(path), model_dir=str(model), audio_seconds=count/16000,
                            threads=2, batch_size=8, piece_normalization="robust_rms",
                            chunks=[dict(offset=0, duration=count/16000, segments=segments)])
            result = run_speaker_embed_worker(worker_path=str(worker), main_python=python,
                                              manifest=manifest, cancel_check=check)
            vectors.update({window: np.array(result[f"0|{i}"]) for i,window in enumerate(missing)})
    return vectors


def _match(wav, probes, anchors, enrolled, cache, check):
    import numpy as np
    from ..recognition.scoped_voiceprint import MIN_SELF
    windows = [*anchors, *probes.values()]
    if not probes:
        raise ValueError("没有足够的持续人声")
    vectors = _vectors(wav, windows, cache, check)
    if enrolled:
        reference = np.asarray(enrolled, dtype=float)
    else:
        if len(set(anchors)) < 2:
            raise ValueError("请选至少两句有清晰人声的参考字幕")
        refs = np.stack([vectors[item] for item in anchors])
        if np.min(refs @ refs.T) < MIN_SELF:
            raise ValueError("参考声音不一致")
        reference = refs.mean(axis=0)
    size = np.linalg.norm(reference)
    if not np.isfinite(size) or size < .001:
        raise ValueError("声纹参考无效")
    return {target:round(float(vectors[window] @ (reference / size)), 4) for target,window in probes.items()}


def host_analysis(cues, voices, duration, wav, reference, track, cache, check, progress):
    """Return evidence even when the only picture track is locked. No cut permission here."""
    from .ai_rough_cut import BACKGROUND_SPEAKER_IDS, _subtract_intervals
    from .rough_cut_timeline import REACTION
    stamp = file_stamp(wav)
    if cache.get("wav") != stamp:
        cache.clear()
        cache.update(wav=stamp, features={})
    intervals = merge_ranges((c.start_ms, min(duration,c.end_ms)) for c in cues)
    gaps = [g for g in _subtract_intervals([(0,duration)], intervals) if g[1]-g[0] >= 5000]
    evidence, anchors, probes, observations = [], [], {}, []
    ids = set(reference.get("cue_ids", ()))
    speaker = reference.get("speaker")
    speakers = {c.speaker_id for c in cues if c.speaker_id}
    known = speaker if len(speakers) > 1 and speaker in speakers else None

    def voiced(a, b):
        return [(max(x,a),min(y,b)) for x,y in voices if x < b and y > a]

    def best(parts):
        if not parts:
            return None
        a,b = max(parts, key=lambda span:span[1]-span[0])
        if b-a >= 1800:
            return a, min(b,a+5000)
        return None

    with wave.open(str(wav), "rb") as stream:
        for a,b in gaps:
            check()
            parts = voiced(a,b)
            sampled_end = min(a+30000,b)
            if (a,sampled_end) not in cache["features"]:
                cache["features"][a,sampled_end] = _window(stream,a,sampled_end)
            observations.append(dict(start_ms=a,end_ms=b,voice_ms=sum(y-x for x,y in parts),voices=parts,
                                     sampled_end_ms=sampled_end,**cache["features"][a,sampled_end]))
            if window := best(parts):
                probes[a,b] = window
    extra = []
    for c in cues:
        a,b = c.start_ms,c.end_ms
        if (known and c.speaker_id == known) or c.id in ids:
            evidence.append((a,b,"已确认主播发言"))
            if c.id in ids and (window := best(voiced(a,b))):
                anchors.append(window)
        elif ids or reference.get("embedding"):
            if b-a >= 1800 and (window := best(voiced(a,b))):
                priority = c.speaker_id in BACKGROUND_SPEAKER_IDS or REACTION.search(c.text) is not None
                extra.append((not priority,a-b,(a,b),window))
    scores, note = {}, ""
    if ids or reference.get("embedding"):
        # Bound extra inference, prioritizing long missed speech, labelled background and reactions.
        probes = dict(sorted(probes.items(), key=lambda item:item[0][0]-item[0][1])[:96])
        probes.update({span:window for _,_,span,window in sorted(extra)[:48]})
        progress("本地比对主播参考",0,duration/1000)
        try:
            scores = _match(wav,probes,anchors,reference.get("embedding"),cache,check)
            note = f" 已比对 {len(scores)} 段，声纹相似度较高 {sum(s>=.65 for s in scores.values())} 段。"
        except (ValueError,RuntimeError,OSError,KeyError,TypeError,ImportError):
            check()
            note = " 主播参考不足、不一致或本地声纹不可用，未确认身份，请试听。"
        for _,_,span,_ in extra:
            if scores.get(span,0) >= .65:
                evidence.append((*span,"高相似主播发言"))
    for row in observations:
        a,b = row["start_ms"],row["end_ms"]
        score = scores.get((a,b))
        label, reason = _describe(row,row["voice_ms"],score,track)
        if b > row["sampled_end_ms"]:
            label, reason = "混音待复核","只抽测前 30 秒，不能推断其余部分"
        row.update(label=label, reason=reason, similarity=score, probe_ms=probes.get((a,b)) if score is not None else None)
        if label == "疑似主播反应":
            evidence.append((a,b,"混音待复核"))
            for x,y in merge_ranges((max(a,i-350),min(b,j+500)) for i,j in row["surge_ms"]):
                evidence.append((x,y,label))
        else:
            evidence.append((a,b,label))
        row["review_ms"] = []
        if not track and b == row["sampled_end_ms"] and not row["surge_ms"] and label != "无字幕疑似主播":
            if row["harmonic"] >= .58 and row["continuity"] >= .8 and row["active"] >= .8:
                # Audition the middle of sustained accompaniment only. Leave
                # speech and both edges intact, even on a conflicted VAD vote.
                row["review_ms"] = [(x+1200,y-1200) for x,y in _subtract_intervals([(a,b)],row["voices"])
                                    if y-x >= 5000]
    return evidence, observations, note
