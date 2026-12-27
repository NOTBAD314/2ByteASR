"""備份只在真的還在時才算數、被服務拒絕的請求要接得上、交給別的軟體的片段一段不少。"""
import copy
import json
import os
import time
from pathlib import Path
from threading import Event
from xml.etree import ElementTree

import numpy as np
import pytest

from tests.test_a_quick_cut_equals_the_ordinary_one import app  # noqa: F401
from tests.test_cache_maintenance_safety import audio, service  # noqa: F401
from tests.test_paid_recognition_is_never_paid_twice import ENDPOINT, SOUND, Provider
from tests.test_native_asr_backends import FILETRANS, Response, Storage, sentence
from tests.test_other_editors_get_the_same_cut import STILLS, asset
from tests.test_other_editors_get_the_same_cut import project as edited  # noqa: F401
from tests.test_translation_alignment_20261221 import Model, make_project, right, texts, translate
from tests.test_translation_terminology import project as with_names
from tests.test_translation_terminology import run as translate_names
from twobyteasr.exports import audio_delivery, cut_interchange
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, preview_job
from twobyteasr.exports.subtitle_rescue import rescue_subtitles
from twobyteasr.projects.studio_project import AudioClip, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.providers import cloud_asr_jobs as jobs
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.storage import storage_reclaim
from twobyteasr.subtitle_rules import subtitle_translation as st


# ---- 清理：舊音訊只有在另一份一樣的原檔真的還在時才能刪 -------------------------------------------------------

@pytest.fixture
def moved(service, tmp_path):  # noqa: F811
    """原檔搬走了；另一個位置有內容相同的檔案，所以舊的辨識音訊可以刪。"""
    old, new = tmp_path / "old.wav", tmp_path / "new.wav"
    old.write_bytes(b"original")
    kept = audio(service, old)
    old.unlink()
    new.write_bytes(b"original")
    audio(service, new, age=1)
    return kept, new


def old_items(service, kept):  # noqa: F811
    return [item for item in service.scan(include_models=False).items if Path(item.path).parent == kept.parent]


@pytest.mark.parametrize("change", ["nothing", "the other file is replaced", "the note next to the audio is rewritten"])
def test_the_spare_copy_is_looked_at_again_right_before_deleting(service, moved, change):  # noqa: F811
    kept, new = moved
    cutoff, items = time.time() - 7 * 86400, old_items(service, kept)
    backups = storage_reclaim.audio_backups(service, items, cutoff, Event())
    sound = next(item for item in items if Path(item.path) == kept)
    assert storage_reclaim.disposable(service.paths, sound, cutoff, backups), "素材：沒有變動時可以刪"
    if change == "the other file is replaced":
        new.write_bytes(b"replaced")
    elif change == "the note next to the audio is rewritten":
        note = kept.with_name("audio_meta.json")
        note.write_text(note.read_text("utf8") + " ", "utf8")
    assert storage_reclaim.disposable(service.paths, sound, cutoff, backups) == (change == "nothing")


@pytest.mark.parametrize("field, value", [("schema", 2), ("sample_rate", 8000), ("dependency_hash", "0" * 64)])
def test_audio_with_a_note_that_does_not_fit_is_never_counted_as_replaceable(service, moved, field, value):  # noqa: F811
    kept, _ = moved
    note = kept.with_name("audio_meta.json")
    note.write_text(json.dumps({**json.loads(note.read_text("utf8")), field: value}), "utf8")
    stamp = time.time() - 8 * 86400
    os.utime(note, (stamp, stamp))
    assert storage_reclaim.audio_backups(service, old_items(service, kept), time.time() - 7 * 86400, Event()) == {}


# ---- 翻譯與雲端辨識 ----------------------------------------------------------------------------------------

def test_a_request_the_service_finds_too_large_is_sent_in_halves():
    class Small(Model):
        def structured_complete(self, messages, schema, **kwargs):
            ids = json.loads(messages[-1]["content"])["output_ids"]
            if len(ids) > 4:
                self.asked.append(list(ids))
                raise AIProviderError("太大了", category="request_too_large")
            return super().structured_complete(messages, schema, **kwargs)
    project, model = make_project(8), Small()
    result = translate(project, model)
    assert texts(result) == right(project) and not result.failed
    assert [len(ids) for ids in model.asked] == [8, 4, 4], "一次一句會多花好幾倍的錢"


def test_a_changed_name_marks_the_very_last_line_too():
    project = with_names()
    project.cues.append(StudioCue("last", 900_000, 901_000, "アリスが来た"))
    result = translate_names(project)
    st.apply_translation_result(project, result)
    assert st.cue_status(project, "last") == "done"
    rules = copy.deepcopy(project.generation_metadata)
    key = next(name for name, value in rules.items() if isinstance(value, dict) and value.get("libraries"))
    rules[key]["libraries"][0]["terms"][0]["target"] = "艾丽丝"
    project.generation_metadata[key] = rules[key]
    assert st.statuses(project)["last"] == "needs_update"


@pytest.mark.parametrize("ended", ["FAILED", "CANCELED", "UNKNOWN"])
def test_a_job_that_ended_at_the_service_starts_again_only_when_asked(tmp_path, monkeypatch, ended):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])  # 不真的查網路
    sent, polled = [], []

    class Client:
        def post(self, *_args, **_kwargs):
            sent.append(1)
            return Response({"output": {"task_id": f"task-{len(sent)}"}})

        def get(self, url, **_kwargs):
            if "/tasks/" not in url:
                return Response({"transcripts": [{"text": "你好。", "sentences": [sentence(words=[dict(text="你好", punctuation="。", begin_time=0, end_time=900)])]}]})
            polled.append(url)
            if url.endswith("task-1"):
                return Response({"output": {"task_status": ended}})
            return Response({"output": {"task_status": "SUCCEEDED", "results": [{"subtask_status": "SUCCEEDED", "transcription_url": "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/r"}]}})
    where = dict(model=FILETRANS, protocol="dashscope_filetrans", provider="qwen31_filetrans", api_key="test",
                 url="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription")
    run = lambda **more: jobs.filetrans(np.zeros(32000), where, tmp_path, Storage(), client=Client(), sleep=lambda _: None, **more)
    with pytest.raises(jobs.ASRProtocolError):
        run()
    asked = len(polled)
    with pytest.raises(jobs.ASRProtocolError, match="重新开始"):
        run()
    assert len(sent) == 1 and len(polled) == asked, "沒有要求就不重新送出，也不用再問一次"
    assert "".join(row["text"] for row in run(restart_terminal=True)) == "你好。" and len(sent) == 2


def test_a_part_someone_else_is_already_sending_is_not_sent_too(tmp_path):
    """另一個視窗在這次執行途中送出了最後一段：這裡輪到它時就停下，不能同一段付兩次錢。"""
    class Watching(Provider):
        def __call__(self, audio_part, endpoint, check):
            made = super().__call__(audio_part, endpoint, check)
            next(tmp_path.rglob("chunk-0-*.lock")).parent.joinpath(f"chunk-{590 * 16000}-{len(SOUND)}.pending").write_text("{}", "utf8")
            return made
    provider = Watching()
    with pytest.raises(jobs.ASRProtocolError) as problem:
        jobs.transcribe_chunks(SOUND, ENDPOINT, tmp_path, caller=provider, workers=1)
    assert problem.value.category == "submission_uncertain" and 590 not in provider.asked


def test_the_screen_says_which_parts_were_already_paid_for(tmp_path):
    told = []
    run = lambda: jobs.transcribe_chunks(SOUND, ENDPOINT, tmp_path, caller=Provider(), workers=1, progress=lambda state, *_: told.append(state))
    run()
    assert told.count("completed") == 3 and "cached" not in told
    told.clear()
    run()
    assert told.count("completed") == 3 and told.count("cached") == 3


# ---- 匯出 ------------------------------------------------------------------------------------------------

def test_a_preview_is_ten_seconds_around_the_playhead_and_inside_the_film():
    made = lambda at, length: (lambda job: (job.start_seconds, job.duration_seconds))(preview_job("a.mp4", "a.ass", "o.mp4", RenderSettings(), at, length))
    assert made(30, 60) == (25, 10) and made(59, 60) == (50, 10) and made(1, 60) == (0, 10)
    assert made(3, 4) == (0, 4)
    assert made(30, 0) == (25, 10), "長度還不知道時照樣給十秒"


@pytest.fixture
def sources(monkeypatch, tmp_path):
    """兩個檔：a 有兩條聲音（48k 立體、96k 單聲），b 是 192k。"""
    kinds = {"a.wav": [dict(sample_rate="48000", channels=2), dict(sample_rate="96000", channels=1)], "b.wav": [dict(sample_rate="192000", channels=1)]}
    for name in kinds:
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr(audio_delivery, "probe_audio", lambda _ffmpeg, source, **_k: {"streams": kinds[Path(source).name]})
    audio_delivery._source_audio_metadata.cache_clear()
    yield lambda name, start, end, stream=0: dict(source_path=str(tmp_path / name), stream_index=stream, timeline_in_ms=start, timeline_out_ms=end)
    audio_delivery._source_audio_metadata.cache_clear()


def test_the_sound_track_that_was_picked_decides_the_quality(sources):
    settings = RenderSettings(container="wav", output_kind="audio")
    assert audio_delivery.mix_format("ffmpeg", [sources("a.wav", 0, 1000)], settings) == (48000, 2)
    assert audio_delivery.mix_format("ffmpeg", [sources("a.wav", 0, 1000, 1)], settings) == (96000, 1)
    with pytest.raises(ValueError, match="音轨"):
        audio_delivery.mix_format("ffmpeg", [sources("a.wav", 0, 1000, 2)], settings)


def test_only_what_is_heard_in_the_chosen_part_decides_the_quality(sources, monkeypatch):
    from twobyteasr.exports import audio_export
    used = []
    monkeypatch.setattr(audio_export, "compile_audio_mix", lambda _ffmpeg, _job, layers, **_k: (used.append([Path(row["source_path"]).name for row in layers]), ([], ["x"], "[x]"))[1])
    rows = [sources("b.wav", 0, 5000), sources("a.wav", 5000, 9000), sources("b.wav", 9000, 12_000)]
    settings = RenderSettings(container="wav", output_kind="audio", audio_codec="pcm")
    job = RenderJob("", "", "o.wav", settings, 5.0, 4.0, audio_graph=dict(segments=rows))
    assert audio_delivery.build_audio_command("ffmpeg", job)[1:] == (48000, 2) and used == [["a.wav"]]
    job.duration_seconds = 0.
    with pytest.raises(ValueError, match="范围为空"):
        audio_delivery.build_audio_command("ffmpeg", job)


def test_other_editors_get_every_sound_clip_and_the_full_length_of_titles(edited):  # noqa: F811
    edited.audio_tracks[0].clips = [AudioClip("later", "main", 30_000, 33_000, 12_000, 15_000), AudioClip("last", "main", 40_000, 42_000, 20_000, 22_000),
                                    AudioClip("first", "main", 2000, 10_000, 0, 8000)]
    root = ElementTree.fromstring(cut_interchange.to_xmeml(edited, 25, STILLS).split("?>", 1)[-1].split("]>", 1)[-1].replace("<!DOCTYPE xmeml>", ""))
    number = lambda clip, name: int(clip.findtext(name))
    assert number(root.find("sequence"), "duration") == 550, "整條時間軸到最後一段為止"
    for clip in root.iter("clipitem"):
        assert number(clip, "out") - number(clip, "in") == number(clip, "end") - number(clip, "start"), clip.findtext("name")
    lane = root.find(".//audio/track")
    assert [(number(clip, "start"), number(clip, "end"), number(clip, "in")) for clip in lane.iter("clipitem")] == [(0, 200, 50), (300, 375, 750), (500, 550, 1000)]
    sound = [track for track in cut_interchange.to_otio(edited, 25, STILLS)["tracks"]["children"] if track["kind"] == "Audio"][0]
    assert len([row for row in sound["children"] if row["OTIO_SCHEMA"].startswith("Clip")]) == 3


@pytest.mark.parametrize("known, expected", [(dict(domain="timeline"), "project_timeline"), (dict(captured=True), "captured_timeline"), ({}, "source_projected_to_timeline")], ids=["timeline", "captured", "source"])
def test_a_rescue_says_which_clock_the_saved_times_were_on(tmp_path, known, expected):
    made = SubtitleProject(StudioMedia("talk.mp4", duration_ms=60_000), speakers=[StudioSpeaker("S01", "甲")], cues=[StudioCue("c1", 1000, 3000, "第一句", "S01")])
    if "domain" in known:
        made.render_settings["_cue_domain"] = known["domain"]
    if known.get("captured"):
        from twobyteasr.timeline.studio_edit_sequence import caption_projection_sequence
        made.validate()
        made.generation_metadata["timeline_recognition"] = {"sequence": caption_projection_sequence(made).to_dict()}
    made.validate()
    out = rescue_subtitles(save_project(made, tmp_path / "片子.2byteproj"), tmp_path / "out")
    assert json.loads((out / "rescue-manifest.json").read_text("utf-8"))["input_time_domain"] == expected


# ---- 播放 ------------------------------------------------------------------------------------------------

def test_after_a_quick_cut_each_half_still_plays_its_own_file(monkeypatch):
    """切第二段時，播放計畫只換掉那一段；換上的兩半要沿用第二段自己的檔案與音量，不是第一段的。"""
    from tests.test_a_quick_cut_equals_the_ordinary_one import cut
    from twobyteasr.playback.playback_plan import PlaybackPlan, playback_plan
    from twobyteasr.projects.studio_project import sync_linked_av_contract
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=20_000))
    p.validate()
    p.render_settings["_cue_domain"] = "timeline"
    p.media_pool[0].audio_metadata["has_audio"] = True
    for name in ("b.mp4", "c.mp4"):
        add_video_clip(p, p.video_tracks[0].id, add_media_asset(p, name, duration_ms=20_000, audio_metadata={"has_audio": True}).asset_id)
    sync_linked_av_contract(p)
    for number, sound in enumerate(p.audio_tracks[0].clips):
        sound.gain_db = -3. * number
    for item in p.media_pool:
        item.offline = False
    kept, real = [], PlaybackPlan.splice_linked_razor
    monkeypatch.setattr(PlaybackPlan, "splice_linked_razor", lambda self, *args: (kept.append(real(self, *args)), kept[-1])[1])
    fields = ("source_path", "gain_db", "clip_id", "audio_clip_id", "timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms")
    rows = lambda plan: {name: [{key: row[key] for key in fields} for row in plan.audio_graph[name]] for name in ("inputs", "segments")}
    before = rows(playback_plan(p))
    assert [Path(row["source_path"]).name for row in before["segments"]] == ["a.mp4", "b.mp4", "c.mp4"]
    boundaries = lambda plan: [plan.next_video_boundary(at) for at in (0, 20_000, 26_999, 27_000, 40_000)]
    assert boundaries(playback_plan(p)) == [20_000, 40_000, 40_000, 40_000, 60_000]
    command = cut(p, 27_000)
    for step in (command.redo, command.undo, command.redo):
        step()
        assert rows(playback_plan(p)) == rows(PlaybackPlan(p, playback_plan(p).revision))
        assert boundaries(playback_plan(p)) == boundaries(PlaybackPlan(p, playback_plan(p).revision)) == [20_000, *([40_000] * 3 if step == command.undo else [27_000, 27_000, 40_000]), 60_000]
    after = rows(playback_plan(p))["segments"]
    assert [(Path(row["source_path"]).name, row["gain_db"], row["timeline_in_ms"]) for row in after] == [("a.mp4", 0, 0), ("b.mp4", -3, 20_000), ("b.mp4", -3, 27_000), ("c.mp4", -6, 40_000)]
    assert len(kept) == 3 and all(kept), "素材：真的走了快速做法"
