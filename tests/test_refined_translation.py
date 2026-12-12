"""精翻 (2026-12-09): literal → reflection → polish on top of the single-step translation."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from twobyteasr.subtitle_rules import refined_translation as rt
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

LITERAL = {"行くぞ！": "去吧！", "やばい": "危险", "このボス強すぎる": "这个Boss太强了", "ナイス！": "好的！"}
POLISHED = {"行くぞ！": "走了！", "やばい": "糟了", "ナイス！": "漂亮！"}


def make_project():
    project = SubtitleProject(
        media=StudioMedia(path="synthetic.mp4", duration_ms=60_000),
        cues=[StudioCue(f"c{index}", index * 1000, index * 1000 + 900, text, speaker_id="S00")
              for index, text in enumerate(LITERAL)],
        speakers=[StudioSpeaker("S00", "主播")])
    project.validate()
    project.generation_metadata["language"] = {"code": "ja"}
    return project


class Provider:
    provider_id = "fake"
    model = "fake-model"

    def __init__(self, *, polish=None, fail_reflect=False):
        self.calls = []
        self.polish = polish
        self.fail_reflect = fail_reflect
        self.sources = {}

    def structured_complete(self, messages, schema, **kwargs):
        payload = json.loads(messages[-1]["content"])
        if schema is st.RESPONSE_SCHEMA:
            self.calls.append("literal")
            for line in payload["lines"]:
                self.sources[line["id"]] = line["text"]
            return {"items": [{"id": line["id"], "translation": LITERAL[line["text"]]}
                              for line in payload["lines"] if line["translate"]]}
        if schema is rt.REFLECT_SCHEMA:
            self.calls.append("reflect")
            if self.fail_reflect:
                raise RuntimeError("reflect boom")
            return {"items": [{"id": row["id"], "issues": [] if row["source"] == "このボス強すぎる"
                               else ["太生硬，换成口语"]} for row in payload["items"]]}
        assert schema is rt.POLISH_SCHEMA
        self.calls.append("polish")
        assert all(row["review"] for row in payload["items"])
        return {"items": [{"id": row["id"], "translation": (self.polish or POLISHED).get(row["source"], row["draft"])}
                          for row in payload["items"]]}


def test_single_mode_is_unchanged_and_sends_one_request():
    provider = Provider()
    result = st.translate(make_project(), None, provider, target="zh-Hans")
    assert provider.calls == ["literal"]
    assert result.mode == "single" and result.refine is None
    assert result.translations["c0"].text == "去吧！"


def test_refined_mode_reflects_then_polishes_only_lines_with_issues():
    provider = Provider()
    progress = []
    cache = {}
    result = st.translate(make_project(), None, provider, target="zh-Hans", mode="refined", cache=cache,
                          progress=lambda done, total, message: progress.append(message))
    assert provider.calls == ["literal", "reflect", "polish"]
    texts = {cue_id: item.text for cue_id, item in result.translations.items()}
    assert texts == {"c0": "走了！", "c1": "糟了", "c2": "这个Boss太强了", "c3": "漂亮！"}
    assert result.refine.polished["c1"] == {"literal": "危险", "issues": ["太生硬，换成口语"]}
    assert result.refine.unchanged == ["c2"]
    assert any("第 2/3 步 反思" in message for message in progress)
    assert any("第 3/3 步 润色" in message for message in progress)
    # Literal lines are cached under the single-step keys, refined ones under their own.
    assert any(key.startswith("refine:") for key in cache)
    assert {entry["text"] for key, entry in cache.items() if not key.startswith("refine:")} == set(LITERAL.values())

    again = Provider()
    second = st.translate(make_project(), None, again, target="zh-Hans", mode="refined", cache=cache)
    assert again.calls == []                                     # both steps from the cache
    assert {cue_id: item.text for cue_id, item in second.translations.items()} == texts
    single = Provider()
    plain = st.translate(make_project(), None, single, target="zh-Hans", cache=cache)
    assert single.calls == [] and plain.translations["c0"].text == "去吧！"   # single mode keeps the literal


def test_a_polish_that_fails_validation_keeps_the_literal_line():
    # Polishing drops the number → validation rejects it, the literal line stays.
    project = make_project()
    project.cues[2].text = "ボスのHPは300"
    project.validate()
    LITERAL["ボスのHPは300"] = "Boss的HP是300"
    try:
        provider = Provider(polish={"ボスのHPは300": "Boss血很厚"})
        original = provider.structured_complete

        def reflect_everything(messages, schema, **kwargs):
            if schema is rt.REFLECT_SCHEMA:
                provider.calls.append("reflect")
                payload = json.loads(messages[-1]["content"])
                return {"items": [{"id": row["id"], "issues": ["再自然一点"]} for row in payload["items"]]}
            return original(messages, schema, **kwargs)

        provider.structured_complete = reflect_everything
        result = st.translate(project, None, provider, target="zh-Hans", mode="refined")
        assert result.translations["c2"].text == "Boss的HP是300"
        assert result.refine.kept_literal["c2"]
    finally:
        LITERAL.pop("ボスのHPは300")


def test_reflection_failure_keeps_literal_lines_and_reports():
    provider = Provider(fail_reflect=True)
    result = st.translate(make_project(), None, provider, target="zh-Hans", mode="refined")
    assert {item.text for item in result.translations.values()} == set(LITERAL.values())
    assert result.refine.problems and "反思失败" in result.refine.problems[0]
    assert not result.failed and not result.cancelled


def test_cancel_during_refine_keeps_finished_lines():
    provider = Provider()
    state = {"cancel": False}
    original = provider.structured_complete

    def cancel_after_literal(messages, schema, **kwargs):
        if schema is rt.REFLECT_SCHEMA:
            state["cancel"] = True
            raise RuntimeError("cancelled")
        return original(messages, schema, **kwargs)

    provider.structured_complete = cancel_after_literal
    result = st.translate(make_project(), None, provider, target="zh-Hans", mode="refined",
                          cancel_check=lambda: state["cancel"])
    assert result.cancelled and result.refine.cancelled
    assert len(result.translations) == 4                       # literal lines are kept
