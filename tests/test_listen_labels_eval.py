"""拿人工标注去对规则：只算人答的、听过的；不到十处只给数字；练习的不收。这里的行全是编的练习数据。"""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('listen_labels_eval', ROOT / 'scripts' / 'listen_labels_eval.py')
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

RULES = {'remove': dict(judged=True, action='remove', verdict='REMOVE'), 'review': dict(judged=True, action='review', verdict='REVIEW'),
         'keep': dict(judged=True, action='keep', verdict='KEEP'), '': dict(judged=False, action='')}


def invented(plan):
    """``plan``: (answer, what the rules did, heard) per made-up case."""
    cases, rows = [], []
    for number, (answer, rule, heard) in enumerate(plan):
        case = dict(id=f'P-{number:03d}', set='practice', start=number*2., end=number*2+.2, text='字', solo=True, kind='fake', v4=RULES[rule])
        cases.append(case)
        if answer:
            rows.append(dict(case_id=case['id'], set='practice', original_time=[case['start'], case['end']], word='字',
                             source_range=[case['start'], case['end']], decision=answer, corrected_text='别' if answer == 'corrected' else None,
                             heard=heard, made_by='person', practice=True))
    return dict(schema='2byteasr.listen-labels', version=1, practice=True, labels=rows), cases


PLAN = [('extra', 'remove', True)]*3+[('extra', 'review', True)]*5+[('extra', '', True)]*4+[('spoken', 'keep', True)]*9 \
    + [('spoken', 'remove', True)]*2+[('spoken', 'remove', False)]+[('corrected', 'review', True)]*2+[('not_sure', '', True)]+[(None, '', None)]*3


def test_counts_and_rates_come_from_heard_human_answers_only():
    data, cases = invented(PLAN)
    found = ev.evaluate(data, cases, practice=True)
    assert found['coverage'] == dict(cases=30, labelled=27, used=26, rate=.9)
    assert found['answers']['extra'] == 12 and found['answers']['spoken'] == 12 and found['answers']['corrected'] == 2
    assert found['extra']['count'] == 12 and found['extra']['removed_rate'] == .25 and found['extra']['removed_or_listed_rate'] == round(8/12, 4)
    assert found['spoken']['count'] == 11 and found['spoken']['rules']['removed'] == 2 and found['spoken']['false_removal_rate'] == round(2/11, 4)
    assert found['left_out']['unheard'] == 1
    assert ev.evaluate(data, cases, practice=True, include_unheard=True)['spoken']['rules']['removed'] == 3
    said = ev.report(found)
    assert all(line.startswith('[PRACTICE') for line in said.splitlines()) and '3 / 12  (25.0%)' in said


def test_a_small_group_gets_counts_and_no_rate():
    data, cases = invented([('extra', 'remove', True)]*9+[('spoken', 'keep', True)]*2)
    found = ev.evaluate(data, cases, practice=True)
    assert found['extra']['removed_rate'] is None and found['spoken']['false_removal_rate'] is None
    said = ev.report(found)
    assert '9 / 9  (fewer than 10: no rate)' in said and '100.0%)' not in said.split('confirmed not said')[1]


def test_practice_labels_are_refused_and_program_answers_do_not_count(tmp_path, capsys):
    data, cases = invented(PLAN)
    with pytest.raises(ev.Refused):
        ev.evaluate(data, cases)
    with pytest.raises(ev.Refused):
        ev.evaluate(dict(data, practice=False), cases)                      # the rows still say so
    labels, listed = tmp_path / 'l.json', tmp_path / 'c.json'
    labels.write_text(json.dumps(data), 'utf-8')
    listed.write_text(json.dumps(cases), 'utf-8')
    assert ev.main([str(labels), str(listed)]) == 2 and capsys.readouterr().out == ''
    assert ev.main([str(labels), str(listed), '--practice']) == 0
    other = copy.deepcopy(data)
    for row in other['labels'][:3]:
        row['made_by'] = 'ai'
    found = ev.evaluate(other, cases, practice=True)
    assert found['extra']['count'] == 9 and found['left_out']['not_a_person'] == 3 and found['coverage']['labelled'] == 24


def test_rows_of_other_cases_are_named_not_counted():
    data, cases = invented([('extra', 'remove', True)]*3)
    data['labels'][0]['case_id'] = 'P-900'
    data['labels'][1]['word'] = '词'
    data['labels'][2]['original_time'] = [50., 50.2]
    found = ev.evaluate(data, cases, practice=True)
    assert found['coverage']['labelled'] == 0 and found['left_out']['unknown_case'] == ['P-900']
    assert found['left_out']['other_word_or_place'] == ['P-001', 'P-002']
