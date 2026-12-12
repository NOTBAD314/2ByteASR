"""Whole looks for the 章节进度条, and the small pictures that show them (2026-12-09, user).

The user wanted to swap the bar's whole appearance at once instead of only its sizes and colours.
A look is a set of ``chapter_progress_bar.LOOK_KEYS`` values; applying one resets every other
look key to its default, so two looks never mix. Where the bar sits and its chapters stay.
Looks the user saves (``my looks``) live in the user's settings, not in the project.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

from . import chapter_progress_bar as bar

LOOKS = (
    ('soft', '柔和默认', {}),
    ('hairline', '极简细线', dict(height=4, radius=2, gap=4, plate='none', track_opacity=35, played='#ffffff',
                              current='#ffffff', title_mode='current', title_size=24, playhead='line',
                              playhead_size=26)),
    ('neon', '霓虹', dict(height=8, radius=4, gap=8, plate='none', shadow=False, track='#2a1a4a', track_opacity=70,
                        played='#00e5ff', played_end='#ff3df2', current='#8a6cff', glow=70, title_color='#e8fbff',
                        playhead_size=26)),
    ('glass', '毛玻璃胶囊', dict(height=12, radius=6, plate='glass', plate_opacity=30, track_opacity=28,
                              played='#ffffff', current='#ffffff', playhead='capsule', playhead_size=26)),
    ('sport', '体育斜切', dict(shape='slant', height=18, plate_color='#0b1020', plate_opacity=70, track_opacity=22,
                            played='#ffcc00', current='#ffffff', title_size=24, title_color='#ffcc00',
                            playhead='triangle', playhead_color='#ffcc00')),
    ('steps', '箭头步骤', dict(shape='arrow', height=34, gap=4, plate='none', track_opacity=30, played='#3ddc97',
                            current='#a7f3d0', title_mode='inside', title_size=22, playhead='none')),
    ('beads', '串珠', dict(shape='beads', height=14, gap=10, track_opacity=40, played='#ff8fb1', current='#ffd1dc',
                         playhead_color='#ff8fb1', playhead_size=24)),
    ('candy', '糖果条纹', dict(fill='stripes', height=16, radius=8, played='#ff5c8a', played_end='#ffb347',
                            current='#ffd166', playhead='capsule')),
    ('comic', '漫画描边', dict(height=20, radius=4, gap=8, plate='none', shadow=False, track_opacity=92,
                            played='#ffd400', current='#ffffff', outline='#111111', outline_width=4,
                            title_mode='inside', title_size=22, title_color='#111111', playhead='text',
                            playhead_text='★', playhead_color='#ff3b30', playhead_size=40)),
    ('wire', '线框', dict(fill='outline', height=12, radius=6, gap=8, plate='none', track_opacity=80,
                        played='#ffffff', current='#ffd166')),
    ('retro', '复古像素', dict(height=14, radius=0, gap=3, plate='none', track='#000000', track_opacity=60,
                            played='#39ff14', current='#b8ff9f', outline='#000000', outline_width=2,
                            title_color='#39ff14', playhead='triangle', playhead_color='#39ff14')),
    ('bunny', '兔白', dict(height=12, radius=6, plate_color='#3a1d2b', plate_opacity=45, track_opacity=35,
                         played='#ff8fb1', played_end='#ffc2d4', current='#ffe3ec', title_color='#fff0f5',
                         playhead='image', playhead_image='builtin:bunny', playhead_size=56)),
)
LOOK_NAMES = {key: name for key, name, _values in LOOKS}
MY_LOOKS_KEY = 'studio/chapter_bar_my_looks'
MY_LOOKS_LIMIT = 24


def look_values(values) -> dict:
    """Every look key: ``values`` where given (and valid), the default elsewhere."""
    source = values if isinstance(values, dict) else {}
    merged = dict(bar.DEFAULT, **{key: source[key] for key in bar.LOOK_KEYS if key in source})
    whole = bar.normalized(dict(merged, enabled=True))
    return {key: whole[key] for key in bar.LOOK_KEYS}


def builtin(key) -> dict:
    for look_key, _name, values in LOOKS:
        if look_key == key:
            return dict(look_values(values), look=key)
    raise KeyError(key)


def current_values(setting) -> dict:
    """The look part of a setting (what 存为我的外观 keeps)."""
    return {key: setting[key] for key in bar.LOOK_KEYS if key != 'look'}


def matching_look(setting) -> str:
    """The built-in look ``setting`` still is, or '' once anything was changed by hand."""
    mine = current_values(setting)
    for key, _name, values in LOOKS:
        theirs = look_values(values)
        if all(mine[name] == theirs[name] for name in mine):
            return key
    return ''


# ---- my looks (the user's settings, never the project)

def parse_my_looks(text) -> list[dict]:
    try:
        rows = json.loads(text) if text else []
    except (TypeError, ValueError):
        return []
    looks = []
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and isinstance(row.get('look'), dict):
            name = str(row.get('name') or '').strip()[:24] or '我的外观'
            looks.append(dict(name=name, look=current_values(look_values(row['look']))))
    return looks[:MY_LOOKS_LIMIT]


def dump_my_looks(looks) -> str:
    return json.dumps([dict(name=look['name'], look=look['look']) for look in looks[:MY_LOOKS_LIMIT]],
                      ensure_ascii=False, sort_keys=True)


# ---- thumbnails

SAMPLE_CHAPTERS = tuple(dict(id=f'sample{index}', start_ms=index * 5000, end_ms=(index + 1) * 5000, title=title)
                        for index, title in enumerate(('开场', '正文', '高潮', '结尾')))
SAMPLE_MS = 12400


def thumbnail(values, width=132, height=44) -> QImage:
    """The look on a small picture: the bar at full size on a tall sample frame, cut around it.

    Drawn 2.6 times as large as the tile, so a 26 px title still fits its chapter (at twice the
    size the app's own font cut 「开场」 to 「…」 in the real window)."""
    factor = 2.6
    render_w, render_h = round(width * factor), 1080
    setting = bar.normalized(dict(look_values(values), enabled=True, chapters=list(SAMPLE_CHAPTERS),
                                  position='custom', y=50, margin=16))
    frame = QImage(render_w, render_h, QImage.Format.Format_ARGB32_Premultiplied)
    sky = QLinearGradient(QPointF(0, 0), QPointF(render_w, render_h))
    sky.setColorAt(0, QColor('#33476b'))
    sky.setColorAt(.55, QColor('#5b4a78'))
    sky.setColorAt(1, QColor('#b7795f'))
    painter = QPainter(frame)
    painter.fillRect(frame.rect(), sky)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    bar.paint(painter, render_w, render_h, setting, SAMPLE_MS, canvas=frame, cache=False)
    painter.end()
    layout = bar.Layout(setting, render_w, render_h)
    box = layout.bounds()
    middle = (box.top() + box.bottom()) / 2 - (layout.title_room / 4 if layout.title_room else 0)
    crop = QRectF(0, middle - height * factor / 2, render_w, height * factor).toAlignedRect().intersected(frame.rect())
    return frame.copy(crop).scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
