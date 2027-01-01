"""Replay with TWOBYTEASR_CHAOS_SEED=20270101 and scripts/isolated_pytest.py.

Independent clocks, known character spans and a blocked real save. Each
generator owns a separate stream so adding cases to one never moves another.
"""
import os
import threading
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction
from random import Random

import pytest

from twobyteasr.exports import cut_frames as cuts
from twobyteasr.projects import studio_project as storage
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import text_rules as text
from twobyteasr.subtitle_rules.studio_qc import normalize_format_spaces
from twobyteasr.timeline import hand_typed, studio_caption_timeline as captions
from twobyteasr.timeline.generated_cut_captions import carry_captions_through_cut
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment

SEED = int(os.environ.get('TWOBYTEASR_CHAOS_SEED', '20270101'))
RATES = tuple(Fraction(n, 1001) for n in (24000, 30000, 48000, 60000, 120000)) + tuple(
    Fraction(n) for n in (24, 25, 30, 48, 50, 60, 120))


@pytest.mark.parametrize('fps', RATES, ids=str)
def test_frames_cuts_and_caption_edges_agree(fps):
    rng = Random(f'{SEED}:frames:{fps}')
    for i in range(1000):
        # A nonzero export origin and a nearby cut, both stored in whole ms.
        first = rng.randrange(1, 1_000_000)
        edge = first + rng.randrange(2, 100_000)
        origin = Fraction(round(first * 1000 / fps), 1000)
        cut = round(edge * 1000 / fps) + rng.choice((-1, 0, 1))
        end = round((edge + 5) * 1000 / fps)
        index = cuts.frame_index(cut, origin, fps)
        case = SEED, fps, i, first, cut
        # The cut selects the earliest frame no more than 0.5 ms early.
        # Check the two sides in integer half-ms units without calling ceil.
        tick = 2000 * fps.denominator
        assert (first + index - 1) * tick < (2 * cut - 1) * fps.numerator <= (first + index) * tick, case
        assert cuts.frame_count(Fraction(cut, 1000), fps) == first + index, case
        clip = dict(timeline_in_ms=cut, timeline_out_ms=end)
        count = edge + 10 - first
        expected = index, edge + 5 - first
        assert cuts.clip_frames(clip, origin, fps, count) == expected, case
        assert cuts.row_frames(cut - origin * 1000, end - origin * 1000, origin, fps, count) == expected, case
        # No black frame for an actual gap shorter than a frame. A longer gap stays.
        cursor = index - 1
        gap = Fraction(cut, 1000) - (first + cursor) / fps
        actual = cuts.clip_frames(clip, first / fps, fps, count, cursor)[0]
        assert actual == (cursor if 0 < gap < 1 / fps else index), case
        if i % 10 == 0:
            # A source on another grid must show the same picture on the
            # offset-based route and on the CPU's per-frame clock.
            source_fps = rng.choice(RATES)
            source_frame = rng.randrange(1, 1_000_000)
            source_time = source_frame / source_fps
            clip['source_in_ms'] = round(source_time * 1000)
            asset = dict(canonical_source='clip.mp4', video_metadata=dict(fps=float(source_fps)))
            stored = Fraction(cut, 1000)
            near = edge / fps if abs(stored - edge / fps) <= Fraction(1, 2000) else stored
            shift, guard = cuts.source_offset(clip, asset, first / fps, index, fps)
            assert shift == source_time - near, case
            clock = cuts.PictureClock(clip, clip, asset, first / fps, fps)
            for n in (index, index + 1):
                assert clock.stamp(n) == (first + n) / fps + shift + guard, case


@pytest.mark.parametrize('emoji', ['🙂\u200d↔️', '\ud83d\udc69\u200d\ud83d\udcbb'])
def test_emoji_joiners_survive_layout_cleanup(emoji):
    for normalize in (text.normalize_format_whitespace, normalize_format_spaces):
        assert normalize(emoji) == emoji
        assert normalize('甲\u200d乙\udc00\u200d😀\u200d\ud800') == '甲乙\udc00😀\ud800'


def test_ideographic_zero_is_a_digit_in_both_offsets_and_numbers():
    assert text.content_exact('二〇七七号站') == '二〇七七号站'
    assert text.numeral_token_keys('二〇七七号站') == {'2077'}
    assert text.content_only('二〇七七') != text.content_only('二七七')


def _visible(chars):
    return ''.join(c for c in chars if not c.isspace() and c not in '\u200b\u200c\u200d\u2060\ufeff')


def test_unicode_layout_offsets_and_protected_names():
    rng = Random(f'{SEED}:text')
    words = ('普通话', '臺灣', 'うどん', 'ラーメン', '한글', 'ㄱ', 'İÉ', 'Х', 'Ｍｉｘ１２', '操', '我靠', 'OK啊', '007')
    names = ('二〇七七号站', '三百六十行', '星际二零四九', '第十二战队')
    symbols = ('👩🏽\u200d💻', '🙂\u200d↔️', '\ud83d\ude00', '\ud800', '\udfff', '\0', '。', '，', '…')
    spaces = ('', ' ', '\t', '\u3000', '\xa0', '\r\n', '\n', '\ufeff', '\u200b', '\u2060', '\u200c', '\u200d')
    for i in range(10000):
        atoms = rng.choices(words + symbols + spaces, k=rng.randint(4, 40))
        name = rng.choice(names)
        raw = ''.join(atoms) + '「' + name + '」'
        expected = ''.join(a for a in atoms if a in words) + name
        case = SEED, i, ascii(raw)
        clean = text.normalize_format_whitespace(raw)
        assert normalize_format_spaces(raw) == clean, case
        assert text.normalize_format_whitespace(clean) == clean, case
        assert text.content_exact(raw) == text.content_exact(clean) == expected, case
        assert text.content_only(raw) == expected.lower(), case
        assert text.display_length(clean) == len(expected), case
        assert name in text.normalize_chinese_numbers(clean, protected_terms=(name,)), case
        # Compare the actual stream including punctuation, NUL, emoji and
        # surrogate code units that a content-only check would discard.
        assert _visible(clean) == _visible(raw), case
        for emoji in symbols[:2]:
            assert clean.count(emoji) >= atoms.count(emoji), case


PATH = 'chaos-recording.mp4'


def _sequence(source_duration, spans):
    segments = []
    cursor = 0
    for i, (start, end, duration) in enumerate(spans):
        segments.append(VideoSegment(f'v{i}', PATH, start, end, cursor, cursor + duration))
        cursor += duration
    return EditSequence(source_path=PATH, source_duration_ms=source_duration, segments=segments)


def _project(cues, duration):
    project = SubtitleProject(StudioMedia(PATH, duration_ms=duration), cues=cues,
                              speakers=[StudioSpeaker('read', '主持'), StudioSpeaker('fixed', '嘉宾')])
    project.asr_evidence = {'e': dict(text=''.join(c.text for c in cues), start_ms=0, end_ms=duration)}
    project.validate()
    project.render_settings['_cue_domain'] = 'timeline'
    instances = {}
    for cue in cues:
        step = (cue.end_ms - cue.start_ms) // len(cue.text)
        words = [dict(text=char, char_start=i, char_end=i + 1, start_ms=cue.start_ms + i * step,
                      end_ms=cue.start_ms + (i + 1) * step, evidence_ref='e') for i, char in enumerate(cue.text)]
        instances[cue.id] = dict(text=cue.text, words=words, word_alignment='exact_token_text')
        hand_typed.mark(project.studio_state, cue, True)
    project.studio_state[captions.KEY] = dict(version=1, instances=instances)
    return project


def test_last_measured_word_is_still_inside_the_slow_clip():
    # 147 * (40 / 147) gave 40.00000000000001. The only word was dropped.
    for scale in (1, 10, 100):
        src, span = 40 * scale, 147 * scale
        project = _project([StudioCue('line', 0, span, '声', 'read')], span)
        before, after = (_sequence(src, [(0, src, length)]) for length in (span, src))
        _, dropped = captions.remap_captions_to_sequence(project, before, after)
        assert dropped == []
        cue, = project.cues
        assert (cue.start_ms, cue.end_ms, cue.text) == (0, src, '声')
        assert project.studio_state[captions.KEY]['instances']['line']['words'][0]['end_ms'] == src


@pytest.mark.parametrize('remap', [captions.remap_captions_to_sequence, carry_captions_through_cut])
@pytest.mark.parametrize('measured', [True, False])
def test_frozen_frame_has_local_time_but_no_unique_source_inverse(remap, measured):
    project = _project([StudioCue('line', 0, 500, '声', 'read')], 500)
    if not measured:
        project.studio_state[captions.KEY]['instances'].clear()
        project.asr_evidence.clear()
    still = _sequence(500, [(42, 42, 500)])
    still.validate()
    old = deepcopy(project)
    assert not remap(project, still, still)[1]
    assert project.cues == old.cues
    assert project.studio_state[captions.KEY] == old.studio_state[captions.KEY]
    shifted = _sequence(500, [(0, 200, 200), (42, 42, 500)])
    assert not remap(project, still, shifted)[1]
    cue, = project.cues
    assert (cue.start_ms, cue.end_ms, cue.text) == (200, 700, '声')
    if measured:
        word, = project.studio_state[captions.KEY]['instances']['line']['words']
        assert (word['start_ms'], word['end_ms']) == (200, 700)
    assert not remap(project, shifted, still)[1]
    assert project.cues == old.cues
    assert project.studio_state[hand_typed.KEY] == {'line': '声'}

    for spans in ([(0, 500, 500)], [(0, 100, 100), (42, 42, 500), (42, 42, 500)]):
        new = _sequence(500, spans)
        saved = deepcopy(project)
        with pytest.raises(captions.CaptionPathMismatch, match='定格'):
            remap(project, still, new)
        assert project == saved
        assert not remap(project, still, new, locked=('read',))[1]
        assert project.cues == saved.cues


def test_a_hold_outside_the_caption_never_blocks_a_cut():
    project = _project([StudioCue('line', 500, 900, '声音', 'read')], 1000)
    before = _sequence(1000, [(42, 42, 500), (0, 500, 500)])
    after = _sequence(1000, [(0, 500, 500)])
    assert not carry_captions_through_cut(project, before, after)[1]
    cue, = project.cues
    assert (cue.start_ms, cue.end_ms, cue.text) == (0, 400, '声音')


def _stashed_hold(project, key):
    cue = StudioCue(key, 0, 500, '声', 'read')
    entry = dict(cue=asdict(cue), parts=[key], receipt=None,
                 anchor=dict(source_path=PATH, source_start_ms=0, source_end_ms=500),
                 shown={key: dict(chars=[0, 1], source=[42, 42], at=[0, 500])})
    captions.stash_generated_edit_captions(project, [entry])


def test_live_frozen_piece_and_its_stash_move_together():
    project = _project([StudioCue('line', 0, 500, '声', 'read')], 500)
    _stashed_hold(project, 'line')
    still = _sequence(500, [(42, 42, 500)])
    shifted = _sequence(500, [(0, 200, 200), (42, 42, 500)])
    for before, after, start in ((still, shifted, 200), (shifted, still, 0)):
        carry_captions_through_cut(project, before, after)
        cue, = project.cues
        assert (cue.start_ms, cue.end_ms) == (start, start + 500)
        entry, = project.studio_state[captions.STASH_KEY]['entries']
        assert entry['shown']['line']['at'] == [start, start + 500]
        assert entry['shown']['line']['source'] == [42, 42]


@pytest.mark.parametrize('remap', [captions.remap_captions_to_sequence, carry_captions_through_cut])
def test_two_held_clips_cannot_claim_the_same_destination(remap):
    project = _project([StudioCue('first', 0, 500, '甲', 'read'),
                        StudioCue('second', 500, 1000, '乙', 'read')], 1000)
    before = _sequence(1000, [(42, 42, 500), (42, 42, 500)])
    after = _sequence(1000, [(42, 42, 500)])
    after.segment_lineage = {'v0': ['v1']}
    saved = deepcopy(project)
    with pytest.raises(captions.CaptionPathMismatch, match='定格'):
        remap(project, before, after)
    assert project == saved


def test_a_razor_seam_cannot_disguise_an_unchanged_hold():
    project = _project([StudioCue('line', 150, 250, '声音', 'read')], 700)
    before = _sequence(700, [(0, 100, 100), (100, 200, 100), (42, 42, 500)])
    saved = deepcopy(project)
    carry_captions_through_cut(project, before, before)
    assert project.cues == saved.cues


def test_stashed_hold_without_a_live_piece_is_refused_before_taking_the_stash():
    project = _project([], 500)
    _stashed_hold(project, 'gone')
    still = _sequence(500, [(42, 42, 500)])
    saved = deepcopy(project)
    with pytest.raises(captions.CaptionPathMismatch, match='定格'):
        carry_captions_through_cut(project, still, still)
    assert project == saved


@pytest.mark.parametrize('remap', [captions.remap_captions_to_sequence, carry_captions_through_cut])
def test_hold_preflight_preserves_one_shot_locks_and_refuses_legacy_clock(remap):
    project = _project([StudioCue('line', 500, 900, '声音', 'read')], 1000)
    before = _sequence(1000, [(42, 42, 500), (0, 500, 500)])
    after = _sequence(1000, [(0, 500, 500)])
    saved = deepcopy(project)
    assert remap(project, before, after, locked=iter(['read']))[0] == {'read'}
    assert project.cues == saved.cues
    project.render_settings.pop('_cue_domain')
    legacy = deepcopy(project)
    with pytest.raises(captions.CaptionPathMismatch, match='定格'):
        remap(project, before, after)
    assert project == legacy


def test_ambiguous_still_is_rejected_before_moving_other_captions_or_taking_the_stash():
    project = _project([StudioCue('other', 50, 350, '早', 'read'),
                        StudioCue('held', 500, 900, '晚', 'read')], 1000)
    before = _sequence(1000, [(0, 500, 500), (42, 42, 500)])
    after = _sequence(1000, [(0, 1000, 1000)])
    project.studio_state[captions.STASH_KEY] = dict(version=1, entries=[], scripts=['a', 'b'])
    saved = deepcopy(project)
    with pytest.raises(captions.CaptionPathMismatch, match='定格'):
        carry_captions_through_cut(project, before, after, whole_recording=True)
    assert project == saved


def test_exact_clock_at_speed_changes_and_seams():
    rng = Random(f'{SEED}:speed')
    for i in range(10000):
        src, duration = rng.randint(40, 800), rng.randint(100, 900)
        start = rng.choice((0, rng.randrange(100000)))
        offset = rng.choice((0, rng.randrange(100000)))
        clip = VideoSegment('v', PATH, start, start + src, offset, offset + duration)
        seam = offset + duration
        next_clip = VideoSegment('next', PATH, 3, 103, seam, seam + 100)
        seq = EditSequence(segments=[clip, next_clip])
        local = rng.choice((duration // 2, duration, rng.randrange(duration)))
        moment = offset + local
        case = SEED, i, clip, local
        owner, source = captions._to_source(seq, moment, end=local == duration)
        assert owner is clip, case
        assert source == start + Fraction(local * src, duration), case
        assert captions._source_clock(clip)(moment) == round(source), case
        assert captions._to_time(clip, source) == moment, case
        assert captions._to_time(clip, start + src // 2) == round(offset + Fraction((src // 2) * duration, src)), case
        assert captions._to_source(seq, seam) == (next_clip, 3), case
        assert captions._to_source(seq, seam, end=True) == (clip, start + src), case


def _cut_and_expected(rng, original, step):
    # Disjoint source slots, shuffled into playback order. Start and end
    # inside neighbouring words so only the selected whole words can survive.
    spans = []
    expected = {'c0': original['c0']}
    cursor = 0
    for j in rng.sample(range(1, 9), rng.randint(2, 7)):
        left = rng.randrange(3)
        right = rng.randrange(left + 1, 5)
        a, _, line, speaker = original[f'c{j}']
        start = a + left * step - rng.randrange(step)
        end = a + right * step + rng.randrange(step)
        spans.append((start, end, end - start))
        expected[f'c{j}'] = (cursor + a + left * step - start, cursor + a + right * step - start,
                              line[left:right], speaker)
        cursor += end - start
    return spans, expected


def test_recut_twice_then_return_all_words_on_their_own_clock():
    rng = Random(f'{SEED}:recut')
    for i in range(200):
        step = rng.randrange(100, 300)
        width = 6 * step
        duration = 9 * width
        cues = [StudioCue(f'c{j}', j * width + step, j * width + 5 * step, f'字第{j}号',
                          'read' if j else 'fixed') for j in range(9)]
        project = _project(cues, duration)
        original = {c.id: (c.start_ms, c.end_ms, c.text, c.speaker_id) for c in project.cues}
        full = before = _sequence(duration, [(0, duration, duration)])
        for turn in range(3):
            restore = turn == 2
            spans, expected = ([], original) if restore else _cut_and_expected(rng, original, step)
            after = full if restore else _sequence(duration, spans)
            case = SEED, i, turn, spans
            skipped, _, _ = carry_captions_through_cut(project, before, after, locked=('fixed',),
                                                       whole_recording=restore)
            assert skipped == {'fixed'}, case
            assert len(project.cues) == len(expected), case
            assert {c.id: (c.start_ms, c.end_ms, c.text, c.speaker_id) for c in project.cues} == expected, case
            for c in project.cues:
                assert project.studio_state[hand_typed.KEY][c.id] == c.text, case
                words = project.studio_state[captions.KEY]['instances'][c.id]['words']
                assert [(w['text'], w['start_ms'], w['end_ms']) for w in words] == [
                    (char, c.start_ms + n * step, c.start_ms + (n + 1) * step) for n, char in enumerate(c.text)], case
            before = after


def test_blocked_formal_saves_land_as_requested_not_as_current(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from tests.test_studio_manual_save import _Page, drain
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    app = QApplication.instance() or QApplication([])
    rng = Random(f'{SEED}:save')
    write = storage._atomic_json_blob_write
    for i in range(12):
        entered, release = threading.Event(), threading.Event()

        def held(path, content):
            entered.set()
            if not release.wait(5):
                raise TimeoutError('save barrier not released')
            return write(path, content)

        project = SubtitleProject(StudioMedia('', duration_ms=1000), cues=[StudioCue('a', 0, 800, '原稿')])
        target = storage.save_project(project, tmp_path / f'{i}.2byteproj')
        page = _Page(project, target)

        def edit(value):
            page.undo_stack.push(SetCueFieldsCommand(project, 'a', {'text': value}, '编辑'))

        with monkeypatch.context() as patch:
            patch.setattr(storage, '_atomic_json_blob_write', held)
            try:
                edit('首稿')
                page.save()
                assert entered.wait(3)
                for n in range(rng.randrange(2, 9)):
                    edit(f'修订 {n} 🐰')
                    page.save()
                    if rng.randrange(2):
                        page.undo_stack.undo()
                        page.save()
                requested = project.cues[0].text
                if i % 2:
                    edit('只在内存')
                assert storage.load_project(target).cues[0].text == '原稿'
            finally:
                release.set()
                drain(page)
        try:
            assert not page.errors, (SEED, i, page.errors)
            assert storage.load_project(target).cues[0].text == requested, (SEED, i)
            assert project.cues[0].text == ('只在内存' if i % 2 else requested), (SEED, i)
            assert page.undo_stack.isClean() == (i % 2 == 0), (SEED, i)
        finally:
            page.deleteLater()
            app.processEvents()
