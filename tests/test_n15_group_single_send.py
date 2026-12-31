import json
from types import SimpleNamespace
import pytest
import subtitle_core as core
from twobyteasr.subtitle_rules import grouping
from twobyteasr.providers.local_caption_retry import local_caption_endpoint
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context
from twobyteasr.subtitle_rules.language_rules import language_scope
from tests.test_a_batch_ends_where_the_speaker_pauses import rows_of

@pytest.mark.parametrize('reply',['{}','{"lines":[8]}','{"boundaries":[1]}','{"lines":["陌生的内容"]}','good'])
def test_one_remote_call(monkeypatch,reply):
    rows=rows_of(['说到这个问题','我们明天接着聊'],lead=0,after=0)
    original=[(r.text,r.start,r.end) for r in rows]
    snap=resolve_provider_snapshot({"models":{"ai_service":"custom","provider_profiles":{"custom":{"base_url":"https://fixture.invalid/v1","model":"offline","api_key":"fake"}}}})
    assert snap.kind=='http' and not local_caption_endpoint(snap)
    calls=[]
    def complete(messages,**kw):
        calls.append(messages)
        return json.dumps({'lines':[''.join(r.text for r in rows)]}) if reply=='good' else reply
    monkeypatch.setattr(grouping,'provider_for_stage',lambda *a,**kw:SimpleNamespace(complete=complete))
    with language_scope('zh'),activate_runtime_context(RuntimeContext(task_language='zh',requested_language='zh',provider_snapshot=snap),legacy=core),core.capture_review_items():
        cues=grouping.group_subtitles(rows,use_ai=True,provider_snapshot=snap,max_workers=1)
    assert original==[(r.text,r.start,r.end) for r in rows]
    assert len(calls)==1, (reply,len(calls))
    assert ''.join(c.text for c in cues)==''.join(r.text for r in rows)

from twobyteasr.recognition.service import RunOptions, CancelledError
from twobyteasr.recognition.task_journal import TaskJournal
from twobyteasr.providers.ai_providers import AIProviderError

@pytest.mark.parametrize("size",[3,19])
@pytest.mark.parametrize("outcome",["{}",'{"lines":[8]}','{"boundaries":[1]}','{"lines":["错字"]}',"timeout","truncated","cancel","billed"])
def test_remote_resume_without_second_post(monkeypatch,tmp_path,size,outcome):
    settings={"models":{"ai_service":"custom","provider_profiles":{"custom":{
        "base_url":"https://fixture.invalid/v1","model":"offline","api_key":"fake","stream":False}}}}
    snap=resolve_provider_snapshot(settings,stage="group")
    assert snap.kind=='http' and not local_caption_endpoint(snap)
    rows=[core.SpeechSegment(i,i,i+.8,'早上好',.99,[],'S01') for i in range(1,size+1)]
    original=[(r.text,r.start,r.end) for r in rows]
    calls=[]
    def capture(*a,**kw):
        calls.append(1)
        if outcome=="cancel": raise CancelledError("cancel")
        if outcome=="timeout": raise TimeoutError()
        if outcome=="truncated": raise AIProviderError("truncated",category="structured_output_truncated")
        if outcome=="billed":
            exc=AIProviderError("length",category="request_too_large")
            exc.report={"total_tokens":1}
            exc.status_code=400
            raise exc
        return outcome
    from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
    api=OpenAICompatibleProvider(endpoint=dict(snap.endpoint(),api_key='fixture'),sender=capture)
    monkeypatch.setattr(grouping,'provider_for_stage',lambda *a,**kw:api)
    def run(resume):
        journal=TaskJournal('offline-group',tmp_path/'jobs').create([],RunOptions())
        context=RuntimeContext(job_id='offline-group',task_language='zh',requested_language='zh',
              task_journal=journal,provider_snapshot=snap,asr_settings_snapshot=settings,resume=resume,
              media_identity={'fingerprint':'test'})
        diag={}
        with language_scope('zh'),activate_runtime_context(context,legacy=core),core.capture_review_items():
            result=grouping.call_grouping_api(rows,provider_snapshot=snap,batch_index=1,batch_total=1,
                                              batch_diagnostics=diag,_packed=True)
        assert diag['fallback_reason']=='submission_uncertain'
        assert ''.join(c.text for c in result)==''.join(r.text for r in rows)
        assert result.failed_children[0]['reason']=='submission_uncertain'
    if outcome=='cancel':
        with pytest.raises(CancelledError):run(False)
    else:run(False)
    assert len(calls)==1
    run(True)
    assert len(calls)==1
    assert original==[(r.text,r.start,r.end) for r in rows]
