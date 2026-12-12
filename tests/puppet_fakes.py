"""Fake puppet renderers for the picture hook tests: no engine, plain numpy.

A renderer has ``render(request)`` and ``close()``, and may have ``warm()`` (started on the lane before
the first frame) and ``identity`` (a label for the tests; no cache key uses it). The request is read only
through ``.binding .frame .fps .time_ms .pixels .purpose``, so a ``SimpleNamespace`` serves as well as
``twobyteasr.puppet.picture.PuppetFrame``. ``pixels`` is (H, W, 4) uint8 BGRA, straight alpha, read
only; ``render`` returns a new array of that shape and dtype, or None for "use the still".

``installed(factory)`` takes a factory, a callable called with the purpose ('preview' or 'export')
that returns a renderer, e.g. ``installed(lambda purpose: Mirror())``. A renderer class is not a
factory: it would be called with the purpose. To look at the renderer afterwards, keep it:
``fake = Counting(Mirror()); with installed(lambda purpose: fake): ...``.

This module does not import ``twobyteasr.puppet``; only ``installed()`` does. ``baked`` computes the
frame number itself, as an independent reference.

``quiet_hooks`` (import it into a test module; it is autouse) fails a test in which a hook of
``playback/puppet_layer.py`` logged a warning: a broken hook falls back to the source picture and would
otherwise pass unnoticed. A test that expects such a warning asks for ``hooks_may_warn``.
"""
import logging
import math
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


class Mirror:
    """Left and right swapped."""
    identity = 'fake-mirror:1'

    def render(self, request):
        return request.pixels[:, ::-1].copy()

    def close(self):
        pass


class Stepper:
    """Shifted right by an eighth of the width per frame, wrapping round every 8 frames."""
    identity = 'fake-stepper:1'

    def render(self, request):
        return np.roll(request.pixels, (request.frame % 8) * request.pixels.shape[1] // 8, axis=1)

    def close(self):
        pass


class Stamp:
    """An opaque ``bgra`` block in ``box`` = (x0, y0, x1, y1), as fractions of the picture's size."""

    def __init__(self, bgra, box):
        self.bgra, self.box = tuple(bgra), tuple(box)
        self.identity = f'fake-stamp:{self.bgra}:{self.box}'

    def render(self, request):
        result = request.pixels.copy()
        height, width = result.shape[:2]
        x0, y0, x1, y1 = self.box
        result[round(y0*height):round(y1*height), round(x0*width):round(x1*width)] = self.bgra
        return result

    def close(self):
        pass


class Raising:
    identity = 'fake-raising:1'

    def render(self, request):
        raise RuntimeError('fake puppet renderer failed')

    def close(self):
        pass


class Hanging:
    """Stuck until ``release`` is set, by the test or by ``close()`` (at most 30 seconds), then "use the still"."""
    identity = 'fake-hanging:1'

    def __init__(self):
        self.release = threading.Event()

    def render(self, request):
        self.release.wait(30)
        return None

    def close(self):
        self.release.set()


class WrongSize:
    """Half the width it was given."""
    identity = 'fake-wrong-size:1'

    def render(self, request):
        return request.pixels[:, :request.pixels.shape[1] // 2].copy()

    def close(self):
        pass


class Counting:
    """``inner``, with each request noted in ``requests``: frame, time_ms, purpose, shape and the thread's name."""

    def __init__(self, inner):
        self.inner = inner
        self.identity = getattr(inner, 'identity', None)
        self.requests = []

    def render(self, request):
        self.requests.append(SimpleNamespace(frame=request.frame, time_ms=request.time_ms, purpose=request.purpose,
                                             shape=request.pixels.shape, thread=threading.current_thread().name))
        return self.inner.render(request)

    def close(self):
        self.inner.close()


class Flaky:
    """None ("use the still") or, with ``raises``, an error until ``broken`` is cleared; ``inner``'s picture after."""

    def __init__(self, inner, *, raises=False):
        self.inner, self.raises, self.broken = inner, raises, True
        self.identity = getattr(inner, 'identity', None)
        self.asked = 0

    def render(self, request):
        self.asked += 1
        if self.broken:
            if self.raises:
                raise RuntimeError('fake puppet renderer failed for now')
            return None
        return self.inner.render(request)

    def close(self):
        self.inner.close()


class Warming:
    """``inner`` with a ``warm()`` that waits until ``ready`` is set (by the test or by ``close()``, at most
    30 seconds), then raises ``error`` when one is given. ``warming`` is set once ``warm()`` has begun,
    ``warmed`` once it is about to return or raise."""

    def __init__(self, inner, error=None):
        self.inner, self.error = inner, error
        self.identity = getattr(inner, 'identity', None)
        self.ready, self.warming, self.warmed = threading.Event(), threading.Event(), threading.Event()
        self.threads = []

    def warm(self):
        self.threads.append(threading.current_thread().name)
        self.warming.set()
        self.ready.wait(30)
        self.warmed.set()
        if self.error is not None:
            raise self.error

    def render(self, request):
        return self.inner.render(request)

    def close(self):
        self.ready.set()
        self.inner.close()


class _Warnings(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def hooks_may_warn():
    """Ask for this in a test that expects a hook of ``playback/puppet_layer.py`` to log a warning."""


@pytest.fixture(autouse=True)
def quiet_hooks(request, monkeypatch):
    """Each test starts with no hook warning remembered and ends with none logged (see the module text)."""
    from twobyteasr.playback import puppet_layer
    monkeypatch.setattr(puppet_layer, '_warned', set())
    handler = _Warnings()
    logger = logging.getLogger(puppet_layer.__name__)
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)
    if 'hooks_may_warn' not in request.fixturenames:
        assert handler.records == [], ('a puppet hook fell back with a warning',
                                       [record.getMessage() for record in handler.records])


@contextmanager
def installed(factory):
    """``factory`` (purpose -> renderer) draws the puppets inside the block; the default factory after it."""
    from twobyteasr.puppet import picture
    picture.set_renderer_factory(factory)
    try:
        yield picture
    finally:
        picture.reset()
        picture.set_renderer_factory(None)


def binding(doc='a' * 64, fps=None):
    """Clip effects that bind a puppet: ``{'puppet': {...}}``."""
    puppet = dict(id='fake-puppet', doc=doc)
    if fps is not None:
        puppet['fps'] = float(fps)
    return {'puppet': puppet}


def baked(path, fake, ms, fps=30.):
    """A new PNG next to ``path``: what ``fake`` draws over that picture at source time ``ms``."""
    from PIL import Image
    path = Path(path)
    with Image.open(path) as image:
        pixels = np.ascontiguousarray(np.asarray(image.convert('RGBA'))[..., [2, 1, 0, 3]])
    pixels.flags.writeable = False
    frame = math.floor(max(0, ms) * fps / 1000 + .5)
    result = fake.render(SimpleNamespace(binding=binding(fps=fps)['puppet'], frame=frame, fps=float(fps),
                                         time_ms=frame * 1000 / fps, pixels=pixels, purpose='export'))
    result = pixels if result is None else result
    target = path.with_name(f'{path.stem}-baked-{uuid.uuid4().hex[:8]}.png')
    Image.fromarray(np.ascontiguousarray(result[..., [2, 1, 0, 3]])).save(target)
    return target
