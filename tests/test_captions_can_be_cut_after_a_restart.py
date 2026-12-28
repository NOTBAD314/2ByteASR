"""全文辨識與校對做完、正要斷句時程式關閉：重開後用同一份稿子接著做，結果要和沒中斷一樣；素材、設定換過或檔案壞了就不能硬接。"""
import copy
import json
from types import SimpleNamespace

import pytest

import subtitle_core as core
from twobyteasr.recognition import grouping_checkpoint, pipeline_runtime
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.task_journal import TaskJournal

SETTINGS = {"switches": {"enable_ai_polish": False}, "models": {"group_model": "chosen"}, "performance": {"threads": 4}}
CACHE = {"identity": {"fingerprint": "file-1"}, "cache_dir": ""}
KNOWN = dict(
    task_language="ja", language_evidence={"ja": .9}, language_mode="automatic", language_decision={"code": "ja"}, review_items=[{"category": "漏字", "text": "要聽一下"}],
    polishing_summary={"success_cues": 3}, terminology_status={"checked": True}, speaker_recovery={"S01": "S02"}, transcript_acceptance={"accepted": 3},
    independent_asr_runs=[{"name": "moss"}])


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setitem(CACHE, "cache_dir", str(tmp_path / "cache"))
    (tmp_path / "cache").mkdir()
    running = TaskJournal("group1", tmp_path / "tasks").create([], RunOptions(job_id="group1")).acquire()
    yield running
    running.close()


def context(journal, **changes):
    values = dict(job_id="group1", media_index=1, resume=True, task_journal=journal, task_language="ja", media_identity={"fingerprint": "file-1"},
                  asr_settings_snapshot=copy.deepcopy(SETTINGS), media_path="")
    values.update(changes)
    made = RuntimeContext(**{key: value for key, value in values.items() if key in RuntimeContext.__dataclass_fields__})
    for key, value in values.items():
        setattr(made, key, value)
    return made


def draft():
    rows, at = [], 0.5
    for number, text in enumerate(["おはようございます。", "今日はとてもいい天気ですね。", "散歩に行きましょうか。", "はい、行きましょう。", "それでは準備をしてきます。"], 1):
        words = [core.WordUnit(text=letter, start=round(at + place * .12, 3), end=round(at + place * .12 + .11, 3), probability=.9) for place, letter in enumerate(text)]
        rows.append(core.SpeechSegment(segment_id=number, start=at, end=words[-1].end, text=text, confidence=.8, words=words, speaker="S01" if number % 2 else "S02"))
        at = round(words[-1].end + .7, 3)
    return rows


def save(journal, rows=None, **changes):
    options = dict(seconds=20.0, fps=30, stage=9, use_ai=False, cache_context=CACHE)
    options.update({key: changes.pop(key) for key in list(changes) if key in {*options, "delivery", "grouping_seed"}})
    rows = rows or draft()
    grouping_checkpoint.save(context(journal, **changes), core, rows, [], [{"start": .5, "end": 12.0}], **options)
    return rows


def finish(journal, monkeypatch, **changes):
    received = {}
    monkeypatch.setattr(pipeline_runtime, "complete_media_run", lambda **arguments: received.update(arguments))
    reopened = context(journal, **changes)
    with activate_runtime_context(reopened, legacy=core):
        payload = grouping_checkpoint.load(reopened, cache_context=CACHE)
        grouping_checkpoint.resume(payload, context=reopened, legacy=core, cache_context=CACHE, file_index=2, file_total=5)
    return received, reopened


def test_the_captions_are_the_same_as_without_the_interruption(journal, monkeypatch):
    rows = save(journal, **copy.deepcopy(KNOWN))
    received, reopened = finish(journal, monkeypatch, task_language="")
    with activate_runtime_context(context(journal), legacy=core):
        expected = pipeline_runtime.finalize_cues(core.group_subtitles(draft(), [], [{"start": .5, "end": 12.0}], cache_context=CACHE, use_ai=False), draft(), [], [{"start": .5, "end": 12.0}],
                                                  20.0, 30, core)
    look = lambda cues: [(cue.text, cue.start, cue.end, cue.speaker) for cue in cues]
    assert look(received["cues"]) == look(expected) and "".join(cue.text for cue in expected)
    assert [vars(row) for row in received["segments"]] == [vars(row) for row in rows]
    assert reopened.review_items[:1] == KNOWN["review_items"]                              # 之後的步驟可以再加，原本的不能少
    assert {name: getattr(reopened, name) for name in KNOWN if name != "review_items"} == {name: value for name, value in KNOWN.items() if name != "review_items"}
    assert (received["audio_seconds"], received["timeline_fps"], received["file_index"], received["file_total"]) == (20.0, 30, 2, 5)
    assert (received["stage_index"], received["stage_total"]) == (11, 11) and received["runtime_context"] is reopened
    assert received["txt_path"] == received["srt_path"] == "" and received["include_srt"] is False


def test_where_the_files_go_is_remembered(journal, monkeypatch, tmp_path):
    save(journal, delivery={"include_srt": True})
    monkeypatch.setattr(core, "output_paths_for_media", lambda path: (path + ".txt", path + ".srt"))
    received, _ = finish(journal, monkeypatch, media_path=str(tmp_path / "片.mp4"))
    assert received["include_srt"] is True and received["srt_path"].endswith("片.mp4.srt") and received["txt_path"].endswith("片.mp4.txt")


@pytest.mark.parametrize("changes", [
    dict(media_identity={"fingerprint": "file-2"}), dict(requested_language="en"), dict(chinese_script="zh-Hant"), dict(subtitle_output="bilingual"), dict(translation_script="en"),
    dict(asr_settings_snapshot={**SETTINGS, "models": {"group_model": "another"}}), dict(asr_settings_snapshot={**SETTINGS, "switches": {"enable_ai_polish": True}})],
    ids=["other file", "other language", "other script", "with translation", "other target", "other model", "AI review"])
def test_a_changed_task_says_so_instead_of_using_the_old_text(journal, changes):
    save(journal)
    assert grouping_checkpoint.load(context(journal), cache_context=CACHE)["segments"]
    with pytest.raises(ValueError, match="不相符"):
        grouping_checkpoint.load(context(journal, **changes), cache_context=CACHE)


def test_the_cache_folder_of_another_file_is_not_mixed_in(journal):
    save(journal)
    with pytest.raises(ValueError, match="不相符"):
        grouping_checkpoint.load(context(journal), cache_context={"identity": {"fingerprint": "file-2"}})
    assert grouping_checkpoint.load(context(journal)) is not None


def test_a_new_way_of_cutting_captions_still_uses_the_finished_text(journal, monkeypatch):
    save(journal)
    monkeypatch.setattr("twobyteasr.providers.asr_provider_snapshot.GROUP_CACHE_VERSION", "a newer version")
    monkeypatch.setattr("twobyteasr.providers.asr_provider_snapshot.GROUP_PROMPT_VERSION", "a newer version")
    assert grouping_checkpoint.load(context(journal), cache_context=CACHE) is not None       # 辨識不必重跑
    monkeypatch.setattr("twobyteasr.providers.asr_provider_snapshot.POLISH_PROMPT_VERSION", "a newer version")
    with pytest.raises(ValueError, match="不相符"):
        grouping_checkpoint.load(context(journal), cache_context=CACHE)


@pytest.mark.parametrize("harm", ["cut short", "one letter changed", "gone"])
def test_a_damaged_draft_is_reported(journal, harm):
    save(journal)
    from pathlib import Path
    path = Path(journal.record["task"]["artifacts"]["pre-grouping:1"]["path"])
    text = path.read_text("utf-8")
    if harm == "gone":
        path.unlink()
    else:
        path.write_text(text[:len(text) // 2] if harm == "cut short" else text.replace("散歩", "散步") if "散歩" in text else text.replace(json.dumps("散歩")[1:-1], json.dumps("散步")[1:-1]), "utf-8")
        assert path.read_text("utf-8") != text
    with pytest.raises(ValueError, match="不相符"):
        grouping_checkpoint.load(context(journal), cache_context=CACHE)


def test_nothing_saved_means_nothing_to_continue(journal):
    assert grouping_checkpoint.load(context(journal)) is None
    save(journal)
    assert grouping_checkpoint.load(context(journal, media_index=2)) is None                  # 同一個任務的另一個檔案
    assert grouping_checkpoint.load(context(journal, resume=False)) is None
    assert grouping_checkpoint.load(context(journal, task_journal=None)) is None


@pytest.mark.parametrize("changes", [dict(task_journal=None), dict(shard_id="part-1"), dict(recognition_snapshot={"id": "old"})], ids=["no record", "only a part", "old result"])
def test_only_a_whole_new_recognition_leaves_a_draft(journal, changes):
    save(journal, **changes)
    assert "pre-grouping:1" not in journal.record["task"]["artifacts"]


def test_an_older_draft_without_the_new_evidence_starts_over_quietly(journal, monkeypatch):
    firered = {**SETTINGS, "models": {"group_model": "chosen", "firered_asr_backend": "local"}}
    current = grouping_checkpoint._source_dependency(context(journal, asr_settings_snapshot=firered))
    assert current["rules"].pop("firered_evidence")
    with monkeypatch.context() as old:
        old.setattr(grouping_checkpoint, "_source_dependency", lambda _context: copy.deepcopy(current))
        save(journal, asr_settings_snapshot=firered)
    assert grouping_checkpoint.load(context(journal, asr_settings_snapshot=firered), cache_context=CACHE) is None       # 原本的辨識結果還能用
    with pytest.raises(ValueError, match="不相符"):
        grouping_checkpoint.load(context(journal, asr_settings_snapshot=firered, requested_language="en"), cache_context=CACHE)


def test_removed_repeats_are_kept_aside_for_the_next_step(journal, monkeypatch):
    rows = draft()
    repeat = copy.deepcopy(rows[1])
    repeat.segment_id = 99
    save(journal, rows, grouping_seed=[*rows, repeat])
    seen = {}
    grouped = core.group_subtitles
    monkeypatch.setattr(core, "group_subtitles", lambda *a, **k: (seen.update(k), grouped(*a, **{key: value for key, value in k.items()}))[1])
    received, _ = finish(journal, monkeypatch)
    assert [row.segment_id for row in seen["packing_segments"]] == [1, 2, 3, 4, 5, 99]
    assert [row.segment_id for row in received["segments"]] == [1, 2, 3, 4, 5]


def test_a_part_that_was_cut_is_reused_only_for_the_same_input(monkeypatch):
    one = SimpleNamespace(media_identity={"fingerprint": "file-1"}, media_index=1, shard_id="")
    other = SimpleNamespace(media_identity={"fingerprint": "file-2"}, media_index=1, shard_id="")
    service = lambda name: SimpleNamespace(fingerprint=name)
    make = grouping_checkpoint.range_dependency
    base = make(one, {"rows": [1, 2]}, service("a"))
    assert base == make(one, {"rows": [1, 2]}, service("a"))
    different = [make(other, {"rows": [1, 2]}, service("a")), make(one, {"rows": [1, 3]}, service("a")), make(one, {"rows": [1, 2]}, service("b")), make(one, {"rows": [1, 2]}, None)]
    monkeypatch.setattr("twobyteasr.providers.asr_provider_snapshot.GROUP_CACHE_VERSION", "a newer version")
    different.append(make(one, {"rows": [1, 2]}, service("a")))
    texts = {json.dumps(item, sort_keys=True) for item in [base, *different]}
    assert len(texts) == 6
    keys = {grouping_checkpoint.range_key(SimpleNamespace(media_index=media, shard_id=shard), index) for media in (1, 2) for shard in ("", "a") for index in range(3)}
    assert len(keys) == 12
