"""用户反馈（2026-12-21）：模型把两三句并成一句，后面整串译文往前挪，每条还标着「已翻译」。

每条译文现在带着它自己那句原文的开头（source_head）。开头属于别的行，就是对错了行，重新翻译。
"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st

THINGS = """りんご=苹果 みかん=橘子 ぶどう=葡萄 すいか=西瓜 いちご=草莓 もも=桃子 なし=梨 くり=栗子 かき=柿子 バナナ=香蕉
いぬ=狗 ねこ=猫 うさぎ=兔子 くま=熊 きつね=狐狸 たぬき=狸猫 さる=猴子 うし=牛 うま=马 ひつじ=羊
つくえ=桌子 いす=椅子 まど=窗户 とびら=门 かがみ=镜子 とけい=钟 ほん=书 えんぴつ=铅笔 はさみ=剪刀 かさ=伞
やま=山 かわ=河 うみ=海 そら=天空 ほし=星星 つき=月亮 くも=云 あめ=雨 ゆき=雪 かぜ=风
くるま=汽车 でんしゃ=电车 ふね=船 ひこうき=飞机 じてんしゃ=自行车 バス=公交车""".split()
PAIRS = [tuple(item.split("=")) for item in THINGS]
JA = [f"{ja}が見つかったよ" for ja, _ in PAIRS]
ZH = {f"{ja}が見つかったよ": f"找到{zh}了" for ja, zh in PAIRS}


def make_project(count=40):
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=600_000),
                              cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, JA[n]) for n in range(count)])
    project.generation_metadata["language"] = {"code": "ja"}
    return project


class Model:
    """Merges the line after ``merge`` into it in every request longer than ``limit``; what follows moves up.

    ``extra``: a line it later splits in two, so the answer ends in step again and no ID is missing.
    ``heads``: whether it fills in ``source_head`` (always with the line it really translated).
    """
    provider_id, model = "fake", "fake"

    def __init__(self, *, merge="", limit=6, extra="", heads=True, lose_last=0, head=lambda text: text[:6]):
        self.merge, self.limit, self.extra, self.heads = merge, limit, extra, heads
        self.lose_last, self.head, self.asked = lose_last, head, []

    def structured_complete(self, messages, schema, **kwargs):
        body = json.loads(messages[-1]["content"])
        ids = body["output_ids"]
        self.asked.append(list(ids))
        text = {row["id"]: row["text"] for row in body["lines"]}
        said = []                                     # (the line it translated, its translation)
        for cue_id in ids:
            if len(ids) > self.limit and said and self.merge and ids[ids.index(cue_id) - 1] == self.merge:
                said[-1] = (said[-1][0], said[-1][1] + "，" + ZH[text[cue_id]])
                continue
            said.append((text[cue_id], ZH[text[cue_id]]))
            if len(ids) > self.limit and cue_id == self.extra:
                said.append((text[cue_id], "真的" + ZH[text[cue_id]]))
        if len(self.asked) <= self.lose_last:
            said = said[:-1]
        return {"items": [{"id": cue_id, **({"source_head": self.head(source)} if self.heads else {}),
                           "translation": words} for cue_id, (source, words) in zip(ids, said)]}


def translate(project, model, **kwargs):
    kwargs.setdefault("retry_wait", lambda seconds: True)
    return st.translate(project, None, model, target="zh-Hans", **kwargs)


def texts(result):
    return {cue_id: item.text for cue_id, item in result.translations.items()}


def right(project, ids=None):
    return {cue.id: ZH[cue.text] for cue in project.cues if ids is None or cue.id in ids}


def test_a_merged_line_no_longer_moves_every_later_translation_up():
    project, model = make_project(), Model(merge="c8", limit=30)
    result = translate(project, model)
    assert texts(result) == right(project) and not result.failed
    # c0–c7 were in their places: not paid for twice. The merged line itself is translated again.
    again = [cue_id for ids in model.asked[1:] for cue_id in ids]
    assert again == [f"c{n}" for n in range(8, 40)]


def test_a_model_that_ignores_the_new_field_is_asked_again_when_the_last_line_never_came():
    project, model = make_project(), Model(merge="c8", limit=30, heads=False)
    result = translate(project, model)
    assert texts(result) == right(project) and not result.failed
    assert [len(ids) for ids in model.asked] == [40, 20, 20]


def test_a_shift_that_ends_before_the_batch_does_is_found_too():
    project, model = make_project(), Model(merge="c8", extra="c20", limit=30)
    result = translate(project, model)
    assert texts(result) == right(project) and not result.failed
    again = [cue_id for ids in model.asked[1:] for cue_id in ids]
    assert again == [f"c{n}" for n in range(8, 21)]


def test_a_shift_that_comes_back_is_asked_in_ever_smaller_requests():
    project, model = make_project(), Model(merge="c8", limit=5)
    result = translate(project, model)
    assert texts(result) == right(project) and not result.failed
    assert len(model.asked) <= 8


def test_two_lines_that_always_merge_are_asked_one_at_a_time():
    project, model = make_project(), Model(merge="c8", limit=1)
    result = translate(project, model)
    assert texts(result) == right(project) and not result.failed
    assert ["c8"] in model.asked and ["c9"] in model.asked and len(model.asked) <= 14


class NextLine:
    """Always answers with the line after the one it was asked for, however short the request is."""
    provider_id, model = "fake", "fake"

    def __init__(self):
        self.asked = 0

    def structured_complete(self, messages, schema, **kwargs):
        body = json.loads(messages[-1]["content"])
        self.asked += 1
        lines = [row["text"] for row in body["lines"]]
        at = {row["id"]: index for index, row in enumerate(body["lines"])}
        said = [(cue_id, lines[min(at[cue_id] + 1, len(lines) - 1)]) for cue_id in body["output_ids"]]
        return {"items": [{"id": cue_id, "source_head": text[:6], "translation": ZH[text]} for cue_id, text in said]}


def test_a_model_that_is_never_in_step_fails_instead_of_filling_in_wrong_lines():
    project, model, cache = make_project(), NextLine(), {}
    result = translate(project, model, cache=cache)
    assert "misaligned" in result.failed.values() and texts(result) == right(project, set(result.translations))
    assert model.asked <= 1 + 20 + 40                      # one request, the re-asking limit, one last try each
    st.apply_translation_result(project, result)
    assert {st.cue_status(project, cue_id) for cue_id in result.failed} == {"failed"}
    # The text belongs to another line: a later version must not take it back as "already answered".
    assert not any(row["rejected_translation"] for row in result.rejected_responses.values())
    assert {row["text"] for row in cache.values()} == set(texts(result).values())


@pytest.mark.parametrize("head", [
    lambda text: text[:2], lambda text: text, lambda text: text[:6] + "……",
    lambda text: text[:6].replace("見", "见"), lambda text: "「" + text[:4] + "」"])
def test_a_good_answer_is_kept_however_the_beginning_is_copied(head):
    project, model = make_project(), Model(head=head)
    result = translate(project, model)
    assert texts(result) == right(project) and [len(ids) for ids in model.asked] == [40]


@pytest.mark.parametrize("head", [lambda text: "", lambda text: None, lambda text: ZH[text], lambda text: 3])
def test_a_field_filled_with_something_else_costs_nothing(head):
    project, model = make_project(), Model(head=head)
    result = translate(project, model)
    assert texts(result) == right(project) and [len(ids) for ids in model.asked] == [40]


def test_a_line_that_never_came_is_asked_again_with_the_one_that_may_hold_it():
    project, model = make_project(), Model(lose_last=1)
    result = translate(project, model)
    assert texts(result) == right(project) and model.asked[1:] == [["c38", "c39"]]


def test_a_gap_in_the_middle_asks_for_that_line_only():
    class Gap(Model):
        def structured_complete(self, messages, schema, **kwargs):
            answer = super().structured_complete(messages, schema, **kwargs)
            return {"items": [row for row in answer["items"] if len(self.asked) > 1 or row["id"] != "c20"]}

    for heads in (True, False):
        project, model = make_project(), Gap(heads=heads)
        assert texts(translate(project, model)) == right(project) and model.asked[1:] == [["c20"]]


def test_repeated_lines_are_not_taken_for_a_shift():
    project = make_project(6)
    for index in (2, 3, 4):
        project.cues[index].text = JA[2]
    model = Model()
    result = translate(project, model)
    assert texts(result) == right(project) and len(model.asked) == 1


def test_every_prompt_asks_for_the_beginning_of_the_line_before_its_translation():
    for language, target in (("ja", "zh-Hans"), ("en", "zh-Hant"), ("ko", "zh-Hans"), ("fr", "zh-Hans"), ("ja", "en")):
        project = make_project(3)
        [batch] = st.plan_batches(project, None)
        system = st.build_messages(batch, target=target, source_language=language)[0]["content"]
        assert system.index('"source_head"') < system.index('"translation":"<'), (language, target)
    item = st.RESPONSE_SCHEMA["properties"]["items"]["items"]
    assert list(item["properties"]) == ["id", "source_head", "translation"] == item["required"]


def test_a_shifted_answer_kept_by_the_old_version_is_not_used_again(monkeypatch):
    cache, new = {}, st.prompt_version_for
    monkeypatch.setattr(st, "prompt_version_for", lambda language="", target="zh-Hans": "ja-zh-subtitle-v1")
    translate(make_project(), Model(), cache=cache)
    for key in cache:
        cache[key]["text"] = "找到别的了"                 # what the old version saved for a shifted line
    monkeypatch.setattr(st, "prompt_version_for", new)
    project = make_project()
    assert texts(translate(project, Model(), cache=cache)) == right(project)


def test_formulas_are_compared_the_way_they_were_sent():
    project = make_project(3)
    project.cues[1].text = "$x^2$" + JA[1]
    project.generation_metadata["math"] = {"enabled": True}
    [batch] = st.plan_batches(project, None)
    answer = {"items": [{"id": "c0", "source_head": "りんごが", "translation": ZH[JA[0]]},
                        {"id": "c1", "source_head": "⟦F1⟧みか", "translation": "⟦F1⟧找到橘子了"},
                        {"id": "c2", "source_head": "ぶどうが", "translation": ZH[JA[2]]}]}
    accepted, problems = st.validate_response(batch, answer, "zh-Hans", "ja", math=True)
    assert set(accepted) == {"c0", "c1", "c2"} and not problems


def test_the_log_counts_lines_out_of_place_without_their_text():
    events = []
    translate(make_project(), Model(merge="c8", limit=30), event=events.append)
    first = next(event for event in events if event["event"] == "validated")
    # 9 before the shift and one line after it that begins almost like its neighbour (うし / うま).
    assert first["heads"] == {"own": 10, "other": 29, "unknown": 0}


def test_the_reason_is_said_in_plain_words():
    from twobyteasr.studio.studio_translation_dialog import failure_reason
    assert failure_reason("misaligned") == "译文对到了别的字幕上"
    folder = os.path.join(os.path.dirname(st.__file__), "..", "locales")
    for language in ("en", "ja", "ko", "de", "es", "fr", "it", "pt", "ru", "zh-Hant"):
        with open(os.path.join(folder, language + ".json"), encoding="utf-8") as stream:
            assert "译文对到了别的字幕上" in json.load(stream), language
