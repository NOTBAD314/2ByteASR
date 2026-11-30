"""BunnyMascot resized before her new layers are ready (2026-11-27).

User: switching scenes (Home <-> Subtitle Studio, the chat, the tutorial) tore 兔白 apart: head,
hair, ears and body each drawn somewhere else. Studio makes her smaller; her layers for the new
height are prepared in the background (seconds, while a page motion plays), and meanwhile the
layers of the old height were drawn at positions worked out for the new one. Until the new set
arrives, the old set is now drawn as one picture scaled to her new height.
"""
import time

import pytest


def _wait_layers(widget, timeout=20.0):
    from PySide6.QtWidgets import QApplication
    deadline = time.monotonic() + timeout
    key = (widget.mascot_height, widget.devicePixelRatioF())
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if widget._layers() is not None and widget._scale_key == key:
            return True
        time.sleep(0.01)
    return False


def _alpha(widget):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    ratio = widget.devicePixelRatioF()
    image = QImage(widget.size()*ratio, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    widget.render(image)
    bits = bytes(image.constBits())
    return image.width(), image.height(), bits[3::4]


@pytest.mark.parametrize("old, new", [(150, 83), (66, 117)])
def test_resized_before_ready_stays_in_one_piece(old, new, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.bunny_mascot import BunnyMascot
    QApplication.instance() or QApplication([])
    widget = BunnyMascot(height=old, motion="swing")
    if not widget.available:
        pytest.skip("mascot assets are not available")
    widget.clock = lambda: 100.0
    widget._started = 100.0
    widget.reduced_motion = True          # one still pose, nothing moving between the two frames
    widget.show()
    try:
        if not _wait_layers(widget):
            pytest.skip("mascot layers were not prepared")
        widget._timer.stop()
        assets = widget._assets
        assets.cache.pop((new, widget.devicePixelRatioF()), None)
        deferred = []
        with monkeypatch.context() as delayed:
            delayed.setattr(assets.executor, 'submit', deferred.append)
            widget.set_mascot_height(new)
            # Windows posts physical resize/DPI notifications asynchronously.
            # Process geometry events while the replacement atlas is held.
            for _ in range(8):
                QApplication.processEvents()
                time.sleep(.005)
            assert widget._scale_key[0] == old
            width, height, stale = _alpha(widget)
        assert deferred
        for decode in deferred:
            assets.executor.submit(decode)
        assert _wait_layers(widget)
        assert widget._scale_key[0] == new
        fresh_width, fresh_height, fresh = _alpha(widget)
        assert (fresh_width, fresh_height) == (width, height)
        covered = sum(1 for a in fresh if a > 128)
        assert covered > 200
        # Only resampling may differ: the outline matches to a thin rim, not whole parts moved.
        wrong = sum(1 for a, b in zip(stale, fresh) if (a > 128) != (b > 128))
        assert wrong / covered < 0.06, (wrong, covered)
    finally:
        widget.close()


def test_incomplete_resize_result_cannot_replace_visible_rig(monkeypatch):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.bunny_mascot import BunnyMascot

    app = QApplication.instance() or QApplication([])
    widget = BunnyMascot(height=143)
    widget.reduced_motion = True
    widget.show()
    try:
        assert _wait_layers(widget)
        current = widget._layers()
        monkeypatch.setattr(widget._assets.executor, 'submit', lambda _decode: None)
        widget.set_mascot_height(144)
        key = widget._assets.request(144, widget.devicePixelRatioF())
        image = QImage(50, 50, QImage.Format.Format_ARGB32_Premultiplied)
        widget._assets.commit((key, widget._assets.pending[key],
                               {'one-layer.png': image}, {'one-layer.png': (0, 0)}, ''))
        assert key not in widget._assets.cache
        assert widget._layers() is current
        assert set(current.images) == set(current.offsets)
    finally:
        widget.close()


def test_stale_decoding_cannot_retire_or_poison_current_request(monkeypatch):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.mascot_assets import MascotAssets

    app = QApplication.instance() or QApplication([])
    assets = MascotAssets(app)
    monkeypatch.setattr(assets.executor, 'submit', lambda _decode: None)
    key = assets.request(75, 1.25)
    previous = assets.pending.pop(key)
    assets.request(*key)
    current = assets.pending[key]
    assets.commit((key, previous, {}, {}, 'late error'))
    assert assets.pending[key] is current and key not in assets.failed

    names = {name for layer in assets.rig['layers'] for name in (layer.get('img'), layer.get('mask')) if name}
    raster = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
    raster.fill(0)
    raster.setDevicePixelRatio(key[1])
    assets.commit((key, current, {name: raster for name in reversed(sorted(names))},
                   dict.fromkeys(names, (0, 0)), ''))
    complete = assets.cache[key]
    assets.commit((key, previous, {}, {}, 'late after publish'))
    assert assets.cache[key] is complete and set(complete.images) == names


def test_speculative_atlas_waits_for_first_visible_size(monkeypatch):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.mascot_assets import MascotAssets

    app = QApplication.instance() or QApplication([])
    assets = MascotAssets(app)
    requests = []
    monkeypatch.setattr(assets.executor, "submit", requests.append)
    try:
        assets.queue_prewarm([90, 144], 1.25)
        assert not assets.pending and not requests
        key = assets.request(184, 1.25)
        assert tuple(assets.pending) == (key,) and len(requests) == 1
        names = {name for layer in assets.rig["layers"]
                 for name in (layer.get("img"), layer.get("mask")) if name}
        image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        image.setDevicePixelRatio(key[1])
        assets.commit((key, assets.pending[key], dict.fromkeys(names, image),
                       dict.fromkeys(names, (0, 0)), ""))
        assert key in assets.cache
        assets._warm_next()
        assert tuple(assets.pending) == ((90, 1.25),) and len(requests) == 2
    finally:
        assets.close()

def test_cached_source_art_preserves_every_pixel():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.bunny_mascot import BunnyMascot

    app = QApplication.instance() or QApplication([])
    widget = BunnyMascot(height=127)
    widget.reduced_motion = True
    widget.show()
    try:
        assert _wait_layers(widget)
        original = widget._layers()
        assert widget._assets._source_bytes > 0
        widget._assets.cache.pop(original.key)
        widget._assets.bytes -= original.size
        widget._assets.request(*original.key)
        deadline = time.monotonic() + 20
        while original.key in widget._assets.pending and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        cached = widget._layers()
        assert cached is not original
        assert cached.offsets == original.offsets
        for name, reference in original.images.items():
            before = reference.toImage()
            after = cached.images[name].toImage()
            assert before.size() == after.size()
            assert before.colorSpace() == after.colorSpace()
            assert bytes(before.constBits()) == bytes(after.constBits()), name
    finally:
        widget.close()

