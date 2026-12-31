"""Caption proposals against the real writer, without a model, network or UI."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from scripts.verify_document_matched import fixture
from tests.test_unified_native_lifecycle import shell
from twobyteasr.caption_style.bilingual_layout import BilingualSettings
from twobyteasr.projects.document_read import read_cue_by_id, read_fields
from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.native_intent import FieldCursor
from twobyteasr.studio.studio_bilingual import ManualTranslationCommand, ApplyTranslationSnapshotCommand
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand, ScriptChange, TRADITIONAL
from twobyteasr.studio.studio_punctuation import WritePunctuationCommand
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand, ApplySafeFixesCommand


def setup_project(shell, case):
    page, _ = shell
    release(page.project)
    data = fixture('movie.mp4', 50, 3)
    if case in ('fix', 'punctuation', 'script'):
        text = '听，见'
        data['cues'][0].update(text=text, original_text=text)
        word = dict(text='见', start_ms=60100, end_ms=60200, char_start=2, char_end=3)
        data['studio_state'].update(
            caption_timeline=dict(version=1, instances={'c0': dict(text=text, words=[word])}),
            term_word_overrides={'c0': dict(text=text, words=[dict(text='听见')])})
        record = st._record('heard', text, origin='manual')
        data['generation_metadata'] = dict(translations={'c0': 'heard'},
                                          translation_records=dict(st._empty_container(), records={'c0': record}))
    if case == 'legacy':
        data['generation_metadata'] = dict(translations={'c0': '旧译', 'c5': '保留'})
    if case == 'appearance':
        data['cues'][0]['appearance_override'] = {'translation_group': {'id': 'old', 'text': '旧译'}}
    if case == 'review':
        data['studio_state'].update(cue_statuses={'c0': 'pending'}, manual_caption_text={'c0': 'Line 0'},
                                    review_confirmations={'c0': 'previous'})
    if case == 'batch':
        data['generation_metadata'] = dict(translations={'c7': '手改'},
            translation_records=dict(st._empty_container(), records={
                'c7': st._record('手改', 'Line 7', origin=st.ORIGIN_MANUAL)}))
    p = page.project = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    page.undo_stack = HistoryStack(page)
    return page, bind(p)


def command(p, case, seen):
    if case == 'punctuation':
        return WritePunctuationCommand(p, [('c0', '听，见', '听见')])
    if case == 'fix':
        cues = list(p.cues)
        cues[0] = deepcopy(cues[0])
        cues[0].text = '听见'
        return ApplySafeFixesCommand(p, SimpleNamespace(cues=cues, total=1))
    if case == 'script':
        return ConvertChineseScriptCommand(p, TRADITIONAL, [ScriptChange('c0', '听，见', '聽，見', '听，见', '聽，見')])
    if case == 'batch':
        result = st.TranslationResult(st.DEFAULT_TARGET, 'fixture', 'offline')
        for key in ('c0', 'c2', 'c7'):
            text = read_cue_by_id(p, key).text
            result.translations[key] = st.TranslatedItem(key, '译' + key, text, st.source_sha(text), '')
        before, after = st.apply_translation_result(p, result, commit=False)
        assert 'c7' in result.suggestions
        return ApplyTranslationSnapshotCommand(p, before, after, result.translations,
            display_settings=BilingualSettings(mode='bilingual'), refresh_text_ids=result.translations)
    if case == 'review':
        return AdoptReviewCandidateCommand(p, 'c0', 'Line zero', 'resolved', text_applied=seen.append)
    return ManualTranslationCommand(p, read_cue_by_id(p, 'c0'), '新译')


def forbidden():
    raise AssertionError('live Qt command executed')


CASES = ('punctuation', 'fix', 'script', 'batch', 'manual', 'legacy', 'review')


@pytest.mark.parametrize('case', CASES)
def test_accepted_caption_reopens(shell, tmp_path, monkeypatch, case):
    page, core = setup_project(shell, case)
    p, stack = page.project, page.undo_stack
    before = core.client.request('studio_snapshot')
    seen = []
    cmd = command(p, case, seen)
    monkeypatch.setattr(cmd, 'redo', forbidden)
    monkeypatch.setattr(cmd, 'undo', forbidden)
    verify_export(p)
    assert not seen
    stack.push(cmd)
    assert isinstance(stack.command(0), FieldCursor)
    after = core.client.request('studio_snapshot')
    assert before != after
    verify_export(p)
    state, meta = after['studio_state'], after['generation_metadata']
    assert deepcopy(read_fields(p, 'generation_metadata').get('translation_records')) == meta.get('translation_records')
    assert deepcopy(read_fields(p, 'generation_metadata').get('translations')) == meta.get('translations')
    if case in ('fix', 'punctuation', 'script'):
        text = '聽，見' if case == 'script' else '听见'
        assert after['cues'][0]['text'] == state['term_word_overrides']['c0']['text'] == text
        word = state['caption_timeline']['instances']['c0']['words'][0]
        assert word['start_ms'] == 60100 and word['end_ms'] == 60200
        if case == 'script':
            assert meta['language']['script'] == TRADITIONAL
            assert word['text'] == '見' and meta['translation_records']['records']['c0']['source_sha'] == st.source_sha(text)
        else:
            assert word['char_start'] == 1 and word['char_end'] == 2
    elif case == 'review':
        assert seen == ['Line zero'] and state['manual_caption_text']['c0'] == 'Line zero'
        assert state['cue_statuses']['c0'] == 'done' and state['review_confirmations']['c0'] == 'resolved'
    elif case == 'batch':
        assert cmd.outcome['applied'] and state['bilingual_mode']
        assert meta['translations'] == {'c0': '译c0', 'c2': '译c2', 'c7': '手改'}
    else:
        assert meta['translations']['c0'] == '新译'
        if case == 'legacy':
            assert meta['translation_records']['records']['c0']['previous'][0]['text'] == '旧译'
            assert meta['translations']['c5'] == '保留'
    stack.undo()
    assert before == core.client.request('studio_snapshot')
    verify_export(p)
    if case == 'batch':
        assert not cmd.outcome['applied']
    stack.redo()
    assert after == core.client.request('studio_snapshot')
    verify_export(p)
    if case == 'review':
        assert seen == ['Line zero', 'Line 0', 'Line zero']
    if case in ('batch', 'manual', 'legacy'):
        assert st.translation_revisions(p)['c0'] == 3
    path, _ = save_project_revision(capture_manual_save(page, p, 3), tmp_path/'change.2byteproj', compact=True)
    reopened = load_project(path, apply_annotations=False)
    bind_studio_reader(reopened)
    try:
        other = bind(reopened)
        assert other.head == core.head
        verify_export(reopened)
        other.checkout('root')
        assert other.client.request('studio_snapshot')['cues'] == before['cues']
    finally:
        release(reopened)


@pytest.mark.parametrize('case', CASES)
def test_writer_rejection_does_not_publish(shell, monkeypatch, case):
    page, core = setup_project(shell, case)
    p, stack = page.project, page.undo_stack
    seen = []
    before = core.client.request('studio_snapshot')
    cmd = command(p, case, seen)
    monkeypatch.setattr(cmd, 'redo', forbidden)
    commit = core.commit
    def reject(parent, target, delta, decision):
        verify_export(p)
        assert not seen and not st.translation_revisions(p)
        assert not getattr(cmd, 'outcome', {}).get('applied')
        return commit(parent, target, [*delta, [['cues', 1, 'text'], ['stale'], ['other']]], decision)
    monkeypatch.setattr(core, 'commit', reject)
    with pytest.raises(RuntimeError):
        stack.push(cmd)
    assert not seen and not st.translation_revisions(p)
    assert not getattr(cmd, 'outcome', {}).get('applied')
    assert not stack.count() and core.head == 'root'
    assert before == core.client.request('studio_snapshot')
    verify_export(p)


@pytest.mark.parametrize('case', CASES)
def test_undo_to_same_text_invalidates_caption_proposal(shell, case):
    page, core = setup_project(shell, case)
    p, stack = page.project, page.undo_stack
    before = core.client.request('studio_snapshot')
    seen = []
    stale = command(p, case, seen)
    stack.push(ManualTranslationCommand(p, read_cue_by_id(p, 'c9'), '单独一步'))
    stack.undo()
    assert before == core.client.request('studio_snapshot')
    with pytest.raises(ValueError, match='已变化'):
        stack.push(stale)
    assert core.head == 'root' and not seen and not getattr(stale, 'outcome', {}).get('applied')
    verify_export(p)


@pytest.mark.parametrize('case,track', [('batch', 'translation'), ('script', 'S00'), ('review', 'S00')])
def test_page_lock_refuses_all_targets(shell, case, track):
    page, core = setup_project(shell, case)
    p = page.project
    seen = []
    cmd = command(p, case, seen)
    page.timeline.locked_speakers = [track]
    page.undo_stack.push(cmd)
    assert core.head == 'root' and not seen and not getattr(cmd, 'outcome', {}).get('applied')
    assert not page.undo_stack.count()
    verify_export(p)


def test_manual_edit_clear_and_branch(shell):
    page, core = shell
    p, stack = page.project, page.undo_stack
    initial = core.client.request('studio_snapshot')
    for value in ('甲', '乙', ''):
        stack.push(ManualTranslationCommand(p, read_cue_by_id(p, 'c0'), value))
        verify_export(p)
        metadata = core.client.request('studio_snapshot')['generation_metadata']
        assert metadata['translations'].get('c0', '') == value
        assert read_fields(p, 'generation_metadata')['translations'].get('c0', '') == value
    assert [v['text'] for v in metadata['translation_records']['records']['c0']['previous']] == ['乙', '甲']
    for _ in range(3):
        stack.undo()
        verify_export(p)
    assert core.client.request('studio_snapshot') == initial
    stack.push(ManualTranslationCommand(p, read_cue_by_id(p, 'c0'), '丙'))
    assert not stack.canRedo()
    verify_export(p)


def test_structural_fixes_and_editorial_handoffs_keep_existing_planner(shell):
    from twobyteasr.studio.caption_proposals import prepare
    page, core = shell
    p = page.project
    cmd = ApplySafeFixesCommand(p, SimpleNamespace(cues=p.cues[1:], total=1))
    assert prepare(p, cmd) is None
    p.cues[0].transform['display_handoff'] = {'version': 'editorial-handoff-v1', 'successor_id': 'c1'}
    cmd = WritePunctuationCommand(p, [('c0', 'Line 0', 'Line 0!')])
    assert prepare(p, cmd) is None and core.head == 'root'


def test_managed_snapshot_with_changed_appearance(shell):
    page, core = setup_project(shell, 'appearance')
    p = page.project
    before = core.client.request('studio_snapshot')
    source = {'translation_records': None, 'translations': None}
    after = dict(translation_records=dict(st._empty_container(), records={
        'c0': st._record('译', 'Line 0', origin='manual')}), translations={'c0': '译'})
    cmd = ApplyTranslationSnapshotCommand(p, source, after, ('c0',))
    assert 'translation_group' in cmd.appearance_before['c0']
    assert 'translation_group' not in cmd.appearance_after['c0']
    page.undo_stack.push(cmd)
    assert cmd.outcome['applied'] and read_cue_by_id(p, 'c0').appearance_override == cmd.appearance_after['c0']
    verify_export(p)
    page.undo_stack.undo()
    assert core.client.request('studio_snapshot') == before
    verify_export(p)


def test_batch_with_one_stale_source_refuses_current_siblings(shell):
    page, core = setup_project(shell, 'batch')
    p = page.project
    cmd = command(p, 'batch', [])
    cmd.after['translation_records']['records']['c2']['source_sha'] = st.source_sha('old source')
    with pytest.raises(ValueError, match='已变化'):
        page.undo_stack.push(cmd)
    assert core.head == 'root' and not cmd.outcome['applied']
    assert not page.undo_stack.count() and not st.translation_revisions(p)
    verify_export(p)


def test_existing_translation_keeps_unrelated_record_identity(shell):
    page, core = setup_project(shell, 'batch')
    p = page.project
    # The ordinary list owner can still have references held by another editor.
    cue = p.cues[0]
    existing = p.generation_metadata['translation_records']['records']['c7']
    page.undo_stack.push(ManualTranslationCommand(p, cue, '人手翻译'))
    assert p.generation_metadata['translation_records']['records']['c7'] is existing
    assert core.client.request('studio_snapshot')['generation_metadata']['translations']['c7'] == '手改'
    verify_export(p)
