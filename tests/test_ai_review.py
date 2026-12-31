"""Notes on the picture and locked edits: kept in the project, followed through cuts, and what a lock lets an AI do (2026-12-23)."""
import json
from functools import partial

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline import ai_review as ar
from twobyteasr.timeline import ai_review_commands as arc
from twobyteasr.timeline.edit_ledger_commands import withdraw_command
from twobyteasr.timeline.studio_media_commands import media_graph_command

from .test_mcp_clips import everything
from .test_mcp_effects import desk, movie, still  # noqa: F401  (fixtures)

RING = [[.4, .4], [.6, .4], [.6, .5], [.4, .5]]


def push(desk, command):  # noqa: F811
    assert command is not None
    desk.stack.push(command)


def move(desk, at=1., **more):  # noqa: F811
    return desk('camera_move', **dict(dict(start_s=at, end_s=at + .4, zoom=1.3, hold_s=.4, back_s=.4), **more))['edit_id']


def holds(desk, act):  # noqa: F811
    """What the lock says to a write; the write is undone again. A tool of the AI's asks by itself and is refused."""
    guard, at = ar.Guard(desk.project), desk.stack.index()
    assert guard
    try:
        act()
    except BridgeError as refused:
        assert refused.code == 'locked_by_user' and guard.broken(desk.project) == ''
        return str(refused)
    said = guard.broken(desk.project)
    desk.stack.setIndex(at)
    return said


def test_a_full_undo_stack_takes_a_refused_write_back_too(desk):  # noqa: F811
    """Studio keeps 500 steps: from then on a push drops the oldest one and the index stays the same."""
    def brighter(working):
        working.video_tracks[0].clips[0].effects['brightness'] = working.video_tracks[0].clips[0].effects.get('brightness', 0) + .1
    push(desk, arc.lock_command(desk.project, move(desk)))
    full = QUndoStack()
    full.setUndoLimit(3)
    for text in 'abc':
        full.push(arc.note_command(desk.project, 0, text))
    for steps in (1, 2):
        before, top = everything(desk.project), full.command(full.index() - 1)
        with pytest.raises(ar.Locked), arc.held(desk.project, full):
            for _step in range(steps):
                full.push(media_graph_command(desk.project, '调亮', brighter))
        assert everything(desk.project) == before and full.command(full.index() - 1) is top and not full.canRedo()


# ------------------------------------------------------------------ notes
def test_a_note_is_one_step_and_stays_with_its_moment(desk, tmp_path):  # noqa: F811
    push(desk, arc.note_command(desk.project, 6000, '  圈画快\n一点 ', RING))
    push(desk, arc.note_command(desk.project, 2500, '太吵'))
    first, second = ar.notes(desk.project)
    assert (first['id'], first['text'], first['ring'], first['at_ms']) == ('n2', '太吵', [], 2500)
    assert (second['id'], second['text'], second['ring'], second['at_ms'], second['state']) == ('n1', '圈画快 一点', RING, 6000, 'open')
    assert ar.box(second['ring']) == pytest.approx((.4, .4, .2, .1)) and ar.box([]) is None and ar.waiting(desk.project) == 2
    desk.cut((0, 1), (2, 3))
    assert [note['at_ms'] for note in ar.notes(desk.project)] == [4000, None]       # the second moment was cut away
    again = load_project(save_project(desk.project, tmp_path/'kept.2byteproj'))
    assert ar.read(again) == ar.read(desk.project)
    json.dumps(desk.project.studio_state[ar.KEY])
    for _step in range(3):
        desk.stack.undo()
    assert not ar.notes(desk.project)
    desk.stack.redo()
    assert ar.notes(desk.project)[0]['at_ms'] == 6000


def test_a_long_line_keeps_its_shape_in_few_points():
    ring = arc.ring_of([(number / 1000, 1.5 if number == 999 else .5) for number in range(1000)])
    assert len(ring) == ar.MOST_POINTS and ring[0] == [0., .5] and ring[-1] == [.999, 1.] and arc.ring_of([]) == []


def test_said_again_handed_over_and_answered(desk):  # noqa: F811
    assert arc.note_command(desk.project, 0, '  ') is None and arc.hand_command(desk.project) is None
    edit = move(desk)
    for at, text in ((1000, '太快'), (3000, '不要这个')):
        push(desk, arc.note_command(desk.project, at, text, RING))
    push(desk, arc.note_command(desk.project, 1200, '慢一点', note_id='n1'))
    assert [(note['id'], note['text'], note['ring']) for note in ar.notes(desk.project)] == [('n1', '慢一点', []), ('n2', '不要这个', RING)]
    push(desk, arc.hand_command(desk.project))
    assert arc.hand_command(desk.project) is None and not ar.notes(desk.project, ('open',)) and ar.waiting(desk.project) == 2
    push(desk, arc.answer_command(desk.project, [dict(id='n1', done=True, say='放慢到 0.8 秒', edits=[edit]), dict(id='n2', say='那里是字幕')]))
    assert [(note['state'], note['answer'], note['edits']) for note in ar.notes(desk.project)] == [
        ('done', '放慢到 0.8 秒', [edit]), ('left', '那里是字幕', [])] and ar.waiting(desk.project) == 0
    for wrong in (dict(id='n9', say='a'), dict(id='n1', say=' '), dict(id='n1', say='a', edits=['e99'])):
        with pytest.raises(ValueError):
            arc.answer_command(desk.project, [wrong])
    push(desk, arc.note_command(desk.project, 1200, '还是快', note_id='n1'))        # said again: not settled any more
    assert ar.notes(desk.project, ('open',))[0]['answer'] == '' and ar.waiting(desk.project) == 1
    push(desk, arc.drop_command(desk.project, ['n1', 'n2']))
    assert not ar.notes(desk.project) and arc.drop_command(desk.project, ['n1']) is None


def test_a_later_build_s_table_is_left_alone(desk):  # noqa: F811
    desk.project.studio_state[ar.KEY] = {'v': 2, 'notes': 'other'}
    assert ar.newer(desk.project) and ar.notes(desk.project) == [] and not ar.Guard(desk.project)
    with pytest.raises(ValueError, match='更新版本'):
        arc.note_command(desk.project, 0, 'a')


# ------------------------------------------------------------------ locks
def test_only_what_stands_can_be_locked(desk):  # noqa: F811
    edit = move(desk)
    assert not ar.Guard(desk.project) and ar.locked(desk.project) == set()
    push(desk, arc.lock_command(desk.project, edit))
    assert ar.locked(desk.project) == {edit} and [(row['edit'], row['start_ms'], row['end_ms']) for row in ar.stretches(desk.project)] == [
        (edit, 1000, 2200)]
    push(desk, withdraw_command(desk.project, [edit])[0])                           # the person may; then there is nothing to hold
    assert ar.locked(desk.project) == set() and not ar.Guard(desk.project)
    with pytest.raises(ValueError, match='撤掉'):
        arc.lock_command(desk.project, edit)
    desk.stack.undo()
    push(desk, arc.lock_command(desk.project, edit, on=False))
    assert not ar.Guard(desk.project) and arc.lock_command(desk.project, edit, on=False) is None
    with pytest.raises(ValueError, match='没有这一处'):
        arc.lock_command(desk.project, 'e99')


def test_a_lock_holds_what_is_seen_and_nothing_else(desk, tmp_path):  # noqa: F811
    edit = move(desk)
    push(desk, arc.lock_command(desk.project, edit))

    def crop(working):
        clip = working.video_tracks[0].clips[0]
        clip.effects = dict(clip.effects, crop={'left': .1, 'right': 0., 'top': 0., 'bottom': 0.})
    free = dict(another_move=lambda: move(desk, 6.), an_effect_later=lambda: desk('add_effect', effect='impact_shake', start_s=5, end_s=5.4),
                a_cut_before=lambda: desk.cut((0, .5)), a_cut_after=lambda: desk.cut((4, 6)), a_cut_right_behind=lambda: desk.cut((2.2, 3)),
                a_razor_inside=lambda: desk.razor(1500), a_picture_later=lambda: still(desk, tmp_path/'a.png', (64, 64), 2200),
                a_note=lambda: push(desk, arc.note_command(desk.project, 1500, 'a')))
    held = dict(the_move_itself=lambda: push(desk, withdraw_command(desk.project, [edit], by='user')[0]),
                an_effect_on_it=lambda: desk('add_effect', effect='impact_shake', start_s=2.1, end_s=2.6), cut_through=lambda: desk.cut((1.5, 1.8)),
                all_cut_away=lambda: desk.cut((.5, 3)), a_picture_over_it=lambda: still(desk, tmp_path/'b.png', (64, 64), 2190),
                a_colour_on_the_whole_clip=partial(desk.by_hand, crop))
    assert {name: holds(desk, act) for name, act in free.items()} == dict.fromkeys(free, '')
    said = {name: holds(desk, act) for name, act in held.items()}
    assert all('1.0–2.2 秒' in words and '解锁' in words for words in said.values()), said
    with pytest.raises(ar.Locked):
        guard = ar.Guard(desk.project)
        desk.cut((1.5, 1.8))
        guard.check(desk.project)


def test_another_clip_that_shows_the_same_is_no_change(desk):  # noqa: F811
    """Under a locked effect; the clip a locked camera move is on has to stay, the move is gone with it."""
    def anew(working):
        working.video_tracks[0].clips[0].id = 'another'
        for sound in working.audio_tracks[0].clips:
            sound.linked_video_clip_id = 'another'
    effect, zoom = desk('add_effect', effect='saturation', start_s=5, end_s=6)['edit_id'], move(desk)
    push(desk, arc.lock_command(desk.project, effect))
    assert holds(desk, partial(desk.by_hand, anew)) == ''
    push(desk, arc.lock_command(desk.project, zoom))
    assert '1.0–2.2 秒' in holds(desk, partial(desk.by_hand, anew))


def test_a_short_change_in_a_long_lock_is_found_wherever_it_lies(desk):  # noqa: F811
    push(desk, arc.lock_command(desk.project, desk('add_effect', effect='saturation', start_s=.5, end_s=11.5)['edit_id']))
    whole = desk.main.clips[0].id
    for at in [1 + .53 * number for number in range(19)]:
        assert holds(desk, lambda: desk('camera_move', start_s=at, end_s=at + .06, zoom=1.5, back_s=.06)), at
        assert holds(desk, lambda: desk('add_effect', effect='impact_shake', clip_id=whole, start_s=at, end_s=at + .1)), at
    assert holds(desk, lambda: move(desk, .5)) and not holds(desk, lambda: desk('camera_move', start_s=.1, end_s=.2, zoom=1.5, back_s=.2))


def test_a_locked_thing_is_where_the_person_put_it_and_what_they_left_of_it(desk):  # noqa: F811
    edit = desk('add_effect', effect='saturation', start_s=2, end_s=8)['edit_id']
    push(desk, arc.lock_command(desk.project, edit))

    def layer():
        return next(clip for track in desk.project.video_tracks[1:] for clip in track.clips)

    def held():
        return [(row['start_ms'], row['end_ms']) for row in ar.stretches(desk.project)]
    desk.cut((1.8, 2.3))                                    # its head cut off by hand, the rest stays locked
    assert held() == [(1800, 7500)] and ar.locked(desk.project) == {edit}
    assert holds(desk, lambda: move(desk, 4.)) and holds(desk, lambda: desk('delete_clip', clip_id=layer().id, asked=True))
    desk.stack.undo()
    desk.cut((7.7, 8.3))
    assert held() == [(2000, 7700)] and holds(desk, lambda: move(desk, 4.)) and holds(desk, lambda: desk.cut((4, 5)))
    desk.stack.undo()

    def later(working):
        clip = next(clip for track in working.video_tracks[1:] for clip in track.clips)
        clip.timeline_in_ms, clip.timeline_out_ms = 5000, 11_000
    desk.by_hand(later)
    assert held() == [(5000, 11_000)] and not holds(desk, lambda: move(desk, 2.5)) and holds(desk, lambda: move(desk, 9.))
    assert holds(desk, lambda: desk('trim_clip', clip_id=layer().id, end_s=11.8, asked=True)), 'longer: a shake runs over all of it'
    desk.by_hand(lambda working: [track.clips.clear() for track in working.video_tracks[1:]])
    assert held() == [] == list(ar.locked(desk.project)) and not ar.Guard(desk.project)       # they deleted it: nothing to hold


def test_a_push_in_that_stays_is_held_while_it_stays_and_nothing_else_is(desk):  # noqa: F811
    edit = desk('camera_move', start_s=1, end_s=1.4, zoom=2, x=.8)['edit_id']
    push(desk, arc.lock_command(desk.project, edit))
    assert [(row['start_ms'], row['end_ms'], row['held_ms']) for row in ar.stretches(desk.project)] == [(1000, 1400, 12_000)]
    assert ar.lasting(desk.project) == {edit: (1000, 12_000)}
    for act in (lambda: desk('camera_move', start_s=1.4, end_s=1.44, zoom=1), lambda: desk('camera_move', start_s=8, end_s=9, zoom=1.2)):
        assert '停到 12.0 秒' in holds(desk, act)
    assert not holds(desk, lambda: desk('add_effect', effect='saturation', start_s=5, end_s=6)) and not holds(desk, lambda: desk.cut((5, 6)))
    push(desk, arc.lock_command(desk.project, edit, on=False))
    follows = desk('camera_move', start_s=4, end_s=4.4, zoom=1)['edit_id']
    push(desk, arc.lock_command(desk.project, edit))
    assert ar.stretches(desk.project)[0]['held_ms'] == 4000 and not holds(desk, lambda: move(desk, 6.))
    assert ar.lasting(desk.project)[follows] == (4000, 12_000) and ar.stretches(desk.project)[0]['edit'] == edit


def test_a_cut_before_it_on_a_sped_up_recording_is_no_change(desk):  # noqa: F811
    for speed in (1.3, .75):
        desk('set_clip_speed', clip_id=desk.main.clips[0].id, speed=speed, asked=True)
        push(desk, arc.lock_command(desk.project, move(desk, 3.)))
        assert {round(at, 2): holds(desk, lambda: desk.cut((at, at + .55))) for at in (.2 + .07 * number for number in range(20))} == {
            round(.2 + .07 * number, 2): '' for number in range(20)}
        for _step in range(3):
            desk.stack.undo()


def test_nothing_of_the_recording_under_it_and_it_holds_all_the_same(desk):  # noqa: F811
    """A film that begins with a picture, or has nothing but the AI's cards: no moment to pin a time to."""
    def later(working):
        for track in (*working.video_tracks, *working.audio_tracks):
            for clip in track.clips:
                clip.timeline_in_ms, clip.timeline_out_ms = clip.timeline_in_ms + 3000, clip.timeline_out_ms + 3000
    desk.by_hand(later)
    edit = desk('add_effect', effect='saturation', start_s=.5, end_s=2.5)['edit_id']
    layer = next(clip.id for track in desk.project.video_tracks[1:] for clip in track.clips)
    push(desk, arc.lock_command(desk.project, edit))
    push(desk, arc.note_command(desk.project, 1000, '太艳', RING))
    assert ar.notes(desk.project)[0]['at_ms'] == 1000 and [row['start_ms'] for row in ar.stretches(desk.project)] == [500]
    assert holds(desk, lambda: desk('delete_clip', clip_id=layer, asked=True)) and holds(
        desk, lambda: desk('move_clip', clip_id=layer, to_s=6, asked=True))
    assert not holds(desk, lambda: move(desk, 5.))


def test_a_lock_on_a_long_effect_measures_every_kind_of_change_in_it(desk):  # noqa: F811
    edit = desk('add_effect', effect='impact_shake', start_s=4, end_s=4.4)['edit_id']
    push(desk, arc.lock_command(desk.project, edit))
    assert holds(desk, lambda: move(desk, 4.3)) and not holds(desk, lambda: move(desk, 4.4)) and not holds(desk, lambda: move(desk, 2.))
    assert holds(desk, lambda: push(desk, withdraw_command(desk.project, [edit])[0]))


def test_a_lock_that_went_with_an_undo_step_did_not_hold(desk):  # noqa: F811
    """Only the person unlocks: an AI that may press Ctrl+Z must not get round it."""
    push(desk, arc.lock_command(desk.project, move(desk)))
    guard = ar.Guard(desk.project)
    desk.stack.undo()
    assert '解锁' in guard.broken(desk.project)
    desk.stack.redo()
    assert guard.broken(desk.project) == ''


def test_a_block_that_broke_a_lock_leaves_no_step(desk):  # noqa: F811
    push(desk, arc.lock_command(desk.project, move(desk)))
    count = desk.stack.count()
    with pytest.raises(ar.Locked), arc.held(desk.project, desk.stack):
        desk.razor(1500)
        desk.cut((1.5, 1.8))
    assert desk.stack.count() == desk.stack.index() == count and [clip.timeline_out_ms for clip in desk.main.clips] == [12_000]
    with arc.held(desk.project, desk.stack):
        desk.razor(1500)
    assert desk.stack.count() == count + 1
