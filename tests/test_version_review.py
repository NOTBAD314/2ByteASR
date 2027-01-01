"""Issue decisions must survive a fork only for the exact inputs reviewed."""
from copy import deepcopy
from uuid import uuid4

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.version_review import rebind_decisions
from twobyteasr.studio.caption_editor import IssueDecisionsCommand
from twobyteasr.subtitle_rules.current_issues import DECISIONS, current_issue_view, pending_review_changes
from twobyteasr.subtitle_rules.studio_review import store_review_risks


def reviewed():
    project = SubtitleProject(media=StudioMedia("", duration_ms=4000), cues=[
        StudioCue("a", 100, 200, "第一个问题"), StudioCue("b", 2000, 2100, "第二个问题")])
    project.validate()
    store_review_risks(project)
    changes, ids, _ = pending_review_changes(project)
    assert ids == {"a", "b"}
    IssueDecisionsCommand(project, changes).redo()
    assert not current_issue_view(project).by_cue
    return project.to_dict()


def reopened(data):
    project = SubtitleProject.from_dict(data)
    store_review_risks(project)
    return current_issue_view(project)


def test_whole_copy_keeps_real_confirmation_without_touching_source():
    source = reviewed()
    saved = deepcopy(source)
    fork = dict(source, project_id=uuid4().hex)
    assert set(reopened(fork).by_cue) == {"a", "b"}
    rebind_decisions(fork, source, base_id=source["project_id"])
    assert not reopened(fork).by_cue
    assert source == saved
    assert fork["studio_state"][DECISIONS].items() >= source["studio_state"][DECISIONS].items()


@pytest.mark.parametrize("mismatch", ["none", "missing", "text", "evidence", "other_project"])
def test_partial_copy_never_uses_newer_decision_for_selected_cue(mismatch):
    source = reviewed()
    base_id = source["project_id"]
    fork = deepcopy(source)
    fork["project_id"] = uuid4().hex
    for row in reopened(source).records:
        if row.cue_id != "a" or row.issue_id not in source["studio_state"][DECISIONS]:
            continue
        decision = source["studio_state"][DECISIONS][row.issue_id]
        decision["status"] = "ignored"
        if mismatch == "missing":
            del source["studio_state"][DECISIONS][row.issue_id]
        if mismatch == "evidence":
            decision["evidence_version"] = "changed"
    if mismatch == "text":
        fork["cues"][0]["text"] = "内容已经不同"
    if mismatch == "other_project":
        source["project_id"] = uuid4().hex
    saved = deepcopy(source)
    rebind_decisions(fork, source, "a", base_id=base_id)
    assert source == saved
    result = reopened(fork)
    assert not result.for_cue("b")
    assert bool(result.for_cue("a")) == (mismatch != "none")
    if mismatch == "none":
        row = next(r for r in result.records if r.cue_id == "a" and r.kind == "short_duration")
        assert fork["studio_state"][DECISIONS][row.issue_id]["status"] == "ignored"


def test_changed_acoustic_evidence_reopens_the_same_issue():
    project = SubtitleProject(media=StudioMedia("", duration_ms=3000), cues=[
        StudioCue("a", 0, 2000, "名字甲", evidence_refs=["segment:1"])])
    project.asr_evidence = {"segment:1": dict(start_ms=0, end_ms=2000, text="名字甲",
                                               moss_text="名字甲", qwen_asr_text="名字乙")}
    project.validate()
    store_review_risks(project)
    issue = next(r for r in current_issue_view(project).for_cue("a") if r.kind == "model_disagreement")
    changes, _, _ = pending_review_changes(project)
    IssueDecisionsCommand(project, changes).redo()
    source = project.to_dict()
    fork = deepcopy(source)
    fork["project_id"] = uuid4().hex
    fork["asr_evidence"]["segment:1"]["qwen_asr_text"] = "名字丙"
    rebind_decisions(fork, source, "a", base_id=source["project_id"])
    changed = next(r for r in reopened(fork).for_cue("a") if r.kind == issue.kind)
    assert changed.input_version == issue.input_version
    assert changed.evidence_version != issue.evidence_version
    assert changed.issue_id not in fork["studio_state"][DECISIONS]
