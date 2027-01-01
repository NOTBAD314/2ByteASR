"""Counting aloud (五十三, 五十四) must not cost the line breaking of the whole recording.

The rows were prepared while they still said 五十三 and 五十四. They became 53 and 54 after that, line
breaking put its space between them, and the last check compared 「53 54」 with 「5354」: all the lines of the
recording were thrown away and the long recognized sentences were delivered (2027-01-01, Qwen Audio 4).
Invented lines only: a fixed answer stands in for the AI, no model, audio, account or network.
"""
import copy
import json
import wave
from uuid import uuid4

import pytest

import subtitle_core as core
from tests.test_moss_recovery_pipeline import run_fixture
from twobyteasr.recognition import last_good_result as kept
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules.language_rules import language_scope

LONG = '今天我们先去那边看一看，然后再回来把剩下的东西都整理好，最后一起拍一张照片。'
SPOKEN = [(1., 4., '大家好欢迎来到这里'), (10., 10.9, '五十三'), (11.5, 12.4, '五十四'), (20., 28., LONG)]


def _run(tmp_path, monkeypatch):
    """The production path through to the saved project; the AI puts both numbers in one caption."""
    from twobyteasr.providers import llm_config
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.subtitle_rules import grouping
    monkeypatch.setattr('tests.test_moss_recovery_pipeline.raw_rows', lambda **_kw: [
        dict(start=a, end=b, text=text, speaker='S01') for a, b, text in SPOKEN])
    asked = []

    def post(*args, **kwargs):
        body = json.loads((args[0] if args else kwargs['messages'])[-1]['content'])
        asked.append(body['text'])
        # As DeepSeek answered: the two numbers on one line, the long sentence on several.
        return json.dumps({'lines': ['大家好欢迎来到这里', '53 54', '今天我们先去那边看一看，', '然后再回来', '把剩下的东西都整理好，',
                                     '最后一起拍一张照片。']}, ensure_ascii=False)

    monkeypatch.setattr(llm_config, 'read_scoped_api_key', lambda *a: ('fixture', 'test'))
    monkeypatch.setattr(grouping, 'GROUPING_API_RETRIES', 1)
    monkeypatch.setattr(grouping, 'post_chat_completion', post)
    real = core.group_subtitles
    snapshot = resolve_provider_snapshot(core.RUNTIME_SETTINGS)
    monkeypatch.setattr(core, 'group_subtitles', lambda *a, **k: real(*a, **dict(k, use_ai=True, provider_snapshot=snapshot)))
    source = tmp_path / 'spoken.wav'         # its own content: nothing of another test is reused
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((1, 2, 16000, 0, 'NONE', ''))
        stream.writeframes(uuid4().bytes * 2 + bytes(round(370.361 * 16000) * 2 - 32))
    project, report, _context = run_fixture(tmp_path, monkeypatch, '', language='zh', source_path=source)
    assert asked
    return project, report


def test_two_counted_numbers_in_one_caption_keep_every_line_of_the_recording(tmp_path, monkeypatch):
    project, report = _run(tmp_path, monkeypatch)
    assert not [row for row in report['review_items'] if row['category'] == '断句待重试']
    texts = [cue.text for cue in project.cues]
    assert texts == ['大家好欢迎来到这里', '53 54', '今天我们先去那边看一看，', '然后再回来', '把剩下的东西都整理好，', '最后一起拍一张照片。']


def _segment(number, start, end, text):
    return SpeechSegment(number, start, end, text, 1., [], speaker='S01')


@pytest.mark.parametrize('language,text', [
    ('zh', LONG), ('ja', '今日はみんなであちらの様子を見に行ってから、戻ってきて残りのものを全部片付けて、最後に一緒に写真を撮りましょう。')])
def test_when_the_step_fails_as_a_whole_the_long_sentences_are_still_cut(language, text):
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.segmentation_profiles import current_profile
    said = [_segment(1, 0., 2., '一句话' if language == 'zh' else 'はい'), _segment(2, 3., 13., text)]
    before = copy.deepcopy(said)

    def broken():
        raise ValueError('对不上')

    context = RuntimeContext(task_language=language, requested_language=language)
    with language_scope(language), activate_runtime_context(context, legacy=core), core.capture_review_items() as reviews:
        out = kept.grouped(broken, said, core, context, True)
        limit = current_profile().hard_max
    assert ''.join(core.content_only(c.text) for c in out) == ''.join(core.content_only(r.text) for r in said)
    assert len(out) > 2 and max(core.display_length(c.text) for c in out) <= limit
    assert [c.cue_id for c in out] == list(range(1, len(out) + 1))
    assert all(a.end <= b.start + 1e-6 for a, b in zip(out, out[1:])) and out[1].start >= 3. and out[-1].end <= 13.
    assert said == before
    assert context.grouping_pending[-1]['source_segment_ids'] == [1, 2] and reviews


def test_a_language_without_local_rules_keeps_its_sentences():
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    said = [_segment(1, 0., 9., 'this is one long recorded sentence that nobody has cut into shorter lines yet')]
    context = RuntimeContext(task_language='en', requested_language='en')
    with language_scope('en'), activate_runtime_context(context, legacy=core), core.capture_review_items():
        assert [c.text for c in kept.readable_lines(said)] == [said[0].text]
