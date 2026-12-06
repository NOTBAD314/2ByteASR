"""兔白 checks and repairs JSON files (2026-12-01): bunny_json_repair, the tools, dropped files."""
from __future__ import annotations

import json

import pytest

from twobyteasr.app import bunny_files, bunny_json_repair as repair


def _ok(value) -> bool:
    return isinstance(value, dict) and not repair.subtitle_problems(value)


@pytest.mark.parametrize('text', [
    '{"cues":[{"start_ms":0,"end_ms":1000,"text":"a",},]}',                         # trailing commas
    '// note\n{ cues: [ {start_ms: 0, end_ms: 100, text: "a"} /* x */ ], }',          # comments, bare keys
    "{'cues': [{'start': 1.5, 'end': 3.2, 'text': '他说\"走吧\"'}]}",                  # single quotes, inner quote
    '{“cues”: [{“start”: 1, “end”: 2, “text”: “中文引号”}]}',                         # curly quotes
    '｛"cues"：［{"start_ms":0,"end_ms":1000,"text":"全角"}］｝',                      # full-width brackets
    '{"cues":[{"start_ms":0 "end_ms":1000 "text":"a"} {"start_ms":1000,"end_ms":1500,"text":"b"}]}',  # commas
    '{"cues":[{"start_ms":0,"end_ms":900,"text":"第一行\n第二行"}]}',                 # raw line break
    '{"cues":[{"start_ms":0,"end_ms":900,"text":"ok","x":NaN,"y":True}]}',           # NaN, Python words
    '{"kind":"2byteasr-subtitle-export","schema_version":1,"cues":[{"start_ms":0,"end_ms":1000,"text":"a"},'
    '{"start_ms":1000,"end_ms":2000,"text":"被截',                                     # cut off
])
def test_broken_syntax_becomes_importable_subtitles(text):
    value, changes, kind = repair.repair_data(text.encode('utf-8'))
    assert kind == 'subtitle'
    assert _ok(value), repair.subtitle_problems(value)
    assert changes


def test_other_programs_subtitles_are_rewritten():
    whisper = {'text': 'x', 'segments': [{'start': 0.0, 'end': 2.5, 'text': ' hello'},
                                         {'start': 4.0, 'end': 3.0, 'text': 'swapped'}]}
    value, changes, _kind = repair.repair_data(json.dumps(whisper).encode())
    assert [(c['start_ms'], c['end_ms']) for c in value['cues']] == [(0, 2500), (3000, 4000)]
    assert any('颠倒' in line for line in changes)
    srt_like = [{'time': '00:00:01,000 --> 00:00:02,500', 'content': '一'}, {'time': '00:00:03,000 --> 00:00:04,000', 'content': '二'}]
    value, _changes, _kind = repair.repair_data(json.dumps(srt_like, ensure_ascii=False).encode())
    assert [(c['start_ms'], c['end_ms'], c['text']) for c in value['cues']] == [(1000, 2500, '一'), (3000, 4000, '二')]
    bili = {'body': [{'from': 1.2, 'to': 3.4, 'content': '弹'}, {'from': 4, 'to': 5, 'content': ''}]}
    value, changes, _kind = repair.repair_data(json.dumps(bili, ensure_ascii=False).encode())
    assert len(value['cues']) == 1 and any('没有文字' in line for line in changes)


def test_a_good_export_is_left_as_it_is():
    good = {'schema_version': 1, 'kind': repair.SUBTITLE_KIND, 'project_id': 'p',
            'cues': [{'id': 'a', 'start_ms': 0, 'end_ms': 10, 'text': 'x', 'word_timing': []}]}
    value, changes, kind = repair.repair_data(json.dumps(good).encode())
    assert value == good and changes == [] and kind == 'subtitle'


def test_diagnosis_points_at_the_error():
    text = '{\n  "cues": [\n    {"start_ms": 0,, "end_ms": 1, "text": "a"}\n  ]\n}'
    report = repair.diagnose_text(text, 'x.json')
    assert '第 3 行' in report and '^ 这里' in report and '多了' in report


def test_tools_repair_a_dropped_file_beside_it(tmp_path, monkeypatch):
    from twobyteasr.app import bunny_tools  # noqa: F401 - loads the tool modules in their usual order
    from twobyteasr.app import bunny_harness_tools as tools
    monkeypatch.setattr(bunny_files, '_HANDED', {})
    monkeypatch.setattr(bunny_files, '_no_write_roots', lambda: [])     # tmp_path may sit in the source tree
    source = tmp_path / '坏字幕.json'
    source.write_text('{"cues":[{"start":1.0,"end":2.0,"text":"a"},]', 'utf-8')
    original = source.read_bytes()
    with pytest.raises(Exception):                 # not handed, no folder: refused
        bunny_files.locate_json(str(source), {'folders': [], 'files_anywhere': False})
    bunny_files.hand(source)
    report = tools._check_json(None, {'path': str(source)})
    assert '不是合格的 JSON' in report
    receipt = tools._repair_json(None, {'path': '坏字幕.json'})
    assert receipt.startswith('修好了') and '导入' in receipt
    fixed = tmp_path / '坏字幕.修复.json'
    assert fixed.is_file() and source.read_bytes() == original
    assert repair.import_check(fixed) == ''
    receipt = tools._repair_json(None, {'path': str(source)})
    assert (tmp_path / '坏字幕.修复 (2).json').is_file()


def test_edit_file_limit_is_on_what_she_writes(tmp_path):
    big = tmp_path / 'big.json'
    big.write_text(json.dumps({'cues': ['x' * 50] * 6000, 'name': '派门'}, ensure_ascii=False), 'utf-8')
    values = {'folders': [str(tmp_path)], 'files_anywhere': False}
    receipt, _undo = bunny_files.edit_file('big.json', find='派门', replace='派蒙', values=values)
    assert '改好了' in receipt and '派蒙' in big.read_text('utf-8')


def test_dropped_json_attachment_carries_path_and_check(tmp_path):
    from twobyteasr.app.bunny_chat import json_attachment_text
    broken = tmp_path / 'b.json'
    broken.write_text('{"cues": [1, 2,,]}', 'utf-8')
    text = json_attachment_text(broken)
    assert str(broken) in text and 'repair_json' in text and '不是合格的 JSON' in text
    plain = tmp_path / 'p.json'
    plain.write_text('{"a": 1}', 'utf-8')
    assert json_attachment_text(plain, only_problems=True) == ''
