"""Production persistence/queue checks with isolated, locally generated input."""
import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import wave

import pytest

from twobyteasr.recognition_result import (
    RecognitionResultMismatch, committed_result_reference, media_identity_for_task,
    recognition_project_path, verify_result_reference,
)
from twobyteasr.runtime import RuntimeContext, activate_runtime_context
from twobyteasr.service import CancellationToken, RunOptions, run_media_queue
from twobyteasr.studio_project import create_studio_outputs, load_project, save_project
from tests.test_service_layer import FakeLegacy, FakePipeline


def media(tmp_path, relative="same.wav", value=0):
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(int(value).to_bytes(2, "little", signed=True) * 16000)
    return path


def cues(text="本次字幕"):
    return [SimpleNamespace(cue_id="c1", start=.1, end=.6, text=text, speaker="S01")]


@pytest.fixture
def owned_library(tmp_path, monkeypatch):
    import twobyteasr.studio_project as storage
    root = tmp_path / "Projects"
    monkeypatch.setattr(storage, "project_library_root", lambda *a, **k: root)
    return root


def create(path, job, text="本次字幕", target="", snapshot=None):
    identity = media_identity_for_task(path, RuntimeContext())
    return create_studio_outputs(path, cues(text), txt_path="", target_project_path=target,
        generation_metadata={"job_id": job, "media_identity": identity}, recognition_snapshot=snapshot)


def test_same_basename_and_same_source_new_jobs_keep_independent_projects(tmp_path, owned_library):
    first_media = media(tmp_path, "A/same.wav", 0)
    second_media = media(tmp_path, "B/same.wav", 500)
    a = create(first_media, "a")
    a_path = Path(a["project"])
    old = load_project(a_path)
    old.cues[0].text = "旧工程人工编辑"
    save_project(old, a_path)
    before = a_path.read_bytes()
    b = create(second_media, "b", "另一个同名文件")
    c = create(first_media, "c", "同源新任务")
    projects = [load_project(r["project"]) for r in (a, b, c)]
    assert len({r["project"] for r in (a, b, c)}) == 3
    assert len({p.project_id for p in projects}) == 3
    assert a_path.read_bytes() == before
    assert verify_result_reference(b["result_ref_json"]).cues[0].text == "另一个同名文件"
    assert verify_result_reference(c["result_ref_json"]).cues[0].text == "同源新任务"


def test_same_job_delivery_idempotent_and_conflicting_or_edited_result_protected(tmp_path, owned_library):
    path = media(tmp_path)
    first = create(path, "same-job")
    target = Path(first["project"])
    before = target.read_bytes(), target.stat().st_mtime_ns
    duplicate = create(path, "same-job")
    assert duplicate == first
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    with pytest.raises(ValueError, match="同一识别任务"):
        create(path, "same-job", "不同晚到结果")
    assert target.read_bytes() == before[0]
    edited = load_project(target)
    edited.cues[0].text = "后续人工编辑"
    save_project(edited, target)
    edited_bytes = target.read_bytes()
    with pytest.raises(RecognitionResultMismatch):
        create(path, "same-job")
    assert target.read_bytes() == edited_bytes
    assert len(list(owned_library.glob("*/*.2byteproj"))) == 1


def test_another_job_cannot_overwrite_explicit_target(tmp_path, owned_library):
    path = media(tmp_path)
    first = create(path, "job-a")
    before = Path(first["project"]).read_bytes()
    with pytest.raises(ValueError, match="其它任务"):
        create(path, "job-b", target=first["project"])
    assert Path(first["project"]).read_bytes() == before


@pytest.mark.parametrize("change", ["path", "project_id", "job_id", "revision", "media", "text", "time", "count"])
def test_reference_rejects_wrong_loaded_result(tmp_path, owned_library, change):
    result = create(media(tmp_path), "ref-job")
    ref = json.loads(result["result_ref_json"])
    project = load_project(result["project"])
    requested = result["project"]
    if change == "path": requested = str(tmp_path / "other.2byteproj")
    elif change == "project_id": project.project_id = "wrong-id"
    elif change == "job_id": project.generation_metadata["recognition_result"]["job_id"] = "wrong-job"
    elif change == "revision": project.generation_metadata["recognition_result"]["result_revision"] = "wrong-revision"
    elif change == "media": project.generation_metadata["media_identity"]["fingerprint"] = "wrong-input"
    elif change == "text": project.cues[0].text = "过期内容"
    elif change == "time": project.cues[0].end_ms += 10
    else: project.cues = []
    with pytest.raises(RecognitionResultMismatch):
        verify_result_reference(ref, project=project, project_path=requested)


def test_same_path_same_stat_changed_bytes_have_distinct_cache_identity_once_per_job(tmp_path, monkeypatch):
    path = media(tmp_path)
    stat = path.stat()
    opened = []
    original = Path.open
    def observe(self, mode="r", *a, **k):
        if self == path and mode == "rb": opened.append(str(self))
        return original(self, mode, *a, **k)
    monkeypatch.setattr(Path, "open", observe)
    first_context = RuntimeContext()
    first = media_identity_for_task(path, first_context)
    media_identity_for_task(path, first_context)
    different_selection = media_identity_for_task(path, first_context, selection={"audio_stream": 1, "range_ms": [10, 100]})
    assert len(opened) == 1
    assert different_selection["fingerprint"] != first["fingerprint"]
    with original(path, "rb") as stream:
        data = stream.read()
    path.write_bytes(data[:-2] + b"\x01\x00")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    second = media_identity_for_task(path, RuntimeContext())
    assert second["size"] == first["size"] and second["mtime_ns"] == first["mtime_ns"]
    assert second["sha256"] != first["sha256"] and second["fingerprint"] != first["fingerprint"]
    assert len(opened) == 2


class CommitPipeline(FakePipeline):
    def process_media(self, media_path, file_index, file_total, legacy, runtime_context=None):
        result = create_studio_outputs(media_path, cues(Path(media_path).parent.name), txt_path="",
            target_project_path=runtime_context.studio_project_path,
            generation_metadata={"job_id": runtime_context.job_id, "media_identity": runtime_context.media_identity})
        runtime_context.committed_result_ref = json.loads(result["result_ref_json"])
        return "", "", .01


def test_queue_publishes_only_current_committed_references_for_same_basename(tmp_path, owned_library):
    paths = [media(tmp_path, "A/same.wav"), media(tmp_path, "B/same.wav", 1)]
    events = []
    result = run_media_queue(paths, RunOptions(job_id="queue-id"), events.append,
        _legacy=FakeLegacy(tmp_path), _pipeline=CommitPipeline(), _skip_environment_preflight=True)
    assert result.job_id == "queue-id"
    assert len(result.successes) == 2
    assert len({r.project_path for r in result.results}) == 2
    assert len({r.project_id for r in result.results}) == 2
    for item in result.results:
        assert item.job_id == "queue-id"
        assert verify_result_reference(item.result_ref_json).project_id == item.project_id
    assert all(event.job_id == "queue-id" for event in events)


def test_report_and_existing_canonical_path_are_not_completion_fallback(tmp_path, owned_library):
    path = media(tmp_path)
    old = create(path, "old-job")
    report_path = tmp_path / "same.json"
    report_path.write_text(json.dumps({"status": "success", "result": {"outputs": {"project": old["project"]}}}), encoding="utf-8")
    result = run_media_queue([path], RunOptions(job_id="new-job"),
        _legacy=FakeLegacy(tmp_path), _pipeline=FakePipeline(), _skip_environment_preflight=True)
    assert result.results[0].project_path == ""
    assert result.results[0].result_ref_json == ""
    assert len(list(owned_library.glob("*/*.2byteproj"))) == 1


def test_cancel_after_commit_does_not_publish_success_or_reference(tmp_path, owned_library):
    class LateCommit(CommitPipeline):
        def process_media(self, media_path, file_index, file_total, legacy, runtime_context=None):
            value = super().process_media(media_path, file_index, file_total, legacy, runtime_context=runtime_context)
            self.token.cancel()
            return value
    result = run_media_queue([media(tmp_path)], RunOptions(job_id="cancelled"),
        _legacy=FakeLegacy(tmp_path), _pipeline=LateCommit(), _skip_environment_preflight=True)
    assert result.results[0].status == "cancelled"
    assert result.results[0].project_path == result.results[0].result_ref_json == ""
    assert not result.successes


def test_same_second_job_reports_have_distinct_paths(tmp_path, monkeypatch):
    from twobyteasr import reporting
    monkeypatch.setattr(reporting, "REPORT_ROOT", tmp_path / "reports")
    path = media(tmp_path)
    for job in ("first", "second"):
        context = RuntimeContext(job_id=job, media_path=str(path), identity_task_active=True)
        with activate_runtime_context(context):
            reporting.begin_media_report(path, {"identity": media_identity_for_task(path, context)}, {"models": {
                "qwen_asr_model": "not-run", "polish_model": "not-run", "group_model": "not-run"}})
            reporting.finish_media_report("success", cue_count=1)
    paths = list((tmp_path / "reports").glob("*_字幕任务报告.json"))
    assert len(paths) == 2
    assert {json.loads(p.read_text(encoding="utf-8"))["job_id"] for p in paths} == {"first", "second"}
