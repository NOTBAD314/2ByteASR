"""What a character acts out and says as rows under her clip (``studio/timeline_puppet_acts.py``): the real timeline of a
Studio page, offscreen, with a fake engine and stand-ins for her faces."""
from __future__ import annotations

import ast
import copy
import json

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage

from twobyteasr.puppet import acts
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.studio import puppet_pictures, puppet_session, puppet_speech
from twobyteasr.studio.timeline_puppet_acts import ACTS, SPEECH
from twobyteasr.timeline.studio_media_commands import media_graph_command

from . import test_timeline_puppet_rows as rows_tests
from .test_puppet_project import data_root  # noqa: F401
from .test_puppet_rig_ui import character
from .test_timeline_puppet_rows import (ALT, FOOT, MOVE, PRESS, RELEASE, ROOT, ROW, TWICE, Lane, bind,  # noqa: F401
                                        drawn, menu_at, menus, one_page, page, quiet_hooks, rectangles, settle, swings, upper, whole)
from .test_w2e_object_mask_and_tracking import await_gui

LONG = 6000
SPOKEN = {'speaker': '', 'cues': '', 'settings': {}, 'span': [0, LONG], 'channels': ['param:mouth_form']}
FACE = QColor('#12d6c8')


def act(name, start, end, expression='smile', **values):
    return {'id': name, 'start_ms': start, 'end_ms': end, 'strength': 1., 'expression': expression, **({'values': values} if values else {})}


class Stage(Lane):
    """The character of ``test_puppet_rig_ui`` on V2 for six seconds, all of them in view."""

    @property
    def record(self):
        return self.clip.effects[KEY]

    @property
    def session(self):
        return puppet_session.of(self.page)

    @property
    def spans(self):
        return [(item['start_ms'], item['end_ms']) for item in acts.listed(self.record)]

    def strip(self, strip=ACTS):
        return next((rect for part, rect in self.rows.rows('V2') if part is strip), None)

    def at(self, ms, strip=ACTS):
        return QPointF(self.rows.acts.x(self.clip, ms), self.strip(strip).center().y())

    def menu(self, ms, strip=ACTS):
        """The right button there, with all of the clip in view: a seek brings the view along, a moment later."""
        self.timeline.set_visible_window(0, LONG)
        at = self.at(ms, strip)
        assert self.timeline.TRACK_HEADER_WIDTH < at.x() < self.timeline._content_right()
        menu_at(self, at)

    def write(self, **changes):
        self.session.edit('写', lambda document, record: (document, {**record, **changes}))
        settle()


@pytest.fixture
def faces(monkeypatch):
    """Her faces: nothing until ``ready``, then one colour."""
    class Faces:
        ready, asked = True, []
    image = QImage(60, 60, QImage.Format.Format_ARGB32)
    image.fill(FACE)

    def face(self, expression, height, values=None, *, whose=None):
        assert whose is None or {'doc', 'id'} <= set(whose[1])
        if whose is not None:               # the card and the picture ask for her faces, too
            Faces.asked.append(expression)
        return image if Faces.ready else None
    monkeypatch.setattr(puppet_pictures.PuppetPictures, 'face', face)
    return Faces


@pytest.fixture
def stage(page, swings, faces, monkeypatch):  # noqa: F811
    def longer(working):
        clip = working.video_tracks[1].clips[0]
        clip.source_out_ms = clip.timeline_out_ms = LONG
        next(asset for asset in working.media_pool if asset.asset_id == clip.asset_id).duration_ms = LONG
    said = []
    monkeypatch.setattr(page, '_show_studio_hint', said.append)
    page.undo_stack.push(media_graph_command(page.project, '长', longer))
    document = character()
    document['expressions'].append({'id': 'sad', 'name': '难过', 'params': {'eye_open': .5}})
    bind(page, document, {'id': document['id'], 'fps': 25.})
    found = Stage(page, swings, said)
    settle()
    page.timeline.set_visible_window(0, LONG)
    drawn(page.timeline)
    yield found
    found.timeline.seek_requested.disconnect(found.seeks.append)


@pytest.fixture
def two(stage):
    """Open, with 「笑」 from 1 to 2 s and 「难过」 from 3 to 4 s."""
    stage.rows._met.add(stage.clip.id)
    stage.open()
    stage.write(acts=[act('a1', 1000, 2000), act('a2', 3000, 4000, 'sad')])
    drawn(stage.timeline)
    stage.page.undo_stack.setClean()
    stage.start = stage.page.undo_stack.index()
    return stage


def done(stage):
    return stage.page.undo_stack.index() - stage.start


# ---------------------------------------------------------------- the rows

def test_her_rows_come_first_and_everything_counts_their_height(stage):
    stage.rows._met.add(stage.clip.id)
    before = rectangles(stage.timeline)
    stage.open()
    assert stage.strip() is None and not stage.rows.room()
    stage.write(speech=SPOKEN)
    assert stage.strip() is None and stage.strip(SPEECH) is not None
    stage.write(acts=[act('a1', 1000, 2000)], keys={'param:mouth_form': [[0, 0, 'linear'], [500, 1, 'linear']]})
    stage.session.select('bone:neck')
    settle()
    lanes, rows = stage.timeline._video_track_rects(), stage.rows.rows('V2')
    assert [stage.rows.title(part) for part, _rect in rows] == ['表演', '说话', '头', '嘴形']
    assert [rect.height() for _part, rect in rows] == [ACTS.high, ROW, ROW, ROW] and ACTS.high == 34
    assert rows[0][1].top() == lanes['V2'].bottom() and all(a[1].bottom() == b[1].top() for a, b in zip(rows, rows[1:]))
    assert lanes['V1'].top() == rows[-1][1].bottom() + FOOT
    assert stage.rows.least() == ACTS.high + ROW + FOOT
    assert stage.rows.boxes()[0].height() == ACTS.high + 3 * ROW
    assert 0 < stage.timeline.minimumHeight() - before['minimum'] <= stage.rows.least()


def test_more_rows_than_fit_are_turned_by_the_wheel_to_the_last_one_and_back(stage):
    stage.rows._met.add(stage.clip.id)
    stage.open()
    stage.write(acts=[act('a0', 100, 300)], speech=SPOKEN, keys={name: [[0, 0, 'linear'], [500, .5, 'linear']] for name in (
        'param:mouth_form', 'param:eye_open', 'param:head_tilt', 'bone:neck.rotation', 'bone:upper.rotation', 'bone:fore.rotation')})
    names = [stage.rows.title(part) for part in stage.rows._listed(*stage.rows._opened()['V2'][1:])]
    assert len(names) == 8
    shown = lambda: [stage.rows.title(part) for part, _rect in stage.rows.rows('V2')]
    assert shown() == names[:6]
    rows_tests.wheel(stage, stage.strip().center(), -120 * 20)
    assert shown()[-1] == names[-1] and '表演' not in shown()
    assert stage.rows.block('V2').contains(stage.rows.rows('V2')[-1][1].adjusted(0, 1, 0, -1))
    stage.session.edit('放', lambda document, record: (document, {**record, 'acts': [act('a1', 1000, 2000)]}))
    stage.session.select_act('a1')
    settle()
    assert shown() == names[:6], 'a chosen act is in view'


def test_clear_acts_from_header_keeps_speech_and_undo(two, menus):
    two.write(speech=SPOKEN)
    before = two.page.undo_stack.index()
    menus.pick = '清空表演'
    menu_at(two, QPointF(60, two.strip().center().y()))
    settle()
    assert two.page.undo_stack.index() == before + 1
    assert not two.spans and two.strip() is None and two.strip(SPEECH) is not None
    two.page.undo_stack.undo()
    settle()
    assert len(two.spans) == 2 and two.strip() is not None


def test_auto_key_opens_keyed_rows_without_empty_act_strip(stage):
    rows_tests.select(stage.page, upper(stage.page), stage.clip)
    settle()
    stage.session.set_auto_key(True)
    stage.timeline.set_playhead(1000)
    assert stage.session.face('smile')
    settle()
    assert stage.rows.open == {'V2': stage.clip.id}
    assert stage.strip() is None and any(1000 in part.key_times for part, _ in stage.rows.rows('V2'))


def test_her_first_act_opens_the_clip_once(stage):
    stage.session.set_auto_key(False)
    rows, session = stage.rows, stage.session
    rows_tests.select(stage.page, upper(stage.page), stage.clip)
    settle()
    assert not rows.open
    stage.timeline.set_playhead(1000)
    assert session.face('smile')
    settle()
    assert rows.open == {'V2': stage.clip.id} and stage.spans == [(1000, 3000)] and session.acting == 'a1'
    stage.click(rows.arrow(upper(stage.page), stage.clip).center())
    assert not rows.open
    session.remove_act('a1')
    assert session.face('sad')
    settle()
    assert not rows.open, 'folded by hand it stays folded'


def test_a_clip_that_comes_with_acts_stays_folded(stage):
    def another(working):
        clip = copy.deepcopy(working.video_tracks[1].clips[0])
        clip.id, clip.timeline_in_ms, clip.timeline_out_ms = 'copy', LONG, 2 * LONG
        clip.effects[KEY]['acts'] = [act('a1', 0, 500)]
        working.video_tracks[1].clips.append(clip)
    stage.page.undo_stack.push(media_graph_command(stage.page.project, '抄', another))
    settle()
    rows_tests.select(stage.page, upper(stage.page), upper(stage.page).clips[1])
    stage.session.refresh()
    settle()
    assert not stage.rows.open


# ---------------------------------------------------------------- the hand

def test_an_end_dragged_is_longer_one_step_and_shown_meanwhile(two):
    end = two.at(2000) - QPointF(3, 0)
    two.drag(end, end + QPointF(2, 0), drop=False)
    assert not two.rows.drag.moved
    two.mouse(MOVE, QPointF(two.at(2520).x() - 3, end.y()))
    await_gui(lambda: two.page._video_effects_preview_overrides)
    assert acts.act_of(two.session.shown(), 'a1')['end_ms'] == 2520 and two.spans[0] == (1000, 2000)     # 25 frames a second
    assert two.page._video_effects_preview_overrides
    two.mouse(RELEASE, end)
    settle()
    assert two.spans == [(1000, 2520), (3000, 4000)] and done(two) == 1 and not two.page._video_effects_preview_overrides
    assert two.page.undo_stack.undoText() == '改「笑」的长短' and two.session.acting == 'a1'
    two.page.undo_stack.undo()
    settle()
    assert two.spans == [(1000, 2000), (3000, 4000)]
    start = two.at(3000) + QPointF(3, 0)
    two.drag(start, start + QPointF(8, 0), QPointF(two.at(200).x(), start.y()))
    assert two.spans == [(1000, 2000), (2000, 4000)], 'the one before it stops it'
    two.drag(two.at(4000) - QPointF(3, 0), two.at(900), two.at(900))
    assert two.spans[1] == (2000, 2000 + acts.LEAST_MS)


def test_the_middle_moves_it_between_its_neighbours_and_the_clips_ends(two):
    middle = two.at(1500)
    two.drag(middle, middle + QPointF(20, 0), QPointF(two.at(1980).x(), middle.y()))
    assert two.spans[0] == (1480, 2480) and done(two) == 1 and two.page.undo_stack.undoText() == '挪动「笑」'
    two.drag(two.at(2000), two.at(5500), two.at(5500))
    assert two.spans[0] == (2000, 3000)
    two.drag(two.at(2500), two.at(100), two.at(100))
    assert two.spans[0] == (0, 1000)
    two.drag(two.at(3500), two.at(5990), two.at(5990))
    assert two.spans[1] == (5000, LONG) and two.seeks == []


def test_the_playhead_and_the_neighbours_draw_it(two):
    two.timeline.set_visible_window(0, 2 * LONG)            # 8 px are more than a frame
    two.timeline.set_playhead(2240)
    drawn(two.timeline)
    end, beside = two.at(2000) - QPointF(3, 0), QPointF(two.at(2280).x() - 3, two.at(0).y())
    two.drag(end, beside, beside)
    assert two.spans[0] == (1000, 2240)
    two.page.undo_stack.undo()
    settle()
    two.drag(end, beside, beside, mods=ALT)
    assert two.spans[0] == (1000, 2280), 'Alt: not now'
    two.page.undo_stack.undo()
    settle()
    near = QPointF(two.at(2460).x(), two.at(0).y())             # its end a frame before the next one's start
    two.drag(two.at(1500), near, near)
    assert two.spans[0] == (2000, 3000)


def test_with_speed_and_a_trimmed_start(two):
    def change(working):
        clip = working.video_tracks[1].clips[0]
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 1400, 5400, 2.
        clip.timeline_in_ms, clip.timeline_out_ms = 1000, 3000
    two.page.undo_stack.push(media_graph_command(two.page.project, '裁', change))
    settle()
    drawn(two.timeline)
    time = two.timeline._time_to_x
    assert two.rows.acts.x(two.clip, 1000) == pytest.approx(time(1000)), 'cut off by the clip'
    assert two.rows.acts.x(two.clip, 3000) == pytest.approx(time(1800))
    y, steps = two.at(3000).y(), done(two)
    two.drag(QPointF(time(2300) - 3, y), QPointF(time(2500) - 3, y), QPointF(time(2500) - 3, y))
    assert two.spans == [(1000, 2000), (3000, 4400)] and done(two) == steps + 1
    two.drag(QPointF(time(2000), y), QPointF(time(2990), y), QPointF(time(2990), y))
    assert two.spans[1] == (4000, 5400), 'it stops at the last moment the clip shows'
    two.drag(QPointF(time(1200), y), QPointF(time(1300), y), QPointF(time(1300), y))
    assert two.spans[0] == (1200, 2200), 'one that hangs over the edge moves as far as the hand'


def test_escape_puts_it_back_and_a_locked_track_says_so_once(two):
    middle = two.at(1500)
    two.drag(middle, middle + QPointF(80, 0), drop=False)
    await_gui(lambda: two.page._video_effects_preview_overrides)
    assert two.session.shown() is not two.session.record()
    assert two.timeline.cancel_selection_gesture() is True
    two.mouse(RELEASE, middle + QPointF(80, 0))
    settle()
    assert two.rows.drag is None and two.session.shown() is two.session.record() and done(two) == 0
    assert two.session.acting == 'a1'
    two.page.undo_stack.push(media_graph_command(two.page.project, '锁', lambda work: setattr(work.video_tracks[1], 'locked', True)))
    two.session.refresh()
    two.said.clear()
    two.drag(middle, *(middle + QPointF(step, 0) for step in (20, 50, 90)))
    assert two.spans[0] == (1000, 2000) and len(two.said) == 1 and '锁定' in two.said[0]
    two.delete()
    assert len(two.spans) == 2 and two.there


def test_a_step_back_in_the_middle_of_a_drag(two):
    middle = two.at(1500)
    two.drag(middle, middle + QPointF(80, 0), drop=False)
    two.page.undo_stack.undo()
    settle()
    assert two.rows.drag is None
    two.mouse(RELEASE, middle + QPointF(80, 0))
    settle()
    assert two.spans == [] and not two.page._video_effects_preview_overrides


# ---------------------------------------------------------------- choosing, and Delete

def test_a_click_chooses_it_and_goes_there_and_delete_takes_it_and_nothing_else(two):
    two.click(two.at(3500))
    assert two.session.acting == 'a2' and two.seeks == [3.] and done(two) == 0
    two.timeline.set_playhead(3400)
    two.click(two.at(3600))
    assert two.seeks == [3.], 'the playhead is inside already'
    two.delete()
    assert two.spans == [(1000, 2000)] and done(two) == 1 and two.page.undo_stack.undoText() == '删掉「难过」'
    two.said.clear()
    for _again in range(3):
        two.delete()
    assert two.spans == [(1000, 2000)] and two.there and len(two.said) == 3
    two.page.undo_stack.undo()
    settle()
    two.delete()
    assert len(two.spans) == 2 and two.there, 'it is there again, and not chosen'
    two.click(two.at(1500))
    two.page.undo_stack.undo()              # the step that made the two
    settle()
    two.delete()
    assert two.spans == [] and two.there


@pytest.mark.parametrize('place', ('beside', 'name', 'speech', 'speech name'))
def test_beside_the_blocks_delete_takes_nothing(two, place):
    two.write(speech=SPOKEN)
    two.click(two.at(1500))
    steps = done(two)
    strip = SPEECH if 'speech' in place else ACTS
    beside = QPointF(60, two.strip(strip).center().y()) if 'name' in place else two.at(2500, strip)
    assert beside.x() < two.timeline._content_right(), 'in view: the act that was clicked brought the playhead'
    two.click(beside)
    assert two.session.acting is None and (two.session.place == 'mouth') is (place == 'speech')
    two.delete()
    two.delete()
    assert two.there and done(two) == steps and len(two.spans) == 2
    lane = two.timeline._video_track_rects()['V2']
    two.click(QPointF(two.at(2500).x(), lane.bottom() - 12))
    two.delete()
    assert not two.there, 'the clip itself was clicked: it is what Delete means, as ever'


def test_whatever_is_chosen_after_an_act_ends_its_choice(two):
    two.session.select_act('a1')
    two.session.select('bone:neck')
    settle()
    assert two.session.acting is None
    two.session.select_act('a1')
    rows_tests.a_caption(two)
    assert two.session.acting is None
    rows_tests.select(two.page, upper(two.page), two.clip)
    two.session.select_act('a1')
    two.rows.toggle('V2', two.clip.id)
    assert not two.rows.open and two.session.acting == 'a1'
    two.delete()
    assert two.spans == [(3000, 4000)] and two.there, 'chosen with the rows folded, too'


def test_a_double_click_beside_the_blocks_brings_the_playhead(two):
    at = two.at(5000)
    two.click(at)
    assert two.seeks == []
    two.mouse(TWICE, at)
    two.mouse(RELEASE, at)
    assert two.seeks == [pytest.approx(5., abs=.01)]


# ---------------------------------------------------------------- the menus

def test_the_menus(two, menus, monkeypatch):  # noqa: F811
    menus.pick = '难过'
    two.menu(5000)
    assert menus[-1] == {'笑': True, '难过': True} and two.seeks == [5.]
    assert two.spans[-1] == (5000, LONG) and two.session.acting == acts.act_at(two.record, 5000)['id'] and done(two) == 1
    menus.pick = '在播放头再放一次'
    two.timeline.set_playhead(2200)
    two.menu(1500)
    assert list(menus[-1]) == ['换成…', '在播放头再放一次', '删掉'] and all(menus[-1].values())
    assert two.spans[1] == (2200, 3000) and acts.act_at(two.record, 2500)['expression'] == 'smile'
    two.said.clear()
    two.menu(1500)
    assert len(two.said) == 1 and len(two.spans) == 4
    menus.pick = '删掉'
    two.menu(2500)
    assert two.spans == [(1000, 2000), (3000, 4000), (5000, LONG)]
    two.delete()
    assert len(two.spans) == 3 and two.there
    two.rows.acts._changed(two.clip, acts.act_of(two.record, 'a1'), 'sad')      # what 「换成…」 does
    assert acts.act_of(two.record, 'a1')['expression'] == 'sad' and two.spans[0] == (1000, 2000)


def test_the_menu_of_the_speech(two, menus, monkeypatch):  # noqa: F811
    two.write(speech=SPOKEN, keys={'param:mouth_form': [[0, 0, 'linear'], [500, 1, 'linear']]})
    again = []
    monkeypatch.setattr(puppet_speech, 'generate', lambda session, *chosen: again.append(chosen) or True)
    menus.pick = '再生成一次'
    two.menu(800, SPEECH)
    assert menus[-1] == {'再生成一次': True, '不跟着说话': True} and again[0][0] == ''
    menus.pick = '不跟着说话'
    two.menu(800, SPEECH)
    assert 'speech' not in two.record and two.strip(SPEECH) is None and two.there


# ---------------------------------------------------------------- drawing

def test_a_face_that_comes_draws_its_own_row_again_and_the_playhead_nothing(two, faces):
    timeline, pictures = two.timeline, puppet_pictures.of(two.page)
    faces.ready = False
    whole(timeline)
    drawn(timeline)
    pictures.drawn.emit()                   # some other picture came
    assert timeline._static_damage is None and not timeline._static_timeline_dirty
    faces.ready = True
    pictures.drawn.emit()
    assert timeline._static_damage.boundingRect() == two.strip().toAlignedRect()
    patched = drawn(timeline)
    face = two.at(1000) + QPointF(20, 0)
    assert patched.pixelColor(face.toPoint()) == FACE and patched == whole(timeline)
    faces.asked.clear()
    for ms in range(0, LONG, 300):
        timeline.set_playhead(ms)
        two.session.refresh()
        settle(1)
        assert timeline._static_damage is None and not timeline._static_timeline_dirty
    pictures.drawn.emit()
    assert faces.asked == []


def test_a_dragged_block_draws_its_own_row_again(two):
    middle = two.at(1500)
    two.mouse(PRESS, middle)
    two.mouse(MOVE, middle + QPointF(40, 0))
    whole(two.timeline)
    two.mouse(MOVE, middle + QPointF(90, 0))
    assert two.timeline._static_damage.boundingRect() == two.strip().toAlignedRect()
    patched = drawn(two.timeline)
    assert patched == whole(two.timeline)
    two.mouse(RELEASE, middle + QPointF(90, 0))


@pytest.mark.parametrize('theme', ('grape', 'warm'))
def test_a_block_has_the_themes_colours_and_the_chosen_one_the_line(two, theme, monkeypatch):
    from twobyteasr.design.timeline_theme import TIMELINE_PALETTES
    plain, strong, speech = two.rows.acts.colours(TIMELINE_PALETTES[theme])
    assert len({plain.name(), strong.name(), speech.name()}) == 3
    two.session.select_act('a1')
    settle()
    picture = drawn(two.timeline)
    inside = lambda ms: picture.pixelColor((two.at(ms) + QPointF(0, 11)).toPoint())
    assert inside(1800) != inside(3800)


def test_every_sentence_is_translated():
    source = (ROOT / 'twobyteasr/studio/timeline_puppet_acts.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    texts = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
             and node.body and isinstance(node.body[0], ast.Expr)}
    words = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
             and id(node) not in texts and any('一' <= letter <= '鿿' for letter in node.value)}
    for language in ('en', 'ja'):
        catalogue = json.loads((ROOT / f'twobyteasr/locales/{language}.json').read_text(encoding='utf-8'))
        assert len(words) > 15 and not [word for word in words if not catalogue.get(word)], language
