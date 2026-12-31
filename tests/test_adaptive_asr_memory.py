"""Evidence, identity and privacy contracts for Adaptive ASR Memory."""
from types import SimpleNamespace as NS
import threading

import pytest
from twobyteasr.glossary.adaptive_intent import classify
from twobyteasr.glossary.adaptive_memory import Store, Outdated
from twobyteasr.glossary.adaptive_policy import Plan

CTX = dict(game="洛克王国",streamer="兔同学",model="qwen",language="zh",project="proj",media="new")


def event(n=0, **overrides):
    item = dict(CTX, media=f"src-{n}", project=f"proj-{n}", cue="c", node=f"n-{n}", origin="explicit",
                action="text", before="十亿之境", after="拾忆之境", kind="name", start_ms=10,end_ms=1100)
    return {**item, **overrides}


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path/"memory.sqlite3") as db:
        yield db


@pytest.mark.parametrize("a,b,label", [
    ("我我我觉得","我觉得","stutter"),("哈哈哈哈哈","哈哈","stutter"),("这太好啦","这太好","filler"),
    ("这个东西真的非常厉害","神中神","rewrite"),("卧槽","我靠","sensitive"),
    ("异色血买","异色血脉","homophone"),("十亿之境","拾忆之境","name"),
    ("这个出奇异血脉可","这个出奇异血脉","tail"),("珍惜彼此","","unknown"),
    ("Hello!","hello","format"),("こんにちは。","こんにちは","format"),
    ("讓我們去看","讓我們去看吧","omission"),("S01","S01","unknown"),
])
def test_intent(a,b,label):
    assert classify(a,b)==label


def train(store):
    store.configure(dict(mode="auto"))
    assert store.record([event(i) for i in range(3)])==3
    return store.page()[0][0]


def test_duplicates_undo_redo_and_negative_feedback(store):
    rule=train(store)
    store.record([event(2, project="copy",node="copied")]*2)
    assert store.summary()["high"]==1
    assert store.page()[0][0]["positive"]==3
    store.move("proj-1",["n-1"],[])
    assert store.summary()["high"]==0
    store.move("proj-1",[],["n-1"])
    assert store.summary()["high"]==1
    p=Plan(store,CTX,job="new-job")
    got=p.evaluate("拿到十亿之境",alternatives={"firered":"拾忆之境"})
    assert got and got["outcome"]=="applied" and got["after_text"]=="拿到拾忆之境"
    assert not p.evaluate(got["after_text"])
    store.log_applications([dict(got,job=p.job,project="proj",cue="c",media="new",start_ms=10,end_ms=1100)],p.fence)
    reverse=event(4,before=got["after_text"],after=got["before_text"],origin="user_edit",**CTX)
    store.record([reverse])
    assert not p.valid()
    assert store.summary()["reversed"]==1
    assert not Plan(store,CTX).evaluate("拿到十亿之境",alternatives={"firered":"拾忆之境"})
    store.move("proj",["n-4"],[])
    assert store.summary()["high"]==1


def test_controls_and_competing_intent(store):
    r=train(store)
    for k,v in [("game","竞速"),("streamer","另一位"),("language","ja")]:
        assert not Plan(store,dict(CTX,**{k:v})).words
    p=Plan(store,CTX)
    assert not p.cloud_pairs(["十亿之境"])
    assert not p.evaluate("这款游戏流水超过十亿")
    assert not p.evaluate("十亿之境",manual=True)
    assert not p.evaluate("十亿之境",locked=True)
    assert not Plan(store,CTX,protected={"十亿之境"}).evaluate("十亿之境")
    store.configure({"shadow":True,"cloud":True})
    p=Plan(store,CTX)
    assert p.evaluate("十亿之境",alternatives={"aed":"拾忆之境"})["outcome"]=="shadow"
    assert not p.cloud_pairs(["十亿之境"])
    store.configure({"shadow":False})
    assert Plan(store,CTX).cloud_pairs(["十亿之境"])==[["十亿之境","拾忆之境"]]
    assert not Plan(store,CTX).cloud_pairs(["流水超过十亿"])
    store.record([event(9, after="失忆之境")])
    assert not Plan(store,CTX).evaluate("十亿之境",alternatives={"firered":"拾忆之境"})
    store.manage([r["id"]],"pause")
    assert not Plan(store,CTX).words


def test_no_self_training_and_source_copies_do_not_count(store):
    store.record([event(i,origin=x) for i,x in enumerate(["asr","llm","safe_fix","import","system"])])
    assert store.summary()["total"]==0
    store.record([event(i,media="one",origin="search_replace") for i in range(1000)])
    assert store.page()[0][0]["positive"]==1
    assert store.summary()["high"]==0
    with pytest.raises(ValueError):
        store.configure({"streamer":"S00"})


def test_clear_and_import_never_recreate_trust(store,tmp_path):
    train(store)
    old=store.settings()
    out=tmp_path/"memory.json"
    store.export_file(out)
    assert "src-1" not in out.read_text("utf8")
    store.clear()
    with pytest.raises(Outdated):
        store.record([event(3)],expected=old)
    assert store.record([event(4)])==0
    assert store.import_file(out)==1
    assert not store.import_file(out)
    assert store.page()[0][0]["status"]=="paused"
    store.undo_import(store.imports()[0]["id"])
    assert store.summary()["total"]==0


def test_engine_corruption_recovery_and_fenced_work(tmp_path):
    from twobyteasr.glossary.adaptive_service import Engine
    path=tmp_path/"bad.sqlite3"
    path.write_bytes(b"not a database"*200)
    engine=Engine(path)
    try:
        assert engine.ready.exception(timeout=2)
        assert engine.config["mode"]=="off"
        assert engine.submit("repair").result(timeout=3)
        engine.submit("configure",{"mode":"observe"}).result(timeout=3)
        gate=threading.Event()
        engine.submit(lambda db: gate.wait(2))
        stale=engine.capture([event(1)])
        clear=engine.submit("clear")
        gate.set()
        assert isinstance(stale.exception(timeout=3),Outdated)
        clear.result(timeout=3)
        assert engine.submit("summary").result(timeout=3)["total"]==0
    finally:
        engine.close()


def test_measured_independent_corroboration_is_not_a_second_vote(store):
    import marshal
    item=event(0,origin="user_edit",before="异色血买",after="异色血脉")
    raw=dict(primary_source="moss",text=item["before"],firered_text=item["after"],start_ms=10,end_ms=1100)
    store.record([dict(item,_evidence=marshal.dumps(raw))])
    rule=store.page()[0][0]
    assert rule["supported"]==1 and rule["positive"]==1
    assert store.evidence(rule["id"])[0]["details"]["independent_model"]=="firered"
    store.record([dict(item,_evidence=marshal.dumps(dict(raw,primary_source="firered")),media="copy2",node="different")])
    assert store.page()[0][0]["supported"]==1


def test_v1_migration_and_import_do_not_grant_consent(store):
    store.db.execute("DROP TABLE profiles")
    store.db.execute("PRAGMA user_version=1")
    with Store(store.path) as upgraded:
        assert not upgraded.profile("p")
        assert not upgraded.settings()["cloud"]
        assert upgraded.db.execute("PRAGMA user_version").fetchone()[0]==2


def test_retry_receipt_is_bound_to_the_actual_caption_and_interval(store):
    rule=train(store)
    row=dict(rule=rule["id"],version=rule["version"],job="same-task",project="same-project",
             media="same-source",cue="same-id",start_ms=100,end_ms=830,
             before_text="原始标题",after_text="修正标题",outcome="applied",reason="approved")
    fence=store.settings()
    first=store.stage_applications([row],fence)
    retry=dict(row,start_ms=140,end_ms=890,before_text="更新的原文",after_text="本次修正")
    second=store.stage_applications([retry],fence)
    simultaneous=store.stage_applications([retry],fence)
    store.finish_applications(first,False)
    store.finish_applications(simultaneous,False)
    store.finish_applications(second,True)
    receipts=store.applications(project=row["project"])
    assert len(receipts)==1
    assert all(receipts[0][k]==retry[k] for k in ("start_ms","end_ms","before_text","after_text"))
    again=store.stage_applications([retry],fence)
    store.finish_applications(again,True)
    assert len(store.applications())==1


@pytest.mark.parametrize("change",["media","clock","rule"])
def test_reversion_cannot_vote_against_another_source_clock_or_definition(store,change):
    rule=train(store)
    row=dict(rule=rule["id"],version=rule["version"],job="job",project="proj",media="original",
             cue="c",start_ms=100,end_ms=800,before_text="十亿之境",after_text="拾忆之境",
             outcome="applied",reason="approved")
    store.log_applications([row],store.settings())
    if change=="rule":
        store.manage([rule["id"]],"edit",source="新的错误",target="新的修正")
    store.record([event(42,project="proj",media="foreign" if change=="media" else "original",
                        start_ms=120 if change=="clock" else 100,end_ms=800,origin="user_edit",
                        before=row["after_text"],after=row["before_text"])])
    assert store.summary()["reversed"]==0


    assert store.page()[1]==1


def test_unverified_audio_can_only_suggest(store):
    train(store)
    plan=Plan(store,dict(CTX,media=""))
    hit=plan.evaluate("十亿之境",alternatives={"firered":"拾忆之境"})
    assert hit["outcome"]=="suggested" and "无唯一音源" in hit["reason"]


def test_two_same_rule_reversions_stay_negative_after_first_changes_grade(store):
    rule=train(store)
    rows=[dict(rule=rule["id"],version=rule["version"],job="test",project="proj",media="new",
               cue=key,start_ms=start,end_ms=start+700,before_text="十亿之境",after_text="拾忆之境",
               outcome="applied",reason="confirmed") for key,start in (("a",0),("b",1500))]
    store.log_applications(rows,store.settings())
    for j,r in enumerate(rows):
        store.record([event(j+10,project="proj",media="new",job="test",cue=r["cue"],origin="user_edit",
                            start_ms=r["start_ms"],end_ms=r["end_ms"],before="拾忆之境",after="十亿之境")])
    assert store.summary()["reversed"]==2
    assert store.page()[1]==1
