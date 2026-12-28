"""合併、貼上、重新排隊、放進空位：做完之後該有的一樣不少，也不會放錯地方。"""
import copy
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再詞庫模組
from tests.test_studio_av_placement import _asset, app, project  # noqa: F401  (fixture)
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
from twobyteasr.glossary.multilingual_terms import concept, is_confirmed, locale, merge_concepts
from twobyteasr.glossary.smart_glossary import CATEGORY_LABELS, PastedTextSource, parse_ai_glossary_tsv
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.clip_time_mapper import ClipTiming, project_to_source, source_to_project
from twobyteasr.timeline.cut_compile import transcript_table
from twobyteasr.timeline.studio_media_pool import add_video_clip, apply_placement, create_video_track, placement_plan
from twobyteasr.timeline.studio_timing import merge_neighbor_allowed

ZH = locale("zh")


def term(name, language="zh", **fields):
    row = concept(name, language, category=fields.pop("category", "角色"))
    row["names"][locale(language)].update(fields)
    return row


@pytest.mark.parametrize("choice", ["current", "incoming"])
def test_merging_two_terms_keeps_everything_known_about_both(choice):
    """兩個詞條合成一個：兩邊記過的誤聽、誤譯、別名、來源、候選與分類都要留下，落選的名稱變成別名。"""
    first = term("雷电将军", aliases=["雷神"], mishearings=["雷店将军"], mistranslations=["Thunder"], sources=[{"id": 1}])
    second = term("雷電將軍", aliases=["影"], mishearings=["雷店将军", "类电将军"], mistranslations=["Shogun"], sources=[{"id": 2}], category="人物")
    second["names"]["ja"] = copy.deepcopy(term("雷電将軍", "ja")["names"]["ja"])
    second["candidates"] = {"en": [{"name": "Raiden Shogun"}]}
    for row, mark in ((first, "甲"), (second, "乙")):
        row.update(legacy_keys=[["誤" + mark, "正" + mark]], legacy_records=[{"from": "誤" + mark}], linked_ids=["更早的" + mark])
    second["description"] = "稻妻的雷神"
    before = copy.deepcopy((first, second))
    with pytest.raises(ValueError, match="请选择同语言标准名称"):
        merge_concepts(first, second)
    merged = merge_concepts(first, second, {ZH: choice})
    assert (first, second) == before, "原來的兩個詞條不動"
    name = merged["names"][ZH]
    kept, dropped = ("雷电将军", "雷電將軍") if choice == "current" else ("雷電將軍", "雷电将军")
    assert name["name"] == kept and set(name["aliases"]) == {"雷神", "影", dropped}
    assert sorted(name["mishearings"]) == sorted(["雷店将军", "类电将军"])
    assert set(name["mistranslations"]) == {"Thunder", "Shogun"}
    assert sorted(row["id"] for row in name["sources"]) == [1, 2]
    assert merged["names"]["ja"]["name"] == "雷電将軍"
    assert merged["candidates"]["en"] == [{"name": "Raiden Shogun"}]
    assert set(merged["categories"]) >= {"角色", "人物"}
    assert set(merged["linked_ids"]) == {second["id"], "更早的甲", "更早的乙"}, "之後仍找得到是由誰合成的"
    assert merged["legacy_keys"] == [["誤甲", "正甲"], ["誤乙", "正乙"]] and [row["from"] for row in merged["legacy_records"]] == ["誤甲", "誤乙"]
    assert "稻妻的雷神" in merged["description"]


def test_a_confirmation_only_counts_for_the_same_name():
    """「已確認」不能因為合併就轉給另一個寫法。"""
    sure = lambda name: term(name, status="confirmed", confirmed=True)
    guess = lambda name: term(name, status="candidate", confirmed=False)
    assert not is_confirmed(guess("禁区")["names"][ZH])
    assert is_confirmed(merge_concepts(guess("禁区"), sure("禁区"))["names"][ZH])
    assert not is_confirmed(merge_concepts(guess("禁区"), sure("进区"), {ZH: "current"})["names"][ZH])


def test_a_merged_term_is_still_protected_and_described_once():
    """任一邊是使用者改過的，合併後就仍然算使用者的；說明兩邊都留，相同的不重複。"""
    for first, second in ((True, False), (False, True), (False, False)):
        merged = merge_concepts(term("禁区", user_modified=first), term("禁区", user_modified=second))
        assert merged["names"][ZH]["user_modified"] is (first or second)
    described = lambda text: {**term("禁区"), "description": text}
    for first, second, expected in (("地图", "关卡", "地图\n关卡"), ("地图", "地图", "地图"), ("地图", "", "地图"), ("", "关卡", "关卡"), ("", "", "")):
        assert merge_concepts(described(first), described(second))["description"] == expected


@pytest.mark.parametrize("key", CATEGORY_LABELS)
def test_every_category_shown_on_screen_is_understood_when_it_comes_back(key):
    """畫面上每一種分類名稱，貼回來都要認得。"""
    row, = parse_ai_glossary_tsv(f"某某甲\t{CATEGORY_LABELS[key]}\t")
    assert (row.term, row.category) == ("某某甲", key)


LOST = pytest.mark.xfail(strict=True, reason="已知缺陷：括號裡的分類只認畫面上的全名，簡稱一律變成「其它」")


@pytest.mark.parametrize("label", ["角色", "技能", "物品", "地点", "阵营", "机制", "任务", "其它",
                                   *(pytest.param(label, marks=LOST) for label in ("武器", "装备", "怪物", "敌人", "常用"))])
def test_a_pasted_term_has_the_same_category_however_it_is_written(label):
    """「某某甲（武器）」與「武器：某某甲」說的是同一件事。"""
    (behind,), (before,) = (PastedTextSource().collect("", text) for text in (f"某某甲（{label}）", f"{label}：某某甲"))
    assert behind.term == before.term == "某某甲"
    assert behind.category == before.category


def test_an_export_queued_again_is_still_queued_after_a_crash(tmp_path):
    """失敗的匯出按了「重試」，還沒輪到它程式就沒了：重開之後它仍在排隊，不是停在失敗。"""
    release, started = threading.Event(), threading.Event()

    def runner(_ffmpeg, job, **_options):
        if job.output_path.endswith("bad.mp4"):
            raise RuntimeError("encoder failed")
        started.set()
        release.wait(10)

    store = RenderQueueStore(tmp_path / "queue.json")
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=store, runner=runner)
    try:
        make = lambda name: RenderJob(str(tmp_path / "in.mp4"), "", str(tmp_path / name), RenderSettings(encoder="libx264"))
        bad = queue.enqueue(make("bad.mp4"))
        queue.enqueue(make("long.mp4"))
        assert started.wait(10)
        saved = lambda: {job.id: (job.status, job.error) for job in store.load()}[bad.id]
        assert saved() == ("Failed", "encoder failed")
        assert queue.retry(bad.id)
        assert saved() == ("Queued", "")
        assert not queue.retry(bad.id), "已經在排隊的不能再重試一次"
    finally:
        release.set()
        queue.stop(timeout=5)


@pytest.mark.parametrize("part", ["both", "video"])
def test_a_dropped_source_never_lands_on_top_of_another(project, part):
    """放素材時（整段或只放畫面），那段時間只要有任何一段佔著（包括最後一段），就換一條軌道。"""
    clip = _asset(project, "clip.mp4")
    track = create_video_track(project)
    for start in (10000, 20000):
        add_video_clip(project, track.id, clip, timeline_in_ms=start)
    for start in (6000, 12000, 16000, 22000):
        plan = placement_plan(project, clip, part, timeline_in_ms=start, video_track_id=track.id)
        assert plan["video_track_id"] != track.id, start
    for start in (5000, 15000, 25000):
        assert placement_plan(project, clip, part, timeline_in_ms=start, video_track_id=track.id)["video_track_id"] == track.id, start
    apply_placement(project, placement_plan(project, clip, part, timeline_in_ms=22000, video_track_id=track.id))
    for row in project.video_tracks:
        spans = sorted((item.timeline_in_ms, item.timeline_out_ms) for item in row.clips)
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


def test_who_may_be_merged_with_whom():
    """同一個人的兩句可以合併，重疊也行；兩個人同時在講的不行，前後接著講的可以。"""
    cue = lambda start, end, speaker: StudioCue("x", start, end, "字", speaker)
    anchor = cue(1000, 3000, "S0")
    assert merge_neighbor_allowed(anchor, cue(2500, 4000, "S0"))
    assert not merge_neighbor_allowed(anchor, cue(2500, 4000, "S1"))
    assert merge_neighbor_allowed(anchor, cue(3000, 4000, "S1"))


def test_the_transcript_reads_in_the_order_it_is_spoken():
    """交給粗剪看的字幕表依時間排，不依工程裡的存放順序。"""
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[
        StudioCue("late", 6000, 7000, "第三句"), StudioCue("first", 0, 1000, "第一句"), StudioCue("middle", 3000, 4000, "第二句")])
    rows = [line.split("\t") for line in transcript_table(p).splitlines()[1:]]
    assert [(row[0], row[-1]) for row in rows] == [("first", "第一句"), ("middle", "第二句"), ("late", "第三句")]


@pytest.mark.parametrize("rate", [1., .5, 2.])
def test_a_moment_the_clip_does_not_show_has_no_place_on_the_timeline(rate):
    clip = ClipTiming(source_in_ms=10_000, source_out_ms=20_000, timeline_in_ms=50_000, timeline_out_ms=50_000 + int(10_000 / rate), playback_rate=rate)
    for outside in (0, 9_000, 9_999, 20_001, 21_000, 30_000):
        assert source_to_project(clip, outside) is None, outside
    for inside in range(10_000, 20_000, 500):
        assert abs(project_to_source(clip, source_to_project(clip, inside)) - inside) <= max(1, rate)
