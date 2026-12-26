"""A finished translation survives an interrupted save; a changed text or translation setting is translated anew."""
import json
import wave
from types import SimpleNamespace

import pytest

import subtitle_core as core
from twobyteasr.media import media_service
from twobyteasr.projects import studio_project
from twobyteasr.recognition import delivery_checkpoint, pipeline_runtime
from twobyteasr.recognition.run_context import RuntimeContext
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.task_journal import TaskJournal, options_payload
from twobyteasr.subtitle_rules import recognition_translation, translation_styles

SOURCE = ("怖いわ", "反省します", "また来てね")
FIRST = {"1": "好可怕啊", "2": "我会反省的", "3": "下次再来哦"}
AGAIN = {"1": "真可怕，恐怖啊", "2": "我知道错了", "3": "记得再来玩"}


def terms(target):
    return {"enabled": True, "selected_ids": ["mine"], "libraries": [{
        "id": "mine", "name": "mine", "source_language": "ja", "target_language": "zh-Hans",
        "terms": [{"source": "怖い", "target": target}],
        # A looked-up name keeps its page address; the task's journal stores it without the query.
        "concepts": [{"id": "c1", "names": {"ja": {"name": "アリス", "sources": [{"url": "https://example.com/wiki?page=1"}]}}}]}]}


class Service:
    """The configured AI service: counts its requests, answers by line, and can be gone after the restart."""
    provider_id, model = "fake", "fake-model"

    def __init__(self):
        self.requests, self.usable, self.answers = 0, True, FIRST

    def structured_complete(self, messages, schema=None, **_named):
        self.requests += 1
        asked = json.loads(messages[-1]["content"])
        rows = asked.get("items") or asked.get("cues") or asked.get("lines")
        return {"items": [{"id": row["id"], "translation": self.answers[row["id"]]} for row in rows]}

    complete = structured_complete


class Task:
    """One recognition task whose project could not be written after its translation was finished."""

    def __init__(self, folder):
        self.service, self.project_path, self.events = Service(), folder / "result.2byteproj", []
        self.media = folder / "talk.wav"
        with wave.open(str(self.media), "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", ""))
            stream.writeframes(bytes(2 * 16000 * 10))
        self.options = RunOptions(job_id="restart1", recognition_language="ja", subtitle_output="bilingual",
                                  translation_script="zh-Hans", translation_terminology_json=json.dumps(terms("可怕")))
        self.journal = TaskJournal("restart1", folder / "tasks").create([str(self.media)], self.options).acquire()

    def context(self, options, **changes):
        made = options.create_runtime_context(core)
        values = dict(media_index=1, resume=True, task_journal=self.journal, task_language="ja", media_path=str(self.media),
                      media_identity={"fingerprint": "talk"}, studio_project_path=str(self.project_path),
                      asr_settings_snapshot={"switches": {}, "models": {}},
                      provider_snapshots={"polish": SimpleNamespace(execution_settings=dict, provider="fake", model="fake-model")})
        for name, value in {**values, **changes}.items():
            setattr(made, name, value)
        return made

    def interrupt(self, monkeypatch):
        cues = [core.SubtitleCue(cue_id=number, start=number, end=number + .9, text=text, speaker="S01")
                for number, text in enumerate(SOURCE, 1)]
        segments = [core.SpeechSegment(segment_id=number, start=number, end=number + .9, text=text, confidence=.8, words=[],
                                       speaker="S01") for number, text in enumerate(SOURCE, 1)]

        def full(*_rest, **_named):
            raise OSError("disk full")
        with monkeypatch.context() as broken:
            broken.setattr(studio_project, "create_studio_outputs", full)
            core.task_reporting.begin_media_report(str(self.media), {}, core.runtime_settings_snapshot())
            with pytest.raises(RuntimeError, match="disk full"):
                pipeline_runtime.complete_media_run(
                    cues=cues, segments=segments, file_index=1, file_total=1, started=0.0, audio_seconds=10.0, txt_path="",
                    srt_path="", stage_index=5, stage_total=5, legacy=core, runtime_context=self.context(self.options),
                    include_srt=False)
        assert self.service.requests == 1 and not self.project_path.exists()

    def reopened(self, **changes):
        """What a new process has: the task's options as the journal keeps them."""
        return self.context(RunOptions(**options_payload(self.options)), **changes)

    def finish(self, context, payload):
        delivery_checkpoint.resume(context, core, payload)
        project = studio_project.load_project(self.project_path)
        from twobyteasr.studio.studio_cue_table import cue_translation_text
        return [(cue.text, cue_translation_text(project, cue)) for cue in project.cues]


@pytest.fixture
def task(tmp_path, monkeypatch):
    from twobyteasr.local_models import local_translation
    monkeypatch.setattr(recognition_translation, "cache_path", lambda: tmp_path / "translations.json")
    monkeypatch.setattr(translation_styles, "styles_path", lambda: tmp_path / "styles.json")
    made = Task(tmp_path)

    def provider(*_rest, **_named):
        if not made.service.usable:
            raise RuntimeError("no AI service is configured")
        return made.service
    monkeypatch.setattr(local_translation, "translation_provider", provider)
    size = made.media.stat()
    facts = media_service.MediaMetadataSnapshot(
        source_path=str(made.media), source_size=size.st_size, source_mtime_ns=size.st_mtime_ns, duration_ms=10000,
        has_video=False, has_audio=True, audio_codec="pcm_s16le", sample_rate=16000, channels=1, fingerprint="talk")
    monkeypatch.setattr(media_service.GLOBAL_MEDIA_SERVICE, "metadata", lambda *_rest, **_named: facts)
    real_record = core.record_run_event
    monkeypatch.setattr(core, "record_run_event",
                        lambda event, **fields: (made.events.append(event), real_record(event, **fields))[1])
    made.interrupt(monkeypatch)
    yield made
    core.task_reporting._active_report = None
    made.journal.close()


@pytest.mark.parametrize("usable", [True, False], ids=["AI service still there", "AI service gone"])
def test_the_finished_translation_is_in_the_project(task, usable):
    task.service.usable = usable
    context = task.reopened()
    assert task.finish(context, delivery_checkpoint.load(context)) == list(zip(SOURCE, FIRST.values()))
    assert task.service.requests == 1
    assert "translation_ready_reused" in task.events and "translation_late_result_rejected" not in task.events


def other_terms(context, _payload, _monkeypatch):
    context.translation_terminology = terms("恐怖")


def other_style(_context, _payload, _monkeypatch):
    translation_styles.set_default_style("live")


def other_text(_context, payload, _monkeypatch):
    payload["arguments"]["cues"][0]["text"] = "怖いよ"


def other_text_at_delivery(_context, _payload, monkeypatch):
    monkeypatch.setattr(pipeline_runtime, "normalize_delivered_cue_text",
                        lambda cues, _legacy=None: setattr(cues[0], "text", "怖いよ"))


@pytest.mark.parametrize("change", [other_terms, other_style, other_text, other_text_at_delivery])
def test_a_change_is_translated_again(task, monkeypatch, change):
    task.service.answers = AGAIN
    context = task.reopened()
    payload = delivery_checkpoint.load(context)
    change(context, payload, monkeypatch)
    delivered = task.finish(context, payload)
    assert task.service.requests > 1 and "translation_ready_reused" not in task.events
    assert delivered[0] == ("怖いよ" if change in (other_text, other_text_at_delivery) else SOURCE[0], AGAIN["1"])


def test_a_checkpoint_that_does_not_say_what_it_was_made_from_is_not_taken_over(task):
    context = task.reopened()
    payload = delivery_checkpoint.load(context)
    del payload["translation_binding"]          # saved by an earlier version
    assert task.finish(context, payload) == list(zip(SOURCE, FIRST.values())), "the saved lines still answer it"
    assert "translation_ready_reused" not in task.events


@pytest.mark.parametrize("changes", [dict(translation_script="zh-Hant"), dict(subtitle_output="translation")],
                         ids=["other target language", "other subtitle output"])
def test_another_target_or_output_does_not_get_the_checkpoint(task, changes):
    assert delivery_checkpoint.load(task.reopened()) is not None
    assert delivery_checkpoint.load(task.reopened(**changes)) is None
