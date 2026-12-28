"""剪過的片段、別部影片的快取、刪掉的字幕、讀回檢查：該帶走的一起帶走，不該用的不能拿來用。"""
import json
import subprocess
import wave
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401
from tests.test_pixpin_and_nle_gestures import _pip_key, pip_page, pixpin_app, pixpin_page  # noqa: F401  (fixture)
from tests.test_stage9_cache_and_budget import context  # noqa: F401  (fixture)
from tests.test_waveform_shows_sound_where_it_is import FFMPEG, recording
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 匯出 ----------------------------------------------------------------------------------------------

@pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
def test_the_sound_of_a_film_cut_in_pieces_plays_the_pieces_in_order(tmp_path):
    """影片剪成三段匯出：每一段的聲音都要在，順序和剪的一樣，總長度也一樣。"""
    import numpy as np
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.video_export import _audio_arguments
    sound = recording(tmp_path / "talk.wav", 12, {1000: .2, 5000: .5, 9000: .8})
    pieces = ((8.5, 10.0), (.5, 2.0), (4.5, 6.0))
    job = RenderJob(str(sound), "", str(tmp_path / "out.mkv"), RenderSettings(width=64, height=36, fps=10), duration_seconds=4.5,
                    edit_segments=pieces, video_graph=dict(duration_ms=4500))
    made = tmp_path / "made.wav"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=16x16:d=1", *_audio_arguments(FFMPEG, job), "-ac", "1", "-ar", "16000", str(made)], check=True, timeout=60)
    with wave.open(str(made)) as file:
        heard = np.frombuffer(file.readframes(file.getnframes()), "<i2") / 32768
    assert len(heard) / 16000 == pytest.approx(4.5, abs=.02)
    loudest = [round(float(np.abs(heard[int(16000 * (at + .05)):int(16000 * (at + .25))]).max()), 1) for at in (.5, 2.0, 3.5)]
    assert loudest == [.8, .2, .5]
    assert all(np.abs(heard[int(16000 * at):int(16000 * (at + .4))]).max() < .02 for at in (0., 1., 2.5, 4.0))


@pytest.mark.parametrize("kind", ["vtt", "bcc", "jianying", "fcpxml"])
@pytest.mark.parametrize("change", ["last one missing", "one too many"])
def test_reading_back_a_file_notices_a_missing_or_extra_caption(kind, change):
    """檔案裡其他字幕都對，只是最後少一條（或多一條）：核對不能說沒問題。"""
    from twobyteasr.exports import subtitle_formats_extra as extra
    cues = [StudioCue(f"c{n}", n * 1000, n * 1000 + 800, f"第{n}句", speaker_id="S00") for n in range(4)]
    write = {"vtt": extra.compile_vtt, "bcc": extra.compile_bcc, "fcpxml": lambda rows: extra.compile_fcpxml(rows, name="t", fps=25),
             "jianying": lambda rows: extra.compile_jianying([extra.Row(c.start_ms, c.end_ms, c.text, "字幕") for c in rows], name="t")[0]}[kind]
    expected = [extra.Row(c.start_ms, c.end_ms, c.text, "字幕") for c in cues[:3]]
    assert extra.verify_rows(kind, write(cues[:3]), expected) == (3, [], True)
    count, problems, _ = extra.verify_rows(kind, write(cues[:2] if change == "last one missing" else cues), expected)
    assert count == (2 if change == "last one missing" else 4) and [row["field"] for row in problems] == ["count"]


# ---- 快取 ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", ["same", "another film", "an older program"])
def test_a_step_from_another_film_is_done_again(context, change):  # noqa: F811
    """快取資料夾被複製或同步過來：裡面記的是別部影片（或舊版格式）時，這一步要重做，也不能說已經做好。"""
    from pathlib import Path
    from twobyteasr.recognition import cache
    mine = dict(context[2], identity={"sha256": "a" * 64})
    before = set(Path(mine["cache_dir"]).glob("*"))
    assert cache.run_cached_stage("polished", mine, lambda: {"text": "別部影片"}, extra_signature={"n": 1}) == {"text": "別部影片"}
    assert cache.cached_stage_is_valid("polished", mine, {"n": 1}) and not cache.cached_stage_is_valid("polished", mine, {"n": 2})
    if change == "another film":
        mine = dict(mine, identity={"sha256": "b" * 64})
    elif change == "an older program":
        file, = (path for path in set(Path(mine["cache_dir"]).glob("polished*.json")) - before)
        file.write_text(json.dumps(dict(json.loads(file.read_text("utf-8")), schema=-1)), "utf-8")
    ready = cache.cached_stage_is_valid("polished", mine, {"n": 1})
    found = cache.run_cached_stage("polished", mine, lambda: {"text": "這部影片"}, extra_signature={"n": 1})
    assert (ready, found["text"]) == ((True, "別部影片") if change == "same" else (False, "這部影片"))


# ---- 剪輯 ----------------------------------------------------------------------------------------------

def test_hiding_works_for_every_shot_on_the_track():
    from twobyteasr.timeline.studio_media_pool import set_video_clip_enabled
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000))
    p.media_pool = [MediaAsset("a", "a.mp4", "a.mp4", duration_ms=9000)]
    p.video_tracks = [VideoTrack("V1", name="V1", clips=[VideoClip(f"v{n}", "a", n * 3000, n * 3000 + 3000, n * 3000, n * 3000 + 3000) for n in range(3)])]
    p.audio_tracks, p.av_track_groups = [], []
    p.validate()
    for clip in p.video_tracks[0].clips:
        set_video_clip_enabled(p, "V1", clip.id, False)
        assert [c.id for c in p.video_tracks[0].clips if not c.enabled] == [clip.id]
        set_video_clip_enabled(p, "V1", clip.id, True)


def test_a_line_is_retimed_in_the_scene_that_was_sped_up_and_moved():
    """辨識後把畫面加速又搬走，再拖這一句：要寫回的是辨識當時的時間，不是現在的。"""
    from tests.test_cut_range_regressions import recognition_project
    from twobyteasr.timeline.studio_edit_sequence import VideoSegment, map_timing_to_source, sequence_of
    p = recognition_project()
    part, = sequence_of(p).segments
    part.timeline_in_ms, part.timeline_out_ms = 3000, 13_000      # 20 秒加速成 10 秒，從第 3 秒開始
    cue = p.cues[0]
    assert map_timing_to_source(p, cue, 3500, 4000) == (1000, 2000)
    assert map_timing_to_source(p, cue, 3600, 4100) == (1200, 2200)
    assert map_timing_to_source(p, cue, 2900, 4000) is None, "拖到畫面外面沒有對應的時間"
    copy_ = VideoSegment("again", part.source_path, 0, 20_000, 13_000, 23_000)
    sequence_of(p).segments.append(copy_)
    sequence_of(p).segment_lineage["again"] = [part.id]
    assert map_timing_to_source(p, cue, 13_600, 14_100) == (1200, 2200), "複製出來的那一段也找得到同一句"


@pytest.mark.parametrize("managed", [True, False])
@pytest.mark.parametrize("delta", [250, -250])
@pytest.mark.parametrize("moved", [("c40", "c41"), ("c89",)], ids=["between others", "the last one"])
def test_moved_captions_keep_their_length(tmp_path, managed, delta, moved):
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
    path = save_project(recognised(3), tmp_path / "a.2byteproj")
    spans = lambda project: {row["id"]: (row["start_ms"], row["end_ms"]) for row in project.to_dict()["cues"]}
    before = spans(opened(path, False))
    p = opened(path, managed)       # 還沒被讀過：移動時走的是大型工程用的快速路徑
    command = move_selection_command(p, ClipSelection(cue_ids=set(moved)), delta)
    command.redo()
    after = spans(p)
    assert {key: after[key] for key in moved} == {key: (before[key][0] + delta, before[key][1] + delta) for key in moved}
    command.undo()
    assert spans(p) == before


@pytest.mark.parametrize("records", [True, False])
def test_a_deleted_caption_takes_its_translation_along(tmp_path, records):
    """舊工程只有譯文、沒有譯文紀錄；兩種都要：刪掉字幕，存檔裡不能留下它的譯文，復原後要回來。"""
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.timeline.studio_commands import delete_cues_command
    source = recognised(3)
    if not records:
        source.generation_metadata.pop("translation_records")
    p = opened(save_project(source, tmp_path / "a.2byteproj"), True)
    before = dict(source.generation_metadata["translations"])
    command = delete_cues_command(p, ["c40", "c89"])
    command.redo()
    left = p.to_dict()["generation_metadata"]["translations"]
    assert left == {key: value for key, value in before.items() if key not in ("c40", "c89")}
    command.undo()
    assert p.to_dict()["generation_metadata"]["translations"] == before


@pytest.mark.parametrize("at", [660, 690, 699, 705, 735])
def test_a_faded_shot_with_moving_keys_shows_the_same_moment_and_strength(pip_page, at):  # noqa: F811
    """兩個鏡頭淡接、又設了位置動畫：淡入淡出的濃淡要一起算；畫面取的是同一個時間點。"""
    from twobyteasr.timeline.pip_keyframes import EFFECT_KEY, integrate_preview
    from twobyteasr.timeline.studio_media_pool import active_video_clips
    from twobyteasr.timeline.studio_transitions import set_transition
    page = pip_page
    track, left = page._selected_video_clip()
    right = VideoClip("next", left.asset_id, source_in_ms=400, source_out_ms=1200, timeline_in_ms=700, playback_rate=2., audio_enabled=False)
    track.clips.append(right)
    page.project.validate()
    set_transition(page.project, "video", track.id, left.id, right.id, duration_ms=80)
    seen = lambda: {layer["clip_id"]: layer for layer in page._multitrack_preview_layers(at) if layer["track_id"] == track.id}
    plain = seen()
    assert set(plain) == {left.id, right.id} and 0 <= plain[right.id]["transform"]["opacity"] < 1
    shown = {clip.id: clip.source_in_ms + (at - clip.timeline_in_ms) * clip.playback_rate for lane, clip in active_video_clips(page.project, at) if lane is track}
    assert shown == pytest.approx({key: layer["source_ms"] for key, layer in plain.items()}, abs=1)
    right.effects[EFFECT_KEY] = [_pip_key(0, position_x=0., opacity=.6), _pip_key(1000, position_x=1., opacity=.6)]
    assert integrate_preview(page)
    moving = seen()
    assert moving[right.id]["transform"]["opacity"] == pytest.approx(.6 * plain[right.id]["transform"]["opacity"])


# ---- 翻譯與方案 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("picked", [["a", "b"], ["a", "b", "c"]])
def test_merge_and_translate_makes_one_line_and_starts_on_it(picked):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.studio.studio_cue_controller import StudioCueController
    from twobyteasr.studio.translation_actions import translate_selected
    p = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue(key, n * 1000, n * 1000 + 1000, f"第{n}句") for n, key in enumerate("abcd")])
    p.validate()
    asked, stack = [], QUndoStack()
    controller = SimpleNamespace(page=None, session=SimpleNamespace(project=p, undo_stack=stack), model_changed=lambda *_a, **_k: None)
    controller.merge_captions = lambda ids: StudioCueController.merge_captions(controller, ids)              # 產品真正的合併，不是替身
    page = SimpleNamespace(project=p, selected_cue_ids=lambda: picked, undo_stack=stack, cue_controller=controller,
                           select_cue=lambda key: asked.append(("select", key)), _open_translation_dialog=lambda **options: asked.append(options))
    translate_selected(page, merge=True)
    assert len(p.cues) == 5 - len(picked) and (p.cues[0].start_ms, p.cues[0].end_ms) == (0, len(picked) * 1000)
    assert all(f"第{n}句" in p.cues[0].text for n in range(len(picked)))
    assert asked[-1] == dict(scope="selected", auto_start=True) and state_for(p).selected_cue_id == p.cues[0].id
    stack.undo()
    assert [cue.id for cue in p.cues] == list("abcd")


def test_a_term_without_a_right_spelling_is_never_written_to_the_library(tmp_path):
    from twobyteasr.projects.series_store import SeriesStore
    store = SeriesStore(tmp_path / "series")
    show = store.create("節目", glossary_ids=["g1"])
    written = []
    store.settle(show.id, [dict(kind="term_entry", payload={"from": "蒙西", "to": blank}) for blank in ("", "  ", None)] +
                 [dict(kind="term_entry", payload={"from": "洛可", "to": "洛克"})], add_term=lambda *row: written.append(row) or True)
    assert [row[1:3] for row in written] == [("洛可", "洛克")]
