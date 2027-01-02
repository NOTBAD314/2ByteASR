"""The real clip through the whole run, with answers that hold sentences nobody can place: they reach the project and the Studio.

Recognition (as a real worker process against a service on this computer), proofreading, captions, project file, completion
page, Studio, undo and opening again. The four captions stay exactly as they are."""
import copy
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import moss_firered_pipeline as pipeline
import moss_worker
import subtitle_core as core
from tests import test_a_short_clip_keeps_every_sentence as short
from tests.studio_layers import opened
from tests.test_a_short_clip_keeps_every_sentence import FFMPEG, FFPROBE, LENGTH, SPOKEN, clip, make, proofreader  # noqa: F401
from tests.test_the_window_of_sentences_without_a_caption import button, captions, choose, saved, shown, times
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.recognition import asr, held_sentences as held
from twobyteasr.recognition.current_review import current_review
from twobyteasr.studio import held_sentences_ui as ui
from twobyteasr.timeline.hand_typed import KEY as TYPED

pytestmark = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="needs the FFmpeg that comes with the app")
AFTER, NO_ROOM, TEXT_ONLY, THAI = "范围外的那一句话", "没有时间也没有空位", "后面还有一句没有时间的话", "สวัสดีครับ"
TEXTS = [text for text, *_ in SPOKEN]


def segment(start, end, text):
    return dict(start=start, end=end, text=text)


def answers(monkeypatch, change):
    """``change(reply, seconds)`` breaks every answer of the recognizer; returns the lengths it was sent."""
    asked, recognizer = [], short.recognizer

    def broken(_damage):
        hear = recognizer(lambda _segment, words: words)

        def answer(data):
            reply = hear(data)
            reply["words"] = []
            asked.append(round(reply["duration"], 2))
            return change(reply) or reply
        return answer
    monkeypatch.setattr(short, "recognizer", broken)
    return asked


def everything_wrong(reply):
    """One sentence after the audio, one without time or room, one in another script and one only in the full text."""
    rows = reply["segments"]
    if len(rows) < 4:
        return
    rows[1]["end"] = rows[2]["start"]
    rows[2:2] = [segment(None, None, NO_ROOM)]
    rows += [segment(9.82, 9.98, THAI), segment(13.0, 14.0, AFTER)]
    reply["text"] = "".join(row["text"] for row in rows) + TEXT_ONLY


def listed(project):
    return {row["text"]: (row["status"], row["reason"]) for row in held.view(project)}


ALL = {AFTER: ("open", held.OUTSIDE), NO_ROOM: ("open", held.NO_ROOM), THAI: ("open", held.UNSUPPORTED),
       TEXT_ONLY: ("open", held.ONLY_IN_FULL_TEXT)}


def test_from_the_answer_to_the_studio_and_back(make, monkeypatch, tmp_path):
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
    answers(monkeypatch, everything_wrong)
    _, _, path, report = make(None, proofreader())
    project = load_project(path)
    assert [cue.text for cue in project.cues] == TEXTS and listed(project) == ALL
    rows = {row["text"]: row for row in held.view(project)}
    assert rows[AFTER]["sent"] == [[13.0, 14.0]] and rows[NO_ROOM]["sent"] == [[None, None]] and "sent" not in rows[TEXT_ONLY]
    assert all(row["start_ms"] < row["end_ms"] <= 12000 and row["model"] == "synthetic-asr" for row in rows.values())
    waiting = [row for row in current_review(project, report)["items"] if row.get("target") == "held"]
    assert sorted(row["text"] for row in waiting) == sorted(ALL), "the finished page names each of them"
    said = [row.get("text") for rows in current_review(project, report).values() if isinstance(rows, list) for row in rows]
    assert [said.count(text) for text in ALL] == [1] * len(ALL), "and only once, though the run's report has them too"

    # A person corrects one caption by hand and shortens the one that ran on; nothing below may touch either.
    project.cues[2].text = "他昨天，自己唱了首歌！"
    project.cues[1].end_ms = 5200
    save_project(project, path)
    with opened(path, monkeypatch, seconds=60) as page:
        before = captions(page)
        dialog = ui.open_held_sentences(page)
        assert set(shown(dialog)) == set(ALL)
        choose(dialog, NO_ROOM)
        assert times(dialog) == ["", ""] and not button(dialog, "Place").isEnabled(), "no time is suggested"
        page.timeline.playhead_ms = 5300
        button(dialog, "StartMark").click()
        page.timeline.playhead_ms = 6300
        button(dialog, "EndMark").click()
        button(dialog, "Place").click()
        QApplication.processEvents()
        new, = [row for row in captions(page) if row not in before]
        assert new[3] == NO_ROOM and [row for row in captions(page) if row != new] == before
        page.undo_stack.undo()
        assert captions(page) == before and listed(page.project) == ALL
        page.undo_stack.redo()
        choose(dialog, TEXT_ONLY)
        button(dialog, "Dismiss").click()
        saved(page)
        kept, state = captions(page), listed(page.project)
    assert state == {**ALL, NO_ROOM: ("placed", held.NO_ROOM), TEXT_ONLY: ("dismissed", held.ONLY_IN_FULL_TEXT)}
    with opened(path, monkeypatch, seconds=60) as page:
        assert captions(page) == kept and listed(page.project) == state
        assert page.project.studio_state[TYPED][new[0]] == NO_ROOM
        assert set(shown(ui.open_held_sentences(page))) == {AFTER, THAI}
    waiting = [row["text"] for row in current_review(load_project(path), report)["items"] if row.get("target") == "held"]
    assert sorted(waiting) == sorted([AFTER, THAI])


def test_two_requests_each_lose_one_and_a_second_run_reads_them_from_its_caches(make, monkeypatch):
    """The words are the same; each belongs to its own request. The second run asks nobody and lists the same."""
    monkeypatch.setattr(asr, "QWEN_ASR_API_CHUNK_SECONDS", 6.0)
    monkeypatch.setattr(short.core, "QWEN_ASR_API_CHUNK_SECONDS", 6.0)

    def one_more(reply):
        if reply["segments"]:
            reply["segments"].append(segment(reply["duration"] + 2, reply["duration"] + 3, AFTER))
            reply["text"] += AFTER
    asked = answers(monkeypatch, one_more)
    _, _, path, _ = make(None, proofreader())
    first = load_project(path)
    rows = held.view(first)
    assert len(asked) >= 2 and [cue.text for cue in first.cues] == TEXTS
    assert [row["text"] for row in rows] == [AFTER] * 2 and len({row["id"] for row in rows}) == 2
    assert rows[0]["request"][1] <= rows[1]["request"][0] + 1 and rows[0]["end_ms"] <= rows[1]["end_ms"]
    count = len(asked)
    path.unlink()                                           # a project of another run is never written over
    _, _, path, _ = make(None, proofreader())
    again = load_project(path)
    assert len(asked) == count, "nothing was paid for twice"
    assert [row["id"] for row in held.view(again)] == [row["id"] for row in rows]
    assert [(cue.text, cue.start_ms, cue.end_ms) for cue in again.cues] == [(cue.text, cue.start_ms, cue.end_ms) for cue in first.cues]


@pytest.mark.parametrize("backend", ["moss", "sensevoice"])
def test_a_model_on_this_computer_names_what_it_could_not_place(backend, make, monkeypatch):
    """Everything but the model itself runs. MOSS answers for a stretch and keeps its own output; the smaller models hear
    piece by piece, and a finished piece is not heard again."""
    asked, run = [], short.run_media_queue
    heard = [dict(start=start, end=start + LENGTH[text], text=text, speaker="S01") for text, _tone, start in SPOKEN]

    def queue(paths, options, **kwargs):
        settings = json.loads(options.settings_snapshot_json)
        for models in (settings["models"], core.RUNTIME_SETTINGS["models"]):
            models["primary_asr_backend"] = backend
        monkeypatch.setattr(core, "PRIMARY_ASR_BACKEND", backend)
        return run(paths, replace(options, settings_snapshot_json=json.dumps(settings, ensure_ascii=False)), **kwargs)

    def moss(command, *_args, **_kwargs):
        """The model's process: the third sentence is only heard in the second hearing, of the stretch where a voice has no caption."""
        options = dict(zip(command, command[1:]))
        first_sample = int(options["--sample-offset"])
        audio = np.load(options["--audio"])[first_sample:first_sample + int(options["--sample-count"])]
        length = len(audio) / 16000
        asked.append(round(length, 1))
        first = length > 11
        rows = [*heard[:2], heard[3]] if first else [dict(heard[2], start=2.0, end=3.8)]
        extra = "[43.0][S01]第一次就在外面[44.5]" if first else "[57.0][S01]补听也在外面[58.0]"
        native = "".join(f"[{row['start']}][S01]{row['text']}[{row['end']}]" for row in rows) + extra
        Path(options["--output"]).write_text(json.dumps(dict(
            inference_mode=moss_worker.INFERENCE_MODE, cache_version=moss_worker.CACHE_VERSION,
            chunks=[dict(offset=0, duration=length, segments=rows, raw_text=native)],
            execution=dict(sample_count=len(audio), sample_rate=16000, complete=True, worker_count=1, generation_attempts=1,
                           application_chunk_count=1, task_audio_fingerprint=moss_worker.audio_fingerprint(audio, 16000)))), "utf8")
        return 0, []

    def small_model(_backend, _path, _regions, _audio, seconds):
        asked.append(round(seconds, 1))
        ledger = held.Ledger(provider=backend)
        rows = asr._api_transcription_rows(dict(text="", words=[], segments=heard + [segment(43.0, 44.5, "第一次就在外面")]),
                                           dict(start=0.0, end=seconds), ledger)
        held.deliver(ledger.rows())
        return rows
    monkeypatch.setattr(short, "run_media_queue", queue)
    monkeypatch.setattr(pipeline, "check_runtime", lambda *_args: None)
    monkeypatch.setattr(pipeline, "_run_audited_model_stage", lambda *_args, runner, **_kwargs: runner())
    monkeypatch.setattr(pipeline, "_run_streaming_worker", moss)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)))
    monkeypatch.setattr(pipeline, "detect_firered_vad", lambda *_args, **_kwargs: [
        dict(start=row["start"], end=row["end"], speech_verified=True, confidence=.99) for row in heard])
    monkeypatch.setattr(core, "transcribe_primary_reference", held.primary(small_model))
    seen = []
    for _ in range(2):
        _, _, path, _ = make(None, proofreader())
        project = load_project(path)
        path.unlink()                                       # a project of another run is never written over
        assert [cue.text for cue in project.cues] == TEXTS
        seen.append({row["text"]: (row["status"], row["reason"], row["sent"], row["request"]) for row in held.view(project)})
    assert seen[0] == seen[1], "the second run reads what the first one kept"
    assert asked == ([12.0, 5.8, 5.8] if backend == "moss" else [12.0])      # a second hearing has its store in the model's own process
    status, reason, sent, request = seen[0]["第一次就在外面"]
    assert (status, reason, sent) == ("open", held.OUTSIDE, [[43.0, 44.5]]) and request[0] == 0.0 and 11.9 < request[1] < 12.1
    if backend == "moss":
        status, reason, sent, request = seen[0]["补听也在外面"]
        assert (status, reason, sent) == ("open", held.OUTSIDE, [[57.0, 58.0]]) and 4 < request[0] < 6.4 < 8.2 < request[1] < 11
    assert len(seen[0]) == (2 if backend == "moss" else 1)


def test_a_long_recording_is_heard_while_it_is_still_being_read(make, monkeypatch):
    """Only recordings over 25 minutes take this way; here the short clip is sent along it."""
    from twobyteasr.providers import asr_api_process
    from twobyteasr.recognition import streaming_input
    asked = []

    def early(context, legacy, module, media, *rest):
        return streaming_input.LiveInput(context, legacy, module, media, *rest, streaming_input.probe_samples(media), use_graph=False)

    def service(_media, chunks, *, prepared_source=None, **_kwargs):
        asked.append((chunks, prepared_source is not None))
        ledger = held.Ledger(provider="mosi")
        rows = asr._api_transcription_rows(dict(text="", words=[], segments=[
            *(segment(start, start + LENGTH[text], text) for text, _tone, start in SPOKEN), segment(43.0, 44.5, "这句在外面")]),
            dict(start=0.0, end=12.0), ledger)
        held.deliver(ledger.rows())
        return rows
    monkeypatch.setattr(streaming_input, "create_live_input", early)
    monkeypatch.setattr(asr_api_process, "transcribe", service)
    for _ in range(2):
        _, _, path, _ = make(None, proofreader())
        project = load_project(path)
        path.unlink()
        assert [cue.text for cue in project.cues] == TEXTS
        row, = held.view(project)
        assert (row["text"], row["status"], row["reason"], row["sent"]) == ("这句在外面", "open", held.OUTSIDE, [[43.0, 44.5]])
    assert asked[0] == ([], True), "sent before the whole recording was read"


def test_a_recording_none_of_whose_sentences_has_a_place_says_what_came_back(make, monkeypatch):
    """There is no project to list them in, so the reason comes first and the task's report has every one of them."""
    def all_outside(reply):
        for row in reply["segments"]:
            row.update(start=row["start"] + 60, end=row["end"] + 60)
    answers(monkeypatch, all_outside)
    finished, run = [], short.run_media_queue
    monkeypatch.setattr(short, "run_media_queue", lambda *args, **kwargs: finished.append(run(*args, **kwargs)) or finished[-1])
    with pytest.raises(AssertionError):                        # ``make`` expects a finished project
        make(None, proofreader())
    result, = finished[0].results
    assert result.error.startswith("识别服务有返回文字，但没有一句能放进字幕（共 4 句）") and TEXTS[0] in result.error
    assert "没有替它们编造时间" in result.error and "拒绝" not in result.error
    report = json.loads(Path(result.report_json_path).read_text("utf8"))
    rows = held.noted(report["review_items"])
    assert sorted(row["text"] for row in rows) == sorted(TEXTS)
    assert all(row["reason"] == held.OUTSIDE and row["sent"][0][0] > 60 and row["start"] < row["end"] <= 12.1 for row in rows)
    words = Path(result.report_text_path).read_text("utf8")
    assert all(f"「{text}」。服务给的时间在送出的音频之外" in words for text in TEXTS)


@pytest.mark.parametrize("contradiction, waits", [("both at one time", True), ("one inside the other", True), ("in the other order", False)])
def test_two_sentences_whose_times_contradict_each_other_are_both_there(make, monkeypatch, contradiction, waits):
    """Both have a time, so both are captions at the time the service gave; two at once are on the list to listen to."""
    def contradict(reply):
        if len(reply["segments"]) < 4:
            return
        _, one, other, _ = rows = reply["segments"]
        first, second = (one["start"], one["end"]), (other["start"], other["end"])
        if contradiction == "in the other order":
            one.update(start=second[0], end=second[1])
            other.update(start=first[0], end=first[1])
        else:
            edge = .2 if contradiction == "one inside the other" else 0
            other.update(start=first[0] + edge, end=first[1] - edge)
        sent.update({row["text"]: row["start"] for row in rows})
    sent = {}
    answers(monkeypatch, contradict)
    _, _, path, report = make(None, proofreader())
    project = load_project(path)
    assert sorted(cue.text for cue in project.cues) == sorted(TEXTS) and not listed(project)
    assert all(abs(cue.start_ms / 1000 - sent[cue.text]) <= .1 for cue in project.cues)
    together = [row["text"] for row in current_review(project, report)["items"] if row.get("category") == "同说话人字幕重叠待试听"]
    assert together == ([TEXTS[2]] if waits else [])


OTHERS = {
    "ja": (("今日はとても暑いです", "そうですね", "駅前の店に行きました", "また明日会いましょう"), "彼は歌を歌いました"),
    "ko": (("오늘 날씨가 정말 좋네요", "맞아요", "역 앞 가게에 갔어요", "내일 또 만나요"), "그는 노래를 불렀어요"),
    "en": (("The weather is really nice today", "Thank you all", "I met him at the station", "See you next time"), "He was singing a song"),
    "es": (("Hoy hace muy buen tiempo", "Muchas gracias", "Fuimos a la tienda", "Nos vemos mañana"), "Él cantó una canción"),
    "ru": (("Сегодня очень хорошая погода", "Всем спасибо", "Мы ходили в магазин", "Увидимся в следующий раз"), "Он спел песню"),
}


@pytest.mark.parametrize("language", OTHERS)
def test_other_languages_through_the_same_run(make, monkeypatch, language):
    texts, lost = OTHERS[language]
    monkeypatch.setattr(short, "SPOKEN", tuple((text, tone, start) for text, (_, tone, start) in zip(texts, SPOKEN)))
    monkeypatch.setattr(short, "LENGTH", {text: short.LENGTH[old] for text, old in zip(texts, TEXTS)})
    options = short.RunOptions
    monkeypatch.setattr(short, "RunOptions", lambda **kwargs: options(**{**kwargs, "recognition_language": language}))

    def outside_and_text_only(reply):
        if len(reply["segments"]) == 4:
            reply["segments"].append(segment(13.0, 14.0, lost))
            reply["text"] = (" " if language != "ja" else "").join([*texts, lost, AFTER])
    answers(monkeypatch, outside_and_text_only)
    _, _, path, _ = make(None, lambda body: '{"results": []}')
    project = load_project(path)
    said = held.content("".join(cue.text for cue in project.cues))
    assert said == held.content("".join(texts)), "every sentence with a time is a caption and nothing else is"
    assert {text: reason for text, (_, reason) in listed(project).items()} == {lost: held.OUTSIDE, AFTER: held.ONLY_IN_FULL_TEXT}
