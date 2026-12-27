"""已付費的辨識、已存下的譯文與片段：確定沒有送達才重送，確定完整才算完成，複製時一樣都不少。"""
import json
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

import subtitle_core as core
from tests.test_paid_recognition_is_never_paid_twice import ENDPOINT, RATE, SOUND
from tests.test_ripple_keeps_every_moment import timeline
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, task  # noqa: F401 - 同一個未完成的任務
from twobyteasr.exports.audio_delivery import validate_audio_settings
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.media.shot_cache import source_stamp
from twobyteasr.projects.studio_project import load_project
from twobyteasr.providers import cloud_asr_jobs, network_policy
from twobyteasr.providers.qwen31_asr import ASRProtocolError
from twobyteasr.recognition import partial_result
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.task_journal import TaskJournal
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.subtitle_rules.recognition_translation import metadata_complete
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 雲端辨識：從網路回應判斷有沒有送達

class Answer:
    """服務商的一次回應。"""

    def __init__(self, status, body):
        self.status_code, self.body = status, json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.headers = {"Content-Type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, size):
        yield from (self.body[at:at + size] for at in range(0, len(self.body), size))


def server(monkeypatch, answer):
    asked = []

    def post(url, **options):
        asked.append(options["json"]["model"])
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(network_policy, "post", post)
    return asked


@pytest.mark.parametrize("answer, sent_again", [
    (Answer(400, {"message": "格式不對"}), True),
    (Answer(401, {}), True),
    (Answer(429, {"message": "太多次了"}), True),
    (Answer(503, {"request_accepted": False}), True),
    (Answer(503, {"message": "忙碌"}), False),
    (Answer(500, {}), False),
    (ConnectionResetError("送出後斷線"), False),
], ids=["wrong format", "wrong key", "too often", "busy, not accepted", "busy, unknown", "broke down", "connection lost"])
def test_a_part_is_sent_again_only_when_it_certainly_was_not_accepted(tmp_path, monkeypatch, answer, sent_again):
    sound = SOUND[:20 * RATE]
    first = server(monkeypatch, answer)
    with pytest.raises(ASRProtocolError) as problem:
        cloud_asr_jobs.transcribe_chunks(sound, ENDPOINT, tmp_path)
    assert first and (problem.value.category == "submission_uncertain") is not sent_again
    second = server(monkeypatch, answer)
    with pytest.raises(ASRProtocolError):
        cloud_asr_jobs.transcribe_chunks(sound, ENDPOINT, tmp_path)
    assert bool(second) is sent_again, "不確定對方收到沒有時再送一次，會收兩次錢；確定沒收到卻不送，使用者就卡住了"


# ---------------------------------------------------------------- 存下的結果夠不夠完整

@pytest.mark.parametrize("place", [0, 1, 2])
@pytest.mark.parametrize("status", ["failed", "untranslated", "needs_update", "cancelled"])
def test_one_unfinished_line_anywhere_means_the_translation_is_not_finished(place, status):
    records = {f"c{at}": {"text": "好", "status": "done"} for at in range(3)}
    assert metadata_complete({"translation_records": {"records": records}})
    records[f"c{place}"]["status"] = status
    assert not metadata_complete({"translation_records": {"records": records}})


def test_an_unfinished_result_keeps_the_measured_words_of_each_line(task):  # noqa: F811
    from twobyteasr.recognition.streaming_recognition import _digest
    running, folder = task
    for index, text in enumerate(("第一段", "第二段", "第三段")):
        path = shard(folder, running, index, text)
        row = json.loads(path.read_text("utf-8"))
        begin = index * 10_000 + 100
        row["data"]["cues"][0]["forced_alignment"] = {"text": text, "segments": [
            {"char_start": at, "char_end": at + 1, "start_ms": begin + at * 300, "end_ms": begin + at * 300 + 250} for at in range(3)]}
        row["checksum"] = _digest(row["data"])
        path.write_text(json.dumps(row, ensure_ascii=False), "utf-8")
    result, = results_of(running).results
    project = load_project(result.project_path)
    assert result.project_id == project.project_id and project.project_id
    measured = [[(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]] for cue in project.cues]
    assert measured == [[(char, index * 10_000 + 100 + at * 300, index * 10_000 + 350 + at * 300) for at, char in enumerate(text)]
                        for index, text in enumerate(("第一段", "第二段", "第三段"))]


def test_two_materials_are_not_mixed_into_one_unfinished_result(tmp_path):
    paths = []
    for name in ("一", "二"):
        path = tmp_path / f"{name}.wav"
        path.write_bytes(b"sound")
        paths.append(str(path))
    running = TaskJournal("partial2").create(paths, RunOptions(job_id="partial2")).acquire()
    try:
        running.close()
        with pytest.raises(ValueError, match="各素材"):
            partial_result.build("partial2")
    finally:
        running.path.unlink(missing_ok=True)


# ---------------------------------------------------------------- 複製

@pytest.mark.parametrize("old_format", [False, True], ids=["records", "a project from an old version"])
def test_a_duplicated_group_brings_its_translation(tmp_path, old_format):
    p = timeline(random.Random(11), tmp_path)
    if old_format:
        p.generation_metadata["translations"] = {"cue-0": "譯文零"}
    else:
        subtitle_translation.set_manual(p, "cue-0", "譯文零")
    clip = p.video_tracks[1].clips[0]
    known = {cue.id for cue in p.cues}
    copy_selection_command(p, ClipSelection({clip.id}, set(), {"cue-0"}), 30_000).redo()
    fresh, = [cue for cue in p.cues if cue.id not in known]
    assert fresh.text == "字幕0"
    assert subtitle_translation.records_of(p)[fresh.id]["text"] == subtitle_translation.records_of(p)["cue-0"]["text"] == "譯文零"


# ---------------------------------------------------------------- 檔案與設定

@pytest.mark.parametrize("place", [0, 90_000, -1], ids=["start", "middle", "end"])
def test_a_replaced_video_is_noticed_even_with_the_same_size_and_date(tmp_path, monkeypatch, place):
    """換過內容但大小與日期都一樣：不可以沿用上一支影片找到的鏡頭。"""
    from twobyteasr.system import preparation_cache
    monkeypatch.setattr(preparation_cache, "change_time", lambda stream: 1)      # 改動時間也被一起還原的情況
    path = tmp_path / "影片.mp4"
    content = bytearray(random.Random(5).randbytes(200_000))
    path.write_bytes(content)
    dates = path.stat()
    first = source_stamp(path)
    assert source_stamp(path) == first
    content[place] ^= 255
    with path.open("r+b") as stream:
        stream.write(content)
    os.utime(path, ns=(dates.st_atime_ns, dates.st_mtime_ns))
    assert source_stamp(path) != first


@pytest.mark.parametrize("container, changes, message", [
    ("mp3", dict(audio_sample_rate=96000), "48000"), ("ogg", dict(audio_sample_rate=88200), "48000"), ("opus", dict(audio_sample_rate=44100), "48000"),
    ("flac", dict(audio_bit_depth=32), "FLAC"), ("mp3", dict(audio_bitrate_kbps=100), "码率"), ("wav", dict(audio_channels=6), "声道"),
    ("wav", dict(audio_bit_depth=8), "位深"), ("wav", dict(audio_sample_rate=12345), "采样率"), ("mp3", dict(audio_sample_rate=48000), None),
    ("opus", dict(audio_sample_rate=48000), None), ("flac", dict(audio_bit_depth=24, audio_sample_rate=96000), None), ("wav", dict(audio_bit_depth=32), None)])
def test_a_sound_setting_no_player_can_use_is_refused_before_exporting(container, changes, message):
    settings = RenderSettings(output_kind="audio", container=container, **changes)
    if message is None:
        validate_audio_settings(settings)
    else:
        with pytest.raises(ValueError, match=message):
            validate_audio_settings(settings)
