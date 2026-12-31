"""Captions stand where their words were said (user report of 2026-12-31: captions over silence, seconds early).

Invented speech with known times and long silences, given to the program the way MAI-Transcribe answers. No model,
audio, account or network.
"""
import random

import pytest

import subtitle_core as core  # first: the application's modules import each other
import moss_firered_pipeline as pipeline
from tests.test_managed_recognition_project_20261207 import app, opened, recognised  # noqa: F401
from twobyteasr.glossary.terminology import remap_words
from twobyteasr.recognition.asr import _api_transcription_rows
from twobyteasr.recognition.edited_text_alignment import realign_edited_segments
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import WordUnit
from twobyteasr.subtitle_rules.grouping_quality import cues_from_quality
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.number_fidelity import format_segment
from twobyteasr.subtitle_rules.text_rules import content_exact

NUMBERED = ('蝎子可以四个', '我真搞不懂', '这凭什么能坐四个人', '我叠起来吗', '今天先打到这里', '不可以不可以',
            '那边还有三个人在等', '你们先上去吧', '等一下我看看', '这个二十块钱')
PLAIN = tuple(text for text in NUMBERED if not set(text) & set('一二三四十'))


def film(phrases, damage, seed=7, lines=40):
    """``[(MAI-like sentence, [(phrase, start, end), ...]), ...]``; silences of up to four seconds between phrases."""
    rng, now, result = random.Random(seed), 1., []
    for _ in range(lines):
        words, truth, start = [], [], now
        for phrase in rng.sample(phrases, 4):
            begun = now
            for char in phrase:
                length = rng.uniform(.12, .22)
                words.append(dict(text=char, start=now, end=now + length))
                now += length
            truth.append((phrase, begun, now))
            now += rng.choice((.2, .8, 2.5, 4.))
        if damage == 'missing':
            for place in sorted(rng.sample(range(len(words)), len(words) // 8), reverse=True):
                del words[place]
        elif damage == 'no length':
            for place in rng.sample(range(len(words)), len(words) // 6):
                words[place]['end'] = words[place]['start']
        elif damage == 'late':
            for place in rng.sample(range(len(words) - 1), len(words) // 6):
                late = min(words[place]['start'] + .3, words[place + 1]['start'])
                words[place].update(start=late, end=max(late, words[place]['end']))
        result.append((dict(start=start, end=truth[-1][2], text='，'.join(p for p, _, _ in truth) + '。', words=words), truth))
        now += 1
    return result


def segments_of(lines, *, through_adapter=False):
    if through_adapter:         # the answer of the service, as the program reads it
        rows = _api_transcription_rows(dict(segments=[dict(start=line['start'], end=line['end'], text=line['text']) for line, _ in lines],
                                            words=[word for line, _ in lines for word in line['words']]),
                                       dict(start=0., end=lines[-1][0]['end'] + 5))
    else:
        rows = [dict(start=line['start'], end=line['end'], text=line['text'], confidence=.8, speaker='S00', source='api',
                     tokens=[dict(word, confidence=.8) for word in line['words']]) for line, _ in lines]
    return pipeline.build_alternate_primary_segments(rows, [], core, 'api')


def shown(segment):
    """The captions of one line, cut at its commas; the words of the line must all be in them."""
    cuts, cursor = [], 0
    for part in segment.text.rstrip('。').split('，'):
        cursor += len(content_exact(part))
        cuts.append(cursor)
    cues, _, _ = cues_from_quality([segment], cuts, repair=False)
    assert content_exact(''.join(cue.text for cue in cues)) == content_exact(segment.text)
    return cues


def scope():
    return activate_runtime_context(RuntimeContext(task_language='zh'), legacy=core)


@pytest.mark.parametrize('damage', ('', 'missing', 'no length', 'late'))
@pytest.mark.parametrize('phrases', (PLAIN, NUMBERED), ids=('plain', 'numbers'))
def test_every_caption_stands_on_its_own_words(phrases, damage):
    with language_scope('zh'), scope():
        lines = film(phrases, damage)
        for segment, (_, truth) in zip(segments_of(lines), lines, strict=True):
            if phrases is NUMBERED:
                format_segment(segment, protected_terms=())
            for cue, (phrase, start, end) in zip(shown(segment), truth, strict=True):
                # A word that came late or not at all moves an edge by about a word, never over a silence.
                assert abs(cue.start - start) < .35 and abs(cue.end - end) < .35, (phrase, cue.start, cue.end, start, end)


@pytest.mark.parametrize('damage', ('', 'missing'))
def test_the_same_through_the_reader_of_the_service_answer(damage):
    with language_scope('zh'), scope():
        lines = film(NUMBERED, damage)
        for segment, (_, truth) in zip(segments_of(lines, through_adapter=True), lines, strict=True):
            format_segment(segment, protected_terms=())
            for cue, (phrase, start, end) in zip(shown(segment), truth, strict=True):
                assert abs(cue.start - start) < .35 and abs(cue.end - end) < .35, (phrase, cue.start, cue.end, start, end)


def test_the_line_of_the_report():
    """The user's line: written with digits it was cut at 3553.72, 3555.86, 3559.07 and 3564.06, an even spread."""
    truth = (('不可以不可以', 3551.58, 3552.90), ('蝎子可以四个', 3555.63, 3556.64), ('这凭什么能坐四个人', 3557.48, 3559.20),
             ('我真搞不懂这凭什么能坐四个人', 3559.40, 3563.04), ('我叠起来吗', 3564.30, 3565.84))
    words = [dict(text=char, start=a + (b - a) * i / len(phrase), end=a + (b - a) * (i + 1) / len(phrase), confidence=.8)
             for phrase, a, b in truth for i, char in enumerate(phrase)]
    text = '不可以，不可以。蝎子可以四个，这凭什么能坐四个人？我真搞不懂，这凭什么能坐四个人？我叠起来吗？'
    with language_scope('zh'), scope():
        segment, = pipeline.build_alternate_primary_segments(
            [dict(start=3551.58, end=3565.84, text=text, confidence=.8, tokens=words, speaker='S00', source='api')], [], core, 'api')
        format_segment(segment, protected_terms=())
        assert '4个人' in segment.text
        cues, _, _ = cues_from_quality([segment], [6, 12, 21, 35, 40], repair=False)
    assert [(round(cue.start, 2), round(cue.end, 2)) for cue in cues] == [(a, b) for _, a, b in truth]


def _said(text, *spans):
    chars = [char for char in text if content_exact(char)]
    times = [(a + (b - a) * i / n, a + (b - a) * (i + 1) / n) for a, b, n in spans for i in range(n)]
    assert len(chars) == len(times)
    return [WordUnit(a, b, char, .8) for char, (a, b) in zip(chars, times)]


@pytest.mark.parametrize('before,after', [
    ('洛克王国，开服了。', '洛克王国，开服啦。'),                # AI proofreading
    ('洛客王国，开服了。', '洛克王国，开服了。'),                # a name of the glossary
    ('洛克王国，开服了。', '洛克王国 开服了！'),                 # punctuation only
    ('洛克王国，开开服了。', '洛克王国，开服了。'),              # a stammer taken out
])
def test_an_edited_line_with_punctuation_keeps_its_silence(before, after):
    said = len(content_exact(before)) - 4
    mapped = remap_words(before, after, _said(before, (1., 2., 4), (6., 7., said)), 1., 7.)
    assert content_exact(''.join(word.text for word in mapped)) == content_exact(after)
    assert [word for word in mapped if word.start < 5.9 and word.end > 2.1] == []


def test_words_that_say_something_else_are_not_used():
    from twobyteasr.glossary.terminology import word_text_spans
    assert word_text_spans('今天开服了。', _said('明天开服了', (1., 2., 5))) is None
    assert word_text_spans('今天开服了。', _said('今天开服', (1., 2., 4))) is None


@pytest.mark.parametrize('enabled', (False, True))
def test_a_changed_number_keeps_its_times_without_an_aligner(tmp_path, monkeypatch, enabled):
    from twobyteasr.recognition import asr
    asked = []
    monkeypatch.setattr(asr, 'run_qwen_aligner_worker', lambda audio, jobs: asked.append(len(jobs)) or {})
    with language_scope('zh'), scope(), core.capture_review_items():
        lines = film(NUMBERED, '', lines=6)
        segments = segments_of(lines)
        for segment in segments:
            format_segment(segment, protected_terms=())
        times = [[(word.start, word.end) for word in segment.words] for segment in segments]
        realign_edited_segments(segments, None, core, enabled=enabled, language='zh', evidence_dir=tmp_path,
                                aligner_loaded=enabled)
        assert bool(asked) == enabled           # it is asked, and gives nothing
        assert [[(word.start, word.end) for word in segment.words] for segment in segments] == times


def test_hundreds_of_cuts_leave_every_caption_on_its_words(app, tmp_path):  # noqa: F811
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.studio_autocut import rough_cut_apply_command

    source = recognised(3, 900)
    said = {cue.id: source.asr_evidence[cue.evidence_refs[0]]['words'] for cue in source.cues}
    ends = {cue.id: cue.end_ms for cue in source.cues}
    rng, cuts, at = random.Random(5), [], 3000
    while len(cuts) < 400:
        start = at + rng.randint(300, 2500)
        at = start + rng.randint(200, 2600)
        cuts.append((start, at))

    def kept(moment):
        return moment - sum(max(0, min(moment, end) - start) for start, end in cuts)

    project = opened(save_project(source, tmp_path / 'cuts.2byteproj'))
    stack = QUndoStack()
    stack.push(rough_cut_apply_command(project, cuts))
    names = ('今天', '我们', '来看', '这个', '游戏', '真的')
    seen = set()
    for cue in project.cues:
        origin = cue.id.split('-part')[0]
        seen.add(origin)
        words = said[origin]
        first = ''.join(names).index(cue.text) // 2
        last = first + len(cue.text) // 2 - 1
        assert cue.start_ms == kept(words[first]['start_ms']), cue.id
        spoken, room = kept(words[last]['end_ms']), kept(ends[origin])
        assert spoken <= cue.end_ms <= max(spoken, room) or cue.end_ms <= room, cue.id
    # No caption went missing whose words are still in the film.
    assert {key for key, words in said.items() if any(kept(w['end_ms']) - kept(w['start_ms']) > 200 for w in words)} <= seen
