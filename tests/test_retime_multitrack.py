"""P5-RETIME-02. Project-clock sounds versus picture-clock components.

No device, decoder, model, or export. Timings and guards come from the fixture,
not the product mapping. Use one fresh project and undo stack per case.
"""
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction

import pytest

from tests.test_clip_speed import film
from tests.test_speed_chains import CHAIN, EDITS, build, verify
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.audio_keyframes import KEY as CURVES
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.cut_ripple import STEMS
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_media_pool import detach_clip_audio
from twobyteasr.timeline.studio_transitions import KEY as FADES, set_transition, transition_windows


def lane(p, key):
    return next(t for t in p.audio_tracks if any(c.id == key for c in t.clips))


def main(p, *indices):
    return [('V1', p.video_tracks[0].clips[i].id) for i in indices]


def span(c):
    return c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms, c.playback_rate


def linked(p):
    video = {v.id: span(v) for v in p.video_tracks[0].clips}
    for track in p.audio_tracks:
        if track.linked_video_track_id != 'V1':
            continue
        assert len(track.clips) == len(video)
        assert {a.linked_video_clip_id: span(a) for a in track.clips} == video


def commit(film, op):
    before, pos = film.everything(), film.stack.index()
    cmd = op()
    assert (film.everything(), film.stack.index()) == (before, pos)
    film.stack.push(cmd)
    assert film.stack.index() == pos + 1
    linked(film.project)
    after = film.everything()
    assert before != after
    film.stack.undo()
    assert (film.everything(), film.stack.index()) == (before, pos)
    film.stack.redo()
    assert (film.everything(), film.stack.index()) == (after, pos + 1)


def refused(film, op, *details):
    before, pos, count = film.everything(), film.stack.index(), film.stack.count()
    with pytest.raises(ValueError) as failure:
        op()
    assert (film.everything(), film.stack.index(), film.stack.count()) == (before, pos, count)
    assert all(token in str(failure.value) for token in details), str(failure.value)


def add_sound(film, start, end, name='独立音效'):
    key = film.put('音乐.mp3', start, end, name)
    item = film.find(key)
    item.gain_db = -6.5
    item.effects['future'] = {'key': ['保留', 7, None]}
    return key


def fade_pair(p, key, width=60):
    track = lane(p, key)
    first = set_transition(p, 'audio', track.id, right_clip_id=key, edge='in', duration_ms=width)
    last = set_transition(p, 'audio', track.id, left_clip_id=key, edge='out', duration_ms=width)
    return first, last


def fade_times(p, key):
    rows = transition_windows(p, 'audio')[key]['envelopes']
    return [(r['role'], r['start_ms'], r['end_ms']) for r in rows]


# [4000,8000) becomes [4000,6000). Contact at the exclusive edge is not overlap.
PLACEMENTS = {
    'before': (3500, 4000), 'head': (4000, 5000), 'inside': (5100, 5500),
    'tail': (7400, 8000), 'at-end': (8000, 8300), 'across-left': (3700, 4300),
    'across-right': (7600, 8200), 'covers': (3700, 8300), 'same': (4000, 8000),
    'one-ms': (7999, 8400), 'threshold': (3500, 8500), 'bed': (0, 12000),
}


@pytest.mark.parametrize('placement', PLACEMENTS)
@pytest.mark.parametrize('ripple', [False, True])
def test_project_clock_audio(film, placement, ripple):
    p = film.project
    start, end = PLACEMENTS[placement]
    key = add_sound(film, start, end)
    sound = deepcopy(film.find(key))
    fade_pair(p, key)
    cue = p.cues[2]
    cue.text = '人工保留'
    p.asr_evidence['raw'] = {'time': [4203, 4349], 'tokens': ['原始辨識']}
    archive = deepcopy(p.asr_evidence)
    commit(film, lambda: clip_timing_command(p, main(p, 1), rate=2, ripple=ripple))
    assert span(film.main[1]) == (4000, 8000, 4000, 6000, 2)
    assert film.main[2].timeline_in_ms == (6000 if ripple else 8000)
    shift = -2000 if ripple and start >= 8000 else 0
    sound.timeline_in_ms += shift
    sound.timeline_out_ms += shift
    assert film.find(key) == sound
    assert fade_times(p, key) == [('in', start+shift, start+shift+60), ('out', end+shift-60, end+shift)]
    assert p.cues[2].text == '人工保留' and p.asr_evidence == archive


@pytest.mark.parametrize('ripple', [False, True])
def test_linked_fades_and_manual_keys(film, ripple):
    p = film.project
    sound = p.audio_tracks[0].clips[1]
    sound.gain_db = -8.
    sound.enabled = False
    sound.effects['future'] = {'never': 'drop'}
    key = sound.id
    fade_pair(p, key, 175)
    pinned = add_sound(film, 4150, 4650)
    fx_lane = lane(p, pinned)
    points = [[4100, -5., 'linear'], [4510, -9., 'smooth']]
    p.studio_state[CURVES] = {fx_lane.id: {'manual': deepcopy(points)}}
    commit(film, lambda: clip_timing_command(p, main(p, 1), duration_ms=2000, ripple=ripple))
    assert p.studio_state[CURVES][fx_lane.id]['manual'] == points
    assert fade_times(p, key) == [('in', 4000, 4175), ('out', 5825, 6000)]
    linked_sound = film.find(key)
    assert (linked_sound.enabled, linked_sound.gain_db, linked_sound.effects) == (
        False, -8., {'future': {'never': 'drop'}})
    saved = load_project(save_project(p, film.folder/'fades.2byteproj'))
    assert asdict(lane(saved, pinned)) == asdict(lane(p, pinned))
    assert saved.studio_state[FADES] == p.studio_state[FADES]
    linked(saved)


@pytest.mark.parametrize('case', ['linked-lock', 'fx-lock', 'own', 'microphone', 'stem', 'detached',
                                  'orphan', 'authored', 'locked-1ms', 'mixed', 'follower-lock'])
def test_real_conflicts(film, case):
    p = film.project
    key = add_sound(film, 0, 1000, '麦克风' if case == 'microphone' else '音效甲')
    fx = lane(p, key)
    expected = [fx.name]
    keys = main(p, 1, 0)
    if case == 'linked-lock':
        p.audio_tracks[0].locked = True
        expected = ['锁']
    elif case == 'fx-lock':
        fx.locked = True
        expected.append('锁')
    elif case == 'locked-1ms':
        fx.locked = True
        film.find(key).timeline_out_ms = film.find(key).source_out_ms = 1
        expected.append('锁')
    elif case == 'own':
        detach_clip_audio(p, 'V1', film.main[1].id)
        expected = ['分离']
    elif case == 'microphone':
        expected.append('同步')
    elif case == 'stem':
        p.studio_state[STEMS] = [dict(source=p.audio_tracks[0].id, lanes=[fx.id], start=0, end=1000)]
        expected.append('分离')
    elif case == 'detached':
        p.av_track_groups[0].linked = False
        expected = ['分离']
    elif case == 'orphan':
        film.find(key).link_group_id = 'missing-link'
        expected.append('关联')
    elif case == 'authored':
        from twobyteasr.timeline import edit_ledger
        table = edit_ledger.read(p)
        table['objects']['hit'] = dict(kind='audio', id=key, **edit_ledger.pinned(edit_ledger.moments(p), 0))
        p.studio_state[edit_ledger.KEY] = table
        expected.append('画面')
    elif case == 'mixed':
        keys.append((fx.id, key))
        expected = ['同一']
    elif case == 'follower-lock':
        add_follower(p).locked = True
        expected = ['锁']
    refused(film, lambda: clip_timing_command(p, keys, rate=2), *expected)


def add_follower(p):
    from twobyteasr.projects.studio_project import sync_linked_av_contract
    p.media_pool[0].audio_metadata['streams'] = [
        dict(ordinal=i, index=i+1, channels=2, sample_rate=48000, default=i == 0) for i in range(2)]
    sync_linked_av_contract(p)
    return next(t for t in p.audio_tracks if t.stream_ordinal == 1)


def test_linked_extra_stream_keeps_identity(film):
    p = film.project
    other = add_follower(p)
    key = other.clips[1].id
    other.clips[1].gain_db = -13.5
    add_sound(film, 4000, 4500)
    commit(film, lambda: clip_timing_command(p, main(p, 1), rate=2))
    assert film.find(key).stream_index == 1 and film.find(key).gain_db == -13.5


@pytest.mark.parametrize('kind', ['overlap', 'overtake', 'manual', 'crossfade', 'duck', 'linked-fade'])
def test_unsafe_ripple_fails_as_one(film, kind):
    p = film.project
    first = add_sound(film, 7500, 8000)
    fx = lane(p, first)
    if kind == 'overlap':
        second = add_sound(film, 9500, 10000)
        why = '重叠'
    elif kind == 'overtake':
        second = add_sound(film, 8001, 8200)
        why = '顺序'
    elif kind == 'manual':
        second = add_sound(film, 11000, 11250)
        p.studio_state[CURVES] = {fx.id: {'manual': [[7700, 0., 'hold'], [11100, -7., 'linear']]}}
        why = '包络'
    elif kind == 'crossfade':
        second = add_sound(film, 8000, 8500)
        set_transition(p, 'audio', fx.id, first, second, 'seam', 150)
        why = '转场'
    elif kind == 'duck':
        p.studio_state[CURVES] = {fx.id: {'duck': [[5100, -1., 'linear'], [5101, -4., 'linear']]}}
        why = '包络'
    else:
        fx = p.audio_tracks[0]
        set_transition(p, 'audio', fx.id, left_clip_id=fx.clips[1].id, edge='out', duration_ms=2500)
        why = '淡'
    refused(film, lambda: clip_timing_command(p, main(p, 1), rate=2), fx.name, why)


def test_crossing_sound_and_later_clip_can_share_lane(film):
    p = film.project
    first = add_sound(film, 7500, 8111)
    second = add_sound(film, 10611, 11111)
    commit(film, lambda: clip_timing_command(p, main(p, 1), rate=2))
    assert film.when(first) == (7500, 8111)
    assert film.when(second) == (8611, 9111)


def test_mixed_selection_uses_original_clock(film):
    p = film.project
    keys = [add_sound(film, a, b) for a, b in [(250, 700), (4300, 4800), (8300, 8900)]]
    original = deepcopy(lane(p, keys[0]))
    commit(film, lambda: clip_timing_command(p, main(p, 1, 2, 0), rate=2))
    assert lane(p, keys[0]) == original
    assert [span(v) for v in film.main] == [(a, a+4000, a//2, a//2+2000, 2) for a in (0, 4000, 8000)]


def test_audio_only_retime_carries_both_fades_and_updates_journal(film):
    from twobyteasr.studio.field_batches import prepare
    p = film.project
    first = add_sound(film, 1000, 3000)
    second = add_sound(film, 4000, 6000)
    fx = lane(p, first)
    for key in (first, second):
        fade_pair(p, key, 150)
    cmd = clip_timing_command(p, [(fx.id, first)], rate=2)
    rows, _ = prepare(p, cmd)
    assert {r[0][0] for r in rows} == {'audio_tracks', 'studio_state'}
    commit(film, lambda: cmd)
    assert [(r['start_ms'], r['end_ms']) for r in p.studio_state[FADES]] == [
        (1000, 1150), (1850, 2000), (3000, 3150), (4850, 5000)]
    saved = load_project(save_project(p, film.folder/'audio-only.2byteproj'))
    assert saved.studio_state[FADES] == p.studio_state[FADES]


@pytest.mark.parametrize('seam', [False, True])
def test_audio_only_does_not_discard_or_shorten_transition(film, seam):
    p = film.project
    first = add_sound(film, 500, 2500)
    second = add_sound(film, 2500, 4500)
    fx = lane(p, first)
    if seam:
        set_transition(p, 'audio', fx.id, first, second, 'seam', 300)
    else:
        set_transition(p, 'audio', fx.id, left_clip_id=first, edge='out', duration_ms=1200)
    refused(film, lambda: clip_timing_command(p, [(fx.id, first)], rate=2, ripple=False),
            fx.name, '转场' if seam else '淡')


@pytest.mark.parametrize('op', ['ripple_start', 'ripple_end', 'range'])
def test_short_voice_full_chain(film, op):
    p = film.project
    key = add_sound(film, 0, 2000)
    fx = lane(p, key)
    commit(film, lambda: clip_timing_command(p, [(fx.id, key)], rate=2, pitch_cents=-225, formant=True))
    voice = deepcopy(lane(p, key))
    raw = build(film, 'VFR')
    assert lane(p, key) == voice
    verify(p, CHAIN, raw, 'chain')
    command = (lambda: ripple_ranges_command(p, [(4000, 4400)])) if op == 'range' else (
        lambda: playhead_edit_command(p, op, 4200))
    commit(film, command)
    spans = CHAIN[:1] + EDITS[op] + CHAIN[2:]
    verify(p, spans, raw, 'cut')
    reopened = load_project(save_project(p, film.folder/'mixed.2byteproj'))
    verify(reopened, spans, raw, 'reopen')
    start = film.stack.index()
    film.stack.push(clip_timing_command(reopened, main(reopened, *range(len(spans))), rate=1))
    assert film.stack.index() == start+1 and lane(reopened, key) == voice
    verify(reopened, [(a, b, 1) for a, b, _ in spans], raw, 'reset')
    film.stack.undo()
    verify(reopened, spans, raw, 'undo')
    film.stack.redo()
    verify(reopened, [(a, b, 1) for a, b, _ in spans], raw, 'redo')
    linked(reopened)
    assert lane(reopened, key) == voice


def test_long_music_does_not_get_overlaid_by_a_later_sound(film):
    p = film.project
    first = add_sound(film, 1000, 8400, '背景')
    add_sound(film, 9000, 9500, '背景')
    refused(film, lambda: clip_timing_command(p, main(p, 1), rate=2), '背景', '重叠')
    assert film.when(first) == (1000, 8400)


def test_detached_id_without_competing_sound_is_still_protected(film):
    p = film.project
    p.av_track_groups[0].linked = False
    refused(film, lambda: clip_timing_command(p, main(p, 1), rate=2), '分离')


def test_sound_in_unchanged_prefix_does_not_acquire_envelope_keys(film):
    p = film.project
    key = add_sound(film, 1000, 1400)
    fx = lane(p, key)
    before = {fx.id: {'manual': [[1100, 0., 'linear'], [1350, -2., 'linear']]}}
    p.studio_state[CURVES] = deepcopy(before)
    commit(film, lambda: clip_timing_command(p, main(p, 1), rate=2))
    assert p.studio_state[CURVES] == before


def test_off_grid_short_sound_does_not_change_word_clock(film):
    from tests.test_clip_timing import _off_grid, _clocks
    p = film.project
    _off_grid(p)
    evidence = deepcopy(p.asr_evidence)
    key = add_sound(film, 4003, 4291)
    before = deepcopy(film.find(key))
    timing = _clocks(p)
    commit(film, lambda: clip_timing_command(p, main(p, 1), rate=8))
    assert _clocks(p) == (4000, 4188, 4000, 4020, 4000, 4020)
    saved = load_project(save_project(p, film.folder/'short-8x.2byteproj'))
    film.stack.push(clip_timing_command(saved, main(saved, 1), rate=1))
    assert _clocks(saved) == timing and saved.asr_evidence == evidence
    assert lane(saved, key).clips == [before]


@pytest.mark.parametrize('op', ['split', 'ripple_start', 'ripple_end', 'range'])
def test_every_audio_stream_carries_its_own_mix_across_a_cut(film, op):
    p = film.project
    other = add_follower(p)
    other.muted = False
    second = other.clips[1]
    second.gain_db = -14.
    second.enabled = False
    second.effects['extraV8'] = {'band': [200, 1000]}
    primary = p.audio_tracks[0].clips[1]
    primary.gain_db = -4.
    raw = build(film, 'VFR')
    for sound in (primary, second):
        fade_pair(p, sound.id, 110)
    command = (lambda: ripple_ranges_command(p, [(4000, 4400)])) if op == 'range' else (
        lambda: playhead_edit_command(p, op, 4200))
    commit(film, command)
    expected = CHAIN[:1] + EDITS[op] + CHAIN[2:]
    verify(p, expected, raw, op)
    saved = load_project(save_project(p, film.folder/'streams.2byteproj'))
    linked(saved)
    verify(saved, expected, raw, 'reopen')
    for track, gain in [(saved.audio_tracks[0], -4.), (next(t for t in saved.audio_tracks
                                                         if t.stream_ordinal == 1), -14.)]:
        pieces = [c for c in track.clips if c.playback_rate == 2]
        assert len(pieces) == len(EDITS[op])
        assert all(c.gain_db == gain for c in pieces)
        if gain == -14.:
            assert not track.muted and all(not c.enabled and c.stream_index == 1 for c in pieces)
            assert all(c.effects == {'extraV8': {'band': [200, 1000]}} for c in pieces)
        start, stop = pieces[0].timeline_in_ms, pieces[-1].timeline_out_ms
        assert fade_times(saved, pieces[0].id)[0] == ('in', start, start+110)
        assert fade_times(saved, pieces[-1].id)[-1] == ('out', stop-110, stop)


def test_split_after_speed_reset_keeps_all_followers(film):
    p = film.project
    other = add_follower(p)
    other.clips[1].gain_db = -13.
    for rate in (2, 1):
        film.stack.push(clip_timing_command(p, main(p, 1), rate=rate))
    commit(film, lambda: playhead_edit_command(p, 'split', 5800))
    track = next(t for t in p.audio_tracks if t.stream_ordinal == 1)
    assert [clip.gain_db for clip in track.clips[1:3]] == [-13., -13.]


@pytest.mark.parametrize('method', ['split', 'trim', 'Q'])
def test_same_fractional_source_boundary_after_an_earlier_cut(film, method):
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.retime_clock import locate_source
    p = film.project
    raw = build(film, 'VFR')
    # The left shot runs at 5/4 speed. At 401 project ms its exact source
    # is 501.25. At 802 project ms the boundary is 1002.5, tie to even
    # on the source clock. The intervening odd origin must not flip the tie.
    def cut(project, index, position):
        clip = project.video_tracks[0].clips[index]
        if method == 'trim':
            return clip_edit_command(project, 'V1', 'trim', clip_id=clip.id,
                                     start=position, end=clip.timeline_out_ms)
        return playhead_edit_command(project, 'split' if method == 'split' else 'ripple_start', position)

    film.stack.push(cut(p, 0, 401))
    saved = load_project(save_project(p, film.folder/'odd.2byteproj'))
    original_time = Fraction(1500 * 4, 5)
    after_first = original_time - (401 if method == 'Q' else 0)
    first_piece = saved.video_tracks[0].clips[int(method == 'split')]
    assert first_piece.source_in_ms == 501
    assert locate_source(saved, [first_piece], first_piece.asset_id, 1500) == after_first
    pos = 401 if method == 'Q' else 802
    film.stack.push(cut(saved, int(method == 'split'), pos))
    piece = saved.video_tracks[0].clips[2 if method == 'split' else 0]
    assert piece.source_in_ms == 1002 and saved.asr_evidence == raw
    after_second = after_first - (401 if method == 'Q' else 0)
    assert locate_source(saved, [piece], piece.asset_id, 1500) == after_second
    linked(saved)
    film.stack.undo()
    film.stack.redo()
    assert saved.video_tracks[0].clips[2 if method == 'split' else 0].source_in_ms == 1002


def test_history_owns_audio_effects_after_retime(film):
    p = film.project
    sound = p.audio_tracks[0].clips[1]
    sound.effects['user'] = {'marks': [1, 2]}
    cmd = clip_timing_command(p, main(p, 1), rate=2)
    film.stack.push(cmd)
    # An extension may retain the old object or mutate the new live record.
    # Neither side is the undo record.
    sound.effects['user']['marks'][0] = 90
    assert film.find(sound.id).effects['user']['marks'] == [1, 2]
    film.find(sound.id).effects['user']['marks'][1] = 80
    film.stack.undo()
    assert film.find(sound.id).effects['user']['marks'] == [1, 2]
    film.stack.redo()
    assert film.find(sound.id).effects['user']['marks'] == [1, 2]


@pytest.mark.parametrize('op', ['split', 'ripple_start', 'ripple_end'])
def test_locked_extra_stream_refuses_every_cut(film, op):
    p = film.project
    other = add_follower(p)
    for rate in (2, 1):
        film.stack.push(clip_timing_command(p, main(p, 1), rate=rate))
    next(t for t in p.audio_tracks if t.id == other.id).locked = True
    refused(film, lambda: playhead_edit_command(p, op, 6000), '锁')


def raw_state(film):
    # to_dict() validates and repairs associations. A stale link must be
    # exercised before serialization, exactly as presented to the planner.
    p = film.project
    return deepcopy((p.video_tracks, p.audio_tracks, p.av_track_groups, p.media_pool,
                     p.asr_evidence, p.studio_state, p.cues, film.stack.index(), film.stack.count()))


@pytest.mark.parametrize('case', ['stale-time', 'stale-asset', 'duplicate', 'orphan-group', 'stem-lane'])
def test_cannot_overwrite_a_stale_relationship(film, case):
    p = film.project
    keys = main(p, 1)
    audio = p.audio_tracks[0]
    other = audio.clips[1]
    if case == 'stale-time':
        other.source_in_ms += 45
    elif case == 'stale-asset':
        other.asset_id = film.pool['音乐.mp3']
    elif case == 'duplicate':
        duplicate = deepcopy(other)
        duplicate.id += '-copy'
        audio.clips.append(duplicate)
    else:
        key = add_sound(film, 4300, 5100)
        audio = lane(p, key)
        keys = [(audio.id, key)]
        if case == 'orphan-group':
            film.find(key).link_group_id = 'unresolved'
        else:
            p.studio_state[STEMS] = [dict(source=p.audio_tracks[0].id, lanes=[audio.id], start=4300, end=5100)]
    before = raw_state(film)
    with pytest.raises(ValueError) as error:
        clip_timing_command(p, keys, rate=2)
    assert raw_state(film) == before
    assert audio.id in str(error.value)


def test_pending_stream_probe_cannot_write_metadata_on_rejection(film):
    p = film.project
    add_sound(film, 1000, 8500)
    add_sound(film, 9000, 10000)
    p.media_pool[0].audio_metadata['streams'] = [
        dict(ordinal=i, index=i+1, channels=2, sample_rate=48000, default=i == 0) for i in range(2)]
    before = raw_state(film)
    with pytest.raises(ValueError):
        clip_timing_command(p, main(p, 1), rate=2)
    assert raw_state(film) == before


@pytest.mark.parametrize('ripple', [False, True])
def test_locked_independent_sound_has_no_nonripple_writes(film, ripple):
    p = film.project
    key = add_sound(film, 4500, 4800)
    fade_pair(p, key)
    lane(p, key).locked = True
    old = deepcopy((lane(p, key), p.studio_state[FADES]))
    if ripple:
        refused(film, lambda: clip_timing_command(p, main(p, 1), rate=2), '锁', '独立音效')
    else:
        commit(film, lambda: clip_timing_command(p, main(p, 1), rate=2, ripple=False))
    assert (lane(p, key), p.studio_state[FADES]) == old


@pytest.mark.parametrize('ripple', [False, True])
def test_expanding_an_end_shot_never_stretches_project_sound(film, ripple):
    p = film.project
    key = add_sound(film, 8200, 9150)
    fade_pair(p, key)
    music = add_sound(film, 0, 17000, 'BGM')
    before = deepcopy((lane(p, key), lane(p, music), p.studio_state[FADES]))
    commit(film, lambda: clip_timing_command(p, main(p, 2), rate=.5, ripple=ripple))
    assert (lane(p, key), lane(p, music), p.studio_state[FADES]) == before
    assert span(film.main[-1]) == (8000, 12000, 8000, 16000, .5)


def test_new_sound_at_ripple_destination_is_named_by_times_and_file(film):
    p = film.project
    add_sound(film, 7500, 8000)
    add_sound(film, 9600, 9900)
    refused(film, lambda: clip_timing_command(p, main(p, 1), rate=2),
            '独立音效', '音乐.mp3', '7500', '7600', '7900', '重叠')

def test_real_card_keeps_linked_selection_when_playhead_follows_one_segment(film):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.studio.clip_speed_panel import ClipSpeedCard
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.timeline.studio_selection import ClipSelection, expand_linked_selection

    p = film.project
    effect = add_sound(film, 0, 800)
    timeline = WaveformTimeline()
    timeline.thumbnail_requests_enabled = False
    timeline.set_project(p)
    targets = {c.id for c in film.main}
    choice = expand_linked_selection(p, ClipSelection(video_ids=targets))
    timeline._publish_clip_selection(choice)
    card = ClipSpeedCard(SimpleNamespace(project=p, timeline=timeline, undo_stack=film.stack))
    card.set_expanded(True)
    runtime = state_for(p)

    def follow_playhead(_):
        # A structural refresh selects the mapped shot while its audio set
        # remains a multi-selection. Selection belongs to the speed command.
        if timeline.selected_video_clip_id:
            timeline.selected_segment_id = film.main[0].id
            timeline.selected_segment_ids = {timeline.selected_segment_id}

    runtime.subscribe(follow_playhead)
    try:
        for rate in (2., 1.):
            before = film.stack.index()
            card.presets[rate].click()
            assert card.apply_button.isEnabled(), card.status.text()
            card.apply_button.click()
            QApplication.processEvents()
            assert film.stack.index() == before + 1
            assert all(v.playback_rate == rate for v in film.main)
            assert timeline.clip_selection() == choice
            assert not card.status.text()
            for step in (film.stack.undo, film.stack.redo):
                step()
                QApplication.processEvents()
                assert timeline.clip_selection() == choice
        # No historical command can steal the user's later independent selection.
        timeline._publish_clip_selection(ClipSelection(audio_ids={effect}))
        film.stack.undo()
        assert timeline.selected_audio_clip_ids == {effect} and not timeline.selected_segment_ids
        # A genuinely mixed selection is still refused.
        timeline._publish_clip_selection(ClipSelection(video_ids=targets, audio_ids={effect}))
        card.refresh(force=True)
        assert not card.apply_button.isEnabled() and card.status.text()
    finally:
        runtime.unsubscribe(follow_playhead)
        card.close()
        timeline.close()
