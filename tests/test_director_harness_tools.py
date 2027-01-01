"""The official endpoints, real local media, disk round trips, and creator-only locks."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading

import pytest

from tests.story_director_fixture import episode, plans, recording
from tests.test_mcp_bridge import application, bridge, call, run_until
from twobyteasr.automation.director_cli import read_project
from twobyteasr.local_mcp.director_harness_tools import (
    DIRECTOR_TOOLS, Director, DraftError, _hash, decode, encode,
)
from twobyteasr.timeline.story_solver import STORY_PLAN_SCHEMA

ROOT = Path(__file__).resolve().parents[1]
INSPECT, VALIDATE, APPLY, CONTEXT, EXPLAIN = DIRECTOR_TOOLS


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    path = tmp_path_factory.mktemp("source") / "episode.mp4"
    recording(path, 144)
    return episode(path, 50)


@pytest.fixture
def opened(tmp_path, source):
    path = tmp_path / "原素材.2byteproj"
    path.write_bytes(source.read_bytes())
    project = read_project(path)
    director = Director(project, path)
    return director, plans(director.dossier)


def test_plan_schema_cli_is_identical_to_the_registered_definition():
    result = _cli(INSPECT, "--section", "schema")
    assert result == {"ok": True, "schema": STORY_PLAN_SCHEMA}


def test_atomic_all_or_none_non_destructive_and_repeat_safe(opened):
    director, ideas = opened
    path, store = director.path, director.store
    old = path.read_bytes(), director.project.to_dict()
    for versions in ([], ideas * 2, None, "one"):
        assert director.run(APPLY, plans=versions)["errors"][0]["code"] == "batch_size"
    broken = deepcopy(ideas)
    broken[2]["beats"][-1]["event_id"] = "NO-SUCH-EVENT"
    failure = director.run(APPLY, plans=broken)
    assert not failure["ok"] and failure["written"] == 0
    assert failure["errors"][0]["path"] == "/plans/2/beats/11/event_id"
    assert director.run(VALIDATE, plan=ideas[0])["ok"]
    assert not store.path.exists()
    receipt = director.run(APPLY, plans=ideas)
    assert len(receipt["drafts"]) == 3
    same = director.run(APPLY, plans=ideas)
    assert same["batch_id"] == receipt["batch_id"] and same["already_written"]
    assert (path.read_bytes(), director.project.to_dict()) == old
    for draft in receipt["drafts"]:
        saved = store.get(draft["draft_id"])
        assert director.checked(draft["draft_id"], draft["revision"]) == saved["solution"]
        k = saved["solution"]["cuts"][3]["event_id"]
        answer = director.run(EXPLAIN, draft_id=draft["draft_id"], event_id=k)
        assert answer["cut"]["why"] and answer["evidence"]["cues"]
    assert director.run(APPLY, undo_batch_id=receipt["batch_id"], batch_revision=receipt["batch_revision"])["ok"]
    assert store.latest() is None and (path.read_bytes(), director.project.to_dict()) == old


def test_creator_locks_redraft_reopen_stale_and_undo(opened):
    director, ideas = opened
    first = director.apply(ideas)
    draft = first["drafts"][0]
    keys = [ideas[0]["beats"][i]["event_id"] for i in (1, 6, 11)]
    updated = director.store.set_locks(draft["draft_id"], draft["revision"], keys)
    with pytest.raises(DraftError, match="变化"):
        director.store.set_locks(draft["draft_id"], draft["revision"], [])
    fresh = Director(read_project(director.path), director.path)
    ctx = fresh.run(CONTEXT, draft_id=draft["draft_id"])
    assert [c["event_id"] for c in ctx["locked"]] == keys
    assert len(ctx["slots_ms"]) == 3 and ctx["redraft"]["revision"] == _hash(updated)
    overview = fresh.inspect()["dossier"]
    assert len(encode(overview).encode()) <= 4096 and overview["revision"] == ideas[0]["dossier_revision"]
    locks = fresh.inspect(section="locks")["dossier"]["locks"]
    assert [c["event_id"] for c in locks if c["kind"] == "draft"] == keys
    assert all(c["draft_id"] == draft["draft_id"] for c in locks if c["kind"] == "draft")
    assert not any(c["kind"] == "draft" for c in fresh.dossier.locks)
    proposal = ctx["plan"]
    proposal["title"] = "保留三刀"
    proposal["beats"][2], proposal["beats"][3] = proposal["beats"][3], proposal["beats"][2]
    for change, code in ((dict(locked_event_ids=[]), "locked_change"),
                         (dict(must_keep=[]), "required_change"), (dict(target_ms=90000), "target_changed")):
        assert fresh.run(VALIDATE, plan=dict(proposal, **change))["errors"][0]["code"] == code
    moved = deepcopy(proposal)
    moved["beats"][1]["cause"] = "换一个理由"
    assert fresh.run(VALIDATE, plan=moved)["errors"][0]["code"] == "locked_change"
    second = fresh.run(APPLY, plans=[proposal])
    assert second["ok"], second
    again = fresh.context(second["drafts"][0]["draft_id"])
    for a, b in zip(ctx["locked"], again["locked"]):
        for name in ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms", "clip_id",
                     "audio_in_ms", "audio_out_ms", "transition", "why", "cause", "event_id"):
            assert a[name] == b[name]
    assert not fresh.run(APPLY, undo_batch_id=first["batch_id"], batch_revision=first["batch_revision"])["ok"]
    assert fresh.run(APPLY, undo_batch_id=second["batch_id"], batch_revision=second["batch_revision"])["ok"]
    assert fresh.store.latest()["batch_id"] == first["batch_id"]
    fresh.store.set_locks(draft["draft_id"], _hash(updated), keys[:1])
    assert fresh.run(VALIDATE, plan=proposal)["errors"][0]["code"] == "stale_draft"
    assert fresh.run(CONTEXT, draft_id=second["drafts"][0]["draft_id"])["errors"][0]["code"] == "unknown_draft"


def test_manually_changed_solution_or_source_cannot_be_adopted(opened):
    director, ideas = opened
    director.apply(ideas)
    store = director.store
    batch = store.latest()
    draft = batch["drafts"][0]
    draft["solution"]["cuts"][0]["source_out_ms"] = 9999999999
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE batches SET payload=?", (encode(batch),))
    with pytest.raises(DraftError, match="变化"):
        director.checked(draft["draft_id"], _hash(draft))
    director.project.cues[0].text = "用户改过"
    live = Director(director.project, director.path)
    assert live.run(VALIDATE, plan=ideas[1])["errors"][0]["code"] == "stale_dossier"
    assert not director.run(APPLY, plans=[ideas[1]])["ok"]


@pytest.mark.parametrize("part", ["start", "end", "sound", "missing"])
def test_check_every_candidate_against_real_stream_bounds(opened, monkeypatch, part):
    from dataclasses import replace
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    director, ideas = opened
    idea = ideas[-1]
    last = director.dossier.by_id[idea["beats"][-1]["event_id"]]
    snapshot = GLOBAL_MEDIA_SERVICE.metadata(director.project.media.path)
    if part == "start":
        meta = replace(snapshot, video_start_ms=last["start_ms"] + 1)
    elif part == "end":
        meta = replace(snapshot, video_stream_end_ms=last["end_ms"] - 1)
    elif part == "sound":
        meta = replace(snapshot, audio_streams=(dict(snapshot.audio_streams[0], duration_ms=300),))
    else:
        meta = replace(snapshot, has_video=False)
    monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, "metadata", lambda *_: meta)
    result = director.run(APPLY, plans=[idea])
    assert result["errors"][0]["code"] == {"start": "picture_range", "end": "picture_range",
                                          "sound": "sound_range", "missing": "source_unverified"}[part]
    assert not director.store.path.exists()


def test_stale_unrelated_or_malformed_input_never_opens_an_arbitrary_target(opened):
    director, ideas = opened
    case = dict(ideas[0], source="fake")
    assert not director.run(VALIDATE, plan=case)["ok"]
    assert not director.run(APPLY, plans=ideas, file="x")["ok"]
    assert not director.run(CONTEXT, draft_id="unused", locks=[])["ok"]
    for bad in ('{"version":1,"version":2}', '{"time":NaN}'):
        with pytest.raises(ValueError):
            decode(bad)
    untouched = b"creator data"
    director.store.path.write_bytes(untouched)
    assert not director.run(APPLY, plans=ideas)["ok"]
    assert director.store.path.read_bytes() == untouched


def test_lock_and_apply_requests_are_revision_guarded(opened):
    director, ideas = opened
    first = director.apply(ideas)
    identity = first["drafts"][0]["draft_id"]
    ctx = director.context(identity)
    result = director.validate(ctx["plan"])
    stored = director.store.get(identity)
    director.store.set_locks(identity, _hash(stored), [ideas[0]["hook"]])
    with pytest.raises(DraftError):
        director.store.publish([dict(draft_id="lost", plan=ctx["plan"], solution=result, locks=[])])
    assert director.store.latest()["batch_id"] == first["batch_id"]


def _cli(*args, launcher=False, payload=None, code=0, cwd=ROOT, env=None):
    command = [str(ROOT / "quick_start.py"), "--director"] if launcher else [
        "-m", "twobyteasr.automation.director_cli"]
    proc = subprocess.run([sys.executable, "-X", "utf8", *command, *map(str, args)],
                          input=encode(payload).encode() if payload is not None else None, capture_output=True,
                          cwd=cwd, timeout=40, env=env)
    assert proc.returncode == code, (proc.stdout[:600], proc.stderr[-900:])
    return json.loads(proc.stdout.decode("utf-8"))


def test_both_cli_entries_all_five_methods_and_read_only_source(opened, tmp_path):
    director, ideas = opened
    raw = director.path.read_bytes()
    args = ("--project", director.path)
    first = _cli(INSPECT, *args, "--level", "L1", "--format", "jsonl")
    assert first["dossier_revision"] == director.dossier.revision
    assert json.loads(first["dossier"]["jsonl"].splitlines()[0]) == director.dossier.events[0]
    invalid = _cli(VALIDATE, *args, "--input", "-", payload={"plan": dict(ideas[0], hack=True)}, code=2)
    assert invalid["errors"][0]["code"] == "schema"
    assert _cli(VALIDATE, *args, "--input", "-", payload={"plan": ideas[0]}, launcher=True)["ok"]
    assert not director.store.path.exists()
    batch = tmp_path / "三版.json"
    batch.write_text(encode({"plans": ideas}), encoding="utf8")
    result = _cli(APPLY, "--project", director.path.name, "--input", batch.name, launcher=True, cwd=tmp_path,
                  env=dict(os.environ, TWOBYTEASR_INVOKER_CWD=str(tmp_path)))
    draft = result["drafts"][0]["draft_id"]
    assert _cli(CONTEXT, *args, "--draft-id", draft)["locked"] == []
    answer = _cli(EXPLAIN, *args, "--draft-id", draft, "--event-id", ideas[0]["hook"])
    assert answer["cut"]["event_id"] == ideas[0]["hook"]
    assert _cli(APPLY, *args, "--undo-batch-id", result["batch_id"],
                "--batch-revision", result["batch_revision"])["ok"]
    assert director.path.read_bytes() == raw and director.store.latest() is None


def test_pipe_rejects_wrong_project_stale_revision_and_denied_write(bridge, opened):
    active, page, _ = bridge
    director, ideas = opened
    page.project, page.session.project_path = director.project, str(director.path)
    args = dict(project_id=director.project.project_id, revision=active.revision, plans=ideas)
    with pytest.raises(RuntimeError, match="wrong_project"):
        call(APPLY, **dict(args, project_id="other"))
    with pytest.raises(RuntimeError, match="stale_revision"):
        call(APPLY, **dict(args, revision=active.revision + 1))
    page._caption_draft = object()
    with pytest.raises(RuntimeError, match="busy"):
        call(APPLY, **args)
    page._caption_draft = None
    active.settings.update(allow_edits=False)
    with pytest.raises(RuntimeError, match="not_permitted"):
        call(APPLY, **args)
    assert call(VALIDATE, plan=ideas[0])["ok"]
    assert not director.store.path.exists()
    active.settings.update(scope="library")
    with pytest.raises(RuntimeError, match="out_of_scope"):
        call(INSPECT)


def test_real_mcp_stdio_to_gui_pipe_all_five(bridge, opened):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    active, page, _ = bridge
    director, ideas = opened
    page.project, page.session.project_path = director.project, str(director.path)
    orig = director.path.read_bytes()
    env = {k: os.environ[k] for k in ("TWOBYTEASR_TEST_ROOT", "2BYTEASR_USER_DATA_ROOT", "LOCALAPPDATA")
           if k in os.environ}
    params = StdioServerParameters(command=sys.executable, args=["-B", str(ROOT / "quick_start.py"), "--mcp-stdio"],
                                   env=env, cwd=str(ROOT))
    result = {}

    async def check():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name: t for t in (await session.list_tools()).tools if t.name.startswith("director_")}
                assert set(tools) == set(DIRECTOR_TOOLS)
                for name, tool in tools.items():
                    assert tool.annotations.read_only_hint == (name != APPLY)
                schema = await session.read_resource("tubai://director/story-cut-plan/v1")
                assert json.loads(schema.contents[0].text) == STORY_PLAN_SCHEMA

                async def use(name, **kwargs):
                    answer = await session.call_tool(name, kwargs)
                    assert not answer.is_error, answer.content
                    return answer.structured_content or json.loads(answer.content[0].text)

                meta = await use(INSPECT)
                assert meta["dossier_revision"] == director.dossier.revision
                l2 = await use(INSPECT, level="L2", event_id=ideas[0]["hook"])
                assert l2["dossier"]["cues"]
                assert (await use(VALIDATE, plan=ideas[0]))["ok"]
                write = dict(project_id=meta["project_id"], revision=meta["revision"])
                batch = await use(APPLY, **write, plans=ideas)
                assert batch["ok"] and len(batch["drafts"]) == 3
                draft_id = batch["drafts"][0]["draft_id"]
                assert (await use(CONTEXT, draft_id=draft_id))["slots_ms"]
                assert (await use(EXPLAIN, draft_id=draft_id, event_id=ideas[0]["hook"]))["cut"]["why"]
                assert (await use(APPLY, **write, undo_batch_id=batch["batch_id"],
                                  batch_revision=batch["batch_revision"]))["ok"]
                result["done"] = True

    def runner():
        try:
            asyncio.run(asyncio.wait_for(check(), timeout=38))
        except BaseException as exc:
            result["error"] = exc

    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    run_until(lambda: not worker.is_alive(), 45)
    if "error" in result:
        raise result["error"]
    assert result["done"] and page.undo_stack.index() == 0
    assert director.path.read_bytes() == orig and director.store.latest() is None


def test_duplicate_fields_rejected_and_explicit_w11_analysis_never_overwrites(tmp_path):
    source = tmp_path / "local.mp4"
    recording(source, 9)
    path = episode(source, 3)
    old = path.read_bytes()
    args = ("prepare-evidence", "--project", path, "--timeout", "30")
    env = dict(os.environ, TWOBYTEASR_ASR_NEXTGEN="1")
    assert _cli(*args, code=2, env=dict(env, TWOBYTEASR_ASR_NEXTGEN="0"))["ok"] is False
    analysis = _cli(*args, env=env)
    assert analysis["ok"] and analysis["counts"]["peaks"] > 0
    evidence = path.with_suffix(".director-evidence.json")
    assert evidence.is_file() and _cli(INSPECT, "--project", path, "--level", "L2", "--start-ms", 0,
                                       "--end-ms", 8000)["dossier"]["peaks"]
    before = evidence.read_bytes()
    assert not _cli(*args, code=2, env=env)["ok"]
    assert path.read_bytes() == old and evidence.read_bytes() == before
    bad = tmp_path / "broken.json"
    bad.write_text('{"plans":[],"plans":[]}', encoding="utf8")
    assert not _cli(APPLY, "--project", path, "--input", bad, code=2)["ok"]


def test_guide_plan_schema_and_executable_walkthrough(opened, tmp_path):
    from jsonschema import Draft202012Validator
    director, _ = opened
    doc = (ROOT / "docs/director-harness-guide.zh-CN.md").read_text("utf8")
    example = doc.split("```json\n")[2].split("```")[0]
    Draft202012Validator(STORY_PLAN_SCHEMA).validate(json.loads(example))
    script = tmp_path / "try_director.py"
    script.write_text(doc.split("```python\n")[1].split("```")[0], encoding="utf8")
    before = director.path.read_bytes()
    result = subprocess.run([sys.executable, "-X", "utf8", str(script), str(director.path)],
                            capture_output=True, cwd=ROOT, timeout=65)
    assert result.returncode == 0, result.stderr[-1000:]
    assert director.store.latest()["drafts"][0]["solution"]["title"] == "接入检查"
    assert director.path.read_bytes() == before


def test_nonzero_container_stamp_and_late_audio_use_only_one_origin(opened, monkeypatch):
    from dataclasses import replace
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    director, ideas = opened
    idea = ideas[0]
    meta = GLOBAL_MEDIA_SERVICE.metadata(director.project.media.path)
    for start, duration, ok in ((0, meta.duration_ms, True), (500, meta.duration_ms - 500, False),
                                (500, 0, False)):
        snapshot = replace(meta, video_start_ms=1400., container_start_ms=1400.,
                           audio_streams=(dict(meta.audio_streams[0], start_ms=start, duration_ms=duration),))
        monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, "metadata", lambda *_: snapshot)
        current = Director(director.project, director.path)
        result = current.validate(idea)
        assert result["ok"] == ok, result
        if not ok:
            assert result["errors"][0]["code"] == "sound_range"


def test_older_review_cannot_change_locks_under_a_newer_batch(opened):
    director, ideas = opened
    first = director.apply(ideas)
    now = first["drafts"][0]
    chosen = [ideas[0]["beats"][i]["event_id"] for i in (2, 6, 10)]
    store = director.store
    pinned = store.set_locks(now["draft_id"], now["revision"], chosen)
    ctx = director.context(now["draft_id"])
    assert all(c["locked"] and c["removal_impact"]["prohibited"] for c in ctx["locked"])
    cut = director.explain(now["draft_id"], chosen[0])["cut"]
    assert cut["locked"] and cut["removal_impact"]["prohibited"]
    second = director.apply([ctx["plan"]])
    with pytest.raises(DraftError, match="刷新"):
        store.set_locks(now["draft_id"], _hash(pinned), [])
    newest = second["drafts"][0]
    third = director.apply([director.context(newest["draft_id"])["plan"]])
    last = third["drafts"][0]
    assert director.checked(last["draft_id"], last["revision"])["ok"]
    assert [c["event_id"] for c in director.context(last["draft_id"])["locked"]] == chosen
    for b in (third, second):
        assert store.undo(b["batch_id"], b["batch_revision"])["ok"]
    assert store.latest()["batch_id"] == first["batch_id"]
    store.set_locks(now["draft_id"], _hash(pinned), [])
    cut = director.explain(now["draft_id"], chosen[0])["cut"]
    assert not cut["locked"] and not cut["removal_impact"]["prohibited"]


def test_cli_detects_concurrent_save_before_publication(opened, monkeypatch, tmp_path):
    from twobyteasr.automation import director_cli
    d, ideas = opened
    saved = tmp_path / "request.json"
    saved.write_text(encode({"plans": ideas}), encoding="utf8")
    original = Director.prepare_batch

    def racing(self, plans):
        prepared = original(self, plans)
        self.path.write_bytes(self.path.read_bytes() + b" ")
        return prepared

    monkeypatch.setattr(Director, "prepare_batch", racing)
    response = director_cli._execute([APPLY, "--project", str(d.path), "--input", str(saved)])
    assert not response["ok"] and not d.store.path.exists()


@pytest.mark.parametrize("mode", ["missing", "undecodable", "muted", "picture_only"])
def test_only_the_audible_linked_streams_must_be_available(opened, monkeypatch, mode):
    from dataclasses import replace
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    director, _ = opened
    meta = GLOBAL_MEDIA_SERVICE.metadata(director.project.media.path)
    if mode == "missing":
        director.project.audio_tracks[0].clips[0].stream_index = 1
    if mode == "muted":
        director.project.video_tracks[0].muted = True
    if mode == "picture_only":
        director.project.video_tracks[0].clips[0].audio_enabled = False
    snapshot = replace(meta, audio_streams=(dict(meta.audio_streams[0], decodable=False),))
    monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, "metadata", lambda *_: snapshot)
    service = Director(director.project, director.path)
    plan = plans(service.dossier)[0]
    response = service.validate(plan)
    if mode in ("missing", "undecodable"):
        assert response["errors"][0]["code"] == "sound_stream"
    else:
        assert response["ok"], response


def test_delayed_probe_of_same_file_does_not_invalidate_a_saved_cli_draft(opened):
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    from twobyteasr.projects.studio_project import hydrate_media_contract
    from twobyteasr.studio.harness_dossier import export_evidence, project_revision
    director, ideas = opened
    p = director.project
    before = project_revision(p)
    analysis = export_evidence(p, peaks=[(200, .2)], evidence_dir=director.path.parent)
    director.path.with_suffix(".director-evidence.json").write_text(encode(analysis), "utf8")
    cli = Director(p, director.path)
    batch = cli.apply(plans(cli.dossier))
    draft = batch["drafts"][0]
    identity = GLOBAL_MEDIA_SERVICE.metadata(p.media.path).to_dict()
    assert not p.media_pool[0].audio_metadata
    hydrate_media_contract(p, identity, source_path=p.media.path)
    assert p.media_pool[0].audio_metadata and project_revision(p) == before
    assert Director(p, director.path).checked(draft["draft_id"], draft["revision"])["ok"]
    p.audio_tracks[0].muted = True
    assert project_revision(p) != before
    p.audio_tracks[0].muted = False
    p.media_pool[0].duration_ms -= 1
    assert project_revision(p) != before


@pytest.mark.parametrize("suffix", [".mkv", ".mp4"])
def test_a_real_audio_only_tail_is_not_footage(tmp_path, suffix):
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project
    target = tmp_path / ("short-picture" + suffix)
    subprocess.run([str(ffmpeg_tool()), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=s=128x72:r=10:d=10", "-f", "lavfi", "-i", "sine=frequency=310:d=15",
                    "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p",
                    "-c:a", "pcm_s16le" if suffix == ".mkv" else "aac", str(target)], check=True, timeout=25)
    p = SubtitleProject(media=StudioMedia(str(target), duration_ms=15000),
                        cues=[StudioCue("a", 2000, 4000, "有画面"), StudioCue("b", 12000, 14000, "只有声音")])
    p.validate()
    path = save_project(p, target.with_suffix(".2byteproj"))
    service = Director(p, path)
    plan = plans(service.dossier, 2)[0]
    answer = service.validate(plan)
    assert not answer["ok"] and answer["errors"][0]["code"] in {"source_unverified", "picture_range"}
    plan["beats"] = plan["beats"][1:]
    plan.update(hook=plan["beats"][0]["event_id"], must_keep=[], target_ms=2000)
    assert service.validate(plan)["ok"]
