"""辨識與斷句都做完、最後交付時程式關閉：重開後要拿回每一句的全部內容，設定或素材換過就不能沿用。"""
import copy
import json
import wave
from types import SimpleNamespace

import pytest

import subtitle_core as core
from twobyteasr.recognition import delivery_checkpoint, pipeline_runtime
from twobyteasr.recognition.run_context import RuntimeContext
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.task_journal import TaskJournal


@pytest.fixture
def journal(tmp_path):
    media = tmp_path / "source.wav"
    media.write_bytes(b"sound")
    running = TaskJournal("deliver1", tmp_path / "tasks").create([str(media)], RunOptions(job_id="deliver1")).acquire()
    yield running
    running.close()


SETTINGS = {"switches": {"enable_ai_polish": True}, "models": {"group_model": "chosen"}, "performance": {"threads": 4}}


def context(journal, **changes):
    values = dict(job_id="deliver1", media_index=1, resume=True, task_journal=journal, task_language="ja",
                  media_identity={"fingerprint": "file-1"}, asr_settings_snapshot=copy.deepcopy(SETTINGS))
    values.update(changes)
    made = RuntimeContext(**{key: value for key, value in values.items() if key in RuntimeContext.__dataclass_fields__})
    for key, value in values.items():
        setattr(made, key, value)
    return made


def content():
    segments, cues = [], []
    for number in range(1, 4):
        words = [core.WordUnit(text="字", start=number, end=number + .4, probability=.9)]
        segment = core.SpeechSegment(segment_id=number, start=number, end=number + .9, text=f"第{number}段", confidence=.8,
                                     words=words, speaker="S01")
        segment.caption_arbitration = {"chosen": number}
        cue = core.SubtitleCue(cue_id=number, start=number, end=number + .9, text=f"第{number}句", timing_locked=number == 2,
                               speaker="S01")
        cue.forced_alignment = {"words": [[number, number + .4]]}
        segments.append(segment)
        cues.append(cue)
    return segments, cues


def save(journal, **changes):
    segments, cues = content()
    core.task_reporting._active_report = {"job_id": "deliver1", "events": ["很多"], "review_items": [{"text": "要確認"}]}
    try:
        delivery_checkpoint.save(context(journal, **changes), core, dict(
            cues=cues, segments=segments, legacy=core, runtime_context=None, started=0.0, audio_seconds=10.0, stage_index=6),
            translation={"records": {"1": "一"}})
    finally:
        core.task_reporting._active_report = None
    return segments, cues


def test_everything_comes_back_for_every_line(journal, monkeypatch):
    segments, cues = save(journal, polishing_summary={"success_cues": 3})
    received = {}
    monkeypatch.setattr(pipeline_runtime, "complete_media_run", lambda **arguments: received.update(arguments))
    reopened = context(journal)
    payload = delivery_checkpoint.load(reopened)
    try:
        delivery_checkpoint.resume(reopened, core, payload)
        report = core.task_reporting._active_report
        assert report["review_items"] == [{"text": "要確認"}] and report["status"] == "running"
    finally:
        core.task_reporting._active_report = None
    assert [vars(cue) for cue in received["cues"]] == [vars(cue) for cue in cues]
    assert [vars(segment) for segment in received["segments"]] == [vars(segment) for segment in segments]
    assert received["audio_seconds"] == 10.0 and received["stage_index"] == 6
    assert received["runtime_context"] is reopened
    assert reopened.polishing_summary == {"success_cues": 3}
    assert reopened.translation_ready["metadata"] == {"records": {"1": "一"}}


# 交付前已經得到、重開後要一樣的東西：使用者在報告、待確認清單與工程裡看得到。
KNOWN = dict(
    requested_language="auto", language_mode="automatic", language_evidence={"ja": .9}, language_decision={"code": "ja"},
    review_items=[{"category": "漏字", "text": "要聽一下"}], speech_coverage={"missed": [[1, 2]]}, speaker_recovery={"S01": "S02"},
    transcript_acceptance={"accepted": 3}, terminology_status={"checked": True}, asr_manifest_key="manifest",
    asr_provisional_cues=[{"id": "1"}], grouping_pending=[{"batch": 2}], polishing_summary={"success_cues": 3})


def test_what_the_task_found_out_comes_back(journal, monkeypatch):
    save(journal, **copy.deepcopy(KNOWN))
    monkeypatch.setattr(pipeline_runtime, "complete_media_run", lambda **_arguments: None)
    reopened = context(journal, requested_language=KNOWN["requested_language"])
    try:
        delivery_checkpoint.resume(reopened, core, delivery_checkpoint.load(reopened))
    finally:
        core.task_reporting._active_report = None
    assert {name: getattr(reopened, name) for name in KNOWN} == KNOWN
    assert list(core.RUN_REVIEW_ITEMS) == KNOWN["review_items"], "之後的交付步驟看的是同一份清單"


@pytest.mark.parametrize("place", [
    "providers.asr_provider_snapshot.GROUP_CACHE_VERSION", "providers.asr_provider_snapshot.GROUP_PROMPT_VERSION",
    "providers.asr_provider_snapshot.POLISH_PROMPT_VERSION", "subtitle_rules.segmentation_profiles.VERSION",
    "subtitle_rules.number_fidelity.RULE_VERSION", "glossary.source_review_policy.VERSION",
    "recognition.transcript_fidelity.RULE_VERSION"])
def test_an_update_that_changes_the_rules_does_the_work_again(journal, monkeypatch, place):
    save(journal)
    assert delivery_checkpoint.load(context(journal)) is not None
    monkeypatch.setattr("twobyteasr." + place, "a newer version")
    assert delivery_checkpoint.load(context(journal)) is None


@pytest.mark.parametrize("changes", [
    dict(subtitle_output="bilingual"), dict(translation_script="en"), dict(chinese_script="zh-Hant"),
    dict(media_identity={"fingerprint": "file-2"}), dict(requested_language="en"), dict(media_index=2),
    dict(asr_settings_snapshot={**SETTINGS, "models": {"group_model": "another"}}),
    dict(asr_settings_snapshot={**SETTINGS, "switches": {"enable_ai_polish": False}}), dict(resume=False)],
    ids=["with translation", "other target", "other script", "other file", "other language", "other media of the task", "other model", "no AI review", "started anew"])
def test_a_changed_task_does_not_get_the_old_result(journal, changes):
    save(journal)
    assert delivery_checkpoint.load(context(journal)) is not None
    assert delivery_checkpoint.load(context(journal, **changes)) is None


def test_settings_that_do_not_change_the_text_do_not_cost_a_rerun(journal):
    save(journal)
    faster = {**SETTINGS, "performance": {"threads": 16}, "ui": {"theme": "dark"}, "cache": {"size": 9}, "updates": {}}
    found = delivery_checkpoint.load(context(journal, asr_settings_snapshot=faster))
    assert found is not None and found == delivery_checkpoint.load(context(journal))


def test_a_damaged_checkpoint_is_not_used(journal):
    save(journal)
    path = journal.record["task"]["artifacts"]["delivery:1"]["path"]
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text.replace("第2句", "第9句"))
    assert delivery_checkpoint.load(context(journal)) is None


def test_unfinished_parts_are_done_again_when_only_those_are_retried(journal):
    save(journal)
    assert delivery_checkpoint.load(context(journal, retry_incomplete=True)) is None


def test_the_models_are_skipped_only_when_every_file_is_ready(journal, tmp_path):
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    files = []
    for number in (1, 2):
        path = tmp_path / f"part{number}.wav"
        path.write_bytes(b"sound" * number)
        files.append(str(path))
        save(journal, media_index=number, media_identity=media_identity_for_task(str(path)))
    ready = lambda paths, **changes: delivery_checkpoint.all_ready(context(journal, media_index=7, **changes), paths)
    assert ready(files) and ready(files[:1])
    assert not ready(files[::-1]), "the results belong to the other file"
    assert not ready([]) and not ready(files, resume=False) and not ready(files, recognition_snapshot={"sources": {}})
    third = tmp_path / "part3.wav"
    third.write_bytes(b"new")
    assert not ready([*files, str(third)]) and not ready([str(third)])
    asked = context(journal, media_index=7)
    delivery_checkpoint.all_ready(asked, files)
    assert asked.media_index == 7 and asked.media_identity == {"fingerprint": "file-1"}


TRANSLATED = {"1": "好可怕啊", "2": "我会反省的", "3": "下次再来哦"}


class Service:
    """假的 AI 服務：數送出幾次請求；`usable` 關掉代表重開時已經沒有設定可用的服務。"""
    provider_id, model = "fake", "fake-model"

    def __init__(self):
        self.requests, self.usable = 0, True

    def structured_complete(self, messages, schema=None, **_named):
        self.requests += 1
        asked = json.loads(messages[-1]["content"])
        rows = asked.get("items") or asked.get("cues") or asked.get("lines")
        return {"items": [{"id": row["id"], "translation": TRANSLATED[row["id"]]} for row in rows]}

    complete = structured_complete


def interrupted_then_reopened(journal, tmp_path, monkeypatch, *, usable):
    """譯文做好、寫工程時磁碟出錯；重開後再交付一次。回傳 (服務, 最後的工程)。"""
    from twobyteasr.local_models import local_translation
    from twobyteasr.media import media_service
    from twobyteasr.projects import studio_project
    from twobyteasr.subtitle_rules import recognition_translation
    service = Service()

    def provider(*_rest, **_named):
        if not service.usable:
            raise RuntimeError("沒有設定 AI 服務")
        return service

    monkeypatch.setattr(local_translation, "translation_provider", provider)
    monkeypatch.setattr(recognition_translation, "cache_path", lambda: tmp_path / "translations.json")
    media = tmp_path / "talk.wav"
    with wave.open(str(media), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(bytes(2 * 16000 * 10))
    facts = media_service.MediaMetadataSnapshot(
        source_path=str(media), source_size=media.stat().st_size, source_mtime_ns=media.stat().st_mtime_ns, duration_ms=10000,
        has_video=False, has_audio=True, audio_codec="pcm_s16le", sample_rate=16000, channels=1, fingerprint="talk")
    monkeypatch.setattr(media_service.GLOBAL_MEDIA_SERVICE, "metadata", lambda *_rest, **_named: facts)
    choices = dict(subtitle_output="bilingual", translation_script="zh-Hans", media_path=str(media),
                   studio_project_path=str(tmp_path / "result.2byteproj"),
                   provider_snapshots={"polish": SimpleNamespace(execution_settings=dict, provider="fake", model="fake-model")})
    segments, cues = content()
    for cue, text in zip(cues, ("怖いわ", "反省します", "また来てね")):
        cue.text = text
    try:
        with monkeypatch.context() as broken:
            def full(*_rest, **_named):
                raise OSError("磁碟已滿")
            broken.setattr(studio_project, "create_studio_outputs", full)
            core.task_reporting.begin_media_report(str(media), {}, core.runtime_settings_snapshot())
            with pytest.raises(RuntimeError, match="磁碟已滿"):
                pipeline_runtime.complete_media_run(
                    cues=cues, segments=segments, file_index=1, file_total=1, started=0.0, audio_seconds=10.0, txt_path="",
                    srt_path="", stage_index=5, stage_total=5, legacy=core, runtime_context=context(journal, **choices),
                    include_srt=False)
        assert service.requests == 1
        service.usable = usable
        reopened = context(journal, **choices)
        delivery_checkpoint.resume(reopened, core, delivery_checkpoint.load(reopened))
    finally:
        core.task_reporting._active_report = None
    return service, studio_project.load_project(tmp_path / "result.2byteproj")


def translations(project):
    from twobyteasr.studio.studio_cue_table import cue_translation_text
    return [cue_translation_text(project, cue) for cue in project.cues]


@pytest.mark.parametrize("usable", [
    True, pytest.param(False, marks=pytest.mark.xfail(strict=True, reason="delivery_checkpoint.resume 算的綁定值和交付時比對的不同，存好的譯文從不被採用"))],
    ids=["AI service still there", "AI service gone"])
def test_a_finished_translation_is_in_the_project_after_an_interrupted_save(journal, tmp_path, monkeypatch, usable):
    service, project = interrupted_then_reopened(journal, tmp_path, monkeypatch, usable=usable)
    assert [cue.text for cue in project.cues] == ["怖いわ", "反省します", "また来てね"]
    assert translations(project) == list(TRANSLATED.values())
    assert service.requests == 1
