from dataclasses import replace
from pathlib import Path
import json
import shutil
import threading
import time

import pytest

from tests.automation_fixtures import movie, offline_supervise
from twobyteasr.automation import native_asr, native_export, postprocess, publication
from twobyteasr.automation.profile import AutomationProfile
from twobyteasr.automation.queue_store import QueueStore
from twobyteasr.automation.runner import BatchRunner, BatchControl
from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition import queue_process
from twobyteasr.recognition.task_journal import TaskBusy


@pytest.fixture(autouse=True, scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    instance = QApplication.instance() or QApplication([])
    yield instance


@pytest.fixture
def offline(monkeypatch):
    calls = []

    def supervise(paths, options, *args):
        calls.append(Path(paths[0]).name)
        return offline_supervise(paths, options, *args)
    monkeypatch.setattr(queue_process, "supervise", supervise)
    return calls


def test_native_exports_and_duplicate_receipt(tmp_path, offline):
    source = movie(tmp_path / "第一集.mp4")
    inputs = [source, shutil.copy(source, tmp_path / "copy.mp4")]
    profile = AutomationProfile(exports=("srt", "ass", "jianying"), style_preset="game")
    store = QueueStore.create(profile, inputs)
    trace = []
    report = BatchRunner(store, emit=trace.append).run()
    item, other = store.items()
    assert item.state == "done", item.error
    assert other.state == "skipped" and offline == [source.name], other.error
    assert report["counts"]["done"] == report["counts"]["skipped"] == 1
    assert item.engine == "mock-offline" and "测试复核模型不可用" in item.fallbacks
    assert item.cue_count == 2 and item.low_confidence == 1
    assert "开始录制" in Path(item.outputs["srt"]).read_text("utf-8-sig")
    assert "下一集再见" in Path(item.outputs["ass"]).read_text("utf-8-sig")
    draft = Path(item.outputs["jianying"])
    meta = json.loads(draft.with_name("draft_meta_info.json").read_text("utf8"))
    assert Path(meta["draft_fold_path"]) == draft.parent
    assert draft.is_file()
    project = load_project(item.outputs["project"])
    assert project.project_id != load_project(item.raw_project).project_id
    assert Path(project.media.path) == source
    assert not list(store.output.rglob(".batch-*"))
    assert not source.with_suffix(".srt").exists()
    assert all((store.directory / f"batch-report.{suffix}").is_file() for suffix in ["json", "md"])
    next_run = QueueStore.create(profile, inputs[:1])
    assert BatchRunner(next_run).run()["counts"]["skipped"] == 1
    assert offline == [source.name]
    no_skip = QueueStore.create(replace(profile, skip_processed=False), inputs[:1])
    assert BatchRunner(no_skip).run()["counts"]["done"] == 1
    assert no_skip.items()[0].outputs != item.outputs


def test_fail_cancel_resume_individual_export(tmp_path, offline, monkeypatch):
    videos = [movie(tmp_path / f"录播{i}.mp4", i) for i in range(1, 5)]
    store = QueueStore.create(AutomationProfile(exports=("srt", "ass")), videos)
    control = BatchControl()
    real = native_export.export

    def fault(store, row, kind, stage, *args):
        if row.index == 2 and kind == "ass":
            raise RuntimeError("模拟故障 token=must_not_leak")
        if row.index == 3:
            (stage / "incomplete").write_text("partial")
            control.cancel()
            return
        real(store, row, kind, stage, *args)
    monkeypatch.setattr(native_export, "export", fault)
    report = BatchRunner(store, control=control).run()
    assert report["cancelled"] and [r.state for r in store.items()] == ["done", "failed", "pending", "pending"], report
    assert "must_not_leak" not in str(report) and "--only 2" in report["items"][1]["retry_command"]
    preserved = Path(store.items()[1].outputs["srt"])
    before = preserved.stat().st_mtime_ns
    assert not list(store.output.rglob("incomplete"))
    monkeypatch.setattr(native_export, "export", real)
    report = BatchRunner(QueueStore.open(store.id)).run(only=2)
    assert report["counts"]["done"] == 2 and preserved.stat().st_mtime_ns == before
    assert BatchRunner(QueueStore.open(store.directory)).run()["counts"]["done"] == 4
    assert offline == [p.name for p in videos]
    assert not list(store.output.rglob(".batch-*"))
    assert BatchRunner(store).run()["counts"]["done"] == 4
    assert len(offline) == 4


def test_failure_does_not_stop_later_files_and_retry_is_bounded(tmp_path, monkeypatch):
    paths = [movie(tmp_path / f"{i}.mp4", i) for i in range(4)]
    calls = []
    def fail(paths, *args):
        calls.append(Path(paths[0]).stem)
        return offline_supervise(paths, *args, failures={"1"})
    monkeypatch.setattr(queue_process, "supervise", fail)
    store = QueueStore.create(AutomationProfile(retries=1), paths)
    with store.lease(), pytest.raises(TaskBusy):
        BatchRunner(store).run()
    report = BatchRunner(store).run()
    assert [row["state"] for row in report["items"]] == ["done", "failed", "done", "done"], report
    assert calls == ["0", "1", "1", "2", "3"]


def test_no_overwrite_and_source_identity(tmp_path, offline):
    media = movie(tmp_path / "a.mp4")
    root = tmp_path / "out"
    old = root / "a" / "a.srt"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"keep")
    store = QueueStore.create(AutomationProfile(), [media], output_dir=root)
    assert store.items()[0].stem == "a (2)"
    def interrupt(event):
        if event.get("state") == "postprocessing":
            control.cancel()
    control = BatchControl()
    assert BatchRunner(store, control=control, emit=interrupt).run()["cancelled"]
    media.write_bytes(b"changed")
    report = BatchRunner(store).run()
    assert "内容已变更" in report["items"][0]["error"]
    assert old.read_bytes() == b"keep" and len(offline) == 1


def test_budget_and_safe_snapshot(tmp_path, offline):
    path = movie(tmp_path / "x.mp4")
    profile = AutomationProfile(language="ja", recognition_plan="japanese", expected_speakers=3,
                                glossary_ids=("g",), dialogue_coverage_mode="host_only")
    store = QueueStore.create(profile, [path], max_cost_usd=0)
    item = store.items()[0]
    item.job_id = "123"
    opt, paid = native_asr.options_for(store, item)
    settings = json.loads(opt.settings_snapshot_json)
    assert not paid and opt.expected_speakers == 3 and opt.recognition_language == "ja"
    assert opt.enabled_glossary_ids == ("g",) and opt.dialogue_coverage_mode == "host_only"
    assert settings["models"]["firered_asr_backend"] == "qwen_aligner"
    assert settings["models"]["qwen_asr_backend"] == "local"
    assert all(not settings["switches"][k] for k in ("use_ai_grouping", "enable_ai_polish", "background_lyrics"))
    cloud = QueueStore.create(replace(profile, recognition_plan="cloud_long"), [path], max_cost_usd=.25)
    runner = BatchRunner(cloud)
    assert runner.run()["counts"]["failed"] == 1 and runner.budget_blocked.is_set()
    assert not offline


def test_interrupted_publication_is_replayed_without_re_export(tmp_path, offline, monkeypatch):
    store = QueueStore.create(AutomationProfile(), [movie(tmp_path / "a.mp4")])
    original = publication._new_file
    def interrupt(source, target):
        original(source, target)
        if target.suffix == ".srt":
            raise OSError("模拟发布过程中断")
    monkeypatch.setattr(publication, "_new_file", interrupt)
    assert BatchRunner(store).run()["counts"]["failed"] == 1
    assert store.items()[0].publishing["kind"] == "srt"
    monkeypatch.setattr(native_export, "export", lambda *a: pytest.fail("已验证的文件不应再导出"))
    monkeypatch.setattr(publication, "_new_file", original)
    assert BatchRunner(store).run()["counts"]["done"] == 1
    assert len(offline) == 1


def test_real_video_streams_and_caption_pixels(tmp_path, offline):
    import subprocess
    source = movie(tmp_path / "短片.mp4")
    store = QueueStore.create(AutomationProfile(exports=("video",), render_preset="fast"), [source])
    report = BatchRunner(store).run()
    row = report["items"][0]
    assert row["state"] == "done", row["error"]
    film = Path(row["outputs"]["video"])
    assert film != source
    data = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", str(film)], timeout=20))
    assert {s["codec_type"] for s in data["streams"]} == {"video", "audio"}
    assert abs(float(data["format"]["duration"]) - 2) < .15
    def bright(t):
        frame = subprocess.check_output(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", str(t),
                                         "-i", str(film), "-frames:v", "1", "-pix_fmt", "gray",
                                         "-f", "rawvideo", "pipe:1"], timeout=20)
        assert len(frame) == 480 * 270
        return sum(px >= 130 for px in frame)
    assert bright(.28) > bright(.92) + 10
    assert bright(1.78) > bright(.92) + 10


def test_concurrent_jobs_share_the_heavy_slot_and_pause_is_interruptible(tmp_path, monkeypatch, offline):
    files = [movie(tmp_path / f"{i}.mp4", i) for i in range(3)]
    store = QueueStore.create(AutomationProfile(max_concurrency=3), [*files, files[0]])
    active, peak = 0, 0
    native = native_asr.recognize
    def measured(*args):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            time.sleep(.02)
            return native(*args)
        finally:
            active -= 1
    monkeypatch.setattr(native_asr, "recognize", measured)
    token = BatchControl()
    token.pause()
    worker = threading.Thread(target=BatchRunner(store, control=token).run)
    worker.start()
    time.sleep(.1)
    assert worker.is_alive() and not offline
    token.cancel()
    worker.join(10)
    assert not worker.is_alive() and not offline
    report = BatchRunner(store).run()
    assert report["counts"]["done"] == 3 and report["counts"]["skipped"] == 1, report
    assert peak == 1 and len(offline) == 3


def test_series_voice_observation_and_style_are_bound(tmp_path, monkeypatch, offline):
    from twobyteasr.projects.series_store import CastMember, SeriesStore, VoiceprintObservation
    from twobyteasr.studio.studio_finish_flow import binding_id
    store = SeriesStore()
    rec = store.create("实况", cast=[CastMember("host", "小白")],
                       visual={"subtitle_style_preset": "game"})
    observation = VoiceprintObservation("S01", [1, 0], [1, 0], [1, 0], 8)
    store.enroll_voiceprint(rec.id, "host", observation)
    monkeypatch.setattr(postprocess, "_voice_observations", lambda *args: [observation])
    queue = QueueStore.create(AutomationProfile(series_id=rec.id, host_voiceprint_ids=("host",)),
                              [movie(tmp_path / "host.mp4")])
    row = BatchRunner(queue).run()["items"][0]
    assert row["state"] == "done", row["error"]
    project = load_project(row["outputs"]["project"])
    assert binding_id(project) == rec.id
    assert project.speakers[0].name == "小白"
    assert project.studio_state["pipeline_visual_applied"]["subtitle_style_preset"] == "game"


def test_offline_hymt_translation_reaches_export(tmp_path, monkeypatch, offline):
    from types import SimpleNamespace
    from twobyteasr.local_models import local_translation as local
    from tests.test_hymt_translation import Model
    model = Model(answer=lambda lines: ["Recording starts" if "开始" in line else "See you next time" for line in lines])
    monkeypatch.setattr(local, "chosen", lambda: None)
    monkeypatch.setattr(local, "LocalTranslator", lambda choice: model)
    stopped = []
    monkeypatch.setattr(local.SERVER, "stop", lambda: stopped.append(True))
    queue = QueueStore.create(AutomationProfile(translation="hy-mt3", translation_target="en"),
                              [movie(tmp_path / "translate.mp4")])
    assert "本机 Hy-MT3" in BatchRunner(queue).run()["items"][0]["error"]
    model_path = tmp_path / "hy-mt3.gguf"
    model_path.write_bytes(b"offline model reference")
    monkeypatch.setattr(local, "chosen", lambda: SimpleNamespace(ready=True, path=model_path))
    row = BatchRunner(queue).run()["items"][0]
    assert row["state"] == "done", row["error"]
    assert stopped and len(offline) == 1
    content = Path(row["outputs"]["srt"]).read_text("utf-8-sig")
    assert "Recording starts" in content and "下一集再见" in content and "See you next time" in content
    Path(row["outputs"]["project"]).unlink()
    model_path.write_bytes(b"a different model")
    assert "翻译模型已改变" in BatchRunner(queue).run()["items"][0]["error"]


def test_native_silence_cut_keeps_captions_and_changes_movie_clock(tmp_path, offline):
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    queue = QueueStore.create(AutomationProfile(pause_mode="silence", minimum_pause_s=.5, padding_s=.06),
                              [movie(tmp_path / "cut.mp4", quiet=True)])
    row = BatchRunner(queue).run()["items"][0]
    assert row["state"] == "done", row["error"]
    project = load_project(row["outputs"]["project"])
    assert len(project.cues) == 2 and timeline_duration_ms(project) < 1750, row
    assert timeline_duration_ms(load_project(queue.items()[0].raw_project)) == 2000
    assert "下一集再见" in Path(row["outputs"]["srt"]).read_text("utf-8-sig")


def test_keep_draft_identity_when_recovering_each_missing_member(tmp_path, offline):
    queue = QueueStore.create(AutomationProfile(exports=("jianying",)), [movie(tmp_path / "draft.mp4")])
    runner = BatchRunner(queue)
    content = Path(runner.run()["items"][0]["outputs"]["jianying"])
    meta = content.with_name("draft_meta_info.json")
    original = json.loads(content.read_text("utf8"))["id"]
    for removed in (meta, content):
        removed.unlink()
        assert runner.run()["counts"]["done"] == 1
        assert json.loads(content.read_text("utf8"))["id"] == json.loads(meta.read_text("utf8"))["draft_id"] == original
    assert len(offline) == 1


def test_do_not_reuse_a_copy_when_original_media_went_missing(tmp_path, offline):
    a = movie(tmp_path / "a.mp4")
    b = Path(shutil.copy(a, tmp_path / "b.mp4"))
    queue = QueueStore.create(AutomationProfile(), [a, b])
    assert BatchRunner(queue).run()["counts"]["skipped"] == 1
    a.unlink()
    row = BatchRunner(queue).run(only=2)["items"][1]
    assert row["state"] == "done" and Path(load_project(row["outputs"]["project"]).media.path) == b
    assert offline == ["a.mp4", "b.mp4"]


def test_saved_recognizer_cannot_silently_change_to_paid(tmp_path, offline):
    from twobyteasr.recognition.recognition_profiles import ProjectProfileStore
    saved = ProjectProfileStore()
    ref = saved.create("w6", recognition_plan="quality")
    queue = QueueStore.create(AutomationProfile(recognition_profile_id=ref.id), [movie(tmp_path / "paid.mp4")])
    saved.update(ref.id, recognition_plan="cloud_long")
    assert "方案已改变" in BatchRunner(queue).run()["items"][0]["error"]
    assert not offline


def test_no_uncertain_paid_replay_across_queues_or_stale_budget(tmp_path, monkeypatch):
    from twobyteasr.recognition.recognition_profiles import ProjectProfileStore
    ref = ProjectProfileStore().create("付费", recognition_plan="custom", primary_asr="api")
    profile = AutomationProfile(recognition_profile_id=ref.id, retries=2)
    media = movie(tmp_path / "cloud.mp4")
    calls = []
    def uncertain(*args):
        calls.append(1)
        raise TimeoutError("模拟回执丢失")
    monkeypatch.setattr(queue_process, "supervise", uncertain)
    queue = QueueStore.create(profile, [media])
    stale = QueueStore.open(queue.id)
    assert BatchRunner(queue).run(max_cost_usd=0)["counts"]["failed"] == 1
    assert BatchRunner(stale).run(max_cost_usd=5)["counts"]["failed"] == 1
    assert QueueStore.open(queue.id).max_cost_usd == 0 and not calls
    paid = QueueStore.create(profile, [media, media])
    report = BatchRunner(paid).run()
    assert all(r["paid_pending"] and not r["retry_command"] for r in report["items"])
    assert BatchRunner(paid).run()["counts"]["failed"] == 2
    other = QueueStore.create(profile, [media], output_dir=tmp_path / "other")
    assert BatchRunner(other).run()["counts"]["failed"] == 1
    assert calls == [1]


def test_missing_input_hash_is_item_local_and_can_resume(tmp_path, offline):
    missing = tmp_path / "not-yet.mp4"
    good = movie(tmp_path / "yes.mp4")
    queue = QueueStore.create(AutomationProfile(naming_template="{index:02d}-{hash}"), [missing, good])
    assert [r["state"] for r in BatchRunner(queue).run()["items"]] == ["failed", "done"]
    movie(missing, 2)
    assert BatchRunner(queue).run()["counts"]["done"] == 2
    item = queue.items()[0]
    assert item.stem == "01-" + item.digest[:12]


def test_user_render_preset_special_values(monkeypatch):
    monkeypatch.setattr("twobyteasr.exports.studio_render.select_encoder", lambda *args: "libx264")
    preset = dict(resolution=[-1, -1], custom_resolution_width=800, custom_resolution_height=600,
                  fps=-1., custom_fps=25., quality_mode="cq")
    settings = native_export._settings(preset, "ffmpeg")
    assert (settings.width, settings.height, settings.fps, settings.quality_mode) == (800, 600, 25., "crf")
    with pytest.raises(ValueError, match="独立音轨"):
        native_export._settings(dict(preset, audio_codec="separate"), "ffmpeg")


def test_paid_delivery_survives_export_failure_even_in_next_queue(tmp_path, offline, monkeypatch):
    from twobyteasr.recognition.recognition_profiles import ProjectProfileStore
    ref = ProjectProfileStore().create("付费已交付", recognition_plan="custom", primary_asr="api")
    profile = AutomationProfile(recognition_profile_id=ref.id)
    source = movie(tmp_path / "paid-delivered.mp4", 6)
    first = QueueStore.create(profile, [source])
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("目标目录不可用")
        patch.setattr(native_export, "export", fail)
        assert BatchRunner(first).run()["items"][0]["failed_stage"] == "exporting"
    second = QueueStore.create(profile, [source], output_dir=tmp_path / "next")
    result = BatchRunner(second).run()["items"][0]
    assert result["state"] == "done" and "复用已交付的付费识别工程" in result["notes"], result
    assert len(offline) == 1


def test_change_while_queued_for_watch_is_deferred(tmp_path, offline):
    folder = tmp_path / "watch"
    source = movie(folder / "incoming.mp4")
    store = QueueStore.create(AutomationProfile(), [source], watch=folder)
    source.write_bytes(b"still copying")
    out = BatchRunner(store).run()
    assert out["items"][0]["superseded"] and out["counts"]["skipped"] == 1
    assert not offline


def test_recover_leftover_stage_only_under_matching_owner(tmp_path, offline):
    import uuid
    source = movie(tmp_path / "interrupted.mp4")
    store = QueueStore.create(AutomationProfile(), [source])
    row = store.items()[0]
    store.output.mkdir()
    folder = publication._owned(store, row)
    row.staging_id = uuid.uuid4().hex
    store.save(row)
    stale = folder / (".batch-" + row.staging_id)
    stale.mkdir()
    (stale / "incomplete").write_bytes(b"incomplete")
    foreign = folder / ".batch-unrelated"
    foreign.mkdir()
    assert BatchRunner(store).run()["counts"]["done"] == 1
    assert foreign.exists() and not stale.exists()


def test_text_translation_budget_and_accepted_answers_after_postprocess_failure(tmp_path, monkeypatch, offline):
    from tests.test_hymt_translation import Model
    from twobyteasr.providers import ai_providers
    model = Model(answer=lambda rows: ["Start recording" if "开始" in r else "See you next time" for r in rows])
    clients = []
    def service(settings, stage):
        clients.append(stage)
        return model
    monkeypatch.setattr(ai_providers, "provider_for_stage", service)
    profile = AutomationProfile(translation="text-ai", translation_target="en")
    path = movie(tmp_path / "translated.mp4")
    guarded = BatchRunner(QueueStore.create(profile, [path], max_cost_usd=1))
    assert guarded.run()["counts"]["failed"] == 1 and guarded.budget_blocked.is_set()
    assert not clients and not offline
    store = QueueStore.create(profile, [path])
    with monkeypatch.context() as patch:
        def downstream_failure(*args):
            raise RuntimeError("模拟翻译完成后中断")
        patch.setattr(postprocess, "_apply_series", downstream_failure)
        first = BatchRunner(store).run()["items"][0]
        assert "模拟翻译完成后中断" in first["error"], first
    assert model.prompts
    count = len(model.prompts)
    assert BatchRunner(store).run()["counts"]["done"] == 1
    assert clients == ["polish", "polish"]
    assert len(model.prompts) == count and len(offline) == 1
    assert "Start recording" in Path(store.items()[0].outputs["srt"]).read_text("utf-8-sig")
    other = QueueStore.create(profile, [path], output_dir=tmp_path / "another format")
    assert BatchRunner(other).run()["counts"]["done"] == 1
    assert len(model.prompts) == count


def test_unknown_translation_is_not_resent_to_other_queue(tmp_path, monkeypatch, offline):
    from twobyteasr.providers import ai_providers
    from twobyteasr.subtitle_rules import subtitle_translation
    monkeypatch.setattr(ai_providers, "provider_for_stage", lambda *a: object())
    sends = []
    def lose_reply(*args, **kwargs):
        assert not kwargs["cache_only"]
        kwargs["before_request"](("line0",))
        sends.append(1)
        raise TimeoutError("模拟翻译交付不明")
    monkeypatch.setattr(subtitle_translation, "translate", lose_reply)
    profile = AutomationProfile(translation="text-ai", translation_target="en", retries=2)
    source = movie(tmp_path / "no-reply.mp4", 11)
    for target in ("first", "second"):
        store = QueueStore.create(profile, [source], output_dir=tmp_path / target)
        item = BatchRunner(store).run()["items"][0]
        assert item["paid_pending"] and not item["retry_command"]
    assert sends == [1]
