import json

from twobyteasr.studio_ai import request_studio_suggestion
from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject


def test_ai_suggestion_is_preview_only_and_receives_evidence(monkeypatch):
    project = SubtitleProject(
        media=StudioMedia(path="D:/game.mp4"),
        cues=[
            StudioCue("a", 0, 1000, "倾斜的天枰", original_text="倾斜的天枰", evidence_refs=["segment:1"])
        ],
        asr_evidence={"segment:1": {"qwen_asr_text": "倾斜的天平"}},
    )
    captured = {}
    monkeypatch.setattr(
        "twobyteasr.studio_ai.endpoint_from_settings",
        lambda *_args: {
            "provider": "custom",
            "model": "test",
            "base_url": "https://example.test/v1",
            "url": "https://example.test/v1/chat/completions",
            "api_key": "secret",
        },
    )
    monkeypatch.setattr("twobyteasr.studio_ai.validate_endpoint", lambda *_args: None)

    def fake_post(messages, **_kwargs):
        captured["request"] = json.loads(messages[1]["content"])
        return json.dumps(
            {"text": "倾斜的天平", "effect": {"type": "fade", "duration": 200}, "rationale": "复核证据一致"},
            ensure_ascii=False,
        )

    monkeypatch.setattr("twobyteasr.studio_ai.post_chat_completion", fake_post)
    suggestion = request_studio_suggestion(project, "a", "重新听一下", {})

    assert suggestion.after_text == "倾斜的天平"
    assert suggestion.effect["entry"]["type"] == "fade"
    assert captured["request"]["context"]["evidence"]["segment:1"]["qwen_asr_text"] == "倾斜的天平"
    assert project.cues[0].text == "倾斜的天枰"
