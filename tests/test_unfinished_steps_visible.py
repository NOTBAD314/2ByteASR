"""2026-12-12: a step that did not finish is on the completion page and 兔白处理 can finish it.

Rows about the whole task name no caption. They were filed as history, the page
said 「完成」 with 0 problems, and nothing offered to do the step again.
"""
import copy

import pytest

from twobyteasr.app import completion_ai_repair as repair
from twobyteasr.app.completion_todo import review_groups
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.current_review import DECISIONS_KEY, current_review
from twobyteasr.recognition.processing_recovery import effective_report, failure_summary, recover_units
from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome


def _project(count=3):
    p = SubtitleProject(StudioMedia('clip.wav', duration_ms=600000), speakers=[StudioSpeaker('s')],
                        cues=[StudioCue(f'c{n}', n * 2000, n * 2000 + 1500, f'第{n}条字幕', speaker_id='s') for n in range(count)])
    p.generation_metadata.update(job_id='job', language={'code': 'zh'})
    p.generation_metadata['segmentation_source_spans'] = {'cues': {
        f'c{n}': dict(parts=[dict(source_id=n + 1, raw_text=f'第{n}条字幕')], origin='source_retained_after_local_rejection')
        for n in range(count)}}
    return p


def _report(*items, **result):
    return dict(job_id='job', status='degraded_success', review_items=list(items), events=[],
                result=dict(cue_count=3, outputs={'project': 'saved'}, **result))


def _step(category, detail='说明'):
    return dict(category=category, detail=detail, timestamp=0.0, text='', severity='warning', priority=2)


def test_a_step_of_the_whole_task_is_listed_once_in_plain_words():
    p, r = _project(), _report(_step('字级对齐失败'), _step('字级对齐失败'), _step('字幕待确认'))
    value = current_review(p, r)
    assert [row['category'] for row in value['items']] == ['字级对齐失败', '字幕待确认']
    assert all(row['target'] == 'task' and row['cue_ids'] == [] for row in value['items'])
    assert [label for label, _count, _row in review_groups(value['items'])] == ['逐字时间没有对齐', '最后核对没有做完']
    outcome = normalize_recognition_outcome(effective_report(p, r))
    assert outcome.core_status == 'completed' and outcome.result_usable
    assert outcome.status_label == '已完成 · 有待检查项' and outcome.review_issue_count == 2


def test_a_dismissed_step_and_a_changed_caption_stay_out():
    p, r = _project(), _report(_step('字级对齐失败'), dict(_step('字幕待确认'), text='已经改掉的字', cue_id='gone'))
    row, = current_review(p, r)['items']
    p.studio_state[DECISIONS_KEY] = {row['issue_id']: dict(status='ignored', input_version=row['input_version'])}
    assert not current_review(p, r)['items']


def _pending(*sources):
    return [dict(batch_id='whole-1', source_segment_ids=list(sources), start=0, end=6, reason='grouping_stage_failed')]


def test_unfinished_line_breaking_can_be_done_again():
    p, r = _project(), _report(_step('断句待重试'), grouping_pending=_pending(1, 2))
    r['status'] = 'partial_recovery'
    unit, = recover_units(p, r)
    assert unit['stage'] == 'grouping' and unit['retryable'] and unit['cue_ids'] == ['c0', 'c1']
    assert not current_review(p, r)['items']               # the unit speaks for it
    assert normalize_recognition_outcome(effective_report(p, r)).core_status == 'partial'
    # A caption AI already cut is not asked about again.
    p.generation_metadata['segmentation_source_spans']['cues']['c0']['origin'] = 'ai_accepted'
    assert recover_units(p, r)[0]['cue_ids'] == ['c1']
    # Finished: the status line stops saying it is pending.
    key = unit['key']
    p.generation_metadata['processing_recovery'] = dict(version=1, units={key: dict(unit, status='completed')})
    shown = effective_report(p, r)
    assert failure_summary(p, r)['failed_tasks'] == 0
    assert normalize_recognition_outcome(shown).core_status == 'completed'


def test_a_translation_that_failed_as_a_whole_is_done_again_in_small_ranges():
    p, r = _project(90), _report(_step('翻译未完成'))
    p.generation_metadata['subtitle_output'] = dict(mode='bilingual', translation_script='en')
    r['events'] = [dict(event='subtitle_translation_failed', error='ConnectionError')]
    units = recover_units(p, r)
    assert [len(u['cue_ids']) for u in units] == [40, 40, 10]
    assert all(u['stage'] == 'translation' and u['retryable'] and u['target'] == 'en' for u in units)
    r['events'].append(dict(event='subtitle_translation', failed=0))
    assert not recover_units(p, r)


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(repair, 'text_ai_ready', lambda *a, **k: True)
    monkeypatch.setattr(repair, 'speech_backend', lambda settings: ('', '没有可用的语音模型'))
    monkeypatch.setattr(repair, 'backup_root', lambda: tmp_path / 'backup')
    path = save_project(_project(45), tmp_path / 'task.2byteproj')
    return load_project(path), path


def test_bunny_offers_the_unfinished_step_with_an_honest_estimate(saved):
    p, path = saved
    r = _report(_step('断句待重试'), _step('字级对齐失败'), grouping_pending=_pending(*range(1, 46)))
    plan = repair.plan_repair(p, r, path, settings={'models': {}})
    stage, other = plan.category('stage'), plan.category('other')
    assert stage.label == 'AI 断句没跑完' and stage.requests == 3 and stage.automatic
    assert [row['category'] for row in other.rows] == ['字级对齐失败'] and not other.automatic


def test_what_was_cut_before_a_range_failed_is_listed_too(saved):
    p, path = saved
    r = _report(_step('断句待重试'), grouping_pending=_pending(1, 2))
    plan = repair.plan_repair(p, r, path, settings={'models': {}})
    def partly(project, report, unit, cancelled):
        return dict(unit, status='failed', failed_cue_ids=['c1'], reason='ConnectionError',
                    replacements=_cut(project, 'c0'))
    result = repair.run_repair(plan, {'stage'}, stage_execute=partly)
    assert [row['id'] for change in result.changes for row in change.after] == ['c0', 'c0-2']
    assert result.categories['stage'].left == 1
    repair.commit_repair(plan, result)
    unit, = recover_units(load_project(path), r)
    assert unit['cue_ids'] == ['c1'] and unit['retryable']


def _cut(project, cue_id):
    from dataclasses import asdict
    cue = next(c for c in project.cues if c.id == cue_id)
    left, right = copy.deepcopy(cue), copy.deepcopy(cue)
    left.text, left.end_ms = cue.text[:3], cue.start_ms + 700
    right.id, right.text, right.start_ms = cue_id + '-2', cue.text[3:], cue.start_ms + 700
    return {cue_id: [asdict(left), asdict(right)]}


def test_bunny_finishes_it_and_one_undo_brings_the_captions_back(saved):
    p, path = saved
    r = _report(_step('断句待重试'), grouping_pending=_pending(1, 2))
    plan = repair.plan_repair(p, r, path, settings={'models': {}})

    def split(project, report, unit, cancelled):
        return dict(unit, status='completed', failed_cue_ids=[], replacements=_cut(project, 'c0'))
    result = repair.run_repair(plan, {'stage'}, stage_execute=split)
    change, = result.changes
    assert [row['id'] for row in change.before] == ['c0'] and [row['id'] for row in change.after] == ['c0', 'c0-2']
    repair.commit_repair(plan, result)                     # no text changed, so nothing to approve
    assert repair.set_change_undone(repair.read_record(path), change.change_id, True)
    assert [c.text for c in load_project(path).cues[:2]] == ['第0条字幕', '第1条字幕']
    assert repair.set_change_undone(repair.read_record(path), change.change_id, False)
    done = load_project(path)
    assert [c.text for c in done.cues[:2]] == ['第0条', '字幕']
    assert not [u for u in recover_units(done, r) if u.get('status') != 'completed']
    repair.restore_before_repair(repair.read_record(path))
    assert load_project(path).cues[0].text == '第0条字幕'
