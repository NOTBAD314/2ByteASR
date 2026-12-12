"""2026-12-11 (user, 鳴潮 stream): confirmed glossary aliases reach the subtitles.

The report scanned 872 terms, replaced 22 names in the analysis copy and then
delivered none of them; AI glossary suggestions on Japanese were dropped unseen.
"""
from copy import deepcopy
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
import subtitle_core  # noqa: F401  (import order)

from twobyteasr.glossary.recognition_review_import import existing_review
from twobyteasr.glossary.source_review_policy import preserve_source_for_delivery
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry, apply_to_segments
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.studio.subtitle_text_targets import text_entries

NAMES = GlossarySnapshot((GlossaryLibrary('鳴潮', '鳴潮', '157', (
    TermEntry('鳴潮', ('名朝', 'めいちょう'), language='ja'), TermEntry('ラハイロイ', ('ラファエロイ',), language='ja'),
    TermEntry('スカー', ('スカ',), language='ja'), TermEntry('リンネー', ('リンネ',), language='ja'),
    TermEntry('虫鸣', ('聪明',), language='zh-Hans'))),))


def deliver(text, snapshot=NAMES, language='ja', detail=None, change=None):
    source = SpeechSegment(1, 0, len(text), text, .8, [WordUnit(i, i+1, c, .8) for i, c in enumerate(text)])
    journal, summary = [], {'term_context': {}}
    context = RuntimeContext(task_language=language, requested_language=language, enable_domain_terms=True,
        glossary_snapshot=snapshot, asr_settings_snapshot={'models': {}, 'switches': {
            'enable_ai_polish': True, 'prefer_arabic_numbers': True}})
    with activate_runtime_context(context):
        analysis = apply_to_segments([deepcopy(source)], snapshot)
        if change:
            analysis[0].text = change
        analysis[0].caption_arbitration['terminology_polish'] = dict(
            {'input_text': analysis[0].text, 'final_text': analysis[0].text}, **(detail or {}))
        preserve_source_for_delivery([source], analysis, record=lambda name, **row: journal.append(row), summary=summary)
    return source, source.caption_arbitration['terminology_polish'], journal[-1], summary


@pytest.mark.parametrize('text, expected', [
    ('なんで名朝配信で言うん', 'なんで鳴潮配信で言うん'),
    ('まあラファエロイ関連のPV', 'まあラハイロイ関連のPV'),
    ('今日はめいちょう配信', '今日は鳴潮配信'),
])
def test_confirmed_alias_is_written_with_its_words_and_receipt(text, expected):
    source, detail, event, summary = deliver(text)
    assert source.text == source.final_text == expected
    assert ''.join(word.text for word in source.words) == expected
    assert detail['input_text'] == detail['final_text'] == expected and detail['proposed_edits'] == []
    row, = detail['delivered_aliases']
    assert expected[row['start']:row['end']] == row['to'] and row['from'] in text
    assert detail['disposition'] == 'applied'
    assert event['alias_edits_applied'] == event['body_edits_applied'] == summary['body_edits_applied'] == 1
    assert source.caption_arbitration['terminology_normalization'][-1]['source'] == text


@pytest.mark.parametrize('text, old, new, language', [
    ('うわどうせスカってなるんだろう', 'スカ', 'スカー', 'ja'),      # two kana: everyday speech
    ('リンネルの服', 'リンネ', 'リンネー', 'ja'),                    # inside a longer katakana word
    ('你真的很聪明啊', '聪明', '虫鸣', 'zh'),                       # an ordinary word
])
def test_risky_alias_stays_a_whole_word_suggestion(text, old, new, language):
    source, detail, event, _summary = deliver(text, language=language)
    assert source.text == text and not detail.get('delivered_aliases')
    proposal, = detail['proposed_edits']
    assert (proposal['from'], proposal['to']) == (old, new)
    assert text[proposal['start']:proposal['end']] == old
    assert event['body_edits_applied'] == 0 and event['proposal_count'] == 1


def test_conflicting_alias_is_never_written():
    snapshot = GlossarySnapshot((GlossaryLibrary('a', 'a', '1', (
        TermEntry('鳴潮', ('名朝',), language='ja'), TermEntry('明朝', ('名朝',), language='ja'))),))
    source, detail, *_ = deliver('名朝配信', snapshot)
    assert source.text == '名朝配信' and not detail.get('delivered_aliases')


def test_alias_and_number_are_both_delivered_with_current_offsets():
    names = GlossarySnapshot((GlossaryLibrary('鸣潮', '鸣潮', '1', (
        TermEntry('卡卡罗', ('卡卡落',), language='zh-Hans'),)),))
    events = [dict(start=3, end=5, source='四十', value='40', output_start=3, output_end=5)]
    source, detail, *_ = deliver('卡卡落四十抽卡卡落', names, 'zh', change='卡卡罗40抽卡卡罗', detail=dict(
        input_text='卡卡罗四十抽卡卡罗', final_text='卡卡罗40抽卡卡罗', number_events=events))
    assert source.text == '卡卡罗40抽卡卡罗'
    assert [source.text[r['start']:r['end']] for r in detail['delivered_aliases']] == ['卡卡罗', '卡卡罗']


WITHHELD = {'from': '羅針ロイ', 'to': 'ラハイロイ', 'start': 2, 'end': 6, 'glossary_term': True,
            'rule_id': 'japanese_semantic_needs_listening'}


def test_withheld_glossary_edit_becomes_a_suggestion_and_a_guess_does_not():
    text = 'あの羅針ロイ人に星の光を'
    source, detail, event, _ = deliver(text, detail={'withheld_japanese_edits': [
        WITHHELD, {'from': '星', 'to': '干し', 'start': 8, 'end': 9, 'rule_id': 'japanese_semantic_needs_listening'}]})
    assert source.text == text
    proposal, = detail['proposed_edits']
    assert (proposal['start'], proposal['end'], proposal['to']) == (2, 6, 'ラハイロイ')
    assert detail['disposition'] == 'pending' and event['proposal_count'] == 1


def test_japanese_precheck_marks_only_confirmed_glossary_targets():
    from twobyteasr.subtitle_rules.polishing import _withhold_unacceptable_japanese_edits
    terms = [dict(canonical='ラハイロイ', status='confirmed', aliases=()), dict(canonical='不明', status='candidate')]
    edits = [{'from': '羅針ロイ', 'to': 'ラハイロイ'}, {'from': '林君', 'to': '早瀬君'},
             {'from': '府名', 'to': '不明'}, {'from': 'らはいろい', 'to': 'ラハイロイ'}]
    kept, withheld = _withhold_unacceptable_japanese_edits(edits, [('qwen', 'あの羅針ロイ')], terms)
    assert not kept and [row['from'] for row in withheld if row.get('glossary_term')] == ['羅針ロイ']


def saved_project(segment):
    project = SubtitleProject(StudioMedia('missing.mp4', duration_ms=20000),
                              cues=[StudioCue('final-a', 0, 9000, segment.text, 'S1')])
    project.generation_metadata['language'] = {'code': 'ja'}
    project.generation_metadata['segmentation_source_spans'] = {'cues': {'final-a': {'parts': [
        {'source_id': 1, 'char_start': 0, 'char_end': len(segment.text), 'raw_text': segment.text,
         'index_unit': 'python_unicode_codepoint'}]}}}
    project.asr_evidence = {'segment:1': {'caption_arbitration': segment.caption_arbitration}}
    return project


def test_proofread_page_shows_suggestion_unchecked_and_can_restore_the_heard_name(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage
    app = QApplication.instance() or QApplication([])
    heard = '名朝のあの羅針ロイ人'
    segment, *_ = deliver(heard, detail={'withheld_japanese_edits': [dict(WITHHELD, start=5, end=9)]})
    project = saved_project(segment)
    short = saved_project(deliver('どうせスカって')[0])
    imported = existing_review(project, text_entries(project, mode='original'))
    assert [(hit.original, hit.replacement) for hit in imported.hits] == [('羅針ロイ', 'ラハイロイ')]
    assert list(imported.receipt['delivered'].values()) == [[dict(span=(0, 2), source='名朝', target='鳴潮')]]
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    page._project, page._project_path = project, str(tmp_path/'work.2byteproj')
    page._standalone = _StandalonePage(project)
    page._bind_stack(page._standalone.session.undo_stack)
    try:
        page._build_rows(project, start_checks=False)
        row = page._by_id['final-a']
        assert row['applied'] and (row['origin'], row['base']) == (heard, '鳴潮のあの羅針ロイ人')
        issue, = [i for i in row['issues'] if i.get('recognition_import')]
        assert not issue['checked']
        page._build_rows(short, start_checks=False)  # スカ→スカー only inserts one ー
        page._apply_filter()
        assert [(i['original'], i['replacement']) for i in page._by_id['final-a']['issues']] == [('スカ', 'スカー')]
        page._build_rows(project, start_checks=False)
        page._revert('final-a')
        assert project.cues[0].text == heard
        page._stack.undo()
        assert project.cues[0].text == '鳴潮のあの羅針ロイ人'
    finally:
        page._save_timer.stop()
        page._rematch_timer.stop()
        page.shutdown()
        page.deleteLater()
        app.processEvents()


def test_completion_page_names_written_and_waiting_glossary_edits():
    from twobyteasr.app.completion_summary import completion_summary
    from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome
    payload = {'status': 'success', 'result': {'cue_count': 5}, 'events': [
        {'event': 'terminology_applied', 'replacement_count': 22, 'scanned_segment_count': 5},
        {'event': 'recognition_text_proposals', 'proposal_count': 12, 'body_edits_applied': 9, 'alias_edits_applied': 7},
        {'event': 'recognition_text_proposals', 'proposal_count': 7, 'body_edits_applied': 0, 'alias_edits_applied': 0}],
        'polishing_summary': {'success_batches': 1, 'success_cues': 5, 'term_context': {'accepted_edits': 1}}}
    outcome = normalize_recognition_outcome(payload)
    assert outcome.accepted_edits == 7
    for language, waiting in (('zh', '19 处'), ('en', '19 '), ('ja', '19 件')):
        summary = completion_summary(payload, outcome, language=language)
        assert any(waiting in text and tone == 'warning' for text, tone in summary.chips), language
        assert any(value.startswith('7') for value, _caption in summary.tiles)
        assert (summary.local_replacements, summary.ai_accepted) == (7, 0)
    assert '尚未采用' in completion_summary(payload, outcome).log_lines[0]
    # A report made before this rule wrote no names and still says what waits.
    for row in payload['events'][1:]:
        row.pop('alias_edits_applied')
    assert normalize_recognition_outcome(payload).accepted_edits == 0
