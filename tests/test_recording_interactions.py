"""Regression contracts for long recordings, independent of local timings."""
import json
import marshal
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, thaw_json
from twobyteasr.timeline.caption_revision import CaptionRevision


def recording(size=1500):
    return SimpleNamespace(
        cues=[StudioCue(str(i), i*1500, i*1500+900, "第%d条" % i) for i in range(size)],
        render_settings={"_cue_domain": "timeline"}, generation_metadata={}, asr_evidence={},
        studio_state={EDIT_JOURNAL_KEY: {"head": "x", "nodes": {"x": {
            "delta": [[["cues"], [], [{"text": "字"*1000} for _ in range(1000)], 0]]}}},
            "subtitle_track_visibility": {"A": False}})


def test_journal_does_not_scale_cut_or_visibility_inputs():
    p = recording()
    root = CaptionRevision.capture(p)
    assert len(root.light) < 1024
    assert marshal.loads(root.light)["subtitle_track_visibility"] == {"A": False}
    after = root.cut(3100, 3200, set())
    assert after.light is root.light
    assert thaw_json(after.render_state())[EDIT_JOURNAL_KEY] == p.studio_state[EDIT_JOURNAL_KEY]
    assert after.field("studio_state")[EDIT_JOURNAL_KEY] == p.studio_state[EDIT_JOURNAL_KEY]
    import pickle
    restored = pickle.loads(pickle.dumps(after))
    assert restored.field("studio_state") == after.field("studio_state")
    assert EDIT_JOURNAL_KEY not in restored.field("studio_state", history=False)
    assert len(root.base_state) < 1024


def test_report_pages_keep_utf8_offsets_and_validate_last_byte(tmp_path):
    from twobyteasr.recognition.report_stream import project_report
    path = tmp_path / "case.json"
    rows = [{"text": '中🎬\\ "[]}', "i": i} for i in range(6000)]
    source = json.dumps(dict(settings={}, stages=[], events=rows, review_items=rows[-1:]),
                        ensure_ascii=False, indent=2)
    path.write_text(source, "utf-8-sig")
    payload, pages = project_report(path, select_event=lambda r: r["i"] == 127)
    assert payload["events"] == [rows[127]]
    assert list(pages.read("events", 5998, 2)) == rows[-2:]
    assert list(pages.read("review_items", 0, 1)) == rows[-1:]
    for damaged in [source+"!", source[:-2], '{"settings":{},'+source[1:]]:
        path.write_text(damaged, "utf8")
        with pytest.raises(ValueError):
            project_report(path)
    with pytest.raises(ValueError):
        list(pages.read("events", 0, 1))


def test_large_history_cancellation_and_late_detail_are_isolated(tmp_path):
    from twobyteasr.recognition.report_stream import project_report, ReportCancelled
    from twobyteasr.recognition.recognition_history import RecognitionHistoryPage
    from threading import Event

    path = tmp_path / "oversized.json"
    # Exceed the fast reader budget with JSON whitespace. Keep the test cheap.
    with path.open("wb") as stream:
        stream.write(b'{"settings":{},"stages":[],"events":[')
        stream.write(b' ' * (8 * 1024 * 1024))
        stream.write(b'{"i":1},{"i":2}]}')
    cancel = Event()
    def first(row):
        cancel.set()
        return True
    with pytest.raises(ReportCancelled):
        project_report(path, cancel=cancel, select_event=first)
    _, pages = project_report(path)
    assert list(pages.read("events", 1, 1)) == [{"i": 2}]
    with pytest.raises(ReportCancelled):
        list(pages.read("events", 0, 1, cancel=cancel))

    installed = []
    page = SimpleNamespace(_detail_requests={2: lambda value, error: installed.append(value)})
    for request in (1, 2, 1, 2):
        RecognitionHistoryPage._on_detail_loaded(page, request, request, None)
    assert installed == [2]


def test_grouped_speaker_display_does_not_borrow_mutable_rows():
    from twobyteasr.recognition.speaker_roles import group_members
    from twobyteasr.projects.studio_project import StudioSpeaker
    p = recording(100)
    p.speakers = [StudioSpeaker("A"), StudioSpeaker("B")]
    p.studio_state["speaker_roles"] = {"grouped": True, "auto": {"A": "secondary", "B": "secondary"}}
    p.cues[0].speaker_id = "A"
    root = CaptionRevision.capture(p)
    class View:
        def __init__(self):
            self._caption_revision = root
        studio_state = p.studio_state
        speakers = p.speakers
        @property
        def cues(self):
            raise AssertionError("borrowed all rows")
    assert group_members(View()) == ("A", "B")
