"""In-process video puppet alpha check on a deterministic RGB source and a real bend mesh."""
from __future__ import annotations


def sample():
    import io
    import numpy as np
    from PIL import Image
    from ..puppet import document, rig, store
    from ..timeline.object_masks import Key, ObjectMask, Shape

    # The source has blue outside the selected region and a green hole inside it. Neither
    # colour may travel with the red arm, even on the slanting half-covered edge.
    rgb = np.zeros((270, 480, 3), np.uint8)
    rgb[..., 2] = 255
    rgb[78:192, 140:410] = (255, 0, 0)
    rgb[100:125, 155:265] = (0, 255, 0)
    alpha = np.zeros(rgb.shape[:2], np.uint8)
    alpha[78:192, 140:410] = 255
    texture = io.BytesIO()
    Image.fromarray(rgb).convert("RGBA").save(texture, "PNG")
    doc = document.new_document(puppet_id="accept-alpha", name="Arm", width=480, height=270,
                                texture_sha=store.put_texture(texture.getvalue()))
    doc, _ = rig.add_pin(doc, "fixed", (160, 135), name="Base")
    doc, pin = rig.add_pin(doc, "bend", (380, 135), name="Hand")
    record = dict(id=doc["id"], doc=store.put_document(doc), video=True, fps=25.)
    record = rig.dragged(doc, record, pin, 400, to=(530, 135))
    mask = ObjectMask("arm", (Key(0, Shape.bitmap(alpha)),), use="cutout", end_ms=1000)
    return rgb, dict(puppet=record, object_masks=[mask.to_dict()], chromaKey=dict(enabled=True, color="#00FF00"))


def run(page, output, check, wait, shot, seek):
    import numpy as np
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import QLabel
    from ..playback import puppet_layer
    from ..puppet import picture

    rgb, effects = sample()
    image = QImage(rgb.data, 480, 270, 480*3, QImage.Format_RGB888).convertToFormat(QImage.Format_ARGB32)
    (w, h, buf), _ = puppet_layer.frame_bytes(((480, 270, image.constBits()), {}), effects, 400)
    expected = np.frombuffer(buf, np.uint8).reshape(h, w, 4)
    puppet_layer.layer_picture(image, effects, 400)
    wait(6000, lambda: picture.lane_state("preview") == "ready")
    viewed = puppet_layer.layer_picture(image, effects, 400)
    actual = np.frombuffer(viewed.constBits(), np.uint8).reshape(viewed.height(), viewed.width(), 4)
    moved = int(np.count_nonzero(expected[:, 605:, 3] > 200))
    leaked = int(np.count_nonzero(expected[..., :2][expected[..., 3] > 0]))
    check("Video UV: masked arm moves into the transparent margin", moved > 400 and not leaked,
          dict(arm_pixels_in_margin=moved, background_channels=leaked, width=w, height=h))
    check("Video UV: preview and export match", np.array_equal(actual, expected))
    viewed.save(str(output / "alpha-warp.png"))
    pane = QLabel(page)
    try:
        pane.setStyleSheet("background: #262433")
        pane.setPixmap(QPixmap.fromImage(viewed))
        pane.adjustSize()
        pane.move(max(0, (page.width()-pane.width())//2), max(0, (page.height()-pane.height())//2))
        pane.show()
        pane.raise_()
        wait(80)
        shot("alpha-puppet", page)
    finally:
        pane.hide()
        pane.deleteLater()
