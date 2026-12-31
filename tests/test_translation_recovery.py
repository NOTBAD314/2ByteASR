"""Issue #28 (2026-12-23): refused answers, the automatic retry, the cache after a rule change, and 「需更新」.

The reported project and its request log were not available; every case here is built.
"""
from __future__ import annotations

import copy
import json
import time

import pytest

from tests.test_subtitle_translation import FakeProvider, make_project
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.subtitle_rules import translation_failures as tf

LINES = ['今日は東京に', '行きますけど', '午後3時に集合ね', 'あなたも来ますか', '100億もらった', 'はい、行きます']
GOOD = {'今日は東京に': '今天要去', '行きますけど': '东京', '午後3時に集合ね': '15点集合', 'あなたも来ますか': '你也来吗',
        '100億もらった': '拿到了100亿', 'はい、行きます': '好，我去'}


class Service(FakeProvider):
    """Answers from ``answers`` by source text (a list = one answer per attempt) and remembers what was sent."""

    def __init__(self, answers=None):
        super().__init__(self.reply)
        self.answers, self.bodies = {key: list(value) if isinstance(value, list) else value for key, value in (answers or {}).items()}, []

    def reply(self, body, _number):
        self.bodies.append(body)
        texts, items = {row['id']: row['text'] for row in body['lines']}, []
        for cue_id in body['output_ids']:
            value = self.answers.get(texts[cue_id], GOOD.get(texts[cue_id].rstrip('。'), '好的'))
            if isinstance(value, list):
                value = value.pop(0) if len(value) > 1 else value[0]
            items.append({'id': cue_id, 'translation': value})
        return {'items': items}

    @property
    def sent(self):
        return [list(body['output_ids']) for body in self.bodies]


def run(project, service, cache=None, ids=None, **options):
    result = st.translate(project, ids, service, target='zh-Hans', cache=cache, retry_wait=lambda _s: True, **options)
    return result, st.apply_translation_result(project, result)


def counts(project):
    return {key: value for key, value in st.status_counts(project, target='zh-Hans').items() if value}


def test_only_the_refused_captions_are_asked_again_with_the_exact_difference():
    service, project = Service({'午後3時に集合ね': '凌晨3点集合', '100億もらった': ['拿到了10亿', '拿到了100亿']}), make_project(LINES)
    result, _ = run(project, service)
    assert service.sent[0] == ['c0', 'c1', 'c2', 'c3', 'c4', 'c5']
    assert sorted(cue_id for sent in service.sent[1:] for cue_id in sent) == ['c2', 'c4']         # nothing finished is sent again
    hints = {row['id']: row for body in service.bodies[1:] for row in body['validation_repairs']['items']}
    assert hints['c2']['number_difference'] == {'expected': '午後3時', 'found': '凌晨3点', 'problem': 'differs'}
    assert hints['c4']['number_difference'] == {'expected': '100億', 'found': '10亿', 'problem': 'differs'}
    again = next(body for body in service.bodies[1:] if 'c4' in body['output_ids'])
    around = {row['id']: row for row in again['lines'] if not row['translate']}
    assert around['c3']['translation'] == '你也来吗' and set(around) >= {'c3', 'c5'}              # read-only neighbours
    assert result.failed == {'c2': 'number_mismatch'} and st.records_of(project)['c4']['text'] == '拿到了100亿'
    assert counts(project) == {'done': 5, 'failed': 1}


def test_a_refused_answer_is_never_a_finished_cache_entry():
    service, project, cache = Service({'100億もらった': '拿到了10亿'}), make_project(LINES), {}
    run(project, service, cache)
    assert {row['text'] for row in cache.values()} == {GOOD[text] for text in LINES if text != '100億もらった'}


def test_the_row_says_which_amount_differs_and_shows_the_answer():
    project = make_project(LINES)
    run(project, Service({'100億もらった': '拿到了10亿', '行きますけど': '行きますけど'}))
    copied, number = tf.failure_rows(project, target='zh-Hans')
    assert (copied['id'], copied['kind'], copied['title']) == ('c1', tf.ECHO, '模型照抄了原文')
    assert number == dict(id='c4', reason='number_mismatch', kind=tf.NUMBER, title='数字和原文对不上',
                          detail='原文是「100億」，译文写成了「10亿」', source='100億もらった', candidate='拿到了10亿', kept='')
    json.dumps(st.records_of(project))                                # everything stored is plain data


@pytest.mark.parametrize('version', ['translation-language-quantities-repair-v5', 'translation-language-quantities-repair-v4'])
def test_a_rule_change_bills_nothing_again(monkeypatch, version):
    """Both ways an answer waits on this computer: finished in the cache, refused in the record."""
    project, cache = make_project(LINES), {}
    refuse = st.validate_translation
    with monkeypatch.context() as old:                               # the state an earlier version left behind
        old.setattr(st, 'CACHE_VALIDATION', version)
        old.setattr(st, 'VALIDATION_VERSION', version)
        old.setattr(st, 'validate_translation', lambda source, text, *a, **k:
                    'number_mismatch' if text == '15点集合' else refuse(source, text, *a, **k))
        run(project, Service(), cache)
    assert counts(project) == {'done': 5, 'failed': 1}
    fresh, again = make_project(LINES), Service()
    result, _ = run(fresh, again, cache)
    assert again.sent == [['c2']] and len(result.cache_hits) == 5     # a project without records: only the refused one
    again = Service()
    result, _ = run(project, again, cache)
    assert again.sent == [] and counts(project) == {'done': 6} and st.records_of(project)['c2']['text'] == '15点集合'


def test_the_keys_of_the_finished_translations_stay_what_they_were():
    """The key an installed 1.3.3 wrote for this input. If it changes, every user pays for every film again."""
    assert st.cache_key('100億', ['前', '␞', '後'], target='zh-Hans', model='m', provider='p') == st.cache_key(
        '100億', ['前', '␞', '後'], target='zh-Hans', model='m', provider='p', validation_version='translation-language-quantities-repair-v5')


def test_a_cached_answer_that_fails_todays_rules_is_not_used():
    project, cache = make_project(LINES), {}
    run(project, Service(), cache)
    key = next(key for key, row in cache.items() if row['text'] == '拿到了100亿')
    cache[key]['text'] = '拿到了10亿'                                   # the old rules let many wrong numbers through
    fresh, service = make_project(LINES), Service()
    run(fresh, service, cache)
    assert service.sent == [['c4']] and cache[key]['text'] == '拿到了100亿'


def _failed_by_old_rules(monkeypatch, project, texts, answers=None, cache=None):
    judge = st.validate_translation
    with monkeypatch.context() as old:
        old.setattr(st, 'VALIDATION_VERSION', 'translation-language-quantities-repair-v5')
        old.setattr(st, 'validate_translation', lambda source, text, *a, **k:
                    'number_mismatch' if text in texts else judge(source, text, *a, **k))
        run(project, Service(answers), cache)


def test_recheck_writes_what_passes_now_as_one_step_without_a_request(monkeypatch):
    project = make_project(LINES)
    _failed_by_old_rules(monkeypatch, project, {'15点集合', '拿到了10亿'}, {'100億もらった': '拿到了10亿'})
    assert [row['id'] for row in tf.failure_rows(project)] == ['c2', 'c4']
    assert tf.failure_rows(project)[0]['detail'] == '按现在的规则没有问题，重新检查就会写入'
    failed = copy.deepcopy(st.snapshot(project))
    before, after, ids = tf.recheck(project, target='zh-Hans')
    assert ids == ('c2',) and before == failed and after == st.snapshot(project)
    record = st.records_of(project)['c2']
    assert (record['text'], record['origin'], record['status'], record['model']) == ('15点集合', 'ai', 'done', 'fake-model')
    assert 'rejected_response' not in record and [row['id'] for row in tf.failure_rows(project)] == ['c4']
    assert counts(project) == {'done': 5, 'failed': 1} and project.generation_metadata['translations']['c2'] == '15点集合'
    st.restore_snapshot(project, before)                              # undo
    assert [row['id'] for row in tf.failure_rows(project)] == ['c2', 'c4']
    st.restore_snapshot(project, after)                               # redo
    assert tf.recheck(project) == (st.snapshot(project), st.snapshot(project), ())


@pytest.mark.parametrize('change', ['source', 'locked', 'translation locked', 'manual', 'other target'])
def test_recheck_leaves_what_is_not_its_to_write(monkeypatch, change):
    project, target = make_project(LINES), 'zh-Hans'
    _failed_by_old_rules(monkeypatch, project, {'15点集合'})
    if change == 'source':
        project.cues[2].text = '午後4時に集合ね'
        row = tf.failure_rows(project)[0]
        assert (row['kind'], row['candidate'], row['source']) == (tf.STALE, '', '午後4時に集合ね')
        assert tf.adopt(project, 'c2') == (st.snapshot(project), st.snapshot(project))            # not silently
    elif change == 'locked':
        project.studio_state['locked_speakers'] = [project.cues[2].speaker_id]
        assert tf.adopt(project, 'c2')[1] == st.snapshot(project) and st.cue_status(project, 'c2') == 'failed'
    elif change == 'translation locked':
        project.studio_state['locked_speakers'] = ['translation']
    elif change == 'manual':
        st.set_manual(project, 'c2', '下午三点见')
    else:
        target = 'zh-Hant'
    before = copy.deepcopy(st.snapshot(project))
    assert tf.recheck(project, target=target)[2] == () and st.snapshot(project) == before


def test_adopt_makes_the_refused_answer_a_manual_translation(monkeypatch):
    project = make_project(LINES)
    run(project, Service({'100億もらった': '拿到了10亿'}))
    before, after = tf.adopt(project, 'c4')
    record = st.records_of(project)['c4']
    assert (record['text'], record['origin']) == ('拿到了10亿', 'manual') and counts(project) == {'done': 5, 'manual': 1}
    service = Service()
    run(project, service, overwrite_manual=False, suggest_for_manual=False)
    assert 'c4' not in {cue_id for sent in service.sent for cue_id in sent} and st.records_of(project)['c4']['text'] == '拿到了10亿'
    st.restore_snapshot(project, before)
    assert st.cue_status(project, 'c4') == 'failed' and tf.failure_rows(project)[0]['candidate'] == '拿到了10亿'
    tf.adopt(project, 'c4', '拿到了一百亿')
    assert st.records_of(project)['c4']['text'] == '拿到了一百亿'
    with pytest.raises(KeyError):
        tf.adopt(project, 'gone')


def test_a_number_nobody_can_judge_is_written_and_listed():
    lines = ['ちょっと3人で行こう', *LINES[3:]]
    project = make_project(lines)
    result, _ = run(project, Service({'ちょっと3人で行こう': '我们一起去吧'}))
    assert not result.failed and result.number_reviews == {'c0': [{'source': '3人', 'output': '', 'why': 'missing'}]}
    assert st.records_of(project)['c0']['number_review'] == result.number_reviews['c0']
    row, = tf.review_rows(project, target='zh-Hans')
    assert (row['id'], row['kind'], row['candidate'], row['kept']) == ('c0', tf.UNSURE, '', '我们一起去吧')
    assert '3人' in row['detail'] and tf.failure_rows(project) == [] and counts(project) == {'done': len(lines)}
    tf.adopt(project, 'c0')                                           # it is fine
    assert tf.review_rows(project) == [] and st.cue_status(project, 'c0') == 'manual'
    assert 'number_review' not in st.records_of(project)['c0']


def test_editing_the_translation_in_bulk_drops_what_was_said_about_the_old_text():
    project = make_project(['ちょっと3人で行こう', '100億もらった'])
    run(project, Service({'ちょっと3人で行こう': '我们一起去吧', '100億もらった': '拿到了10亿'}))
    _before, after = st.manual_batch_state(project, {'c0': ('三个人去吧', 'zh-Hans'), 'c1': ('一百亿到手', 'zh-Hans')})
    st.restore_snapshot(project, after)
    assert not {'number_review', 'rejected_response', 'error'} & {key for record in st.records_of(project).values() for key in record}
    assert counts(project) == {'manual': 2}


def test_a_failed_retry_keeps_the_translation_and_says_why():
    project = make_project(LINES)
    run(project, Service())
    result, _ = run(project, Service({'100億もらった': '拿到了10亿'}), ids=['c4'])
    assert result.failed == {'c4': 'number_mismatch'} and st.cue_status(project, 'c4') == 'done'
    row, = tf.failure_rows(project, attempted=['c4'])
    assert (row['kept'], row['candidate']) == ('拿到了100亿', '拿到了10亿')


def test_formulas_come_back_with_a_recovered_answer(monkeypatch):
    project = make_project(['この式$x^2$は3回出る', 'はい、行きます'])
    project.studio_state['math_formulas'] = {'enabled': True, 'version': 1}
    _failed_by_old_rules(monkeypatch, project, {'公式⟦F1⟧出现三次'}, {'この式⟦F1⟧は3回出る': '公式⟦F1⟧出现三次'})
    assert tf.failure_rows(project)[0]['candidate'] == '公式$x^2$出现三次'
    assert tf.recheck(project)[2] == ('c0',) and st.records_of(project)['c0']['text'] == '公式$x^2$出现三次'


def test_an_answer_that_never_belonged_to_the_caption_is_not_recovered():
    project = make_project(['100億もらった'])
    run(project, FakeProvider(lambda body, _n: {'items': [{'id': 'c0', 'translation': '拿到了100亿'}, {'id': 'c0', 'translation': '赚了100亿'}]}))
    row, = tf.failure_rows(project)
    assert (row['kind'], row['detail']) == (tf.MISSING, '同一条给了两种译文')
    assert tf.recheck(project)[2] == ()


def test_a_failed_request_shows_what_the_service_said():
    project = make_project(['100億もらった'])
    def down(_body, _number):
        raise RuntimeError('connection reset by peer')
    run(project, FakeProvider(down))
    row, = tf.failure_rows(project)
    assert row['kind'] == tf.REQUEST and 'connection reset by peer' in row['detail'] and row['candidate'] == ''


def test_old_records_open_and_reopen_unchanged(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = make_project(LINES)
    run(project, Service({'100億もらった': '拿到了10亿', '行きますけど': '去吧'}))
    for record in st.records_of(project).values():                   # what 1.3.3 stored
        record.pop('source_neighbours', None)
        (record.get('rejected_response') or {}).pop('number_detail', None)
        (record.get('rejected_response') or {}).pop('target', None)
    stored = copy.deepcopy(st.records_of(project))
    opened = load_project(save_project(project, tmp_path / 'old.2byteproj'))
    assert st.records_of(opened) == stored and counts(opened) == {'done': 5, 'failed': 1}
    assert tf.failure_rows(opened)[0]['detail'] == '原文是「100億」，译文写成了「10亿」'
    assert tf.review_rows(opened) == [] and tf.recheck(opened)[2] == () and st.records_of(opened) == stored
    before, after = tf.adopt(opened, 'c4')
    again = load_project(save_project(opened, tmp_path / 'new.2byteproj'))
    assert st.records_of(again)['c4']['origin'] == 'manual' and counts(again) == {'done': 5, 'manual': 1}


def test_a_polished_line_never_trades_a_clear_number_for_a_doubtful_one():
    from twobyteasr.subtitle_rules.refined_translation import POLISH_SCHEMA, REFLECT_SCHEMA
    class Refining(Service):
        def structured_complete(self, messages, schema, **options):
            if schema in (REFLECT_SCHEMA, POLISH_SCHEMA):
                rows = json.loads(messages[-1]['content'])
                key = next(key for key, value in rows.items() if isinstance(value, list) and value and isinstance(value[0], dict))
                value = {'issues': ['生硬']} if schema is REFLECT_SCHEMA else {'translation': '大家一起去吧'}
                return {'items': [{'id': row['id'], **value} for row in rows[key]]}
            return super().structured_complete(messages, schema, **options)
    project = make_project(['3人で行こう'])
    result, _ = run(project, Refining({'3人で行こう': '三个人去吧'}), mode='refined')
    assert result.refine.kept_literal == {'c0': 'number_unsure'} and st.records_of(project)['c0']['text'] == '三个人去吧'


# -- 「需更新」 -----------------------------------------------------------------------------------------------

def _stale(project):
    return [key for key, state in st.statuses(project, target='zh-Hans').items() if state == st.NEEDS_UPDATE]


def _done(texts=LINES, *, old=False):
    project = make_project(texts)
    result, _ = run(project, Service())
    assert not result.failed
    if old:
        for record in st.records_of(project).values():
            record.pop('source_neighbours')
    return project


def _split(project):
    parent = copy.deepcopy(project.cues[1])
    left, right = copy.deepcopy(parent), copy.deepcopy(parent)
    left.text, left.end_ms = '行きま', parent.start_ms + 400
    right.id, right.text, right.start_ms = 'c1-split-00000000', 'すけど', left.end_ms
    _before, after = st.split_snapshot(project, parent, left, right)
    project.cues[1:2] = [left, right]
    st.restore_snapshot(project, after)


def _merge(project):
    merged = copy.deepcopy(project.cues[1])
    merged.text, merged.end_ms = project.cues[1].text + project.cues[2].text, project.cues[2].end_ms
    _before, after = st.merged_snapshot(project, project.cues[1:3], merged)
    project.cues[1:3] = [merged]
    st.restore_snapshot(project, after)


@pytest.mark.parametrize('old', [False, True], ids=['new records', 'records of 1.3.3'])
@pytest.mark.parametrize('name, change, wanted', [
    ('moved', lambda p: setattr(p.cues[1], 'start_ms', p.cues[1].start_ms + 50), []),
    ('other speaker', lambda p: setattr(p.cues[1], 'speaker_id', 'S00'), []),
    ('speaker named', lambda p: setattr(p.speakers[1], 'name', '小明'), []),
    ('deleted', lambda p: p.cues.pop(1), []),
    ('locale', lambda p: p.generation_metadata.update(language={'code': 'ja', 'locale': 'ja-JP'}), []),
    ('corrected letter', lambda p: setattr(p.cues[1], 'text', '行きますけれど'), ['c1']),
    ('punctuation', lambda p: setattr(p.cues[1], 'text', '行きますけど…'), ['c1']),
    ('another sentence', lambda p: setattr(p.cues[1], 'text', '魚を食べた'), ['c0', 'c1', 'c2']),
    ('now negative', lambda p: setattr(p.cues[1], 'text', '行きませんけど'), ['c0', 'c1', 'c2']),
    ('split', _split, ['c1', 'c1-split-00000000']),
    ('merged', _merge, []),
], ids=lambda value: value if isinstance(value, str) else '')
def test_only_a_text_that_matters_asks_for_an_update(old, name, change, wanted):
    project = _done(old=old)
    assert _stale(project) == []
    change(project)
    assert _stale(project) == wanted


def test_a_neighbour_of_a_closed_sentence_never_matters():
    project = _done([text + '。' for text in LINES])
    project.cues[1].text = '魚を食べた。'
    assert _stale(project) == ['c1']


def test_the_translation_of_a_recognition_task_is_current_when_the_project_opens(monkeypatch, tmp_path):
    """Its copy of the project knows no speaker names: every caption was 「需更新」 from the first moment."""
    from types import SimpleNamespace as Made
    from twobyteasr.projects.studio_project import project_from_runtime_cues
    from twobyteasr.subtitle_rules import recognition_translation as recognition, translation_diagnostics
    monkeypatch.setattr(recognition, 'cache_path', lambda: tmp_path / 'cache.json')
    class Quiet:
        path, error = '', ''
        def __call__(self, _event): pass
    monkeypatch.setattr(translation_diagnostics, 'TranslationLog', Quiet)
    cues = [Made(cue_id=i, start=i + .0004, end=i + .9, text=text, speaker='S00' if i % 2 else 'S01', words=[])
            for i, text in enumerate(LINES, 1)]
    quiet = Made(record_run_event=lambda *a, **k: None, add_review_item=lambda *a, **k: None)
    context = Made(subtitle_output='bilingual', task_language='ja', translation_script='zh-Hans', game_name='', cancellation_token=None)
    meta = recognition.translate_runtime_cues(cues, context, quiet, provider=Service())
    project = project_from_runtime_cues('x.mp4', cues, generation_metadata={'language': {'code': 'ja', 'locale': 'ja-JP'}, **copy.deepcopy(meta)})
    assert counts(project) == {'done': len(LINES)}
    project.speakers[0].name = '主播'
    assert counts(project) == {'done': len(LINES)}


# -- a film as long as the reported one ---------------------------------------------------------------------------

def test_a_4333_caption_film_counts_right_and_stays_quick():
    words = ['今日はここから始めます', 'ボスまであと{n}階', '残り{n}秒しかない', '本当にすごい', '12月{d}日に発売', '{n}回目の挑戦', '1人で大丈夫', '次は東京へ行く']
    good = ['今天从这里开始', '离BOSS还有{n}层', '只剩{n}秒了', '真的好厉害', '十二月{d}日发售', '第{n}次挑战', '独自一人没问题', '接下来去东京']
    fill = lambda rows, i: rows[i % 8].format(n=i % 90 + 2, d=i % 27 + 1)
    texts = [fill(words, i) for i in range(4333)]
    project, asked = make_project(texts), []
    project.media.duration_ms = 5_000_000
    st.set_manual(project, 'c100', '我自己翻的')
    def reply(body, _number):
        asked.append(len(body['output_ids']))
        items = []
        for cue_id in body['output_ids']:
            i = int(cue_id[1:])
            text = '还有99层' if i == 921 else fill(words, i) if i == 1322 else fill(good, i)
            items.append({'id': cue_id, 'translation': text})
        return {'items': items}
    started = time.perf_counter()
    result, _ = run(project, FakeProvider(reply), {}, suggest_for_manual=False)
    ran = time.perf_counter() - started
    assert texts[921] == 'ボスまであと23階' and result.failed == {'c921': 'number_mismatch', 'c1322': 'echo_source'}
    assert counts(project) == {'done': 4330, 'failed': 2, 'manual': 1} and len(result.skipped_manual) == 1
    assert sum(asked) == 4332 + 2 and result.requests <= 4332 // 40 + 2 + 2        # the two are asked once more, nobody else
    started = time.perf_counter()
    rows = tf.failure_rows(project, target='zh-Hans')
    assert [row['id'] for row in rows] == ['c921', 'c1322'] and tf.review_rows(project) == [] and tf.recheck(project)[2] == ()
    for index in (200, 201, 900):                                     # work on the film afterwards
        project.cues[index].start_ms += 20
    project.cues[2000].speaker_id, project.speakers[0].name = 'S01', '小明'
    assert counts(project) == {'done': 4330, 'failed': 2, 'manual': 1}
    looked = time.perf_counter() - started
    assert ran < 20 and looked < 5, (ran, looked)
    print(f'run {ran:.2f} s, {result.requests} requests, rows and status {looked:.2f} s')


def test_a_half_translated_line_is_repaired_and_the_same_answer_twice_stays_to_be_taken():
    lines = ['スキル使ってダメージ出した', 'しんどい、もう無理', *LINES[3:]]
    service = Service({lines[0]: ['使用スキル造成ダメージ', '用技能打出了伤害'], lines[1]: 'しんどい，已经不行了'})
    project, cache = make_project(lines), {}
    result, _ = run(project, service, cache)
    assert result.failed == {'c1': 'japanese_output'} and st.records_of(project)['c0']['text'] == '用技能打出了伤害'
    assert sorted(cue_id for sent in service.sent[1:] for cue_id in sent) == ['c0', 'c1']
    row, = tf.failure_rows(project, target='zh-Hans')
    assert (row['kind'], row['candidate'], row['detail']) == (tf.LANGUAGE, 'しんどい，已经不行了', '译文里还有没翻译的日语')
    tf.adopt(project, 'c1')
    assert st.records_of(project)['c1']['text'] == 'しんどい，已经不行了' and tf.failure_rows(project) == []


def test_a_name_the_project_shows_is_kept_and_not_paid_for_again():
    lines, cache = ['さくらちゃんが来たよ', 'さくら、待って'], {}
    answers = {lines[0]: 'さくらちゃん来了', lines[1]: 'さくら，等等'}
    service = Service(answers)
    result, _ = run(make_project(lines), service, cache)
    assert not result.failed and service.sent == [['c0', 'c1']]
    again = Service(answers)
    run(make_project(lines), again, cache)
    assert again.sent == []


def test_keeping_the_present_translation_settles_a_failed_attempt_without_a_request():
    project, service = make_project(LINES), Service()
    run(project, service)
    st.set_manual(project, 'c5', '好的，我去')
    for cue_id, record in st.records_of(project).items():
        if cue_id != 'c5':
            record['last_error'] = 'provider_error:network: connection reset'
    st.records_of(project)['c4']['rejected_response'] = {'rejected_translation': '拿到了10亿', 'reason': 'number_mismatch'}
    project.cues[3].text = 'あなたは来ませんか'                            # edited since: its text is not good any more
    project.cues[1].speaker_id, project.studio_state['locked_speakers'] = 'S09', ['S09']
    before, after, ids = tf.keep_present(project, [cue.id for cue in project.cues])
    assert ids == ('c0', 'c2', 'c4') and before != after == st.snapshot(project)
    record = st.records_of(project)['c4']
    assert (record['text'], record['origin']) == ('拿到了100亿', 'ai') and not {'last_error', 'rejected_response'} & set(record)
    assert st.records_of(project)['c1']['last_error'] and st.records_of(project)['c3']['last_error']
    st.restore_snapshot(project, before)
    assert st.records_of(project)['c4']['last_error'] and st.records_of(project)['c5']['text'] == '好的，我去'
    assert tf.keep_present(project, ['c5'])[2] == ()
