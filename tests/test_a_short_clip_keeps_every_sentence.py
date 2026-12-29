"""A real twelve-second clip through the whole run: recognition, proofreading, captions, project file, retry, reopening.

Everything is the product's own code except the two paid services, which run on
this computer. The recognizer "hears" four tones and answers with the sentence
that belongs to each; one of its values is broken. Up to 1.3.3 the sentence with
the broken value was missing from the finished project and nothing said so.
"""
import copy
import io
import json
import re
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import moss_firered_pipeline  # noqa: F401
import subtitle_core as core
from tests import proofreading_service
from tests.proofreading_service import edit, reply
from tests.test_what_a_person_typed_stays_when_a_result_is_adopted import content, retry_and_adopt
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage
from twobyteasr.media.media_service import MediaService
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.providers import llm_config
from twobyteasr.recognition.current_review import current_review
from twobyteasr.recognition.processing_recovery import failure_summary
from twobyteasr.recognition.service import RunOptions, run_media_queue

FFMPEG, FFPROBE = Path(MediaService().ffmpeg_path), Path(MediaService().ffprobe_path)
pytestmark = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="needs the FFmpeg that comes with the app")
RATE = 16000
SPOKEN = (("今天天气真的很高", 400, 0.6), ("他说的那个人是谁", 650, 3.4), ("他昨天自己唱了首歌", 950, 6.4), ("我们再见", 1300, 9.0))
LENGTH = {text: 0.8 if text == "我们再见" else 1.8 for text, *_ in SPOKEN}
NAN = float("nan")


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("clip") / "短片.mp4"
    sound = np.zeros(12 * RATE)
    for text, tone, start in SPOKEN:
        time = np.arange(int(LENGTH[text] * RATE)) / RATE
        first = int(start * RATE)
        sound[first:first + len(time)] = .35 * np.sin(2 * np.pi * tone * time) * (.65 + .35 * np.sin(8 * np.pi * time))
    with wave.open(str(path.with_suffix(".wav")), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((sound * 32767).astype("<i2").tobytes())
    subprocess.run([str(FFMPEG), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x90:r=25:d=12", "-i", str(path.with_suffix(".wav")),
                    "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


def recognizer(damage):
    """Finds the tones in the recording it was sent and answers with their sentences and times."""
    def hear(data):
        with wave.open(io.BytesIO(data)) as file:
            rate = file.getframerate()
            sound = np.frombuffer(file.readframes(file.getnframes()), "<i2") / 32768
        size, heard = rate // 20, {}
        for index in range(len(sound) // size):
            part = sound[index * size:(index + 1) * size]
            if np.sqrt((part ** 2).mean()) > .05:
                tone = np.fft.rfftfreq(size, 1 / rate)[np.abs(np.fft.rfft(part)).argmax()]
                heard.setdefault(min(SPOKEN, key=lambda row: abs(row[1] - tone))[0], []).append(index)
        segments, words = [], []
        for text, places in heard.items():
            if len(places) < 4:
                continue
            start, step = places[0] * .05, LENGTH[text] / len(text)
            segment = dict(id=len(segments), start=round(start, 3), end=round(places[-1] * .05 + .05, 3), text=text)
            own = [dict(word=char, start=round(start + index * step, 3), end=round(start + (index + 1) * step, 3))
                   for index, char in enumerate(text)]
            if text == SPOKEN[2][0]:
                own = damage(segment, own)
            segments.append(segment)
            words += own
        return dict(text="".join(row["text"] for row in segments), language="zh", duration=len(sound) / rate, segments=segments, words=words)
    return hear


def proofreader(broken=False):
    """Corrects one 他; with ``broken`` that correction has NaN as its place."""
    def answer(body):
        asked = "\n".join(str(message["content"]) for message in body["messages"])
        captions = re.findall(r'"id":\s*(\d+)[^{}]*?"(?:text|source|primary_text|moss_text|current)":\s*"([^"]*)"', asked)
        captions = {int(key): text for key, text in captions}
        text = reply(captions, [(key, [edit("他", "她", text, basis="context")]) for key, text in captions.items() if "昨天" in text])
        return re.sub(r'("start": )\d+', r"\1NaN", text) if broken else text
    return answer


@pytest.fixture
def make(tmp_path, monkeypatch, clip):
    """(damage, proofreader) -> (service, options, project path, report) after a whole run."""
    with proofreading_service.running() as service:
        def run(damage, proofread):
            service.hear = recognizer(damage)
            service.answer(proofread)
            settings = copy.deepcopy(core.RUNTIME_SETTINGS)
            settings["models"].update(primary_asr_backend="api", firered_asr_backend="off", qwen_asr_backend="off", speaker_source="single",
                                      ai_service="custom", qwen_asr_api_provider="custom_asr", qwen_asr_api_protocol="openai_transcription",
                                      qwen_asr_api_model="synthetic-asr", qwen_asr_api_url=f"http://127.0.0.1:{service.port}/v1/audio/transcriptions")
            settings["switches"].update(enable_ai_polish=True, use_ai_grouping=False, enable_qwen_asr_reference=False,
                                        enable_firered_boundary_refinement=False, unified_glm_processing=False)
            llm_config.update_active_profile(settings, base_url=f"http://127.0.0.1:{service.port}/v1", model="synthetic",
                                             protocol="openai_compatible_chat", stream=True, structured_output=False)
            monkeypatch.setattr(core, "RUNTIME_SETTINGS", settings)
            for name, value in dict(PRIMARY_ASR_BACKEND="api", FIRERED_ASR_BACKEND="off", QWEN_ASR_BACKEND="off", USE_QWEN_ASR_REFERENCE=False,
                                    USE_FIRERED_BOUNDARY_REFINEMENT=False, ENABLE_AI_POLISH=True).items():
                monkeypatch.setattr(core, name, value, raising=False)
            monkeypatch.setattr(llm_config, "read_asr_api_key", lambda *_: ("synthetic", "synthetic"))
            options = RunOptions(recognition_language="zh", settings_snapshot_json=json.dumps(settings, ensure_ascii=False),
                                 studio_project_path=str(tmp_path / "短片.2byteproj"))
            result = run_media_queue([str(clip)], options, _skip_environment_preflight=True).results[0]
            # Without an alignment model a run is never more than a "degraded" success.
            assert result.status in {"success", "degraded_success"}, result.error
            return service, options, Path(result.project_path), json.loads(Path(result.report_json_path).read_text("utf8"))
        yield run


def no_time(segment, words):
    segment.update(start=None, end=None)
    return []


def nan_start(segment, words):
    segment.update(start=NAN)
    return words


def one_character_without_a_time(segment, words):
    words[3].update(start=NAN)
    return words


@pytest.mark.parametrize("damage", [lambda segment, words: words, no_time, nan_start, one_character_without_a_time],
                         ids=["whole", "no time", "NaN", "one character"])
def test_the_finished_project_has_every_sentence_in_its_place(make, damage):
    _, _, path, report = make(damage, proofreader())
    project = load_project(path)
    cues = project.cues
    assert [cue.text for cue in cues] == [text for text, *_ in SPOKEN], "a correction waits for the person"
    for cue, (_, _, start) in zip(cues, SPOKEN):
        if damage is not no_time or "昨天" not in cue.text:
            assert abs(cue.start_ms - start * 1000) <= 350, cue
    # A sentence nobody timed lies between its neighbours; no other time is invented for it.
    assert cues[1].end_ms <= cues[2].start_ms < cues[2].end_ms <= cues[3].start_ms
    listen = [row["cue_ids"] for row in current_review(project, report)["items"] if row["category"] == "边界待看"]
    assert listen == ([[cues[2].id]] if damage is no_time else []), "the person is told which caption has no time of its own"


def proofread_page(path, monkeypatch):
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    monkeypatch.setattr(page, "_schedule_local_checks", lambda *_, **__: None)
    monkeypatch.setattr(page, "_run", lambda *_, **__: None)
    page.open_task(str(path), load_project(path))
    rows = [row for row in page._rows if row["target"].layer == "original"]
    offered = [(row, index, issue) for row in rows for index, issue in enumerate(row["issues"]) if issue.get("recognition_import")]
    return page, rows, offered


def close(page):
    from twobyteasr.design.widget_teardown import delete_tree_before_collection
    page.shutdown()
    page.close()
    delete_tree_before_collection(page)


@pytest.mark.parametrize("damage", [no_time, nan_start], ids=["no time", "NaN"])
def test_a_correction_of_the_first_run_is_adopted_at_its_caption_and_stays(make, monkeypatch, damage):
    _, _, path, _ = make(damage, proofreader())
    page, rows, offered = proofread_page(path, monkeypatch)
    try:
        # 他 is also in the caption before it: the correction belongs to the third caption only.
        assert [(row["base"], issue["original"], issue["replacement"], issue["checked"]) for row, _, issue in offered] == [
            ("他昨天自己唱了首歌", "他", "她", False)]
        third, before = offered[0][0]["cue_id"], [row["base"] for row in rows]
        page._edit_committed(third, "哈，他昨天  自己唱了首歌！")
        page._toggle_issue(third, next(index for index, issue in enumerate(page._by_id[third]["issues"]) if issue.get("recognition_import")))
        wanted = [*before[:2], "哈，她昨天  自己唱了首歌！", before[3]]
        assert [row["base"] for row in rows] == wanted
        page._undo()
        assert [row["base"] for row in rows] == [*before[:2], "哈，他昨天  自己唱了首歌！", before[3]]
        page._redo()
        page._flush_save()
    finally:
        close(page)
    assert [cue.text for cue in load_project(path).cues] == wanted
    page, rows, offered = proofread_page(path, monkeypatch)
    try:
        assert [row["base"] for row in rows] == wanted
        assert all(issue["checked"] for _, _, issue in offered), "what was adopted is not offered again"
    finally:
        close(page)


def test_only_the_failed_caption_is_asked_again_and_what_was_typed_stays_after_reopening(make, monkeypatch):
    service, options, path, report = make(no_time, proofreader(broken=True))
    project = load_project(path)
    assert [cue.text for cue in project.cues] == [text for text, *_ in SPOKEN]
    assert failure_summary(project, report)["failed_tasks"] == 1, "the caption that was not proofread is on the list"
    first, third = project.cues[0], project.cues[2]
    first.text, third.text = "今天天气，我真的很高！", "他昨天，自己唱了首歌！"
    save_project(project, path)
    times = [(cue.start_ms, cue.end_ms) for cue in project.cues]

    service.answer(proofreader())
    page, offered = retry_and_adopt(monkeypatch, service, path, options=options, report=report)
    assert offered == [("他昨天，自己唱了首歌！", "她昨天，自己唱了首歌！")]
    assert len(service.requests) == 1 and "真的很高" not in json.dumps(service.requests, ensure_ascii=False)
    save_project(page.session.project, path)
    again = load_project(path)
    assert content(again) == content(page.session.project)
    assert [cue.text for cue in again.cues] == ["今天天气，我真的很高！", "他说的那个人是谁", "她昨天，自己唱了首歌！", "我们再见"]
    assert [(cue.start_ms, cue.end_ms) for cue in again.cues] == times
    assert failure_summary(again, report)["failed_tasks"] == 0
    page.deleteLater()
