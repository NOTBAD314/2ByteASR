"""On-demand CUDA caption planes from the same verified Qt stills as the disk timeline."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from fractions import Fraction
from threading import Condition, Event

from .cut_frames import frame_count, row_frames


def frame_spans(rows, fps, duration, origin=0):
    """The frames of build_caption_timeline, with original paint indices."""
    rate = Fraction(str(fps)).limit_denominator(100100)
    count = frame_count(duration, rate)
    events = {}
    for i, row in enumerate(rows):
        start, end = row_frames(row['startMs'], row['endMs'], origin, rate, count)
        if start < end:
            events.setdefault(start, []).append((i, True))
            events.setdefault(end, []).append((i, False))
    boundaries = sorted(events)
    active = set()
    for left, right in zip(boundaries, boundaries[1:]):
        for i, visible in events[left]:
            if visible:
                active.add(i)
            else:
                active.discard(i)
        if active:
            yield left, right, tuple(sorted(active))


def paint_order(total, spans, count, workers, parts=None):
    """Service all lane starts first. Include unsampled tasks for full validation."""
    due = [count] * total
    for first, last in parts or [(lane*count//workers, (lane+1)*count//workers) for lane in range(workers)]:
        for a, b, indices in spans:
            if a < last and b > first:
                for i in indices:
                    due[i] = min(due[i], max(0, a-first))
    return sorted(range(total), key=due.__getitem__)


def composite(layers):
    """Transparent padding does not affect static_rgba. Upload only this scene's union."""
    from PIL import Image
    import numpy as np

    if not layers:
        return None
    boxes = [layer['bounds'] for layer in layers]
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    width, height = max(b[2] for b in boxes)-x, max(b[3] for b in boxes)-y
    with Image.new('RGBA', (width, height)) as scene:
        for layer in layers:
            left, top, right, bottom = layer['bounds']
            with Image.open(layer['path']) as source:
                if source.size != (right-left, bottom-top):
                    raise ValueError('invalid caption dimensions')
                with source.convert('RGBA') as image:
                    scene.alpha_composite(image, (left-x, top-y))
        return (x, y, width, height), np.asarray(scene)


class PictureFiles:
    """Finished caption pictures of a long film. Each lane reads one when its turn comes, so their number and size do not matter.
    Offers what ``StaticLane`` and the encoder watch of a ``CaptionStream``; there is nothing left to prepare."""

    def __init__(self, bounds):
        self.bounds = bounds
        self.future = Future()
        self.future.set_result(None)

    def pixels(self, path, halted):
        from PIL import Image
        import numpy as np
        if halted():
            raise InterruptedError('render cancelled')
        x, y, right, bottom = self.bounds
        with Image.open(path) as image:
            if image.size != (right-x, bottom-y):
                raise ValueError('invalid caption dimensions')
            return (x, y, right-x, bottom-y), np.asarray(image.convert('RGBA'))

    def finish(self):
        pass


class CaptionStream:
    """One producer writes only cropped PNGs. All consumers share completed file references."""

    def __init__(self, rows, fps, duration, width, height, prepare, origin=0):
        self.rows, self.prepare = rows, prepare
        self.layers = {}
        self.condition = Condition()
        self.stop = Event()
        self.future = self.pool = None
        spans = list(frame_spans(rows, fps, duration, origin))
        self.sparse = dict(spans=spans, scenes=len(spans), bounds=(0, 0, width, height),
                           stream=self, sparse=True)

    def start(self, count, workers, parts=None):
        order = paint_order(len(self.rows), self.sparse['spans'], count, workers, parts)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='caption-stream')
        self.future = self.pool.submit(copy_context().run, self.prepare, order, self)

    def publish(self, index, layer):
        with self.condition:
            self.layers[index] = layer
            self.condition.notify_all()

    def pixels(self, indices, halted):
        with self.condition:
            while not all(i in self.layers for i in indices):
                if self.stop.is_set() or halted():
                    raise InterruptedError('render cancelled')
                if self.future.done():
                    self.future.result()
                    raise RuntimeError('incomplete caption prefetch')
                self.condition.wait(.05)
            layers = [self.layers[i] for i in indices if self.layers[i] is not None]
        return composite(layers)

    def finish(self):
        self.future.result()
        if len(self.layers) != len(self.rows):
            raise RuntimeError('incomplete caption preparation')

    def write_index(self, folder, fps):
        """Index the actual scratch PNGs for independent timeline and pixel checks."""
        import json
        from .export_run_log import note_export
        index = dict(fps=str(Fraction(str(fps)).limit_denominator(100100)),
                     canvas=self.sparse['bounds'][2:], spans=self.sparse['spans'],
                     layers=[None if layer is None else [layer['path'].name, layer['bounds']]
                             for _, layer in sorted(self.layers.items())])
        (folder/'caption-stream.json').write_text(json.dumps(index), encoding='utf8')
        note_export('caption_stream_index', index)

    def close(self):
        with self.condition:
            self.stop.set()
            self.condition.notify_all()
        if self.pool:
            self.pool.shutdown(wait=True)
        # Release the producer closure (it owns the render snapshot) and cycle.
        self.prepare = None
        self.sparse.pop('stream', None)
