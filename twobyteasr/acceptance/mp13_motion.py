"""Motion checks in the running workbench, with the very module the compositor loaded."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QEvent, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel

from ..playback import content_layer as cl, paint_store as ps, text_fonts
from ..timeline import content_shapes as cs, content_text as ct, content_paint as cp
from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec


def run(page, output, check, wait, shot, seek):
    from ..playback.video_compositor import layer_geometry
    kernel = cl.module('render_text')
    path = Path(kernel.__file__).resolve()
    check('Loaded motion module', path.is_file(), dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest()))

    def show(images, name):
        w = max(i.width() for i in images)
        h = sum(i.height() for i in images)
        sheet = QImage(w, h, QImage.Format_ARGB32)
        sheet.fill(0xff29252e)
        top = 0
        with QPainter(sheet) as painter:
            for image in images:
                painter.drawImage(0, top, image)
                top += image.height()
        label = QLabel(page, Qt.Tool)
        label.setPixmap(QPixmap.fromImage(sheet))
        label.show()
        wait(100)
        shot(name, label)
        label.close()
        label.deleteLater()

    def create(kind, doc):
        known = {c.id for t in page.project.video_tracks for c in t.clips}
        spec = GeneratorSpec(kind, width=int(doc['doc']['size'][0]), height=int(doc['doc']['size'][1]), duration_ms=3500)
        page.undo_stack.push(CreateGeneratorCommand(page.project, spec, 0, ''))
        track, clip = next((t, c) for t in page.project.video_tracks for c in t.clips if c.id not in known)
        clip.effects = {**clip.effects, ct.KEY: doc}
        page._ensure_timeline_lane_space()
        page.timeline.refresh_media_graph()
        page._video_clip_selected(track.id, clip.id)
        page._sync_video_compositor(0)
        wait(450)
        return track.id, clip.id

    def raster(layer, transform=None):
        size = list(map(int, layer['doc']['size']))
        effects = {cl.KEY: layer}
        local, matrix = layer_geometry(640, 360, dict(transform=transform or {}, effects=effects), *size)
        view = cl.viewport(effects, local, matrix, 640, 360)
        image = QImage(*size, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        image = cl.layer_picture(image, effects, 0, view=view)
        canvas = QImage(640, 360, QImage.Format_ARGB32)
        canvas.fill(Qt.transparent)
        with QPainter(canvas) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setTransform(matrix)
            p.drawImage(cl.drawing_box(local, view), image)
        return canvas

    def pixels(image):
        return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4).copy()

    def title(**doc):
        return ct.clean(dict(kind='text', doc=dict(size=[640, 360], text='题', style=dict(size=64),
            paint=dict(fill=dict(color='#ffffff'), strokes=[dict(width=3, color='#171717')]), **doc)))

    text = title()
    text_fonts._read(ct.fonts_of(text))
    def on_path(offset):
        return title(para=dict(align='start'), path=dict(offset=offset, source=dict(type='path', closed=False,
            pts=[[120, 210, 120, 210, 120, 210], [600, 210, 600, 210, 600, 210]])))

    frames = [raster(on_path(x)) for x in (447, 449, 480, 500, 540)]
    counts = [int(np.count_nonzero(pixels(i)[..., 3])) for i in frames]
    check('Open tangent through end, then off canvas', min(counts[:2]) > 300 and counts[1] > counts[2] > counts[3] > counts[4] == 0, counts)
    show([i.copy(410, 125, 230, 112) for i in frames], 'open-end')
    def left(indent):
        img = raster(title(para=dict(align='start', indent=indent), frame=dict(x=80, y=100)))
        return int(np.where(pixels(img)[..., 3])[1].min())
    check('Native paragraph indent', left(32)-left(0) == 32)

    seek(page, 0)
    base = page.undo_stack.index()
    try:
        track, clip = create('text', text)
        card = page.text_card
        card.more_bar.setChecked(True)
        for field in ('style.baseline', 'style.scale_x', 'style.scale_y', 'para.space', 'para.indent', 'frame.w'):
            card.diamonds[field][0].click()
        wait(150)
        shot('text-fields', card.card)
        card.tabs[2].click()
        wait(160)
        check('Layout tracks in animation tab', len(card.tracks.extra) == 6 and card.tracks.isVisible())
        shot('text-tracks', card.card)
        check('Convert to shapes', card.convert_to_shapes())
        page._video_clip_selected(track, clip)
        wait(500)
        shape = page.shape_card
        item = shape.stored_layer()['doc']['items'][0]
        ink = pixels(raster(shape.stored_layer()))
        check('Compound glyph and stroke first', len(shape.diagram.others) >= 2 and shape.diagram.isVisible()
              and item.get('paint_order') == 'stroke_first' and int((ink[..., 0] > 240).sum()) > 180,
              dict(paths=len(item['paths']), order=item.get('paint_order')))
        shot('converted-glyph', shape.card)
        samples = []
        for op in ('wave','roughen','bend','mirror','scatter','trim_op'):
            from ..timeline import shape_operators as so
            effect = so.new_op(op)
            if op == 'trim_op':
                effect['end'] = .7
            if op == 'mirror':
                effect.update(center_x=-64, center_y=-20)
            sample = cs.clean(dict(kind='shape', doc=dict(size=[640, 360], items=[dict(
                paths=[dict(type='ellipse', cx=-45, cy=-26, rx=34, ry=22)], ops=[effect],
                stroke=dict(on=True, width=5, color='#ffc33f'), fill=dict(on=True, color='#cf4784'))])))
            def rendered(layer):
                return raster(layer, dict(position_x=.8, position_y=.82)).copy(0, 0, 190, 112)
            actual = rendered(sample)
            raw = cs.deep(sample)
            raw['doc']['items'][0]['ops'] = []
            changed = int(np.count_nonzero(pixels(actual) != pixels(rendered(raw))))
            check('Outside original x/y: '+op, changed > 0 and bool(pixels(actual)[...,3].any()), changed)
            samples.append(actual)
        show(samples, 'six-effects')

        small = cp.new_layer(160, 160)
        small = ps.set_strokes(small, 'd1', [cp.clean_stroke(dict(tool='ink', size=13, color='#f98ea6',
            samples=[[x*64, y*64, 900, 0, 0, 0, 10] for x,y in [(22,30),(80,120),(133,45)]]))])
        owner, _ = create('paint', small)
        brush = page.paint_card
        brush.refresh()
        before = raster(brush.stored_layer(), brush.target()[1].transform)
        shot('paint-before', brush.card)
        brush.expand_canvas.click()
        wait(300)
        after = raster(brush.stored_layer(), brush.target()[1].transform)
        delta = float(np.abs(pixels(before).astype(int)[...,3]-pixels(after)[...,3]).mean())
        check('Expand brush without moving ink', delta < .02 and pixels(before)[...,3].any()
              and brush.stored_layer()['doc']['size'] == [640,360], delta)
        show([before,after], 'ink-registration')
        shot('paint-after', brush.card)
        page.undo_stack.undo()
        wait(200)
        check('Restore all drawings in one undo', brush.stored_layer() == small)
        drag(page, owner, track, check, shot, wait)
    finally:
        page.undo_stack.setIndex(base)
        wait(350)


def drag(page, owner, target, check, shot, wait):
    from ..studio import timeline_lane_target as lanes
    t = page.timeline
    def send(kind, y):
        pos = QPointF(t._time_to_x(1500), y)
        button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
        QApplication.sendEvent(t, QMouseEvent(kind, pos, t.mapToGlobal(pos), button, buttons, Qt.NoModifier))
    def geometry():
        return [(k, r.y(), b) for k, r, b in lanes.lane_groups(t)]
    before = geometry()
    y = t._video_track_rect(owner).center().y()
    edge = t._video_track_rect(target).bottom()
    send(QEvent.MouseButtonPress, y)
    states = []
    for step in (0,1,-1,2,-2):
        send(QEvent.MouseMove, edge + step)
        wait(35)
        trial = t._clip_drag or {}
        states.append((trial.get('new_track_index'), trial.get('target_track_id'), geometry() == before))
    shot('cross-track', t)
    check('Stable cross-track drag', (t._clip_drag or {}).get('moved') and len(set(states)) == 1
          and states[0][-1] and states[0][1] != owner and lanes.painting_snapshot(t._clip_drag) is None, states)
    send(QEvent.MouseButtonRelease, edge)
