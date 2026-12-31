"""Check the user-visible Mandarin lines after the last production pass."""
import json
from types import SimpleNamespace

import pytest
import subtitle_core as core
from tests.test_n15_fluent_seams import phrases, rows_of
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.pipeline_runtime import finalize_cues
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules import grouping
from twobyteasr.subtitle_rules.language_rules import language_scope


@pytest.mark.parametrize("phrase,pause,change", [(p,.06,False) for p in phrases] +
                         [(phrases[0],.6,False),(phrases[1],.06,True)])
def test_final_text_and_clock(monkeypatch, tmp_path, phrase, pause, change):
    rows = rows_of(phrase, pause=pause, speakers=("S01", "S02" if change else "S01"))
    original = [(r.text,r.start,r.end,r.speaker) for r in rows]
    expected = list(original)
    if not change and pause < .1:
        expected[9:11] = [(''.join(phrase),rows[9].start,rows[10].end,'S01')]
    calls = []
    def answer(messages, **options):
        request = json.loads(messages[-1]['content'])
        if 'text' not in request:
            return json.dumps({'boundaries':request['current_boundaries']})
        words = request['text'].replace('／','').splitlines()
        if not change and pause < .1:
            i = words.index(phrase[0]) if phrase[0] in words else -1
            if i >= 0 and words[i:i+2] == phrase:
                words[i:i+2] = [''.join(phrase)]
        calls.append(words)
        return json.dumps({'lines':words},ensure_ascii=False)
    monkeypatch.setattr(grouping,'provider_for_stage',lambda *a,**kw:SimpleNamespace(complete=answer))
    monkeypatch.setattr(grouping,'PARALLEL_CLOUD_BATCHES',False)
    snap = resolve_provider_snapshot({'models':{'ai_service':'custom','provider_profiles':{'custom':{
        'base_url':'http://127.0.0.1:1/v1','model':'offline'}}}})
    context = RuntimeContext(task_language='zh',requested_language='zh',provider_snapshot=snap)
    with language_scope('zh'), activate_runtime_context(context,legacy=core), core.capture_review_items():
        cues = grouping.group_subtitles(rows,use_ai=True,provider_snapshot=snap,max_workers=1)
        grouped = [(c.text,c.start,c.end,c.speaker) for c in cues]
        final = finalize_cues(list(cues),rows,[],[],rows[-1].end+5,30.,core)
    actual = [(c.text,c.start,c.end,c.speaker) for c in final]
    (tmp_path/'final-lines.json').write_text(json.dumps(dict(source=original,answers=calls,
         expected=expected,grouped=grouped,actual=actual,
         receipts=[c.display_timing_receipt for c in final]),ensure_ascii=False),encoding='utf8')
    assert original == [(r.text,r.start,r.end,r.speaker) for r in rows]
    assert [v for batch in calls for v in batch] == [x[0] for x in expected]
    assert len(actual) == len(expected)
    assert len(grouped) == len(expected)
    for (text,start,end,speaker), (want,a,b,who) in zip(grouped,expected):
        assert (text,speaker) == (want,who)
        assert abs(start-a) <= .034 and abs(end-b) <= .034
    if change or pause > .1:
        assert abs(grouped[10][1]-grouped[9][2]-pause) <= .034
    # At 30 fps, advance to the first covering frame and extend the
    # displayed tail by six frames at most, capped by the next voice.
    import math
    def tick(t):
        return math.ceil(t*30-1e-6)
    for i,(text,a,b,who) in enumerate(expected):
        cap = tick(expected[i+1][1]) if i+1 < len(expected) else tick(rows[-1].end+5)
        assert actual[i] == (text,tick(a)/30,min(tick(b)+6,cap)/30,who)

    for (text,a,b,who), cue in zip(expected,final):
        record = cue.display_timing_receipt
        stamp = [round(a*1000),round(b*1000)]
        assert record['pre_display_ms'] == stamp
        assert record['adjustments']
        for transition in record['adjustments']:
            assert transition['phase'] and transition['before_ms'] == stamp
            stamp = transition['after_ms']
        assert stamp == record['display_ms'] == [round(cue.start*1000),round(cue.end*1000)]
