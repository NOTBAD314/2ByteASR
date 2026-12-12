"""2026-12-09 (user): whole looks for the 章节进度条, AI 设计, pictures for the bar and the playhead.

Old settings still draw what they drew (the new keys default to the old drawing); every built-in look
draws inside its bounds and stays cheap per frame; shapes, fills, glow, outline, plate colour and
skin pictures change the pixels they should; the AI answer is checked before it is used; a look is
one undo step; my looks live in the user's settings. The windows that use them are tested in
tests/test_chapter_wizard.py (2026-12-10: the old window's looks card is the wizard's step ②).
"""
import json
import time
from types import SimpleNamespace

import numpy as np
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from tests.test_chapter_bar import CHAPTERS, array, frame, setting
from twobyteasr.playback import chapter_bar_looks as looks
from twobyteasr.playback import chapter_progress_bar as bar

app = QApplication.instance() or QApplication([])


def painted(current, time_ms=3000, size=(640, 360), colour='#000000'):
    picture = frame(*size, colour)
    bar.paint_on(picture, current, time_ms)
    return picture


def test_new_keys_default_to_the_old_drawing():
    old = dict(enabled=True, chapters=CHAPTERS, plate='tint', shadow=True, playhead='dot', title_mode='above')
    filled = dict(old, shape='round', fill='solid', outline='', outline_width=2, glow=0, plate_color='#000000',
                  track_image='', played_image='', image_fit='stretch', playhead_text='★', look='')
    assert bar.normalized(old) == bar.normalized(filled)
    assert array(painted(bar.normalized(old))).tolist() == array(painted(bar.normalized(filled))).tolist()
    odd = bar.normalized(dict(old, shape='zigzag', fill=3, outline='nope', glow=900, playhead='laser', plate_color=''))
    assert (odd['shape'], odd['fill'], odd['outline'], odd['glow'], odd['playhead'], odd['plate_color']) == (
        'round', 'solid', '', 100, 'dot', '#000000')
    assert set(bar.LOOK_KEYS).isdisjoint({'enabled', 'chapters', 'position', 'edge', 'y', 'margin'})


def test_every_builtin_look_draws_inside_its_bounds_and_stays_cheap():
    assert len(looks.LOOKS) >= 10 and len({key for key, _n, _v in looks.LOOKS}) == len(looks.LOOKS)
    plain = array(frame(1920, 1080, '#336699'))
    for key, name, values in looks.LOOKS:
        current = bar.normalized(dict(looks.builtin(key), enabled=True, chapters=CHAPTERS))
        picture = frame(1920, 1080, '#336699')
        bar.paint_on(picture, current, 2500)
        ys, xs = np.nonzero(np.any(array(picture) != plain, axis=2))
        assert len(xs), key
        box = bar.Layout(current, 1920, 1080).bounds()
        assert box.left() - 1 <= xs.min() and xs.max() <= box.right() + 1, key
        assert box.top() - 1 <= ys.min() and ys.max() <= box.bottom() + 1, key
        # Played frames reuse the chapter's pictures: a frame stays a few drawImage calls.
        target = frame(1920, 1080, '#336699')
        painter = QPainter(target)
        bar.paint(painter, 1920, 1080, current, 2600)
        started = time.perf_counter()
        for step in range(20):
            bar.paint(painter, 1920, 1080, current, 2600 + step * 16)
        painter.end()
        assert (time.perf_counter() - started) / 20 < .004, (key, 'per frame')
        assert looks.matching_look(current) == key, key
        assert not looks.thumbnail(values).isNull()


def test_shapes_fills_glow_outline_and_plate_colour_change_the_picture():
    base = setting(height=40)
    reference = array(painted(base))
    for change in (dict(shape='slant'), dict(shape='arrow'), dict(shape='beads'), dict(fill='stripes'),
                   dict(fill='outline'), dict(glow=80), dict(outline='#ffffff', outline_width=4)):
        assert (array(painted(setting(height=40, **change))) != reference).any(), change
    tinted = array(painted(setting(plate='tint', plate_opacity=100, plate_color='#00ffff')))
    assert (tinted[:, :, 1:] > 200).all(axis=2).sum() > 200          # a cyan plate
    # Beads: round dots with gaps, and the bar still fills only up to the playhead.
    beads = array(painted(setting(height=40, shape='beads', played='#ff0000', track='#0000ff'), 1000))
    layout = bar.Layout(setting(height=40), 640, 360)
    row = beads[round(layout.middle)]
    reds = np.nonzero((row[:, 0] > 200) & (row[:, 2] < 60))[0]
    assert len(reds) and reds.max() <= layout.x_at(1000) + 1
    gaps = np.nonzero(np.all(row[round(layout.x0):round(layout.x_at(2000))] < 30, axis=1))[0]
    assert len(gaps) > 5                                               # space between the beads


def test_skin_pictures_fill_the_parts_and_a_missing_one_falls_back(tmp_path):
    strip = QImage(200, 20, QImage.Format.Format_ARGB32)
    for x in range(200):
        for y in range(20):
            strip.setPixelColor(x, y, QColor('#00ff00') if x < 100 else QColor('#ffff00'))
    path = tmp_path / 'strip.png'
    assert strip.save(str(path))
    played = array(painted(setting(height=40, played_image=str(path)), 6000))
    layout = bar.Layout(setting(height=40), 640, 360)
    middle = played[round(layout.middle)]
    assert tuple(middle[round(layout.x0 + 10)]) == (0, 255, 0)        # stretched: green on the left half
    assert tuple(middle[round(layout.x1 - 10)]) == (255, 255, 0)      # yellow on the right half
    tiled = array(painted(setting(height=40, played_image=str(path), image_fit='tile'), 6000))
    assert (tiled != played).any()
    unplayed = array(painted(setting(height=40, track_image=str(path)), 0))
    assert tuple(unplayed[round(layout.middle), round(layout.x1 - 10)]) == (255, 255, 0)
    missing = setting(height=40, played_image=str(tmp_path / 'gone.png'))
    assert bar.image_missing(missing['played_image'])
    assert array(painted(missing, 6000)).tolist() == array(painted(setting(height=40), 6000)).tolist()


def test_bunny_and_text_playheads_draw_at_the_playhead():
    assert bar.image_path('builtin:bunny').is_file() and not bar.image_missing('builtin:bunny')
    for change in (dict(playhead='image', playhead_image='builtin:bunny', playhead_size=60),
                   dict(playhead='text', playhead_text='★', playhead_color='#ffffff', playhead_size=60),
                   dict(playhead='text', playhead_text='🐰', playhead_size=60)):
        current = setting(height=10, **change)
        with_head = array(painted(current, 3000))
        without = array(painted(setting(height=10), 3000))
        ys, xs = np.nonzero(np.any(with_head != without, axis=2))
        assert len(xs) > 50, change
        x = bar.Layout(current, 640, 360).x_at(3000)
        assert abs((xs.min() + xs.max()) / 2 - x) < 12, change


def test_ai_answers_are_checked_before_use():
    from twobyteasr.studio.chapter_bar_ai import AI_KEYS, LookDesignError, design_look, parse_design
    answer = {'name': '赛博霓虹夜', 'look': dict(shape='slant', glow=500, height=-4, played='#00ffee', track='blue?',
                                              playhead='image', playhead_image='C:/evil.png', title_mode='inside',
                                              track_image='C:/x.png', title_font='Comic Sans', enabled=False)}
    name, values = parse_design('```json\n' + json.dumps(answer, ensure_ascii=False) + '\n```')
    assert name == '赛博霓虹夜' and values['look'] == 'ai:赛博霓虹夜'
    assert values['shape'] == 'slant' and values['glow'] == 100 and values['height'] == 2
    assert values['played'] == '#00ffee' and values['track'] == bar.DEFAULT['track']
    assert values['playhead'] == 'dot' and values['playhead_image'] == ''     # no pictures from the model
    assert values['track_image'] == '' and values['title_font'] == '' and 'enabled' not in values
    assert set(values) == set(bar.LOOK_KEYS)
    assert parse_design('{"name": "兔", "look": {"playhead": "image", "playhead_image": "builtin:bunny"}}')[1][
        'playhead_image'] == 'builtin:bunny'
    for bad in ('不是 JSON', '{"name": "x"}', '[]'):
        try:
            parse_design(bad)
        except LookDesignError:
            pass
        else:
            raise AssertionError(bad)

    calls = []

    class Provider:
        def complete(self, messages, **options):
            calls.append((messages, options))
            return json.dumps({'name': '更亮', 'look': {'played': '#ffffff'}})

    name, values = design_look('  再亮一点 ', setting(played='#123456'), provider=Provider())
    messages, options = calls[0]
    sent = json.loads(messages[1]['content'])
    assert sent['description'] == '再亮一点' and sent['现在的样子']['played'] == '#123456'
    assert set(sent['现在的样子']) == set(AI_KEYS)
    assert options['json_schema']['required'] == ['name', 'look'] and options['response_format'] == {'type': 'json_object'}
    assert name == '更亮' and values['played'] == '#ffffff'
    try:
        design_look('   ', provider=Provider())
    except LookDesignError:
        pass
    else:
        raise AssertionError('an empty description reached the model')


def test_my_looks_round_trip_and_drop_broken_rows():
    rows = [dict(name='一号', look=dict(shape='beads', glow=20)), dict(name='', look=dict(height=900)), 'junk',
            dict(name='没外观')]
    parsed = looks.parse_my_looks(json.dumps(rows))
    assert [row['name'] for row in parsed] == ['一号', '我的外观']
    assert parsed[0]['look']['shape'] == 'beads' and parsed[1]['look']['height'] == 80
    assert looks.parse_my_looks(looks.dump_my_looks(parsed)) == parsed
    assert looks.parse_my_looks('{broken') == [] and looks.parse_my_looks('') == []
    assert len(looks.parse_my_looks(json.dumps([dict(name=str(i), look={}) for i in range(40)]))) == looks.MY_LOOKS_LIMIT


def _window():
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.studio.chapter_bar_tuning import LookTuning
    from twobyteasr.studio.chapter_bar_ui import build_chapter_bar_card
    page = QWidget()
    page.project = SubtitleProject(media=StudioMedia(path='', duration_ms=6000, width=1920, height=1080),
                                   styles=[SubtitleStyle('default', 'Default')], cues=[StudioCue('c0', 0, 1000, '字幕')])
    page.undo_stack = QUndoStack(page)
    page.timeline = SimpleNamespace(playhead_ms=2500)
    page._sync_video_compositor = lambda *_: None
    build_chapter_bar_card(page, QVBoxLayout(page))
    page.chapter_bar.duration_ms = lambda: 6000
    page.chapter_bar_switch.click()
    control = page.chapter_bar
    panel = LookTuning(page, control.current, lambda label, **changes: control.update(label, **changes),
                       lambda **changes: control.preview(dict(control.stored(), **changes)))
    control.changed.connect(panel.refresh)
    panel.refresh()
    return page, panel


def test_shape_and_playhead_settings_in_more_tuning():
    """The looks, AI 设计 and my looks are the 章节向导's step ② (tests/test_chapter_wizard.py); its
    「更多细调」 drawer (2026-12-10) keeps the hand settings: a shape, a slider, the text playhead's words
    and the name of the playhead's picture."""
    page, panel = _window()
    try:
        state = lambda: page.project.studio_state['chapter_bar']
        assert panel.shape.currentData() == 'round' and panel.findChild(type(panel.shape), 'chapter_bar_fill')
        before = page.undo_stack.count()
        panel.shape.setCurrentIndex(panel.shape.findData('beads'))
        panel.shape.activated.emit(panel.shape.currentIndex())
        assert state()['shape'] == 'beads' and page.undo_stack.count() == before + 1
        glow = next(row for row in panel._rows if row.key == 'glow')
        glow.spin.setValue(40.)                                 # moving: previewed, not written
        assert page.chapter_bar.current()['glow'] == 40 and state()['glow'] != 40
        glow.spin.editingFinished.emit()
        assert state()['glow'] == 40 and page.undo_stack.count() == before + 2

        page.chapter_bar.update('播放头', playhead='image', playhead_image='builtin:bunny')
        assert '兔白' in panel.image_name.text() and panel.playhead_text.isHidden()
        panel.playhead_text.setText('🐰')
        panel.playhead_text.editingFinished.emit()
        assert state()['playhead'] == 'text' and state()['playhead_text'] == '🐰'
        assert not panel.playhead_text.isHidden() and panel.image_name.isHidden()
    finally:
        panel.deleteLater()
        page.deleteLater()
