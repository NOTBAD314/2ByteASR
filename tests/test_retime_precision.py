"""Synthetic retime regressions. The oracle consumes source observations, never product maps."""
from copy import deepcopy
from fractions import Fraction
from random import Random

import pytest

from tests.test_clip_speed import film
from tests.test_speed_chains import build, CADENCES
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.clip_speed import clip_speed_command, clip_timing_command
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command


def audio(p):
    def span(c):
        return c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms, c.playback_rate
    sounds = [c for lane in p.audio_tracks for c in lane.clips]
    linked = [c for c in sounds if c.linked_video_clip_id]
    assert len(linked) == len(p.video_tracks[0].clips)
    assert {c.linked_video_clip_id: span(c) for c in linked} == {c.id: span(c) for c in p.video_tracks[0].clips}
    return deepcopy([c for c in sounds if not c.linked_video_clip_id])


def ticks(p, cue):
    words, reason = cue_words(p, cue)
    assert words, reason
    return [(w.start_ms, w.end_ms) for w in words]


def reset(p):
    return clip_timing_command(p, [('V1', c.id) for c in p.video_tracks[0].clips], rate=1)


def reopen(film, p, name):
    restored = load_project(save_project(p, film.folder / (name + '.2byteproj')))
    assert p.schema_version == restored.schema_version
    assert p.asr_evidence == restored.asr_evidence
    return restored


@pytest.mark.parametrize('cadence', CADENCES)
@pytest.mark.parametrize('op', ['Q', 'W', 'ranges'])
def test_seeded_interleaving(film, cadence, op):
    p = film.project
    observations = build(film, cadence)
    bgm = audio(p)
    rates = [.5, .75, 1.25, 1.5, 2, 4, 8]
    seed = 41401 + CADENCES.index(cadence)
    Random(seed).shuffle(rates)
    if op == 'ranges':
        cut = ripple_ranges_command(p, [(3400, 3450), (4100, 4200)])
        sections = [(4000, 4400), (4500, 5800), (6000, 8000)]
    else:
        cut = playhead_edit_command(p, 'ripple_start' if op == 'Q' else 'ripple_end', 4200)
        sections = [(6000, 8000)] if op == 'Q' else [(4000, 6000)]
    sections = [(0, 4000), *sections, (8000, 12000)]
    film.stack.push(cut)
    film.stack.undo()
    film.stack.redo()
    p = reopen(film, p, 'first')
    for step, rate in enumerate([*rates, 1]):
        keys = [('V1', v.id) for v in p.video_tracks[0].clips]
        film.stack.push(clip_timing_command(p, keys, rate=rate))
        if step % 2 == 0:
            film.stack.undo()
            film.stack.redo()
        if step in (2, 6):
            p = reopen(film, p, str(step))
        context = (seed, cadence, op, rates[:step+1], rate)
        assert p.asr_evidence == observations and audio(p) == bgm, context
        expected = {}
        t = 0
        assert len(keys) == len(sections)
        for v, (a, b) in zip(p.video_tracks[0].clips, sections):
            def project(x):
                return t + round(Fraction(x-a) / Fraction(str(rate)))
            assert (v.source_in_ms, v.source_out_ms, v.timeline_in_ms, v.timeline_out_ms) == (
                a, b, t, project(b)), context
            for ref, src in observations.items():
                if a <= src['start_ms'] and src['end_ms'] <= b:
                    expected[ref] = [(project(w['start_ms']), project(w['end_ms'])) for w in src['words']]
            t = project(b)
        assert len(p.cues) == len(expected)
        for cue in p.cues:
            ref, = cue.evidence_refs
            assert ticks(p, cue) == expected[ref], (context, ref)
            assert (cue.start_ms, cue.end_ms) == (expected[ref][0][0], expected[ref][-1][1])


@pytest.mark.parametrize('op', ['move', 'paste', 'trim'])
def test_child_clock(film, op):
    p = film.project
    raw = build(film, 'VFR')
    bgm = audio(p)
    key = film.main[1].id
    film.stack.push(clip_speed_command(p, 'V1', key, 1.5))
    # An odd cut gives a fractional source origin. The integer clip edge is
    # committed, but it cannot serve as the old exact clock for surviving words.
    at = 3200 + 1201
    if op == 'trim':
        film.stack.push(clip_edit_command(p, 'V1', 'trim', clip_id=key, start=at, end=film.main[1].timeline_out_ms))
        child = film.main[1]
    else:
        film.stack.push(playhead_edit_command(p, 'split', at))
        child = film.main[2]
        selection = ClipSelection(video_ids={child.id}, cue_ids={'3'})
        if op == 'move':
            film.stack.push(move_selection_command(p, selection, 20001-at))
        else:
            snap = capture(p, selection)
            film.stack.push(paste_command(p, snap, 20001))
        child = film.main[-1]
    base, origin = child.timeline_in_ms, child.source_in_ms
    assert origin == 5802
    p = reopen(film, p, op)
    film.stack.push(clip_speed_command(p, 'V1', child.id, 1))
    cue, = [c for c in p.cues if 'src:3' in c.evidence_refs and c.start_ms >= base]
    assert ticks(p, cue) == [(base + w['start_ms'] - origin, base + w['end_ms'] - origin)
                             for w in raw['src:3']['words']]
    assert p.asr_evidence == raw and audio(p) == bgm


def test_partial_cut_reindexes_surviving_words(film):
    p = film.project
    raw = build(film, 'VFR')
    bgm = audio(p)
    # Delete only silence between the two words. Both pieces own word #0.
    film.stack.push(ripple_ranges_command(p, [(4580, 4610)]))
    p = reopen(film, p, 'partial')
    film.stack.push(reset(p))
    pieces = [c for c in p.cues if 'src:3' in c.evidence_refs]
    assert [c.text for c in pieces] == ['甲', '乙']
    assert len({c.id for c in pieces}) == 2
    for i, (c, w) in enumerate(zip(pieces, raw['src:3']['words'])):
        pair = (w['start_ms'] - 60*i, w['end_ms'] - 60*i)
        assert ticks(p, c) == [pair]
        assert (c.start_ms, c.end_ms) == pair
    assert p.asr_evidence == raw and audio(p) == bgm


def test_manual_endpoint_and_unknown_fields(film):
    p = film.project
    raw = build(film, 'VFR')
    bank = p.studio_state['caption_timeline']['instances']
    bank['3']['future'] = {'nested': [4, None]}
    for name in ('words', 'word_base_words'):
        bank['3'][name][0]['end_ms'] = 4571
    p.studio_state['manual_caption_text'] = {'3': '甲乙'}
    p.cues[3].end_ms = 4777
    film.stack.push(playhead_edit_command(p, 'ripple_start', 4200))
    p = reopen(film, p, 'manual')
    film.stack.push(reset(p))
    c = next(c for c in p.cues if c.id == '3')
    assert ticks(p, c) == [(4606, 4742), (4866, 5121)]
    assert c.end_ms == 5154
    assert p.studio_state['caption_timeline']['instances']['3']['future'] == {'nested': [4, None]}
    assert p.studio_state['manual_caption_text']['3'] == c.text
    assert p.asr_evidence == raw


@pytest.mark.parametrize('case', ['legacy_lock', 'local_lock', 'animation', 'collision'])
def test_atomic_conflicts(film, case):
    p = film.project
    build(film, 'VFR')
    if case == 'legacy_lock':
        p.studio_state['locked_cue_ids'] = ['3']
    if case == 'local_lock':
        p.studio_state['locked_speakers'] = [p.cues[3].speaker_id]
    if case == 'animation':
        p.cues[3].transform = {'caption_keys': {'opacity': [[0, 0.], [100, 1.]]}}
    before = film.everything(), film.stack.index()
    with pytest.raises(ValueError):
        if case == 'legacy_lock':
            clip_speed_command(p, 'V1', film.main[1].id, 1)
        elif case == 'animation':
            reset(p)
        else:
            clip_timing_command(p, [('V1', film.main[1].id)], rate=4 if case == 'local_lock' else .5, ripple=False)
    assert (film.everything(), film.stack.index()) == before


def test_user_text_and_timing_transactions(film):
    from twobyteasr.timeline.studio_commands import BatchTimingCommand, SetCueFieldsCommand
    p = film.project
    raw = build(film, 'VFR')
    c = p.cues[3]
    film.stack.push(SetCueFieldsCommand(p, c.id, {'text': '手動校訂'}, '编辑字幕'))
    film.stack.push(BatchTimingCommand(p, {'3': (c.start_ms + 11, c.end_ms + 11)}))
    film.stack.push(playhead_edit_command(p, 'ripple_start', 4200))
    film.stack.undo()
    film.stack.redo()
    p = reopen(film, p, 'user')
    film.stack.push(reset(p))
    c = next(c for c in p.cues if c.id == '3')
    assert c.text == '手動校訂' and p.asr_evidence == raw
    assert (c.start_ms, c.end_ms) == (4628, 5143)


def test_caption_only_paste_and_move(film):
    from twobyteasr.timeline.caption_copy_command import capture_captions, PasteCaptionsCommand
    p = film.project
    raw = build(film, 'VFR')
    film.stack.push(move_selection_command(p, ClipSelection(cue_ids={'3'}), 10))
    payload = capture_captions(p, {'3'})
    film.stack.push(PasteCaptionsCommand(p, payload, 3700))
    p = reopen(film, p, 'words')
    film.stack.push(reset(p))
    copied, original = sorted([c for c in p.cues if 'src:3' in c.evidence_refs], key=lambda c: c.start_ms)
    assert ticks(p, copied) == [(5000, 5121), (5260, 5515)]
    assert ticks(p, original) == [(6626, 6747), (6886, 7141)]
    assert p.asr_evidence == raw


@pytest.mark.parametrize('case', ['Q', 'range', 'audio', 'grade', 'local_caption'])
def test_reject_unsafe_changes_before_push(film, case):
    p = film.project
    build(film, 'VFR')
    if case == 'Q':
        p.studio_state['locked_cue_ids'] = ['3']
    if case == 'range':
        p.studio_state['locked_speakers'] = [p.cues[3].speaker_id]
    if case == 'audio':
        p.studio_state['audio_keyframes'] = {p.audio_tracks[0].id: {
            'manual': [[3300, -1., 'linear'], [3301, -4., 'linear']]}}
    if case == 'grade':
        film.main[1].effects['colorGradeV1'] = {'keyframes': {'exposure': [[100, 0.], [101, 1.]]}}
    if case == 'local_caption':
        p.cues[4].start_ms, p.cues[4].end_ms = 5260, 5420
        film.stack.push(clip_edit_command(p, 'V1', 'move', clip_id=film.main[2].id, start=10000))
    before = film.everything(), film.stack.index()
    with pytest.raises(ValueError):
        if case == 'Q':
            playhead_edit_command(p, 'ripple_start', 4200)
        elif case == 'range':
            ripple_ranges_command(p, [(4000, 4400)])
        elif case == 'local_caption':
            clip_timing_command(p, [('V1', film.main[1].id)], rate=1, ripple=False)
        else:
            clip_timing_command(p, [('V1', film.main[1].id)], rate=8)
    assert (film.everything(), film.stack.index()) == before


def test_source_effects_stay_and_project_keys_move_once(film):
    p = film.project
    raw = build(film, 'VFR')
    clip = film.main[1]
    marks = {'video_keyframes': {'rotation': [[4500, 1.], [6000, 2.]]},
             'object_masks': [{'start_ms': 4500, 'end_ms': 6000, 'future': 7}]}
    clip.effects.update(deepcopy(marks))
    clip.effects['colorGradeV1'] = {'keyframes': {'exposure': [[100, 0.], [800, 1.]]}}
    sound, music = p.audio_tracks[0].id, p.audio_tracks[-1].id
    keys = [[3300, -1., 'linear'], [4000, -4., 'linear']]
    p.studio_state['audio_keyframes'] = {k: {'manual': deepcopy(keys)} for k in (sound, music)}
    film.stack.push(clip_timing_command(p, [('V1', clip.id)], rate=4))
    fx = film.main[1].effects
    assert {k: fx[k] for k in marks} == marks
    assert fx['colorGradeV1']['keyframes']['exposure'] == [[50, 0.], [400, 1.]]
    curves = p.studio_state['audio_keyframes']
    assert curves[music]['manual'] == keys
    assert [row for row in curves[sound]['manual'] if 3200 < row[0] < 4200] == [
        [3250, -1., 'linear'], [3600, -4., 'linear']]
    assert p.asr_evidence == raw


def test_half_tick_cannot_cross_deleted_interval(film):
    p = film.project
    raw = build(film, '24000/1001')
    # End of 甲 is 4578.5, displayed as 4578. The cut intersects its last half tick.
    film.stack.push(ripple_ranges_command(p, [(4578, 4600)]))
    film.stack.push(reset(p))
    c, = [c for c in p.cues if 'src:3' in c.evidence_refs]
    assert c.text == '乙' and ticks(p, c) == [(6838, 7046)]
    assert p.asr_evidence == raw


def test_deleted_or_reused_source_needs_an_occurrence(film):
    from twobyteasr.timeline.retime_clock import locate_source
    p = film.project
    build(film, 'VFR')
    film.stack.push(playhead_edit_command(p, 'ripple_start', 4200))
    selected = ClipSelection(video_ids={film.main[1].id}, cue_ids={'3'})
    film.stack.push(paste_command(p, capture(p, selected), 20000))
    asset = film.main[1].asset_id
    for position in (4000, 5999, 6000, 6757, 12000):
        with pytest.raises(ValueError):
            locate_source(p, film.main, asset, position)
    assert locate_source(p, film.main, asset, 6757, film.main[1].id) == Fraction(7157, 2)
    assert locate_source(p, film.main, asset, 6757, film.main[-1].id) == Fraction(40757, 2)
    assert locate_source(p, film.main, asset, 8000) == 4200


def test_exact_six_hour_tail_after_two_cuts_and_reopen(film):
    p = film.project
    raw = build(film, 'VFR')
    bgm = audio(p)
    start = 6 * 3600_000 - 4000
    data = capture(p, ClipSelection(video_ids={film.main[1].id}, cue_ids={'3'}))
    film.stack.push(paste_command(p, data, start))
    film.stack.push(playhead_edit_command(p, 'ripple_start', start + 1000))
    film.stack.push(ripple_ranges_command(p, [(start + 380, start + 420)]))
    p = reopen(film, p, 'tail')
    film.stack.push(clip_timing_command(p, [('V1', v.id) for v in p.video_tracks[0].clips
                                             if v.timeline_in_ms >= start], rate=1))
    left, right = [c for c in p.cues if c.start_ms > start]
    assert (left.text, right.text) == ('甲', '乙')
    assert left.evidence_refs == right.evidence_refs == ['src:3']
    assert ticks(p, left) == [(start + 606, start + 727)]
    assert ticks(p, right) == [(start + 786, start + 1041)]
    assert p.asr_evidence == raw and audio(p) == bgm


def test_independent_envelope_stays_on_its_lane(film):
    key = film.put('音乐.mp3', 0, 4000, 'voice')
    p = film.project
    lane = next(t for t in p.audio_tracks if t.name == 'voice')
    p.studio_state['audio_keyframes'] = {lane.id: {'manual': [[100, 0., 'linear'], [350, -6., 'linear']]}}
    before = film.everything()
    with pytest.raises(ValueError, match='包络'):
        clip_timing_command(p, [(lane.id, key)], rate=2)
    assert film.everything() == before


def test_term_and_unknown_word_annotation_follow_media_snapshot(film):
    from tests.test_clip_timing import _off_grid
    p = film.project
    _off_grid(p)
    row = p.studio_state['caption_timeline']['instances']['2']
    row['words'][0]['future'] = {'tag': [7, None]}
    film.stack.push(clip_timing_command(p, [('V1', film.main[1].id)], rate=8))
    data = capture(p, ClipSelection(video_ids={film.main[1].id}, cue_ids={'2'}))
    film.stack.push(paste_command(p, data, 16000))
    p = reopen(film, p, 'term')
    film.stack.push(clip_timing_command(p, [('V1', p.video_tracks[0].clips[-1].id)], rate=1))
    cue = p.cues[-1]
    row = p.studio_state['caption_timeline']['instances'][cue.id]
    assert row['words'][0]['future'] == {'tag': [7, None]}
    term = p.studio_state['term_word_overrides'][cue.id]['words'][0]
    assert (term['start_ms'], term['end_ms']) == (16003, 16163)
