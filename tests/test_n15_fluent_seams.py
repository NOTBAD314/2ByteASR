"""Offline written-lines API. Keep language, source, timing and model boundaries."""
from types import SimpleNamespace
import json
import pytest
import subtitle_core as core
from twobyteasr.subtitle_rules import grouping
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.pipeline_runtime import finalize_cues
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules.language_rules import language_scope
from tests.test_a_batch_ends_where_the_speaker_pauses import rows_of, batch_sizes, spoken_turns


def spoken(monkeypatch,rows,reply,*,finish=False):
    calls=[];body=[]
    original=grouping.record_run_event
    def record(event,**v):
        if event=='grouping_request_contract':
            x=v['request_body']
            body.append({k:x.get(k)for k in ('source_text','allowed_boundaries','source_gap_hints','hard_break_character_offsets','source_segment_offsets','segments')})
        return original(event,**v)
    def complete(messages,**kw):
        q=json.loads(messages[-1]['content'])
        if 'text'not in q:
            assert 'current_boundaries'in q,sorted(q)
            return json.dumps({'boundaries':q['current_boundaries']})
        t=q['text']
        lines=reply(t,len(calls))
        assert ''.join(lines).replace(' ','')==t.replace('\n','').replace('／','').replace(' ','')
        calls.append(dict(text=t,answer=lines))
        return json.dumps({'lines':lines},ensure_ascii=False)
    monkeypatch.setattr(grouping,'record_run_event',record)
    monkeypatch.setattr(grouping,'provider_for_stage',lambda *a,**k:SimpleNamespace(complete=complete))
    monkeypatch.setattr(grouping,'PARALLEL_CLOUD_BATCHES',False)
    snap=resolve_provider_snapshot({'models':{'ai_service':'custom','provider_profiles':{'custom':{'base_url':'http://127.0.0.1:1/v1','model':'offline'}}}})
    context=RuntimeContext(task_language='zh',requested_language='zh',provider_snapshot=snap)
    src=[(r.text,r.start,r.end,r.speaker)for r in rows]
    with language_scope('zh'),activate_runtime_context(context,legacy=core),core.capture_review_items():
        cues=grouping.group_subtitles(rows,use_ai=True,provider_snapshot=snap,max_workers=1)
        if finish:cues=finalize_cues(list(cues),rows,[],[],rows[-1].end+5,30.,core)
    assert [(r.text,r.start,r.end,r.speaker)for r in rows]==src
    assert cues and calls and body
    assert all(c.start<c.end and c.speaker=='S01'for c in cues)
    return calls,body,[(c.text,c.start,c.end)for c in cues]
phrases=[['那个','那个我刚才想说什么'],['不是不是','不是你听我说完'],['这个bug我昨天','已经fix掉了'],['他一口气买了24','瓶水'],['水温已经到72度','了']]
@pytest.mark.parametrize('phrase',phrases)
def test_current_line_answer_keeps_the_whole_phrase(phrase,monkeypatch):
    rows=rows_of(phrase)
    assert batch_sizes(rows)==[9,7]
    expected=[''.join(r.text for r in rows[i:j])for i,j in spoken_turns(rows)]
    calls,body,shown=spoken(monkeypatch,rows,lambda t,j:expected[:9]if not j else expected[9:])
    assert ''.join(s[0] for s in shown) == ''.join(r.text for r in rows)
    assert [v[0]for v in shown]==expected
    assert len(calls)==2 and len(body)==2 and [len(z['segments'])for z in body]==[9,7]
    assert ''.join(phrase) in [c[0]for c in shown]
    assert abs(shown[9][1]-rows[9].start)<=.034 and abs(shown[9][2]-rows[10].end)<=.034
    assert all(a[2]<b[1]for a,b in zip(shown,shown[1:]))

def test_real_pause_and_unchanged_speaker(monkeypatch):
    rows = rows_of(phrases[0], pause=.6)
    assert batch_sizes(rows) == [10, 6]
    expected = [r.text for r in rows]
    calls, body, shown = spoken(monkeypatch, rows, lambda t, j: expected[:9] if not j else expected[9:])
    assert [len(z['segments']) for z in body] == [9, 7]
    assert [s[0] for s in shown] == expected
    assert abs(shown[10][1]-shown[9][2]-.6)<.034
    assert len(calls) == 2
