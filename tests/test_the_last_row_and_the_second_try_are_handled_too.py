"""最後一句、最後一項、第二次再試、只差一格的時候：最容易漏掉的那一個也要照樣正確。"""
import json
import os
import sys
import time

import numpy as np
import psutil
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from tests.studio_layers import studio
from tests.test_a_nested_sequence_loses_nothing import draw  # noqa: F401  (fixture)
from tests.test_every_exported_picture_comes_from_the_right_moment import FFMPEG, needs_ffmpeg
from tests.test_frame_hold_20261216 import film, needs_ffmpeg as needs_own_ffmpeg, project as filmed  # noqa: F401  (fixtures)
from tests.test_native_asr_backends import FILETRANS, Response, Storage
from tests.test_waveform_clicks_set_the_right_times import MIDDLE, PRESS, RELEASE, desk  # noqa: F401  (fixture)
from twobyteasr.media import mask_track_cache
from twobyteasr.playback.audio_playback_graph import solo_track_ids
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, AVTrackGroup, StudioCue, StudioMedia, SubtitleProject, VideoClip,
                                                VideoTrack)
from twobyteasr.timeline.object_masks import Key, Shape
from twobyteasr.timeline.studio_media_pool import set_video_clip_redactions


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 付費辨識

def test_a_damaged_answer_without_a_task_number_is_never_paid_for_again(tmp_path):
    """結果檔壞了、任務編號也不見了：沒有辦法重新下載，要停下來說明，不可以默默再送一次（會再收一次錢）。"""
    from twobyteasr.providers.cloud_asr_jobs import filetrans, job_root
    sent, storage, sound = [], Storage(), np.zeros(32000)
    endpoint = dict(model=FILETRANS, provider="qwen31_filetrans", protocol="dashscope_filetrans", api_key="k",
                    url="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription")

    class Client:
        @staticmethod
        def post(url, **request):
            sent.append(url)
            return Response({"output": {"task_id": "new", "task_status": "PENDING"}})

        @staticmethod
        def get(url, **request):
            raise OSError("network")
    folder = job_root(sound, endpoint, tmp_path)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "result.json").write_text('{"transcripts": [', "utf-8")
    with pytest.raises(ValueError):
        filetrans(sound, endpoint, tmp_path, storage, client=Client)
    assert sent == [] and storage.uploads == 0


# ---------------------------------------------------------------- 鎖定與獨奏

def lanes(*, linked=True, locked=False):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=6000))
    p.validate()
    asset = p.media_pool[0].asset_id
    p.video_tracks = [VideoTrack("V1", "V1", locked=locked, clips=[VideoClip("v", asset, 0, 6000, 0, 6000)])]
    p.audio_tracks = [AudioTrack("A1", "A1", clips=[AudioClip("s", asset, 0, 6000, 0, 6000)])]
    p.av_track_groups = [AVTrackGroup("g", "V1", "A1", linked=linked)]
    return p


def test_a_locked_video_cannot_be_given_a_blur_box():
    box = dict(id="b", kind="mosaic", keyframes=[dict(t=0, x=.1, y=.1, w=.2, h=.2)])
    p = lanes(locked=True)
    with pytest.raises(ValueError, match="锁定"):
        set_video_clip_redactions(p, "V1", "v", [box])
    assert not p.video_tracks[0].clips[0].effects.get("redactions")
    p = lanes()
    set_video_clip_redactions(p, "V1", "v", [box])
    assert len(p.video_tracks[0].clips[0].effects["redactions"]) == 1


@pytest.mark.parametrize("linked, heard", [(True, {"V1"}), (False, {"A1"})], ids=["連結時代表整組", "取消連結後只有它自己"])
def test_solo_on_a_sound_lane_means_only_that_lane_once_it_is_unlinked(linked, heard):
    p = lanes(linked=linked)
    p.audio_tracks[0].soloed = True
    assert solo_track_ids(p) == heard


# ---------------------------------------------------------------- 快取

def test_tracking_that_was_just_used_is_the_last_to_be_thrown_away(tmp_path, monkeypatch):
    """空間滿了要丟最久沒用的，不是最早做的：剛剛才用過的追蹤結果不能被丟掉、又要重算一次。"""
    keys = tuple(Key(at * 40, Shape.box("rect", (.1, .1, .4, .4)), False) for at in range(20))
    clock = iter(range(1, 100))
    monkeypatch.setattr(mask_track_cache.time, "time", lambda: float(next(clock)))
    never = lambda: False
    mask_track_cache.write(tmp_path, "first", keys, [0, 800], never)
    size = len(json.dumps([(k.ms, k.shape.to_dict()) for k in keys], separators=(",", ":")).encode())
    mask_track_cache.write(tmp_path, "second", keys, [0, 800], never)
    assert mask_track_cache.read(tmp_path, "first", never) == (keys, [0, 800])
    monkeypatch.setattr(mask_track_cache, "MAX_BYTES", round(size * 2.5))
    mask_track_cache.write(tmp_path, "third", keys, [0, 800], never)
    assert {name: mask_track_cache.read(tmp_path, name, never) is not None for name in ("first", "second", "third")} == {
        "first": True, "second": False, "third": True}


def test_settings_from_a_newer_version_are_used_and_said_to_be_so(tmp_path):
    from twobyteasr.storage.settings import load_runtime_settings, project_settings_path, save_runtime_settings
    settings, path, _ = save_runtime_settings(load_runtime_settings(str(tmp_path))[0], str(tmp_path))
    assert load_runtime_settings(str(tmp_path))[2] == []
    path = project_settings_path(str(tmp_path))
    path.write_text(json.dumps(dict(json.loads(path.read_text("utf-8")), schema_version=9)), "utf-8")
    found, _, warnings = load_runtime_settings(str(tmp_path))
    assert found["models"] == settings["models"] and any("schema_version" in line for line in warnings)


# ---------------------------------------------------------------- 波形打軸

@pytest.mark.parametrize("key", [Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier])
def test_a_click_with_a_key_held_does_not_change_the_caption(desk, key):  # noqa: F811
    desk.mouse(PRESS, 1500, keys=key)
    desk.mouse(RELEASE, 1500, keys=key)
    assert desk.saved == []


def test_the_middle_button_goes_to_exactly_the_moment_pointed_at(desk):  # noqa: F811
    at = desk.timeline._time_to_x(5000)
    desk.mouse(PRESS, 5000, MIDDLE)
    assert desk.sought == [pytest.approx(desk.timeline._x_to_time(at) / 1000, abs=1e-9)] and desk.saved == []


# ---------------------------------------------------------------- 停止

def test_stopping_the_voice_analysis_ends_its_program(tmp_path):
    from twobyteasr.recognition.service import CancelledError
    from twobyteasr.system.processes import run_speaker_embed_worker
    mark = tmp_path / "started"
    worker = tmp_path / "speaker_embed_worker.py"
    worker.write_text(f"import os, time\nopen({str(mark)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)\n", "utf-8")
    with pytest.raises(CancelledError):
        run_speaker_embed_worker(worker_path=str(worker), main_python=sys.executable, manifest={},
                                 cancel_check=lambda: mark.exists() and bool(mark.read_text()))
    program = int(mark.read_text())
    deadline = time.monotonic() + 5
    alive = lambda: psutil.pid_exists(program) and psutil.Process(program).status() != psutil.STATUS_ZOMBIE
    try:
        while alive() and time.monotonic() < deadline:
            time.sleep(.05)
        assert not alive(), "取消了，背後的程式卻還在跑"
    finally:
        if alive():
            psutil.Process(program).kill()


# ---------------------------------------------------------------- 匯出進度

@needs_ffmpeg
def test_the_progress_moves_while_a_film_is_being_made(tmp_path):
    import subprocess
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    source = tmp_path / "in.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=3", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", str(source)], check=True)
    seen = []
    run_render_job(FFMPEG, RenderJob(str(source), "", str(tmp_path / "out.mp4"),
                                     RenderSettings(encoder="libx264", width=320, height=180, fps=30, audio_codec="none"), duration_seconds=3.),
                   progress=lambda row: seen.append(dict(row)))
    frames = [int(row["frame"]) for row in seen if row.get("frame")]
    assert frames and frames == sorted(frames) and frames[-1] == 90


# ---------------------------------------------------------------- 定格

@needs_own_ffmpeg
def test_a_word_that_just_ended_is_not_held_with_the_picture(filmed, tmp_path):  # noqa: F811
    """定格在兩個字中間：前一個字已經說完，時間不變；還沒說的字往後移；整句停在畫面上直到說完。"""
    from twobyteasr.timeline.frame_hold import insert_hold
    filmed.render_settings["_cue_domain"] = "timeline"
    cue = filmed.cues[1]
    spoken = [("正", 2000, 2500), ("在", 2500, 3000), ("说", 3200, 4000)]
    filmed.studio_state["term_word_overrides"] = {cue.id: dict(text=cue.text, alignment_provenance="case_only", words=[
        dict(text=text, start_ms=start, end_ms=end, char_start=at, char_end=at + 1) for at, (text, start, end) in enumerate(spoken)])}
    corrected = lambda: [(row["text"], row["start_ms"], row["end_ms"]) for row in filmed.studio_state["term_word_overrides"][cue.id]["words"]]
    insert_hold(filmed, filmed.video_tracks[0].id, filmed.video_tracks[0].clips[0].id, 3000, hold_ms=1000, directory=tmp_path / "held").redo()
    cue = next(row for row in filmed.cues if row.id == cue.id)
    assert corrected() == [("正", 2000, 2500), ("在", 2500, 3000), ("说", 4200, 5000)] and (cue.start_ms, cue.end_ms) == (2000, 5000)


# ---------------------------------------------------------------- 譯文

def test_the_translation_of_the_last_line_can_be_edited_when_translations_are_hidden(tmp_path, monkeypatch):
    from twobyteasr.studio.studio_translation_edit import edit_translation
    cues = [StudioCue(f"c{n}", n * 300, n * 300 + 250, f"第{n}句") for n in range(3)]
    with studio(tmp_path, monkeypatch, cues=cues) as page:
        opened = []
        monkeypatch.setattr(page, "_open_caption_editor", lambda *row: opened.append(row))
        monkeypatch.setattr("twobyteasr.studio.studio_translation_edit.choose_cue", lambda *_: pytest.fail("已經指定了哪一句，不必再問"))
        assert not page.timeline.bilingual
        edit_translation(page, "c2")
        assert opened == [("c2", "translation")] and page.timeline.bilingual, "要改譯文，畫面上就要看得到譯文"


# ---------------------------------------------------------------- 兩種語言一起調整

@pytest.mark.parametrize("layout", ["", "ink_v1"], ids=["舊排版", "新排版"])
def test_moving_both_languages_together_moves_both(layout):
    from tests.test_moving_many_captions_moves_each_as_asked import film as bilingual_film
    from twobyteasr.caption_style.caption_layer_transform import resolved_values
    from twobyteasr.caption_style.scoped_style import effective_layer_style
    from twobyteasr.caption_style.scoped_transform import transform_plan
    p = bilingual_film(**(dict(layout=layout) if layout else {}))
    place = lambda: {(cue.id, layer): shown["position_x"] for cue in p.cues for layer in ("original", "translation") if (shown := resolved_values(p, cue, layer))}
    before = place()
    for x in (500., 700.):                                                      # 移動過一次之後再移動，也要兩行一起走
        plan = transform_plan(p, ["c0", "c2"], "linked", dict(position_x=x))
        for cue in p.cues:
            cue.transform = plan.get(cue.id, cue.transform)
        assert place() == pytest.approx({key: x if key[0] in ("c0", "c2") else value for key, value in before.items()}, abs=.02)
    for layer in ("original", "translation"):                                   # 樣式面板顯示的字級就是畫面上的字級
        assert effective_layer_style(p, p.cues[1], layer).font_size == pytest.approx(resolved_values(p, p.cues[1], layer)["font_size"], abs=.02)


# ---------------------------------------------------------------- 換素材、嵌套、旁白

@pytest.mark.parametrize("length, end", [(12_000, 12_000), (5_000, 5_000)], ids=["換成比較長的", "換成比較短的"])
def test_an_out_point_at_the_end_follows_the_replaced_file(tmp_path, length, end):
    """出點原本設在片尾：換了素材後，片尾在哪，出點就在哪。"""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    p = SubtitleProject(StudioMedia(str(tmp_path / "舊.mp4"), duration_ms=8000, width=640, height=360, fingerprint="first"))
    p.validate()
    sequence_of(p).in_point_ms, sequence_of(p).out_point_ms = 1000, 8000
    asset, stack = p.media_pool[0], QUndoStack()
    identity = dict(fingerprint="second", duration_ms=length, has_video=True, has_audio=False, width=640, height=360)
    stack.push(media_graph_command(p, "重新链接素材", lambda working: relink_media_asset(
        working, asset.asset_id, str(tmp_path / "新.mp4"), fingerprint="second", identity=identity)))
    assert (sequence_of(p).in_point_ms, sequence_of(p).out_point_ms) == (1000, end)
    stack.undo()
    assert (sequence_of(p).in_point_ms, sequence_of(p).out_point_ms) == (1000, 8000)


def test_a_nested_clip_plays_at_normal_speed(draw):  # noqa: F811
    from tests.test_a_nested_sequence_loses_nothing import film as stacked
    from twobyteasr.timeline import nested_sequences as nests
    p = stacked()
    command, info = nests.nest_command(p, ["a", "b"], playhead_ms=0, render=draw)
    command.redo()
    clip = next(clip for track in p.video_tracks for clip in track.clips if clip.id == info["clip_id"])
    assert (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (0, 4000, 1000, 5000)


@pytest.mark.parametrize("rate", [1., 2., .5])
def test_the_narration_ends_where_it_is_heard_to_end(rate):
    from twobyteasr.timeline.cut_compile import narration_end
    p = lanes()
    clip = p.video_tracks[0].clips[0]
    clip.source_out_ms, clip.timeline_in_ms, clip.playback_rate = 4000, 500, rate
    clip.timeline_out_ms = 500 + round(4000 / rate)
    assert narration_end(p) == clip.timeline_out_ms


# ---------------------------------------------------------------- 重複的短句、已處理完的項目、一次改兩樣

@pytest.mark.parametrize("rows, wanted", [
    ([(1, 0., .8, "对的"), (2, 1., 1.8, "对的")], [(0., 1.8, "对的 对的")]),
    ([(1, 0., 2.6, "对的"), (2, 2.8, 5.4, "对的")], [(0., 2.6, "对的"), (2.8, 5.4, "对的")]),
    ([(1, 0., .8, "对的"), (3, 1., 1.8, "对的"), (2, .5, 1.2, "真的吗", "S02")], [(0., .8, "对的"), (.5, 1.2, "真的吗"), (1., 1.8, "对的")]),
], ids=["連著說兩次就合成一條", "合起來太長就維持兩條", "中間有別人插話就維持兩條"])
def test_a_repeated_short_answer_is_joined_only_when_it_reads_well(rows, wanted):
    import subtitle_core as core
    from twobyteasr.subtitle_rules.cue_cleanup import merge_consecutive_short_repeated_cues
    cues = [core.SubtitleCue(number, start, end, text, speaker=(who or ["S01"])[0]) for number, start, end, text, *who in rows]
    assert [(cue.start, cue.end, cue.text) for cue in merge_consecutive_short_repeated_cues(cues)] == wanted


@pytest.mark.parametrize("status", ["completed", "applied", "removed", "proposals_pending"])
def test_a_finished_item_stays_in_the_list_and_is_not_offered_again(status):
    """失敗過、後來處理完的那一句：重新開啟工程後仍要看得到它已經處理完，不會不見，也不會又被要求重試。"""
    from twobyteasr.recognition.processing_recovery import KEY, recover_units
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=6000), cues=[StudioCue("c0", 0, 1000, "第一句", evidence_refs=["segment:7"])])
    p.validate()
    p.asr_evidence = {"segment:7": dict(text="第一句", start_ms=0, end_ms=1000)}
    p.generation_metadata[KEY] = dict(units={"job:polish:7": dict(
        key="job:polish:7", job_id="job", stage="polish", status=status, retryable=False, cue_ids=["c0"], original_ids=["7"], reason="done")})
    units = recover_units(p, dict(job_id="job", polishing_summary=dict(fallback_ids=["7"], fallback_cues=1)))
    assert [(row["key"], row["status"], row["retryable"]) for row in units if row["stage"] == "polish"] == [("job:polish:7", status, False)]


@pytest.mark.parametrize("last", ["font_size", "spacing"])
def test_two_properties_changed_at_once_both_change(last):
    from twobyteasr.caption_style.scoped_style import style_patch_command
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=6000), cues=[StudioCue("a", 0, 1000, "一"), StudioCue("b", 2000, 3000, "二")])
    p.validate()
    look = lambda cue: (resolve_cue_visual(p, cue).style.font_size, resolve_cue_visual(p, cue).style.spacing)
    asked = dict(sorted(dict(font_size=71., spacing=6.).items(), key=lambda item: item[0] == last))
    before = look(p.cues[0]), look(p.cues[1])
    command = style_patch_command(p, ["a"], asked)
    command.redo()
    assert (look(p.cues[0]), look(p.cues[1])) == ((71., 6.), before[1])
    command.undo()
    assert (look(p.cues[0]), look(p.cues[1])) == before
