"""說「已保存」就真的在檔案裡；刪掉的欄位不會又回來；付費辨識的結果照原本的時間收下；取消就真的停下來。"""
import copy
import json
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_frame_hold_20261216 import needs_ffmpeg
from tests.test_ripple_journal_deferred_20261207 import app, opened  # noqa: F401  (fixture)
from tests.test_subtitle_translation import FakeProvider, make_project, run
from twobyteasr.playback import project_edl
from twobyteasr.projects.persistence_queue import _verify_saved_refinement
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project, save_project_revision
from twobyteasr.projects.studio_revisions import StudioRevisionStore, thaw_json
from twobyteasr.providers.cloud_asr_jobs import _service_error, validate_filetrans_result
from twobyteasr.providers.qwen31_asr import ASRProtocolError
from twobyteasr.recognition.task_journal import TaskJournal, history_paths
from twobyteasr.subtitle_rules import subtitle_translation as st


# ---- 保存 --------------------------------------------------------------------------------------------------------

def refined(tmp_path, changed=None):
    """AI 斷句完成、存檔之後，回頭比對檔案裡是不是真的有那些字幕。"""
    project = SubtitleProject(media=StudioMedia("a.mp4", duration_ms=20_000), cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, f"第{n}句") for n in range(5)])
    project.studio_state["ai_sentence_refine"] = dict(task_id="t1", range_results=[dict(status="applied", output_ids=["c1", "c2"]), dict(status="applied", output_ids=["c4"]), dict(status="failed", output_ids=["c0"])])
    project.validate()
    path = save_project(project, tmp_path / "a.2byteproj")
    if changed:
        data = json.loads(path.read_text("utf-8"))
        changed(data)
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return _verify_saved_refinement(path, StudioRevisionStore(project).persistence)


def test_a_line_break_result_counts_as_saved_only_when_the_file_has_every_line(tmp_path, app):
    assert refined(tmp_path) == dict(task_id="t1", verified=True, output_ids=["c1", "c2", "c4"])


@pytest.mark.parametrize("changed", [
    lambda data: data["cues"].pop(1), lambda data: data["cues"].pop(4), lambda data: data["cues"][4].update(text="別的字"), lambda data: data["cues"][1].update(end_ms=1950),
    lambda data: data["cues"][2].update(speaker_id="S99"), lambda data: data.update(project_id="別的工程"), lambda data: data["studio_state"]["ai_sentence_refine"].update(task_id="舊的")])
def test_a_file_without_the_result_is_never_called_saved(tmp_path, app, changed):
    assert refined(tmp_path, changed) == dict(task_id="t1", verified=False, output_ids=[])


def test_a_line_that_was_not_part_of_the_result_does_not_matter(tmp_path, app):
    assert refined(tmp_path, lambda data: data["cues"][3].update(text="後來改的"))["verified"]


def test_a_removed_setting_does_not_return_after_saving(app, tmp_path):
    """刪掉一個欄位、改掉一個欄位後存檔重開：刪掉的不在，改掉的是新的，其他照舊。"""
    page, _stack, owner = opened(tmp_path, confirmations=True)
    project = page.project
    project.studio_state["留著"] = {"a": 1}
    path = tmp_path / "again.2byteproj"
    save_project_revision(owner.pin(project), path)
    assert load_project(path).studio_state["review_confirmations"] == {"c1": "kept"}
    del project.studio_state["review_confirmations"]
    project.studio_state["留著"] = {"a": 2}
    save_project_revision(owner.pin(project), path)
    again = load_project(path)
    assert "review_confirmations" not in again.studio_state and again.studio_state["留著"] == {"a": 2}
    assert thaw_json(owner.pin(project).studio_state).keys() == project.studio_state.keys()


@pytest.mark.parametrize("finished, status", [(1, "interrupted"), (2, "partial")])
def test_a_task_whose_record_was_lost_is_rebuilt_from_its_previous_one(tmp_path, finished, status):
    """主要紀錄不見時用前一份補回來；前一份還寫著「執行中」的，要改成已中斷。"""
    from twobyteasr.recognition.service import RunOptions
    media = tmp_path / "a.mp4"
    media.write_bytes(b"film")
    root = tmp_path / "tasks"
    task = TaskJournal("one", root).create([media], RunOptions(job_id="one")).acquire()
    task.event("stage_started", dict(index=1, label="辨識"))
    task.event("stage_completed", dict(index=1, label="辨識"))
    for _time in range(finished):
        task.finish(status="partial")
    task.close()
    assert task.path.with_name("task.previous.json").is_file()
    task.path.unlink()
    assert list(history_paths(root, reconcile_records=False)) == [task.path] and not task.path.exists()
    assert list(history_paths(root)) == [task.path] and task.path.is_file()
    record = json.loads(task.path.read_text("utf-8"))
    assert (record["job_id"], record["status"], record["stages"][0]["status"]) == ("one", status, "completed")


# ---- 付費辨識與譯文 ------------------------------------------------------------------------------------------------

def spoken(start, end, words=()):
    return {"begin_time": start, "end_time": end, "text": "字", "words": [dict(begin_time=a, end_time=b, text="字") for a, b in words]}


@pytest.mark.parametrize("start, end, fine", [(0, 0, True), (0, 2100, True), (2100, 2100, True), (0, 2101, False), (2101, 2101, False), (-1, 500, False), (500, 499, False), (500, 500, True)])
def test_a_paid_sentence_is_kept_up_to_the_very_edges_of_the_sound(start, end, fine):
    payload = {"transcripts": [{"sentences": [spoken(start, end)]}]}
    if fine:
        assert validate_filetrans_result(payload, 2.0) == {"clipped": 0, "discarded": 0}
    else:
        with pytest.raises(ASRProtocolError):
            validate_filetrans_result(payload, 2.0)


@pytest.mark.parametrize("body, shown", [({"code": "Arrearage", "message": "欠费"}, " Arrearage）"), ({}, "（HTTP 400）")])
def test_a_refusal_names_the_code_only_when_there_is_one(body, shown):
    answer = SimpleNamespace(status_code=400, json=lambda: body, text=json.dumps(body), content=json.dumps(body).encode(), headers={})
    error = _service_error(answer, dict(model="m", url="https://dashscope.aliyuncs.com/x"), "x")
    assert str(error).endswith(shown) and "None" not in str(error)


def test_accepting_suggestions_is_written_in_the_history_once():
    """使用者接受 AI 建議：歷史紀錄多一筆、寫明接受了幾句；沒有可接受的就不記。"""
    project = make_project()
    st.set_manual(project, "c0", "冲啊！")
    st.set_manual(project, "c1", "等等！")
    offered = run(project, FakeProvider(), ["c0", "c1"])
    assert set(offered.suggestions) == {"c0", "c1"}
    history = lambda: [row for row in project.generation_metadata["translation_records"].get("history", []) if row.get("kind") == "accept_suggestions"]
    st.accept_suggestions(project, offered, ["沒有這句"])
    assert history() == []
    st.accept_suggestions(project, offered, ["c0"])
    assert [row["accepted"] for row in history()] == [1]
    assert st.records_of(project)["c1"]["text"] == "等等！"


# ---- 播放與測量 ----------------------------------------------------------------------------------------------------

class Indexed:
    """錄播索引：回傳要播的檔、是哪一種，以及時間對照查好了沒有。"""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), 0

    def step(self):
        return self.answers[min(self.asked, len(self.answers) - 1)]

    def playback_source(self, _source):
        return self.step()[:2]

    def sync_map(self, _source):
        self.asked += 1
        same = self.answers[min(self.asked - 1, len(self.answers) - 1)][2]
        return None if same is None else SimpleNamespace(is_identity=same)

    def resolve(self, *_args, **_kwargs):
        pass

    def status(self, _source):
        return dict(state="RUNNING")


@pytest.mark.parametrize("answers, expected", [
    ([("o.mp4", "original", True)], "o.mp4"), ([("p.mkv", "proxy", None)], "p.mkv"), ([("o.mp4", "original", None), ("p.mkv", "proxy", False)], "p.mkv"),
    ([("o.mp4", "original", False), ("o.mp4", "original", True)], "o.mp4")])
def test_a_recording_plays_as_soon_as_its_times_are_known_to_be_right(tmp_path, answers, expected):
    """時間對得上的原檔可以直接播；還沒查完或對不上時要等。"""
    import time
    source = tmp_path / "live.flv"
    source.write_bytes(b"x")
    assert project_edl._recording_source(str(source), Indexed(*answers), lambda: False, time.monotonic() + 3) == expected


def test_a_cancelled_preview_leaves_no_playlist(tmp_path):
    from tests.test_cut_preview import project_for
    from twobyteasr.playback.playback_plan import playback_plan
    project = project_for(tmp_path / "a.mp4", [(0, 500), (800, 1500)])
    spec = project_edl.describe(project, playback_plan(project))
    folder = tmp_path / "out"
    folder.mkdir()
    with pytest.raises(InterruptedError):
        project_edl.prepare(spec, folder, cancelled=lambda: True)
    assert list(folder.iterdir()) == []
    assert project_edl.prepare(spec, folder).is_file()


@needs_ffmpeg
def test_measuring_loudness_stops_when_cancelled_half_way(tmp_path):
    from twobyteasr.playback.project_loudness import analyze_baseline, freeze_baseline
    from twobyteasr.system.platform_media import ffmpeg_tool
    sound = tmp_path / "long.wav"
    with wave.open(str(sound), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes((np.sin(np.arange(16000 * 600) / 9) * 9000).astype("<i2").tobytes())
    project = SubtitleProject(media=StudioMedia(str(sound), duration_ms=600_000))
    project.validate()
    for asset in project.media_pool:
        asset.offline = False
    _key, bus = freeze_baseline(project, ffmpeg_tool())
    asked, seen = [], []

    def cancelled():
        asked.append(1)
        return len(asked) > 2
    with pytest.raises(InterruptedError):
        analyze_baseline(ffmpeg_tool(), bus, cancelled=cancelled, progress=seen.append)
    assert len(asked) == 3 and all(0 <= value < 1 for value in seen)


@needs_ffmpeg
def test_the_overview_of_a_long_recording_shows_both_halves_at_full_height(tmp_path):
    """長錄影的波形總覽：上半與下半同樣高，大聲的地方高、安靜的地方低。"""
    from twobyteasr.playback.waveform_cache import generate_outline_from_media
    from twobyteasr.system.platform_media import ffmpeg_tool
    sound = tmp_path / "long.wav"
    loud = np.sin(np.arange(16000 * 60) * 2 * np.pi * 200 / 16000) * np.where(np.arange(16000 * 60) < 16000 * 30, .8, .2)
    with wave.open(str(sound), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes((loud * 32767).astype("<i2").tobytes())
    pairs = generate_outline_from_media(sound, ffmpeg_tool(), duration_ms=60_000)
    assert len(pairs) >= 8
    first, last = pairs[0], pairs[-1]
    assert first == pytest.approx([-.8, .8], abs=.05) and last == pytest.approx([-.2, .2], abs=.05)
