"""What the user says about the AI's work, as the AI meets it (2026-12-23): locks hold for every way it writes, and notes
are read with their pictures and answered. ``test_ai_review`` has the table and the comparing."""
import json
from types import SimpleNamespace

import pytest

from twobyteasr.app import bunny_tools
from twobyteasr.local_mcp.mcp_bridge import BridgeError, Plan
from twobyteasr.timeline import ai_review as ar, ai_review_commands as arc, cut_compile as cc

from .test_ai_review import RING, move, push
from .test_mcp_clips import desk, differs, everything, sheet  # noqa: F401  (desk is a fixture)
from .test_mcp_code_clips import card, drawer, table  # noqa: F401  (fixtures)
from .test_mcp_effects import movie, still  # noqa: F401  (movie is a fixture)
from .test_mcp_sound import film, sounds, tone, write  # noqa: F401  (film is a fixture)


def lock(desk, edit):  # noqa: F811
    push(desk, arc.lock_command(desk.project, edit))


def seen(desk):  # noqa: F811
    """The project without the drawer of past versions, which also keeps what was dropped after a failure."""
    saved = json.loads(everything(desk.project))
    saved['studio_state'].pop('editor_branch_journal_v1', None)
    return saved, desk.stack.count(), desk.stack.index()


def refusal(desk, act, where='1.0–2.2 秒'):  # noqa: F811
    """The words of a refusal for a lock, which leaves the film, what can be undone and what can be redone as they were."""
    before = seen(desk)
    with pytest.raises(BridgeError) as caught:
        act()
    assert caught.value.code == 'locked_by_user', (caught.value.code, str(caught.value))
    assert where in str(caught.value) and '解锁' in str(caught.value)
    after = seen(desk)
    assert differs(before[0], after[0]) == [] and after[1:] == before[1:]
    return str(caught.value)


def something_to_redo(desk):  # noqa: F811
    push(desk, arc.note_command(desk.project, 0, '先不说了'))
    desk.stack.undo()
    assert desk.stack.canRedo()


@pytest.fixture
def locked(desk):  # noqa: F811
    """The desk with a camera move from 1 to 2.2 s that the user locked, and a step they took back."""
    lock(desk, move(desk))
    something_to_redo(desk)
    return desk


# ---------------------------------------------------------------- every way to write

@pytest.mark.parametrize('tool, args', [
    ('camera_move', dict(start_s=2, end_s=2.4, zoom=1.5, asked=True)),
    ('add_effect', dict(effect='impact_shake', start_s=2, end_s=2.5, asked=True)),
    ('cut_out', dict(start_s=1.5, end_s=1.8, asked=True)),
    ('cut_out', dict(start_s=.5, end_s=3)),
    ('run_edit_plan', dict(steps=[dict(tool='camera_move', args=dict(start_s=6, end_s=7, zoom=1.2)),
                                  dict(tool='add_effect', args=dict(effect='impact_shake', start_s=2, end_s=2.5))])),
    ('run_edit_plan', dict(steps=[dict(tool='cut_out', args=dict(start_s=6, end_s=7)),
                                  dict(tool='cut_out', args=dict(start_s=1.5, end_s=2))]))])
def test_a_step_on_a_locked_stretch_is_refused_before_anything_is_written(locked, tool, args):
    refusal(locked, lambda: locked(tool, **args))
    assert locked.stack.canRedo()


def test_what_leaves_the_locked_stretch_alone_goes_through(locked):
    locked('cut_out', start_s=.2, end_s=.6)
    locked('camera_move', start_s=6, end_s=7, zoom=1.2)
    locked('add_effect', effect='impact_shake', start_s=4, end_s=4.4)
    row, = ar.stretches(locked.project)
    assert (row['start_ms'], row['end_ms']) == (600, 1800)
    refusal(locked, lambda: locked('cut_out', start_s=1, end_s=1.2), '0.6–1.8 秒')


def test_a_crop_of_the_whole_recording_is_refused_and_one_of_another_piece_is_not(locked):
    whole = locked.main.clips[0].id
    refusal(locked, lambda: locked('set_clip_crop', clip_id=whole, left=10))
    later = locked('split_clip', clip_id=whole, at_s=5)['right_clip_id']
    locked('set_clip_crop', clip_id=later, left=10)
    refusal(locked, lambda: locked('set_clip_crop', clip_id=whole, left=10))


def test_a_drawn_card_over_it_is_refused(table, drawer):  # noqa: F811
    lock(table, move(table))
    something_to_redo(table)
    drawn = card(table)['code_id']
    refusal(table, lambda: table('place_code_clip', code_id=drawn, start_s=1.5, asked=True))
    assert table.stack.canRedo() and table('place_code_clip', code_id=drawn, start_s=4)['clip_id']


@pytest.mark.parametrize('redo', [True, False])
@pytest.mark.parametrize('before', [True, False])
def test_a_cut_sheet_says_it_in_the_preview_and_is_refused_as_a_whole(desk, redo, before):  # noqa: F811
    path = desk.folder/'film.2byteproj'
    if before:                                              # one is there already, with its file beside the project
        cc.apply_on_stack(desk.project, dict(sheet('0:04'), narration={'drop': []}), path, desk.stack)
    lock(desk, move(desk))
    if redo:
        something_to_redo(desk)
    file = cc.sidecar_path(path)
    saved, made = file.read_bytes() if before else None, sorted(desk.folder.rglob('generated-media/*'))
    over = sheet('0:01')                                    # its title lies on the locked move
    start = seen(desk)
    shown = desk('apply_cut_sheet', sheet=over)
    assert seen(desk) == start and not shown['applied']
    assert '会被拒绝' in shown['warnings'][0] and '1.0–2.2 秒' in shown['warnings'][0] and shown['warnings'][0] in shown['preview']
    refusal(desk, lambda: desk('apply_cut_sheet', sheet=over, action='apply'))
    assert desk.stack.canRedo() is redo
    assert (file.read_bytes() if file.exists() else None) == saved
    if redo:                                                # refused on a copy: not even a card's file is left
        assert sorted(desk.folder.rglob('generated-media/*')) == made
    with pytest.raises(ar.Locked, match='解锁'):              # the window's own 「应用到时间轴」
        cc.apply_on_stack(desk.project, over, path, desk.stack)

    beside = sheet('0:04')
    assert not any('会被拒绝' in line for line in desk('apply_cut_sheet', sheet=beside)['warnings'])
    assert desk('apply_cut_sheet', sheet=beside, action='apply')['applied']
    assert file.is_file() and ar.locked(desk.project)


def test_the_ai_takes_back_only_what_is_not_locked(desk):  # noqa: F811
    first, shake, other = move(desk), desk('add_effect', effect='impact_shake', start_s=2, end_s=2.5)['edit_id'], move(desk, 6.)
    lock(desk, first)
    count = desk.stack.count()
    done = desk('withdraw_edits', ids=[first, shake, other], asked=True)
    assert done['withdrawn'] == [other] and desk.stack.count() == count + 1
    kept = {row['id']: row['why'] for row in done['kept']}
    assert kept.keys() == {first, shake} and '锁住了这一处' in kept[first] and '1.0–2.2 秒' in kept[shake]
    assert [row['state'] for row in desk.rows()] == ['on', 'on', 'withdrawn']
    count = desk.stack.count()
    assert desk('withdraw_edits', ids=[first])['withdrawn'] == [] and desk.stack.count() == count
    from twobyteasr.timeline.edit_ledger_commands import withdraw_command
    command, result = withdraw_command(desk.project, [first, shake])                 # the person's own hand
    assert sorted(result['taken']) == sorted([first, shake])
    push(desk, command)


def test_a_locked_sound_and_a_locked_line_keep_what_they_have(film, monkeypatch):  # noqa: F811
    from twobyteasr.local_mcp import production_media
    at = film([-20, -20, -8, -20])
    at.stack = at.page.undo_stack
    write(at.folder/'叮.wav', tone(.4, -10))
    placed = at.job('add_sounds', sounds=[dict(file=str(at.folder/'叮.wav'), at_s=1.2)])['sounds'][0]
    lowered = at.job('lower_loud_lines')['lowered'][0]['edit_id']
    sound, = sounds(at.project, '音效')
    lock(at, placed['edit_id'])
    lock(at, lowered)
    for act in (lambda: at.call('trim_clip', clip_id=sound.id, end_s=1.4, asked=True),
                lambda: at.call('delete_clip', clip_id=sound.id, asked=True),
                lambda: at.call('cut_out', start_s=1.25, end_s=1.35, asked=True)):
        refusal(at, act, '1.2–')
    refusal(at, lambda: at.job('lower_loud_lines', cue_ids=['c3'], to_db=-25, asked=True), '3.0–')
    refusal(at, lambda: at.call('set_fade', clip_id=sound.id, out_s=.3, asked=True), '1.2–')
    line = next(clip.id for track in at.project.video_tracks for clip in track.clips if clip.timeline_in_ms < 3500 < clip.timeline_out_ms)
    for tool, args in (('cut_out', dict(start_s=3.2, end_s=3.6)), ('cut_out', dict(start_s=2.9, end_s=4.1)), ('delete_clip', dict(clip_id=line)),
                       ('set_clip_speed', dict(clip_id=line, speed=2)), ('trim_clip', dict(clip_id=line, end_s=3.5)),
                       ('set_fade', dict(clip_id=line, out_s=.5, what='sound'))):
        refusal(at, lambda: at.call(tool, asked=True, **args), '3.0–')
    count = at.stack.count()
    at.call('cut_out', start_s=.2, end_s=.6, asked=True)        # before them both: they move along
    assert at.stack.count() == count + 1
    at.stack.undo()
    push(at, arc.note_command(at.project, 0, '好'))              # nothing left to redo
    at.call('get_cut_context')

    # a pause cut goes through the sound, another does not
    monkeypatch.setattr(production_media, '_check_pause_input', lambda project, analysis: None)
    core = at.bridge._production
    core.jobs['found'] = dict(job_id='found', kind='detect_speech_pauses', status='completed')
    core.job_payloads['found'] = data = dict(applied=False, analysis=dict(candidates=[
        dict(candidate_id='1', start_ms=1250, end_ms=1450), dict(candidate_id='2', start_ms=5600, end_ms=5900)]))
    data['snapshot'] = core.snapshot(at.page, at.project)
    refusal(at, lambda: at.call('apply_pause_cuts', job_id='found', candidate_ids=['1', '2']), '1.2–')
    assert not data['applied']                                  # and what was found is still good for the other one
    assert at.call('apply_pause_cuts', job_id='found', candidate_ids=['2'])['removed_ms'] == 300

    assert at.job('lower_loud_lines', cue_ids=['c1'], to_db=-25)['lowered']
    assert at.job('add_sounds', sounds=[dict(file=str(at.folder/'叮.wav'), at_s=1.2, land='peak')], asked=True)['sounds']


def test_a_locked_fade_and_locked_music(film):  # noqa: F811
    at = film([-20, -20, -20, -20])
    at.stack = at.page.undo_stack
    write(at.folder/'曲.wav', tone(5.4, -30))
    placed = at.job('add_sounds', sounds=[dict(file=str(at.folder/'曲.wav'), at_s=.2, role='music')])['sounds'][0]
    music = next(clip for track in at.project.audio_tracks for clip in track.clips if clip.id == placed['clip_id'])
    lock(at, placed['edit_id'])
    length = music.timeline_out_ms
    at.call('cut_out', start_s=4.05, end_s=4.45)                # music goes on over a cut and stops that much earlier
    assert next(clip for track in at.project.audio_tracks for clip in track.clips if clip.id == music.id).timeline_out_ms == length - 400
    at.stack.undo()
    refusal(at, lambda: at.call('trim_clip', clip_id=music.id, end_s=4, asked=True), '0.2–')
    refusal(at, lambda: at.call('move_clip', clip_id=music.id, to_s=.5, asked=True), '0.2–')
    push(at, arc.lock_command(at.project, placed['edit_id'], on=False))
    fade = at.call('set_fade', clip_id=music.id, in_s=1.)['edit_id']
    lock(at, fade)
    for args in (dict(in_s=0), dict(in_s=.2)):
        refusal(at, lambda: at.call('set_fade', clip_id=music.id, asked=True, **args), '0.2–1.2')
    refusal(at, lambda: at.call('delete_clip', clip_id=music.id, asked=True), '0.2–1.2')
    from PIL import Image
    Image.new('RGB', (64, 64)).save(at.folder/'a.png')
    assert at.call('add_overlay_clip', media_path=str(at.folder/'a.png'), start_s=.4, duration_s=.5)       # nothing of it is heard


# ---------------------------------------------------------------- tools that know nothing of locks

def crop(working, clip=0):
    clip = working.video_tracks[0].clips[clip]
    clip.effects = dict(clip.effects, crop=dict(left=.1, right=0., top=0., bottom=0.))


def chat(desk, run):  # noqa: F811
    """What her own tool is answered, and what the chat remembers to undo."""
    turn = bunny_tools.TurnResult()
    bunny_tools._run_one(desk.window, bunny_tools.Tool('x', '', '', run), 'x', {}, None, True, turn)
    receipt, = turn.receipts
    return receipt, turn.undo


@pytest.mark.parametrize('known', [True, False])            # a timeline tool was used before in this chat, or none
def test_a_tool_of_the_chat_is_taken_back(locked, known):
    window = locked.window
    if known:
        window._bunny_bridge = locked.bridge
    else:
        window.built_page = lambda name: window.studio_page if name == 'studio' else None

    def run(_window, _args):
        locked.by_hand(lambda working: working.video_tracks[0].clips[0].effects.update(blendMode='screen'))
        locked.by_hand(crop)
        return '好了', bunny_tools.UndoRecord('stack', locked.stack, 0)
    locked.stack.redo()
    count, before = locked.stack.count(), everything(locked.project)
    said, undo = chat(locked, run)
    assert '没做成' in said and '1.0–2.2 秒' in said and '解锁' in said and not undo
    assert everything(locked.project) == before and locked.stack.count() == count and not locked.stack.canRedo()
    said, undo = chat(locked, lambda _window, _args: (push(locked, arc.note_command(locked.project, 0, 'a')), '好了')[1])
    assert '成功' in said and locked.stack.count() == count + 1
    if not known:
        window._bunny_bridge._production.stop('test')
        locked.stack.indexChanged.disconnect(window._bunny_bridge._bump)


def test_a_tool_that_fails_by_itself_keeps_its_own_words(locked):
    locked.window._bunny_bridge = locked.bridge

    def run(_window, _args):
        locked.by_hand(crop)
        raise bunny_tools.ToolError('没有这一条字幕')
    assert '没有这一条字幕' in chat(locked, run)[0]


def test_a_timeline_tool_inside_another_tool_goes_with_it(desk):  # noqa: F811
    desk.window._bunny_bridge = desk.bridge
    lock(desk, move(desk))
    count, before = desk.stack.count(), everything(desk.project)

    def run(_window, _args):
        desk('camera_move', start_s=6, end_s=7, zoom=1.2)
        desk.by_hand(crop)
        return '好了'
    assert '没做成' in chat(desk, run)[0]
    assert everything(desk.project) == before and desk.stack.count() == count and not desk.stack.canRedo()
    desk('camera_move', start_s=6, end_s=7, zoom=1.2)       # the revision it goes by is the one of now


def test_going_back_or_forward_over_a_lock_is_undone_the_other_way(desk):  # noqa: F811
    """``run_command`` presses Ctrl+Z for the user too: neither the locked edit nor the lock itself goes that way."""
    desk.window._bunny_bridge = desk.bridge
    desk.by_hand(crop)
    lock(desk, move(desk))
    before = seen(desk)
    for steps in (1, 2, 3):
        said, _undo = chat(desk, lambda _window, _args: ([desk.stack.undo() for _step in range(steps)], '好了')[1])
        assert '没做成' in said and seen(desk) == before and not desk.stack.canRedo()
    push(desk, arc.note_command(desk.project, 0, 'a'))
    assert '成功' in chat(desk, lambda _window, _args: (desk.stack.undo(), '好了')[1])[0]
    desk.by_hand(crop)                                      # the user's own change of it, taken back by them
    desk.by_hand(lambda working: working.video_tracks[0].clips[0].effects.pop('crop'))
    desk.stack.undo()
    before = seen(desk)
    assert '没做成' in chat(desk, lambda _window, _args: (desk.stack.redo(), '好了')[1])[0] and seen(desk) == before


def test_undoing_a_plan_over_a_lock_leaves_it_applied(desk):  # noqa: F811
    lock(desk, move(desk))
    desk.by_hand(crop)
    plan = Plan('p', 'text', desk.project.project_id, desk.bridge.revision, {}, '改字', [], status='awaiting_undo_approval',
                undo_index=desk.stack.index(), undo_revision=desk.bridge.revision)
    desk.bridge.plans['p'] = plan
    before = seen(desk)
    desk.bridge._decided('p', True, True)
    assert plan.status == 'applied' and '1.0–2.2 秒' in plan.message and seen(desk) == before


def test_without_locks_nothing_is_compared(desk, monkeypatch):  # noqa: F811
    desk.window._bunny_bridge = desk.bridge
    move(desk)
    push(desk, arc.note_command(desk.project, 1000, '太快', RING))
    monkeypatch.setattr(ar, 'read', lambda project: pytest.fail('the table was copied'))
    monkeypatch.setattr(ar.Guard, 'broken', lambda self, project: '' if not self else pytest.fail('compared'))
    desk('cut_out', start_s=1.2, end_s=1.4)
    assert '成功' in chat(desk, lambda _window, _args: (desk.by_hand(crop), '好了')[1])[0]


def test_a_later_table_of_locks_stops_nothing(desk):  # noqa: F811
    edit = move(desk)
    desk.project.studio_state[ar.KEY] = {'v': 2, 'locks': [dict(edit=edit, start_ms=1000, end_ms=2200)]}
    assert desk('cut_out', start_s=1.2, end_s=1.4)['cut_s']


# ---------------------------------------------------------------- the notes, read and answered

@pytest.fixture
def desk_seen(desk):  # noqa: F811
    """``read(**arguments)``: what ``list_notes`` gives a client, ``(answer, pictures)``."""
    import base64
    import io
    import numpy as np
    from PIL import Image
    from twobyteasr.local_mcp.production_edit_tools import register_edit_tools
    from twobyteasr.system.platform_media import ffmpeg_tool
    if not ffmpeg_tool().is_file():
        pytest.skip('no FFmpeg in tools/ffmpeg')
    declared = {}
    desk.window.studio_page.save_state = SimpleNamespace(setText=lambda text: None, setToolTip=lambda text: None,
                                                         setProperty=lambda name, value: None)
    settled = desk.folder/'settings'/'mcp'/'look-notice.json'           # said once already
    settled.parent.mkdir(parents=True, exist_ok=True)
    settled.write_text('{}')
    register_edit_tools(SimpleNamespace(tool=lambda annotations: lambda function: declared.setdefault(function.__name__, function)),
                        lambda method, ctx=None, **params: desk.bridge._production_call(method, params))

    def read(**arguments):
        result = declared['list_notes'](None, **arguments)
        assert [block.type for block in result.content] == ['text'] + ['image'] * (len(result.content) - 1)
        return json.loads(result.content[0].text), [np.asarray(Image.open(io.BytesIO(base64.b64decode(block.data))).convert('RGB')).astype(int)
                                                    for block in result.content[1:]]
    desk.read = read
    return desk


def note(desk, at_ms, text, ring=()):  # noqa: F811
    push(desk, arc.note_command(desk.project, at_ms, text, ring))
    return f'n{ar.read(desk.project)["next"] - 1}'


def test_the_ai_reads_the_notes_with_the_ring_on_the_film(desk_seen):
    desk = desk_seen  # noqa: F811
    first, late = move(desk), desk('add_effect', effect='saturation', start_s=5, end_s=7)['edit_id']
    assert 'notes_waiting' not in desk.bridge.op_status()['project']
    ringed, whole = note(desk, 1500, '太快了', RING), note(desk, 6000, '这里太暗')
    lock(desk, late)
    before = seen(desk)
    told, pictures = desk.read()
    assert seen(desk) == before and told['project_id'] == desk.project.project_id and told['revision'] == desk.bridge.revision
    assert told['notes'] == [
        dict(id=ringed, at_s=1.5, text='太快了', state='open', where=dict(x=50, y=45, w=20, h=10), aim=dict(x=.5, y=.462),
             edits_there=[first], picture=1),
        dict(id=whole, at_s=6, text='这里太暗', state='open', edits_there=[late], picture=2)]
    assert told['locked'] == [dict(edit_id=late, start_s=5, end_s=7, what=desk.rows()[1]['what'])]
    assert desk.bridge.op_status()['project']['notes_waiting'] == 2

    film, plain = desk.picture(1500), pictures[1]
    high, wide = film.shape[:2]
    assert len(pictures) == 2 and pictures[0].shape == film.shape == plain.shape

    def red(picture):
        return (picture[..., 0] > 190) & (picture[..., 1] < 90) & (picture[..., 2] < 90)
    drawn = red(pictures[0]) & ~red(film)
    rows, columns = drawn.nonzero()                         # the ring, where they drew it, and the film beside it as it is
    assert .38 * wide < columns.min() < .42 * wide and .58 * wide < columns.max() < .62 * wide
    assert .38 * high < rows.min() < .42 * high and .48 * high < rows.max() < .52 * high
    assert (pictures[0][round(.4 * high) - 4:round(.4 * high) + 5, wide // 2].min(axis=1) > 200).any()     # white beside the red
    away = abs(pictures[0] - film)
    away[round(.35 * high):round(.55 * high), round(.35 * wide):round(.65 * wide)] = 0
    assert away[:round(.7 * high)].max() < 30


def test_a_note_names_the_sound_that_came_in_with_an_edit_and_the_list_says_how_to_move_it(film):  # noqa: F811
    at = film([-20, -20, -8, -20])
    at.stack = at.page.undo_stack
    write(at.folder/'叮.wav', tone(.2, -10))
    shaken = at.call('add_effect', effect='saturation', start_s=1, end_s=4)['edit_id']
    near, far = (at.job('add_sounds', sounds=[dict(file=str(at.folder/'叮.wav'), at_s=when)])['sounds'][0]['edit_id'] for when in (1.2, 2.4))
    note(at, 3000, '晚一点再变色'), note(at, 5000, '这里没事')
    told = at.call('list_notes', pictures=False)['notes']
    assert told[0]['edits_there'] == [shaken, near] and told[1]['edits_there'] == []         # neither sound is heard any more
    rows = lambda: {row['id']: row for row in at.call('list_edits')['edits']}
    before = rows()
    assert 'clip_id' not in before[shaken] and before[near]['clip_id'] != before[far]['clip_id']
    at.call('move_clip', clip_id=before[near]['clip_id'], to_s=1.6)
    assert rows()[near]['start_s'] == 1.6
    at.call('withdraw_edits', ids=[far])
    assert 'clip_id' not in rows()[far]


def test_the_ring_on_a_picture_that_is_pushed_in_says_where_to_push_next(desk):  # noqa: F811
    from twobyteasr.local_mcp.this_moment import framing
    first = desk('camera_move', start_s=1, end_s=1.4, zoom=2, x=.8, y=.5)['edit_id']
    note(desk, 3000, '推近看这里', [[.1, .4], [.2, .4], [.2, .5], [.1, .5]])
    note(desk, 500, '这里也是', [[.1, .4], [.2, .4], [.2, .5], [.1, .5]])
    lock(desk, first)
    told = desk('list_notes', pictures=False)
    early, late = told['notes']
    assert 'aim' not in early and early['edits_there'] == [] and late['edits_there'] == [first]     # it is still pushed in then
    assert late['where'] == dict(x=15, y=45, w=10, h=10) and late['aim'] == dict(x=.475, y=.475)
    assert [row.get('framing_held_to_s') for row in told['locked']] == [12]
    push(desk, arc.lock_command(desk.project, first, on=False))
    desk('camera_move', start_s=3, end_s=3.4, zoom=4, centre=True, **late['aim'])
    left, top, right, bottom = [.475 - .125, .475 - .125, .475 + .125, .475 + .125]
    now = framing(desk.project, 3400)
    assert now['zoom'] == 4 and left < .475 < right and top < .475 < bottom


def test_a_moment_that_was_cut_away_and_a_picture_that_fails_leave_the_words(desk_seen, monkeypatch):
    from twobyteasr.exports import timeline_stills
    desk = desk_seen  # noqa: F811
    gone, kept, last = note(desk, 2500, '不要这个', RING), note(desk, 6000, '太吵'), note(desk, 12_000, '收得太急', RING)
    desk.cut((2, 3))
    told, pictures = desk.read()
    assert [(row['id'], row['at_s'], row.get('picture'), row['edits_there']) for row in told['notes']] == [
        (kept, 5, 1, []), (last, 11, 2, []), (gone, None, None, [])] and len(pictures) == 2     # at the very end: the last frame
    assert desk.read(ids=[gone])[1] == [] and desk.read(pictures=False)[1] == []

    def broken(*args, **values):
        raise RuntimeError('显卡没有回应')
    monkeypatch.setattr(timeline_stills, 'stills', broken)
    told, pictures = desk.read()
    assert pictures == [] and '显卡没有回应' in told['pictures_note'] and [row['text'] for row in told['notes']] == ['太吵', '收得太急', '不要这个']
    assert not any('picture' in row for row in told['notes'])


def test_more_notes_than_pictures(desk_seen):
    desk = desk_seen  # noqa: F811
    named = [note(desk, 500 * number, f'第 {number} 条') for number in range(14)]
    told, pictures = desk.read()
    assert len(told['notes']) == 14 and len(pictures) == 12 and [row.get('picture') for row in told['notes']][-3:] == [12, None, None]
    assert all(name in told['pictures_note'] for name in named[-2:]) and named[0] + ' ' not in told['pictures_note']
    told, pictures = desk.read(ids=named[-2:])
    assert [row['id'] for row in told['notes']] == named[-2:] and len(pictures) == 2 and 'pictures_note' not in told


def test_each_note_gets_an_answer(desk):  # noqa: F811
    first, second = note(desk, 1500, '太快了', RING), note(desk, 6000, '这里太暗')
    push(desk, arc.hand_command(desk.project))
    edit = move(desk)
    assert '还没读过' in desk.refused('answer_notes', answers=[dict(id=first, done=True, say='改了')])
    desk('list_notes', pictures=False)
    count = desk.stack.count()
    done = desk('answer_notes', answers=[dict(id=first, done=True, say='放慢到 0.8 秒', edits=[edit]), dict(id=second, done=False, say='那里是夜景')])
    assert done['answered'] == [first, second] and done['notes_waiting'] == 0 and done['undoable']
    assert desk.stack.count() == count + 1 and done['revision'] == desk.bridge.revision
    assert desk('list_notes', pictures=False)['notes'] == []
    row, = desk('list_notes', ids=[second], pictures=False)['notes']
    assert (row['state'], row['answer']) == ('left', '那里是夜景')
    desk.stack.undo()
    assert [row['state'] for row in desk('list_notes', pictures=False)['notes']] == ['handed', 'handed']


def test_an_answer_that_does_not_fit_changes_nothing(desk):  # noqa: F811
    name = note(desk, 1500, '太快了', RING)
    desk('list_notes', pictures=False)
    good = dict(id=name, done=True, say='改了')
    for wrong, said in (([], 'answers'), ('改了', 'answers'), ([good, 'x'], 'answers'), ([dict(good, done='false')], 'done'),
                        ([dict(id=name, say='改了')], 'done'), ([dict(good, note='x')], 'answers'), ([dict(good, say=' ')], 'say'),
                        ([good, dict(good, id='n9')], 'n9'), ([dict(good, edits=['e9'])], 'e9'), ([dict(good, id=['n1'])], 'list_notes')):
        assert said in desk.refused('answer_notes', answers=wrong)
    assert 'n9' in desk.refused('list_notes', ids=['n9']) and 'ids' in desk.refused('list_notes', ids=[])
    desk('list_notes', pictures=False)
    push(desk, arc.note_command(desk.project, 1500, '太慢了', RING, note_id=name))            # they thought better of it meanwhile
    assert name in desk.refused('answer_notes', answers=[good]) and ar.waiting(desk.project) == 1
    desk('list_notes', pictures=False)
    assert desk('answer_notes', answers=[good])['notes_waiting'] == 0
    desk.project.studio_state[ar.KEY] = {'v': 2}
    assert '更新版本' in desk.refused('list_notes') and '更新版本' in desk.refused('answer_notes', answers=[good])


def test_the_list_of_edits_says_what_is_locked(desk):  # noqa: F811
    first, second = move(desk), move(desk, 6.)
    lock(desk, second)
    assert [(row['id'], row.get('locked')) for row in desk('list_edits')['edits']] == [(first, None), (second, True)]


def test_the_two_tools_say_what_they_are_for():
    import asyncio
    from twobyteasr.app import bunny_hands
    from twobyteasr.app.bunny_native import fixed_tools
    from twobyteasr.local_mcp.mcp_stdio import build_server
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert tools['list_notes'].annotations.read_only_hint and not tools['answer_notes'].annotations.read_only_hint
    assert set(tools['list_notes'].input_schema['properties']) == {'project_id', 'ids', 'pictures'}
    assert 'notes_waiting' in tools['get_status'].description and 'list_notes' in tools['get_status'].description
    said = {tool['function']['name']: tool['function']['description'] for tool in fixed_tools()}
    assert all(word in said['mcp__list_notes'] for word in ('nothing else', 'answer_notes', 'locked_by_user', 'only they can unlock'))
    assert '"done": true' in said['mcp__answer_notes']
    assert bunny_hands.risk('list_notes', {}) == 'read' and bunny_hands.risk('answer_notes', dict(answers=[dict(id='n1')])) == 'edit'
    assert bunny_hands.describe(None, 'local_mcp', dict(name='answer_notes', arguments=dict(project_id='p', revision=3, answers=[
        dict(id='n1', done=True, say='放慢了'), dict(id='n2', done=False, say='那里是夜景')]))) == '回复你留的意见 改了：放慢了；没改：那里是夜景'


@pytest.mark.parametrize('allowed, sees', [(False, True), (True, False), (True, True)])
def test_a_chat_that_may_not_look_gets_the_words(desk_seen, monkeypatch, allowed, sees):
    from PySide6.QtCore import QObject
    from twobyteasr.app import bunny_mcp, bunny_permissions
    desk = desk_seen  # noqa: F811
    note(desk, 1500, '太快了', RING)
    asked = []

    def on_gui(_worker, method, _follow_job=False, **params):
        asked.append((method, params))
        return desk.bridge._production_call(method, params) if method != '_show' else None
    monkeypatch.setattr(bunny_mcp, 'on_gui', on_gui)
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, see_screen=allowed))
    worker = SimpleNamespace(session=SimpleNamespace(sees=sees), _images=(), parent=QObject())
    told = bunny_mcp.local_call(worker, 'list_notes', {})
    assert told['notes'][0]['text'] == '太快了' and told['notes'][0]['where']['x'] == 50
    if allowed and sees:
        assert len(worker._images) == 1 and told['notes'][0]['picture'] == 1 and '图在这条消息后面' in told['pictures_note']
        assert '第' not in told['pictures_note']
        worker._images_before = 2                               # what the batch before it gave comes first
        again = bunny_mcp.local_call(worker, 'list_notes', {})
        assert '从第 4 张开始' in again['pictures_note'] and len(worker._images) == 2
    else:
        assert not worker._images and 'picture' not in told['notes'][0] and len(asked) == 1 and asked[0][1]['pictures'] is False
        assert ('截图' if not allowed else '看不了图') in told['pictures_note'] and '没有给你' in told['pictures_note']
