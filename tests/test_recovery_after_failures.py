"""故障之後：付過錢的答案不丟、不重送，人工的字不被蓋掉，兩個程序不會各付一次。

全部用假服務和臨時資料；重試和翻譯視窗、背景執行緒、工程檔和「另一個程序」都是真的。
隨機組合與參考模型在 ``tests/recovery_lab.py``；這裡是縮到最短的反例，加上固定種子的一輪隨機比對。
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import recovery_lab as lab

ROOT = Path(__file__).resolve().parents[1]
ENGINES = lab.CloudLab.ENGINES


def child(*args):
    return subprocess.Popen([sys.executable, '-m', 'tests.recovery_child', *map(str, args)], cwd=ROOT, text=True, encoding='utf-8',
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, PYTHONIOENCODING='utf-8'))


def answer_of(process):
    out, err = process.communicate(timeout=60)
    assert out.strip(), err[-2000:]
    return json.loads(out.strip().splitlines()[-1])


def wait_for(condition, *processes, seconds=40):
    end = time.monotonic() + seconds
    while not condition():
        for process in processes:
            assert process.poll() is None, process.communicate()
        assert time.monotonic() < end, '等不到另一個程序'
        time.sleep(.01)


@pytest.fixture
def studio(tmp_path):
    with lab.translation_product():
        yield lab.make_studio(*lab.make_project(tmp_path))


def texts(project):
    from twobyteasr.subtitle_rules.subtitle_translation import records_of
    return {key: row.get('text') for key, row in records_of(project).items() if row.get('status') != 'failed'}


def reopened(studio):
    from twobyteasr.projects.studio_project import load_project
    return load_project(studio.project_path)


def open_again(studio, path=None):
    from twobyteasr.projects.studio_project import load_project
    path = Path(path or studio.project_path)
    studio.session.project = load_project(path)
    studio.project_path = studio.session.project_path = path


def left(project):
    from twobyteasr.recognition.processing_recovery import failure_summary
    return failure_summary(project, lab.REPORT)['failed_tasks']


ALL = {f'c{index}': lab.answer(f'c{index}') for index in range(lab.LINES)}


# ---------------------------------------------------------------- 只重試沒成功的

def test_a_line_that_failed_is_retried_alone_and_the_task_ends(studio):
    lab.retry_round(studio, lab.Translator(bad=['c4']))
    assert texts(reopened(studio)) == {key: text for key, text in ALL.items() if key != 'c4'}
    open_again(studio)
    second = lab.Translator()
    lab.retry_round(studio, second)
    assert second.sent == ['c4']
    assert texts(reopened(studio)) == ALL and left(studio.session.project) == 0


def test_a_task_that_an_older_version_left_stuck_is_finished(studio):
    """舊版存下的帳：整段仍掛著已成功的句子，輸入版本也對不上，所以每次都說「已被編輯」。"""
    from twobyteasr.projects.project_disk import save_candidate
    from twobyteasr.recognition.processing_recovery import KEY, recover_units
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result, translate, translation_source
    project = studio.session.project
    unit = next(row for row in recover_units(project, lab.REPORT) if row['cue_ids'] == ['c0', 'c1', 'c2'])
    result = translate(translation_source(project), unit['cue_ids'], lab.Translator(bad=['c1']), target='zh-Hans')
    apply_translation_result(project, result)
    project.generation_metadata[KEY] = {'version': 1, 'units': {unit['key']: dict(
        unit, status='failed', attempts=1, reason='重试范围或译文已被编辑；未覆盖新修改',
        translation_result={'translations': {}, 'failed': {'c1': 'empty'}})}}
    save_candidate(project, project, studio.project_path)
    open_again(studio)
    service = lab.Translator()
    lab.retry_round(studio, service)
    assert 'c0' not in service.sent and 'c2' not in service.sent and service.sent.count('c1') == 1
    assert left(studio.session.project) == 0
    assert 'translation_result' not in Path(studio.project_path).read_text(encoding='utf-8')


def test_closing_the_window_after_the_first_answer_keeps_what_was_paid(studio):
    first, second = lab.Translator(), lab.Translator()
    lab.retry_round(studio, first, cancel=1)
    assert first.sent == ['c0', 'c1', 'c2']
    open_again(studio)
    lab.retry_round(studio, second)
    assert not set(first.sent) & set(second.sent)
    assert texts(reopened(studio)) == ALL


def test_undoing_a_retry_and_retrying_costs_nothing(tmp_path):
    from twobyteasr.subtitle_rules.subtitle_translation import records_of
    with lab.translation_product():
        machine = lab.TranslationLab(tmp_path)
        machine.retry()
        machine.write('c1')
        machine.undo()
        for _ in range(3):                       # 三段字幕各是一步
            machine.undo()
        assert not any(row.get('text') for row in records_of(reopened(machine.studio)).values())
        assert machine.retry().sent == []        # 只有答案還在，才會不必再送
        assert all((records_of(machine.project).get(key) or {}).get('text') == lab.answer(key) for key in ALL)


def test_answers_survive_a_project_that_cannot_be_saved(studio):
    first, second = lab.Translator(), lab.Translator()
    lab.retry_round(studio, first, save_fails=range(2, 20))
    assert texts(reopened(studio)) == {} and sorted(first.sent) == sorted(ALL)
    lab.retry_round(studio, second)
    assert second.sent == [] and texts(reopened(studio)) == ALL
    assert 'translation_result' not in Path(studio.project_path).read_text(encoding='utf-8')


def test_a_line_the_person_cleared_or_wrote_is_neither_sent_nor_filled(studio):
    from twobyteasr.projects.project_disk import save_candidate
    from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual
    lab.retry_round(studio, lab.Translator(bad=['c1', 'c2']))
    project = studio.session.project
    set_manual(project, 'c1', '')
    set_manual(project, 'c2', '我寫的')
    save_candidate(project, project, studio.project_path)
    open_again(studio)
    for _ in range(2):
        service = lab.Translator()
        lab.retry_round(studio, service)
        assert service.sent == []
    records = records_of(reopened(studio))
    assert (records['c1']['origin'], records['c1']['text']) == ('manual', '')
    assert (records['c2']['origin'], records['c2']['text']) == ('manual', '我寫的')
    assert left(studio.session.project) == 0


def test_a_copy_with_the_same_id_does_not_pay_again(studio, tmp_path):
    from twobyteasr.projects.studio_project import save_project
    copy = Path(save_project(studio.session.project, tmp_path / 'copy.2byteproj'))
    original = studio.project_path
    lab.retry_round(studio, lab.Translator())
    open_again(studio, copy)
    service = lab.Translator()
    lab.retry_round(studio, service)
    assert service.sent == []
    assert texts(reopened(studio)) == ALL
    open_again(studio, original)
    assert texts(studio.session.project) == ALL


def test_a_locked_line_waits_and_is_offered_again_once_unlocked(studio):
    from twobyteasr.projects.project_disk import save_candidate
    project = studio.session.project
    project.studio_state['locked_cue_ids'] = ['c4']
    save_candidate(project, project, studio.project_path)
    first, second = lab.Translator(), lab.Translator()
    lab.retry_round(studio, first)
    assert 'c4' not in first.sent and 'c4' not in texts(project)
    project.studio_state['locked_cue_ids'] = []
    save_candidate(project, project, studio.project_path)
    lab.retry_round(studio, second)
    assert 'c4' in second.sent and not set(first.sent) & set(second.sent)
    assert texts(reopened(studio)) == ALL


def test_an_old_receipt_does_not_hide_a_new_failure(studio):
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result, translate, translation_source
    lab.retry_round(studio, lab.Translator(bad=['c1']))
    lab.retry_round(studio, lab.Translator())
    project = studio.session.project
    assert left(project) == 0
    project.cues[1].text = 'another sentence entirely'
    apply_translation_result(project, translate(translation_source(project), ['c1'], lab.Translator(bad=['c1']), target='zh-Hans'))
    assert left(project) == 1


# ---------------------------------------------------------------- 校對和斷句也是付過錢的

@pytest.mark.parametrize('fault', [{'save_fails': range(2, 20)}, {'cancel': 1}], ids=['存檔失敗', '回覆時關窗'])
@pytest.mark.parametrize('stage', ['polish', 'grouping'])
def test_a_proofreading_or_line_break_answer_is_not_asked_for_twice(tmp_path, monkeypatch, stage, fault):
    import subtitle_core  # noqa: F401 - polishing cannot be imported before it
    from tests.test_stage_recovery import fixture
    from twobyteasr.app import stage_retry
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.subtitle_rules.polishing import PolishBatchResult
    from twobyteasr.subtitle_rules import polishing, sentence_refine
    project, report = fixture()
    if stage == 'grouping':
        report['polishing_summary'], report['review_items'] = {}, []
        project.asr_evidence['segment:67'].pop('caption_arbitration')
        project.studio_state['ai_sentence_refine'] = {'failed_cue_ids': ['split-a'], 'last_status': 'failed'}
    project.cues[0].text += '，這次測試專用 ' + tmp_path.name       # 別的測試留下的答案不能算數
    asked, service = [], lab.Translator()

    def paid(answer):
        def ask(*args, **kwargs):
            asked.append(1)
            service.after(len(asked))
            return answer(*args, **kwargs)
        return ask

    def proofread(rows, *_):
        result = PolishBatchResult({rows[0].segment_id: rows[0].text.replace('第一句', '第壹句')})
        result.succeeded, result.failures, result.details = {rows[0].segment_id}, {}, {}
        return result
    monkeypatch.setattr(polishing, 'retry_failed_polish', paid(proofread))
    monkeypatch.setattr(sentence_refine, 'refine_cues_with_llm', paid(lambda *_, **__: sentence_refine.RefineOutcome(requests=1)))
    with lab.translation_product():
        page = lab.make_studio(project, Path(save_project(project, tmp_path / 'p.2byteproj')))
        lab.retry_round(page, service, report=report, settings=stage_retry._settings, **fault)
        assert asked == [1]
        open_again(page)
        lab.retry_round(page, service, report=report, settings=stage_retry._settings)
        assert asked == [1]
        from twobyteasr.recognition.processing_recovery import recover_units
        states = {unit['stage']: unit['status'] for unit in recover_units(reopened(page), report)}
        assert states[stage] in {'completed', 'proposals_pending'}


def test_line_breaking_that_is_stopped_half_way_asks_only_for_the_rest(tmp_path, monkeypatch):
    """45 句分三批送；第二批的答案回來時關窗。用真的斷句流程，只換掉服務。"""
    import subtitle_core  # noqa: F401
    from twobyteasr.app import stage_retry
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.providers import ai_providers
    from twobyteasr.recognition.processing_recovery import recover_units
    ids = [f'c{index}' for index in range(45)]
    project = SubtitleProject(StudioMedia('source.mp4', duration_ms=600_000), cues=[
        StudioCue(key, index * 2000, index * 2000 + 1800, f'please call number {index} now {tmp_path.name}')
        for index, key in enumerate(ids)], generation_metadata={
            'job_id': 'job-1', 'language': {'code': 'en'},
            'segmentation_source_spans': {'cues': {key: {'parts': [{'source_id': 's'}]} for key in ids}},
            'grouping_pending': [{'batch_id': 'b', 'source_segment_ids': ['s']}]})
    project.validate()
    asked = []

    class Service(lab.Translator):
        def complete(self, messages, **_options):
            wanted = [row['cue_id'] for row in json.loads(messages[-1]['content'])['cues']]
            asked.append(wanted)
            self.after(len(asked))
            return json.dumps({'results': [{'cue_id': key, 'action': 'keep'} for key in wanted]})
    service = Service()
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda *_, **__: service)
    with lab.translation_product():
        page = lab.make_studio(project, Path(save_project(project, tmp_path / 'p.2byteproj')))
        settings = lambda *_: (None, {'models': {'group': {}}}, service)           # noqa: E731
        lab.retry_round(page, service, cancel=2, report={}, settings=settings)
        assert 1 < len(asked) < 3
        paid = {key for wanted in asked for key in wanted}
        open_again(page)
        lab.retry_round(page, service, report={}, settings=settings)
        later = [key for wanted in asked[2:] for key in wanted]
        assert not paid & set(later) and sorted(paid | set(later)) == sorted(ids)
        assert [unit['status'] for unit in recover_units(reopened(page), {})] == ['completed']


# ---------------------------------------------------------------- 譯文快取

def test_a_translation_window_that_is_killed_keeps_the_answers_it_had(tmp_path):
    from twobyteasr.subtitle_rules.recognition_translation import cache_path
    cache_path().unlink(missing_ok=True)
    killed = child('dialog', tmp_path, 2)
    killed.communicate(timeout=60)
    assert killed.returncode != 0
    assert json.loads((tmp_path / 'sent.json').read_text(encoding='utf-8')) == ['c0', 'c1', 'c2', 'c3', 'c4', 'c5']
    after = answer_of(child('dialog', tmp_path, 0))
    assert after['sent'] == ['c3', 'c4', 'c5', 'c6', 'c7', 'c8']      # c3–c5 的答案還沒交到程式手上
    assert after['saved'] == sorted(ALL)


@pytest.mark.parametrize('copied', [False, True], ids=['同一個檔', '同 ID 副本'])
@pytest.mark.parametrize('way', ['retry', 'dialog'])
def test_two_programs_that_translate_one_project_pay_for_each_line_once(tmp_path, way, copied):
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.subtitle_rules.recognition_translation import cache_path
    cache_path().unlink(missing_ok=True)
    project, path = lab.make_project(tmp_path)
    other = Path(save_project(project, tmp_path / 'copy.2byteproj')) if copied else path
    first = child('text', way, tmp_path, path, 'A')
    wait_for((tmp_path / 'A-sent').exists, first)
    second = child('text', way, tmp_path, other, 'B')
    wait_for((tmp_path / 'B-started').exists, first, second)
    end = time.monotonic() + 6                      # 給第二個程序足夠時間犯錯：在第一個還沒做完時就送出
    while second.poll() is None and time.monotonic() < end:
        time.sleep(.05)
    (tmp_path / 'go').touch()
    sent = answer_of(first)['sent'] + answer_of(second)['sent']
    assert sorted(sent) == sorted(ALL)


def test_a_cache_that_cannot_be_read_for_a_moment_is_not_replaced(monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as cache
    cache.cache_path().unlink(missing_ok=True)
    cache.save_cache({'paid earlier': {'text': '甲'}})
    real = Path.read_text

    def held(self, *args, **kwargs):
        if self == cache.cache_path():
            raise PermissionError(13, 'held by a scanner')
        return real(self, *args, **kwargs)
    with monkeypatch.context() as during:
        during.setattr(Path, 'read_text', held)
        try:
            cache.save_cache({'paid now': {'text': '乙'}})
        except OSError:
            pass
    assert 'paid earlier' in cache.load_cache()


# ---------------------------------------------------------------- 雲端識別：兩個程序

def billed(folder):
    log = folder / 'billed.log'
    return log.read_text(encoding='utf-8').split() if log.exists() else []


@pytest.mark.parametrize('flags', [(), ('confirm',)], ids=['繼續', '確認重新提交'])
@pytest.mark.parametrize('engine,hold,mark', [('mosi', 'hold-answer', 'A-sent'), ('filetrans', 'hold-answer', 'A-sent'),
                                              ('filetrans', 'hold-upload', 'A-uploading')])
def test_two_programs_on_one_recording_pay_once(tmp_path, engine, hold, mark, flags):
    first = child('cloud', engine, tmp_path, 'A', hold)
    wait_for((tmp_path / mark).exists, first)
    second = child('cloud', engine, tmp_path, 'B', *flags)
    wait_for(lambda: (tmp_path / 'B-waiting_for_slot').exists() or second.poll() is not None, first)
    (tmp_path / 'go').touch()
    assert [answer_of(first), answer_of(second)] == [{'text': [lab.heard(0)]}] * 2
    assert billed(tmp_path) == ['A']


@pytest.mark.parametrize('engine', ['mosi', 'filetrans'])
def test_a_program_that_died_while_sending_leaves_a_question_not_a_second_bill(tmp_path, engine):
    dead = child('cloud', engine, tmp_path, 'A', 'die')
    dead.communicate(timeout=60)
    assert dead.returncode == 9
    assert answer_of(child('cloud', engine, tmp_path, 'B')) == {'error': 'submission_uncertain'}
    assert billed(tmp_path) == ['A']
    assert answer_of(child('cloud', engine, tmp_path, 'C', 'confirm')) == {'text': [lab.heard(0)]}
    assert answer_of(child('cloud', engine, tmp_path, 'D')) == {'text': [lab.heard(0)]}
    assert billed(tmp_path) == ['A', 'C']


@pytest.mark.parametrize('damage', ['missing', 'cut off'])
def test_a_lost_task_record_is_a_question_too(tmp_path, damage):
    machine = lab.CloudLab(tmp_path, 'filetrans')
    machine.start(plan={0: 'lost'})
    record = next(tmp_path.rglob('task.json'))
    record.unlink() if damage == 'missing' else record.write_text('{"status": "SUBM', encoding='utf-8')
    machine.start()
    assert machine.cloud.billed[0] == 1
    assert [row['text'] for row in machine.start(confirm=True)] == [lab.heard(0)]
    assert machine.cloud.billed[0] == 2


# ---------------------------------------------------------------- 雲端識別：回覆後寫不進去

@pytest.mark.parametrize('fault', [{'full': True}, {'writes': 1}, {'writes': 2}], ids=['磁碟滿', '失敗一次', '失敗兩次'])
@pytest.mark.parametrize('engine', ENGINES)
def test_an_answer_that_cannot_be_noted_is_still_delivered(tmp_path, engine, fault):
    machine = lab.CloudLab(tmp_path, engine)
    rows = machine.start(**fault)
    if fault.get('full') and machine.pieces > 1:
        # 連「準備送出下一段」都記不下來：寧可停下，也不送一筆之後說不清的帳。
        assert rows is None and sum(machine.cloud.billed.values()) == 1
    else:
        assert [row['text'] for row in rows] == [lab.heard(index) for index in range(machine.pieces)]
    sent = dict(machine.cloud.billed)
    machine.start()                                  # 下次開始：不知道答案的段落要先確認
    assert all(machine.cloud.billed[index] == sent[index] for index in sent if sent[index])


def test_the_uploaded_sound_stays_until_its_result_is_on_disk(tmp_path, monkeypatch):
    deleted = []
    monkeypatch.setattr(lab.Storage, 'delete_object', lambda _self, key, **_: deleted.append(key))
    machine = lab.CloudLab(tmp_path / 'full', 'filetrans')
    machine.start(full=True)
    assert deleted == []
    lab.CloudLab(tmp_path / 'usual', 'filetrans').start()
    assert deleted == ['owned/audio.wav']


# ---------------------------------------------------------------- 工程檔：兩個程序

def test_a_save_made_while_this_one_waits_for_the_file_is_not_lost(tmp_path, monkeypatch):
    """Windows 上檔案被掃毒程式佔住時，換檔會等最多 0.6 秒；這段時間另一個程序存了檔。"""
    from twobyteasr.projects.project_disk import SaveConflictError, save_candidate
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.storage import atomic_files
    project, path = lab.make_project(tmp_path)
    project = load_project(path)
    real, held = os.replace, []

    def replace(source, target):
        if Path(target) == Path(path) and not held:
            held.append(True)
            other = child('save', path, '另一個程序')
            assert other.wait(60) == 0, other.communicate()
            error = PermissionError(13, 'sharing violation')
            error.winerror = 32
            raise error
        return real(source, target)
    monkeypatch.setattr(atomic_files.os, 'replace', replace)
    project.cues[2].text = '這一個程序'
    with pytest.raises(SaveConflictError):
        save_candidate(project, project, path)
    assert held and load_project(path).cues[1].text == '另一個程序'
    assert project.cues[2].text == '這一個程序'          # 仍在畫面上，可以另存


def test_the_repair_page_does_not_overwrite_a_save_made_while_it_prepares_its_own(tmp_path, monkeypatch):
    """「交給兔白」檢查過檔案沒變之後，還要留備份才換檔；另一個程序正好在這中間存了檔。"""
    from twobyteasr.app import completion_ai_repair as repair
    from twobyteasr.projects import before_upgrade
    from twobyteasr.projects.studio_project import load_project
    _project, path = lab.make_project(tmp_path)
    monkeypatch.setattr(repair, 'backup_root', lambda: tmp_path / 'backups')
    plan = repair.plan_repair(load_project(path), {}, path, settings={'models': {}})
    result = repair.run_repair(plan, set())
    real = before_upgrade.keep

    def keep(target):
        real(target)
        if Path(target) == Path(path):
            other = child('save', path, '另一個程序')
            assert other.wait(60) == 0, other.communicate()
    monkeypatch.setattr(before_upgrade, 'keep', keep)
    with pytest.raises(ValueError, match='没有写入'):
        repair.commit_repair(plan, result)
    assert load_project(path).cues[1].text == '另一個程序'


# ---------------------------------------------------------------- 隨機組合，和參考模型逐步比對

@pytest.mark.parametrize('kind,seeds', [('translation', range(start, start + 5)) for start in range(0, 30, 5)]
                         + [(engine, range(40)) for engine in ENGINES], ids=lambda value: value if isinstance(value, str) else
                         f'{value[0]}-{value[-1]}')
def test_random_failures_agree_with_the_reference_model(tmp_path, kind, seeds):
    for seed in seeds:
        script = lab.script_for(kind, seed)
        violation = lab.play(kind, script, tmp_path / 'run')
        if violation is not None:
            small, violation = lab.shrink(kind, script, tmp_path / 'run', violation)
            pytest.fail(f'{kind} 種子 {seed}：{violation}\n最短：{json.dumps(small, ensure_ascii=False)}')


@pytest.mark.parametrize('kind,script,broken', [
    ('translation', [{'op': 'retry', 'bad': ['c4']}], 'stuck'),
    ('mosi', [{'op': 'run', 'plan': {'1': 'lost'}}, {'op': 'run'}], 'uncertain')])
def test_the_model_itself_notices_a_fault(tmp_path, monkeypatch, kind, script, broken):
    """測具不是擺設：故意弄壞產品，參考模型一定要發現。"""
    assert lab.play(kind, script, tmp_path / 'run') is None
    if kind == 'translation':
        from twobyteasr.app import stage_retry
        monkeypatch.setattr(stage_retry, 'execute_unit', lambda _project, _report, _options, unit, _token: dict(
            unit, status='failed', reason='synthetic'))
    else:
        from twobyteasr.providers import mosi_asr
        real = mosi_asr._prepared_state
        monkeypatch.setattr(mosi_asr, '_prepared_state', lambda *args, **kwargs: real(*args, **dict(kwargs, restart_terminal=True)))
    assert lab.play(kind, script, tmp_path / 'run').kind == broken
