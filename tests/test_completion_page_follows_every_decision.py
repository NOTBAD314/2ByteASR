"""完成頁上的「還有幾項要確認」要跟著使用者的處理走：改字幕、按忽略、撤回忽略，都要立刻重新計算。"""
import copy

from tests.test_current_review import fixture
from twobyteasr.recognition.current_review import DECISIONS_KEY, current_review
from twobyteasr.recognition.processing_recovery import refresh_completion_evidence


def left(evidence):
    return len(evidence["display_payload"]["review_items"])


def test_ignoring_and_taking_it_back_change_what_is_left():
    project, report = fixture()
    issue = current_review(project, report)["items"][0]
    evidence = {"display_payload": copy.deepcopy(report)}
    refresh_completion_evidence(project, evidence)
    before = left(evidence)
    project.studio_state[DECISIONS_KEY] = {issue["issue_id"]: dict(status="ignored", input_version=issue["input_version"])}
    refresh_completion_evidence(project, evidence)
    assert left(evidence) == before - 1
    project.studio_state[DECISIONS_KEY] = {}
    refresh_completion_evidence(project, evidence)
    assert left(evidence) == before


def test_removing_the_caption_removes_its_question_and_history_stays():
    project, report = fixture()
    evidence = {"display_payload": copy.deepcopy(report)}
    refresh_completion_evidence(project, evidence)
    assert left(evidence)
    project.cues.clear()
    refresh_completion_evidence(project, evidence)
    assert left(evidence) == 0
    assert evidence["historical_payload"] == report
