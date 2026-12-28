"""查證網址要能停、救回的字幕只有真的字幕、貼上的詞表一個不漏，素材放上軌道時不疊到別人。"""
import time
from types import SimpleNamespace

import pytest

from tests.test_a_lock_holds_at_every_other_way_in import project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_a_project_card_brings_back_what_was_lost import folder, many, preview, saved  # noqa: F401  (fixture)
from tests.test_glossary_fixes_only_what_it_can_prove import FOUND, Page, check, names  # noqa: F401  (fixture)
from tests.test_studio_av_placement import app  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, library_project_snapshot, save_autosave


# ---- 查證網址 --------------------------------------------------------------------------------------------

def test_a_page_that_never_ends_is_given_up_when_time_is_over(monkeypatch):
    from twobyteasr.glossary import domain_terms
    clock = [0.0]
    monkeypatch.setattr(domain_terms, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    read = []

    def endless():
        while len(read) < 50:
            read.append(1)
            clock[0] += 1
            yield b"x"
    with pytest.raises(TimeoutError):
        domain_terms._bounded_response_text(SimpleNamespace(headers={}, iter_content=lambda **_o: endless()), deadline=5.0)
    assert len(read) == 5, "時間一到就停，不再多讀一塊"


def test_cancelling_a_check_is_called_cancelled_and_opens_nothing_more():
    from twobyteasr.providers.ai_providers import AIProviderError
    from twobyteasr.providers.provider_input_budget import RetryBudget
    pages, begun = {"https://public.example/a": Page(chunks=FOUND)}, time.monotonic()

    def slow(**_options):
        time.sleep(.6)
        yield b"x"
    pages["https://public.example/a"].iter_content = slow
    with pytest.raises(AIProviderError) as told:   # 網頁還在慢慢傳的時候取消：不等它傳完
        check(pages, budget=RetryBudget(1, total_seconds=30), cancel_check=lambda: time.monotonic() - begun > .1)
    assert told.value.category == "cancelled" and told.value.cleanup_pending
    # 轉址途中取消：後面那一頁不再打開
    stop, moved = [], Page(status=302, headers={"Location": "https://other.example/b"})
    moved.close = lambda: stop.append(1)
    found, web = check({"https://public.example/a": moved, "https://other.example/b": Page(chunks=FOUND)}, "https://public.example/a", cancel_check=lambda: bool(stop))
    assert found == [] and web.asked == ["https://public.example/a"]


def test_a_list_of_addresses_that_cannot_be_read_is_reported():
    from twobyteasr.glossary.domain_terms import verify_term_source_urls
    from twobyteasr.providers.provider_input_budget import RetryBudget

    def broken():
        yield "https://public.example/a"
        raise ValueError("清單讀到一半壞了")
    with pytest.raises(ValueError, match="清單讀到一半"):
        verify_term_source_urls("圣光迪莫", broken(), None, budget=RetryBudget(1, total_seconds=30))


def test_only_real_web_addresses_count_as_search_results():
    from twobyteasr.glossary.domain_terms import _search_result_urls
    rows = [dict(urls=["https://a.example/1", "http://a.example/2", None, 7, "https://b.example"]), dict(urls="https://c.example"), "https://d.example", {}]
    assert _search_result_urls(rows) == ["https://a.example/1", "https://b.example"] and _search_result_urls(None) == []


def test_repeated_names_are_offered_once_with_how_many_lines_say_them():
    from subtitle_core import SpeechSegment
    from twobyteasr.glossary.domain_terms import collect_stable_moss_term_candidates
    made = [SpeechSegment(n + 1, float(n), n + .8, "S01", "", [], moss_text=text) for n, text in enumerate(["水蓝蓝", "水蓝蓝", "水蓝蓝", "迪莫", "迪莫"])]
    rows = {row["term"]: row.get("moss_segment_count") for row in collect_stable_moss_term_candidates(made, glossary=["圣光", "迪莫"])}
    assert rows["水蓝蓝"] == 3 and rows["迪莫"] == 2 and "圣光" in rows
    assert not {"水蓝", "蓝蓝"} & set(rows), "同樣多次的一小截不用另外查一次"


# ---- 救回字幕 --------------------------------------------------------------------------------------------

def test_a_remark_in_the_preview_file_never_becomes_a_caption(folder):  # noqa: F811
    path = saved(folder)
    made = preview(folder, "p", many(2, "真的字幕"), 0)
    made.write_text(made.read_text("utf-8-sig") + "Comment: 0,0:00:05.00,0:00:06.00,default,S01,0,0,0,,製作備註\n", "utf-8-sig")
    assert [cue.text for cue in library_project_snapshot(path, dict(cue_count=2))[0].cues] == ["真的字幕 0", "真的字幕 1"]


def test_of_two_unsaved_copies_with_as_many_lines_the_newer_one_is_used(folder):  # noqa: F811
    import os
    import shutil
    from twobyteasr.projects.studio_project import load_project
    path = saved(folder)
    base = load_project(path)
    for number, word in enumerate(("較舊的字", "較新的字", "最舊的字")):
        base.cues = [StudioCue("a", 0, 900, word), StudioCue("b", 1000, 1900, word)]
        made = save_autosave(base, path)
        kept = made.with_name(f"{number}-{made.name}")
        shutil.copyfile(made, kept)
        made.unlink()
        os.utime(kept, (2_000_000_000 + (100, 200, 50)[number],) * 2)
    assert [cue.text for cue in library_project_snapshot(path, {})[0].cues] == ["較新的字"] * 2


# ---- 詞表 ------------------------------------------------------------------------------------------------

def test_a_word_that_looks_like_the_heading_is_kept_below_the_heading():
    from twobyteasr.glossary.smart_glossary import parse_ai_glossary_tsv
    rows = parse_ai_glossary_tsv("标准词\t分类\t别名\n水蓝蓝\t怪物\t水蓝兰\n术语\t其它\t\n")
    assert [(row.term, row.aliases) for row in rows] == [("水蓝蓝", ("水蓝兰",)), ("术语", ())]


def test_a_word_list_with_a_nameless_entry_gives_the_others(tmp_path):
    import json
    from twobyteasr.glossary.smart_glossary import PastedTextSource
    rows = PastedTextSource().collect("", "角色：\n迪莫、水蓝蓝\n\n# 說明\n技能：")
    assert [(row.term, row.category) for row in rows] == [("迪莫", "character"), ("水蓝蓝", "character")]
    assert json.dumps([row.term for row in rows])


@pytest.mark.parametrize("status, code, begins", [(400, "unavailable", "HTTP 400"), (399, "bad_response", "看不懂"), (200, "bad_response", "看不懂"), (401, "unauthorized", "HTTP 401"),
                                                  (402, "no_balance", "HTTP 402"), (429, "rate_limited", "HTTP 429")])
def test_the_reason_a_word_service_failed_is_named(status, code, begins):
    from twobyteasr.glossary.smart_glossary import classify_ai_error
    problem = ValueError("看不懂的回答")
    problem.diagnostics = dict(http_status=status)
    told = classify_ai_error(problem)
    assert told.code == code and str(told).startswith(begins)


def test_a_pair_without_both_words_is_no_rule():
    from twobyteasr.glossary.terminology import TermResolver, snapshot_from_pairs
    snapshot = snapshot_from_pairs([("水蓝兰", "水蓝蓝"), ("", "迪莫"), ("火绅", ""), (None, None)])
    assert [(row.canonical, row.aliases) for row in snapshot.libraries[0].terms] == [("水蓝蓝", ("水蓝兰",))]
    assert TermResolver(snapshot).resolve("水蓝兰和火绅").text == "水蓝蓝和火绅"


# ---- 放上軌道 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("at, lands", [(0, False), (999, False), (1000, True), (1001, False), (6999, False), (7000, True)])
def test_a_picture_is_never_dropped_on_top_of_another(project, at, lands):  # noqa: F811
    from twobyteasr.timeline.studio_media_pool import apply_placement, create_video_track, placement_plan
    from twobyteasr.projects.studio_project import VideoClip
    lane = create_video_track(project)
    asset = MediaAsset("圖", "圖.png", duration_ms=5000, video_metadata=dict(width=10, height=10))
    project.media_pool.append(asset)
    lane.clips = [VideoClip("先前", asset.asset_id, 0, 1000, 0, 1000), VideoClip("之後", asset.asset_id, 0, 1000, 6000, 7000)]
    plan = placement_plan(project, asset.asset_id, "video", timeline_in_ms=at, video_track_id=lane.id)
    if lands:
        assert plan["video_track_id"] == lane.id and not plan["new_video_track"]
    else:
        assert plan["video_track_id"] != lane.id
    apply_placement(project, plan)
    for track in project.video_tracks:
        rows = sorted(track.clips, key=lambda clip: clip.timeline_in_ms)
        assert all(left.timeline_out_ms <= right.timeline_in_ms for left, right in zip(rows, rows[1:]))


def test_an_emptied_solo_track_is_no_longer_soloed(project):  # noqa: F811
    from twobyteasr.timeline.studio_media_pool import prune_emptied_tracks
    lane = song_lane(project)
    lane.clips = []
    project.studio_state["audio_solo_track_ids"] = [lane.id, "A1"]
    prune_emptied_tracks(project, {lane.id})
    assert lane.id not in [track.id for track in project.audio_tracks] and project.studio_state["audio_solo_track_ids"] == ["A1"]


def test_the_upper_track_is_drawn_last_whatever_order_they_are_stored_in(project):  # noqa: F811
    from twobyteasr.timeline.studio_media_pool import active_video_clips, reorder_video_track, set_video_clip_enabled
    clip = second_track(project).clips[0]
    clip.timeline_in_ms, clip.timeline_out_ms = 0, clip.timeline_out_ms - clip.timeline_in_ms
    order = lambda: [track.id for track, _clip in active_video_clips(project, 500)]
    ranks = {track.id: track.z_index for track in project.video_tracks}
    assert len(order()) >= 2 and order() == sorted(order(), key=ranks.get)
    project.video_tracks.reverse()
    assert order() == sorted(order(), key=ranks.get)
    top = order()[-1]
    reorder_video_track(project, top, 0)
    assert order()[0] == top and [track.z_index for track in project.video_tracks] == list(range(len(project.video_tracks)))
    track, clip = active_video_clips(project, 500)[-1]
    set_video_clip_enabled(project, track.id, clip.id, False)
    assert track.id not in order()


def test_moving_a_clip_with_a_rule_nobody_offers_is_refused(project):  # noqa: F811
    from twobyteasr.timeline.studio_media_pool import reassign_video_clip
    source = next(track for track in project.video_tracks if track.clips)
    before = [(track.id, [clip.id for clip in track.clips]) for track in project.video_tracks]
    with pytest.raises(ValueError, match="collision"):
        reassign_video_clip(project, source.id, source.id, source.clips[0].id, collision_policy="overwrite")
    assert [(track.id, [clip.id for clip in track.clips]) for track in project.video_tracks] == before
