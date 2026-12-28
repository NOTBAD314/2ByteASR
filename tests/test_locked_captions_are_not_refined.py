"""使用者鎖定的字幕不可以被 AI 斷句改寫，也不需要送出去（歷史問題：鎖定字幕被重新處理）。"""
import json
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules.sentence_refine import refine_cues_with_llm

SETTINGS = {"models": {"group_model": "any"}}
LINE = "啊我很喜欢这个角色"


@pytest.fixture
def asked(monkeypatch):
    """AI 對每一句都建議在第一個字後面加空格；回傳它實際被問到的字幕 ID。"""
    ids = []

    def complete(messages, **_kwargs):
        rows = [cue_id for cue_id in ("free", "mine") if f'"{cue_id}"' in messages[-1]["content"]]
        ids.extend(rows)
        return json.dumps({"results": [{"cue_id": row, "action": "space", "space_after_chars": [0]} for row in rows]})

    monkeypatch.setattr("twobyteasr.providers.ai_providers.provider_for_stage",
                        lambda *_args, **_kwargs: SimpleNamespace(complete=complete, provider_id="any", model="any"))
    return ids


def lock_speaker(project):
    project.studio_state["locked_speakers"] = ["guest"]


def lock_caption(project):
    project.studio_state["caption_timeline"] = {"instances": {"mine": {"locked": True}}}


@pytest.mark.parametrize("lock", [lock_speaker, lock_caption])
def test_only_the_unlocked_caption_is_sent_and_changed(asked, lock):
    project = SubtitleProject(media=StudioMedia("fixture.mp4"), generation_metadata={"language": "zh"}, cues=[
        StudioCue("free", 0, 2000, LINE), StudioCue("mine", 5000, 7000, LINE, speaker_id="guest")])
    lock(project)
    outcome = refine_cues_with_llm(project.cues, project=project, runtime_settings=SETTINGS)
    assert asked == ["free"]
    assert {action.cue_id: action.action for action in outcome.actions} == {"free": "space", "mine": "keep"}


def test_both_are_changed_when_nothing_is_locked(asked):
    project = SubtitleProject(media=StudioMedia("fixture.mp4"), generation_metadata={"language": "zh"}, cues=[
        StudioCue("free", 0, 2000, LINE), StudioCue("mine", 5000, 7000, LINE, speaker_id="guest")])
    outcome = refine_cues_with_llm(project.cues, project=project, runtime_settings=SETTINGS)
    assert {action.cue_id: action.action for action in outcome.actions} == {"free": "space", "mine": "space"}
