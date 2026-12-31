"""Recognition proofreading: the whole film, or only the lines with a sign of an error (2026-12-25)."""
import copy
import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

import subtitle_core  # noqa: F401  initialize the legacy facade before polishing
from tests.test_ai_failure_escalation import checked, ids_of, install, observed  # noqa: F401
from tests.test_stage9_cache_and_budget import context  # noqa: F401  (fixture)
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import polishing, proofread_scope as scope
from twobyteasr.subtitle_rules.language_rules import language_scope


def line(i, text, *, heard=None, confidence=.85):
    return SpeechSegment(segment_id=i, start=i*3., end=i*3.+2, text=text, confidence=confidence, words=[],
                         speaker='S01', firered_text=text if heard is None else heard)


PLAIN = ['我们今天继续看这个故事', '他说明天再来找你', '这个地方以前没有人', '大家觉得怎么样']


def only_doubtful(ctx, on=True):
    snapshot = dict(ctx.asr_settings_snapshot or subtitle_core.RUNTIME_SETTINGS)
    snapshot['switches'] = dict(snapshot.get('switches') or {}, ai_polish_doubtful_only=on)
    ctx.asr_settings_snapshot = snapshot


# --- which lines are doubtful ---------------------------------------------------------------------

@pytest.mark.parametrize('row,reason', [
    (line(1, '他说明天再来找你', heard='他说明天再来早你'), 'other_recognizer'),
    (line(1, '他说明天再来找你', confidence=.4), 'low_confidence'),
    (line(1, '直接放秦权去咬他了'), 'not_words'),
    (line(1, '这是 dino 的队伍'), 'latin'),
])
def test_each_sign_of_an_error(row, reason):
    with language_scope('zh'):
        assert reason in scope.doubtful_lines([row])[1]


def test_ordinary_sentences_have_no_doubt():
    with language_scope('zh'):
        assert scope.doubtful_lines([line(i, text) for i, text in enumerate(PLAIN)]) == {}


@pytest.mark.parametrize('heard', ['他说明天再来找你啊', '嗯他说，明天再来找你。', ''])
def test_particles_punctuation_and_silence_are_not_a_disagreement(heard):
    with language_scope('zh'):
        assert scope.doubtful_lines([line(1, '他说明天再来找你', heard=heard)]) == {}


def test_a_number_written_another_way_is_not_a_disagreement():
    with language_scope('zh'):
        assert scope.doubtful_lines([line(1, '一共有12个人', heard='一共有十二个人')]) == {}


def test_one_name_spelled_two_ways_marks_both_places():
    with language_scope('zh'):
        found = scope.doubtful_lines([line(1, '看来无限素又来了'), line(2, PLAIN[0]), line(3, '这里有无限速')])
    assert set(found) == {1, 3} and 'spelled_two_ways' in found[1]


def test_a_language_without_a_word_list_is_sent_unless_something_else_heard_it():
    with language_scope('en'):
        found = scope.doubtful_lines([line(1, 'we go on', heard=''), line(2, 'we go on'),
                                      line(3, 'we go on', heard='We go on.')], chinese=False)
    assert found == {1: ('cannot_judge',), 2: ('cannot_judge',)}


# --- what is sent ---------------------------------------------------------------------------------

def film():
    return [line(1, PLAIN[0]), line(2, '直接放秦权去咬他了'), line(3, PLAIN[1]), line(4, PLAIN[2]),
            line(5, '一共有12个人')]


def bodies(monkeypatch, answer=checked):
    seen = []

    def reply(messages, _thinking):
        seen.append(messages)
        return answer(messages)
    install(monkeypatch, reply)
    return seen


def test_whole_film_is_the_default_and_its_request_is_unchanged(context, monkeypatch):
    _, ctx, _ = context
    seen = bodies(monkeypatch)
    polishing.polish_subtitles(film(), '全片')
    assert [ids_of(m) for m in seen] == [[1, 2, 3, 4, 5]]
    assert scope.NEIGHBOUR_RULE not in seen[0][0]['content']
    assert not any('before' in row or 'after' in row for row in json.loads(seen[0][1]['content'])['cues'])
    assert 'scope' not in ctx.polishing_summary and ctx.polishing_summary['success_cues'] == 5


def test_only_the_doubtful_line_goes_out_with_its_neighbours(context, monkeypatch, observed):
    _, ctx, _ = context
    only_doubtful(ctx)
    seen = bodies(monkeypatch)
    rows = polishing.polish_subtitles(film(), '有疑点')
    assert [ids_of(m) for m in seen] == [[2]]
    cue = json.loads(seen[0][1]['content'])['cues'][0]
    assert (cue['before'], cue['after']) == (PLAIN[0], PLAIN[1]) and scope.NEIGHBOUR_RULE in seen[0][0]['content']
    assert [row.text for row in rows] == [row.text for row in film()]
    assert not any('proofread_neighbours' in row.caption_arbitration for row in rows)
    summary = ctx.polishing_summary
    assert (summary['success_cues'], summary['fallback_cues'], summary['not_sent_cues']) == (1, 0, 4)
    assert summary['fallback_ids'] == [] and summary['disposition_counts'] == {'not_sent': 4, 'unchanged': 1}
    assert next(p for n, p in observed if n == 'proofread_scope')['sent_cues'] == 1


def test_a_correction_still_arrives_and_a_failure_counts_only_what_was_sent(context, monkeypatch):
    _, ctx, _ = context
    only_doubtful(ctx)

    def fix(messages):
        return json.dumps({'checked_ids': ids_of(messages), 'cues': [{'id': 2, 'edits': [
            {'from': '秦权', 'to': '警犬', 'start': 3, 'end': 5, 'type': 'asr_correction', 'basis': 'context',
             'evidence': '去咬他'}]}]}, ensure_ascii=False)
    bodies(monkeypatch, fix)
    rows = polishing.polish_subtitles(film(), '修正')
    receipt = rows[1].caption_arbitration['terminology_polish']
    assert receipt['accepted_edits'] or receipt['rejected_edits']
    bodies(monkeypatch, lambda messages: 'not json')
    polishing.polish_subtitles(film(), '失败')
    assert (ctx.polishing_summary['fallback_cues'], ctx.polishing_summary['fallback_ids']) == (1, [2])


def test_a_film_without_doubts_sends_nothing_and_is_not_a_failure(context, monkeypatch):
    from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome
    _, ctx, _ = context
    only_doubtful(ctx)
    seen = bodies(monkeypatch)
    rows = polishing.polish_subtitles([line(i, text) for i, text in enumerate(PLAIN, 1)], '没有疑点')
    assert seen == [] and [row.text for row in rows] == PLAIN
    assert ctx.polishing_summary['fallback_cues'] == 0 and ctx.polishing_summary['not_sent_cues'] == 4
    outcome = normalize_recognition_outcome({'status': 'success', 'polishing_summary': ctx.polishing_summary})
    assert outcome.polish_status == 'completed'


def test_numbers_are_still_formatted_on_lines_that_were_not_sent(context, monkeypatch):
    _, ctx, _ = context
    texts = [*PLAIN, '一共有十二个人']

    def run(on):
        only_doubtful(ctx, on)
        bodies(monkeypatch)
        rows = polishing.polish_subtitles([line(i, text) for i, text in enumerate(texts, 1)], '数字')
        return [(row.text, row.caption_arbitration['terminology_polish'].get('number_events')) for row in rows]
    assert run(True) == run(False) and '12' in run(True)[4][0]


# --- answers already paid for ---------------------------------------------------------------------

def test_the_saved_whole_film_result_keeps_its_key_and_the_other_choice_has_its_own(context):
    from twobyteasr.recognition.cache import cache_stage_signature
    _, ctx, _ = context
    keys = {}
    for on in (False, True):
        only_doubtful(ctx, on)
        keys[on] = cache_stage_signature('polished')
    del ctx.asr_settings_snapshot['switches']['ai_polish_doubtful_only']   # settings saved before this choice existed
    assert cache_stage_signature('polished') == keys[False] != keys[True]


# --- the setting ----------------------------------------------------------------------------------

def test_the_choice_is_saved_with_the_ai_settings(monkeypatch):
    from twobyteasr.storage.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS['switches']['ai_polish_doubtful_only'] is False
    saved = {}
    monkeypatch.setattr(subtitle_core, 'save_runtime_settings', lambda s: saved.update(s) or (s, None, []))
    monkeypatch.setattr(subtitle_core, 'adopt_profile_runtime_settings', lambda *a: None)
    subtitle_core.configure_runtime_llms({}, ai_polish_doubtful_only=True)
    assert saved['switches']['ai_polish_doubtful_only'] is True


def test_shards_add_up_the_lines_that_were_not_sent():
    from types import SimpleNamespace as N
    from twobyteasr.recognition.streaming_recognition import aggregate_polishing
    part = lambda i, n: N(index=i, reviews=[], polishing_summary=dict(success_cues=1, scope='doubtful', not_sent_cues=n))
    total = aggregate_polishing([part(0, 4), part(1, 6)])
    assert (total['scope'], total['not_sent_cues'], total['status']) == ('doubtful', 10, 'completed')


# --- what the reader sees and what stays local ----------------------------------------------------

def test_a_changed_neighbour_asks_again_and_the_same_film_does_not(context, monkeypatch):
    _, ctx, cache = context
    only_doubtful(ctx)
    seen = bodies(monkeypatch)
    polishing.polish_subtitles(film(), '同片', cache_context=cache)
    polishing.polish_subtitles(film(), '同片', cache_context=cache)
    assert len(seen) == 1
    changed = film()
    changed[0].text = changed[0].firered_text = PLAIN[3]
    polishing.polish_subtitles(changed, '同片', cache_context=cache)
    assert len(seen) == 2 and json.loads(seen[1][1]['content'])['cues'][0]['before'] == PLAIN[3]


def test_a_confirmed_glossary_alias_still_reaches_a_line_that_was_not_sent():
    from tests.test_confirmed_alias_delivery_20261211 import deliver
    source, detail, _event, _summary = deliver('なんで名朝配信で言うん', detail={'response_state': 'not_sent'})
    assert source.text == 'なんで鳴潮配信で言うん' and detail['disposition'] == 'applied'
    source, detail, _event, _summary = deliver('今日はいい天気', detail={'response_state': 'not_sent'})
    assert source.text == '今日はいい天気' and detail['disposition'] == 'not_sent'


def test_a_near_glossary_name_is_sent():
    from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
    names = GlossarySnapshot((GlossaryLibrary('n', 'n', '1', (TermEntry('Boltund', ()), TermEntry('阿尔宙斯', ())),),))
    rows = [line(1, PLAIN[0]), line(2, '我们去找阿尔咒斯吧')]
    with language_scope('zh'):
        assert scope.glossary_doubts(rows, names, None) == {2}


def test_the_result_page_says_how_many_lines_were_not_sent():
    from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome
    outcome = normalize_recognition_outcome({'status': 'success', 'polishing_summary': {
        'scope': 'doubtful', 'success_cues': 1, 'not_sent_cues': 4,
        'disposition_counts': {'not_sent': 4, 'unchanged': 1}}})
    assert '只校对有疑点的行：4 条没有疑点，没送 AI' in outcome.detail_lines


def test_the_switch_in_the_ai_settings_saves_cancels_and_locks(monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app import ui
    app = QApplication.instance() or QApplication([])
    before = copy.deepcopy(subtitle_core.RUNTIME_SETTINGS)
    window = ui.MainWindow([], subtitle_core, object(), None)
    stored = lambda: subtitle_core.RUNTIME_SETTINGS['switches'].get('ai_polish_doubtful_only', False)
    switch = window.ai_polish_doubtful
    try:
        monkeypatch.setattr(ui, 'text_ai_roles_without_key', lambda *a, **k: ('polish',))
        window._sync_ai_switches_with_keys()
        assert not switch.isEnabled() and not switch.isChecked()
        monkeypatch.setattr(ui, 'text_ai_roles_without_key', lambda *a, **k: ())
        window._sync_ai_switches_with_keys()
        assert switch.isEnabled()
        for on in (False, True):   # without proofreading there is nothing to choose
            window.ai_polish.setChecked(on)
            assert switch.isEnabled() is on

        opened = window._ai_settings_snapshot()
        switch.resize(switch.sizeHint())
        QTest.mouseClick(switch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(12, switch.height() // 2))
        assert switch.isChecked()
        window._ai_main_editor = window._primary_ai_editor()
        window._refresh_ai_advanced_summary()
        assert '只校对有疑点的行' in window.ai_advanced_summary.text()
        window._restore_ai_settings(opened)
        assert not switch.isChecked() and stored() is False

        for on in (True, False):
            switch.setChecked(on)
            assert window._save_ai_configuration(show_feedback=False) and stored() is on
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()
        subtitle_core.adopt_profile_runtime_settings(subtitle_core.save_runtime_settings(before)[0], [])
