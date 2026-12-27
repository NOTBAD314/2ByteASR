"""救援的說明、確認過的名字、清理、交給別的剪輯軟體、給 AI 看的時間表：最後一項和「沒有放進去的東西」都要交代清楚。"""
import json
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401
from tests.test_ai_cut import app, media, sheet  # noqa: F401  (fixture)
from tests.test_an_ai_cut_keeps_everything_when_done_again import compiled, tools  # noqa: F401  (fixture)
from tests.test_cached_preview_is_never_an_old_picture import movie
from tests.test_cut_preview import project_for
from tests.test_editor_draft_file_is_never_lost_or_revived import Editing, drafts, page, saved, target  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import FFMPEG, needs_ffmpeg
from tests.test_locks_hold_for_every_edit import linked_lane, project, second_track  # noqa: F401  (fixture)
from tests.test_other_editors_get_the_same_cut import STILLS, project as cut_project  # noqa: F401  (fixture)
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, shown, task  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue


# ---- 救援 ---------------------------------------------------------------------------------------------

def test_a_rescue_says_how_many_lines_are_not_in_the_cut(tmp_path):
    """剪掉的段落裡的字幕不會出現在 SRT；說明檔要講有幾條、是哪幾條，不然使用者會以為全部都在。"""
    from twobyteasr.exports.subtitle_rescue import rescue_subtitles
    from twobyteasr.timeline.studio_edit_commands import delete_video_segments_command, razor_video_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    made = SubtitleProject(StudioMedia("talk.mp4", duration_ms=60_000), speakers=[StudioSpeaker("S01", "甲")],
                           cues=[StudioCue(f"c{n}", n * 10_000 + 1000, n * 10_000 + 3000, f"第{n}句", "S01") for n in range(6)])
    made.validate()
    razor_video_command(made, 40_000).redo()
    delete_video_segments_command(made, [sequence_of(made).segments[1].id]).redo()
    source = save_project(made, tmp_path / "片子.2byteproj")
    out = rescue_subtitles(source, tmp_path / "out")
    manifest = json.loads((out / "rescue-manifest.json").read_text("utf-8"))
    assert manifest["outside_current_timeline_ids"] == ["c4", "c5"]
    assert [note for note in manifest["notes"] if "不在当前剪辑" in note and note.startswith("2 ")]
    everything, = out.glob("*_全部.srt")
    assert "第3句" in everything.read_text("utf-8") and "第4句" not in everything.read_text("utf-8")


def test_a_draft_is_not_reported_as_restored_when_another_line_was_opened(drafts, page):
    """編輯框打開的是別的對象（例如原文，不是草稿的譯文）時不能說「已恢復」，也不能把草稿寫進去。"""
    from twobyteasr.projects import editor_recovery
    from twobyteasr.subtitle_rules.subtitle_translation import set_manual
    set_manual(page.project, "c", "舊的譯文")
    saved(drafts, "one", base_text="舊的譯文", text="譯到一半", target=vars(target("c", "translation")))
    row, = editor_recovery.candidates("p")
    really = page._open_caption_editor
    page._open_caption_editor = lambda key, _layer: really(key, "original")
    assert editor_recovery.restore_into_editor(page, row) is False
    assert page.subtitle_edit_input.toPlainText() == "原句"


def test_a_job_saved_without_its_stamp_can_still_be_recovered(tmp_path):
    from twobyteasr.recognition.recognition_recovery import recover_report
    kept = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 0, 1000, "存下來的字")])
    kept.validate()
    kept.generation_metadata["media_identity"] = {"fingerprint": "talk"}
    save_project(kept, tmp_path / "checkpoint.2byteproj")
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"job_id": "job-1", "media": {"path": "a.mp4"}, "result": {"outputs": {"recovery_project": "checkpoint.2byteproj"}}}), "utf-8")
    try:
        found = recover_report(path, recovery_root=tmp_path / "back")
    except ValueError as refused:
        assert "身份" in str(refused)                              # 身分對不上時可以拒絕，但不能是內部錯誤
    else:
        assert [cue.text for cue in load_project(found).cues] == ["存下來的字"]


# ---- 確認過的名字與詞庫 ----------------------------------------------------------------------------------

def test_a_confirmed_name_remembers_every_line_it_was_heard_in():
    from twobyteasr.glossary.project_entity_confirmations import confirmation_receipt
    made = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(key, n * 2000, n * 2000 + 1000, f"{key} 艾麗呀") for n, key in enumerate("abc")])
    receipt = confirmation_receipt(made, "艾麗呀", "艾莉娅", ["c", "a"])
    assert [row["cue_id"] for row in receipt["confirmed_occurrences"]] == ["a", "c"]


def test_replacing_one_built_in_word_does_not_bring_back_another(tmp_path, monkeypatch):
    """內建詞改寫或刪除後會藏起來；再改第二個內建詞時，先前藏起來的不能又跑出來。"""
    import subtitle_core as legacy
    from twobyteasr.glossary.term_editing import edit_term, library_terms
    from twobyteasr.glossary.terminology import snapshot_glossaries
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {"库": {"identity": "hidden", "terms": [
        {"canonical": name, "aliases": [], "replacement_mode": "global"} for name in ("骨龙", "银狼", "白塔")]}})
    monkeypatch.setattr(legacy, "_profile_lexicon_paths_for", lambda *_: [])

    def words():
        return {row.canonical: row for row in library_terms(snapshot_glossaries(legacy, ["hidden"]))}
    edit_term(legacy, words()["骨龙"], delete=True)
    edit_term(legacy, words()["银狼"], "银色之狼", [])
    assert set(words()) == {"银色之狼", "白塔"}


# ---- 只清自己做的暫存檔 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("category, producer, name", [
    ("thumbnail", "visual_ocr", "frame.jpg"), ("thumbnail", "somebody_else", "a.jpg"), ("audio", "user_recording", "audio_16k.npy"), ("waveform", "", "outline.f32")])
def test_a_cache_file_of_unknown_origin_never_counts_as_expired(tmp_path, category, producer, name):
    from twobyteasr.storage.storage_reclaim import expired_derivative
    paths = SimpleNamespace(user_data_root=tmp_path, cache_root=tmp_path / "cache")
    item = SimpleNamespace(category=category, producer=producer, path=str(tmp_path / "cache" / ("0" * 24) / name), rebuild="local",
                           last_used=10.0, identity=(1, 2, 3, 5e9), source=str(tmp_path / "talk.mp4"))
    assert not expired_derivative(paths, item, 1000.0)
    mine = SimpleNamespace(**{**vars(item), "category": "audio", "producer": "cache_shared_audio", "path": str(tmp_path / "cache" / ("0" * 24) / "audio_16k.npy")})
    assert expired_derivative(paths, mine, 1000.0)


def test_a_damaged_spare_copy_is_not_put_in_place_of_the_settings(tmp_path):
    from twobyteasr.storage import studio_settings
    settings = tmp_path / "SubtitleStudioPreview" / "settings.json"
    studio_settings.update_settings(settings, lambda data: data.update(style="我的"))
    spare = studio_settings._external_copy(settings)
    assert spare.is_file()
    settings.unlink()
    spare.write_bytes(b"{ half of a fi")
    studio_settings.protect_studio_settings(settings)
    assert not settings.exists(), "壞掉的備份不能當成設定放回去"


# ---- 譯文與字幕 -----------------------------------------------------------------------------------------

def test_a_change_to_the_last_line_also_stops_an_outdated_translation():
    from twobyteasr.studio.translation_actions import capture_intent, intent_current
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    made = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(key, n * 2000, n * 2000 + 1000, key) for n, key in enumerate("abc")])
    made.validate()
    window = SimpleNamespace(project=made)
    for ids in (None, ["c"]):
        asked = capture_intent(window, ids, "zh-Hans")
        assert intent_current(window, asked, "zh-Hans")
        SetCueFieldsCommand(made, "c", {"text": made.cues[-1].text + "改"}, "字幕").redo()
        assert not intent_current(window, asked, "zh-Hans")


@pytest.mark.parametrize("managed", [True, False])
def test_a_caption_cannot_be_split_at_its_very_end(tmp_path, managed):
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.timeline.studio_commands import split_cue_command
    made = opened(save_project(recognised(5, 12), tmp_path / "p.2byteproj"), managed=managed)
    row = made.cues[3]
    before = [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in made.cues]
    for point in (row.start_ms, row.end_ms, row.end_ms + 10):
        with pytest.raises(ValueError):
            split_cue_command(made, row.id, point, row.text[:3], row.text[3:]).redo()
    assert [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in made.cues] == before


# ---- 交給別的剪輯軟體、給 AI 看的時間表 ---------------------------------------------------------------------

def test_every_part_of_the_file_for_resolve_says_what_it_is(cut_project):
    """OpenTimelineIO 靠每一塊的種類名稱來讀；少一個，整個檔案就打不開。"""
    from twobyteasr.exports import cut_interchange

    def kinds(value):
        if isinstance(value, list):
            return [kind for item in value for kind in kinds(item)]
        if not isinstance(value, dict):
            return []
        shape = {"start_time": "TimeRange.1", "rate": "RationalTime.1", "target_url": "ExternalReference.1"}
        own = [(name, value.get("OTIO_SCHEMA")) for key, name in shape.items() if key in value and "fps" not in value]
        return own + [kind for item in value.values() for kind in kinds(item)]
    found = kinds(cut_interchange.to_otio(cut_project, 25, STILLS))
    assert found and all(wanted == given for wanted, given in found)


def test_the_time_table_for_the_ai_lists_every_shot(compiled, media):
    from twobyteasr.timeline import cut_compile
    raw = sheet(media)
    made, side, report = compiled(raw)
    table = cut_compile.timeline_table(made, side)
    assert [line.split()[1] for line in table.splitlines() if line.startswith("## ")] == [shot["id"] for shot in raw["shots"]]


def test_the_preview_of_an_ai_cut_names_what_is_still_missing(compiled, media):
    from twobyteasr.timeline import cut_compile
    raw = sheet(media)
    made, _side, _report = compiled(raw)
    shown = {row[0]: row[5] for row in cut_compile.preview(made, raw).shots}
    assert "待替换" in shown["s02"] and "路网全景" in shown["s02"]
    assert shown["s01"].count("pv.mp4") == 2 and shown["s03"].count("pv.mp4") == 1


def test_a_box_covers_the_part_of_the_picture_it_was_drawn_on(compiled, media):
    from twobyteasr.timeline import cut_compile
    made, _side, _report = compiled(sheet(media))
    boxes = [clip.effects["contentLayer"]["doc"] for track in made.video_tracks for clip in track.clips
             if (clip.effects.get("contentLayer") or {}).get("kind") == "shape"]
    (item,), = [shape["paths"] for shape in boxes[0]["items"]]
    width, height = boxes[0]["size"]
    assert (item["cx"] / width, item["cy"] / height, item["w"] / width, item["h"] / height) == pytest.approx((.25, .25, .3, .3))


def test_an_export_without_any_sound_says_so():
    from twobyteasr.exports.audio_delivery import mix_format
    with pytest.raises(ValueError, match="没有可听音轨"):
        mix_format("ffmpeg", [], SimpleNamespace(audio_sample_rate=0, audio_channels=0, container="wav"))


# ---- 視窗裡的選擇 ---------------------------------------------------------------------------------------

def test_setting_everything_back_to_zero_includes_the_last_track(project):  # noqa: F811
    from tests.test_a_lock_holds_at_every_other_way_in import Page
    from twobyteasr.timeline.track_gain_mixer import TrackGainMixer
    lane = linked_lane(project, second_track(project)).id
    mixer = TrackGainMixer(Page(project), project, lane)
    mixer.timer.stop()
    free = [key for key, strip in mixer.strips.items() if not strip.locked]
    assert len(free) > 1
    for key in free:
        mixer.strips[key].fader.setValue(-9.)
    assert set(mixer.changed()) == set(free)
    mixer.buttons.button(mixer.buttons.StandardButton.Reset).click()
    assert mixer.changed() == {} and [mixer.strips[key].spin.value() for key in free] == [0.] * len(free)
    mixer.choose("已經刪掉的軌道")
    assert mixer.selected in free


def test_a_key_frame_is_not_moved_on_top_of_another(project):  # noqa: F811
    """把第一個關鍵幀的時間改成第二個的：會蓋掉第二個，所以要先提醒，不能直接存。"""
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QWidget
    from twobyteasr.timeline import pip_keyframes as keys
    track = project.video_tracks[1]
    clip = track.clips[0]
    first, last = clip.source_in_ms, clip.source_out_ms - 1
    clip.effects = {**clip.effects, keys.EFFECT_KEY: [keys._key(first, {}), keys._key(last, dict(opacity=.5))]}
    page, hints = QWidget(), []  # noqa: F811
    page.project, page.undo_stack = project, QUndoStack(page)
    page._selected_video_clip = lambda: (track, clip)
    page._show_studio_hint, page.timeline = hints.append, SimpleNamespace(playhead_ms=clip.timeline_in_ms)

    def save(at, **values):
        editor = keys._KeyEditor(page, (project, track, clip))
        editor.keys.setCurrentIndex(editor.keys.findData(first))
        editor.stamp.setValue(at)
        for name, value in values.items():
            editor.fields[name].setValue(value)
        editor._apply("save")
        return [(row["source_ms"], row["opacity"]) for row in clip.effects[keys.EFFECT_KEY]]
    assert save(last) == [(first, 1.), (last, .5)] and len(hints) == 1 and not page.undo_stack.count()
    assert save(first, opacity=.25) == [(first, .25), (last, .5)] and len(hints) == 1, "時間沒變就是修改這一個"


def test_editing_a_marker_with_an_old_colour_keeps_the_first_choice(app):  # noqa: F811
    """別的版本留下的顏色不在清單裡：視窗要顯示預設的金色，不是隨便一個別的顏色。"""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QComboBox, QWidget
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker
    from twobyteasr.timeline.timeline_markers import COLORS, add_or_edit, marker_command
    made = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000))
    made.validate()
    page = QWidget()  # noqa: F811
    page.project, page.timeline, page._sequence_changed, page.undo_stack = made, SimpleNamespace(playhead_ms=2000), None, QUndoStack()
    for kind, shown in ((COLORS["紫色"], "紫色"), ("#123456", "金色")):
        marker_command(made, TimelineMarker("m", 2000, "重點", kind)).redo()
        dialog = add_or_edit(page)
        assert dialog.findChild(QComboBox).currentText() == shown
        dialog.reject()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # 關掉的視窗要在它的上層消失前收好


# ---- 量過的東西 -----------------------------------------------------------------------------------------

def test_a_loudness_reading_expires_when_the_sound_file_was_replaced(tmp_path):
    from twobyteasr.playback.project_loudness import baseline_identity
    sound = tmp_path / "talk.wav"
    sound.write_bytes(b"first version")
    made = project_for(sound, [(0, 1000)])
    before = baseline_identity(made)
    assert baseline_identity(made) == before
    sound.write_bytes(b"another, longer version")
    assert baseline_identity(made) != before


def test_a_saved_mask_track_is_not_used_after_its_neighbour_moved(tmp_path):
    """遮罩從這一格往後追蹤，起點由前一個關鍵幀決定；前一個改過，舊的追蹤結果就不能再用。"""
    from twobyteasr.media.mask_track_cache import run_id
    from twobyteasr.timeline.object_masks import Key, Shape
    for name in ("film.mp4", "model.bin", "worker.py"):
        (tmp_path / name).write_bytes(b"x")

    def token(before, after):
        mask = SimpleNamespace(keys=[Key(at, Shape.box("rect", (.1, .1, right, .9)), False) for at, right in ((1000, before), (3000, after))])
        return run_id(SimpleNamespace(path=tmp_path / "film.mp4", max_side=1), 2000, mask, 1, 0, 9000, 40, tmp_path / "model.bin", tmp_path / "worker.py")
    assert token(.2, .4) == token(.2, .4)
    assert len({token(.2, .4), token(.3, .4), token(.2, .5)}) == 3


def test_the_picture_check_looks_at_the_frame_it_was_asked_about(app, tmp_path):  # noqa: F811
    from PySide6.QtGui import QImage
    from twobyteasr.playback.render_cache_verify import compare
    path = movie(tmp_path / "block.mkv", (20, 90, 200))

    def picture(number):
        data = np.zeros((36, 64, 4), np.uint8)
        data[:, :32], data[:, 32:] = [20, 90, 200, 255], [number * 8, 255 - number * 8, 90, 255]
        return QImage(data.tobytes(), 64, 36, 256, QImage.Format.Format_ARGB32).copy()
    assert compare(path, 12, picture(12))[0] == 0 < compare(path, 12, picture(0))[0]


def test_a_cut_uses_the_times_of_its_own_sentence_only():
    """逐字時間來自另一個模型時，只拿落在這一句裡的字；前後句的字不能混進來。"""
    from twobyteasr.subtitle_rules.subtitle_fidelity import aligned_boundary_time
    source = [SpeechSegment(1, 0.0, 2.0, "快跑大家", 1.0, [], speaker="S01")]
    lines = [SubtitleCue(1, 0.0, 1.0, "快跑"), SubtitleCue(2, 1.0, 2.0, "大家")]
    for line in lines:
        line.speaker = "S01"
    heard = [dict(start=at * .5, end=at * .5 + .4, text=char) for at, char in enumerate("快跑大家還有別句")]
    assert aligned_boundary_time(*lines, 2, source, heard) == pytest.approx(.95)


@pytest.mark.parametrize("text", ["今天天气很好我们一起出去玩吧大家说好不好", "这个地方的风景真是太漂亮了我们再走走吧"])
def test_a_pause_is_marked_wherever_a_mark_was_offered(text):
    """能放停頓的位置都列給模型挑了，挑最後一個也要真的放進去。"""
    from twobyteasr.subtitle_rules import pause_marks
    offered = pause_marks.candidate_marks(text)
    everywhere = range(pause_marks.MIN_SIDE, len(text) - pause_marks.MIN_SIDE + 1)
    assert offered
    for at in everywhere:
        assert pause_marks.apply_pauses(text, [at], everywhere) == (text[:at] + " " + text[at:], [at])


def test_the_second_opinion_reads_the_sentences_around_the_correction():
    from tests.test_correction_second_opinion_20261122 import SNAPSHOT, edit, judge, segment
    from twobyteasr.subtitle_rules import correction_verification as check
    text = "可以直接那个给他手里画好了"
    rows = [segment(1, "先说前面这一句"), segment(2, text, edit(text, "手里画", "首领化")), segment(3, "再说后面这一句")]
    provider, calls = judge({"首领化"})
    check.verify_rejected_edits(rows, SNAPSHOT, provider=provider)
    assert calls and all((item["before"], item["after"]) == (rows[0].text, rows[2].text) for call in calls for item in call)


# ---- 停止與中斷 -----------------------------------------------------------------------------------------

def test_stopping_after_the_review_does_not_pay_for_the_polish():
    from tests.test_polishing_a_translation_never_loses_a_line import Editor, film, refine
    stopped = []

    def answer(step, _body):
        if step == "reflect":
            stopped.append(step)
    provider = Editor(answer)
    try:
        refine(film(4), provider, workers=1, cancel_check=lambda: bool(stopped))
    except Exception as stop:                                       # noqa: BLE001 - 取消可以用例外或報告表示
        assert "取消" in str(stop) or "Cancel" in type(stop).__name__
    assert stopped and not provider.of("polish")


def test_finished_parts_are_shown_for_the_same_film_and_refused_for_another(task, tmp_path):  # noqa: F811
    """還沒做完的任務先看已完成的部分：影片沒換就要看得到，換掉了就要說明。"""
    from twobyteasr.recognition import partial_result
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    running, folder = task
    sound = tmp_path / "source.wav"
    running.event("task_cache_prepared", {"cache_dir": str(folder.parent), "identity": {"sha256": media_identity_for_task(str(sound))["sha256"]}})
    shard(folder, running, 0, "第一段")
    assert shown(results_of(running)) == [(0, 2000, "第一段")]
    sound.write_bytes(sound.read_bytes()[:-4000] + b"\1" * 4000)
    with pytest.raises(ValueError, match="改变"):
        partial_result.build("partial1")


# ---- 播放 ----------------------------------------------------------------------------------------------

def test_a_corrected_sound_offset_is_not_ignored_by_the_quick_player(tmp_path):
    """使用者校正過聲音的偏移：整支檔案直接播的捷徑沒有這個校正，不能用。"""
    from twobyteasr.playback import project_edl
    from twobyteasr.playback.playback_plan import playback_plan
    made = project_for(tmp_path / "talk.mp4", [(0, 500), (1500, 2000)])
    assert project_edl.describe(made, playback_plan(made))
    made.studio_state["av_sync_overrides"] = {made.media_pool[0].asset_id: 120}
    assert project_edl.describe(made, playback_plan(made)) is None


def test_a_picture_without_a_length_still_counts_for_one_frame(tmp_path):
    from twobyteasr.playback.render_cache_handoff import aligned
    path = str(tmp_path / "block.mkv")
    runtime = SimpleNamespace(_seek_token=1, _epoch=2, generation=3)
    frame = SimpleNamespace(epoch=2, generation=3, path=path, pts_ms=400.0, frame_end_ms=400.0)
    fits = [aligned(frame, runtime, dict(source_path=path, source_ms=at), 1, 25) for at in (399, 400, 439, 440)]
    assert fits == [False, True, True, False]


@needs_ffmpeg
def test_a_finished_export_is_recognised_at_the_place_it_was_moved_to(tmp_path, monkeypatch):
    """匯出先寫在暫存位置，完成才搬到使用者選的地方；之後要在新位置認得它，才能快速再匯出。"""
    from twobyteasr.exports import smart_gop
    from twobyteasr.exports.studio_render import RenderSettings
    monkeypatch.setattr(smart_gop, "_receipts", smart_gop.OrderedDict())
    staged, final = tmp_path / ".working.mp4", tmp_path / "成品.mp4"
    subprocess.run([str(FFMPEG), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(staged)], check=True, timeout=60)
    settings = RenderSettings(encoder="libx264", width=160, height=90, fps=30, audio_codec="none", gop=15)
    smart_gop.remember_output(staged, FFMPEG, SimpleNamespace(export_context={"seal_smart_gop": True}, settings=settings, output_path=str(final)), None)
    staged.rename(final)
    assert [receipt.output for receipt in smart_gop._receipts.values()] == [final.resolve()]
