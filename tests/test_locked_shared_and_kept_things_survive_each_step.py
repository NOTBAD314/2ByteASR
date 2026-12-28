"""鎖定的片段留在原地、其他照移；共用同一素材的片段不受牽連；最近才用過的快取不清；
帶回來的字幕長度正確；整體縮放時正在調的那一條不跑掉。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

import subtitle_core
from tests.test_cache_maintenance_safety import service, wave  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import film, needs_ffmpeg  # noqa: F401  (fixture)
from tests.test_locks_hold_for_every_edit import linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_selection_changes_only_what_was_picked import contents, shifted
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, move_selection_command


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


# ---- 鎖定 --------------------------------------------------------------------------------------

def test_moving_a_selection_moves_everything_except_what_is_locked(project):  # noqa: F811
    p = project
    track = second_track(p)
    track.locked = linked_lane(p, track).locked = True
    clip, song = track.clips[0], song_lane(p).clips[0]
    before = contents(p)
    command = move_selection_command(p, ClipSelection(video_ids={clip.id}, audio_ids={song.id}, cue_ids={"host"}), 1500)
    command.redo()
    after = contents(p)
    assert after == {key: shifted(row, 1500) if key in (song.id, "host") else row for key, row in before.items()}
    command.undo()
    assert contents(p) == before


def test_deleting_a_selection_keeps_what_is_locked(project):  # noqa: F811
    p = project
    track = second_track(p)
    track.locked = linked_lane(p, track).locked = True
    clip, song = track.clips[0], song_lane(p).clips[0]
    before = contents(p)
    command = delete_selection_command(p, ClipSelection(video_ids={clip.id}, audio_ids={song.id}, cue_ids={"host"}))
    command.redo()
    assert contents(p) == {key: row for key, row in before.items() if key not in (song.id, "host")}
    command.undo()
    assert contents(p) == before


@needs_ffmpeg
def test_a_refused_hold_leaves_no_picture_on_the_disk(film, tmp_path):  # noqa: F811
    from twobyteasr.timeline.frame_hold import insert_hold
    p = SubtitleProject(StudioMedia(str(film), duration_ms=6000, width=64, height=36), cues=[StudioCue("a", 0, 1500, "一句")])
    p.validate()
    p.media_pool[0].offline = False
    folder = tmp_path / "pictures"
    folder.mkdir()
    clip = p.video_tracks[0].clips[0]
    insert_hold(p, "V1", clip.id, 2000, directory=folder)
    assert len(list(folder.rglob("*.*"))) >= 1
    for path in list(folder.rglob("*.*")):
        path.unlink()
    lane = next(a for a in p.audio_tracks for group in p.av_track_groups if group.audio_track_id == a.id)
    lane.locked = True
    with pytest.raises(ValueError, match="锁定"):
        insert_hold(p, "V1", clip.id, 2000, directory=folder)
    assert not list(folder.rglob("*.*"))


@needs_ffmpeg
@pytest.mark.parametrize("marked, after", [(1999, 1999), (2000, 2000), (2001, 4001)])
def test_the_chosen_end_of_the_export_moves_only_when_it_lies_behind_the_hold(film, tmp_path, marked, after):  # noqa: F811
    from twobyteasr.timeline.frame_hold import HOLD_MS, insert_hold
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
    p = SubtitleProject(StudioMedia(str(film), duration_ms=6000, width=64, height=36), cues=[StudioCue("a", 0, 1500, "一句")])
    p.validate()
    p.media_pool[0].offline = False
    sequence_of(p).in_point_ms, sequence_of(p).out_point_ms = 500, marked
    sequence_of(p).markers = [TimelineMarker(id="m", time_ms=marked)]
    command = insert_hold(p, "V1", p.video_tracks[0].clips[0].id, 2000, directory=tmp_path)
    command.redo()
    assert HOLD_MS == 2000 and (sequence_of(p).in_point_ms, sequence_of(p).out_point_ms) == (500, after)
    assert [mark.time_ms for mark in sequence_of(p).markers] == [after]
    command.undo()
    assert (sequence_of(p).in_point_ms, sequence_of(p).out_point_ms) == (500, marked)


# ---- 開關與換素材 --------------------------------------------------------------------------------

def test_hiding_a_clip_hides_its_sound_and_showing_it_brings_both_back(project):  # noqa: F811
    from twobyteasr.playback.audio_graph import capture_audio_graph
    from twobyteasr.timeline.studio_media_pool import set_video_clip_enabled
    p = project
    track = second_track(p)
    clip = track.clips[0]
    heard = lambda: any(row["audio_enabled"] and row["timeline_in_ms"] <= 11_000 < row["timeline_out_ms"] and row["asset_id"] == clip.asset_id
                        for row in capture_audio_graph(p)["segments"])
    assert heard()
    set_video_clip_enabled(p, track.id, clip.id, False)
    assert not heard()
    set_video_clip_enabled(p, track.id, clip.id, True)
    assert heard()


def test_a_shorter_replacement_leaves_the_clips_of_every_other_file_alone(project, tmp_path):  # noqa: F811
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    p = project
    asset = next(a for a in p.media_pool if a.canonical_source.endswith("clip.mp4"))
    mine = {c.id for t in (*p.video_tracks, *p.audio_tracks) for c in t.clips if c.asset_id == asset.asset_id}
    before = contents(p)
    relink_media_asset(p, asset.asset_id, tmp_path / "short.mp4", identity=dict(fingerprint="n", duration_ms=1200, has_video=True, has_audio=True,
                                                                              audio_streams=[{"ordinal": 0}]))
    after = contents(p)
    assert {key: row for key, row in after.items() if key not in mine} == {key: row for key, row in before.items() if key not in mine}
    assert {after[key][2] - after[key][1] for key in mine if key in after} == {1200}


def test_a_clip_can_be_moved_to_the_very_beginning():
    from twobyteasr.timeline.clip_time_mapper import clip_timing_from, moved_timing, trimmed_left
    timing = clip_timing_from(dict(clip_id="a", source_in_ms=1000, source_out_ms=5000, timeline_in_ms=3000, timeline_out_ms=5000, playback_rate=2.))
    span = lambda row: (row.timeline_in_ms, row.timeline_out_ms, row.source_in_ms, row.source_out_ms)
    assert span(moved_timing(timing, 0)) == span(moved_timing(timing, -500)) == (0, 2000, 1000, 5000)
    assert span(moved_timing(timing, 7000)) == (7000, 9000, 1000, 5000)
    assert span(trimmed_left(timing, 4000)) == (4000, 5000, 3000, 5000)
    assert span(trimmed_left(timing, 2500)) == (2500, 5000, 0, 5000)
    assert span(trimmed_left(timing, 9000)) == (4999, 5000, 4998, 5000)
    slow = clip_timing_from(dict(clip_id="b", source_in_ms=1000, source_out_ms=1500, timeline_in_ms=3000, timeline_out_ms=5000, playback_rate=.25))
    assert span(trimmed_left(slow, 4999)) == (4999, 5000, 1499, 1500)          # 慢動作修到只剩一點：來源也還有東西


# ---- 清理快取 -----------------------------------------------------------------------------------

def test_only_old_leftovers_of_a_deleted_video_are_cleaned_by_hand(service):  # noqa: F811
    """原片不在了：放了一週以上的波形可以清；三天前才用過的可能是唯一的副本，手動清理也要留著。"""
    old, recent = wave(service, "a"), wave(service, "b", age=3)
    items = [item for item in service.scan(include_models=False).items if item.path in (str(old), str(recent))]
    assert len(items) == 2
    result = service.clean(items)
    assert [row["path"] for row in result.deleted] == [str(old)]
    assert [row["path"] for row in result.skipped] == [str(recent)] and recent.is_file()


def test_a_recent_waveform_stays_when_the_video_disappears_during_cleaning(service):  # noqa: F811
    """掃描時原片還在，按下清理時已經不見了：這份波形成了唯一的副本，不能刪。"""
    from tests.test_cache_maintenance_safety import add
    made = {}
    for name, key in (("still.mov", "a"), ("gone.mov", "b")):
        source = service.paths.user_data_root / name
        source.write_bytes(b"video")
        made[name] = add(service, service.roots[1] / "waveform-cache" / (key * 32 + "-a1") / "lod0.f32", source, "waveform", "waveform_cache", age=3)
    items = [item for item in service.scan(include_models=False).items if item.path in {str(path) for path in made.values()}]
    assert len(items) == 2 and all(item.cleanable for item in items)
    (service.paths.user_data_root / "gone.mov").unlink()
    result = service.clean(items)
    assert [row["path"] for row in result.deleted] == [str(made["still.mov"])]
    assert made["gone.mov"].is_file()


# ---- 字幕 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("source_end", [22_000, 24_000])
def test_a_caption_brought_back_to_the_full_recording_spans_what_was_said(source_end):
    """剪掉的字幕放回整段錄影時，用的是原片裡說話的時間；以兩倍速播放過的片段，原片時間比較長。"""
    from dataclasses import asdict
    from twobyteasr.projects.studio_project import _normalized_media_source
    from twobyteasr.timeline.studio_caption_timeline import restore_generated_edit_captions, stash_generated_edit_captions
    p = SubtitleProject(StudioMedia("full.mp4", duration_ms=60_000), cues=[StudioCue("kept", 1000, 2000, "留著的")])
    away = StudioCue("away", 5000, 7000, "剪掉的一句")
    away.validate()
    anchor = dict(source_path=_normalized_media_source("full.mp4"), source_start_ms=20_000, source_end_ms=source_end)
    other = dict(cue=asdict(StudioCue("else", 0, 900, "別支影片的")), receipt={}, anchor=dict(anchor, source_path="別的.mp4"), parts=[])
    stash_generated_edit_captions(p, [dict(cue=asdict(away), receipt={}, anchor=anchor, parts=[]), other])
    assert restore_generated_edit_captions(p, "full.mp4") == 1
    assert [(c.id, c.start_ms, c.end_ms, c.text) for c in p.cues] == [("kept", 1000, 2000, "留著的"), ("away", 20_000, source_end, "剪掉的一句")]
    assert restore_generated_edit_captions(p, "full.mp4") == 0


def test_taking_back_a_mixed_language_answer_removes_every_trace_of_it():
    from twobyteasr.timeline.language_review_commands import ConfirmMixedLanguageCommand
    region = dict(id="o1", status="observation", reason="language_guard_pending", start_sample=0, end_sample=16_000)
    p = SubtitleProject(StudioMedia("a.wav", duration_ms=1000))
    p.generation_metadata["transcript_acceptance"] = {"observed_ranges": [copy.deepcopy(region)]}
    command = ConfirmMixedLanguageCommand(p, "o1")
    command.redo()
    assert p.generation_metadata["transcript_acceptance"]["observed_ranges"][0]["confirmed_mixed_language"] is True
    command.undo()
    assert p.generation_metadata["transcript_acceptance"]["observed_ranges"] == [region]


@pytest.mark.parametrize("factor", [.5, 1.3, 2.])
def test_scaling_all_captions_keeps_the_one_being_adjusted_in_its_place(factor):
    """一起放大時，以正在調的那一條為準：它留在原位，其他的往外散開或往內靠。"""
    from twobyteasr.caption_style.caption_group_transform import GroupTransformCommand, shared_after
    from twobyteasr.caption_style.caption_layer_transform import resolved_values, transform_command
    p = SubtitleProject(StudioMedia("", duration_ms=10_000, width=1920, height=1080), cues=[StudioCue("a", 0, 1000, "第一條"), StudioCue("b", 5000, 7000, "後一條")])
    transform_command(p, ["a"], "original", {"position_x": 700, "position_y": 300}).redo()
    transform_command(p, ["b"], "original", {"position_x": 900, "position_y": 800}).redo()
    place = lambda cue: [resolved_values(p, cue, "original")[name] for name in ("position_x", "position_y", "scale_x")]
    (ax, ay, scale), (bx, by, _) = map(place, p.cues)
    command = GroupTransformCommand(p, shared_after(p, p.cues[0], "original", {"scale_x": scale * factor, "scale_y": scale * factor}))
    command.redo()
    assert place(p.cues[0]) == pytest.approx([ax, ay, scale * factor])
    assert place(p.cues[1]) == pytest.approx([ax + (bx - ax) * factor, ay + (by - ay) * factor, scale * factor])
    command.undo()
    assert place(p.cues[0]) == pytest.approx([ax, ay, scale])


# ---- 從候選產生剪輯、換掉一段之後再復原 ------------------------------------------------------------

def test_a_generated_cut_keeps_what_was_set_on_every_scene():
    """每一段各自調過大小；挑出三段產生剪輯後，每一段仍是自己的大小，最後一段也一樣。"""
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate
    p = SubtitleProject(StudioMedia("talk.mp4", duration_ms=60_000, width=1920, height=1080), cues=[])
    p.validate()
    for at in (20_000, 40_000):
        track = p.video_tracks[0]
        clip = next(c for c in track.clips if c.timeline_in_ms < at < c.timeline_out_ms)
        clip_edit_command(p, track.id, "split", clip_id=clip.id, time_ms=at).redo()
    for clip, size in zip(p.video_tracks[0].clips, (1.1, 1.2, 1.3)):
        clip.transform.scale_x = clip.transform.scale_y = size
    pick = lambda name, a, b: HighlightCandidate(name, name, a, b, status="accepted", range_status="manual")
    generate_edit_command(p, [pick("c", 45_000, 50_000), pick("a", 2000, 6000), pick("b", 25_000, 30_000)]).redo()
    assert [(c.source_in_ms, c.source_out_ms, c.transform.scale_x) for c in p.video_tracks[0].clips] == [
        (45_000, 50_000, 1.3), (2000, 6000, 1.1), (25_000, 30_000, 1.2)]


def test_a_caption_that_survives_a_cut_whole_is_still_the_same_caption():
    """有逐字時間的字幕整句留下來時編號不變：譯文、樣式都掛在編號上。"""
    from tests.test_captions_find_their_place_after_every_rearrangement import arranged, remap, spoken
    kept, dropped = remap(spoken(), arranged(("one", 0, 30_000, 0)), arranged(("late", 10_000, 20_000, 0), ("early", 0, 9000, 10_000)))
    assert kept == [("a", 11_000, 14_000, "甲乙丙")] and not dropped


def test_putting_back_a_replaced_part_puts_back_the_language_too():
    """整份是義大利語的工程，把內容重新辨識成英語再復原：工程的語言要回到原本的，不是留著英語。"""
    from tests.test_language_range_recovery import EN, IT, candidate, pending
    from twobyteasr.recognition.range_recognition import history_entry, range_payload, splice_range
    from twobyteasr.recognition.transcript_acceptance import register_candidate
    from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
    p = SubtitleProject(StudioMedia("", duration_ms=2000), cues=[StudioCue("old", 0, 2000, IT)])
    p.validate()
    p.generation_metadata.update(language=dict(code="it", requested="it"), transcript_acceptance=dict(
        pending(), candidate_rows=[dict(start=0., end=2., text=IT, language="Italian")]))
    result = SubtitleProject(StudioMedia("", duration_ms=2000), cues=[StudioCue("new", 0, 2000, EN)])
    result.validate()
    result.generation_metadata["transcript_acceptance"] = register_candidate(pending(), "scope", candidate())
    plan = splice_range(p, (0, 2000), range_payload(result, 0, 2000, prefix="recovered"), foreign_speakers=False)
    command = ReplaceRangeCuesCommand(p, plan, history_entry(plan))
    command.redo()
    assert p.generation_metadata["language"]["code"] == "en"
    command.undo()
    assert p.generation_metadata["language"] == dict(code="it", requested="it")


# ---- 送出去問的、讀回來的 -------------------------------------------------------------------------

@pytest.mark.parametrize("sentences", [1, 2, 5])
def test_every_long_sentence_is_asked_about_and_gets_its_pause(sentences):
    from types import SimpleNamespace
    from tests.test_pause_marks_20261122 import fake_provider
    from twobyteasr.providers.asr_provider_snapshot import TimeoutPolicy
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules import pause_marks
    from twobyteasr.subtitle_rules.language_rules import language_scope
    said = ["估计这把不能靠阿布了得靠那个迪莫了", "今天早上我去买菜了下午再去看电影", "他说他不想来了我们自己去吧好吗",
            "这个地方我来过了上次是和你一起的", "你先把门关上吧外面的风实在太大了"][:sentences]
    want = ["估计这把不能靠阿布了 得靠那个迪莫了", "今天早上我去买菜了 下午再去看电影", "他说他不想来了 我们自己去吧好吗",
            "这个地方我来过了 上次是和你一起的", "你先把门关上吧 外面的风实在太大了"][:sentences]
    provider, _calls = fake_provider({a: b.replace(" ", "，") + "。" for a, b in zip(said, want)})
    rows = [SpeechSegment(i, i * 3, i * 3 + 3, text, .9, []) for i, text in enumerate(said)]
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh", enable_domain_terms=False), legacy=subtitle_core):
        result = pause_marks.mark_pause_spaces(rows, SimpleNamespace(timeout_policy=TimeoutPolicy(), thinking_protocol="auto"), provider=provider)
    assert [row.text for row in result] == want


def test_a_long_answer_has_room_for_the_whole_sentence():
    """回覆要把整句抄一遍；留給回覆的長度太短，長句會被截斷，整句就白問了。"""
    from types import SimpleNamespace
    from twobyteasr.providers.asr_provider_snapshot import TimeoutPolicy
    from twobyteasr.subtitle_rules import pause_marks
    asked = []
    provider = SimpleNamespace(complete=lambda messages, **options: asked.append(options["max_tokens"]) or '{"lines": []}')
    snapshot = SimpleNamespace(timeout_policy=TimeoutPolicy(), thinking_protocol="auto")
    for lengths in ([600], [600, 600], [30, 900]):
        pause_marks._request(provider, snapshot, [dict(id=n, text="話" * size) for n, size in enumerate(lengths)], lambda: False)
        assert asked[-1] >= sum(lengths)


def test_corrections_are_sent_in_full_batches_that_never_split_a_known_word():
    from types import SimpleNamespace
    from twobyteasr.subtitle_rules import correction
    term = max(correction.BOUNDARY_COHESION_TERMS, key=len)
    texts = ["前面的一句話", "再來一句" + term[:1], term[1:] + "後面", "最後的一句", term[:1], term[1:]]
    items = [SimpleNamespace(text=text) for text in texts]
    for cues, chars in ((2, 10_000), (3, 10_000), (1, 10_000), (50, 80), (50, 1)):
        batches = correction.split_items_for_api(items, max_cues=cues, max_chars=chars)
        assert [item for batch in batches for item in batch] == items and all(batches)
        assert all(len(batch) <= max(cues, 2) for batch in batches)
    batches = [[item.text for item in batch] for batch in correction.split_items_for_api(items, max_cues=2, max_chars=10_000)]
    assert batches[:2] == [texts[:1], texts[1:3]]


def test_other_editors_are_told_how_long_each_file_really_is():
    """Resolve 用素材的可用範圍決定片段能往外拉多少；寫成零就拉不動。"""
    from twobyteasr.exports import cut_interchange
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, VideoClip, VideoTrack
    p = SubtitleProject(StudioMedia("D:/a.mp4", duration_ms=60_000, width=1280, height=720), cues=[])
    p.media_pool = [MediaAsset(asset_id=key, display_name=name, canonical_source="D:/" + name, duration_ms=length,
                               video_metadata={"has_video": key != "song"}, audio_metadata={"has_audio": True})
                    for key, name, length in (("main", "a.mp4", 60_000), ("song", "b.wav", 40_000))]
    p.video_tracks = [VideoTrack("V1", name="主軌", clips=[VideoClip("a", "main", 2000, 10_000, 0, 8000)])]
    p.audio_tracks = [AudioTrack("A1", name="原聲", clips=[AudioClip("s", "song", 500, 3500, 0, 3000)])]
    p.av_track_groups = []
    found = {}
    for track in cut_interchange.to_otio(p, 25, {})["tracks"]["children"]:
        for clip in track["children"]:
            found[clip["name"]] = clip["media_references"]["DEFAULT_MEDIA"]["available_range"]["duration"]["value"]
    assert found == {"a.mp4": 60 * 25, "b.wav": 40 * 25}


def test_a_measured_window_is_stored_only_under_its_own_text_and_language(tmp_path):
    """量好的時間存到硬碟時，內容或語言對不上的不可以存進去，不然下次會拿錯。"""
    from twobyteasr.recognition import alignment_checkpoints as store
    identity = dict(text="你好", language="zh", window_start_ms=0, window_end_ms=1000)
    spec = dict(root=str(tmp_path), key=store._digest(identity), identity=identity)
    row = dict(identity, status="aligned", id="1")
    for wrong in (dict(row, language="ja"), dict(row, text="再見"), dict(row, window_end_ms=900), dict(row, status="failed")):
        store.save_worker_checkpoint(spec, wrong, {})
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError):
        store.save_worker_checkpoint(dict(spec, key="0" * 64), row, {})
    assert not list(tmp_path.iterdir())
    store.save_worker_checkpoint(spec, row, {})
    assert [path.name for path in tmp_path.iterdir()] == [spec["key"] + ".json.gz"]


@pytest.mark.parametrize("text, position, cut", [
    ("hello wonderful world", 8, 5), ("hello wonderful world", 13, 15), ("  hello wonderful", 4, 7), ("hello wonderful  ", 14, 5),
    ("wonderful", 4, 4), ("  wonderful  ", 5, 5), ("你好世界", 2, 2), ("hello world", 5, 5), ("hello world", 6, 6),
    ("你好world 再見朋友", 2, 2), ("你好world 再見朋友", 7, 7), ("你好world 再見朋友", 9, 9)])
def test_a_cut_inside_an_english_word_moves_to_a_space_between_words(text, position, cut):
    """前後多餘的空白不是詞與詞之間：移到那裡會切出一條空的字幕。"""
    from twobyteasr.timeline.studio_timing import split_texts_at, word_safe_position
    assert word_safe_position(text, position) == cut
    assert all(piece.strip() for piece in split_texts_at(text, cut))


def test_a_half_finished_export_says_which_files_are_already_there(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.exports.studio_subtitle_export import SubtitlePublicationError
    done = [SimpleNamespace(path=tmp_path / name) for name in ("甲.srt", "乙.srt")]
    text = str(SubtitlePublicationError(tmp_path / "丙.srt", done, "磁碟已滿"))
    assert all(name in text for name in ("甲.srt", "乙.srt", "丙.srt", "磁碟已滿"))
    assert "无" in str(SubtitlePublicationError(tmp_path / "丙.srt", [], "磁碟已滿"))
