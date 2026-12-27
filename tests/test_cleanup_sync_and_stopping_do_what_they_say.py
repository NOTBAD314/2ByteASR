"""清理只碰程式自己的檔案、停止要立刻停、量出來的時間要對；小小的手抖或改動不能弄出錯誤。"""
import copy
import shutil
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401
from tests.test_a_film_made_in_parts_is_the_same_film import film as numbered, job, leftovers, parts, running  # noqa: F401  (fixture)
from tests.test_a_lock_holds_at_every_other_way_in import Page
from tests.test_cache_maintenance_safety import add, audio, service  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import film, needs_ffmpeg  # noqa: F401  (fixture)
from tests.test_highlights_make_the_cut_they_promise import simple
from tests.test_locks_hold_for_every_edit import linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_multilingual_terms import multilingual, store  # noqa: F401  (fixture)
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, task  # noqa: F401  (fixture)
from tests.test_waveform_clicks_set_the_right_times import desk  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 清理 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("place", ["cache", "somewhere else"])
def test_only_sound_in_its_own_folder_is_cleaned_away(service, tmp_path, place):  # noqa: F811
    """同名同內容、但放在別的資料夾的聲音檔，不是程式自己的快取，不能刪。"""
    source, moved = tmp_path / "old.wav", tmp_path / "moved.wav"
    source.write_bytes(b"original")
    payload = audio(service, source)
    if place != "cache":
        folder = service.paths.cache_root / "使用者放的" / payload.parent.name
        folder.parent.mkdir()
        payload.parent.rename(folder)
        for name in ("audio_meta.json", "audio_16k.npy"):
            add(service, folder / name, source, "audio", "cache_shared_audio")
        payload = folder / "audio_16k.npy"
    source.unlink()
    moved.write_bytes(b"original")
    audio(service, moved, age=1)
    service.clean(service.recommended(service.scan(include_models=False)), automatic=True)
    assert payload.exists() is (place != "cache")


@pytest.mark.parametrize("place, removed", [("visual-ocr-v1", True), ("使用者放的", False)])
def test_an_emptied_folder_is_removed_only_when_the_program_made_it(service, tmp_path, place, removed):  # noqa: F811
    source = tmp_path / "a.mp4"
    source.write_bytes(b"film")
    path = add(service, service.paths.cache_root / place / ("a" * 64) / "p1.jpg", source, "thumbnail", "visual_ocr", age=400)
    result = service.clean(service.recommended(service.scan(include_models=False)), automatic=True)
    assert [row["path"] for row in result.deleted] == [str(path)] and path.parent.exists() is not removed


# ---- 停止與失敗 -------------------------------------------------------------------------------------

def test_measuring_loudness_stops_at_once_when_cancelled(monkeypatch):
    """長片的響度要量很久；按了取消要馬上停，量測的程序也不能留著。"""
    import subprocess
    from twobyteasr.playback import project_loudness as loudness
    from twobyteasr.system import processes
    started, asked = [], []

    def slow(_command, *, purpose, **options):
        started.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **options))
        return started[-1]
    monkeypatch.setattr(processes, "popen_hidden_subprocess", slow)
    monkeypatch.setattr("twobyteasr.exports.audio_export.compile_audio_mix", lambda *_a, **_k: ([], [], "[a]"))
    begun = time.monotonic()
    with pytest.raises(InterruptedError):
        loudness.analyze_baseline("ffmpeg", dict(duration=3600., layers=[], sample_rate=48_000, channels=2), cancelled=lambda: asked.append(1) or len(asked) > 2)
    assert time.monotonic() - begun < 20 and started[0].poll() is not None


@needs_ffmpeg
def test_an_export_stops_before_the_disk_is_full_and_keeps_the_old_film(job, monkeypatch):  # noqa: F811
    from pathlib import Path
    from twobyteasr.exports import parallel_video_export as made
    Path(job.output_path).write_bytes(b"the film from yesterday")
    real = shutil.disk_usage
    monkeypatch.setattr(made, "shutil", SimpleNamespace(**{**vars(shutil), "disk_usage": lambda path: real(path)._replace(free=300 * 1024 ** 2)}))
    with pytest.raises(OSError, match="空间不足"):
        made.render_parallel_native(shutil.which("ffmpeg"), parts(job, 2))
    assert Path(job.output_path).read_bytes() == b"the film from yesterday" and leftovers(job) == [] and running() == []


@pytest.mark.parametrize("state", ["FAILED", "CANCELLED"])
def test_a_recording_that_cannot_be_indexed_is_reported_instead_of_waited_for(tmp_path, state):
    from twobyteasr.playback.project_edl import _recording_source
    source = tmp_path / "錄播.flv"
    source.write_bytes(b"flv")
    asked = []
    cache = SimpleNamespace(playback_source=lambda _path: ("", ""), sync_map=lambda _path: None, resolve=lambda path, reason: asked.append(path),
                            status=lambda _path: dict(state=state))
    with pytest.raises(RuntimeError, match="录播"):
        _recording_source(str(source), cache, lambda: False, time.monotonic() + 1)
    assert asked == [str(source)]


def test_saved_parts_are_not_shown_on_a_file_that_was_replaced(task):  # noqa: F811
    """辨識到一半，原本的影片被換成另一支：先前的字幕不屬於它。"""
    running_task, folder = task
    shard(folder, running_task, 0, "第一段")
    places = running_task.record["task"]["cache_directories"]
    assert len(places) == 1
    next(iter(places.values()))["sha256"] = "0" * 64
    running_task._save()
    with pytest.raises(ValueError, match="素材已经改变"):
        results_of(running_task)


# ---- 時間 ----------------------------------------------------------------------------------------

def test_how_well_captions_match_the_voice_is_a_share_of_one():
    from twobyteasr.subtitle_rules.subtitle_sync import best_offset
    speech = np.zeros(2000, np.float32)
    for start, end in ((100, 160), (300, 420), (700, 730), (1100, 1300), (1700, 1760)):
        speech[start:end] = 1
    offset, score, _confidence = best_offset(speech, speech, frame_ms=20)
    assert abs(offset) < 1 and score == pytest.approx(1, abs=1e-6)
    offset, score, _confidence = best_offset(np.roll(speech, 50), speech, frame_ms=20)
    assert offset == pytest.approx(1000, abs=1) and .98 < score <= 1
    half = speech.copy()
    half[1100:1200] = 0
    assert .7 < best_offset(speech, half, frame_ms=20)[1] < .95, "少了一段就只對上一部分"


def test_the_last_moment_of_a_voice_is_kept_when_frames_do_not_divide_evenly():
    from twobyteasr.subtitle_rules.subtitle_sync import envelope_activity
    quiet, loud = [1e-4] * 97, [.5] * 32
    active = envelope_activity(quiet + loud, frame_ms=10, out_frame_ms=40)
    assert len(active) == 33, "1290 毫秒要有 33 個 40 毫秒的格子"
    assert active[-1] == 1 and not active[:23].any()


def test_lines_one_millisecond_apart_are_still_next_to_each_other():
    from twobyteasr.recognition.cue_boundary_refine import candidate_pairs

    def line(name, start, end, who="S1"):
        return SimpleNamespace(id=name, start_ms=start, end_ms=end, speaker=who)
    rows = [line("a", 0, 1000), line("b", 1001, 2000), line("c", 1999, 3000), line("d", 3002, 4000), line("e", 4000, 5000, "S2")]
    assert [(left.id, right.id) for left, right in candidate_pairs(rows, lambda _cue: None)] == [("a", "b"), ("b", "c")]
    assert [(left.id, right.id) for left, right in candidate_pairs(rows, lambda cue: 1 if cue.id == "b" else None)] == [("b", "c")]


@pytest.mark.parametrize("span", [(0, 2000), (3000, 5000), (1000, 1500)])
def test_a_line_at_the_edge_of_its_scene_is_retimed_after_the_scene_moved(span):
    """辨識是對著剪好的時間軸做的；之後整段搬走，改這一句的時間仍然要寫回原來那個位置。"""
    from twobyteasr.timeline.studio_edit_sequence import caption_projection_sequence, map_timing_to_source, sequence_of
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", *span, "一句")])
    p.media_pool = [MediaAsset("a", "a.mp4", "a.mp4", duration_ms=60_000)]
    p.video_tracks = [VideoTrack("V1", name="V1", clips=[VideoClip("v", "a", 20_000, 25_000, 0, 5000)])]
    p.audio_tracks, p.av_track_groups = [], []
    p.validate()
    p.generation_metadata["timeline_recognition"] = dict(sequence=copy.deepcopy(caption_projection_sequence(p).to_dict()))
    part, = sequence_of(p).segments
    part.timeline_in_ms, part.timeline_out_ms = 9000, 14_000
    assert p.render_settings.get("_cue_domain") != "timeline"
    start, end = span
    assert map_timing_to_source(p, p.cues[0], 9000 + start, 9000 + end) == (start, end)


@pytest.mark.parametrize("at", [0, 100_000, 399_999, 400_000])
def test_every_moment_of_the_film_has_its_clip(tmp_path, at):
    from twobyteasr.timeline.studio_edit_sequence import EditSequenceRuntime, sequence_of
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    p = simple(tmp_path)
    playhead_edit_command(p, "split", 100_000).redo()
    sequence = sequence_of(p)
    first, second = sequence.segments
    found = EditSequenceRuntime(sequence).segment_for_source(at)
    assert found is not None and found.id == (first if at < 100_000 else second).id


# ---- 編輯 ----------------------------------------------------------------------------------------

def test_a_tiny_shake_on_the_waveform_changes_nothing(desk):  # noqa: F811
    """放很大時，手抖了十幾個像素只有幾毫秒：不夠一句話的長度，什麼都不改，也不能出錯。"""
    from twobyteasr.studio.waveform_timing import QApplication
    desk.timeline.set_visible_window(2300, 400)
    per_pixel = 400 / (desk.timeline._time_to_x(2700) - desk.timeline._time_to_x(2300))
    shake = (QApplication.startDragDistance() + 4) * per_pixel
    assert shake < 40
    desk.drag(2500, 2500 + shake)
    assert desk.saved == [] and desk.timeline._timing_preview == {} and desk.busy == [True, False]
    assert (desk.project.cues[1].start_ms, desk.project.cues[1].end_ms) == (2000, 3000)


def test_closing_the_mixer_without_saving_brings_the_old_sound_back(project):  # noqa: F811
    from twobyteasr.timeline.track_gain_mixer import TrackGainMixer
    free = linked_lane(project, second_track(project)).id
    page = Page(project)
    mixer = TrackGainMixer(page, project, free)
    mixer.strips[free].fader.setValue(-20.)
    mixer.timer.stop()
    page.heard.append(dict(page._gain_preview_values) or {free: -20.})
    mixer.reject()
    assert page.heard[-1] == {}, "最後聽到的要是原本的音量，不是試聽到一半的"
    assert not page.undo_stack.count()


def test_a_name_the_user_fixed_is_not_changed_by_importing_it_again(store):  # noqa: F811
    from twobyteasr.glossary import multilingual_terms as terms
    mine = multilingual()
    mine["names"]["en"].update(user_modified=True, confirmed=True, status="confirmed")
    kept = terms.save_concept(store, "test", mine)
    again = copy.deepcopy(kept)
    again["names"]["en"].update(mistranslations=["Alyria", "Aria Prime"], user_modified=False)
    again["names"]["ja"]["mishearings"] = ["アリヤ"]
    terms.import_concepts(store, "test", [again])
    found = next(row for row in terms.read_concepts(store, "test") if row["id"] == kept["id"])
    assert found["names"]["en"] == kept["names"]["en"]
    assert "アリヤ" in found["names"]["ja"]["mishearings"], "使用者沒有改過的可以補上新資料"


def test_deleting_one_moving_point_ignores_a_time_typed_next_to_it(project):  # noqa: F811
    """選了一個關鍵幀、改過時間欄又決定刪除：刪掉的是選的那一個，不是跳出「已有關鍵幀」。"""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QWidget
    from twobyteasr.timeline import pip_keyframes as keys
    track = project.video_tracks[1]
    clip = track.clips[0]
    first, last = clip.source_in_ms, clip.source_out_ms - 1
    clip.effects = {**clip.effects, keys.EFFECT_KEY: [keys._key(first, {}), keys._key(last, dict(opacity=.5))]}
    page, hints = QWidget(), []
    page.project, page.undo_stack = project, QUndoStack(page)
    page._selected_video_clip = lambda: (track, clip)
    page._show_studio_hint, page.timeline = hints.append, SimpleNamespace(playhead_ms=clip.timeline_in_ms)
    editor = keys._KeyEditor(page, (project, track, clip))
    editor.keys.setCurrentIndex(editor.keys.findData(first))
    editor.stamp.setValue(last)
    editor.delete.click()
    assert not hints and [row["source_ms"] for row in clip.effects[keys.EFFECT_KEY]] == [last]
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # 關掉的視窗要在它的上層消失前收好


@needs_ffmpeg
def test_a_marker_on_the_held_picture_stays_on_it(film, tmp_path):  # noqa: F811
    from twobyteasr.timeline.frame_hold import insert_hold
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
    p = SubtitleProject(StudioMedia(str(film), duration_ms=6000, width=64, height=36))
    p.validate()
    p.media_pool[0].offline = False
    sequence_of(p).markers = [TimelineMarker(id=name, time_ms=at) for name, at in (("前", 2999), ("剛好", 3000), ("後", 3001))]
    insert_hold(p, "V1", p.video_tracks[0].clips[0].id, 3000, directory=tmp_path).redo()
    width = sequence_of(p).timeline_duration_ms - 6000
    assert width > 0 and {mark.id: mark.time_ms for mark in sequence_of(p).markers} == {"前": 2999, "剛好": 3000, "後": 3001 + width}
