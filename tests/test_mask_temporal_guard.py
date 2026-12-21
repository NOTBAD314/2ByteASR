from types import SimpleNamespace
import numpy as np

from twobyteasr.media.mask_stability import guarded_batch, region_of
from twobyteasr.media.smart_object_mask import _DeferredFrame


def test_stable_hold_and_reseed_before_next_batch():
    rgb = np.zeros((120, 120, 3), np.uint8)
    alpha = np.zeros(rgb.shape[:2], np.uint8)
    alpha[10:110, 10:110] = 255
    calls = []
    engine = SimpleNamespace(_stable_seed=(rgb, alpha), _side=512, _light=True)

    def batch(images, **kwargs):
        calls.append(len(images))
        expanded = region_of(np.full_like(alpha, 255))
        return [(expanded, True, 0)] * len(images)

    engine._model_batch = batch
    engine.seed = lambda *a, **kw: calls.append("reset")
    breath = rgb.copy()
    breath[25:26] = 50
    frames = [rgb, breath, np.full_like(rgb, 200)]
    items = guarded_batch(engine, frames, (120, 120))
    assert calls == [2, "reset", 1]
    assert [row[0].box for row in items] == [(10,10,110,110)]*2 + [(0,0,120,120)]
    calls.clear()
    engine._stable_seed = (rgb, alpha)
    items = guarded_batch(engine, [breath]*8, (120,120))
    assert len(items) == 8 and sum(n for n in calls if isinstance(n, int)) == 15
    assert _DeferredFrame(0, 16, lambda: rgb).alpha is None
