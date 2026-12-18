"""The draft UI sees only public body deltas. Receipts do not contain preview text."""
import json

import pytest

from twobyteasr.caption_design import design_progress as dp


def test_incremental_candidates_before_valid_json(monkeypatch):
    now = [100.]
    monkeypatch.setattr(dp.time, 'monotonic', lambda: now[0])
    events = []
    progress = dp.PublicProgress('draft', '方向', 10, event_callback=events.append)
    progress.stream('delta', '{"candidates":[{"name":"海')
    assert events[-1]['preview']['name'] == '海'
    now[0] += .24
    progress.stream('delta', '风","design":"雾白\\n细线，\\u6d77蓝 #36aadd')
    first = events[-1]['preview']
    assert first['name'] == '海风' and first['text'] == '雾白\n细线，海蓝 #36aadd'
    assert '海蓝' in first['keywords'] and '#36aadd' in first['colors']
    for c in r'，\"春\"","components":{"name":"不要显示"}},{"name":"橙","design":"晚霞 #fa0"}]}':
        progress.stream('delta', c)
    progress.stream('final', '')
    assert [row['name'] for row in events[-1]['previews']] == ['海风', '橙']
    assert events[-1]['previews'][0]['text'].endswith('"春"')
    assert first['text'].endswith('#36aadd')
    assert '#fa0' in events[-1]['preview']['colors']
    assert len(events) == 4


def test_artifact_colors_no_code_and_private_detail_not_in_receipts(tmp_path):
    body = ('2BYTE-ARTWORK/1 abc\n===HTML===\n<div>不可执行</div>\n===CSS===\n'
            '.a {color:#11aabb}' + ' ' * 6000 + '\n===PARAMETERS===\n{"palette":{"text":"#ff9944"}}')
    p = dp.PublicProgress('draft/A','实现',10,path=tmp_path/'partial.txt')
    p.stream('thinking', 'PRIVATE')
    p.stream('reasoning_summary', '准备配色')
    for i in range(0,len(body),7):
        p.stream('delta',body[i:i+7])
    p.finish('passed')
    assert p.phase['output_chars'] == len(body)
    assert p.phase['preview']['colors'] == ['#11aabb', '#ff9944']
    assert not p.phase['preview']['text']
    assert 0 < len(p.phase['raw_tail']) <= 4096
    assert p.phase['public_summary'] == '准备配色'
    assert 'PRIVATE' not in str(p.phase)
    original = dict(preview='real.png', candidate_states={'A':dict(activity=p.phase)})
    cleaned = dp.receipt_state(original)
    assert cleaned['preview'] == 'real.png' and p.phase['raw_tail']
    assert all(key not in cleaned['candidate_states']['A']['activity'] for key in ('preview','raw_tail','previews'))
    assert (tmp_path/'partial.txt').read_text('utf8') == body
    assert not any(bad in (tmp_path/'public-events.jsonl').read_text('utf8') for bad in ('PRIVATE','不可执行','#ff9944'))


@pytest.mark.parametrize('unsafe', ['<think>PRIVATE</think>', '{"thinking":"PRIVATE"}',
                                    'api_key=PRIVATE','Bearer PRIVATE','sk-PRIVATESECRET123456789'])
def test_redact_across_deltas_and_left_truncated_tail(unsafe):
    events = []
    p = dp.PublicProgress('id', '测试', 3, event_callback=events.append)
    p.stream('request_identity', dict(api_key='PRIVATE'))
    for c in unsafe:
        p.stream('delta', c)
        p.emit()
    p.stream('delta', ' '*4092)
    p.finish('cancelled')
    assert 'PRIVATE' not in repr(events)


def test_plain_prose_is_visible_but_never_markup():
    p = dp.PublicProgress('r', '实现', 4)
    p.stream('delta','斜阳落在山脊，金色细线。')
    p.emit()
    assert p.phase['preview']['text'].startswith('斜阳')
    p.stream('delta','<img src="x"/>')
    p.finish('failed')
    assert '<' not in p.phase['preview']['text']


def test_throttle_does_not_flush_entire_artifact_at_ui_rate(monkeypatch,tmp_path):
    import twobyteasr.storage.atomic_files as atomic
    writes, events = [], []
    now = [20.]
    monkeypatch.setattr(dp.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(atomic, 'write_text_atomic', lambda path,body:writes.append(len(body)))
    p = dp.PublicProgress('r', '实现', 4, event_callback=events.append, path=tmp_path/'partial.txt')
    for _ in range(100):
        now[0] += .01
        p.stream('delta','云')
    p.finish('completed')
    assert 5 <= len(events) <= 12
    assert len(writes) <= 3 and writes[-1] == 100
    assert events[-1]['preview']['text'] == '云'*100


def test_all_three_candidates_survive_nested_objects_and_fragmented_escapes():
    p = dp.PublicProgress('id', '方向', 8)
    body = json.dumps({'candidates':[
        {'components':{'name':'内部组件'}, 'design': '天光☀', 'name': '青'},
        {'name':'蓝','design_spec':{'design':'晨风'}},
        {'name':'橘','design':'花火🍊'},
    ]})
    for ch in body:
        p.stream('delta', ch)
        p.emit()
    assert [v['name'] for v in p.phase['previews']] == ['青','蓝','橘']
    assert [v['text'] for v in p.phase['previews']] == ['天光☀','晨风','花火🍊']


def test_provider_summary_split_credential_never_reaches_public_receipt(tmp_path):
    p = dp.PublicProgress('id', '方向', 8, path=tmp_path/'partial.txt')
    for fragment in ('正在制图 api_', 'key=', 'PRIVATE'):
        p.stream('reasoning_summary', fragment)
        p.emit()
    assert 'PRIVATE' not in repr(p.phase)
    assert 'PRIVATE' not in (tmp_path/'public-events.jsonl').read_text('utf8')
