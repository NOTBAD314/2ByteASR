"""Story Cut Plan v1 invariants. These tests use an authoritative, hand-labelled clock."""
from __future__ import annotations

from copy import deepcopy
from itertools import product
from types import SimpleNamespace
import random
import time

import pytest
from jsonschema import Draft202012Validator

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, VideoTrack, AudioTrack
from twobyteasr.timeline.story_solver import (STORY_PLAN_SCHEMA, _Range, _duration_rows, solve_story_plan)


def example(lengths=(2000, 3000, 4000, 5000), gap=1000):
    total = sum(lengths) + gap * (len(lengths) + 1)
    p = SubtitleProject(media=StudioMedia("episode.mp4", duration_ms=total))
    p.validate()
    clip = p.video_tracks[0].clips[0]
    span = dict(clip_id=clip.id, asset_id=clip.asset_id, start_ms=0, end_ms=total,
                source_in_ms=0, source_out_ms=total)
    events, beats, edges, sentences = {}, [], [0, total], []
    at = gap
    for i, length in enumerate(lengths):
        key = f"e{i}"
        events[key] = dict(span, event_id=key, source_in_ms=at, source_out_ms=at + length,
                           start_ms=at, end_ms=at + length, topic=f"topic{i}", tags=[], quote=f"台词 {i}")
        beats.append(dict(event_id=key, role="开场" if not i else "铺垫", why="能认出声音", cause="灯灭了",
                          consequence="找到出口", priority=i % 101, start_ms=at, end_ms=at + length))
        edges += [at, at + length]
        sentences.append((at, at + length))
        at += length + gap
    index = SimpleNamespace(revision="v", by_id=events, spans=[span], cut_points=edges,
                            valleys=(), scene_cuts=(), sentences=sentences, locks=())
    plan = dict(version=1, dossier_revision="v", title="悬疑版", target_ms=sum(lengths),
                hook="e0", must_keep=["e0"], beats=beats)
    return p, index, plan


def solve(entry, **kwargs):
    p, dossier, plan = entry
    return solve_story_plan(p, plan, dossier=dossier, **kwargs)


def refusal(entry, code, **kwargs):
    result = solve(entry, **kwargs)
    assert result["ok"] is False and not result["cuts"]
    issue = result["errors"][0]
    assert issue["code"] == code, issue
    assert issue["path"].startswith("/") and issue["hint"]


def ids(solution):
    assert solution["ok"], solution
    return [cut["event_id"] for cut in solution["cuts"]]


def test_schema_and_tree_are_immutable():
    Draft202012Validator.check_schema(STORY_PLAN_SCHEMA)
    entry = p, index, plan = example()
    before = deepcopy((p.to_dict(), index, plan))
    first = solve(entry)
    assert ids(first) == ["e0", "e1", "e2", "e3"]
    assert first == solve(entry) and before == (p.to_dict(), index, plan)
    assert first["error_percent"] == 0
    for cut, beat in zip(first["cuts"], plan["beats"]):
        assert cut["why"] == beat["why"] and cut["consequence"] == beat["consequence"]
        assert cut["removal_impact"]["lost_ms"] == cut["source_out_ms"] - cut["source_in_ms"]
        assert 0 < cut["audio_fade_ms"] <= cut["fade_ms"] <= 40


@pytest.mark.parametrize("changes", [dict(version=2), dict(version=True), dict(target_ms=100.0),
                                     dict(target_ms=False), dict(target_ms="1000"), dict(must_keep=["e1", "e1"]),
                                     dict(path="evil"), dict(title="\n  "), dict(beats=[]), dict(beats=[{}])])
def test_closed_schema(changes):
    entry = example()
    entry[2].update(changes)
    refusal(entry, "schema")


def test_optional_unselected_beats_are_still_checked():
    entry = p, d, plan = example()
    plan["target_ms"] = 2000
    last = plan["beats"][-1]
    last["source_path"] = "another.mp4"
    refusal(entry, "schema")
    del last["source_path"]
    last["event_id"] = "fictional"
    refusal(entry, "unknown_event")
    last["event_id"] = "e3"
    last["end_ms"] = 100000
    refusal(entry, "invalid_range")
    last["end_ms"] = d.by_id["e3"]["end_ms"] + 1
    refusal(entry, "illegal_edge")
    del last["end_ms"]
    refusal(entry, "schema")


def test_overlapping_subtitles_and_invalid_asset_are_never_cut():
    entry = p, d, plan = example()
    d.sentences.append((200, 1001))
    refusal(entry, "illegal_edge")
    d.sentences.pop()
    d.by_id["e0"]["source_in_ms"] = 1
    refusal(entry, "source_mismatch")
    d.by_id["e0"]["source_in_ms"] = 1000
    p.media_pool[0].duration_ms -= 1
    refusal(entry, "invalid_source")
    p.media_pool[0].duration_ms += 1
    p.video_tracks[0].clips[0].playback_rate = 2
    refusal(entry, "unsupported_clip")


def test_exact_one_percent_inclusive_without_float_rounding():
    entry = example((1010,))
    entry[2]["target_ms"] = 1000
    assert solve(entry)["error_percent"] == 1
    entry = example((1011,))
    entry[2]["target_ms"] = 1000
    refusal(entry, "duration")
    entry = example((990,))
    entry[2]["target_ms"] = 1000
    assert ids(solve(entry)) == ["e0"]


def test_high_priority_does_not_starve_required_rows_or_exact_duration():
    entry = p, d, plan = example((1000, 8000, 4000, 2000, 3000))
    plan.update(target_ms=10000, must_keep=["e4"])
    plan["beats"][1]["priority"] = 100
    assert ids(solve(entry)) == ["e0", "e2", "e3", "e4"]
    plan["must_keep"].append("e1")
    refusal(entry, "duration")
    plan["must_keep"].append("ghost")
    refusal(entry, "missing_required")


def test_same_scare_and_themes_form_choice_groups():
    entry = p, d, plan = example((1000,) * 6)
    plan.update(target_ms=4000, unique_themes=["密室"])
    plan["beats"][1]["scare"] = "Door"
    plan["beats"][2]["scare"] = " ｄｏｏｒ "
    d.by_id["e3"]["topic"] = "密室"
    plan["beats"][4]["theme"] = "密室"
    plan["beats"].append(deepcopy(plan["beats"][4]))
    solution = solve(entry)
    assert ids(solution) == ["e0", "e2", "e4", "e5"]
    assert solution["warnings"][0]["code"] == "duplicate_event"
    plan["must_keep"] = ["e1", "e2"]
    refusal(entry, "required_repeat")
    plan["must_keep"] = []
    plan["beats"][-1]["why"] = "不同"
    refusal(entry, "ambiguous_duplicate")


def test_dependencies_closed_transitively_and_dangling_rows_rejected():
    entry = p, d, plan = example((1000,) * 5)
    plan.update(target_ms=3000, must_keep=["e3"])
    plan["beats"][3]["requires"] = ["e1"]
    plan["beats"][1]["requires"] = ["e0"]
    answer = solve(entry)
    assert ids(answer) == ["e0", "e1", "e3"]
    assert answer["cuts"][1]["removal_impact"]["breaks"] == ["e3"]
    plan["beats"][1]["requires"] = ["e3"]
    refusal(entry, "causal_order")
    plan["beats"][1]["requires"] = ["ghost"]
    refusal(entry, "causal_order")
    plan["hook"] = "e2"
    refusal(entry, "hook_order")


def test_two_events_cannot_replay_same_source():
    entry = p, d, plan = example((1000,) * 4)
    d.cut_points.extend([4250, 4750])
    plan["beats"][1]["end_ms"] = 4750
    plan["beats"][2]["start_ms"] = 4250
    plan.update(target_ms=5500, must_keep=["e1", "e2"])
    refusal(entry, "overlap")
    plan.update(target_ms=3750, must_keep=["e1"])
    assert ids(solve(entry)) == ["e0", "e1", "e3"]
    plan["beats"][1]["end_ms"] = plan["beats"][2]["end_ms"]
    plan.update(target_ms=5000)
    refusal(entry, "invalid_range")


def test_lock_across_redraft_cannot_move_or_change_a_fade_or_cause():
    entry = p, d, plan = example((1000,) * 8)
    plan["locked_event_ids"] = ["e1", "e4", "e7"]
    old = solve(entry)
    locked = [c for c in old["cuts"] if c["locked"]]
    assert len(locked) == 3
    plan["redraft"] = {"draft_id": "a", "revision": "b"}
    refusal(entry, "missing_parent")
    beats = plan["beats"]
    beats[2], beats[3] = beats[3], beats[2]
    after = solve(entry, locked=locked)
    assert ids(after)[2:4] == ["e3", "e2"]
    assert locked == [c for c in after["cuts"] if c["locked"]]
    beats[1]["why"] = "覆盖"
    refusal(entry, "locked_change", locked=locked)
    beats[1]["why"] = locked[0]["why"]
    beats[4], beats[7] = beats[7], beats[4]
    refusal(entry, "lock_order", locked=locked)
    beats[4], beats[7] = beats[7], beats[4]
    del beats[2]
    refusal(entry, "duration", locked=locked)


def test_program_and_linked_locks_and_independent_tail():
    entry = p, d, plan = example()
    p.video_tracks[0].locked = True
    refusal(entry, "protected_track")
    p.video_tracks[0].locked = False
    p.audio_tracks[0].locked = True
    refusal(entry, "protected_track")
    p.audio_tracks[0].locked = False
    tail = deepcopy(p.video_tracks[0].clips[0])
    tail.id = "other"
    p.video_tracks.append(VideoTrack("V2", "overlay", [tail], locked=True))
    refusal(entry, "protected_tail")
    tail.source_out_ms = tail.timeline_out_ms = 2000
    p.audio_tracks.append(AudioTrack("A2", "mix", locked=True))
    before = deepcopy((p.video_tracks, p.audio_tracks))
    assert solve(entry)["ok"]
    assert before == (p.video_tracks, p.audio_tracks)
    plan["dossier_revision"] = "old"
    refusal(entry, "stale_dossier")


def test_snapping_and_real_j_l_handles_or_report_fallback():
    entry = p, d, plan = example((2000, 3000, 4000))
    for beat in plan["beats"]:
        del beat["start_ms"], beat["end_ms"]
    d.cut_points += [900, 3200, 3800, 7200, 7800, 12100]
    d.valleys = (900, 3200, 3800, 7200)
    d.scene_cuts = (7800, 12100)
    plan["beats"][1]["transition"] = "J"
    plan["beats"][2]["transition"] = "L"
    plan["target_ms"] = 10000
    solution = solve(entry)
    assert solution["ok"], solution
    a, b, c = solution["cuts"]
    assert a["edge_evidence"] == ["silence", "silence"]
    assert c["edge_evidence"] == ["scene", "scene"]
    assert a["audio_timeline_out_ms"] == b["audio_timeline_in_ms"] < a["timeline_out_ms"]
    assert b["audio_timeline_out_ms"] == c["audio_timeline_in_ms"] > b["timeline_out_ms"]
    assert [r["transition"] for r in (a, b, c)] == ["cut", "J", "L"]
    p.audio_tracks[0].muted = True
    muted = solve(entry)
    assert all(c["transition"] == "cut" for c in muted["cuts"])
    assert len(muted["warnings"]) == 2


def test_exact_duration_bitset_agrees_with_exhaustive_search():
    rng = random.Random(17)
    for _ in range(110):
        choices = [[rng.randint(1, 13) * 20 for _ in range(2)] for _ in range(rng.randint(2, 6))]
        groups = [(bool(i % 2), [(SimpleNamespace(id=i), _Range(0, v)) for v in row])
                  for i, row in enumerate(choices)]
        actual = _duration_rows(groups, 250, 390, 410)
        all_totals = {sum(row) for row in product(*[([0] if i % 2 else []) + opts
                                                   for i, opts in enumerate(choices)])}
        good = [t for t in all_totals if 250 <= t <= 410]
        if not good:
            assert actual is None
        else:
            assert sum(s.length for s in actual.values()) == min(good, key=lambda t: (abs(t-390), t))


def test_250_events_with_irregular_lengths_and_ten_thousand_sentences():
    entry = p, d, plan = example([10001 + (i * 547) % 9503 for i in range(250)])
    d.sentences = [(a + j * 200, a + j * 200 + 130) for a, b in d.sentences for j in range(40)]
    plan["target_ms"] = 1_800_000
    start = time.perf_counter()
    result = solve(entry)
    elapsed = time.perf_counter() - start
    assert result["ok"] and result["error_percent"] <= 1 and elapsed < 5
    print(f"250 events · 10k cues · {len(result['cuts'])} cuts · {elapsed:.4f} s")


def test_spare_tolerance_can_buy_real_split_without_cutting_a_word():
    entry = p, d, plan = example((20000, 20000, 20000))
    for beat in plan["beats"]:
        del beat["start_ms"], beat["end_ms"]
    d.valleys = (21120, 42880)
    d.cut_points.extend(d.valleys)
    plan["beats"][1]["transition"] = "J"
    plan["beats"][2]["transition"] = "L"
    result = solve(entry)
    assert result["ok"]
    assert result["duration_ms"] == 60240
    assert [c["transition"] for c in result["cuts"]] == ["cut", "J", "L"]
    assert result["cuts"][0]["audio_out_ms"] == 21000
    assert result["cuts"][2]["audio_in_ms"] == 43000


def test_short_last_picture_falls_back_without_invalid_audio():
    entry = p, d, plan = example((1000, 40))
    plan["beats"][1]["transition"] = "L"
    result = solve(entry)
    assert result["ok"] and result["warnings"][0]["code"] == "no_audio_handle"


def test_context_cannot_hide_an_excluded_scare_and_locked_ranges_are_checked_before_reuse():
    entry = p, d, plan = example((1000,) * 3)
    plan["beats"][0]["end_ms"] = 4000
    plan["beats"][1]["scare"] = plan["beats"][2]["scare"] = "door"
    plan["target_ms"] = 4000
    refusal(entry, "invalid_range")
    entry = example()
    old = solve(entry)
    entry[2]["beats"][0]["start_ms"] = 999999
    refusal(entry, "locked_change", locked=old["cuts"][:1])


def test_adjacent_source_audio_handles_cannot_repeat_when_picture_order_is_reversed():
    entry = p, d, plan = example((1000,) * 3)
    d.cut_points.extend([2500, 6200])
    beats = plan["beats"]
    beats[0]["end_ms"] = 2500
    beats[1].update(start_ms=2500, transition="J")
    beats[2].update(end_ms=6200)
    plan.update(beats=beats[::-1], hook="e2", target_ms=4200)
    answer = solve(entry)
    assert ids(answer) == ["e2", "e1", "e0"]
    assert answer["cuts"][1]["transition"] == "cut"
    assert answer["warnings"][0]["code"] == "no_audio_handle"


def test_impossible_high_priority_cannot_lend_its_rank_to_a_low_priority_alternative():
    entry = p, d, plan = example((1000, 7000, 3000, 3000))
    plan.update(target_ms=4000)
    for b, priority in zip(plan["beats"], [1, 100, 1, 95]):
        b["priority"] = priority
    plan["beats"][1]["scare"] = plan["beats"][2]["scare"] = "door"
    assert ids(solve(entry)) == ["e0", "e3"]


def test_redraft_tries_secondary_range_when_equal_length_would_break_locked_audio():
    entry = p, d, plan = example((20000, 20000))
    for beat in plan["beats"]:
        del beat["start_ms"], beat["end_ms"]
    d.valleys = (880, 21120)
    d.cut_points.extend(d.valleys)
    plan["beats"][1]["transition"] = "J"
    original = solve(entry)
    assert original["cuts"][1]["audio_in_ms"] == 21880
    plan.update(redraft=dict(draft_id="a", revision="b"), locked_event_ids=["e1"])
    after = solve(entry, locked=original["cuts"][1:])
    assert after["ok"], after
    assert after["cuts"][0]["end_ms"] == 21120
    assert after["cuts"][1]["audio_in_ms"] == 21880


def test_same_recording_cannot_enter_twice_under_different_media_ids():
    entry = p, d, plan = example()
    alias = deepcopy(p.media_pool[0])
    alias.asset_id = "second-id"
    p.media_pool.append(alias)
    refusal(entry, "ambiguous_source")


def test_same_acoustic_scare_topic_is_deduplicated_even_without_a_model_label():
    entry = p, d, plan = example((2000,) * 3)
    d.by_id["e1"].update(tags=["scream"], topic="敲门")
    d.by_id["e2"].update(tags=["惊吓"], topic="敲门")
    plan["target_ms"] = 4000
    assert ids(solve(entry)) == ["e0", "e2"]
    plan["must_keep"] = ["e1", "e2"]
    refusal(entry, "required_repeat")
