"""离线标注页：每一处都在页里、位置和程序自己写的一样，页写出的文件程序读得进、答案一样。

页的脚本在浏览器里跑，这里照它的写法拼一份；真实浏览器里的一来一回另外走过（见 docs/architecture/listen-labels.md）。"""
import importlib.util
import json
from pathlib import Path

from tests.test_listen_labels import SPOTS, line, make, spot
from twobyteasr.subtitle_rules import listen_label_set as ls
from twobyteasr.subtitle_rules import listen_labels as labels

ROOT = Path(__file__).resolve().parents[1]


def page_data(monkeypatch, project):
    spec = importlib.util.spec_from_file_location('build_listen_page', ROOT / 'scripts/build_listen_page.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'clip', lambda *_a: '')
    project.generation_metadata[ls.KEY]['recordings'] = [dict(set='one', title='甲', offset_s=0., seconds=12.),
                                                         dict(set='two', title='乙', offset_s=12., seconds=4.)]
    return module.page_data(project, 'ffmpeg')


def test_the_page_names_every_case_the_way_the_program_does(monkeypatch):
    p, items = make()
    data = page_data(monkeypatch, p)
    own = labels.payload(p, items)
    assert [c['case_id'] for c in data['cases']] == [s[0] for s in SPOTS]
    assert all(data[k] == own[k] for k in ('schema', 'version', 'practice', 'label_set', 'project', 'media'))
    for case, row in zip(data['cases'], own['undecided']):
        assert {k: case[k] for k in row if k != 'line'} == {k: v for k, v in row.items() if k != 'line'}
        assert case['line'][slice(*case['at'])] == case['word'] and 0 <= case['mark'][0] < case['mark'][1]

    # Only a word at the line's end that has a neighbour in its own recording can be moved.
    assert [c['moves'] for c in data['cases']] == [[False, False], [True, False], [False, False], [False, False], [False, False], [False, False]]


def test_an_answer_from_the_page_loads_into_the_program(monkeypatch):
    p, items = make()
    data = page_data(monkeypatch, p)
    place = ('case_id', 'item_id', 'word', 'kind', 'clock', 'source_range', 'set', 'original_time')
    rows = [dict({k: case[k] for k in place}, project_id=data['project']['id'], media_sha256=data['media']['sha256'], decision=decision,
                 corrected_text=typed, heard=True, made_by='person', made_at='2026-12-24T03:50:38.228Z', line_before=case['line'],
                 line_after=None, edit_intent=None, learned=False, practice=True, rule=case['rule'])
            for case, decision, typed in zip(data['cases'], ('extra', 'spoken', 'corrected'), (None, None, '朋友啊 我们走'))]
    file = dict(schema=data['schema'], version=data['version'], tool='offline-page', program_version='', made_at=rows[0]['made_at'],
                practice=True, label_set=data['label_set'], project=data['project'], media=data['media'],
                coverage=dict(total=6, decided=3, undecided=3), left_out=[], labels=rows, undecided=[])
    result = labels.load(p, labels.check(json.loads(json.dumps(file))), items)
    items.refresh(p)
    assert len(result['applied']) == 3 and not result['unmatched'] and not result['refused'], result
    assert line(p, 'a0') == '对不对' and line(p, 'a1') == '朋友啊 我们走'
    again = {r['case_id']: r for r in labels.payload(p, items)['labels']}
    assert [again[k]['decision'] for k in ('Z-1', 'Z-2', 'Z-3')] == ['extra', 'spoken', 'corrected']
    assert again['Z-1']['heard'] is True and again['Z-1']['reloaded']['tool'] == 'offline-page'
    assert spot(items, 'Z-1')['state'] == 'done'


def test_the_page_asks_for_nothing_outside_itself():
    page = (ROOT / 'packaging/listen_trial/page.html').read_text('utf-8')
    assert page.count('/*DATA*/null') == 1 and 'http' not in page and 'fetch(' not in page
