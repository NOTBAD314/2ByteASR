"""Exercise the normal scheduler, frozen source identities and a real task journal."""
import json
from types import SimpleNamespace

import pytest
import subtitle_core as core
from twobyteasr.providers.local_caption_retry import LocalGroupingIsolation
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.service import RunOptions, CancellationToken, CancelledError
from twobyteasr.recognition.task_journal import TaskJournal
from twobyteasr.subtitle_rules import grouping
from twobyteasr.subtitle_rules.language_rules import language_scope

TEXTS = ["先打开地图", "小心前面的坑", "这里有一个存档点", "记得回去补血"]


def task(tmp_path, monkeypatch, *, use_cache=False, shard='', snapshot=''):
    calls = []
    state = SimpleNamespace(cut=True, cancel=False)
    settings = {"models":{"ai_service":"custom","provider_profiles":{"custom":{
        "base_url":"http://127.0.0.1:1234/v1","model":"qwen/qwen3.5-9b","stream":False}}}}
    from twobyteasr.providers import llm_config
    monkeypatch.setattr(llm_config, 'read_scoped_api_key', lambda *_: ('','test'))
    snap = resolve_provider_snapshot(settings,stage='group')
    assert LocalGroupingIsolation.for_batch(snap,4) is not None

    def complete(messages, **kw):
        body = json.loads(messages[1]['content'])
        words = body['text'].replace('／','').splitlines()
        ids = [next(i for i,t in enumerate(state.lines,1) if t == w) for w in words]
        calls.append(ids)
        if getattr(state, 'abort_first', False) or (state.cancel and 3 in ids and 1 not in ids):
            state.token.cancel()
            raise CancelledError('cancel at second child')
        if ids == [4] and getattr(state,"unknown",False):
            raise AIProviderError("lost receipt", category="read_idle_timeout")
        if len(ids)>2 or 4 in ids and state.cut:
            raise AIProviderError("cut",category='structured_output_truncated')
        return json.dumps({"lines":words},ensure_ascii=False)

    monkeypatch.setattr(grouping,'provider_for_stage',lambda *a,**kw:SimpleNamespace(complete=complete))
    cache={"identity":{"sha256":"stable"},"cache_dir":str(tmp_path/'cache')} if use_cache else None

    def run(*, resume=True, lines=TEXTS, identity="speech"):
        journal=TaskJournal("group-retry-test",tmp_path/'journals').create([],RunOptions())
        calls.clear()
        state.lines=lines
        state.token=CancellationToken()
        context=RuntimeContext(job_id="group-retry-test",task_language='zh',requested_language='zh',
            media_identity={"fingerprint":identity},task_journal=journal,resume=resume,
            asr_settings_snapshot=settings,cancellation_token=state.token)
        context.shard_id = shard
        context.shard_input_version = "raw-voice" if shard else ""
        context.recognition_snapshot = {"fingerprint": snapshot} if snapshot else {}
        context.provider_snapshot=snap
        segments=[core.SpeechSegment(i,4.*i,4.*i+2.,text,.96,[],"S00") for i,text in enumerate(lines,1)]
        with language_scope('zh'), activate_runtime_context(context,legacy=core):
            result=grouping.group_subtitles(segments,use_ai=True,provider_snapshot=snap,cache_context=cache,
                                             max_workers=1,protect_all_source_boundaries=True)
        assert [s.text for s in result]==list(lines)
        return result
    return run,state,calls


@pytest.mark.parametrize("use_cache",[False,True])
def test_only_the_failed_leaf_is_dispatched_again(tmp_path,monkeypatch,use_cache):
    run,state,calls=task(tmp_path,monkeypatch,use_cache=use_cache)
    partial=run(resume=False)
    assert not partial.validated and [v['source_segment_ids'] for v in partial.pending_ranges]==[[4]]
    assert calls==[[1,2,3,4],[1,2],[3,4],[3],[4]]
    state.cut=False
    recovered=run()
    assert recovered.validated and not recovered.pending_ranges and calls==[[4]]
    assert run().validated and not calls
    edited=[*TEXTS[:3],"手动保留，先拿道具"]
    assert run(lines=edited).validated and calls[0]==[1,2,3,4]
    changed=run(lines=edited,identity="another-recording") if not use_cache else None
    if changed is not None:
        assert changed.validated and calls[0]==[1,2,3,4]


def test_cancel_preserves_the_completed_sibling_and_never_publishes_an_incomplete_parent(tmp_path,monkeypatch):
    run,state,calls=task(tmp_path,monkeypatch)
    state.cancel=True
    with pytest.raises(CancelledError):
        run(resume=False)
    assert calls==[[1,2,3,4],[1,2],[3,4]]
    state.cancel=state.cut=False
    assert run().validated and calls==[[3,4]]


@pytest.mark.parametrize('config',[
    {'url':'https://remote.invalid/v1/chat/completions'},
    {'url':'http://localhost:11434/v1/chat/completions','api_key':'local-fixture'},
    {'url':'http://localhost:11434/v1/chat/completions','relay_stream':'on'},
    {'url':'http://localhost:11434/v1/chat/completions','base_url':'https://remote.invalid/v1'},
])
def test_remote_or_unverified_endpoints_do_not_get_new_split_permissions(config):
    snap=SimpleNamespace(kind='http',transport='openai_compatible',endpoint=lambda:dict(
        {'provider':'custom','base_url':'http://127.0.0.1:11434/v1'},**config))
    assert LocalGroupingIsolation.for_batch(snap,4) is None


@pytest.mark.parametrize("model,host", [
    ("qwen3.5:cloud","http://localhost:11434/v1"), ("qwen3.5","http://localhost:11434/relay/v1"),
    ("qwen3.5","http://localhost:999999/v1"), ("remote/qwen","http://localhost:1234/v1")])
def test_cloud_or_unverifiable_loopback_is_not_authority_for_a_new_pair(model,host):
    snap=SimpleNamespace(kind="http",transport="openai_compatible",endpoint=lambda:dict(
        provider="ollama",base_url=host,url=host+"/chat/completions",model=model))
    assert LocalGroupingIsolation.for_batch(snap,4) is None


@pytest.mark.parametrize("shard,snapshot", [("r001",""), ("","mounted-range"), ("r013","mounted-range")])
def test_streaming_snapshot_keeps_only_the_leaf_to_retry(tmp_path, monkeypatch, shard, snapshot):
    run, state, calls = task(tmp_path, monkeypatch, use_cache=True, shard=shard, snapshot=snapshot)
    initial = run(resume=False)
    assert [item["source_segment_ids"] for item in initial.pending_ranges] == [[4]]
    assert calls == [[1,2,3,4], [1,2], [3,4], [3], [4]]
    plans = list((tmp_path / "cache" / "api_batches" / "grouping_splits").glob("*.json"))
    assert len(plans) == 2
    for path in plans:
        saved = json.loads(path.read_text("utf8"))
        assert set(saved) == {"receipt", "plan"}
        assert set(saved["plan"]) == {"reason", "midpoint"}
    state.cut = False
    assert run().validated and calls == [[4]]
    assert run().validated and calls == []


def test_context_packed_sibling_survives_a_nested_child_failure(tmp_path, monkeypatch):
    from twobyteasr.providers import provider_input_budget as limits
    run, state, calls = task(tmp_path, monkeypatch, use_cache=True, shard="r009")
    def pack(rows, *args, **kwargs):
        return ([rows[:2], rows[2:]] if len(rows) == 4 else [rows]), []
    monkeypatch.setattr(limits, "pack_items", pack)
    partial = run(resume=False)
    assert [item["source_segment_ids"] for item in partial.pending_ranges] == [[4]]
    assert calls == [[1,2], [3,4], [3], [4]]
    state.cut = False
    assert run().validated and calls == [[4]]
    assert run().validated and not calls


@pytest.mark.parametrize('shard', ['', 'r003'])
def test_resuming_a_shard_is_not_permission_to_resend_an_uncertain_leaf(tmp_path, monkeypatch, shard):
    run, state, calls = task(tmp_path, monkeypatch, use_cache=bool(shard), shard=shard)
    state.unknown = True
    result = run(resume=False)
    assert calls == [[1,2,3,4], [1,2], [3,4], [3], [4]]
    assert [(p["source_segment_ids"], p["reason"]) for p in result.pending_ranges] == [
        ([4], 'submission_uncertain')]
    state.unknown = state.cut = False
    repeated = run()
    assert not calls and repeated.pending_ranges == result.pending_ranges


@pytest.mark.parametrize('shard', ['', 'r003'])
def test_damaged_submission_receipt_is_not_an_invitation_to_resend(tmp_path, monkeypatch, shard):
    run, state, calls = task(tmp_path, monkeypatch, use_cache=bool(shard), shard=shard)
    state.unknown = True
    result = run(resume=False)
    assert result.pending_ranges[0]["reason"] == 'submission_uncertain'
    damaged = []
    for path in tmp_path.rglob('*.json'):
        saved = json.loads(path.read_bytes())
        value = saved.get("plan") or saved.get("payload") or {}
        if isinstance(value, dict) and value.get("reason") == 'submission_uncertain':
            damaged.append(path)
            path.write_bytes(b'{"midpoint":')
    assert len(damaged) == 1
    state.unknown = state.cut = False
    held = run()
    assert calls == [] and held.pending_ranges == result.pending_ranges
    assert damaged[0].read_bytes() == b'{"midpoint":'


@pytest.mark.parametrize('shard', ['', 'r015'])
def test_cancel_after_dispatch_of_a_metered_request_holds_it_on_reopen(tmp_path, monkeypatch, shard):
    from twobyteasr.providers import local_caption_retry
    run, state, calls = task(tmp_path, monkeypatch, use_cache=bool(shard), shard=shard)
    # Same synthetic sender, now forbid every assumption that the request was free.
    monkeypatch.setattr(local_caption_retry, 'local_caption_endpoint', lambda *_: False)
    state.abort_first = True
    with pytest.raises(CancelledError):
        run(resume=False)
    assert calls == [[1,2,3,4]]
    state.abort_first = state.cut = False
    pending = run()
    assert calls == [] and pending.pending_ranges[0]["reason"] == "submission_uncertain"
    assert pending.pending_ranges[0]["source_segment_ids"] == [1,2,3,4]


def test_duplicate_json_key_does_not_authorise_a_tree_of_followup_requests(tmp_path, monkeypatch):
    run, state, calls = task(tmp_path, monkeypatch)
    def duplicate(*args, **kwargs):
        calls.append(1)
        return '{"lines":[],"li\\u006ees":["擅自改稿"]}'
    monkeypatch.setattr(grouping, "provider_for_stage", lambda *a,**kw: SimpleNamespace(complete=duplicate))
    answer = run(resume=False)
    assert not answer.validated and calls == [1]
    assert len(answer.pending_ranges) == 1
    assert answer.pending_ranges[0]["source_segment_ids"] == [1,2,3,4]


def test_local_final_pass_keeps_adjacent_protected_lines_separate_at_fractional_fps():
    from twobyteasr.recognition.pipeline_runtime import finalize_cues
    for point in (.332, 10794.011, 21581.249):
        source = [core.SpeechSegment(1,point+4.482,point+5.914,"先存个档",.9,[],"S00"),
                  core.SpeechSegment(2,point+5.914,point+7.808,"再打开地图",.9,[],"S00")]
        with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
            lines = grouping.group_subtitles(source, use_ai=False, protect_all_source_boundaries=True, max_workers=1)
            assert [c.text for c in lines] == [r.text for r in source]
            final = finalize_cues(list(lines), source, [], [], 21600, 24000/1001, core)
            assert [c.text for c in final] == [r.text for r in source]
            assert final[0].end <= final[1].start and abs(final[1].start-source[1].start) < .042
