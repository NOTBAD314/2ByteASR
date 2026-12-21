"""Host end of the NVDEC mask session. Only manual alpha, compressed tiles and UI thumbnails cross IPC."""
from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
import zlib

import numpy as np
from PIL import Image

from ..timeline.object_masks import Key, Shape


def accelerated(engine, source, anchor, seed, manual, mask, directions, low, high,
                cancel, progress, observed, additions, step, backend):
    from .smart_object_mask import Frame, Tracking
    if (not Path(source.path).is_file() or np.count_nonzero(seed[::4,::4] > 127) < 18
            or len(manual) > 256):
        return None
    size = seed.shape[1::-1]
    stride = min(4, max(1, round(67/max(1, anchor.duration_ms))))
    final = anchor.ms
    gaps, stops, lost = [], [], []
    for sign in directions:
        if cancel() or (sign < 0 and anchor.ms <= low) or (sign > 0 and anchor.ms+anchor.duration_ms >= high):
            continue
        stamps = [anchor.ms] + [ms for ms in manual if low <= ms < high and sign*(ms-anchor.ms)>0]
        packed = []
        for ms in stamps:
            plane = seed if ms == anchor.ms else mask.alpha(ms,size,styled=False,ignore_range=True)
            if np.count_nonzero(plane[::4,::4] > 127)<18:
                if not additions:
                    return None
                raise ValueError('手动轮廓过小或为空')
            packed.append(zlib.compress(plane,1))
        from .sam2_engine import EFFICIENT_LABEL
        options = dict(op='track_open',path=str(Path(source.path).resolve()),anchor=anchor.ms,
                       light=backend==EFFICIENT_LABEL,
                       low=low,high=high,sign=sign,size=size,stride=stride,manual=stamps,
                       lengths=[len(block) for block in packed])
        engine._ask(options,tuple(packed))
        previous = anchor.ms
        last = None
        missing = None
        notified = None
        interrupted = False
        try:
            while not cancel():
                header,body = engine._ask({'op':'track_chunk'})
                if cancel():
                    break
                if header['done']:
                    engine.stream_metrics.append(header)
                    break
                offset = 0
                for stamp, duration, crop, length in header['rows']:
                    if not low <= stamp < high or sign*(stamp-previous)<=0 or duration<=0:
                        raise ValueError('NVDEC timeline discontinuity')
                    previous = stamp
                    key = manual.get(stamp)
                    if key is None:
                        data = base64.b64encode(body[offset:offset+length]).decode('ascii')
                        key = Key(stamp, Shape.from_dict(dict(kind='bitmap',size=size,crop=crop,alpha=data)),False)
                        additions.append(key)
                    offset += length
                    last = (stamp,duration,key)
                    if not length:
                        if missing is None:
                            missing = stamp
                    elif missing is not None:
                        gaps.append(tuple(sorted((missing,stamp))))
                        missing = None
                if last is None:
                    continue
                final = last[0]
                progress(len(additions),final)
                if offset < len(body):
                    picture = np.asarray(Image.open(io.BytesIO(body[offset:])).convert('RGB'))
                    notified = final
                    if observed(Frame(final,picture,last[1],proxy=True),last[2]) is False:
                        interrupted = True
                        break
                if missing is not None and abs(final-missing)>20000:
                    lost.append(missing)
                    stops.append('目标离开画面超过 20 秒，已停止寻找')
                    break
        finally:
            engine._ask({'op':'track_close'})
        if last is not None:
            if missing is not None:
                gaps.append(tuple(sorted((missing, final))))
            if not cancel() and not stops and sign>0 and final+last[1]<high-2:
                stops.append(f'素材在 {final} ms 提前结束')
            if not cancel() and sign<0 and final > low+last[1]:
                stops.append(f'反向解码在 {final} ms 提前结束')
            if notified != final and not interrupted and not cancel():
                interrupted = observed(source.at(final),last[2]) is False
        if stops or interrupted or cancel():
            break
    logging.getLogger(__name__).info('NVDEC mask stream %s',engine.stream_metrics)
    return Tracking(tuple(sorted(additions,key=lambda k:k.ms)), tuple(lost), bool(cancel()),
                    backend, tuple(stops), final, tuple(sorted(gaps)),stride)
