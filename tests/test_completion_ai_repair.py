"""兔白处理 on the completion page (2026-11-21, design 乙1): routing, fixes on a
copy, byte-exact backup/restore, single-change undo and cancellation."""
import hashlib
import json
import wave
from types import SimpleNamespace

import pytest

from twobyteasr.app import completion_ai_repair as repair
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                                load_project, save_project)
from twobyteasr.recognition import speech_coverage as coverage
from twobyteasr.recognition.current_review import current_review
from twobyteasr.recognition.speech_recovery_project import project_ranges


def _project():
    p = SubtitleProject(StudioMedia('fixture.wav', duration_ms=60000), speakers=[StudioSpeaker('s')])
    p.cues = [
        StudioCue('short', 1000, 1200, '好的', speaker_id='s'),                       # 0.2 s, room after
        StudioCue('boxed-prev', 2000, 2960, '前面那条字幕', speaker_id='s'),
        StudioCue('boxed', 3000, 3300, '对对', speaker_id='s'),                        # boxed in
        StudioCue('boxed-next', 3340, 5000, '后面那条字幕', speaker_id='s'),
        StudioCue('fast', 8000, 9000, '这一条字幕的字非常非常多读不完', speaker_id='s'),  # room after
        StudioCue('text', 14000, 16000, '我们去打末影龙', speaker_id='s'),
        StudioCue('tail', 30000, 32000, '最后一条字幕', speaker_id='s'),
    ]
    p.generation_metadata['language'] = {'code': 'zh'}
    p.generation_metadata['speaker_recovery'] = {'roles': {'s': 'unconfirmed'}}
    state = coverage.make_state([dict(start=20, end=22), dict(start=24, end=26), dict(start=40, end=42)],
                                [], duration=60)
    p.generation_metadata[coverage.KEY] = state
    report = dict(job_id='job', status='success', review_items=[
        dict(category='多模型争议', severity='review', cue_id='text', text='我们去打末影龙', timestamp=14.0),
        dict(category='说话人需要确认', severity='review', cue_id='tail', text='最后一条字幕', timestamp=30.0)])
    return p, report


@pytest.fixture
def saved(tmp_path, monkeypatch):
    p, report = _project()
    path = save_project(p, tmp_path / 'task.2byteproj')
    monkeypatch.setattr(repair, 'text_ai_ready', lambda settings, stage='polish': True)
    monkeypatch.setattr(repair, 'speech_backends', lambda settings: [('local', '本机测试模型')])
    monkeypatch.setattr(repair, '_clip', _sound)
    monkeypatch.setattr(repair, 'backup_root', lambda: tmp_path / 'backups')
    from twobyteasr.subtitle_rules import studio_qc
    monkeypatch.setattr(studio_qc, 'review_candidates', lambda project, cue: (
        studio_qc.QCCandidate(cue.text, ('current',)), studio_qc.QCCandidate('我们去打末影龙', ('moss',)),
        studio_qc.QCCandidate('我们去打末地龙', ('firered',))) if cue.id == 'text' else ())
    return path, report


def _sound(runner, project, start_ms, end_ms, path, speaker_id=None):
    """A clip loud enough to count as sound."""
    with wave.open(str(path), 'wb') as out:
        out.setparams((1, 2, 16000, 0, 'NONE', ''))
        out.writeframes(b'\x00\x10\x00\xf0' * ((end_ms - start_ms) * 8))


def _hearing(*texts):
    """A recognizer that answers the stretches in the order they lie on the tape."""
    rest = list(texts)

    def transcribe(clip, regions, backend):
        assert backend == 'local'
        with wave.open(str(clip), 'rb') as tape:       # every stretch really lies on the one file
            assert tape.getframerate() == 16000 and tape.getnframes() >= regions[-1]['end'] * 16000 - 1
        transcribe.runs += 1
        return [dict(region, text=rest.pop(0)) for region in regions]
    transcribe.runs = 0
    return transcribe


def _cue(result, key):
    return next(c for c in result.project.cues if c.id == key)


def _ask(answers):
    calls = []

    def ask(system, payload, *, stage, max_tokens, cancelled):
        calls.append(payload)
        items = payload['items']
        if 'candidates' in items[0]:
            return json.dumps({'results': [dict(id=row['id'], choice=answers.get('text', -1)) for row in items]})
        return json.dumps({'results': [dict(id=row['id'], **answers['speech'](row)) for row in items]})
    ask.calls = calls
    return ask


def _plan(path, report):
    return repair.plan_repair(load_project(path), report, path, settings={'models': {}})


def test_plan_routes_each_item_kind_and_estimates_without_requests_for_local_fixes(saved):
    path, report = saved
    plan = _plan(path, report)
    counts = {item.key: item.count for item in plan.categories}
    assert counts['short'] == 2 and counts['fast'] == 1 and counts['text'] == 1
    assert counts['speech'] == 3 and counts['speaker'] == 1
    assert not plan.category('speaker').automatic
    local = plan.estimate({'short', 'fast'})
    assert local.requests == 0 and local.cost_text() == '不花钱'
    assert plan.estimate().requests >= 2


def test_local_timing_extends_into_free_space_and_borrows_from_a_long_neighbour(saved):
    path, report = saved
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'short', 'fast'})
    cues = {cue.id: cue for cue in result.project.cues}
    assert cues['short'].end_ms - cues['short'].start_ms >= 600
    assert cues['fast'].end_ms > 9000 and cues['fast'].end_ms <= cues['text'].start_ms - repair.GAP_MS
    # No room on either side: the next caption, long on screen, starts a little later instead.
    assert cues['boxed'].end_ms - cues['boxed'].start_ms == 600       # a little from each side
    assert cues['boxed-prev'].end_ms <= cues['boxed'].start_ms and cues['boxed'].end_ms <= cues['boxed-next'].start_ms
    assert 3340 < cues['boxed-next'].start_ms <= 3340 + repair.BORROW_MS and cues['boxed-next'].end_ms == 5000
    assert cues['boxed-prev'].text == '前面那条字幕' and cues['boxed-next'].text == '后面那条字幕'
    short = result.categories['short']
    assert short.fixed == 2 and short.left == 0
    assert result.requests == 0
    # The copy changed; the file did not.
    assert load_project(path).cues[0].end_ms == 1200


def test_text_choice_writes_only_a_listed_reading_and_kept_items_leave_the_list(saved):
    path, report = saved
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'text'}, ask=_ask({'text': 0}), transcribe=_hearing('嗯'))
    assert _cue(result, 'text').text == '我们去打末地龙'
    record = repair.commit_repair(plan, result)
    reopened = load_project(path)
    assert not [row for row in current_review(reopened, report)['items'] if row['category'] == '多模型争议']
    assert record['categories']['text']['fixed'] == 1


def test_text_answer_outside_the_candidates_is_left_for_a_person(saved):
    path, report = saved
    result = repair.run_repair(_plan(path, report), {'text'}, ask=_ask({'text': 7}), transcribe=_hearing(''))
    assert next(c for c in result.project.cues if c.id == 'text').text == '我们去打末影龙'
    assert result.categories['text'].left == 1


def test_speech_heard_again_inserts_real_lines_and_records_non_speech(saved):
    path, report = saved
    plan = _plan(path, report)
    transcribe = _hearing('这里有一句真台词', '', '谢谢观看')
    ask = _ask({'speech': lambda row: dict(verdict='speech', text=row['heard'])})
    result = repair.run_repair(plan, {'speech'}, ask=ask, transcribe=transcribe)
    assert transcribe.runs == 1                # one recognition for all three gaps
    speech = result.categories['speech']
    assert speech.fixed == 3 and speech.left == 0
    inserted = [c for c in result.project.cues if c.id.startswith('ai-')]
    assert [c.text for c in inserted] == ['这里有一句真台词']
    assert 20000 <= inserted[0].start_ms < inserted[0].end_ms <= 22000
    # Only the real line went to the text AI; empty and 谢谢观看 were decided locally.
    assert len(ask.calls) == 1 and len(ask.calls[0]['items']) == 1
    repair.commit_repair(plan, result)
    assert not project_ranges(load_project(path))


def test_backup_restores_the_exact_original_bytes(saved):
    path, report = saved
    original = path.read_bytes()
    plan = _plan(path, report)
    record = repair.commit_repair(plan, repair.run_repair(plan, {'short', 'fast'}))
    assert path.read_bytes() != original
    loaded = repair.read_record(path)
    assert loaded and not repair.edited_since(loaded)
    repair.restore_before_repair(loaded)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == hashlib.sha256(original).hexdigest()
    assert record['backup_sha256'] == hashlib.sha256(original).hexdigest()


def test_failed_undo_record_write_does_not_replace_project(saved, monkeypatch):
    path, report = saved
    before = path.read_bytes()
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'short'})

    def fail_record(*args):
        raise OSError('storage unavailable')

    monkeypatch.setattr(repair, '_write_record', fail_record)
    with pytest.raises(OSError, match='storage unavailable'):
        repair.commit_repair(plan, result)
    assert path.read_bytes() == before


def test_unmapped_transcription_keeps_review_ranges(saved):
    path, report = saved
    result = repair.run_repair(_plan(path, report), {'speech'}, ask=_ask({}),
                               transcribe=lambda clip, regions, backend: [dict(text='unmapped')])
    assert result.categories['speech'].fixed == 0
    assert result.categories['speech'].left == 3
    assert len({row['id'] for row in project_ranges(result.project)}) == 3


def test_partial_undo_keeps_full_restore_warning_after_an_unrelated_edit(saved):
    path, report = saved
    plan = _plan(path, report)
    repair.commit_repair(plan, repair.run_repair(plan, {'short'}))
    project = load_project(path)
    project.cues[-1].text = '后来手动改的字幕'
    save_project(project, path)
    record = repair.read_record(path)
    assert repair.set_change_undone(record, record['changes'][0]['change_id'], True)
    assert load_project(path).cues[-1].text == '后来手动改的字幕'
    assert repair.edited_since(repair.read_record(path))


def test_completion_repair_does_not_write_behind_open_editor(saved):
    from types import SimpleNamespace
    from PySide6.QtCore import QObject
    from twobyteasr.app.completion_ai_repair_ui import RepairController

    path, report = saved

    class Window(QObject):
        def built_page(self, name):
            return SimpleNamespace(project_path=path)

    window = Window()
    controller = RepairController(window)
    controller.plan = _plan(path, report)
    assert controller.blocked_reason()


def test_single_change_undo_and_redo_respect_later_edits(saved):
    path, report = saved
    plan = _plan(path, report)
    repair.commit_repair(plan, repair.run_repair(plan, {'short'}))
    record = repair.read_record(path)
    change = next(row for row in record['changes'] if row['category'] == 'short')
    assert repair.set_change_undone(record, change['change_id'], True)
    assert load_project(path).cues[0].end_ms == 1200
    assert repair.set_change_undone(record, change['change_id'], False)
    assert load_project(path).cues[0].end_ms > 1200
    # A caption edited after 兔白 is never overwritten by an undo.
    project = load_project(path)
    project.cues[0].text = '人工改过'
    save_project(project, path)
    assert not repair.set_change_undone(repair.read_record(path), change['change_id'], True)
    assert load_project(path).cues[0].text == '人工改过'


def test_speech_decision_undo_brings_the_range_back(saved):
    path, report = saved
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'speech'}, ask=_ask({}), transcribe=_hearing('', '', ''))
    repair.commit_repair(plan, result)
    assert not project_ranges(load_project(path))
    record = repair.read_record(path)
    first = record['changes'][0]
    assert repair.set_change_undone(record, first['change_id'], True)
    assert len({row['id'] for row in project_ranges(load_project(path))}) == 1


def test_cancel_writes_nothing_and_a_changed_file_is_not_overwritten(saved):
    path, report = saved
    original = path.read_bytes()
    plan = _plan(path, report)
    with pytest.raises(repair.RepairCancelled):
        repair.run_repair(plan, {'short', 'fast'}, cancelled=lambda: True)
    assert path.read_bytes() == original
    result = repair.run_repair(plan, {'short'})
    project = load_project(path)
    project.cues[-1].text = '处理期间在工作台改的'
    save_project(project, path)
    with pytest.raises(ValueError):
        repair.commit_repair(plan, result)
    assert load_project(path).cues[-1].text == '处理期间在工作台改的'


def test_stage_proposals_are_written_directly(saved, monkeypatch):
    path, report = saved
    project = load_project(path)
    unit = dict(key='job:polish:1', job_id='job', project_id=str(project.project_id), stage='polish',
                status='failed', retryable=True, cue_ids=['tail'], original_ids=['1'],
                input=dict(parts=[]))
    plan = repair.plan_repair(project, report, path, settings={'models': {}})
    from twobyteasr.app.completion_ai_repair import Category
    plan.categories.insert(0, Category('stage', rows=[unit]))

    def execute(project, report, unit, cancelled):
        return dict(unit, status='proposals_pending', proposals=[dict(
            cue_id='tail', start_ms=30000, original='最后一条字幕', replacement='最后一条字幕！', span=(0, 6))],
            pending_projection=[])
    result = repair.run_repair(plan, {'stage'}, stage_execute=execute)
    assert next(c for c in result.project.cues if c.id == 'tail').text == '最后一条字幕！'
    assert result.categories['stage'].fixed == 1
    ledger = result.project.generation_metadata['processing_recovery']['units']['job:polish:1']
    assert ledger['status'] == 'applied'


def _rejected_fixture(tmp_path, monkeypatch):
    """Two refused AI edits on one caption; only one has a second source."""
    p, report = _project()
    p.cues.append(StudioCue('seg', 44000, 47000, '接破命运的少雨天', speaker_id='s', evidence_refs=['segment:9']))
    p.asr_evidence['segment:9'] = dict(start_ms=44000, end_ms=47000, text='接破命运的少雨天',
        caption_arbitration={'processing_identity': {'polish_record_id': 77}})
    report['events'] = [dict(event='terminology_polish_final', cue_id=77, details=dict(rejected_edits=[
        dict(**{'from': '接破命运', 'to': '揭破秘密'}, start=0, end=4, rule_id='whole_sentence_safety'),
        dict(**{'from': '少雨', 'to': '少有'}, start=5, end=7, rule_id='local_difference_without_two_sources'),
        dict(**{'from': '不存在', 'to': '别的'}, start=0, end=3, rule_id='source_quote_not_found')]))]
    path = save_project(p, tmp_path / 'rejected.2byteproj')
    from twobyteasr.subtitle_rules import studio_qc
    monkeypatch.setattr(studio_qc, 'review_candidates', lambda project, cue: (
        studio_qc.QCCandidate('揭破秘密的少雨天', ('firered',)),) if cue.id == 'seg' else ())
    return path, report


def test_rejected_suggestions_apply_only_with_a_second_source(saved, tmp_path, monkeypatch):
    path, report = _rejected_fixture(tmp_path, monkeypatch)
    plan = _plan(path, report)
    rows = plan.category('rejected').rows
    assert [(row['source'], row['target']) for row in rows] == [('接破命运', '揭破秘密'), ('少雨', '少有')]

    def ask(system, payload, *, stage, max_tokens, cancelled):
        assert all('reason' in row and 'target' in row for row in payload['items'])
        return json.dumps({'results': [dict(id=row['id'], decision='apply') for row in payload['items']]})
    result = repair.run_repair(plan, {'rejected'}, ask=ask, transcribe=_hearing('嗯'))
    seg = next(c for c in result.project.cues if c.id == 'seg')
    # 揭破秘密 has FireRed's reading behind it; 少有 has only the AI.
    assert seg.text == '揭破秘密的少雨天'
    done = result.categories['rejected']
    assert done.fixed == 1 and done.left == 1 and '只有 AI' in done.reasons[0][1]
    repair.commit_repair(plan, result)
    # 少有 was tried and stays for a person; it is not offered as something she can fix again.
    again = repair.plan_repair(load_project(path), report, path, settings={'models': {}})
    assert again.category('rejected').seen == 1 and not again.category('rejected').automatic
    assert [row['target'] for row in repair.rejected_rows(load_project(path), report)] == ['少有']
    record = repair.read_record(path)
    change = next(row for row in record['changes'] if row['category'] == 'rejected')
    assert repair.set_change_undone(record, change['change_id'], True)
    reopened = load_project(path)
    assert next(c for c in reopened.cues if c.id == 'seg').text == '接破命运的少雨天'
    assert len(repair.rejected_rows(reopened, report)) == 2


def test_rejected_keep_is_remembered_without_touching_text(saved, tmp_path, monkeypatch):
    path, report = _rejected_fixture(tmp_path, monkeypatch)
    plan = _plan(path, report)
    ask = lambda system, payload, **_: json.dumps({'results': [dict(id=row['id'], decision='keep')
                                                               for row in payload['items']]})
    result = repair.run_repair(plan, {'rejected'}, ask=ask, transcribe=_hearing('嗯'))
    assert next(c for c in result.project.cues if c.id == 'seg').text == '接破命运的少雨天'
    assert result.categories['rejected'].fixed == 2
    repair.commit_repair(plan, result)
    reopened = load_project(path)
    assert not repair.rejected_rows(reopened, report)
    assert repair.handled_rejected_count(reopened, report) == 2
    assert repair.handled_rejected_count(reopened, {'events': []}) == 0


def test_rejected_current_text_and_partial_glossary_match_do_not_count(saved, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.subtitle_rules import studio_qc

    path, report = _rejected_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(studio_qc, 'review_candidates', lambda project, cue: (
        studio_qc.QCCandidate('接破命运的少雨天（少有）', ('Current',)),
        studio_qc.QCCandidate('少有', ('FireRed',), context_only=True),
    ))
    monkeypatch.setattr(studio_qc, 'terminology_from_project', lambda project: (
        SimpleNamespace(canonical='少有的日子'),
    ))

    def ask(system, payload, **kwargs):
        return json.dumps({'results': [dict(id=row['id'], decision='apply') for row in payload['items']]})

    result = repair.run_repair(_plan(path, report), {'rejected'}, ask=ask, transcribe=_hearing(''))
    assert result.categories['rejected'].fixed == 0
    assert result.categories['rejected'].left == 2
    assert next(c.text for c in result.project.cues if c.id == 'seg') == '接破命运的少雨天'


def test_covered_speech_and_partial_holes_never_overlay_captions(saved, monkeypatch):
    path, report = saved
    project = load_project(path)
    state = project.generation_metadata[coverage.KEY]
    state['gaps'] = [dict(state['gaps'][0], id='covered', start=14, end=16, remaining_ranges=[[14, 16]],
                          reason='downstream_text_loss', text_evidence=[dict(raw_text='我们去打 末影龙')]),
                     dict(state['gaps'][1], start=13, end=17, remaining_ranges=[[13, 17]])]
    save_project(project, path)
    plan = _plan(path, report)
    ranges = plan.category('speech').rows
    assert [(r['timeline_start_ms'], r['timeline_end_ms']) for r in ranges] == [(13000, 14000), (16000, 17000)]
    # A stale overlapping request can coexist with the current plan.
    ranges.append(dict(ranges[0], id='stale'))
    ask = _ask({'speech': lambda row: dict(verdict='speech', text=row['heard'])})
    result = repair.run_repair(plan, {'speech'}, ask=ask,
                               transcribe=_hearing('补充台词', '补充台词', '补充台词'))
    added = [c for c in result.project.cues if c.id.startswith('ai-')]
    assert len(added) == 2
    assert all(all(c is other or c.end_ms <= other.start_ms or other.end_ms <= c.start_ms
                   for other in result.project.cues) for c in added)
    assert all(row['overlapping'] == ['我们去打末影龙'] for call in ask.calls for row in call['items'])
    changes = result.categories['speech'].changes
    assert len(changes) == 1 and len(changes[0].after) == 2
    repair.commit_repair(plan, result)
    assert repair.set_change_undone(repair.read_record(path), changes[0].change_id, True)
    assert not any(c.id.startswith('ai-') for c in load_project(path).cues)
    assert _plan(path, report).category('speech').count == 2
    assert repair._speech_local_verdict('一起出发', None, None, [
        StudioCue('a', 0, 500, '我们一起'), StudioCue('b', 700, 1100, '出发吧')])[0] == 'covered'


def test_repair_rechecks_a_now_occupied_projected_range(saved, monkeypatch):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    path, report = saved
    project = load_project(path)
    # Trim ten seconds at the head. The caption at source 14s is now at 4s.
    media = project.media.path
    store_sequence(project, EditSequence(source_path=media, source_duration_ms=60000,
        segments=[VideoSegment('trim', media, 10000, 60000, 0, 50000)]))
    state = project.generation_metadata[coverage.KEY]
    state['gaps'] = [dict(state['gaps'][0], start=14, end=16, remaining_ranges=[[14, 16]],
                          reason='downstream_text_loss', text_evidence=[dict(text='我们去打末影龙')])]
    save_project(project, path)
    assert not project_ranges(project)
    plan = _plan(path, report)
    assert all(c.key != 'speech' for c in plan.categories)
    # Even a free 450ms tail must not trigger listening once the full
    # upstream sentence is already displayed during the parent interval.
    stale = repair.Category('speech', rows=[dict(state['gaps'][0], timeline_start_ms=6000, timeline_end_ms=6450,
                                                 context_start_ms=4000, context_end_ms=6450)])
    plan.categories.append(stale)
    def unexpected(*args, **kwargs):
        pytest.fail('a fully covered interval must never be sent for recognition')
    monkeypatch.setattr(repair, '_clip', unexpected)
    result = repair.run_repair(plan, {'speech'}, transcribe=unexpected, ask=unexpected)
    assert not result.categories['speech'].changes and not result.categories['speech'].error
    assert not any(c.id.startswith('ai-') for c in result.project.cues)


# ---------------------------------------------------------------- 2026-12-24: 「她基本上什么都修不了」

def _candidates(monkeypatch, table):
    from twobyteasr.subtitle_rules import studio_qc
    monkeypatch.setattr(studio_qc, 'review_candidates', lambda project, cue: tuple(
        studio_qc.QCCandidate(text, (who,)) for text, who in table.get(cue.id, ())))


def test_a_sentence_that_became_two_captions_is_settled_one_caption_at_a_time(saved, monkeypatch):
    path, report = saved
    project = load_project(path)
    project.cues.insert(-1, StudioCue('text2', 16100, 18000, '再去地域拿烈焰棒', speaker_id='s'))
    save_project(project, path)
    _candidates(monkeypatch, {'text': [('我们去打末影龙', 'moss')], 'text2': [('再去地狱拿烈焰棒', 'firered')]})
    plan = _plan(path, report)
    plan.category('text').rows = [dict(plan.category('text').rows[0], cue_ids=['text', 'text2'], issue_id='both')]
    asked = []

    def ask(system, payload, **_):
        asked.extend(payload['items'])
        return json.dumps({'results': [dict(id=row['id'], choice=0) for row in payload['items']]})
    result = repair.run_repair(plan, {'text'}, ask=ask, transcribe=_hearing('我们去打末影龙', '再去地狱拿烈焰棒'))
    assert _cue(result, 'text2').text == '再去地狱拿烈焰棒' and _cue(result, 'text').text == '我们去打末影龙'
    assert result.categories['text'].fixed == 1 and result.resolved_issue_ids == {'both'}
    # Two models hear the first caption as it stands: nobody has to be asked about it.
    assert [row['current'] for row in asked] == ['再去地域拿烈焰棒']
    assert asked[0]['heard_again'] == '再去地狱拿烈焰棒' and 'cue' not in asked[0]


def test_two_models_that_hear_the_same_settle_what_the_ai_cannot(saved):
    path, report = saved
    result = repair.run_repair(_plan(path, report), {'text'}, ask=_ask({'text': -2}), transcribe=_hearing('我们去打末地龙。'))
    assert _cue(result, 'text').text == '我们去打末地龙'
    assert '两个模型' in result.categories['text'].changes[0].note
    # Without the second voice it stays, and is not offered as something she can fix again.
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'text'}, ask=_ask({'text': -2}), transcribe=_hearing('听不清'))
    assert _cue(result, 'text').text == '我们去打末影龙' and result.categories['text'].left == 1
    repair.commit_repair(plan, result)
    again = _plan(path, report).category('text')
    assert again.count == 0 and again.seen == 1 and not again.automatic
    # An edit of the caption opens it again.
    project = load_project(path)
    next(c for c in project.cues if c.id == 'text').text = '我们去打末影人'
    save_project(project, path)
    assert _plan(path, report).category('text').count == 1


def test_a_composed_sentence_may_only_use_what_was_heard(saved, monkeypatch):
    path, report = saved
    _candidates(monkeypatch, {'text': [('我们快去打末影笼', 'moss'), ('他们去打末影龙吧', 'firered')]})

    def ask(text):
        return lambda system, payload, **_: json.dumps(
            {'results': [dict(id=row['id'], choice=-3, text=text) for row in payload['items']]})
    result = repair.run_repair(_plan(path, report), {'text'}, ask=ask('我们快去打末影龙吧'), transcribe=_hearing(''))
    assert _cue(result, 'text').text == '我们快去打末影龙吧'
    result = repair.run_repair(_plan(path, report), {'text'}, ask=ask('我们赶紧去打末影龙'), transcribe=_hearing(''))
    assert _cue(result, 'text').text == '我们去打末影龙' and not result.categories['text'].changes


def test_one_failed_request_leaves_the_other_batches(saved, monkeypatch):
    path, report = saved
    project = load_project(path)
    for index in range(repair.TEXT_BATCH + 1):
        project.cues.append(StudioCue(f'm{index}', 40000 + index * 300, 40250 + index * 300, f'第{index}句话', speaker_id='s'))
    report['review_items'] = [dict(category='多模型争议', severity='review', cue_id=f'm{index}', text=f'第{index}句话',
                                   timestamp=40 + index * .3) for index in range(repair.TEXT_BATCH + 1)]
    save_project(project, path)
    _candidates(monkeypatch, {f'm{index}': [(f'第{index}句画', 'moss')] for index in range(repair.TEXT_BATCH + 1)})

    def ask(system, payload, **_):
        if len(payload['items']) == 1:
            raise RuntimeError('服务商忙')
        return json.dumps({'results': [dict(id=row['id'], choice=0) for row in payload['items']]})
    done = repair.run_repair(_plan(path, report), {'text'}, ask=ask,
                             transcribe=_hearing(*[''] * (repair.TEXT_BATCH + 1))).categories['text']
    assert (done.fixed, done.left) == (repair.TEXT_BATCH, 1) and '服务商忙' in done.reasons[0][1]


def test_a_boxed_caption_joins_the_line_beside_it_and_can_be_taken_apart_again(saved):
    path, report = saved
    project = load_project(path)
    project.cues[:] = [StudioCue('a', 1000, 1900, '这个是真的', speaker_id='s'), StudioCue('b', 1940, 2140, '强', speaker_id='s'),
                       StudioCue('c', 2180, 2900, '换我来吧', speaker_id='other')]
    project.speakers.append(StudioSpeaker('other'))
    save_project(project, path)
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'short'})
    assert [(c.text, c.start_ms, c.end_ms) for c in result.project.cues] == [('这个是真的 强', 1000, 2140), ('换我来吧', 2180, 2900)]
    repair.commit_repair(plan, result)
    record = repair.read_record(path)
    assert repair.set_change_undone(record, record['changes'][0]['change_id'], True)
    assert [c.text for c in load_project(path).cues] == ['这个是真的', '强', '换我来吧']
    # A different voice on both sides: nothing may be joined, and she says why.
    project.cues[1].speaker_id = 'third'
    project.speakers.append(StudioSpeaker('third'))
    save_project(project, path)
    left = repair.run_repair(_plan(path, report), {'short'}).categories['short']
    assert left.left == 1 and '合不了' in left.reasons[0][1]


def test_a_caption_with_translations_is_never_joined(saved):
    path, report = saved
    project = load_project(path)
    project.cues[:] = [StudioCue('a', 1000, 1900, '这个是真的', speaker_id='s'), StudioCue('b', 1940, 2140, '强', speaker_id='s')]
    project.generation_metadata['translations'] = {'en': {'a': 'This is really', 'b': 'strong'}}
    project.media.duration_ms = 2150
    save_project(project, path)
    result = repair.run_repair(_plan(path, report), {'short'})
    assert [c.text for c in result.project.cues] == ['这个是真的', '强']


def test_a_refused_change_counts_the_ear_as_second_source(saved, tmp_path, monkeypatch):
    path, report = _rejected_fixture(tmp_path, monkeypatch)
    ask = lambda system, payload, **_: json.dumps({'results': [
        dict(id=row['id'], decision='apply' if row['target'] == '少有' else 'unsure') for row in payload['items']]})
    result = repair.run_repair(_plan(path, report), {'rejected'}, ask=ask, transcribe=_hearing('揭破秘密的少有天'))
    # 少有: the AI and the new hearing agree. 揭破秘密: FireRed and the new hearing agree, the AI cannot tell.
    assert _cue(result, 'seg').text == '揭破秘密的少有天' and result.categories['rejected'].fixed == 2
    # The ear hears the caption as it stands and nobody else reads the other wording: kept.
    from twobyteasr.subtitle_rules import studio_qc
    monkeypatch.setattr(studio_qc, 'review_candidates', lambda project, cue: ())
    result = repair.run_repair(_plan(path, report), {'rejected'}, ask=ask, transcribe=_hearing('接破命运的少雨天'))
    assert _cue(result, 'seg').text == '接破命运的少雨天' and result.categories['rejected'].fixed == 2


def test_a_model_that_does_not_start_hands_over_to_the_next(saved, monkeypatch):
    path, report = saved
    monkeypatch.setattr(repair, 'speech_backends', lambda settings: [('local', '本机 Qwen3-ASR'), ('sensevoice', '本机 SenseVoice')])
    used = []

    def transcribe(clip, regions, backend):
        used.append(backend)
        if backend == 'local':
            raise RuntimeError('运行环境坏了')
        return [dict(region, text='') for region in regions]
    result = repair.run_repair(_plan(path, report), {'speech'}, ask=_ask({}), transcribe=transcribe)
    assert used == ['local', 'sensevoice'] and result.categories['speech'].fixed == 3
    assert result.models['speech'] == '本机 SenseVoice'


def test_the_listening_model_is_told_the_language(saved):
    from twobyteasr.recognition.run_context import get_runtime_context
    path, report = saved
    heard = []

    def transcribe(clip, regions, backend):
        heard.append(get_runtime_context().requested_language)
        return [dict(region, text='you') for region in regions]
    result = repair.run_repair(_plan(path, report), {'speech'}, ask=_ask({}), transcribe=transcribe)
    assert heard == ['zh'] and get_runtime_context().requested_language != 'zh'
    assert result.categories['speech'].fixed == 3 and not [c for c in result.project.cues if c.text == 'you']


def test_heard_words_are_written_like_the_film(saved):
    path, _report = saved
    project = load_project(path)
    settings = {'switches': {'prefer_arabic_numbers': True}}
    assert repair._in_style('等一下，我还有1,000块。', project, settings) == '等一下 我还有1,000块'
    assert repair._in_style('一到三人，都可以。', project, settings, near='好，走吧') == '1～3人，都可以'
    assert repair._words('三百块！') == repair._words('300块')


def test_the_price_decides_whether_one_click_is_enough():
    assert repair.Estimate(requests=3, cost_low=.001, cost_high=.02).small
    assert not repair.Estimate(requests=80, cost_low=.05, cost_high=.4).small
    assert not repair.Estimate(requests=3, priced=False).small                       # unknown price: ask first
    assert repair.Estimate(requests=0, audio_seconds=30, cost_low=0., cost_high=0.).small


# ---------------------------------------------------------------- what she may write (2026-12-24 review)

def _pick(choice, text=''):
    def ask(system, payload, **_):
        return json.dumps({'results': [dict(id=row['id'], choice=choice, text=text) for row in payload['items']]})
    return ask


@pytest.mark.parametrize('now, answer, written', [
    ('我们不要过去那边等他', '我', False),              # an answer cut off
    ('我们不要过去那边等他', '不要过去那边等他', False),
    ('不要过去那边', '要过去那边', False),               # the opposite
    ('300块给你', '块给你', False),
    ('我们不要过去那边等他', '我们不要回去那边等他', True),
])
def test_words_go_only_where_a_reading_leaves_them_out(saved, monkeypatch, now, answer, written):
    path, report = saved
    project = load_project(path)
    next(c for c in project.cues if c.id == 'text').text = now
    save_project(project, path)
    _candidates(monkeypatch, {'text': [('我们不要回去那边等他', 'moss')]})
    result = repair.run_repair(_plan(path, report), {'text'}, ask=_pick(-3, answer), transcribe=_hearing(''))
    assert _cue(result, 'text').text == (answer if written else now)


def test_a_candidate_with_the_neighbours_words_is_not_this_caption(saved, monkeypatch):
    path, report = saved
    project = load_project(path)
    project.cues.insert(-1, StudioCue('text2', 16100, 18000, '再去地狱拿烈焰棒', speaker_id='s'))
    save_project(project, path)
    _candidates(monkeypatch, {'text': [('我们去打末影龙再去地狱拿烈焰棒', 'moss')]})
    result = repair.run_repair(_plan(path, report), {'text'}, ask=_pick(0), transcribe=_hearing(''))
    assert _cue(result, 'text').text == '我们去打末影龙' and result.categories['text'].left == 1


def test_an_answer_counts_only_for_the_request_it_came_with(saved, monkeypatch):
    path, report = saved
    project = load_project(path)
    monkeypatch.setattr(repair, 'TEXT_BATCH', 1)
    project.cues.insert(-1, StudioCue('text2', 16100, 18000, '再去地域拿烈焰棒', speaker_id='s'))
    save_project(project, path)
    _candidates(monkeypatch, {'text': [('我们去打末地龙', 'moss')], 'text2': [('再去地狱拿烈焰棒', 'firered')]})
    plan = _plan(path, report)
    plan.category('text').rows = [dict(plan.category('text').rows[0], cue_ids=['text', 'text2'], issue_id='both')]

    def ask(system, payload, **_):
        # Each request also answers an item it was not given.
        return json.dumps({'results': [dict(id=row['id'], choice=-1) for row in payload['items']]
                           + [dict(id=name, choice=0) for name in ('i0', 'i1')
                              if name not in {row['id'] for row in payload['items']}]})
    result = repair.run_repair(plan, {'text'}, ask=ask, transcribe=_hearing('', ''))
    assert not result.changes


def _mark(path, **state):
    project = load_project(path)
    project.studio_state.update(state)
    save_project(project, path)


@pytest.mark.parametrize('state', [
    dict(manual_caption_text={'text': '我们去打末影龙'}), dict(review_confirmations={'text': {'at': 1}}),
    dict(locked_speakers=['s'])])
def test_what_the_user_wrote_confirmed_or_locked_is_not_offered(saved, state):
    path, report = saved
    assert _plan(path, report).category('text').count == 1
    _mark(path, **state)
    plan = _plan(path, report)
    text, short = plan.category('text'), plan.category('short')
    assert text is None or not text.count
    assert short.count == (0 if 'locked_speakers' in state else 2)


def test_a_neighbour_the_user_confirmed_gives_no_time_and_takes_no_line(saved):
    path, report = saved
    _mark(path, review_confirmations={'boxed-prev': {'at': 1}, 'boxed-next': {'at': 1}})
    before = {c.id: (c.start_ms, c.end_ms, c.text) for c in load_project(path).cues}
    result = repair.run_repair(_plan(path, report), {'short'}, ask=None, transcribe=None)
    after = {c.id: (c.start_ms, c.end_ms, c.text) for c in result.project.cues}
    assert {key: after[key] for key in ('boxed-prev', 'boxed-next')} == {
        key: before[key] for key in ('boxed-prev', 'boxed-next')}


def test_the_ear_speaks_against_an_edit_that_only_shortens_what_it_heard(saved, tmp_path, monkeypatch):
    path, report = _rejected_fixture(tmp_path, monkeypatch)
    project = load_project(path)
    next(c for c in project.cues if c.id == 'seg').text = '你不可以进去'
    project.asr_evidence['segment:9'].update(text='你不可以进去')
    save_project(project, path)
    report['events'][0]['details']['rejected_edits'] = [dict(
        **{'from': '不可以', 'to': '可以'}, start=1, end=4, rule_id='local_difference_without_two_sources')]
    _candidates(monkeypatch, {'seg': [('你不可以进去', 'firered')]})

    def ask(system, payload, **_):
        return json.dumps({'results': [dict(id=row['id'], decision='apply') for row in payload['items']]})
    result = repair.run_repair(_plan(path, report), {'rejected'}, ask=ask, transcribe=_hearing('你不可以进去'))
    assert _cue(result, 'seg').text == '你不可以进去'


def test_one_sentence_heard_everywhere_is_not_speech(saved):
    path, report = saved
    result = repair.run_repair(_plan(path, report), {'speech'}, ask=_ask(dict(
        speech=lambda row: dict(verdict='speech', text='我们现在就出发吧'))),
        transcribe=_hearing(*['我们现在就出发吧'] * 3))
    assert not result.changes and '同一句话' in result.categories['speech'].reasons[0][1]


@pytest.mark.parametrize('heard, final, trusted', [
    ('我们我们走吧', '我们走吧', True), ('我们不要去那边', '我们要去那边', False), ('不要去那边等', '那边等', False),
    ('快走吧谢谢观看', '快走吧', True), ('我们不要去那边', '要', False), ('我们不要去', '我们不要去', True),
    ("don't open the door now", 'open the door now', False), ('okay okay open the door', 'okay open the door', True),
    ('ここには行かないでください', 'ここには行か', False)])
def test_only_repeats_and_made_up_words_leave_what_was_heard(heard, final, trusted):
    assert repair._trimmed(final, heard) is trusted


def test_taking_a_boundary_change_back_brings_the_translations_back(saved, monkeypatch):
    import copy
    from twobyteasr.subtitle_rules.sentence_refine import CueRefineAction
    from twobyteasr.subtitle_rules.sentence_refine_ranges import RefineRange
    path, report = saved
    project = load_project(path)
    project.cues.insert(-1, StudioCue('text2', 16040, 18000, '再去地狱', speaker_id='s'))
    said = {'text': 'We fight the dragon', 'text2': 'then the nether', 'tail': 'The last one'}
    project.generation_metadata['translations'] = dict(said)
    save_project(project, path)
    report['review_items'][0]['category'] = '边界待看'

    def refine(cues, proj, cancelled):
        first, second = [next(c for c in proj.cues if c.id == key) for key in ('text', 'text2')]
        whole = copy.deepcopy(first)
        whole.text, whole.end_ms = first.text + second.text, second.end_ms
        return SimpleNamespace(requests=[1], actions=[CueRefineAction('text', 'split', split_after_chars=[])],
                               ranges=[RefineRange(whole, [first, second], {})])
    plan = _plan(path, report)
    repair.commit_repair(plan, repair.run_repair(plan, {'boundary'}, refine=refine, ask=None, transcribe=None))
    assert load_project(path).generation_metadata['translations'] != said
    record = repair.read_record(path)
    assert [repair.set_change_undone(record, row['change_id'], True) for row in record['changes']] == [True]
    assert load_project(path).generation_metadata['translations'] == said


def test_a_changed_line_says_its_translation_is_old(saved, monkeypatch):
    from twobyteasr.subtitle_rules.subtitle_translation import NEEDS_UPDATE, statuses
    path, report = saved
    project = load_project(path)
    project.generation_metadata['translations'] = {'text': 'We fight the dragon', 'tail': 'The last one'}
    save_project(project, path)
    result = repair.run_repair(_plan(path, report), {'text'}, ask=_pick(0), transcribe=_hearing(''))
    assert _cue(result, 'text').text == '我们去打末地龙'
    found = statuses(result.project)
    assert found['text'] == NEEDS_UPDATE and found['tail'] != NEEDS_UPDATE


def test_a_boundary_the_ai_cannot_place_is_offered_once(saved):
    path, report = saved
    report['review_items'][0]['category'] = '边界待看'
    plan = _plan(path, report)
    assert plan.category('boundary').count == 1
    empty = SimpleNamespace(requests=[1], actions=[], ranges=[])
    repair.commit_repair(plan, repair.run_repair(plan, {'boundary'}, refine=lambda *_: empty, ask=None, transcribe=None))
    assert _plan(path, report).category('boundary').count == 0


def test_stop_reaches_the_recognizer_between_two_stretches(saved):
    from twobyteasr.recognition.run_context import get_runtime_context
    path, report = saved
    stopped, seen = [], []

    def transcribe(clip, regions, backend):
        token = get_runtime_context().cancellation_token
        for _region in regions:
            seen.append(token.is_cancelled)
            token.raise_if_cancelled()
            stopped.append(1)
        raise AssertionError('it went on')
    with pytest.raises(repair.RepairCancelled):
        repair.run_repair(_plan(path, report), {'speech'}, ask=None, transcribe=transcribe,
                          cancelled=lambda: bool(stopped))
    assert seen == [False, True]


def test_cloud_sound_is_asked_about_first(saved, monkeypatch):
    path, report = saved
    assert not _plan(path, report).estimate({'speech'}).cloud
    monkeypatch.setattr(repair, 'speech_backends', lambda settings: [('api', '云端 Qwen')])
    estimate = _plan(path, report).estimate({'speech'})
    assert estimate.cloud and not estimate.small and '云端' in estimate.cost_text()


def test_a_file_in_use_keeps_the_result_and_leaves_no_litter(saved, monkeypatch):
    path, report = saved
    plan = _plan(path, report)
    result = repair.run_repair(plan, {'short'}, ask=None, transcribe=None)
    before, replace = path.read_bytes(), repair.os.replace

    def busy(source, target):
        if str(target) == str(path):
            raise PermissionError(13, 'in use')
        return replace(source, target)
    monkeypatch.setattr(repair.os, 'replace', busy)
    with pytest.raises(PermissionError):
        repair.commit_repair(plan, result)
    assert path.read_bytes() == before and not [f for f in repair.backup_root().rglob('*') if f.is_file()]
    monkeypatch.setattr(repair.os, 'replace', replace)
    assert repair.commit_repair(plan, result)['changes'] and path.read_bytes() != before


def test_the_later_change_of_hers_is_named(saved, monkeypatch):
    record = dict(changes=[
        dict(change_id='a', before=[dict(id='x')], after=[dict(id='x')], note='first'),
        dict(change_id='b', before=[dict(id='x')], after=[dict(id='x')], note='second'),
        dict(change_id='c', before=[dict(id='y')], after=[dict(id='y')], note='other')])
    assert repair.changed_again(record, 'a')['note'] == 'second' and repair.changed_again(record, 'b') is None
    record['changes'][1]['undone'] = True
    assert repair.changed_again(record, 'a') is None


# --- 2026-12-24, second review: one click is about one film; the words before the time on screen ------

def _dispute(path, *, heard):
    """这个是真的 (another model: 假的) with a caption of 0.2 s right behind it; both by the same speaker."""
    project = load_project(path)
    project.cues[:] = [StudioCue('text', 1000, 1900, '这个是真的', speaker_id='s'),
                       StudioCue('b', 1940, 2140, '强', speaker_id='s'),
                       StudioCue('c', 2180, 2900, '换我来吧', speaker_id='other')]
    project.speakers.append(StudioSpeaker('other'))
    save_project(project, path)
    report = dict(job_id='job', status='success', review_items=[
        dict(category='多模型争议', severity='review', cue_id='text', text='这个是真的', timestamp=1.0)])
    plan = _plan(path, report)
    return plan, report, dict(ask=_pick(-2), transcribe=_hearing(heard))


def test_words_are_settled_before_two_captions_become_one_line(saved, monkeypatch):
    path, _report = saved
    _candidates(monkeypatch, {'text': [('这个是假的', 'firered')]})
    plan, report, answers = _dispute(path, heard='这个是假的')
    result = repair.run_repair(plan, {'short', 'text'}, **answers)
    assert [c.text for c in result.project.cues] == ['这个是假的 强', '换我来吧']
    assert [change.category for change in sorted(result.changes, key=lambda c: len(c.before))] == ['text', 'short']


def test_an_open_question_keeps_its_caption_apart(saved, monkeypatch):
    path, _report = saved
    _candidates(monkeypatch, {'text': [('这个是假的', 'firered')]})
    plan, report, answers = _dispute(path, heard='')
    result = repair.run_repair(plan, {'short', 'text'}, **answers)
    assert [c.text for c in result.project.cues] == ['这个是真的', '强', '换我来吧']
    assert result.categories['text'].left == 1
    # The same when she was not asked about the words at all.
    assert len(repair.run_repair(_plan(path, report), {'short'}).project.cues) == 3


def test_no_time_is_borrowed_where_a_third_person_speaks(saved):
    path, report = saved
    project = load_project(path)
    project.cues[:] = [StudioCue('p', 0, 960, '前面那条字幕', speaker_id='k'), StudioCue('x', 1000, 1300, '对对', speaker_id='s'),
                       StudioCue('n', 1320, 4500, '后面那条很长的字幕', speaker_id='k'),
                       StudioCue('o', 1360, 2300, '别人插话', speaker_id='o')]
    project.speakers += [StudioSpeaker('k'), StudioSpeaker('o')]
    save_project(project, path)
    result = repair.run_repair(_plan(path, report), {'short'})
    x, o = _cue(result, 'x'), _cue(result, 'o')
    assert x.end_ms <= o.start_ms and (_cue(result, 'n').start_ms, _cue(result, 'n').end_ms) == (1320, 4500)


def _grouping(path, monkeypatch, state=None, translations=None):
    """A caption AI grouping failed on, with a rerun that cuts it after five characters."""
    from twobyteasr.app import stage_retry
    from twobyteasr.subtitle_rules import sentence_refine, subtitle_translation
    text = '我亲手写的这一条很长很长的字幕在这里'
    monkeypatch.setattr(stage_retry, '_settings', lambda *a: (None, {}, SimpleNamespace(
        public_identity=lambda: {}, execution_settings=lambda: {})))
    monkeypatch.setattr(sentence_refine, 'refine_cues_with_llm', lambda cues, **k: SimpleNamespace(
        requests=1, failed_cue_ids=[], llm_error='',
        actions=[sentence_refine.CueRefineAction('a', 'split', split_after_chars=[5])]))
    project = load_project(path)
    project.cues[:] = [StudioCue('a', 1000, 5000, text, speaker_id='s', evidence_refs=['segment:1']),
                       StudioCue('z', 9000, 11000, '最后一条', speaker_id='s')]
    words = [dict(text=t, start=1 + .2 * i, end=1.2 + .2 * i) for i, t in enumerate(text)]
    project.asr_evidence['segment:1'] = dict(start_ms=1000, end_ms=5000, text=text, words=words, word_timestamps=words)
    project.studio_state['ai_sentence_refine'] = dict(failed_cue_ids=['a'], last_error='断句校验未通过')
    project.studio_state.update(state or {})
    if translations:
        project.generation_metadata['translations'] = translations
        subtitle_translation.migrate(project)
    save_project(project, path)
    return dict(job_id='job', status='success', review_items=[])


def test_a_rerun_cut_is_undone_with_its_translation(saved, monkeypatch):
    path, _report = saved
    said = {'a': 'This very long line is here', 'z': 'The last'}
    report = _grouping(path, monkeypatch, translations=dict(said))
    plan = _plan(path, report)
    repair.commit_repair(plan, repair.run_repair(plan, {'stage'}))
    assert len(load_project(path).cues) == 3 and load_project(path).generation_metadata['translations'] != said
    record = repair.read_record(path)
    assert [repair.set_change_undone(record, row['change_id'], True) for row in record['changes']] == [True]
    project = load_project(path)
    assert [c.id for c in project.cues] == ['a', 'z'] and project.generation_metadata['translations'] == said


@pytest.mark.parametrize('state', [dict(review_confirmations={'a': True}),
                                   dict(manual_caption_text={'a': '我亲手写的这一条很长很长的字幕在这里'})])
def test_a_rerun_leaves_what_the_user_wrote_in_one_piece(saved, monkeypatch, state):
    path, _report = saved
    report = _grouping(path, monkeypatch, state)
    plan = _plan(path, report)
    stage = plan.category('stage')
    assert (stage.count, stage.seen) == (0, 1)            # not paid for either
    stage.rows = [unit for unit in repair_units(path, report)]
    result = repair.run_repair(plan, {'stage'})
    assert [c.id for c in result.project.cues] == ['a', 'z'] and not result.changes


def repair_units(path, report):
    from twobyteasr.recognition.processing_recovery import failure_summary
    return failure_summary(load_project(path), report)['units']


def test_a_translation_written_after_her_change_is_not_thrown_away(saved, monkeypatch):
    from twobyteasr.subtitle_rules import subtitle_translation
    path, _report = saved
    report = _grouping(path, monkeypatch, translations={'a': 'This very long line is here', 'z': 'The last'})
    plan = _plan(path, report)
    repair.commit_repair(plan, repair.run_repair(plan, {'stage'}))
    record = repair.read_record(path)
    change = record['changes'][0]['change_id']
    project = load_project(path)
    subtitle_translation.set_manual(project, project.cues[0].id, 'MY OWN')
    save_project(project, path)
    assert repair.set_change_undone(record, change, True) is False
    assert 'MY OWN' in load_project(path).generation_metadata['translations'].values()


def test_a_finished_translation_is_listed_and_can_be_taken_back(saved):
    from twobyteasr.subtitle_rules import subtitle_translation as tr
    path, report = saved
    project = load_project(path)
    unit = dict(key='job:translation:tail', job_id='job', project_id=str(project.project_id), stage='translation',
                status='failed', retryable=True, cue_ids=['tail'], capture_by_id=True, input={}, target='en')
    plan = _plan(path, report)
    plan.categories.insert(0, repair.Category('stage', rows=[unit]))

    def execute(_project, _report, unit, _cancelled):
        answer = tr.TranslationResult(target='en', model='m', provider='p', requested=('tail',), sources={'tail': '最后一条字幕'})
        answer.translations['tail'] = tr.TranslatedItem('tail', 'The last line', '最后一条字幕', tr.source_sha('最后一条字幕'), '')
        return dict(unit, status='completed', translation_result=answer)
    repair.commit_repair(plan, repair.run_repair(plan, {'stage'}, stage_execute=execute))
    assert load_project(path).generation_metadata['translations'] == {'tail': 'The last line'}
    record = repair.read_record(path)
    (change,) = record['changes']
    assert change['at_ms'] == 30000 and repair.set_change_undone(record, change['change_id'], True)
    assert not load_project(path).generation_metadata.get('translations')


def test_pieces_of_one_stretch_are_joined_as_the_script_writes_them():
    from twobyteasr.app.completion_ai_listen import _answers
    regions = [dict(start=0., end=30.)]
    rows = lambda *texts: [dict(start=10. * i, end=10. * i + 9, text=text) for i, text in enumerate(texts)]
    assert _answers(regions, rows('open the door', 'come with me')) == ['open the door come with me']
    assert _answers(regions, rows('打开那扇门', '', '跟我来')) == ['打开那扇门跟我来']
    assert _answers(regions, rows('문을 열어', '같이 가자')) == ['문을 열어 같이 가자']


class _Page:
    """The page and a workbench whose save ends later than the click, as the real one's does."""

    def __init__(self, monkeypatch, *reports):
        from PySide6.QtCore import QObject
        from PySide6.QtWidgets import QApplication
        from twobyteasr.app import completion_ai_repair_ui as ui
        self.app = QApplication.instance() or QApplication([])
        self.told, self.asked, self.studio, self.reports = [], [], None, dict(reports)
        monkeypatch.setattr(ui, 'soft_information', lambda parent, title, text, **k: self.told.append(text))
        monkeypatch.setattr(ui, 'soft_question', lambda parent, title, text, **k: self.asked.append(text) or True)
        page = self

        class Window(QObject):
            def built_page(self, name):
                return page.studio

            def _ai_repair_saved(self, path):
                if page.repair.shown == str(path):
                    page.show(path)
        self.window = Window()
        self.repair = self.window._ai_repair = ui.RepairController(self.window)

    def show(self, path):
        self.repair.refresh(str(path), self.reports[str(path)], load_project(path))

    def hold(self, path):
        """The workbench has the film open with unsaved work; 「保存」 is answered at once, the save takes its time."""
        page = self

        class Studio:
            project_path = str(path)

            def _confirm_leave_project(self, _action, on_saved=None, **_k):
                self.later = on_saved
                return False

            def saved(self):
                page.studio = None
                self.later()
        self.studio = Studio()
        return self.studio

    def wait(self):
        import time
        end = time.monotonic() + 30
        while self.repair.state == 'running' and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.005)


@pytest.fixture
def two_films(saved, tmp_path, monkeypatch):
    a, report = saved
    b = tmp_path / 'other.2byteproj'
    project = load_project(a)
    project.project_id = 'the-other-film'
    save_project(project, b)
    return a, b, _Page(monkeypatch, (str(a), report), (str(b), report))


def test_a_click_that_waits_for_a_save_is_about_the_film_it_was_made_on(two_films):
    a, b, page = two_films
    before = a.read_bytes(), b.read_bytes()
    page.show(a)
    studio = page.hold(a)
    page.repair.start({'short'})
    page.show(b)
    studio.saved()
    page.wait()
    assert (a.read_bytes(), b.read_bytes()) == before and page.repair.run_plan is None and page.told
    # Still the same film: the save goes straight over into the work.
    page.show(a)
    studio = page.hold(a)
    page.repair.start({'short'})
    studio.saved()
    page.wait()
    assert page.repair.state == 'done' and a.read_bytes() != before[0]


def test_restoring_waits_for_a_save_and_still_restores_that_film(two_films):
    a, b, page = two_films
    first = a.read_bytes()
    for path in (b, a):
        page.show(path)
        page.repair.start({'short'})
        page.wait()
    project = load_project(b)
    project.cues[-1].text = '后来亲手改的'
    save_project(project, b)
    other = b.read_bytes()
    page.show(a)
    studio = page.hold(a)
    page.repair.restore()
    page.show(b)
    studio.saved()
    assert a.read_bytes() == first and b.read_bytes() == other


def test_what_she_did_is_still_there_after_the_program_was_closed(two_films, monkeypatch):
    from twobyteasr.app.completion_ai_repair_ui import RepairController
    a, _b, page = two_films
    first = a.read_bytes()
    page.show(a)
    page.repair.start({'short'})
    page.wait()
    fixed, changes = page.repair.result.fixed, len(page.repair.result.changes)
    page.repair = page.window._ai_repair = RepairController(page.window)       # the next day
    page.show(a)
    again = page.repair
    assert again.state == 'done' and (again.result.fixed, len(again.result.changes)) == (fixed, changes)
    # A second run that is stopped, or fails, leaves the first one's list and way back.
    monkeypatch.setattr(repair, 'run_repair', lambda *a, **k: (_ for _ in ()).throw(repair.RepairCancelled()))
    again.start({'fast'})
    page.wait()
    assert again.state == 'done' and len(again.result.changes) == changes and '停下' in again.message
    assert again.undo_change(again.result.changes[0].change_id, True)
    assert again.restore() and a.read_bytes() == first and again.state == 'idle'


def test_closing_asks_about_a_result_that_is_not_written_yet(two_films):
    a, _b, page = two_films
    page.show(a)
    page.repair.start({'short'})
    page.studio = SimpleNamespace(project_path=str(a))       # opened in the workbench while she worked
    page.wait()
    assert page.repair.state == 'waiting' and page.repair.may_close() and len(page.asked) == 1
    page.repair.state = 'done'
    assert page.repair.may_close() and len(page.asked) == 1
