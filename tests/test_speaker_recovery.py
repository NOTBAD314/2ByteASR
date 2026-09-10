import copy
import json
import os
from dataclasses import asdict
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication
from twobyteasr.speaker_recovery import candidate_snapshot, candidate_statistics, load_candidate_snapshot, rebuild_selected_speakers, representative_interval
from twobyteasr.studio_commands import RecoverSpeakersCommand
from twobyteasr.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, load_project, save_autosave


def fixture_project():
    raw = [dict(speaker=label, start=float(n*10+offset), end=float(n*10+offset+2), text=f"{label}的原始文字")
           for label, offset in (("S02", 0), ("S03", 3), ("S06", 6)) for n in range(3)]
    project = SubtitleProject(media=StudioMedia("", duration_ms=30000), speakers=[StudioSpeaker("S02")],
                              cues=[StudioCue("edited", 0, 2000, "已有的校对文字", "S02")])
    project.validate()
    state = candidate_snapshot(raw, ["S02"], 0)
    project.generation_metadata["speaker_recovery"] = state
    return project, state


def test_auto_requires_confirmation_without_claiming_an_identity():
    project, state = fixture_project()
    assert state["needs_confirmation"] and state["expected_speakers"] == 0
    assert state["roles"] == {"S02": "main", "S03": "unconfirmed", "S06": "unconfirmed"}
    with pytest.raises(ValueError, match="需要确认"):
        rebuild_selected_speakers(project, state, state["roles"])


@pytest.mark.parametrize("second", ["S03", "S06"])
def test_user_choice_restores_only_two_tracks_and_reuses_existing_text(second):
    project, state = fixture_project()
    raw_before = copy.deepcopy(state["raw_segments"])
    roles = {label: "main" if label in {"S02", second} else "game" for label in state["roles"]}
    result = rebuild_selected_speakers(project, state, roles)
    assert {s.id for s in result.speakers} == {"S02", second}
    assert {c.speaker_id for c in result.cues} == {"S02", second}
    assert asdict(result.cues[0]) == asdict(project.cues[0])
    assert "".join(c.text for c in result.cues if c.speaker_id == second) == "".join(r["text"] for r in raw_before if r["speaker"] == second)
    assert result.generation_metadata["speaker_recovery"]["raw_segments"] == raw_before
    assert state["raw_segments"] == raw_before


def test_explicit_two_does_not_silently_accept_one():
    project, state = fixture_project()
    state["expected_speakers"] = 2
    with pytest.raises(ValueError, match="预期 2"):
        rebuild_selected_speakers(project, state, {"S02": "main", "S03": "game", "S06": "ignore"})


def test_undo_redo_save_and_autosave_preserve_speakers_and_raw_evidence(tmp_path):
    app = QApplication.instance() or QApplication([])
    project, state = fixture_project()
    result = rebuild_selected_speakers(project, state, {"S02": "main", "S03": "main", "S06": "game"})
    stack = QUndoStack()
    stack.push(RecoverSpeakersCommand(project, result))
    assert len(project.speakers) == 2
    stack.undo()
    assert len(project.speakers) == 1 and len(project.generation_metadata["speaker_recovery"]["raw_segments"]) == 9
    stack.redo()
    path = save_project(project, tmp_path / "recovery.2byteproj")
    reopened = load_project(path)
    assert len(reopened.speakers) == 2 and len(reopened.cues) == 4
    auto = save_autosave(project, project_path=path, base=tmp_path / "autosave")
    assert len(load_project(auto).speakers) == 2


def test_preview_is_bounded_and_candidate_statistics_keep_all_intervals():
    _, state = fixture_project()
    for item in candidate_statistics(state["raw_segments"]):
        assert item["segments"] == 3 and item["seconds"] == 6
        assert len(item["intervals"]) == 3
        a, b = representative_interval(state, item["label"])
        assert 2000 <= b-a <= 4000


def test_wrong_media_cache_rejected_without_mutation(tmp_path):
    project, _ = fixture_project()
    project.generation_metadata.clear()
    (tmp_path / "moss.json").write_text(json.dumps({"identity": {"path": "wrong.mp4"}, "data": {"segments": []}}))
    with pytest.raises(ValueError, match="不属于"):
        load_candidate_snapshot(project, tmp_path)
    assert project.generation_metadata == {}


def test_long_restored_display_split_does_not_invent_acoustic_bounds():
    project, state = fixture_project()
    state["raw_segments"] = [dict(speaker="S03", start=3., end=12., text="这是一段需要本地拆分但原始声学区间必须保留的文字")]
    state["roles"] = {"S03": "main"}
    recovered = rebuild_selected_speakers(project, state, {"S03": "main"})
    assert len(recovered.cues) == 2
    assert "".join(cue.text for cue in recovered.cues) == state["raw_segments"][0]["text"]
    for cue in recovered.cues:
        evidence = recovered.asr_evidence[cue.evidence_refs[0]]
        assert (evidence["acoustic_start_ms"], evidence["acoustic_end_ms"]) == (3000, 12000)
        assert evidence["display_split_estimated"] and evidence["review_required"]
