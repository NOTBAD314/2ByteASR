"""兔白 for the launch screen, in few pictures: what is behind her ears, each ear, the rest of her, and her
blink and open mouth as patches on that rest (assets/mascot/bunny/launch.png + launch.json).

The launch screen draws her before the application is imported and from a small helper process, so it
cannot read the 26 pictures of her rig. Run this again when a picture of the rig changes
(``tests/test_launch_screen_b2.py`` compares the kept pictures with the rig).
"""
import json
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QImage, QPainter

FOLDER = Path(__file__).resolve().parents[1] / 'assets' / 'mascot' / 'bunny'
EARS = {'左耳': 'left', '右耳': 'right'}
GLARES = ('反光', '反光2')                 # the light that now and then passes over her glasses and keys


def compose(rig, wanted, *, eyes='eyes', mouth='mouthClosed') -> QImage:
    """The layers ``wanted(index, name)`` picks, on the rig's canvas cut to her body."""
    left, top, width, height = rig['trim']
    out = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    with QPainter(out) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for index, layer in enumerate(rig['layers']):
            role = layer['role']
            if (role in ('eyes', 'blink') and role != eyes) or (role.startswith('mouth') and role != mouth):
                continue
            if layer['name'] not in GLARES and wanted(index, layer['name']):
                at = QPointF(*layer['shift']) - QPointF(left, top)
                painter.drawImage(at, QImage(str(FOLDER / layer['img'])))
    return out


def drawn(image: QImage) -> QRect:
    box = QRect()
    for y in range(image.height()):
        xs = [x for x in range(image.width()) if image.pixelColor(x, y).alpha()]
        if xs:
            box = box.united(QRect(xs[0], y, xs[-1] - xs[0] + 1, 1))
    return box


def changed(one: QImage, other: QImage) -> QRect:
    box = QRect()
    for y in range(one.height()):
        xs = [x for x in range(one.width()) if one.pixel(x, y) != other.pixel(x, y)]
        if xs:
            box = box.united(QRect(xs[0], y, xs[-1] - xs[0] + 1, 1))
    return box


def build(folder: Path) -> None:
    rig = json.loads((folder / 'rig.json').read_text('utf-8'))
    left, top, width, height = rig['trim']
    first_ear = min(i for i, layer in enumerate(rig['layers']) if layer['name'] in EARS)
    last_ear = max(i for i, layer in enumerate(rig['layers']) if layer['name'] in EARS)
    front = compose(rig, lambda index, _name: index > last_ear)
    parts = {'back': compose(rig, lambda index, _name: index < first_ear), 'front': front}
    for name, side in EARS.items():
        parts[side] = compose(rig, lambda _index, layer, name=name: layer == name)
    patches = {'blink': compose(rig, lambda index, _name: index > last_ear, eyes='blink'),
               'open': compose(rig, lambda index, _name: index > last_ear, mouth='mouthOpen')}
    boxes = {name: drawn(image) for name, image in parts.items()}
    for name, image in patches.items():
        boxes[name] = changed(front, image)
        parts[name] = image
        box = boxes[name]
        assert all(image.pixelColor(x, y).alpha() == 255 for x in range(box.left(), box.right() + 1)
                   for y in range(box.top(), box.bottom() + 1)), f'{name}: a patch must cover what is under it'
    gap, y = 4, 0
    sheet = QImage(max(box.width() for box in boxes.values()), sum(box.height() + gap for box in boxes.values()),
                   QImage.Format.Format_ARGB32_Premultiplied)
    sheet.fill(Qt.GlobalColor.transparent)
    entries = {}
    with QPainter(sheet) as painter:
        for name, box in boxes.items():
            painter.drawImage(QPointF(0, y), parts[name], box)
            entries[name] = dict(sheet=[0, y, box.width(), box.height()], at=[box.x(), box.y()])
            y += box.height() + gap
    pivots = {EARS[layer['name']]: [round(layer['pivot'][0] - left, 1), round(layer['pivot'][1] - top, 1)]
              for layer in rig['layers'] if layer['name'] in EARS}
    sheet.save(str(folder / 'launch.png'), 'PNG', 20)
    data = dict(size=[width, height], ring=[rig['ring'][0] - left, rig['ring'][1] - top], pivots=pivots, parts=entries)
    (folder / 'launch.json').write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', 'utf-8', newline='\n')
    print(sheet.width(), sheet.height(), (folder / 'launch.png').stat().st_size // 1024, 'KB', boxes)


if __name__ == '__main__':
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else FOLDER)
