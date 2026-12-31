"""Measure local changes around an editorial anchor, never infer an action or identity."""
from __future__ import annotations

from fractions import Fraction
from itertools import islice
import time

from .highlight_links import file_identity


def _sample(container, stream, at, checkpoint, deadline):
    from ..cover.cover_event_signals import _delta
    import numpy as np

    base = stream.start_time or 0
    unit = Fraction(stream.time_base)
    target = max(0,at-480)
    container.seek(base+int(Fraction(target,1000)/unit), stream=stream, backward=True, any_frame=False)
    # Seek once per proposal. Work in the stream's presentation clock, not frame numbers.
    points = [target,at+620,at+1100]
    frames = []
    for j,frame in enumerate(islice(container.decode(stream),300)):
        if not j%24:
            checkpoint("正在比对转折前后的画面",54)
            if time.monotonic()>=deadline:
                raise TimeoutError("画面抽样超时")
        if frame.pts is None:
            continue
        ms = round((frame.pts-base)*unit*1000)
        if ms < points[len(frames)]:
            continue
        if ms > points[len(frames)]+420:
            return None
        image = frame.reformat(width=48,height=27,format="rgb24").to_ndarray().astype(np.float32)
        # Cut away the caption band. A single bright flash must not look like a sustained change.
        frames.append((ms,image[2:21,2:-2]))
        if len(frames)==3:
            break
    if len(frames)!=3:
        return None
    a,b,c = [x[1] for x in frames]
    delta = min(_delta(a,b),_delta(a,c))
    distance = _delta(b,c)
    valid = all(12<float(x.mean())<244 for x in (a,b,c))
    return dict(times_ms=[t for t,_ in frames], change=round(delta,2), residual=round(distance,2),
                sustained=bool(valid and delta>15 and delta>distance*1.25))


def review(project, indices, checkpoint):
    source = project.media.path
    before = file_identity(source)
    keys = list(dict.fromkeys(indices))[:18]
    info = dict(selected=len(keys), checked=0, changes=0, note="", windows=[])
    scenes = {}
    if not keys or not before:
        info["note"] = "没有可核对的对白窗" if not keys else "本地原片不可读"
        return scenes, info
    deadline = time.monotonic()+12
    try:
        import av
    except ImportError:
        info["note"] = "没有安装本机画面解码组件"
        return scenes,info
    try:
        with av.open(str(source),options={"protocol_whitelist":"file,pipe"}) as container:
            if not container.streams.video:
                info["note"] = "没有视频轨"
                return scenes,info
            stream = container.streams.video[0]
            stream.codec_context.thread_count = 1
            for i in sorted(keys):
                checkpoint("正在核对画面变化",54)
                if time.monotonic()>=deadline:
                    info["note"]="画面抽样超时"
                    break
                at = project.cues[i].start_ms
                try:
                    row = _sample(container,stream,at,checkpoint,deadline)
                except TimeoutError:
                    info["note"]="画面抽样超时"
                    break
                except (OSError, ValueError, OverflowError, av.error.FFmpegError):
                    row = None
                if row is None:
                    info["windows"].append(dict(key_ms=at,state="unavailable"))
                    info["note"]="部分画面无法定位"
                    continue
                scenes[i] = row
                info["windows"].append(dict(key_ms=at,state="sampled",**row))
                info["checked"] += 1
                info["changes"] += int(row["sustained"])
    except (ImportError,OSError,ValueError,OverflowError,AttributeError,ZeroDivisionError,av.error.FFmpegError):
        info["note"]="画面解码不可用，保留其他证据"
    if file_identity(source)!=before:
        raise ValueError("分析中原片已更换")
    return scenes,info
