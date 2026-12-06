import json

from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.timeline import studio_edit_sequence


def test_one_projection_for_all_formats_with_different_speaker_tail(tmp_path, monkeypatch):
    p = SubtitleProject(StudioMedia("missing.mp4", duration_ms=4000),
                        cues=[StudioCue("left", 100, 1300, "甲", "A"),
                              StudioCue("right", 1300, 1800, "乙", "B")],
                        speakers=[StudioSpeaker("A", "A"), StudioSpeaker("B", "B")])
    p.validate()
    p.render_settings["_cue_domain"] = "timeline"
    p.cues[0].transform["display_handoff"] = dict(
        successor_id="right", speech_evidence_changed=False,
        display_interval_ms=[100, 1300], base_display_interval_ms=[100, 890])
    real = studio_edit_sequence.projected_cues
    accesses = []
    def counted(project, **kwargs):
        accesses.append(kwargs)
        return real(project, **kwargs)
    monkeypatch.setattr(studio_edit_sequence, "projected_cues", counted)
    export.export_subtitle_artifacts(p, tmp_path, "test",
        export.SubtitleExportOptions(export.SUPPORTED_SUBTITLE_FORMATS, "both"))
    assert len(accesses) == 1
    for filename, end in [("test.json", 1300), ("test_A.json", 890)]:
        row = json.loads((tmp_path / filename).read_text("utf8"))["cues"][0]
        assert (row["id"], row["end_ms"]) == ("left", end)
    assert p.cues[0].end_ms == 1300


def test_cut_and_repeated_source_keep_both_handoff_clocks():
    p = SubtitleProject(StudioMedia("missing.mp4", duration_ms=4000),
                        cues=[StudioCue("left", 100, 1300, "甲", "A"),
                              StudioCue("right", 1300, 1800, "乙", "B")],
                        speakers=[StudioSpeaker("A", "first"), StudioSpeaker("B", "second")])
    p.validate()
    seg = studio_edit_sequence.VideoSegment
    timeline = studio_edit_sequence.EditSequence(source_path=p.media.path, source_duration_ms=4000,
        segments=[seg("cut1", p.media.path, 500, 1500, 0, 1000),
                  seg("repeat", p.media.path, 700, 1500, 1000, 1800)])
    studio_edit_sequence.replace_runtime_sequence(p, timeline)
    p.cues[0].transform["display_handoff"] = dict(
        successor_id="right", speech_evidence_changed=False,
        display_interval_ms=[100, 1300], base_display_interval_ms=[100, 890])
    visible = p.visible_cues()
    reference = {"": export._project_for_cues(p, visible),
                 **{sp.id: export._speaker_scope(p, visible, sp.id) for sp in p.speakers}}
    for sid, view, _ in export._artifact_scopes(p, visible, "both", "cut"):
        assert view._export_raw_view == reference[sid]._export_raw_view
        assert len(view._export_raw_view) >= 2
