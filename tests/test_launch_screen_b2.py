# -*- coding: utf-8 -*-
"""The launch screen. 2026-12-21, the user picked draft 「掛在播放頭上」: the wordmark comes in glyph by glyph over
a timeline of captions, pictures and sound whose playhead follows the start's stages; 兔白 hangs from the
playhead; the pictures are the covers of the last projects; at the end the wordmark flies onto Home's title and
she jumps to her corner. Timed only by design/motion_tokens.py."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QColor, QImage, QPainter


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def screen(app):
    from twobyteasr.app.launch_screen import LaunchScreen, Sprites, palette
    colors = palette('sand')
    return LaunchScreen(1000, 660, colors, Sprites.build(colors, 'zh-Hant', 1.0), 'zh-Hant', 3.0)


def _frame(screen, t, width=1000, height=660):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(screen.colors['background']))
    painter = QPainter(image)
    screen.draw(painter, t)
    painter.end()
    return image


def _differs(image, x, y, w, h, colour, step=3):
    return any(image.pixelColor(int(x + i), int(y + j)) != colour
               for i in range(0, int(w), step) for j in range(0, int(h), step))


def test_the_playhead_follows_the_stages_without_overshoot():
    from twobyteasr.app.launch_motion import STAGE_VALUE, progress_at
    values = [progress_at(t / 100, 3.0) for t in range(0, 1200)]
    assert values[0] == 0.0
    assert all(b >= a - 1e-9 for a, b in zip(values, values[1:]))       # never goes back
    assert max(values) <= STAGE_VALUE[-1] + 1e-9                         # waits below the end (no bounce)
    assert values[-1] == pytest.approx(STAGE_VALUE[-1], abs=1e-3)
    assert progress_at(1.0, 2.0) > progress_at(1.0, 6.0)                 # a quicker last start moves on sooner


def test_a_kept_start_time_sets_the_stages(app):
    from twobyteasr.app import launch_picture as lp
    assert lp._expected_load_s({'launch_s': 2.4}) == 2.4
    assert lp._expected_load_s({'launch_s': 0}) is None and lp._expected_load_s({}) is None
    assert lp._expected_load_s({'launch_s': 'x'}) is None and lp._expected_load_s({'launch_s': 99}) is None


def test_the_wordmark_comes_in_glyph_by_glyph(screen):
    background = screen.colors['background']
    first = screen.glyphs[0]
    last = screen.glyphs[-1]
    early = _frame(screen, 0.06)
    assert _differs(early, *screen.at(*first[1:]), 24, 40, background)       # the first glyph has begun
    assert not _differs(early, *screen.at(*last[1:]), 24, 40, background)    # the last not yet
    later = _frame(screen, 1.0)
    assert _differs(later, *screen.at(*last[1:]), 24, 40, background)


def _row(screen, image, y, x0, x1):
    left, top = screen.at(x0, y)
    return [image.pixelColor(x, round(top)) for x in range(round(left), round(screen.at(x1, y)[0]))]


def test_the_waveform_lights_up_where_the_playhead_has_passed(screen):
    from twobyteasr.app.launch_screen import SOUND, TRACK_W, TRACK_X
    accent = screen.colors['accent']
    image = _frame(screen, 1.4)
    middle, head = SOUND[0] + SOUND[1] / 2, screen.head(screen.progress(1.4))
    behind = _row(screen, image, middle, TRACK_X + 10, head - 6)
    ahead = _row(screen, image, middle, head + 8, TRACK_X + TRACK_W - 4)
    assert sum(colour == accent for colour in behind) > len(behind) // 5
    assert not any(colour == accent for colour in ahead)


def test_captions_lie_over_the_pictures_and_the_sound_is_last():
    # 2026-12-21, user: 「圖跟字幕的軌道要換一下」.
    from twobyteasr.app.launch_screen import CAPTIONS, PICTURES, SOUND
    assert CAPTIONS[0] + CAPTIONS[1] <= PICTURES[0] and PICTURES[0] + PICTURES[1] <= SOUND[0]


def test_the_captions_say_what_is_loaded():
    # 2026-12-21, user: no 「拿好了」「摆好了」「建好了」, 「直接說加載完之類的就好」.
    from twobyteasr.app.launch_screen import CUE_TEXT, STAGE_TEXT
    assert CUE_TEXT['zh'] == ('设置加载完', '界面加载完', '首页加载完')
    assert set(CUE_TEXT) == set(STAGE_TEXT) and all(len(words) == 3 for words in CUE_TEXT.values())


def test_a_cue_drops_in_for_each_completed_stage(screen):
    from twobyteasr.app.launch_screen import CAPTIONS, TRACK_W, TRACK_X
    assert len(screen.cues) == 3
    lefts = [x for _name, _at, x, _w in screen.cues]
    assert lefts == sorted(lefts)
    for (_n, _a, x, w), (_n2, _a2, x2, _w2) in zip(screen.cues, screen.cues[1:]):
        assert x + w <= x2                                                # never on top of each other
    assert lefts[0] >= TRACK_X and screen.cues[-1][2] + screen.cues[-1][3] <= TRACK_X + TRACK_W
    name, at, x, width = screen.cues[0]
    row = CAPTIONS[0] + 11
    accent = screen.colors['accent']
    before = _row(screen, _frame(screen, at - 0.05), row, x + 14, x + width - 14)
    after = _row(screen, _frame(screen, at + 0.5), row, x + 14, x + width - 14)
    assert sum(colour == accent for colour in before) <= 4                # at most the playhead passing there
    assert sum(colour == accent for colour in after) > len(after) * .9
    assert screen.stage(0.0) == 0 and screen.stage(at + 0.01) == 1


def _plain(colour, width=480, height=270):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    return image


def _with_covers(count, scale=1.0):
    from twobyteasr.app.launch_screen import LaunchScreen, Sprites, palette
    colors = palette('sand')
    return LaunchScreen(1640, 912, colors, Sprites.build(colors, 'zh', 1.0), 'zh', 3.0, scale=scale,
                        covers=[_plain('#1e90ff')] * count)


def test_the_pictures_are_the_covers_and_drawings_stand_in_for_missing_ones(app):
    # 2026-12-21, user: 「這些圖最好也是拿有封面縮略圖吧 這些在沒有縮略圖時再當佔位的」.
    from twobyteasr.app.launch_screen import CLIPS, PICTURES
    screen = _with_covers(2)
    image = _frame(screen, 2.3, 1640, 912)
    y = PICTURES[0] + PICTURES[1] / 2
    for index, (begin, end) in enumerate(CLIPS[:3]):
        x, top = screen.at(screen.head((begin + end) / 2), y)
        found = image.pixelColor(round(x), round(top))
        assert (found == QColor('#1e90ff')) == (index < 2), index
    # Nothing of a picture before the playhead has reached it.
    early = _frame(screen, 0.4, 1640, 912)
    x, top = screen.at(screen.head(sum(CLIPS[1]) / 2), y)
    assert early.pixelColor(round(x), round(top)) != QColor('#1e90ff')


def test_the_covers_of_the_last_projects_are_kept_and_follow_the_list(app, tmp_path):
    import json
    from twobyteasr.app import launch_art
    kept, projects = tmp_path / 'kept', []
    for index, colour in enumerate(('#ff0000', '#00ff00', '', '#0000ff')):
        folder = tmp_path / f'p{index}'
        (folder / 'preview').mkdir(parents=True)
        if colour:
            assert _plain(colour, 1920, 1080).save(str(folder / 'preview' / 'project-cover.jpg'), 'JPG', 95)
        projects.append(dict(path=str(folder / 'project.2byteproj')))
    settings = tmp_path / 'settings.json'
    settings.write_text(json.dumps(dict(recent_projects=projects)), 'utf-8')
    assert launch_art.keep(kept, settings) == 3                          # the third has none: the next one moves up
    covers = launch_art.covers(kept)
    assert [(c.width(), c.height()) for c in covers] == [launch_art.CELL] * 3
    middle = [c.pixelColor(240, 135) for c in covers]
    assert middle[0].red() > 240 and middle[1].green() > 240 and middle[2].blue() > 240
    stamp = (kept / launch_art.KEPT).stat().st_mtime_ns
    assert launch_art.keep(kept, settings) == 3 and (kept / launch_art.KEPT).stat().st_mtime_ns == stamp   # nothing new
    settings.write_text(json.dumps(dict(recent_projects=[])), 'utf-8')
    assert launch_art.keep(kept, settings) == 0 and launch_art.covers(kept) == []
    assert not (kept / launch_art.KEPT).exists()                         # a cleared list leaves no picture behind


def test_the_settings_file_is_the_studios(monkeypatch, tmp_path):
    from twobyteasr.app import launch_art
    from twobyteasr.projects import studio_project
    assert launch_art.STUDIO_FOLDER == studio_project.STUDIO_DATA_DIRNAME
    assert launch_art.settings_file() == studio_project.studio_settings_path()


def test_her_pictures_match_the_rig(app):
    """Run scripts/build_launch_bunny.py after a picture of the rig changed."""
    import runpy
    from pathlib import Path
    from twobyteasr.app import launch_art
    folder = launch_art.bunny_folder()
    script = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts' / 'build_launch_bunny.py'), run_name='x')
    import json
    rig = json.loads((folder / 'rig.json').read_text('utf-8'))
    whole = script['compose'](rig, lambda _index, _name: True)
    bunny = launch_art.Bunny(folder, 10_000)
    mine = bunny.picture(*bunny.size, 1.0)
    for x in range(0, whole.width(), 11):
        for y in range(0, whole.height(), 11):
            a, b = whole.pixelColor(x, y), mine.pixelColor(x, y)
            assert max(abs(a.red() * a.alpha() - b.red() * b.alpha()), abs(a.blue() * a.alpha() - b.blue() * b.alpha())) <= 6 * 255, (x, y)


def test_she_swings_after_the_playhead_and_never_stops_dead(screen):
    angles = [screen._pose(t / 60)[0] for t in range(0, 240)]
    assert max(angles) > .15 and min(angles) < -.15 and max(map(abs, angles)) < 1.0
    assert max(abs(b - a) for a, b in zip(angles, angles[1:])) < .1      # no jump between two frames
    late = [screen._pose(12 + t / 10)[0] for t in range(30)]             # a slow start: still alive
    assert max(late) - min(late) > .05


def test_sprites_travel_to_the_helper_process(screen, tmp_path):
    from twobyteasr.app.launch_screen import LaunchScreen, Sprites
    from twobyteasr.app import launch_art
    screen.sprites.save(str(tmp_path))
    loaded = Sprites.load(str(tmp_path))
    assert loaded.items == screen.sprites.items and loaded.atlas.size() == screen.sprites.atlas.size()
    copy = LaunchScreen(1000, 660, {k: v.name() for k, v in screen.colors.items()}, loaded, 'zh-Hant', 3.0)
    assert _frame(copy, 1.2) == _frame(screen, 1.2)                      # both drawers draw the same picture
    covers = [_plain('#1e90ff'), _plain('#808000')]
    launch_art.save_covers(covers, str(tmp_path))
    assert launch_art.load_covers(str(tmp_path)) == covers


def test_every_frame_stays_inside_its_area(screen):
    area = screen.area().toAlignedRect()
    background = screen.colors['background']
    for t in (0.1, 0.5, 1.3, 2.6, 4.0):
        image = _frame(screen, t)
        for x in range(0, 1000, 9):
            for y in range(0, 660, 9):
                if not area.contains(x, y):
                    assert image.pixelColor(x, y) == background, (t, x, y)


def test_languages_and_small_windows(app):
    from twobyteasr.app.launch_screen import LaunchScreen, Sprites, language_key, palette
    assert language_key('zh') == 'zh' and language_key('zh-Hant') == 'zh-Hant' and language_key('ko') == 'en'
    colors = palette('grape')
    small = LaunchScreen(420, 300, colors, Sprites.build(colors, 'en', 1.0), 'en', 2.0)
    from twobyteasr.app.launch_screen import CARD_W, CARD_X, STATUS_HEIGHT, STATUS_Y
    left, top, width, height = small.wordmark_rect
    assert small.unit < 1.0 and small.at(left, top)[0] >= 0 and small.at(left + width, top)[0] <= 420
    assert small.at(CARD_X, 0)[0] >= 0 and small.at(CARD_X + CARD_W, STATUS_Y + STATUS_HEIGHT)[0] <= 420
    assert small.at(0, STATUS_Y + STATUS_HEIGHT)[1] <= 300


def test_the_motion_draws_only_its_area(app, screen):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app.launch_motion import LaunchMotion
    shell = QWidget()
    base = QImage(1000, 660, QImage.Format.Format_RGB32)
    base.fill(QColor(screen.colors['background']))
    motion = LaunchMotion(shell, base, kind='first', scale=1.0, screen=screen,
                          colors={k: v.name() for k, v in screen.colors.items()})
    rects = motion._draw(1.0)
    assert rects == [screen.area()]
    assert motion.frame.pixelColor(5, 5) == screen.colors['background']
    shell.deleteLater()


def test_a_repaint_after_the_helper_took_over_shows_now_not_the_frame_of_the_hand_over(app, screen):
    """2026-12-08 (user: Home flickers as the software loads). Recorded at 30 pictures a second: about
    0.2 s before Home came in, the launch screen's bar fell from full back to about a tenth for two
    pictures. Once the helper process draws, this process's own frame stays at the hand-over (an early
    moment); when the main window appeared under the launch window Windows asked it to repaint, and
    Qt painted that old frame."""
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app.launch_motion import LaunchMotion
    shell = QWidget()
    base = QImage(1000, 660, QImage.Format.Format_RGB32)
    base.fill(QColor(screen.colors['background']))
    motion = LaunchMotion(shell, base, kind='first', scale=1.0, screen=screen,
                          colors={k: v.name() for k, v in screen.colors.items()})
    motion._draw(0.35)                              # this process's last frame before the hand-over
    early = motion.frame.copy()
    motion._handed_over.set()                       # the helper process draws from here on
    motion._began -= 2.6                            # ... and 2.6 s later the window is asked to repaint
    with motion.lock:
        motion.refresh()
    assert motion.frame != early, 'the frame for now, not the one of the hand-over'
    assert motion.frame == _frame(screen, motion.last_t), 'exactly what the helper is showing at that time'
    assert motion.last_t > 2.5
    # Stopped (it holds still while it fades): the frame it stopped on, however late the repaint comes.
    motion._stop.set()
    motion._stopped_t = motion.last_t
    held = motion.frame.copy()
    motion._began -= 5.0
    with motion.lock:
        motion.refresh()
    assert motion.frame == held
    # While this process's own thread draws, a repaint changes nothing: its frame is the current one.
    own = LaunchMotion(shell, base, kind='first', scale=1.0, screen=screen,
                       colors={k: v.name() for k, v in screen.colors.items()})
    own._draw(0.35)
    before = own.frame.copy()
    own._began -= 2.6
    with own.lock:
        own.refresh()
    assert own.frame == before
    shell.deleteLater()


def test_the_end_flies_each_half_onto_its_label_and_ends_on_home(app, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QLabel, QWidget
    from twobyteasr.app import launch_picture as lp
    from twobyteasr.app.launch_motion import LaunchMotion
    monkeypatch.setattr(lp, '_directory', lambda: tmp_path)
    window = QWidget()
    window.setStyleSheet('background: #2060c0;')
    window.setGeometry(120, 90, 1000, 660)
    window.brand = QLabel('2ByteASR', window)
    window.brand.setGeometry(110, 20, 150, 40)
    window.header_subtitle = QLabel('兔白字幕', window)
    window.header_subtitle.setGeometry(262, 20, 110, 40)
    window.show()
    app.processEvents()
    meta = dict(geometry=(120, 90, 1000, 660), theme='grape', background='#19151c', language='zh')
    shell = lp._make_shell(app, meta, 'first')
    shell.setGeometry(window.geometry())
    shell.show()
    app.processEvents()
    targets = lp._brand_targets(shell, window)
    assert targets is not None
    assert abs(targets['en'][0] - 110) <= 2 and abs(targets['zh'][0] - 262) <= 2
    screen = shell.ensure_screen()
    picture = window.grab().toImage()
    base = QImage(1000, 660, QImage.Format.Format_RGB32)
    base.fill(QColor('#19151c'))
    motion = LaunchMotion(shell, base, kind='first', scale=1.0, screen=screen, colors=shell.colors)
    motion.begin_landing(picture, (0.0, 0.0), targets, 1.5)
    motion._landing['began'] -= 0.002
    rects = motion._draw(0.0)
    assert len(rects) == 1 and rects[0].width() == 1000 and not motion.landed()   # the whole window
    start = motion.frame.pixelColor(900, 600)
    assert abs(start.blue() - 0x1c) < abs(start.blue() - 0xc0)           # at first the launch screen
    motion._landing['began'] -= screen.landing_ms() / 1000
    motion._draw(0.0)
    assert motion.landed()
    assert motion.frame.pixelColor(900, 600) == QColor('#2060c0')        # the last frame is Home alone
    assert motion.frame.pixelColor(500, 330) == QColor('#2060c0')
    # Each half is its own part of the wordmark: 2ByteASR left of 兔白字幕.
    assert screen.spans['en'][0] + screen.spans['en'][1] < screen.spans['zh'][0]
    shell.deleteLater()
    window.deleteLater()


def test_without_both_labels_the_end_fades_as_before(app, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QLabel, QWidget
    from twobyteasr.app import launch_picture as lp
    monkeypatch.setattr(lp, '_directory', lambda: tmp_path)
    window = QWidget()
    window.setGeometry(120, 90, 1000, 660)
    window.brand = QLabel('2ByteASR', window)
    window.brand.setGeometry(110, 20, 150, 40)
    window.show()
    app.processEvents()
    meta = dict(geometry=(120, 90, 1000, 660), theme='grape', background='#19151c', language='zh')
    shell = lp._make_shell(app, meta, 'first')
    shell.show()
    app.processEvents()
    assert lp._brand_targets(shell, window) is None
    assert not lp._land(shell, window)                                    # no motion, no title: the old fade
    shell.deleteLater()
    window.deleteLater()


def test_she_lands_exactly_where_her_still_stands(app, screen):
    # 2026-12-21, user: 「這鑰匙圈應該在右下角」. The last frame is the still that stays on Home.
    picture = _plain('#2060c0', 1000, 660)
    place = (820.0, 470.0, 127.0, 150.0)
    frame = QImage(1000, 660, QImage.Format.Format_RGB32)
    targets = {'en': (110.0, 20.0, 150.0, 40.0), 'zh': (262.0, 20.0, 110.0, 40.0), 'card': (20.0, 200.0, 300.0, 280.0),
               'bunny': place}
    painter = QPainter(frame)
    screen.draw_landing(painter, screen.landing_ms(), picture, (0.0, 0.0), targets, 3.0)
    painter.end()
    expected = picture.copy()
    painter = QPainter(expected)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(int(place[0]), int(place[1]), screen.bunny.picture(place[2], place[3], 1.0))
    painter.end()
    for x in range(800, 960, 3):
        for y in range(450, 640, 3):
            a, b = frame.pixelColor(x, y), expected.pixelColor(x, y)
            assert max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue())) <= 24, (x, y)
    assert frame.pixelColor(500, 330) == QColor('#2060c0')               # the timeline is gone
    # Without a place for her she fades with the timeline.
    painter = QPainter(frame)
    screen.draw_landing(painter, screen.landing_ms(), picture, (0.0, 0.0), {k: targets[k] for k in ('en', 'zh')}, 3.0)
    painter.end()
    assert frame.pixelColor(880, 540) == QColor('#2060c0')


def test_the_still_is_handed_over_once_and_only_on_its_own_page(app):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app import launch_picture as lp
    window, page, other = QWidget(), QWidget(), QWidget()
    still = window._launch_bunny = QWidget(page)
    assert lp.take_still(window, page) is still and lp.take_still(window, page) is None
    window._launch_bunny = still
    assert lp.take_still(window, other) is None and still.isHidden() and '_launch_bunny' not in window.__dict__


def test_her_corner_is_the_chats_corner():
    from twobyteasr.app.bunny_chat import BunnyChat
    from twobyteasr.design.bunny_mascot import RESIDENT_HEIGHT, RESIDENT_MARGIN
    assert (RESIDENT_HEIGHT, RESIDENT_MARGIN) == (BunnyChat.MASCOT_HEIGHT, BunnyChat.MARGIN)


def test_the_group_is_centred_and_grows_with_big_windows(app):
    # 2026-11-23 (user: the launch screen sat high and small in a big window).
    from twobyteasr.app.launch_screen import FRAME_H, FRAME_W, UNIT_MAX, LaunchScreen, Sprites, STATUS_HEIGHT, STATUS_Y, palette, unit_for
    colors = palette('sand')
    for width, height in ((1320, 880), (2194, 1234)):
        screen = LaunchScreen(width, height, colors, Sprites.build(colors, 'zh-Hant', 1.0), 'zh-Hant', 3.0)
        left, top, wide, _h = screen.wordmark_rect
        middle = (screen.at(0, top)[1] + screen.at(0, STATUS_Y + STATUS_HEIGHT)[1]) / 2
        assert abs(middle - height / 2) < height * 0.06
        assert abs(screen.at(left + wide / 2, 0)[0] - width / 2) < 1
        assert screen.unit == unit_for(width, height)
    assert unit_for(FRAME_W, FRAME_H) == 1.0 and unit_for(4000, 3000) == UNIT_MAX and unit_for(820, 456) == 0.5
