"""From an existing review finding to the right spoken unit. No automatic edits."""
from copy import deepcopy

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_caption_trace import select
from tests.test_listen_candidates import project
from tests.test_listen_check_ui import studio
from twobyteasr.studio.caption_trace import inspect_caption
from twobyteasr.studio.caption_trace_ui import CaptionTraceDialog, audio_position
from twobyteasr.studio.quality_review_ui import QualityReview
from twobyteasr.subtitle_rules import listen_candidates as listen


def shifted():
    p = project(["开门", "别走"])
    p.cues[0].start_ms, p.cues[0].end_ms = 1400, 2450
    row = p.asr_evidence["segment:1"]
    row.update(start_ms=0, end_ms=500)
    return p


def findings(p, key):
    return [v for v in listen.build(p).items if v["cue_id"] == key]


def test_delayed_cue_detected_without_retiming():
    p = shifted()
    before = deepcopy(p.to_dict())
    problem, = findings(p, "c0")
    assert problem["reason"]["code"] == "source_clock_shift"
    assert problem["suggestion"]["action"] == "none"
    assert problem["evidence"]["word_span_ms"] == [0, 500]
    assert "1400" in str(listen.reason_text(problem))
    assert p.to_dict() == before


def test_equal_caption_overlap_is_not_mistaken_for_speaker_crosstalk():
    p = project(["开门", "别走", "走吧"])
    p.cues[0].end_ms = 4700
    p.cues[0].speaker_id = p.cues[1].speaker_id = "甲"
    assert any(v["reason"]["code"] == "speaker_overlap" for v in findings(p, "c1"))
    p.cues[1].speaker_id = "乙"
    assert not any(v["reason"]["code"] == "speaker_overlap" for v in findings(p, "c1"))


@pytest.mark.parametrize("reason", ["uniform_display_estimate", "unavailable"])
def test_estimates_cannot_be_cited_as_measurements(reason):
    p = shifted()
    row = p.asr_evidence["segment:1"]
    row.update(words=[dict(text="开", start_ms=0, end_ms=2600), dict(text="门", start_ms=2600, end_ms=2700)],
               caption_arbitration=dict(word_timing={"basis": reason}))
    assert not findings(p, "c0")
    stage = next(s for s in inspect_caption(p, "c0").stages if s.name.startswith("逐字来源"))
    assert ("推算" if reason.startswith("uniform") else "无法核实") in stage.detail
    assert not stage.word_starts


def test_recheck_never_relabels_an_aligner_or_erases_the_original_grid():
    p = project(["开门"])
    row = p.asr_evidence["segment:1"]
    row.update(primary_source="paraformer-primary", words=[dict(text="开门", start_ms=150, end_ms=550)],
               caption_arbitration=dict(word_timing={"basis":"aligner_words"},
                    paraformer_pause={"same_text":False,"words_usable":False,"local_text":"凯门",
                        "original_cif":[dict(text="开", start=1.25,end=1.66),dict(text="门",start=1.8,end=2.1)],
                        "local_cif":[dict(text="凯门",start=.15,end=.55)],
                        "active_samples":[2400,8800],"sample_range":[480,10720]}))
    before = deepcopy(row)
    trace = inspect_caption(p, "c0")
    words = next(s for s in trace.stages if s.name.startswith("逐字来源"))
    assert "重新对齐" in words.detail and "开门" in words.detail
    assert "1.250" in str(trace) and "凯门" in str(trace) and "未采用" in str(trace)
    assert all(stage.value is None for stage in trace.stages if "凯门" in stage.detail)
    assert before == row


def test_omitted_window_review_refers_to_the_unheard_range_and_never_suggests_replacing_neighbour():
    p = project(["先走", "再试"])
    row = p.asr_evidence["segment:1"]
    row["caption_arbitration"]["paraformer_pause"] = dict(unmatched_windows=[
        dict(local_text="Open the map", active_samples=[52000,60800])])
    record, = findings(p, "c0")
    assert record["reason"]["code"] == "unmatched_window"
    assert record["suggestion"]["action"] == "none"
    stage = next(s for s in inspect_caption(p, "c0").stages if "Open the map" in s.detail)
    assert stage.audio_ms == 3250 and stage.value is None


def test_review_direct_link_to_second_word_with_actual_time_and_no_implicit_restore(studio, monkeypatch):
    p = shifted()
    page = studio(p)
    copied = deepcopy(dict(page.project.asr_evidence))
    sought = []
    monkeypatch.setattr(page, "_seek", sought.append)
    review = QualityReview(page)
    review.show()
    QApplication.processEvents()
    assert review.trace_button.isEnabled()
    QTest.mouseClick(review.trace_button, Qt.LeftButton)
    QApplication.processEvents()
    dialog = page.findChild(CaptionTraceDialog)
    assert dialog.isVisible() and dialog.key == "c0"
    stage = select(dialog, "逐字来源")
    assert stage.word_starts == (0,250)
    assert "原始实测" in stage.detail and not dialog.restore.isEnabled()
    assert 'href="word:1"' in dialog.detail.toHtml()
    for link in ("word:-1", "word:999", "https://invalid.example/", "word:0?query"):
        dialog.detail.anchorClicked.emit(QUrl(link))
    assert not sought
    dialog.detail.anchorClicked.emit(QUrl("word:1"))
    assert sought == [.25]
    assert copied == page.project.asr_evidence and page._cue_lookup["c0"].text == "开门"
    review.reject()


def test_late_click_and_literal_markup_do_not_dispatch(studio, monkeypatch):
    p = shifted()
    p.asr_evidence["segment:1"]["caption_arbitration"]["provider_source"]["valid_word_times"][0]["text"] = '<img src="x">'
    page = studio(p)
    events=[]
    monkeypatch.setattr(page,"_seek",events.append)
    dialog = CaptionTraceDialog(page,"c0")
    select(dialog,"逐字来源")
    assert "<img" not in dialog.detail.toHtml()
    page.cue_controller.set_text("c0","人工改稿")
    dialog.detail.anchorClicked.emit(QUrl("word:1"))
    assert not events and "变化" in dialog.message.text()
    dialog.close()


def test_range_recognition_uses_its_own_clock():
    p = project(["开门","再试"])
    ref = "range-second:segment:1"
    p.asr_evidence[ref] = p.asr_evidence.pop("segment:2")
    p.cues[1].evidence_refs = [ref]
    p.studio_state["caption_timeline"] = {"instances":{"c1":{"evidence_clock_offset_ms":4060}}}
    assert audio_position(p, 200, 4000, key="c1", ref=ref) == 4260
    del p.studio_state["caption_timeline"]["instances"]["c1"]["evidence_clock_offset_ms"]
    assert audio_position(p, 200, 4000, key="c1", ref=ref) is None


def test_generated_candidate_diff_never_becomes_a_whole_caption_restore():
    p = project(["人名错了"])
    p.asr_evidence["segment:1"]["caption_arbitration"]["terminology_polish"] = dict(
        input_text="人名错了", analysis_final_text="人名对了", final_text="人名错了",
        proposed_edits=[{"from":"错", "to":"对"}])
    result = inspect_caption(p, "c0")
    stage, = (s for s in result.stages if s.name.startswith("校对差异"))
    assert stage.value is None and stage.compare == "人名对了"
    assert stage.audio_ms == 0 and result.original == "人名错了"


def test_same_speaker_overlap_does_not_depend_on_asr_evidence():
    p=project(["开门", "别走"])
    p.cues[0].end_ms=4500
    p.asr_evidence={}
    for cue in p.cues:
        cue.evidence_refs=[]
        cue.speaker_id='甲'
    problem,=findings(p,"c1")
    assert problem['evidence']['overlap_ms']==500
    assert problem['suggestion']['action']=='none'


@pytest.mark.parametrize("replacement", ["changed", "missing", "unchanged"])
def test_trace_checks_the_recorded_audio_again_at_click_time(studio, tmp_path, monkeypatch, replacement):
    from tests.test_listen_clip import _identity, _tone
    source = tmp_path / "listen-source.wav"
    p = shifted()
    p.media.path = _tone(source, [(8, 300)])
    p.generation_metadata["media_identity"] = _identity(source)
    page = studio(p)
    key = page.project.cues[0].id
    events = []
    monkeypatch.setattr(page, "_seek", events.append)
    dialog = CaptionTraceDialog(page, key)
    select(dialog, "逐字来源")
    if replacement == "changed":
        _tone(source, [(8, 800)])  # same name, size and duration
    if replacement == "missing":
        # Windows may still have an opening probe on the fresh WAV.
        for attempt in range(160):
            try:
                source.rename(tmp_path / "removed-in-test.wav")
                break
            except PermissionError:
                QTest.qWait(25)
        assert not source.exists()
    dialog.detail.anchorClicked.emit(QUrl("word:1"))
    assert events == ([.25] if replacement == "unchanged" else [])
    if replacement != "unchanged":
        assert dialog.message.text() and not dialog.result()
    dialog.close()


@pytest.mark.parametrize("source", ["paraformer", "firered", "shifted"])
def test_f5_on_timing_findings_seeks_evidence_instead_of_the_owner_caption(studio, monkeypatch, source):
    p = shifted() if source == "shifted" else project(["先走", "再试"])
    row = p.asr_evidence["segment:1"]
    if source == "paraformer":
        row["caption_arbitration"]["paraformer_pause"] = dict(unmatched_windows=[
            dict(local_text="Open the map", active_samples=[52000,60800])])
    elif source == "firered":
        row["caption_arbitration"]["firered_pause"] = dict(unmatched_windows=[
            dict(text="打开背包", start=3.25, end=3.8)])
    page = studio(p)
    seeks, listed = [], []
    monkeypatch.setattr(page, "_seek", seeks.append)
    monkeypatch.setattr(page, "_go_to_listed_cue", listed.append)
    review = QualityReview(page)
    review.show()
    QApplication.processEvents()
    key = "word_span_ms" if source == "shifted" else "unmatched_ms"
    index = next(i for i, v in enumerate(review.data) if v["evidence"].get(key))
    review.rows.setCurrentRow(index)
    QTest.keyClick(review.rows, Qt.Key_F5)
    QApplication.processEvents()
    assert seeks == ([0.] if source == "shifted" else [3.25])
    assert not listed and not review.isVisible()


def test_f5_refuses_a_replaced_audio_file_without_closing_review(studio, monkeypatch, tmp_path):
    from tests.test_listen_clip import _tone, _identity
    path = tmp_path / "f5-tone.wav"
    p = shifted()
    p.media.path = _tone(path, [(8, 300)])
    p.generation_metadata["media_identity"] = _identity(path)
    page = studio(p)
    events = []
    monkeypatch.setattr(page, "_seek", events.append)
    monkeypatch.setattr(page, "_go_to_listed_cue", events.append)
    review = QualityReview(page)
    review.show()
    QApplication.processEvents()
    _tone(path, [(8, 600)])
    review.locate()
    assert not events and review.isVisible() and review.message.text()
    review.reject()
