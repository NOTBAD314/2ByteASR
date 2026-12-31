"""Cross-stage safety of adaptive recognition, including reused segment IDs."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.glossary import adaptive_delivery as delivery
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.glossary.adaptive_policy import for_task


@pytest.fixture
def job(tmp_path, monkeypatch):
    path = tmp_path / "rules.sqlite3"
    monkeypatch.setattr("twobyteasr.glossary.adaptive_policy.path_for_memory", lambda: path)
    ctx = NS(job_id="latest", task_language="zh", media_identity={"sha256": "new"})
    with Store(path) as db:
        db.configure(dict(mode="auto", streamer="小白", game="测试游戏"))
        yield ctx, db


def teach(db, before, after, kind="name"):
    db.record([dict(media=f"audio-{i}", project=f"p-{i}", node="change", cue=before, action="confirm",
                    origin="explicit", kind=kind, game="测试游戏", streamer="小白", language="zh",
                    before=before, after=after) for i in range(3)])


def test_same_segment_number_after_recheck_does_not_borrow_prior_vote(job):
    ctx, db = job
    teach(db, "十亿之境", "拾忆之境")
    plan = for_task(ctx)
    sample = NS(segment_id=1, primary_source="qwen", text="十亿之境", firered_text="拾忆之境")
    plan.observe_segments([sample])
    assert plan.evaluate(sample.text, [1])["outcome"] == "applied"
    sample.firered_text = sample.text
    plan.observe_segments([sample])
    assert not plan.evaluate(sample.text, [1])


@pytest.mark.parametrize("source,target", [
    ("活动到此结束落", "活动到此结束"),
    ("我们真的好厉害啊", "我们真的好厉害"),
    ("我我我觉得没问题", "我觉得没问题"),
    ("真的好好好", "真的好好"),
    ("今天我我我只想试试", "今天我只想试试"),
    ("真的好好好听", "真的好听"),
])
def test_wrong_manual_category_cannot_bypass_dedicated_tail_review(job, source, target):
    ctx, db = job
    teach(db, source, target, "correction")
    plan = for_task(ctx)
    assert not plan.evaluate(source, alternatives={"firered": target})


def test_numeric_context_veto_applies_to_ambiguous_title_and_outgoing_hint(job):
    ctx, db = job
    teach(db, "十亿之境", "拾忆之境")
    db.configure({"cloud": True})
    plan = for_task(ctx)
    quantity = "预计年流水将达到十亿之境"
    assert not plan.evaluate(quantity, alternatives={"firered": "预计年流水将达到拾忆之境"})
    assert not plan.cloud_pairs([quantity])
    assert plan.cloud_pairs(["这个十亿之境怎么进去"])


def test_translation_receipt_blocks_new_spelling_even_on_a_range_result(job):
    ctx, db = job
    teach(db, "十亿之境", "拾忆之境")
    sample = NS(segment_id=1, primary_source="qwen", text="十亿之境", firered_text="拾忆之境")
    writer = delivery.Delivery(ctx, [sample])
    cue = NS(id="one", text=sample.text, start_ms=0, end_ms=500, speaker_id="S00", evidence_refs=["segment:1"])
    meta = {"translation_records": {"records": {"one": {"text": "translation"}}}}
    writer.prepare(NS(cues=[cue], project_id="new-project", generation_metadata=meta))
    assert not writer.failed and cue.text == sample.text and not writer.changed


def test_recheck_retains_only_exact_unambiguous_hidden_lyrics(job, tmp_path):
    from tests.test_studio_range_recognition import _project, _recognized
    from twobyteasr.projects.studio_project import StudioSpeaker, load_project, save_project
    from twobyteasr.recognition.background_lyrics import SPEAKER_ID, apply_to_project, is_lyrics_speaker
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot, attach_timeline_result
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    from twobyteasr.recognition.run_context import RuntimeContext

    ctx, db = job
    db.configure({"mode": "off"})
    old = _project(tmp_path)
    old.generation_metadata["media_identity"] = media_identity_for_task(old.media.path, RuntimeContext())
    old.speakers.append(StudioSpeaker(SPEAKER_ID, hidden=True))
    old.cues[1].speaker_id = SPEAKER_ID
    old.cues[1].original_text = old.cues[1].text = "珍惜彼此"
    old.cues[1].start_ms = 9700
    old.generation_metadata["background_lyrics"] = dict(
        lines=[dict(start_ms=9700, end_ms=11000, text="珍惜彼此")], speaker_id=SPEAKER_ID)
    raw = NS(start=.2, end=1.5, text="珍惜彼此")
    for index in range(2):
        snap = ctx.recognition_snapshot = capture_recognition_snapshot(old, range_ms=(9500, 15500))
        match = delivery.classify_lines([raw], [], ctx)
        assert [x["text"] for x in match] == [raw.text]
        assert not delivery.classify_lines([raw, raw], [], ctx)
        assert not delivery.classify_lines([NS(**vars(raw), overlapping_speaker_conflict=True)], [], ctx)
        assert not delivery.classify_lines([raw, NS(start=.5, end=2., text="主播")], [], ctx)
        assert not delivery.classify_lines([NS(start=.2, end=1.5, text="对白")], [], ctx)
        ctx.asr_settings_snapshot = {"switches": {"background_lyrics": False}}
        assert not delivery.classify_lines([raw], [], ctx)
        ctx.asr_settings_snapshot = {}
        result = _recognized(6000)
        result.cues[0].text = result.cues[0].original_text = raw.text
        result.generation_metadata["background_lyrics"] = dict(lines=match, speaker_id=SPEAKER_ID)
        assert apply_to_project(result) == 1
        updated = attach_timeline_result(result, snap)
        old = load_project(save_project(updated, tmp_path / f"retry-{index}.2byteproj"))
        changed, = [cue for cue in old.cues if cue.text == raw.text]
        assert is_lyrics_speaker(changed.speaker_id) and changed.speaker_id in old.hidden_speaker_ids()
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.studio_subtitle_export import export_subtitle_artifacts, SubtitleExportOptions
    app = QApplication.instance() or QApplication([])
    export_subtitle_artifacts(old, tmp_path, "visible", SubtitleExportOptions(formats=frozenset({"srt"})))
    srt = next(tmp_path.glob("visible*.srt")).read_text("utf-8-sig")
    assert raw.text not in srt and "前面不动" in srt
    for key, bad in [("stream_index", 2), ("playback_rate", .5), ("source_in_ms", 100)]:
        snap = ctx.recognition_snapshot = capture_recognition_snapshot(old, range_ms=(9500, 15500))
        snap["audio_graph"]["segments"][0][key] = bad
        assert not delivery.classify_lines([raw], [], ctx)
    snap = ctx.recognition_snapshot = capture_recognition_snapshot(old, range_ms=(9500, 15500))
    next(iter(snap["sources"].values()))["mtime_ns"] += 1
    assert not delivery.classify_lines([raw], [], ctx)
    ctx.recognition_snapshot = capture_recognition_snapshot(old, range_ms=(9500, 15500))
    assert delivery.classify_lines([raw], [], ctx)
    from twobyteasr.glossary.adaptive_policy import audio_key
    db.configure({"mode": "auto"})
    db.record([dict(media=audio_key(old.generation_metadata["media_identity"]), project=old.project_id,
                    cue=changed.id, node="restore-voice", action="sound", origin="explicit",
                    kind="singalong", language="zh", start_ms=9700, end_ms=11000, before=raw.text)])
    for_task(ctx, refresh=True)
    assert not delivery.classify_lines([raw], [], ctx)
    db.clear()
    next(s for s in old.speakers if s.id == changed.speaker_id).hidden = False
    ctx.recognition_snapshot = capture_recognition_snapshot(old, range_ms=(9500, 15500))
    assert not delivery.classify_lines([raw], [], ctx)


def test_local_qwen_receives_private_hints_only_in_primary_pass(job, tmp_path, monkeypatch):
    """Execute the real worker in process. Only the neural model is a stand-in."""
    import json
    from pathlib import Path
    import runpy
    import sys

    import numpy as np
    import subtitle_core as core
    from twobyteasr.recognition import asr
    from twobyteasr.recognition.run_context import RuntimeContext, local_runtime_context
    from twobyteasr.subtitle_rules.language_rules import language_scope

    _, db = job
    teach(db, "十亿之境", "拾忆之境")
    ctx = RuntimeContext(job_id="qwen", task_language="zh", requested_language="zh",
                         media_identity={"sha256": "qwen-sample"})
    root = Path(asr.__file__).resolve().parents[2]
    heard = []

    class Tokens(np.ndarray):
        def detach(self):
            return self

        def cpu(self):
            return self

    class Model:
        def __init__(self):
            self.model = NS(dtype="stub", generation_config=NS(eos_token_id=2),
                            generate=lambda **kw: np.array([[0, 1, 2]]).view(Tokens))

        @staticmethod
        def from_pretrained(*args, **kwargs):
            return Model()

        def transcribe(self, **kwargs):
            heard.extend(kwargs["context"])
            self.model.generate(input_ids=np.zeros((1, 1)))
            return [NS(text="模拟输出", confidence=None) for _ in kwargs["audio"]]

    def run(command, output, **kwargs):
        monkeypatch.setattr(sys, "argv", command[command.index("--manifest")-1:])
        runpy.run_path(str(root / "qwen_asr_worker.py"), run_name="__main__")
        return json.loads(Path(output).read_bytes())

    cuda = NS(is_available=lambda: True, is_bf16_supported=lambda: True, empty_cache=lambda: None)
    monkeypatch.setitem(sys.modules, "torch", NS(__version__="fixture", cuda=cuda, bfloat16="bf", float16="fp"))
    monkeypatch.setitem(sys.modules, "qwen_asr", NS(Qwen3ASRModel=Model))
    monkeypatch.setattr("twobyteasr.model_integrity.verify_model_files", lambda *a, **kw: None)
    monkeypatch.setattr(asr, "_run_isolated_asr_worker", run)
    monkeypatch.setattr(asr, "SCRIPT_DIR", str(root))
    monkeypatch.setattr(asr, "_main_worker_python", lambda: sys.executable)
    monkeypatch.setattr(asr, "resolve_qwen_asr_local_source", lambda: str(tmp_path))
    monkeypatch.setattr(asr, "media_cache_context", lambda p: {"cache_dir": str(tmp_path)})
    monkeypatch.setattr(core, "USE_QWEN_ASR_REFERENCE", True)
    monkeypatch.setattr(core, "QWEN_ASR_BACKEND", "local")
    pcm = np.zeros(16000, dtype=np.float32)
    monkeypatch.setattr(asr, "build_qwen_asr_chunks", lambda *a, **kw: [dict(start=0, end=1, audio=(pcm, 16000))])
    with local_runtime_context(ctx), language_scope("zh"):
        asr.transcribe_qwen_reference("测试.wav", [], pcm, backend_override="local")
        audit = tmp_path / "speaker-evidence" / "qwen-native-windows.json"
        assert "拾忆之境" in heard[0] and "拾忆之境" not in audit.read_text("utf8")
        asr.transcribe_qwen_reference("测试.wav", [], pcm)
        db.clear()
        asr.transcribe_qwen_reference("测试.wav", [], pcm, backend_override="local")
        assert len(heard) == 3 and all("拾忆之境" not in text for text in heard[1:])


def test_rank_prefers_the_supported_candidate_but_never_sums_reused_models(job):
    ctx, db = job
    teach(db, "十亿之境", "拾忆之境")
    teach(db, "青色血买", "青色血脉")
    plan = for_task(ctx)
    text = "去十亿之境找青色血买"
    for name, source, corrected in [
        ("qwen", "十亿之境", "拾忆之境"), ("firered", "青色血买", "青色血脉"),
    ]:
        reading = text.replace(source, corrected)
        rank = plan.rank(text, {name: reading})
        assert rank[0][3]["source"] == source and rank[0][0] and not rank[1][0]
    plan.observe_segments([NS(segment_id=1, text="十亿之境", primary_source="firered-aed",
                              firered_text="拾忆之境")])
    assert not plan.votes


@pytest.mark.parametrize("text", ["珍惜彼此", "風の中で", "sing for me"])
def test_quiet_music_bed_needs_recovery_agreement_and_no_speech_conflict(text):
    """Generated tone mixtures with transcript fixtures, not language inference."""
    from tests.test_recording_foreground import bed, song
    from twobyteasr.recognition.recording_foreground import inspect_rows
    from twobyteasr.recognition.speech_coverage import _content

    row = dict(song(), text=text)
    letters = _content(text)
    step = 2 / len(letters)
    words = [dict(text=c, start=4+i*step, end=4+(i+1)*step) for i, c in enumerate(letters)]
    pcm = bed()

    def hidden(audio, **changes):
        return any(f["action"] == "lyrics_lane" for f in inspect_rows([dict(row, **changes)], words, audio))

    assert hidden(pcm)
    assert not hidden(pcm, speaker="S00")
    assert not hidden(pcm, overlapping_speaker_conflict=True)
    pcm[32000:] *= 24
    assert not hidden(pcm)  # Without enough contrast, keep loud songs for review.
