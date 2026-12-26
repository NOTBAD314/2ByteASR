"""做到一半的成果、快取、批量修改、數字寫法、刪除與復原：該留的一個不少，該拒絕的一定拒絕，沒動到的保持原樣。"""
import copy
import os
from fractions import Fraction
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_manual_translation_track import page as translation_page  # noqa: F401  (fixture)
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, shown, task  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    running = QApplication.instance() or QApplication([])
    yield running
    running.clipboard().clear()             # 剪貼簿的內容不能留到程式結束


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setattr("twobyteasr.projects.studio_project.studio_data_root", lambda: tmp_path / "data")
    return tmp_path / "data"


# ---- 做到一半的任務 --------------------------------------------------------------------------------------

def delivered(running, *texts):
    segments = [core.SpeechSegment(segment_id=n, start=n * 2., end=n * 2. + 1.5, text=text, confidence=.9, words=[], speaker="S00") for n, text in enumerate(texts, 1)]
    cues = [core.SubtitleCue(cue_id=n, start=n * 2., end=n * 2. + 1.5, text=text, speaker="S00") for n, text in enumerate(texts, 1)]
    return running.publish("delivery:0", dict(arguments=dict(cues=core.serialize_cues(cues), segments=core.serialize_segments(segments)), translation={}), {})


def test_a_finished_draft_is_shown_instead_of_its_separate_parts(task):  # noqa: F811
    """整份稿子已經存好時，看到的就是那一份，不是之前的零散分片。"""
    running, folder = task
    shard(folder, running, 0, "舊分片")
    delivered(running, "整份第一句", "整份第二句")
    assert [text for _a, _b, text in shown(results_of(running))] == ["整份第一句", "整份第二句"]


def test_a_draft_changed_on_disk_is_not_shown(task):  # noqa: F811
    running, folder = task
    shard(folder, running, 0, "可靠的分片")
    path = delivered(running, "整份第一句", "整份第二句")
    path.write_text(path.read_text("utf-8").replace("整份第二句", "被改過的字"), "utf-8")
    assert [text for _a, _b, text in shown(results_of(running))] == ["可靠的分片"]


# ---- 快取 ------------------------------------------------------------------------------------------------

def test_old_graphics_programs_make_room_and_other_files_stay(data_root, tmp_path, monkeypatch):
    from twobyteasr.exports import gpu_shader_cache as cache
    monkeypatch.setattr(cache, "LIMIT", 250)
    ffmpeg, job = tmp_path / "ffmpeg", tmp_path / "job"
    ffmpeg.write_bytes(b"x")
    (job / "a.spv").mkdir(parents=True)
    names = [f"program-{n:016x}" for n in range(4)]
    (job / "a.spv" / names[0]).write_bytes(b"0" * 100)
    cache.retain_programs(ffmpeg, job)
    folder, = {path.parent for path in data_root.rglob(names[0])}
    note = folder / "program-notes.txt"
    note.write_bytes(b"n" * 900)
    for n, name in enumerate(names[1:], 1):
        (folder / name).write_bytes(bytes([n]) * 100)
    for n, name in enumerate(names):
        os.utime(folder / name, (1000 + n, 1000 + n))
    os.utime(note, (5000, 5000))
    os.utime(job / "a.spv" / names[0], (1000, 1000))
    cache.retain_programs(ffmpeg, job)
    assert {path.name for path in folder.iterdir()} == {names[2], names[3], note.name}
    prefix = cache.private_prefix(ffmpeg, tmp_path / "next.hook")
    assert {path.name for path in prefix.parent.iterdir()} == {names[2], names[3]}


@pytest.mark.parametrize("broken", [dict(pts=()), dict(fps=Fraction(0)), dict(time_base=Fraction(-1, 90000))])
def test_a_time_index_that_cannot_be_used_is_measured_again(data_root, tmp_path, broken):
    """影片時間索引的檔案完整但內容不能用（沒有任何畫格、影格率是零）：當作沒有快取，不能拿來匯出。"""
    import json
    import zlib
    from hashlib import sha256
    from twobyteasr.exports import export_index_cache
    from twobyteasr.exports.export_media import MediaIndex
    key = (str(tmp_path / "ffmpeg"), str(tmp_path / "a.mp4"), 1234, 5678)
    value = MediaIndex(key[1], Fraction(1, 3), Fraction(1, 90000), tuple(range(0, 700 * 3003, 3003)), Fraction(30000, 1001), "{}", 1.5, (4, 5), 1, True)
    export_index_cache.save(key, value)
    assert export_index_cache.restore(key) == value
    path = export_index_cache.location(key)
    row = json.loads(zlib.decompress(path.read_bytes()[32:]))
    row.update({name: list(new) if isinstance(new, tuple) else str(new) for name, new in broken.items()})
    body = zlib.compress(json.dumps(row).encode())
    path.write_bytes(sha256(body).digest() + body)
    assert export_index_cache.restore(key) is None


# ---- 批量修改 --------------------------------------------------------------------------------------------

def test_a_lock_set_while_a_large_change_is_prepared_still_holds(tmp_path):
    """批量移動字幕是在背景準備的：準備期間把那條軌道鎖上，結果就不能再寫進去。"""
    from tests.test_bulk_transform_preparation import wait_for_result
    from tests.test_motion_workflow_ui import close, make_page
    from twobyteasr.caption_style.bulk_transform_preparation import queue_command
    _app, page = make_page(tmp_path)
    try:
        said, results, later = [], [], []
        page._show_studio_hint = said.append
        assert queue_command(page, ["a", "b"], "linked", dict(rotation=8.), reference_id="a", completed=results.append, discarded=lambda: results.append("dropped"))
        page.timeline.locked_speakers = {cue.speaker_id for cue in page.project.cues}
        assert wait_for_result(results) == "dropped" and said
        page.timeline.locked_speakers = set()
        assert queue_command(page, ["a", "b"], "linked", dict(rotation=8.), reference_id="a", completed=later.append)
        assert wait_for_result(later) is not None
    finally:
        close(page)


def test_changing_a_colour_keeps_each_captions_own_starting_place():
    """兩條字幕只差在自動排出來的位置：一起改顏色後，各自的位置不能變成同一個。"""
    from twobyteasr.caption_style.style_field_patch import style_fields_command
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue(key, n * 1000, n * 1000 + 900, "同一句") for n, key in enumerate("abc")])
    for row, y in zip(made.cues, (300., 700., 950.)):
        row.transform = dict(initial_layout=dict(version=1, position_x=960., position_y=y))
    made.validate()

    def looks():
        styles = [vars(resolve_cue_visual(made, row).style) for row in made.cues]
        return [{name: value for name, value in style.items() if name not in ("id", "name")} for style in styles]
    before = looks()
    assert len({style["position_y"] for style in before}) == 3
    command = style_fields_command(made, ["a", "b", "c"], dict(primary_color="#FF8800"))
    command.redo()
    after = looks()
    assert {style.pop("primary_color") for style in after} == {"#FF8800"}
    for style in before:
        style.pop("primary_color")
    assert [style["position_y"] for style in after] == [style["position_y"] for style in before]


# ---- 文字 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("source, answer, kept", [
    ("大概占五%左右", "大概占5%左右", "大概占5%左右"), ("版本五出来了", "版本5出来了", "版本5出来了"), ("编号三的门", "编号3的门", "编号3的门"),
    ("百分之五的人", "百分之5的人", "百分之5的人"), ("还有五个人", "还有5个人", "还有五个人"), ("我要三", "我要3", "我要三")])
def test_only_small_spoken_numbers_go_back_to_words(source, answer, kept):
    """AI 把口語的「五個人」改成「5個人」要改回來；百分比、版本號、編號維持數字。"""
    from twobyteasr.subtitle_rules.number_fidelity import restore_source_number_style
    assert restore_source_number_style(source, answer)[0] == kept


@pytest.mark.parametrize("start, end, offered", [(0, 2, True), (2, 4, True), (4, 6, True), (5, 7, False), (-6, -4, False), (1, 3, False)])
def test_a_doubtful_word_is_checked_wherever_it_stands(start, end, offered):
    """句首、句中、句尾被退回的用詞都值得再問一次；位置對不上原文的不問。"""
    from twobyteasr.subtitle_rules.correction_verification import VERIFIABLE_RULES, candidates
    text = "甲乙甲乙甲乙"
    edit = {"from": "甲乙", "to": "丙丁", "start": start, "end": end, "rule_id": sorted(VERIFIABLE_RULES)[0]}
    row = SimpleNamespace(text=text, caption_arbitration=dict(terminology_polish=dict(rejected_edits=[edit])))
    assert candidates([SimpleNamespace(text=""), row]) == ([(1, edit, start, end)] if offered else [])


def test_the_same_translation_sent_twice_is_only_noted():
    from twobyteasr.subtitle_rules import subtitle_translation as st
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("1", 0, 900, "第一句話在這裡"), StudioCue("2", 1000, 1900, "第二句話在那裡")])
    batch = st.plan_batches(made, None)[0]
    good = [dict(id="1", translation="The first line is here"), dict(id="2", translation="The second line is there")]
    accepted, problems = st.validate_response(batch, dict(items=[good[0], good[0], good[1]]), "en")
    assert accepted == {"1": "The first line is here", "2": "The second line is there"} and problems == {st.BATCH_PROBLEM_KEY: "duplicate_id"}
    accepted, problems = st.validate_response(batch, dict(items=[good[0], dict(id="1", translation="Something else entirely"), good[1]]), "en")
    assert set(accepted) == {"2"} and problems["1"] == "duplicate_id"


def test_cutting_a_translation_copies_it_and_takes_only_that_one(translation_page):  # noqa: F811
    """在譯文軌上按 Ctrl+X：譯文進剪貼簿，只清掉那一條的譯文，原文還在，可以復原。"""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_translation_edit import handle_key
    page = translation_page
    for key, text in (("171", "這一條的譯文"), ("after", "下一條的譯文")):
        assert page.cue_controller.set_translation(key, text)
    page.timeline.select_translation("171")
    page.timeline.active_subtitle_layer = "translation"
    texts = lambda: {key: page.project.generation_metadata["translations"].get(key) for key in ("171", "after")}
    before, words = texts(), [cue.text for cue in page.project.cues]
    QApplication.clipboard().clear()
    assert handle_key(page, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier))
    assert "這一條的譯文" in QApplication.clipboard().text()
    assert not texts()["171"] and texts()["after"] == before["after"] and [cue.text for cue in page.project.cues] == words
    page.undo_stack.undo()
    assert texts() == before


@pytest.mark.parametrize("count", [12, 13])
def test_a_cut_report_says_when_the_list_goes_on(count):
    from twobyteasr.timeline.cut_compile import Report
    line = Report(shots=1, clips=1, missing=[("s1", f"素材{n:02}") for n in range(count)]).summary().splitlines()[1]
    assert f"{count} 项" in line and line.count("素材") - line.count("待替换素材") == 12 and line.endswith("…") == (count > 12)


# ---- 剪輯與聲音 ------------------------------------------------------------------------------------------

def test_cutting_out_several_captions_takes_all_their_translations_and_undo_returns_them():
    """舊工程（譯文只是一張對照表）：波紋刪掉一段後，不見的字幕不能留下譯文；復原後每一條都要回來。"""
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    made = SubtitleProject(StudioMedia("a.mp4", duration_ms=20_000), cues=[StudioCue(str(n), n * 2000, n * 2000 + 1500, f"第{n}句") for n in range(8)])
    made.generation_metadata["translations"] = {str(n): f"line {n}" for n in range(8)}
    made.validate()
    for asset in made.media_pool:
        asset.offline = False
    before = dict(made.generation_metadata["translations"])
    command = ripple_ranges_command(made, [(4000, 10_000)], label="刪掉一段")
    command.redo()
    assert [row.id for row in made.cues] == ["0", "1", "5", "6", "7"]
    assert made.generation_metadata["translations"] == {key: before[key] for key in ("0", "1", "5", "6", "7")}
    command.undo()
    assert made.generation_metadata["translations"] == before and len(made.cues) == 8


@pytest.mark.parametrize("changes, refused", [({}, True), (dict(muted=True), False), (dict(enabled=False), False)])
def test_a_missing_sound_only_matters_where_it_would_be_heard(tmp_path, monkeypatch, changes, refused):
    """測整體音量時：失聯的素材放在靜音或停用的軌道上，聽不到就不用擋；會聽到的才擋下來。"""
    from twobyteasr.exports import audio_delivery
    from twobyteasr.playback.project_loudness import freeze_baseline
    source = tmp_path / "song.wav"
    source.write_bytes(b"x")
    monkeypatch.setattr(audio_delivery, "mix_format", lambda *_a, **_k: (48_000, 2))
    made = SubtitleProject(StudioMedia("", duration_ms=5000))
    made.media_pool = [MediaAsset("song", str(source), duration_ms=5000, audio_metadata=dict(has_audio=True)), MediaAsset("lost", str(tmp_path / "gone.wav"), duration_ms=5000, audio_metadata=dict(has_audio=True))]
    made.audio_tracks = [AudioTrack("M", "M", [AudioClip("m", "song", 0, 5000, 0, 5000)]), AudioTrack("X", "X", [AudioClip("x", "lost", 0, 5000, 0, 5000)], **changes)]
    made.media_pool[0].offline, made.media_pool[1].offline = False, True
    if refused:
        with pytest.raises(ValueError, match="失联"):
            freeze_baseline(made, "ffmpeg")
    else:
        assert [row["source_path"] for row in freeze_baseline(made, "ffmpeg")[1]["layers"]] == [str(source)]


def test_reaching_the_target_exactly_is_not_called_limited():
    from twobyteasr.playback.project_loudness import match_gain
    exact, limited = match_gain(-20., -7.), match_gain(-20., -6.5)
    assert (exact["gain_db"], exact["peak_limited"]) == (6., False) and (limited["gain_db"], limited["peak_limited"]) == (5.5, True)


def test_a_generated_edit_takes_the_settings_of_the_clip_it_was_cut_from():
    """同一段錄影在時間軸上用了兩次、各有各的設定：生成的剪輯要沿用真正包含那一段的那個片段。"""
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, VideoSegment, sequence_of
    made = SubtitleProject(StudioMedia("talk.mp4", duration_ms=60_000))
    made.validate()
    made.studio_state["edit_sequence"] = None
    sequence = sequence_of(made)
    sequence.segments = [VideoSegment("short", "talk.mp4", 0, 12_000, 0, 12_000), VideoSegment("long", "talk.mp4", 4000, 40_000, 12_000, 48_000)]
    made._edit_sequence_runtime.reindex()
    command = generate_edit_command(made, [HighlightCandidate("h", "精彩", 10_000, 20_000)])
    command.redo()
    segment, = sequence_of(made).segments
    assert (segment.source_in_ms, segment.source_out_ms) == (10_000, 20_000)
    assert sequence_of(made).segment_lineage[segment.id][0] == "long"
