"""Offline speech rows through local grouping, real project save and exports."""
import wave

import pytest
import subtitle_core as core
import moss_firered_pipeline as pipeline

from twobyteasr.recognition.asr import _api_transcription_rows, _filetrans_task_rows
from twobyteasr.recognition.pipeline_runtime import finalize_cues
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.speaker_evidence import scope_request_speakers
from twobyteasr.subtitle_rules.language_rules import language_scope


def _segments(start, *, duration=2000, reply="收到"):
    sentences = [dict(begin_time=100, end_time=1200, text="再來一次", speaker_id=0),
                 dict(begin_time=start, end_time=duration, text=reply, speaker_id=1)]
    for sentence in sentences:
        sentence["words"] = [dict(begin_time=sentence["begin_time"], end_time=sentence["end_time"],
                                  text=sentence["text"])]
    data = _filetrans_task_rows({"transcripts": [{"sentences": sentences}]}, duration / 1000)
    data["timestamp_source"] = "qwen31_native"
    rows = _api_transcription_rows(data, {"start": 0., "end": duration / 1000})
    return pipeline.build_alternate_primary_segments(scope_request_speakers(rows, 0, 1), [], core, "api")


def test_short_word_evidence_is_not_lengthened_before_grouping():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        segments = _segments(1990)
    assert segments[-1].end == 2.0
    evidence = segments[-1].caption_arbitration["word_timing"]["measured_words"]
    assert [(w["start_ms"], w["end_ms"]) for w in evidence] == [(1990, 2000)]


@pytest.mark.parametrize("language", ["zh", "en", "ja"])
def test_last_subframe_reply_is_visible_without_an_extra_overlap(language):
    texts = {"zh": ["我走了", "收到"], "en": ["I am leaving", "Okay"], "ja": ["行くよ", "うん"]}[language]
    with language_scope(language), activate_runtime_context(RuntimeContext(task_language=language), legacy=core):
        rows = [core.SpeechSegment(1, .1, 1.99, texts[0], .9, [], speaker="A"),
                core.SpeechSegment(2, 1.99, 2., texts[1], .9, [], speaker="B")]
        cues = core.group_subtitles(rows, use_ai=False)
        final = finalize_cues(cues, rows, [], [], 2., 30, core)
        core.relock_display_timing(final, 2., 30, stage="after_word_refinements", bridge=False)
    assert [c.text for c in final] == texts
    # FFmpeg samples frame 59 at 1966 ms. Rounding up would miss that frame.
    assert final[0].end == final[1].start == 1.966
    assert final[1].end == 2.


def test_actual_source_outside_recording_still_fails_validation():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        rows = [core.SpeechSegment(1, .1, 3., "資料錯誤", .9, [], speaker="A")]
        grouped = core.group_subtitles(rows, use_ai=False)
        with pytest.raises(ValueError, match="非法时间"):
            finalize_cues(grouped, rows, [], [], 2., 30, core)


def test_extra_two_audio_samples_do_not_create_a_zero_ms_last_caption():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        rows = [core.SpeechSegment(1, 1.99, 2., "再見", .9, [], speaker="A")]
        grouped = core.group_subtitles(rows, use_ai=False)
        cue, = finalize_cues(grouped, rows, [], [], 2 + 2/16000, 30, core)
    assert round(cue.start*1000) < round(cue.end*1000) == 2000


def test_real_overlap_at_end_survives_and_the_recording_can_end_between_frames():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        rows = [core.SpeechSegment(1, .1, 2.01, "前面的人", .9, [], speaker="A"),
                core.SpeechSegment(2, 1.9, 2.01, "插話", .9, [], speaker="B")]
        grouped = core.group_subtitles(rows, use_ai=False)
        final = finalize_cues(grouped, rows, [], [], 2.01, 30, core)
        core.relock_display_timing(final, 2.01, 30, stage="after_word_refinements", bridge=False)
    assert [c.text for c in final] == ["前面的人", "插話"]
    assert final[0].end == final[1].end == 2.01
    assert final[0].start < final[1].start < final[0].end


@pytest.mark.parametrize("fps,start", [(24, 1800), (30, 1800), (60, 1980), (30, 1990)])
def test_last_reply_fits_in_the_audio_and_survives_delivery(tmp_path, fps, start):
    from twobyteasr.exports.recognition_subtitles import export_recognition_subtitles
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.exports.subtitle_formats_extra import parse_jianying
    from twobyteasr.projects.studio_project import create_studio_outputs, load_project
    from twobyteasr.projects.subtitle_import import read_subtitles
    from twobyteasr.subtitle_rules.timing import finish_display_handoffs

    media = tmp_path / "訪談 [甲] & 乙.wav"
    with wave.open(str(media), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(b"\x00\x00" * 32000)
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        segments = _segments(start)
        grouped = core.group_subtitles(segments, use_ai=False)
        assert [r.text for r in grouped] == ["再來一次", "收到"]
        final = finalize_cues(grouped, segments, [], [], 2.0, fps, core)
        finish_display_handoffs(final, stage="delivery")
        assert final[0].end <= final[1].start < final[1].end <= 2.0
        assert final[1].start <= 2.0 - 1 / fps + 1e-7
        assert core.final_text_conservation_differences(final, segments) == []
        result = create_studio_outputs(media, final, txt_path="", segments=segments,
                                       target_project_path=tmp_path / "結果.2byteproj", decoded_audio_seconds=2.)
    project = load_project(result["project"])
    files = {a.format: a.path for a in export_recognition_subtitles(result["project"], {"home_export_format": "both"})}
    draft, = export_subtitle_artifacts(project, tmp_path, "回讀", SubtitleExportOptions(frozenset({"jianying"})))
    srt = read_subtitles(files["srt"]).rows
    rows = sorted(parse_jianying(draft.path.read_text("utf8")), key=lambda c: c.start_ms)
    expected = [(c.text, round(c.start * 1000), round(c.end * 1000)) for c in final]
    assert files["txt"].read_text("utf8").splitlines() == ["再來一次", "收到"]
    for layer in (project.cues, srt, rows):
        assert [(r.text, r.start_ms, r.end_ms) for r in layer] == expected
    assert len({r.speaker for r in srt}) == len({r.track for r in rows}) == 2


def test_retry_does_not_reuse_the_old_out_of_range_final_timing(tmp_path, monkeypatch):
    from twobyteasr.recognition import cache
    context = {"identity": {"sha256": "cut-short"}, "cache_dir": str(tmp_path)}
    with language_scope("en"), activate_runtime_context(RuntimeContext(task_language="en"), legacy=core):
        rows = [core.SpeechSegment(1, 1.99, 2., "Okay", .9, [], speaker="A")]
        grouped = core.group_subtitles(rows, use_ai=False)
        options = dict(encoder=core.serialize_cues, decoder=core.deserialize_cues,
                       extra_signature={"cues": core.serialize_cues(grouped)})
        with monkeypatch.context() as old:
            old.setattr(cache, "TIMING_LOGIC_VERSION", "timing-v23-shared-display-gap500")
            cache.run_cached_stage("final_timing", context, lambda: [
                core.SubtitleCue(1, 2., 61/30, "Okay", speaker="A")], **options)
        calls = []

        def finish():
            calls.append("timing")
            return finalize_cues(grouped, rows, [], [], 2., 30, core)

        for _ in range(2):
            cue, = cache.run_cached_stage("final_timing", context, finish, **options)
            assert cue.start < cue.end <= 2.
        assert calls == ["timing"]


@pytest.mark.parametrize("fps", [24, 30, 60])
def test_short_reply_is_painted_on_the_last_frame_of_the_movie(tmp_path, fps):
    from pathlib import Path
    import time
    import av
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.projects.studio_project import create_studio_outputs, load_project
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.system.processes import run_hidden_subprocess
    exe = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
    if not exe.is_file():
        pytest.skip("bundled FFmpeg unavailable")
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "黑底.mp4"
    run_hidden_subprocess([str(exe), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                           f"color=black:s=640x360:r={fps}:d=2", "-c:v", "libx264", "-threads", "2", str(source)],
                          purpose="last reply clip", timeout=15, check=True)
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        segments = _segments(1990)
        grouped = core.group_subtitles(segments, use_ai=False)
        cues = finalize_cues(grouped, segments, [], [], 2., fps, core)
        result = create_studio_outputs(source, cues, txt_path="", segments=segments,
                                       target_project_path=tmp_path / "尾句.2byteproj", decoded_audio_seconds=2.)
    project = load_project(result["project"])
    ass = tmp_path / "尾句.ass"
    ass.write_text(compile_ass(project, frame_rate=fps), encoding="utf8")
    job = RenderJob(str(source), str(ass), str(tmp_path / "尾句.mp4"),
                    RenderSettings(encoder="libx264", preset="ultrafast", width=640, height=360, fps=fps,
                                   audio_codec="none"), duration_seconds=2.)
    deadline = time.monotonic() + 25
    run_render_job(exe, job, cancelled=lambda: time.monotonic() > deadline)
    with av.open(job.output_path) as video:
        ink = [bool(np.any(frame.to_ndarray(format="gray") > 128)) for frame in video.decode(video=0)]
    assert app and len(ink) == 2 * fps and ink[fps // 2]
    assert ink[-2:] == [False, True], (project.cues[-1].start_ms, ink[-2:])


def test_a_word_a_quarter_second_before_the_end_keeps_the_whole_recognition():
    """Qwen-Audio 3.1, 2026-12-12: the last word started 0.24 s before the end.

    Its 0.35 s reading floor ended outside the recording, and the check after
    the display rules threw away all 605 finished subtitles.
    """
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        rows = [core.SpeechSegment(1, 2078.82, 2080.34, "过了山又读了几", .9, [], speaker="S00"),
                core.SpeechSegment(2, 2080.34, 2080.565, "道", .9, [], speaker="S00")]
        grouped = core.group_subtitles(rows, use_ai=False)
        for cue in grouped:
            cue.grouping_origin = "ai_accepted"
        final = finalize_cues(grouped, rows, [], [], 2080.591, 60, core)
    assert "".join(c.text for c in final).replace(" ", "") == "过了山又读了几道"
    assert all(c.start < c.end <= 2080.591 for c in final)


@pytest.mark.parametrize("damage", [dict(end=99.), dict(end=0.), dict(start=float("nan"))])
def test_one_bad_display_time_is_put_back_instead_of_losing_the_result(monkeypatch, damage):
    events, reviews = [], []
    monkeypatch.setattr(core, "record_run_event", lambda name, **values: events.append((name, values)))
    monkeypatch.setattr(core, "add_review_item", lambda *args, **values: reviews.append(args))

    def broken(cues, *_args, **_kwargs):
        for key, value in damage.items():
            setattr(cues[1], key, value)
        return cues

    monkeypatch.setattr(core, "snap_cue_starts_to_vad_onsets", broken)
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        rows = [core.SpeechSegment(n + 1, n * 3., n * 3. + 2, text, .9, [], speaker="S00")
                for n, text in enumerate(["今天天气很好", "我们出去玩吧", "明天再说"])]
        grouped = core.group_subtitles(rows, use_ai=False)
        for cue in grouped:
            cue.grouping_origin = "ai_accepted"
        before = [(c.start, c.end) for c in grouped]
        final = finalize_cues(grouped, rows, [], [], 9., 30, core)
    assert [c.text for c in final] == ["今天天气很好", "我们出去玩吧", "明天再说"]
    assert final[1].start == pytest.approx(before[1][0], abs=.04)
    assert before[1][1] - .04 <= final[1].end <= before[1][1] + .25
    restored = [values for name, values in events if name == "display_time_restored"]
    assert [item["cues"][0]["text"] for item in restored] == ["我们出去玩吧"]
    assert any("我们出去玩吧" in args for args in reviews)
