import copy
from types import SimpleNamespace
from time import perf_counter, sleep

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.batch_edit_commit import adopt
from twobyteasr.studio.batch_edit_preview import Preview
from twobyteasr.studio.batch_edit_rules import Rule
from twobyteasr.studio.batch_edit_source import Scope, selection
from twobyteasr.subtitle_rules.subtitle_translation import _record


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    cues = [StudioCue(f'c{i}', i * 2000, i * 2000 + 1300, f'A B {i}', speaker_id=f's{i % 2}',
                      original_text=f'A B {i}', evidence_refs=['clip']) for i in range(12)]
    cues[6].text = 'A 手改'
    cues[7].text = cues[7].original_text = ''
    recs = {
        'c0': _record('A translation', cues[0].text, origin='ai', target='en'),
        'c1': _record('A human', cues[1].text, origin='manual', target='en'),
        'c2': _record('', cues[2].text, origin='manual', target='en', cleared=True),
    }
    state = dict(locked_cue_ids=['c3'], review_confirmations={'c4': 'ok'}, manual_caption_text={'c5': cues[5].text},
                 cue_statuses={'c8': 'done'}, current_issue_decisions={'reviewed:c9': {'status': 'resolved'}},
                 term_word_overrides={'c0': {'words': ['A', 'B'], 'text': 'A B 0'}})
    meta = dict(language={'code': 'zh'}, translations={'c0': 'A translation', 'c1': 'A human', 'c10': 'A legacy'},
                translation_records=dict(version=1, target='en', records=recs, history=[]))
    p = SubtitleProject(StudioMedia(path=str(tmp_path / 'source.mp4'), duration_ms=25500),
                        cues=cues, generation_metadata=meta, studio_state=state,
                        asr_evidence={'clip': {'raw': 'A', 'words': [{'text': 'A', 'end_ms': 100}]}})
    stack = QUndoStack()
    session = SimpleNamespace(project=p, undo_stack=stack)
    yield SimpleNamespace(session=session, timeline=SimpleNamespace(locked_speakers=set()),
                          selected_cue_ids=lambda: ['c0', 'c2', 'c3', 'c5'], _changed=lambda: None)
    stack.clear()
    app.processEvents()


RULES = (Rule('literal', 'A', 'B'), Rule('literal', 'B', 'C'))


def finished(page, rules=RULES, **options):
    run = Preview(page, rules, **options)
    timeout = perf_counter() + 5
    while run.pump(page):
        assert perf_counter() < timeout
        sleep(.001)
    run.worker.join(1)
    assert not run.worker.is_alive()
    return run


def test_combined_filters_use_intersections_and_no_stored_aliasing(page):
    project = page.session.project
    scope = Scope(layer='both', selected=selection(page), start_ms=1299, end_ms=6000,
                  speaker='s0', language='en', track='translation-records:en', state='automatic')
    run = finished(page, scope=scope)
    assert run.can_apply and run.included == run.accepted == 1
    assert run.rows[0].line.target.storage == 'translation'
    assert run.rows[0].result.after == 'B translation'
    assert not adopt(page, run)
    assert project.generation_metadata['translations']['c0'] == 'A translation'
    assert not page.session.undo_stack.count()
    assert not finished(page, scope=Scope(start_ms=1300, end_ms=2000)).included
    with pytest.raises(ValueError):
        Scope(selected=frozenset())
    with pytest.raises(ValueError):
        Scope(start_ms=50, end_ms=49)


def test_check_exceptions_skip_locked_manual_confirmed_and_entirely_blank(page):
    p = page.session.project
    page.timeline.locked_speakers.add('s1')
    preview = finished(page, scope=Scope(layer='both'))
    skipped = {(r.line.target.cue_id, r.line.target.layer): r.result.reason for r in preview.rows if not r.allowed}
    for k, word in [(3, '锁定'), (4, '校对'), (5, '锁定'), (6, '改动'), (7, '锁定'), (8, '校对'), (9, '锁定')]:
        assert word in skipped[f'c{k}', 'original']
    assert '清空' in skipped['c2', 'translation'] and '旧版' in skipped['c10', 'translation']
    assert {r.line.target.cue_id for r in preview.selected()} == {'c0', 'c2', 'c10'}
    page.timeline.locked_speakers = {'translation'}
    run = finished(page, scope=Scope(layer='translation'))
    assert run.skipped == 4 and not run.can_apply
    assert p.cues[0].text == 'A B 0'


def test_one_transaction_filtered_subset_reversible_protected_evidence_and_legacy(page):
    p = page.session.project
    before = copy.deepcopy(p.generation_metadata)
    refs = copy.deepcopy(p.asr_evidence)
    words = copy.deepcopy(p.studio_state['term_word_overrides'])
    rows = [(c.text, c.original_text, c.start_ms, c.end_ms, c.speaker_id, list(c.evidence_refs)) for c in p.cues]
    run = finished(page, scope=Scope(layer='both'))
    assert run.complete and not run.error
    assert run.changed == 6 and run.accepted == 6
    run.choose(next(i for i, r in enumerate(run.rows) if r.line.target.cue_id == 'c2' and r.allowed), False)
    assert adopt(page, run, confirmed=True) == 5
    stack = page.session.undo_stack
    assert stack.count() == 1 and stack.index() == 1
    assert p.cues[0].text == 'B C 0' and p.cues[2].text == 'A B 2'
    assert p.generation_metadata['translations']['c0'] == 'B translation'
    after = p.generation_metadata['translation_records']['records']
    assert after['c0']['origin'] == 'manual' and after['c0']['previous'][0]['text'] == 'A translation'
    assert after['c0']['source_text'] == 'B C 0'
    for k in ['c1', 'c2']:
        assert after[k] == before['translation_records']['records'][k]
    assert 'c10' not in after and p.generation_metadata['translations']['c10'] == 'A legacy'
    assert rows == [(orig[0], c.original_text, c.start_ms, c.end_ms, c.speaker_id, c.evidence_refs)
                    for c, orig in zip(p.cues, rows)]
    assert p.asr_evidence == refs and p.studio_state['term_word_overrides'] == words
    assert not run.can_apply
    stack.undo()
    assert [c.text for c in p.cues] == [r[0] for r in rows]
    assert p.generation_metadata == before and p.asr_evidence == refs
    stack.redo()
    assert p.cues[0].text == 'B C 0' and p.generation_metadata['translations']['c0'] == 'B translation'
    assert p.asr_evidence == refs and p.studio_state['term_word_overrides'] == words


@pytest.mark.parametrize('change', ['text', 'unselected', 'switch', 'status', 'lock', 'layer', 'manual',
                                    'selection', 'relink', 'draft', 'wave'])
def test_outdated_batch_is_rejected_together_even_without_revision(page, change):
    p = page.session.project
    run = finished(page, scope=Scope(layer='both', selected=selection(page)))
    if change == 'text':
        p.cues[2].text = 'more recent'
    elif change == 'unselected':
        p.cues[11].text = 'outside'
    elif change == 'switch':
        other = copy.deepcopy(p)
        page.session.project = other
    elif change == 'status':
        p.studio_state['review_confirmations']['c2'] = 'done'
    elif change == 'lock':
        page.timeline.locked_speakers.add('s0')
    elif change == 'layer':
        page.timeline.locked_speakers.add('translation')
    elif change == 'manual':
        p.generation_metadata['translation_records']['records']['c0']['origin'] = 'manual'
    elif change == 'selection':
        page.selected_cue_ids = lambda: ['c0']
    elif change == 'relink':
        p.media.path = 'relinked'
    elif change == 'draft':
        page._caption_draft = object()
    elif change == 'wave':
        p.cues[0].start_ms = 77
    with pytest.raises(ValueError):
        adopt(page, run, confirmed=True)
    assert page.session.undo_stack.count() == 0
    assert page.session.project.cues[0].text == p.cues[0].text == 'A B 0'
    assert p.generation_metadata['translations']['c0'] == 'A translation'


def test_fault_during_write_no_partial_text_no_phantom_step(page, monkeypatch):
    from twobyteasr.timeline import studio_commands

    p = page.session.project
    run = finished(page)
    old = [c.text for c in p.cues]
    original = studio_commands._commit_mutation

    def inject(*args, **kwargs):
        mutate = kwargs['mutate']

        def fail():
            mutate()
            raise RuntimeError('injected inside transaction')

        return original(*args, **dict(kwargs, mutate=fail))

    monkeypatch.setattr(studio_commands, '_commit_mutation', inject)
    with pytest.raises(ValueError, match='injected'):
        adopt(page, run, confirmed=True)
    assert old == [c.text for c in p.cues] and page.session.undo_stack.count() == 0


def test_solo_disabled_preview_sample_and_cancel_have_no_implicit_authority(page):
    run = finished(page, sample=2)
    assert run.tried == 2 and run.complete and not run.can_apply
    with pytest.raises(ValueError):
        adopt(page, run, confirmed=True)
    one = finished(page, rules=(Rule('literal', 'A', 'X', False), RULES[1]), solo=1)
    assert one.rows[0].result.after == 'X B 0'
    bad = finished(page, rules=(Rule('regex', '('),))
    assert bad.invalid_rule == 1 and not bad.can_apply
    pending = Preview(page, RULES)
    pending.pump(page)
    pending.cancel()
    pending.worker.join(1)
    assert not pending.worker.is_alive() and not pending.can_apply and not pending.pump(page)
    assert not page.session.undo_stack.count()


@pytest.mark.parametrize('field', ['manual_caption_text', 'review_confirmations', 'current_issue_decisions'])
def test_same_published_caption_root_new_confirmation_never_reuses_prior_preview(page, field):
    from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
    from twobyteasr.projects.document_read import published_root, read_records_only

    p = page.session.project
    p.validate()
    own_loaded_project(p)
    bind_studio_reader(p)
    before = published_root(p)
    assert before is not None
    first = finished(page)
    assert first.can_apply and published_root(p) is before
    p.studio_state.setdefault(field, {})['reviewed:c0' if field == 'current_issue_decisions' else 'c0'] = 'checked'
    assert published_root(p) is before
    again = finished(page, cached=first)
    assert not again.reused
    assert not any(c.line.target.cue_id == 'c0' for c in again.selected())
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, first, confirmed=True)
    assert next(iter(read_records_only(p))).text == 'A B 0'
    assert not page.session.undo_stack.count()


@pytest.mark.parametrize('patch', [{'source_sha': 'older'}, {'status': 'failed'}, {'split_estimate': True},
                                   {'merge_missing': True}, {'merge_stale': True}])
def test_stale_translation_not_revived_as_manual_by_a_format_rule(page, patch):
    p = page.session.project
    p.generation_metadata['translation_records']['records']['c0'].update(patch)
    run = finished(page, scope=Scope(layer='translation'))
    assert not run.can_apply and run.rows[0].line.state == 'outdated'


def test_language_choices_from_mixed_record_targets(page):
    p = page.session.project
    p.generation_metadata['translation_records']['records']['c0']['target'] = 'ja'
    run = finished(page)
    assert 'ja' in run.source.languages
    assert 'translation-records:ja' in run.source.track_names
    assert 's0' in run.source.speakers


def test_disabled_rule_and_recalculation_do_not_recheck_exclusions(page):
    first = finished(page)
    first.choose(0, False)
    assert first.rows[0].line.target.cue_id == 'c0'
    second = finished(page, rules=[Rule('literal', 'A', 'Y')], cached=first)
    assert second.excluded == {0} and second.rows[0].result.after == 'Y B 0'
    second.choose(0, True)
    assert not finished(page, cached=second).excluded


def test_translation_selection_uses_its_actual_lane_not_last_source_selection(page):
    page.timeline.active_subtitle_layer = 'translation'
    page.timeline.translation_selected_ids = {'c0'}
    page.selected_cue_ids = lambda: ['c1']
    assert selection(page) == frozenset({'c0'})
    run = finished(page, scope=Scope(layer='translation', selected=selection(page)))
    assert run.accepted == 1
    page.timeline.translation_selected_ids = {'c2'}
    with pytest.raises(ValueError, match='选区'):
        adopt(page, run, confirmed=True)
    assert not page.session.undo_stack.count()


def test_legacy_text_does_not_generate_a_phantom_translation_migration(page):
    from twobyteasr.subtitle_rules.subtitle_translation import MAX_HISTORY

    p = page.session.project
    history = [{'kind': 'old', 'n': i} for i in range(MAX_HISTORY)]
    p.generation_metadata['translation_records']['history'] = copy.deepcopy(history)
    run = finished(page, scope=Scope(layer='translation'))
    assert adopt(page, run, confirmed=True) == 1
    after = p.generation_metadata['translation_records']
    assert after['history'][:-1] == history[1:]
    assert after['history'][-1]['kind'] == 'manual_batch'
    assert 'c10' not in after['records'] and p.generation_metadata['translations']['c10'] == 'A legacy'
    page.session.undo_stack.undo()
    assert p.generation_metadata['translation_records']['history'] == history


def test_dependent_translation_cannot_relabel_stale_neighbour_as_human(page):
    from twobyteasr.subtitle_rules import subtitle_translation as st

    p = page.session.project
    record = p.generation_metadata['translation_records']['records']['c0']
    record.update(source_context_identity='saved-context', source_neighbours={'c11': st.source_sha('旧旁白')})
    assert st.statuses(p)['c0'] == st.NEEDS_UPDATE
    run = finished(page, scope=Scope(layer='translation'))
    assert not run.can_apply and '邻句' in run.rows[0].result.reason
    record['source_neighbours'] = {'c11': st.source_sha(p.cues[11].text)}
    assert finished(page, scope=Scope(layer='translation')).can_apply


def test_terminology_change_fences_a_ready_batch(page):
    from twobyteasr.subtitle_rules import subtitle_translation as st

    p = page.session.project
    run = finished(page, scope=Scope(layer='translation'))
    p.generation_metadata['translation_glossary'] = [['A B', 'Galatea']]
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, run, confirmed=True)
    assert st.statuses(p)['c0'] == st.NEEDS_UPDATE
    run = finished(page, scope=Scope(layer='translation'))
    assert not run.can_apply and '术语' in run.rows[0].result.reason


def test_plain_name_edits_keep_hidden_punctuation_while_punctuation_rules_are_explicit(page):
    from twobyteasr.subtitle_rules.punctuation_style import cue_verbatim, translation_verbatim

    p = page.session.project
    cue = p.cues[0]
    cue.text = cue.original_text = 'A?'
    p.studio_state['punctuation'] = {'mode': 'none'}
    meta = p.generation_metadata
    meta['translations']['c0'] = 'A!'
    meta['translation_records']['records']['c0'] = _record('A!', cue.text, origin='ai', target='en')
    page.selected_cue_ids = lambda: ['c0']
    scope = Scope(layer='both', selected=selection(page))
    words = finished(page, rules=[Rule('name', 'A', 'B')], scope=scope)
    assert adopt(page, words, confirmed=True) == 2
    assert p.cues[0].text == 'B?' and not cue_verbatim(p.studio_state, p.cues[0])
    assert not translation_verbatim(p.studio_state, p.generation_metadata, 'c0')
    page.session.undo_stack.undo()
    punctuation = finished(page, rules=[Rule('zh')], scope=scope)
    assert adopt(page, punctuation, confirmed=True) == 2
    assert p.cues[0].text == 'A？' and cue_verbatim(p.studio_state, p.cues[0])
    assert translation_verbatim(p.studio_state, p.generation_metadata, 'c0')


def test_legacy_track_locks_and_materialized_translations_match_writer_permissions(page):
    p = page.session.project
    pending = finished(page)
    p.studio_state['subtitle_track_locks'] = ['s0', 'translation']
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, pending, confirmed=True)
    p.cues[11].transform['_language_materialized'] = 'translation'
    p.cues[1].id = 'c1#tr'
    run = finished(page, scope=Scope(layer='both'))
    assert run.rows[0].line.state == 'locked'
    assert all(change.line.state == 'locked' for change in run.rows if change.line.target.layer == 'translation')
    assert not run.can_apply
    p.studio_state['subtitle_track_locks'] = []
    run = finished(page)
    assert not any(c.line.target.cue_id in ('c1#tr', 'c11') for c in run.selected())


@pytest.mark.parametrize('edit', ['duration', 'pool', 'evidence', 'words', 'refs', 'original',
                                  'bound_pool', 'bound_evidence', 'previously_lent_evidence'])
def test_unversioned_media_and_evidence_changes_retire_the_entire_batch(page, edit):
    from twobyteasr.projects.document_read import read_records_only, published_root
    from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader

    p = page.session.project
    p.validate()
    if edit.startswith('bound_') or edit == 'previously_lent_evidence':
        own_loaded_project(p)
        bind_studio_reader(p)
        assert published_root(p) is not None
    raw = p.asr_evidence['clip'] if edit == 'previously_lent_evidence' else None
    run = finished(page, scope=Scope(layer='both'))
    assert run.can_apply
    if edit == 'duration':
        p.media.duration_ms += 30
    elif edit.endswith('pool'):
        p.media_pool[0].canonical_source = 'new source'
    elif edit.endswith('evidence'):
        (raw or p.asr_evidence['clip'])['words'][0]['end_ms'] += 1
    elif edit == 'words':
        p.studio_state['term_word_overrides']['c0']['words'].append('more')
    elif edit == 'refs':
        p.cues[11].evidence_refs.append('second clip')
    elif edit == 'original':
        p.cues[0].original_text = ''
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, run, confirmed=True)
    assert not page.session.undo_stack.count()
    assert next(iter(read_records_only(p))).text == 'A B 0'


def test_external_evidence_is_not_loaded_for_a_preview_and_manifest_change_is_stale(page, tmp_path, monkeypatch):
    from twobyteasr.projects import recognition_evidence_store as store

    p = page.session.project
    p._external_asr = (tmp_path, {'sha256': 'first'})
    monkeypatch.setattr(store, 'read_field', lambda *_: pytest.fail('preview read external evidence'))
    run = finished(page)
    assert run.can_apply
    p._external_asr[1]['sha256'] = 'new'
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, run, confirmed=True)
    assert not page.session.undo_stack.count()
    assert p.cues[0].text == 'A B 0'


def test_late_unversioned_edit_before_first_slice_requires_another_preview(page):
    p = page.session.project
    run = Preview(page, RULES)
    p.cues[-1].text = 'A new original'
    until = perf_counter() + 3
    while run.pump(page):
        assert perf_counter() < until
        sleep(.003)
    assert run.can_apply
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, run, confirmed=True)
    assert not page.session.undo_stack.count()
    assert p.cues[-1].text == 'A new original'


@pytest.mark.parametrize('edit', ['words', 'word_base_words', 'translated_before_scan', 'previous_after_scan',
                                  'state_before_scan', 'display_after_scan'])
def test_legacy_aliases_of_receipts_and_translation_records_cannot_reuse_authority(page, edit):
    p = page.session.project
    receipt = {'source_cue_id': 'c0', 'words': [{'text': 'A', 'end_ms': 103}],
               'word_base_words': [{'text': 'A', 'end_ms': 103}]}
    p.studio_state['caption_timeline'] = {'instances': {'c0': receipt}}
    metadata = p.generation_metadata
    record = metadata['translation_records']['records']['c0']
    run = Preview(page, RULES, scope=Scope(layer='both'))
    if edit == 'translated_before_scan':
        record['text'] = metadata['translations']['c0'] = 'A newer translation'
    if edit == 'state_before_scan':
        p.studio_state['cue_statuses']['c11'] = 'done'
    until = perf_counter() + 3
    while run.pump(page):
        assert perf_counter() < until
        sleep(.003)
    assert run.can_apply
    if edit in ('words', 'word_base_words'):
        receipt[edit][0]['end_ms'] += 12
    if edit == 'previous_after_scan':
        record['previous'].append({'origin': 'manual', 'text': 'previous owner'})
    if edit == 'display_after_scan':
        p.cues[0].appearance_override['font_size'] = 54
    before = copy.deepcopy((p.cues, p.studio_state, metadata))
    with pytest.raises(ValueError, match='重新预览'):
        adopt(page, run, confirmed=True)
    assert not page.session.undo_stack.count()
    assert (p.cues, p.studio_state, metadata) == before
