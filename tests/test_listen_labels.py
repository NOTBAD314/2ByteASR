"""标注集和人工标注文件：每一处都在清单里、同一句几处互不认错、导出载入一来一回、载入两次不变、
对不上的说出来、不是人做的不算、练习的载不进正式的。

这里的回答都是测试写的练习数据（``practice``），不是真实标注。"""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.subtitle_rules import listen_candidates as lc
from twobyteasr.subtitle_rules import listen_label_set as ls
from twobyteasr.subtitle_rules import listen_labels as labels
from twobyteasr.subtitle_rules.current_issues import DECISIONS
from twobyteasr.timeline import listen_commands as cmd

ROOT = Path(__file__).resolve().parents[1]
LINES = [('a0', '哦对不对'), ('a1', '朋友们 我们走'), ('a2', '看着手机啊'), ('b0', '新的一段录音呢')]
# (id, set, caption, characters, rule)
SPOTS = [('Z-1', 'one', 'a0', [0, 1], dict(judged=True, action='remove', verdict='REMOVE', reason='absent_both')),
         ('Z-2', 'one', 'a1', [0, 1], dict(judged=False)),
         ('Z-3', 'one', 'a1', [1, 2], dict(judged=True, action='review', verdict='REVIEW', reason='another_sound')),
         ('Z-4', 'one', 'a1', [2, 3], dict(judged=True, action='keep', verdict='KEEP', reason='heard')),
         ('Z-5', 'one', 'a2', [4, 5], dict(judged=True, action='keep', verdict='KEEP', reason='not_sure')),
         ('Z-6', 'two', 'b0', [6, 7], dict(judged=False))]


def make(practice=True, digest='cd'*32):
    text, order, cases = dict(LINES), [key for key, _t in LINES], []
    for number, (key, group, cue, at, rule) in enumerate(SPOTS):
        at_s = [order.index(cue)*4+at[0]*.25, order.index(cue)*4+at[1]*.25]
        same = [c for c in order if c[0] == cue[0]]
        place = same.index(cue)
        kind = 'extra_head' if at[0] == 0 else 'extra_tail' if at[1] == len(text[cue]) else 'extra_inside'
        cases.append(dict(id=key, set=group, start=at_s[0]-(12 if group == 'two' else 0), end=at_s[1]-(12 if group == 'two' else 0),
                          word=text[cue][at[0]:at[1]], kind=kind, cue_id=cue, prev_cue_id=same[place-1] if place else None,
                          next_cue_id=same[place+1] if place+1 < len(same) else None, line=text[cue], at=at, at_s=at_s, rule=rule,
                          model='练习模型', others=[dict(model='FireRed', text='别的写法')], words=[]))
    p = SubtitleProject(StudioMedia('', duration_ms=16000),
                        cues=[StudioCue(key, i*4000, i*4000+3000, t) for i, (key, t) in enumerate(LINES)])
    p.validate()
    p.generation_metadata = {'media_identity': dict(path='D:/rec/a.mkv', size=10, mtime_ns=5, sha256=digest),
                             ls.KEY: dict(schema=ls.SCHEMA, version=1, title='练习', practice=practice, digest=ls.digest(cases),
                                          media_name='a.mkv', recordings=[], cases=cases)}
    return p, ls.build(p)


def spot(items, key):
    return next(item for item in items.items if item['label_case']['id'] == key)


def press(p, items, key, name, *, heard=True, typed=None, intent=None, when=None):
    item = spot(items, key)
    record = cmd.make_record(p, item, name, typed=typed, edit_intent=intent, sound_checked=heard)
    if when:
        record['made_at'] = when
    result = cmd.apply(p, record, item=item, learning=None)
    assert result.ok, result
    items.refresh(p)
    return result


def line(p, key):
    return next(c.text for c in p.cues if c.id == key)


# ---------------------------------------------------------------- the label set

def test_every_case_is_in_one_list_in_order_and_says_what_the_rules_did(tmp_path):
    p, _items = make()
    save_project(p, tmp_path / 'p.2byteproj')
    p = load_project(tmp_path / 'p.2byteproj')                    # the set travels inside the ordinary project
    items = ls.build(p)
    assert [i['label_case']['id'] for i in items.items] == [s[0] for s in SPOTS]
    assert items.counts()['top'] == items.counts()['open'] == len(SPOTS) and items.counts()['extra'] == 0
    for item in items.items:
        assert item['text'][slice(*item['span'])] == item['label_case']['word']
        assert item['suggestion']['action'] == 'none' and item['media']['identity']['sha256'] == 'cd'*32
        said = str(lc.reason_text(item))
        assert said.startswith(item['label_case']['id'] + ' · 现行规则') and '%' not in said
    assert '会自动去掉它' in str(lc.reason_text(spot(items, 'Z-1')))
    assert '没有判断过' in str(lc.reason_text(spot(items, 'Z-2')))
    assert ls.kind_text(spot(items, 'Z-1')) == '句首的字' and ls.kind_text(dict(kind='extra_head')) == lc.kind_label('extra_head')


def test_an_ordinary_project_keeps_the_rules_own_list():
    p, _items = make()
    del p.generation_metadata[ls.KEY]
    assert ls.info(p) is None and type(ls.build(p)) is lc.ListenItems and ls.learning_of(p) == {}


def test_answers_on_one_line_never_take_one_word_for_another():
    p, items = make()
    press(p, items, 'Z-3', 'confirm_extra')
    assert line(p, 'a1') == '朋们 我们走'
    assert spot(items, 'Z-4')['span'] == [1, 2] and spot(items, 'Z-2')['span'] == [0, 1]       # the 们 of 朋友们, not of 我们
    press(p, items, 'Z-4', 'confirm_extra')
    press(p, items, 'Z-2', 'confirm_extra')
    assert line(p, 'a1') == '我们走'
    assert [spot(items, k)['state'] for k in ('Z-2', 'Z-3', 'Z-4')] == ['done']*3       # and they stay answered


def test_a_removed_word_can_be_put_back_after_a_restart(tmp_path):
    p, items = make()
    press(p, items, 'Z-3', 'confirm_extra')
    save_project(p, tmp_path / 'p.2byteproj')
    p = load_project(tmp_path / 'p.2byteproj')
    items = ls.build(p)
    item = spot(items, 'Z-3')
    assert item['state'] == 'done' and item['span'] == [1, 1]
    press(p, items, 'Z-3', 'keep_spoken')
    assert line(p, 'a1') == '朋友们 我们走' and spot(items, 'Z-3')['span'] == [1, 2] and spot(items, 'Z-4')['span'] == [2, 3]


def test_a_corrected_line_leaves_its_other_cases_answerable():
    p, items = make()
    press(p, items, 'Z-2', 'correct', typed='哎 我们走', intent='ASR_SUBSTITUTION')
    for key in ('Z-3', 'Z-4'):
        for name in ('confirm_extra', 'keep_spoken', 'unsure', 'skip'):
            cmd.make_record(p, spot(items, key), name)


def test_a_word_is_never_moved_into_another_recording():
    p, items = make()
    with pytest.raises(cmd.DecisionRefused):
        cmd.make_record(p, spot(items, 'Z-6'), 'move_next')
    assert spot(items, 'Z-6')['prev_cue_id'] is None and spot(items, 'Z-5')['next_cue_id'] is None


# ---------------------------------------------------------------- the label file

def answered():
    p, items = make()
    press(p, items, 'Z-1', 'confirm_extra', when='2026-12-24T01:00:00.000+00:00')
    press(p, items, 'Z-3', 'confirm_extra', when='2026-12-24T01:01:00.000+00:00', heard=False)
    press(p, items, 'Z-2', 'correct', typed='朋友 我们走', intent='ASR_SUBSTITUTION', when='2026-12-24T01:02:00.000+00:00')
    press(p, items, 'Z-5', 'unsure', when='2026-12-24T01:03:00.000+00:00')
    return p, items


def test_export_has_one_row_per_answer_and_lists_what_is_open():
    p, items = answered()
    data = labels.check(json.loads(json.dumps(labels.payload(p, items, program_version='9.9.9'))))
    assert data['schema'] == '2byteasr.listen-labels' and data['version'] == 1 and data['program_version'] == '9.9.9'
    assert data['practice'] is True and all(row['practice'] for row in data['labels'])
    assert data['coverage'] == dict(total=6, decided=4, undecided=2) and data['left_out'] == []
    rows = {row['case_id']: row for row in data['labels']}
    first = rows['Z-1']
    assert (first['decision'], first['word'], first['line_before'], first['line_after']) == ('extra', '哦', '哦对不对', '对不对')
    assert first['made_by'] == 'person' and first['heard'] is True and first['made_at'] == '2026-12-24T01:00:00.000+00:00'
    assert first['source_range'] == [0.0, .25] and first['media_sha256'] == 'cd'*32 and first['project_id'] == str(p.project_id)
    assert rows['Z-3']['heard'] is False and rows['Z-2']['corrected_text'] == '朋友 我们走' and rows['Z-5']['decision'] == 'not_sure'
    assert [row['case_id'] for row in data['undecided']] == ['Z-4', 'Z-6'] and 'decision' not in data['undecided'][0]
    assert 'confidence' not in json.dumps(data) and 'score' not in json.dumps(data)


def test_reload_gives_the_same_answers_and_the_second_time_changes_nothing(tmp_path):
    p, items = answered()
    path = labels.write(tmp_path / '标注 一' / 'labels.json', labels.payload(p, items))
    fresh, fresh_items = make()
    report = labels.load(fresh, labels.read(path), fresh_items)
    assert len(report['applied']) == 4 and not (report['kept'] or report['refused'] or report['unmatched'] or report['text_differs'])
    assert [c.text for c in fresh.cues] == [c.text for c in p.cues]
    again = labels.payload(fresh, fresh_items)
    for old, new in zip(json.loads(path.read_text('utf-8'))['labels'], again['labels']):
        mark = new.pop('reloaded')
        assert mark['tool'] == 'program' and new['learned'] is False
        assert dict(new, project_id='') == dict(old, project_id='', learned=False)
    before = copy.deepcopy(fresh.studio_state[DECISIONS])
    second = labels.load(fresh, labels.read(path), fresh_items)
    assert second['applied'] == [] and second['unchanged'] == 4 and fresh.studio_state[DECISIONS] == before
    assert not list(tmp_path.rglob('*.tmp'))


def test_a_changed_mind_comes_back_as_the_last_answer():
    p, items = make()
    press(p, items, 'Z-2', 'confirm_extra', when='2026-12-24T01:00:00.000+00:00')
    press(p, items, 'Z-3', 'confirm_extra', when='2026-12-24T01:01:00.000+00:00')
    press(p, items, 'Z-2', 'keep_spoken', when='2026-12-24T01:02:00.000+00:00')
    fresh, fresh_items = make()
    report = labels.load(fresh, labels.payload(p, items), fresh_items)
    assert len(report['applied']) == 2 and report['text_differs'] == []
    assert line(fresh, 'a1') == line(p, 'a1') == '朋们 我们走'


def test_reload_teaches_nothing_unless_asked():
    class Store:
        def __init__(self):
            self.records = []

        def record(self, record, *, item, context):
            self.records.append(record)
            return dict(sample_id='s', learned=True, reason='stored')

        def revoke(self, _decision):
            return True
    p, items = answered()
    data = labels.payload(p, items)
    store, original = Store(), cmd._learning
    cmd._learning = lambda: store
    try:
        fresh, fresh_items = make()
        labels.load(fresh, data, fresh_items)
        assert store.records == []
        fresh, fresh_items = make()
        labels.load(fresh, data, fresh_items, learn=True)
    finally:
        cmd._learning = original
    assert [r['decision'] for r in store.records] == ['confirm_extra', 'correct']          # the heard ones that can be learned


def test_other_answers_here_and_rows_that_fit_nothing_are_reported_not_guessed():
    p, items = answered()
    data = labels.payload(p, items)
    data['labels'][0].update(word='啊')                                  # Z-1: another word under the same number
    data['labels'].append(dict(data['labels'][0], case_id='Z-99', word='呀', source_range=[90., 91.]))
    fresh, fresh_items = make()
    press(fresh, fresh_items, 'Z-3', 'keep_spoken')
    report = labels.load(fresh, data, fresh_items)
    assert [(r['case_id'], r['why']) for r in report['unmatched']] == [('Z-1', 'other_word'), ('Z-99', 'not_here')]
    assert [(r['case_id'], r['why']) for r in report['kept']] == [('Z-3', 'other_answer_here')]
    # 朋们… is what the correction was typed over; here the line still reads 朋友们…, so it is not written over it
    assert [r['case_id'] for r in report['refused']] == ['Z-2'] and line(fresh, 'a1') == '朋友们 我们走'
    assert [r['case_id'] for r in report['applied']] == ['Z-5']


def test_a_row_without_a_number_is_matched_by_sound_file_place_and_word():
    p, items = answered()
    row = next(r for r in labels.payload(p, items)['labels'] if r['case_id'] == 'Z-5')
    row = dict(row, case_id=None, source_range=[row['source_range'][0]+.01, row['source_range'][1]-.01])
    _fresh, fresh_items = make()
    assert labels.match(row, fresh_items)[0]['label_case']['id'] == 'Z-5'
    assert labels.match(dict(row, media_sha256='00'*32), fresh_items) == (None, 'not_here')
    assert labels.match(dict(row, word='呀'), fresh_items) == (None, 'not_here')
    assert labels.match(dict(row, source_range=[11., 11.25]), fresh_items) == (None, 'not_here')


def test_answers_no_person_made_are_left_out_and_never_loaded():
    p, items = answered()
    p.studio_state[DECISIONS][spot(items, 'Z-1')['id']]['made_by'] = 'assistant'
    data = labels.payload(p, items)
    assert data['left_out'] == [dict(made_by='assistant', count=1)] and data['coverage']['decided'] == 3
    assert 'Z-1' in [row['case_id'] for row in data['undecided']]
    everything = labels.payload(p, items, include_others=True)
    assert [row['made_by'] for row in everything['labels'] if row['case_id'] == 'Z-1'] == ['assistant']
    fresh, fresh_items = make()
    report = labels.load(fresh, everything, fresh_items)
    assert [(r['case_id'], r['why']) for r in report['skipped']] == [('Z-1', 'not_a_person')]
    assert spot(fresh_items, 'Z-1')['state'] == 'open'


def test_practice_and_real_answers_never_mix():
    p, items = answered()
    data = labels.payload(p, items)
    real, real_items = make(practice=False)
    with pytest.raises(labels.LabelFileError) as caught:
        labels.load(real, data, real_items)
    assert caught.value.code == 'practice' and not real.studio_state.get(DECISIONS)
    with pytest.raises(labels.LabelFileError):
        labels.load(real, dict(data, practice=False), real_items)          # the rows still say so
    assert ls.learning_of(p) == {'learning': None} and ls.learning_of(real) == {}


@pytest.mark.parametrize('change, code', [
    (dict(schema='other'), 'schema'), (dict(version=2), 'version'), (dict(labels='x'), 'schema'),
    (dict(labels=[dict(case_id='Z-1', word='哦', source_range=[0, 1], decision='delete')]), 'row'),
    (dict(labels=[dict(case_id='Z-1', word='哦', source_range=[0, 1], decision='corrected')]), 'row'),
    (dict(labels=[dict(case_id='Z-1', word='哦', source_range=[0, 1], decision='extra', heard=True)]*2), 'twice')])
def test_a_file_that_is_not_whole_changes_nothing(change, code, tmp_path):
    p, items = make()
    data = dict(labels.payload(p, items), **change)
    path = tmp_path / 'x.json'
    path.write_text(json.dumps(data), 'utf-8')
    with pytest.raises(labels.LabelFileError) as caught:
        labels.read(path)
    assert caught.value.code == code
    path.write_bytes(b'\xff\xfe\x00not json')
    with pytest.raises(labels.LabelFileError):
        labels.read(path)
    with pytest.raises(labels.LabelFileError):
        labels.read(tmp_path / 'none.json')


# ---------------------------------------------------------------- the builder

def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_line_of_nothing_but_cases_joins_its_nearer_neighbour():
    builder = _script('build_listen_label_set')
    words = []
    for row, (start, text) in enumerate([(0., '前一句'), (2., '我'), (2.5, '后一句')]):
        words += [dict(row=row, index=i, text=c, start=start+i*.1, end=start+i*.1+.1) for i, c in enumerate(text)]
    lines = builder.lines_of(words, [dict(start=2., text='我')])
    assert [[''.join(w['text'] for w in part) for part in line] for line in lines] == [['前一句'], ['我', '后一句']]
