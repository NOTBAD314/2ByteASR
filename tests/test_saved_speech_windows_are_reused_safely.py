"""語音辨識逐段存檔後續跑：只有「真的量到時間」而且條件完全相同的段落可以沿用，其他一律重做。"""
import copy
import json

import pytest

from twobyteasr.recognition import firered_checkpoints as saved

JOB = {"audio_sha256": "a" * 64, "duration": 6.0, "segment_id": 7}
MODEL = {"name": "firered", "revision": "1"}


def row(**changes):
    value = dict(evidence_version=saved.VERSION, transcription_status="success", alignment_status="aligned",
                 timestamp_source="ctc_forced_alignment", timestamp_reliability="measured", text="你好",
                 segment_id=3, timestamp=[{"text": "你", "start": 0.0, "end": .4}, {"text": "好", "start": .4, "end": 6.0}])
    value.update(changes)
    return value


def test_a_measured_window_comes_back_for_the_same_audio_and_model(tmp_path):
    assert saved.save_row(tmp_path, JOB, MODEL, row())
    again = saved.read_row(tmp_path, dict(JOB, segment_id=12), MODEL)
    assert again == row(segment_id=12)


@pytest.mark.parametrize("job, model", [
    (dict(JOB, audio_sha256="b" * 64), MODEL), (dict(JOB, duration=5.0), MODEL), (JOB, dict(MODEL, revision="2"))],
    ids=["other audio", "other length", "other model"])
def test_nothing_is_reused_for_anything_else(tmp_path, job, model):
    saved.save_row(tmp_path, JOB, MODEL, row())
    assert saved.read_row(tmp_path, job, model) is None


def words(*times):
    return [{"text": "字", "start": start, "end": end} for start, end in times]


BAD = {
    "failed": row(transcription_status="failed"), "not aligned": row(alignment_status="failed"),
    "guessed times": row(timestamp_source="uniform"), "unreliable times": row(timestamp_reliability="estimated"),
    "older format": row(evidence_version="firered-window-v3"), "silence only": row(text="<sil> <blank>"), "no text": row(text=None),
    "no words": row(timestamp=[]), "words missing": row(timestamp=None), "backwards": row(timestamp=words((2.0, 1.0))),
    "empty span": row(timestamp=words((1.0, 1.0))), "before the start": row(timestamp=words((-.1, 1.0))),
    "past the end": row(timestamp=words((5.0, 6.2))), "one bad word among good": row(timestamp=words((0.0, 1.0), (1.0, 9.0))),
    "not a number": row(timestamp=words((0.0, float("nan")))), "blank word": row(timestamp=[{"text": " ", "start": 0, "end": 1}]),
    "word without end": row(timestamp=[{"text": "字", "start": 0}]),
}


@pytest.mark.parametrize("name", BAD)
def test_a_window_without_measured_times_is_neither_saved_nor_read(tmp_path, name):
    assert saved.save_row(tmp_path, JOB, MODEL, BAD[name]) is None
    assert not list(tmp_path.iterdir())
    path = tmp_path / saved.save_row(tmp_path, JOB, MODEL, row())
    data = json.loads(path.read_text("utf-8"))
    data["row"] = copy.deepcopy(BAD[name])
    data["sha256"] = saved.fingerprint(data["row"])
    path.write_text(json.dumps(data), "utf-8")
    assert saved.read_row(tmp_path, JOB, MODEL) is None


@pytest.mark.parametrize("damage", [
    lambda text: text.replace("你好", "再見"), lambda text: text[:-20], lambda text: "", lambda text: "{}",
    pytest.param(lambda text: "[]", marks=pytest.mark.xfail(
        strict=True, raises=AttributeError, reason="產品缺陷：內容是合法 JSON 但不是物件時，read_row 直接拋錯而不是重做這一段"))],
    ids=["text changed", "cut short", "empty", "no fields", "not a record"])
def test_a_damaged_file_is_not_used(tmp_path, damage):
    path = saved.save_row(tmp_path, JOB, MODEL, row())
    with open(path, encoding="utf-8") as handle:
        whole = handle.read()
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(damage(whole))
    assert saved.read_row(tmp_path, JOB, MODEL) is None
