"""Prepare gray-only coverage for FFmpeg without decoding the clip or running inference."""
from contextlib import ExitStack, contextmanager
from fractions import Fraction
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from ..timeline.object_masks import ObjectMask
from .cut_frames import HALF, frame_index, snapped_source


@contextmanager
def prepared_mattes(graph, start, fps, count, cancelled):
    from PIL import Image
    import av

    assets = {a['asset_id']:a for a in graph['media_pool']}
    resources = {}
    with ExitStack() as stack:
        folder = None
        ordinal = 0
        for track in graph['video_tracks']:
            for clip in track['clips']:
                first = max(0, frame_index(clip['timeline_in_ms'], start, fps))
                last = min(count, frame_index(clip['timeline_out_ms'], start, fps))
                if last <= first:
                    continue
                rate = Fraction(str(clip.get('playback_rate',1)))
                source, _ = snapped_source(clip, assets[clip['asset_id']], start+first/fps, fps, rate)
                meta = assets[clip['asset_id']].get('video_metadata') or {}
                for row in (clip.get('effects') or {}).get('object_masks',()):
                    if row['use'] not in ('blur','mosaic','adjust'):
                        continue
                    mask = ObjectMask.from_dict(row)
                    a = max(0, math.ceil((Fraction(mask.start_ms,1000)-HALF-source)*fps/rate))
                    b = min(last-first, math.ceil((Fraction(mask.end_ms,1000)-HALF-source)*fps/rate))
                    if a >= b:
                        continue
                    if cancelled and cancelled():
                        raise InterruptedError('已取消蒙版准备')
                    if folder is None:
                        folder = Path(stack.enter_context(TemporaryDirectory(prefix='2byte-mask-')))
                    w,h = int(meta['width']),int(meta['height'])
                    begin = source+a/fps*rate
                    static = all(k.shape == mask.keys[0].shape for k in mask.keys)
                    path = folder/(str(ordinal)+('.pgm' if static else '.mkv'))
                    ordinal += 1
                    if static:
                        Image.fromarray(mask.alpha(begin*1000,(w,h),ignore_range=True)).save(path)
                    else:
                        with av.open(str(path),'w') as mux:
                            stream = mux.add_stream('ffv1',rate=fps)
                            stream.width,stream.height,stream.pix_fmt = w,h,'gray'
                            for n in range(b-a):
                                if cancelled and cancelled():
                                    raise InterruptedError('已取消动态蒙版')
                                alpha = mask.alpha((begin+n/fps*rate)*1000,(w,h),ignore_range=True)
                                frame = av.VideoFrame.from_ndarray(alpha,format='gray')
                                frame.pts = n
                                for packet in stream.encode(frame):
                                    mux.mux(packet)
                            for packet in stream.encode():
                                mux.mux(packet)
                    resources.setdefault(clip['id'],{})[mask.id] = (str(path),str(begin),static)
        yield resources

