"""精翻（直譯→審校→潤色）與字幕來源：任何一批失敗、回覆不完整或中途取消，每一句都還有可用的譯文，而且說得出哪幾句沒有潤色。"""
import copy
import json
import threading

import pytest

from tests.test_refined_translation import make_project
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.subtitle_rules import refined_translation as refined
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.timeline.caption_source_receipts import recover_caption_sources, source_span
from twobyteasr.timeline.studio_caption_timeline import KEY


def film(count):
    project = SubtitleProject(media=StudioMedia("片.mp4", duration_ms=count * 1000 + 1000), cues=[StudioCue(f"c{number}", number * 1000, number * 1000 + 900, f"line number {number}") for number in range(count)])
    project.validate()
    project.generation_metadata["language"] = {"code": "en"}
    return project


class Editor:
    """會記下每次請求的翻譯服務。`answer(步驟, 內容)` 可以改掉某一次的回覆。"""
    provider_id, model = "fake", "fake-model"

    def __init__(self, answer=None):
        self.asked, self.answer, self.lock = [], answer or (lambda step, body: None), threading.Lock()

    def structured_complete(self, messages, schema, **_options):
        body = json.loads(messages[-1]["content"])
        step = "literal" if schema is translation.RESPONSE_SCHEMA else "reflect" if schema is refined.REFLECT_SCHEMA else "polish"
        with self.lock:
            self.asked.append((step, body, messages[0]["content"]))
        special = self.answer(step, body)
        if special is not None:
            return special
        if step == "literal":
            return {"items": [{"id": row["id"], "translation": f"直译{row['text'].split()[-1]}"} for row in body["lines"] if row["translate"]]}
        if step == "reflect":
            return {"items": [{"id": row["id"], "issues": ["生硬"] if self.number(row) % 2 else []} for row in body["items"]]}
        return {"items": [{"id": row["id"], "translation": f"润色{self.number(row)}"} for row in body["items"]]}

    @staticmethod
    def number(row):
        return int(row["source"].split()[-1])

    def of(self, step):
        return [body for name, body, _system in self.asked if name == step]


def refine(project, provider, **options):
    return translation.translate(project, None, provider, target="zh-Hans", mode="refined", **options)


def texts(result):
    return {int(identity[1:]): item.text for identity, item in result.translations.items()}


@pytest.mark.parametrize("workers", [1, 3])
def test_a_long_film_is_polished_line_by_line(workers):
    provider, seen = Editor(), []
    result = refine(film(75), provider, workers=workers, progress=lambda done, total, message: seen.append((done, total, message)))
    assert texts(result) == {number: f"润色{number}" if number % 2 else f"直译{number}" for number in range(75)}
    report = result.refine
    assert report.summary() == dict(attempted=75, polished=37, unchanged=38, kept_literal=0, cache_hits=0, requests=len(provider.of("reflect")) + len(provider.of("polish")), problems=[], cancelled=False)
    reflected = sorted((provider.number(row) for body in provider.of("reflect") for row in body["items"]))
    assert reflected == list(range(75)) and all(len(body["items"]) <= 20 for body in provider.of("reflect"))
    assert sorted(provider.number(row) for body in provider.of("polish") for row in body["items"]) == list(range(1, 75, 2))
    for body in provider.of("polish") + provider.of("reflect"):
        for row in body["items"]:
            assert row["draft"] == f"直译{provider.number(row)}" and row.get("review", ["生硬"]) == ["生硬"]
    finished = [step for step in seen if "第 2/3 步" in step[2] or "第 3/3 步" in step[2]]
    assert finished[-1][:2] == (75, 75) and all(before[0] <= after[0] for before, after in zip(finished, finished[1:]))


def test_batches_are_neither_too_long_nor_too_heavy():
    rows = [(str(number), "x" * 60, "y" * 40) for number in range(50)]
    batches = list(refined.plan_batches(rows, max_items=20, max_chars=1000))
    assert [len(batch) for batch in batches] == [10] * 5 and [row for batch in batches for row in batch] == rows
    assert [len(batch) for batch in refined.plan_batches(rows, max_items=20, max_chars=99999)] == [20, 20, 10]
    assert [len(batch) for batch in refined.plan_batches([("a", "x" * 5000, ""), ("b", "x", "y")], max_chars=1000)] == [1, 1] and list(refined.plan_batches([])) == []


def test_the_editor_is_told_about_style_terms_and_language():
    rows = [("c1", "source", "draft")]
    terms = {"c1": [{"source": "Boss", "target": "首领"}, {"source": "HP", "target": "血量"}, {"source": "", "target": "x"}], "c2": [{"source": "Boss", "target": "首领"}]}
    for messages in (refined.reflect_messages(rows, label="简体中文", style_prompt="口语", knowledge="\n资料甲", terms=terms), refined.polish_messages(rows, {"c1": ["生硬"], "c9": ["别的"]}, label="简体中文", style_prompt="口语", knowledge="\n资料甲", terms=terms)):
        system, body = messages[0]["content"], json.loads(messages[1]["content"])
        assert "Boss → 首领；HP → 血量" in system and "x" not in system.split("必须使用的术语译法")[1] and "口语" in system and "资料甲" in system and "简体中文" in system
        assert body["target_language"] == "简体中文" and body["items"][0]["source"] == "source" and body["items"][0]["draft"] == "draft"
    assert body["items"] == [{"id": "c1", "source": "source", "draft": "draft", "review": ["生硬"]}]


def test_one_failed_part_does_not_take_the_others_with_it():
    def answer(step, body):
        numbers = [Editor.number(row) for row in body["items"]] if step != "literal" else []
        if step == "reflect" and 0 in numbers or step == "polish" and 21 in numbers:
            raise RuntimeError("服務忙線")
        if step == "polish" and 41 in numbers:                                                 # 少回一句、多回一句不認識的、改了數字的一句
            return {"items": [{"id": "c43", "translation": "润色43"}, {"id": "c999", "translation": "别句"}, {"id": "c45", "translation": "润色9999"}, {"id": "c47", "translation": "   "}]}
    provider = Editor(answer)
    result = refine(film(60), provider)
    kept = result.refine.kept_literal
    assert set(kept) >= {f"c{number}" for number in range(20)} | {f"c{number}" for number in range(21, 40, 2)} | {"c41", "c47"}
    assert kept["c0"] == "reflect_failed" and kept["c21"] == "polish_failed" and kept["c41"] == kept["c47"] == "missing"
    shown = texts(result)
    assert set(shown) == set(range(60)) and all(text.strip() for text in shown.values()) and shown[43] == "润色43" and shown[41] == "直译41"
    assert len(result.refine.problems) == 2 and "服務忙線" in result.refine.problems[0] and not result.cancelled and not result.failed
    assert len(set(kept) | set(result.refine.polished) | set(result.refine.unchanged)) == 60


def test_only_what_is_finished_is_remembered_for_next_time():
    cache, provider = {}, Editor(lambda step, body: (_ for _ in ()).throw(RuntimeError("壞了")) if step == "polish" and any(Editor.number(row) < 20 for row in body["items"]) else None)
    refine(film(40), provider, cache=cache)
    again = Editor()
    second = refine(film(40), again, cache=cache)
    assert not again.of("literal") and sorted(again.number(row) for body in again.of("reflect") for row in body["items"]) == list(range(1, 20, 2))
    assert texts(second) == {number: f"润色{number}" if number % 2 else f"直译{number}" for number in range(40)}
    assert second.refine.cache_hits == 30 and len(second.refine.polished) == 20 and len(second.refine.unchanged) == 20
    third = Editor()
    assert texts(refine(film(40), third, cache=cache)) == texts(second) and not third.asked


@pytest.mark.parametrize("when", ["reflect", "polish"])
def test_stopping_keeps_everything_already_finished(when):
    stop = threading.Event()

    def answer(step, body):
        if step == when and any(Editor.number(row) >= 20 for row in body["items"]):
            stop.set()
            raise RuntimeError("cancelled")
    provider = Editor(answer)
    result = refine(film(60), provider, cancel_check=stop.is_set)
    shown = texts(result)
    assert result.cancelled and result.refine.cancelled and set(shown) == set(range(60))
    assert all(shown[number] == (f"润色{number}" if number % 2 else f"直译{number}") for number in range(20))
    assert all(shown[number] == f"直译{number}" for number in range(20, 60)) and not result.refine.problems and not result.refine.kept_literal
    assert len(provider.of(when)) == 2                                                         # 之後不再送出請求


def test_the_editors_own_protected_lines_get_a_polished_suggestion():
    project = film(4)
    translation.set_manual(project, "c1", "我自己翻的")
    result = refine(project, Editor())
    assert "c1" not in result.translations and result.suggestions["c1"].text == "润色1" and result.refine.polished["c1"]["literal"] == "直译1"


@pytest.mark.parametrize("reply, found", [
    ({"items": [{"id": "a", "issues": ["一", " ", None, "二"]}, {"id": "b", "issues": "一整句"}, {"id": "z", "issues": ["別人的"]}, "亂碼"]}, {"a": ["一", "二"], "b": ["一整句"]}), ({"items": [{"id": "a", "issues": [str(n) for n in range(9)]}]}, {"a": list("012345")}),
    ({"items": [{"id": "a"}]}, {"a": []}), ({"items": []}, {})])
def test_every_shape_of_review_is_understood(reply, found):
    assert refined.parse_issues(reply, ["a", "b"]) == found


# ---------------------------------------------------------------- 字幕的辨識來源：重開後補得回來，但絕不張冠李戴

def recognised(tmp_path):
    """一份已交付的辨識結果，和一份由它繼續編輯的工程。"""
    from twobyteasr.recognition.recognition_result import committed_result_reference, media_identity_for_task, stamp_result
    source = tmp_path / "片.wav"
    source.write_bytes("聲音".encode() * 50)
    original = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=9000), cues=[StudioCue(f"r{number}", number * 1000, number * 1000 + 900, f"第{number}句", evidence_refs=[f"segment:{number}"]) for number in range(4)])
    original.asr_evidence = {f"segment:{number}": dict(start_ms=number * 1000, end_ms=number * 1000 + 900, moss_text=f"第{number}句") for number in range(4)}
    segments = [dict(id="s1", source_path="甲.mp4", timeline_in_ms=0, timeline_out_ms=1400, source_in_ms=0), dict(id="s2", source_path="乙.mp4", timeline_in_ms=1400, timeline_out_ms=9000, source_in_ms=0)]
    original.generation_metadata["timeline_recognition"] = dict(fingerprint="剪輯-1", sequence=dict(segments=segments))
    original.validate()
    path = tmp_path / "結果.2byteproj"
    stamp_result(original, path, job_id="job-1", media_identity=media_identity_for_task(source))
    save_project(original, path)
    reference = committed_result_reference(original, path)
    edited = SubtitleProject.from_dict(load_project(path).to_dict())
    edited.generation_metadata["recognition_result"] = dict(reference)
    edited.render_settings["_cue_domain"] = "timeline"
    edited.studio_state.pop(KEY, None)
    return edited, original


def receipts(project):
    return project.studio_state[KEY]["instances"]


def test_lost_sources_are_found_again_from_the_delivered_result(tmp_path):
    project, original = recognised(tmp_path)
    project.cues[1].text, project.cues[1].start_ms = "使用者改過", 1300
    before = copy.deepcopy(project.cues)
    assert recover_caption_sources(project) == 4 and project.cues == before
    row = receipts(project)["r1"]
    assert (row["source_start_ms"], row["source_end_ms"], row["source_cue_ids"]) == (1000, 1900, ["r1"]) and row["source_spans"][0]["source_text"] == "第1句"
    assert [(part["clip_id"], part["task_start_ms"], part["task_end_ms"], part["source_path"]) for part in row["source_spans"][0]["instances"]] == [("s1", 1000, 1400, "甲.mp4"), ("s2", 1400, 1900, "乙.mp4")]
    state = project.studio_state[KEY]
    assert state["source_recovery"]["status"] == "recovered" and state["source_recovery"]["unresolved"] == 0 and state["source_recovery"]["job_id"] == "job-1"
    assert [cue["id"] for cue in state["source_archive"]] == [cue.id for cue in original.cues]
    assert recover_caption_sources(project) == 0 and receipts(project)["r1"] == row             # 再開一次不會重做


def test_a_merged_caption_covers_all_its_sources_and_others_stay_unknown(tmp_path):
    project, _original = recognised(tmp_path)
    merged, foreign, bare, half = project.cues
    merged.evidence_refs = ["segment:0", "segment:2"]
    foreign.id, foreign.evidence_refs = "typed", ["segment:1"]                                  # 自己打的字，沒有來源句
    bare.evidence_refs = []
    project.asr_evidence["segment:3"]["moss_text"] = "換過的證據"
    project.studio_state[KEY] = dict(version=1, instances={"r0": dict(source_cue_ids=["r2", "r0"])}, source_archive=[{"id": "舊的"}])
    assert recover_caption_sources(project) == 1
    row = receipts(project)["r0"]
    assert (row["source_start_ms"], row["source_end_ms"], row["source_cue_ids"]) == (0, 2900, ["r2", "r0"]) and [span["source_cue_id"] for span in row["source_spans"]] == ["r2", "r0"]
    assert not {"typed", "r2", "r3"} & {name for name, value in receipts(project).items() if value.get("source_spans")}
    state = project.studio_state[KEY]
    assert state["source_recovery"]["status"] == "partial" and state["source_recovery"]["recovered"] == 1 and state["source_recovery"]["unresolved"] == 3
    assert state["source_archive"] == [{"id": "舊的"}]


@pytest.mark.parametrize("wrong", ["project", "fingerprint", "file", "reference"])
def test_a_result_of_other_work_is_never_used(tmp_path, wrong):
    project, _original = recognised(tmp_path)
    if wrong == "project":
        project.project_id = "another-project"
    elif wrong == "fingerprint":
        project.generation_metadata["timeline_recognition"] = {**project.generation_metadata["timeline_recognition"], "fingerprint": "剪輯-2"}
    elif wrong == "file":
        (tmp_path / "結果.2byteproj").unlink()
    else:
        project.generation_metadata["recognition_result"]["cue_count"] = 99
    assert recover_caption_sources(project) == 0
    state = project.studio_state[KEY]
    assert state["source_recovery"]["status"] == "unavailable" and state["source_recovery"]["reason"] and not state["instances"]


def test_ordinary_projects_are_left_alone(tmp_path):
    project, _original = recognised(tmp_path)
    project.render_settings.pop("_cue_domain")
    assert recover_caption_sources(project) == 0 and KEY not in project.studio_state
    project.render_settings["_cue_domain"] = "timeline"
    project.generation_metadata.pop("recognition_result")
    assert recover_caption_sources(project) == 0 and "source_recovery" not in project.studio_state[KEY]


def test_where_a_caption_came_from_lists_only_the_clips_it_touches():
    project = SubtitleProject(media=StudioMedia("片.mp4", duration_ms=9000), cues=[StudioCue("a", 1000, 2000, "一", evidence_refs=["e"])])
    project.generation_metadata = {"timeline_recognition": dict(fingerprint="f1", sequence=dict(segments=[dict(id="before", timeline_in_ms=0, timeline_out_ms=1000, source_path="0"), dict(id="in", timeline_in_ms=1000, timeline_out_ms=1500, source_path="1"),
                                                                                                        dict(id="after", timeline_in_ms=2000, timeline_out_ms=3000, source_path="2")])), "recognition_result": dict(job_id="j", result_revision="r")}
    span = source_span(project.cues[0], project)
    assert [part["clip_id"] for part in span["instances"]] == ["in"] and (span["task_fingerprint"], span["job_id"], span["result_revision"], span["evidence_refs"]) == ("f1", "j", "r", ["e"])
    project.generation_metadata = {}
    assert source_span(project.cues[0], project)["instances"] == []
