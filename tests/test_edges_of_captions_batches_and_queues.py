"""最後一格的字幕、鎖定的時間、送出的批次大小、編輯到一半的匯出、排隊的匯出工作：邊界上的那一個也要對。"""
import random
from types import SimpleNamespace

import pytest

from subtitle_core import SpeechSegment, SubtitleCue, content_only, repair_overlong_cues_from_source
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.exports.smart_gop import GopUnavailable, runs
from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderJob, RenderQueueStore, RenderSettings
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.recognition.cue_evidence_slice import _snap_to_caption
from twobyteasr.recognition.processing_recovery import _pending_grouping
from twobyteasr.subtitle_rules.correction import split_boundary_cohesion_term, split_items_for_api
from twobyteasr.subtitle_rules.timing import reserve_last_display_frame


# ---- 影片最後一格 --------------------------------------------------------------------------------------------------

def after_last_frame(rows, seconds=10., fps=25):
    cues = [SubtitleCue(number, start, end, f"第{number}句") for number, (start, end) in enumerate(rows, 1)]
    reserve_last_display_frame(cues, seconds, fps)
    return [(round(cue.start, 4), round(cue.end, 4)) for cue in cues]


@pytest.mark.parametrize("rows, expected", [
    ([(9.97, 10.)], [(9.96, 10.)]),                                                     # 比最後一格還晚開始：提前到最後一格，才看得到
    ([(9., 9.97), (9.97, 10.)], [(9., 9.96), (9.96, 10.)]),                             # 前一句剛好接著：跟著讓出最後一格
    ([(9., 9.965), (9.97, 10.)], [(9., 9.96), (9.96, 10.)]),
    ([(9., 9.98), (9.97, 10.)], [(9., 9.98), (9.96, 10.)]),                             # 兩人真的同時說話：不切掉前一句
    ([(9., 9.96), (9.97, 10.)], [(9., 9.96), (9.96, 10.)]),
    ([(9.96, 10.)], [(9.96, 10.)]), ([(9., 9.98)], [(9., 9.98)]),                       # 沒有這種句子就什麼都不動
    ([(10., 10.4)], [(10., 10.4)]),                                                     # 整句在影片之外：不是這裡要處理的
    ([(9., 9.98), (10., 10.4)], [(9., 9.98), (10., 10.4)]),
    ([(9.97, 10.), (10., 10.4)], [(9.96, 10.), (10., 10.4)]),
])
def test_a_reply_inside_the_last_picture_is_still_shown(rows, expected):
    assert after_last_frame(rows) == expected


def test_without_a_known_length_no_caption_is_moved():
    assert after_last_frame([(9.97, 10.)], seconds=0) == after_last_frame([(9.97, 10.)], seconds=None) == [(9.97, 10.)]


# ---- 鎖定的時間 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cue_locked, source_locked", [(False, False), (True, False), (False, True), (True, True)])
def test_a_locked_time_stays_locked_when_a_long_line_is_divided(cue_locked, source_locked):
    segments = [SpeechSegment(1, 33.8, 34.8, "七轮的十", .9, [], speaker="S02"), SpeechSegment(2, 50.2, 50.6, "来了", .9, [], speaker="S02")]
    segments[1].timing_locked = source_locked
    cue = SubtitleCue(1, 33.8, 50.6, "七轮的十来了", speaker="S02")
    cue.timing_locked = cue_locked
    first, second = repair_overlong_cues_from_source([cue], segments)
    assert [first.text, second.text] == ["七轮的十", "来了"] and [content_only(first.text), first.start] == ["七轮的十", 33.8]
    assert (bool(first.timing_locked), bool(second.timing_locked)) == (cue_locked, cue_locked or source_locked)


# ---- 送給 AI 的批次 ------------------------------------------------------------------------------------------------

def test_a_batch_never_grows_past_its_limit_even_after_keeping_a_word_together():
    """一個詞剛好被兩批切開時，前半移到下一批；移過去的字也要算進下一批的長度。"""
    from twobyteasr.subtitle_rules import correction
    term = next(term for term in sorted(correction.BOUNDARY_COHESION_TERMS) if len(correction.content_exact(term)) >= 2)
    left, right = "字" * 20 + term[:1], term[1:] + "字" * 20
    assert split_boundary_cohesion_term(left, right)
    carried = 0
    for seed in range(40):
        rng = random.Random(seed)
        items = [SimpleNamespace(number=number, text=rng.choice([left, right, "字" * rng.randrange(1, 60)])) for number in range(60)]
        batches = split_items_for_api(items, max_cues=8, max_chars=400)
        assert [item.number for batch in batches for item in batch] == list(range(60))
        for batch, after in zip(batches, batches[1:] + [[]]):
            assert 0 < len(batch) <= 9 and (len(batch) == 1 or sum(len(item.text) + 32 for item in batch) <= 400)
            if after and split_boundary_cohesion_term(batch[-1].text, after[0].text):
                assert len(batch) == 1
            carried += bool(after) and len(after) > 1 and bool(split_boundary_cohesion_term(after[0].text, after[1].text))
    assert carried > 20


# ---- 匯出 --------------------------------------------------------------------------------------------------------

def test_an_export_never_starts_from_a_half_finished_edit():
    project = SubtitleProject(media=StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "一"), StudioCue("b", 2000, 3000, "二")])
    project.validate()
    runtime = state_for(project)
    with pytest.raises(RuntimeError, match="编辑事务"):
        with runtime.transaction(project, action_id="改字", dirty=DirtyDomain.CUE_CONTENT, affected_cue_ids={"a"}):
            project.cues[0].text = "改到一半"
            export_project_snapshot(project)
    project.cues[0].text = "一"
    assert [cue.text for cue in export_project_snapshot(project).cues] == ["一", "二"]


@pytest.mark.parametrize("first, stop, expected", [
    (0, 90, [(0, 90, 0)]), (10, 80, [(0, 20, None), (20, 50, 30), (50, 70, None)]), (30, 60, [(0, 30, 30)]), (30, 61, [(0, 30, 30), (30, 31, None)]),
    (0, 91, None), (-1, 60, None), (5, 5, None), (60, 5, None), (31, 59, None)])
def test_only_complete_groups_of_pictures_are_copied(first, stop, expected):
    """直接複製的一定是完整的一組畫面，頭尾重新編碼；範圍不存在或沒有完整的一組就改用一般匯出。"""
    if expected is None:
        with pytest.raises(GopUnavailable):
            runs([0, 30, 60, 90], first, stop)
    else:
        assert [(row.first, row.stop, row.source) for row in runs([0, 30, 60, 90], first, stop)] == expected


def test_a_queued_export_without_its_own_name_gets_one(tmp_path):
    """舊的佇列檔可能沒有編號：讀回來每件都要有不同的編號，不然取消一件會取消另一件。"""
    import json
    store = RenderQueueStore(tmp_path / "queue.json")
    job = RenderJob(media_path="a.mp4", ass_path="a.ass", output_path="o.mp4", settings=RenderSettings())
    rows = [QueuedRenderJob(id=f"j{n}", job=job).to_dict() for n in range(3)]
    for row in rows[1:]:
        row.pop("id")
    store.path.write_text(json.dumps(dict(schema_version=json.loads(_empty(store))["schema_version"], jobs=rows), ensure_ascii=False), "utf-8")
    names = [item.id for item in store.load()]
    assert names[0] == "j0" and len(set(names)) == 3 and all(name and name != "None" for name in names)


def _empty(store):
    store.save([])
    return store.path.read_text("utf-8")


# ---- 哪一句屬於哪一段 ------------------------------------------------------------------------------------------------

def test_unfinished_line_breaks_are_listed_in_the_order_they_are_spoken():
    project = SubtitleProject(media=StudioMedia("a.mp4", duration_ms=90_000), cues=[StudioCue(key, start, start + 900, "字") for key, start in (("z", 1000), ("a", 5000), ("m", 3000), ("x", 9000))])
    spans = {key: dict(origin="local", parts=[dict(source_id=source)]) for key, source in (("z", 1), ("a", 2), ("m", 1), ("x", 9))}
    spans["m"]["parts"].append(dict(source_id=2))
    project.generation_metadata.update(grouping_pending=[dict(batch_id="b1", source_segment_ids=[1, 2]), "壞掉的一筆", dict(batch_id="b2", source_segment_ids=[7])], segmentation_source_spans=dict(cues=spans))
    assert [(batch, ids) for batch, ids, _why in _pending_grouping(project, {})] == [("b1", ["z", "m", "a"])]
    spans["z"]["origin"] = "ai_accepted"
    assert [(batch, ids) for batch, ids, _why in _pending_grouping(project, {})] == [("b1", ["m", "a"])]


@pytest.mark.parametrize("caption, start, end, expected", [
    ("talk to you", 5, 12, "talk to you"), ("talk to", 0, 9, "talk to"), ("", 5, 12, None), ("...", 5, 12, None), ("different words here", 5, 12, None), ("so now", 0, 60, None)])
def test_a_slice_moves_to_the_words_of_its_caption_only_when_they_are_there(caption, start, end, expected):
    heard = "we talk to you today and then we go"
    a, b = _snap_to_caption(heard, start, end, caption)
    assert (heard[a:b] == expected) if expected else (a, b) == (start, end)
