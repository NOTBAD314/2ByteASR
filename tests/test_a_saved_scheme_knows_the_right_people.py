"""常用方案跨集記住說話人、字幕顏色、斷句習慣：不能把甲認成乙，沒把握時要請使用者確認，使用者沒勾的不能存。"""
import copy
import math
import random

import pytest

from twobyteasr.projects.series_store import (DEFAULT_PIPELINE, CastMember, SeriesRecord, SeriesStore, VoiceprintObservation, has_saved_style,
                                              is_unused_profile_copy, last_useful_series, series_has_assets)


def unit(values):
    size = math.sqrt(sum(v * v for v in values))
    return [v / size for v in values]


def near(voice, likeness, side):
    """和 ``voice`` 的相似度剛好是 ``likeness`` 的聲音；``side`` 是往哪個無關的方向偏。"""
    other = [0.] * len(voice)
    other[side] = 1.
    return [likeness * v + math.sqrt(1 - likeness ** 2) * o for v, o in zip(voice, other)]


def basis(n, size=12):
    return [1. if i == n else 0. for i in range(size)]


def heard(label, whole, seconds=20., half_a=None, half_b=None, **more):
    return VoiceprintObservation(label, whole, half_a or whole, half_b or whole, seconds, **more)


@pytest.fixture
def store(tmp_path):
    return SeriesStore(tmp_path / "series")


def scheme(store, *names):
    record = store.create("節目")
    record.cast = [CastMember(f"m{n}", name) for n, name in enumerate(names)]
    store.save(record)
    return record.id


def test_a_clear_voice_is_named_and_a_guest_is_not(store):
    show = scheme(store, "甲", "乙", "丙")
    for n in range(3):
        store.enroll_voiceprint(show, f"m{n}", heard("?", basis(n)))
    found = store.match_episode_speakers(show, [heard("S00", near(basis(1), .9, 9)), heard("S01", near(basis(0), .8, 8)), heard("S02", basis(7))])
    assert [(m.label, m.tier, m.cast_name, m.cast_id) for m in found] == [("S00", "automatic", "乙", "m1"), ("S01", "automatic", "甲", "m0"), ("S02", "new", "", "")]
    assert found[0].whole_score == pytest.approx(.9, abs=1e-3) and found[0].margin == pytest.approx(.9, abs=1e-3)
    assert [c["cast_name"] for c in found[0].candidates][0] == "乙" and len(found[0].candidates) == 3


@pytest.mark.parametrize("likeness,seconds,tier", [(.65, 6., "automatic"), (.649, 6., "review"), (.65, 5.99, "review"), (.9, 5.99, "review"), (.9, 4., "review"),
                                                   (.9, 3.99, "new"), (.45, 20., "review"), (.44, 20., "new")])
def test_how_sure_it_must_be(store, likeness, seconds, tier):
    show = scheme(store, "甲")
    store.enroll_voiceprint(show, "m0", heard("?", basis(0)))
    found, = store.match_episode_speakers(show, [heard("S00", near(basis(0), likeness + 1e-9, 5), seconds)])
    assert found.tier == tier and (found.cast_name == "甲") is (tier != "new")


def test_half_the_speech_not_matching_is_only_a_suggestion(store):
    """整段平均起來很像，但其中一半不像：可能中間換了人。"""
    show = scheme(store, "甲")
    store.enroll_voiceprint(show, "m0", heard("?", basis(0)))
    whole = near(basis(0), .9, 5)
    for half, tier in ((.61, "automatic"), (.59, "review"), (.41, "review"), (.39, "new")):
        for halves in ((basis(0), near(basis(0), half, 6)), (near(basis(0), half, 6), basis(0))):
            if half >= .45:
                found, = store.match_episode_speakers(show, [heard("S00", whole, half_a=halves[0], half_b=halves[1])])
                assert found.tier == tier, half
            else:
                found, = store.match_episode_speakers(show, [heard("S00", whole, half_a=near(basis(0), half, 6), half_b=near(basis(0), half, 6))])
                assert found.tier == tier, half
    mixed, = store.match_episode_speakers(show, [heard("S00", whole, half_a=basis(0), half_b=near(basis(0), .44, 6))])
    assert mixed.tier == "review" and mixed.cast_name == "", "前後兩半不像同一個人，不能提名字"


@pytest.mark.parametrize("gap,tier", [(.079, "review"), (.081, "automatic")])
def test_two_similar_members_need_a_clear_winner(store, gap, tier):
    show = scheme(store, "甲", "乙")
    voice = basis(0)
    store.enroll_voiceprint(show, "m0", heard("?", near(voice, .9, 3)))
    store.enroll_voiceprint(show, "m1", heard("?", near(voice, .9 - gap, 4)))
    found, = store.match_episode_speakers(show, [heard("S00", voice)])
    assert (found.tier, found.cast_name) == (tier, "甲") and found.margin == pytest.approx(gap, abs=2e-4)


def test_two_people_are_never_both_named_the_same(store):
    show = scheme(store, "甲", "乙")
    store.enroll_voiceprint(show, "m0", heard("?", basis(0)))
    store.enroll_voiceprint(show, "m1", heard("?", basis(1)))
    found = store.match_episode_speakers(show, [heard("S00", near(basis(0), .9, 5)), heard("S01", near(basis(0), .85, 6)), heard("S02", near(basis(1), .9, 7)),
                                                heard("S03", near(basis(0), .5, 8))])
    assert [(m.tier, m.cast_name) for m in found] == [("review", "甲"), ("review", "甲"), ("automatic", "乙"), ("review", "甲")]


def test_unusable_records_are_never_compared(store):
    show = scheme(store, "甲", "乙")
    assert [m.tier for m in store.match_episode_speakers(show, [heard("S00", basis(0))])] == ["unavailable"]
    assert [m.tier for m in store.match_episode_speakers("nothing", [heard("S00", basis(0)), heard("S01", basis(1))])] == ["unavailable"] * 2
    store.enroll_voiceprint(show, "m0", heard("?", basis(0), embedding_version="old"))
    store.enroll_voiceprint(show, "m1", heard("?", basis(1)))
    found = store.match_episode_speakers(show, [heard("S00", basis(0)), heard("S01", [0.] * 12), heard("S02", [float("nan")] * 12), heard("S03", basis(0, 5)), heard("S04", basis(1))])
    assert [(m.tier, m.cast_name) for m in found] == [("new", ""), ("new", ""), ("new", ""), ("unavailable", ""), ("automatic", "乙")], "舊版模型的聲音不能拿來比"


@pytest.mark.parametrize("what,observation", [("too short", heard("?", basis(0), 3.9)), ("mixed", heard("?", basis(0), half_a=basis(0), half_b=near(basis(0), .44, 3))),
                                              ("silence", heard("?", [0.] * 12)), ("damaged", heard("?", basis(0), half_b=[float("inf")] * 12))])
def test_a_poor_sample_is_not_remembered(store, what, observation):
    show = scheme(store, "甲")
    with pytest.raises(ValueError):
        store.enroll_voiceprint(show, "m0", observation)
    assert store.load_voiceprints(show) == {} and store.get(show).cast[0].has_voiceprint is False
    with pytest.raises(ValueError):
        store.enroll_voiceprint(show, "nobody", heard("?", basis(0)))
    with pytest.raises(ValueError):
        store.enroll_voiceprint("nothing", "m0", heard("?", basis(0)))


def test_the_remembered_voice_follows_the_latest_episodes(store):
    show = scheme(store, "甲")
    voices = [unit([random.Random(n * 100 + i).random() for i in range(12)]) for n in range(8)]
    for n, voice in enumerate(voices):
        store.enroll_voiceprint(show, "m0", heard("?", voice), episode_id=f"ep{n}")
    entry = store.load_voiceprints(show)["m0"]
    assert [h["episode_id"] for h in entry["history"]] == [f"ep{n}" for n in range(3, 8)], "只留最近五集"
    expected = unit([sum((1 + .15 * k) * voices[3 + k][i] for k in range(5)) for i in range(12)])
    assert entry["centroid"] == pytest.approx(expected) and store.get(show).cast[0].has_voiceprint is True
    store.enroll_voiceprint(show, "m0", heard("?", basis(2), embedding_version="newer"))
    assert [h["episode_id"] for h in store.load_voiceprints(show)["m0"]["history"]] == [""], "換了模型就重新開始"


def test_forgetting_one_voice_leaves_the_others(store):
    show = scheme(store, "甲", "乙")
    for n in range(2):
        store.enroll_voiceprint(show, f"m{n}", heard("?", basis(n)))
    store.clear_voiceprint(show, "m0")
    assert set(store.load_voiceprints(show)) == {"m1"} and [m.has_voiceprint for m in store.get(show).cast] == [False, True]
    assert store.match_episode_speakers(show, [heard("S00", basis(0))])[0].tier == "new"
    store.clear_voiceprint(show)
    assert store.load_voiceprints(show) == {} and [m.has_voiceprint for m in store.get(show).cast] == [False, False]
    assert [m.name for m in store.get(show).cast] == ["甲", "乙"]


@pytest.mark.xfail(strict=True, reason="產品缺陷：清除聲音或刪除方案後，備份檔 voiceprints.json.last-good 仍留著聲音特徵")
@pytest.mark.parametrize("how", ["clear", "delete"])
def test_a_forgotten_voice_is_gone_from_the_disk(store, how):
    show = scheme(store, "甲")
    store.enroll_voiceprint(show, "m0", heard("?", basis(0)))
    store.clear_voiceprint(show) if how == "clear" else store.delete(show)
    assert [p.name for p in store.root.rglob("*") if p.is_file() and "voiceprint" in p.name] == []


def test_deleting_a_scheme_removes_only_that_one(store):
    first, second = store.create("第一"), store.create("第二")
    assert store.last_selected_id() == second.id and not store.delete("nothing")
    assert store.delete(second.id) and store.get(second.id) is None and store.last_selected_id() == "" and [r.id for r in store.list()] == [first.id]
    assert not store.delete(second.id)
    store.set_last_selected(first.id)
    store.create("第三"), store.set_last_selected(first.id)
    assert store.delete(store.find_by_name("第三").id) and store.last_selected_id() == first.id
    with pytest.raises(ValueError):
        store.create(" 第一 ")


# ---------------------------------------------------------------- 一集做完後收進方案


def test_only_real_differences_are_offered_and_only_ticked_ones_are_saved(store):
    show = store.create("節目")
    show.cast = [CastMember("m0", "甲", color="#111111")]
    show.glossary_ids, show.break_rules, show.export = ["g1"], dict(zh="每句一行"), dict(codec="h264")
    show.visual = dict(subtitle_style_preset="p1", style_overrides=dict(size=9))
    store.save(show)
    same = dict(glossary_ids=["g1"], speakers=[dict(name="甲", color="#111111"), dict(name="S00"), dict(name="")], break_rule=("zh", "每句一行 "),
                visual=dict(subtitle_style_preset="p1", preset_name="名稱"), export=dict(codec="h264"))
    assert store.compute_delta(show.id, **same) == []
    items = store.compute_delta(show.id, glossary_ids=["g1", "g2"], speakers=[dict(name="甲", color="#222222"), dict(name="乙", color="#333333", role="主持")],
                                break_rule=("ja", "短一點"), visual=dict(subtitle_style_preset="p2"), export=dict(codec="hevc"),
                                pending_terms=[{"from": "元神", "to": "原神", "category": "作品"}, {"from": "x", "to": ""}])
    assert [i["kind"] for i in items] == ["glossary_link", "term_entry", "cast_update", "cast_add", "break_rule", "visual", "export"] and all(i["checked"] for i in items)
    before = store.get(show.id)
    store.settle(show.id, [dict(i, checked=False) for i in items])
    after = store.get(show.id)
    assert (after.cast, after.glossary_ids, after.break_rules, after.visual, after.export) == (before.cast, before.glossary_ids, before.break_rules, before.visual, before.export)
    assert after.episode_count == before.episode_count + 1 and after.provenance == before.provenance
    terms = []
    store.settle(show.id, items, episode_label="第 3 集", add_term=lambda *row: terms.append(row) or True)
    after = store.get(show.id)
    assert terms == [("g1", "元神", "原神", "作品")] and after.glossary_ids == ["g1", "g2"] and after.break_rules == dict(zh="每句一行", ja="短一點")
    assert [(m.name, m.color, m.role) for m in after.cast] == [("甲", "#222222", ""), ("乙", "#333333", "主持")] and after.cast[0].cast_id == "m0"
    assert after.visual == dict(subtitle_style_preset="p2", style_overrides=dict(size=9)) and after.export == dict(codec="hevc")
    assert after.provenance[-1]["episode"] == "第 3 集" and store.last_settle_report["skipped"] == []
    assert store.compute_delta(show.id, glossary_ids=["g2"], speakers=[dict(name="乙", color="#333333")], break_rule=("ja", "短一點")) == []


@pytest.mark.parametrize("writer,reason", [(None, "没有可写入的词库"), (lambda *a: False, "词库没有写入"), ("raises", "disk full")])
def test_a_term_that_could_not_be_saved_is_reported(store, writer, reason):
    show = store.create("節目", glossary_ids=["g1"])

    def fails(*_row):
        raise OSError("disk full")
    item = dict(kind="term_entry", payload={"from": "元神", "to": "原神"})
    store.settle(show.id, [item], add_term=fails if writer == "raises" else writer)
    assert store.last_settle_report == dict(applied=[], skipped=[("元神", "原神", reason)])
    show.glossary_ids = []
    store.save(show)
    store.settle(show.id, [item], add_term=lambda *a: True)
    assert store.last_settle_report["skipped"] == [("元神", "原神", "方案还没有词库")]


def test_a_rule_is_offered_after_three_different_clean_episodes(store):
    show = store.create("節目")
    say = lambda episode, clean=True: store.record_rule_outcome(show.id, "alias", "元神→原神", episode_id=episode, clean_adopted=clean)
    say("1"), say("1"), say("1"), say("2")
    assert store.graduated_candidates(show.id) == [], "同一集重做不算多次"
    say("3")
    assert [r.rule_key for r in store.graduated_candidates(show.id)] == ["alias"]
    offer, = store.compute_delta(show.id)
    assert offer["checked"] is False, "自動套用要使用者自己勾"
    store.settle(show.id, [dict(offer, checked=True)])
    assert store.get(show.id).trust_ledger["alias"].graduated is True and store.graduated_candidates(show.id) == []
    say("4", clean=False)
    entry = store.get(show.id).trust_ledger["alias"]
    assert (entry.graduated, entry.clean_streak) == (False, 0), "使用者退回一次就停止自動套用"
    assert store.record_rule_outcome(show.id, " ", "x", episode_id="1", clean_adopted=True) is None
    assert store.set_rule_graduated(show.id, "alias", True) and not store.set_rule_graduated(show.id, "nothing", True)
    assert store.get(show.id).trust_ledger["alias"].graduated is True


# ---------------------------------------------------------------- 可以借用的方案


def test_a_scheme_counts_only_when_it_holds_something(store):
    for visual, saved in ((None, False), ({}, False), (dict(preset="default"), False), (dict(preset_id=" "), False), (dict(preset="p"), True), (dict(preset_id="p"), True),
                          (dict(subtitle_style_preset="p"), True), (dict(preset="default", style_overrides=dict(a=1)), True), ("p", False)):
        assert has_saved_style(visual) is saved, visual
    empty = SeriesRecord("a", "空的")
    assert not series_has_assets(empty) and not series_has_assets(None)
    assert series_has_assets(SeriesRecord("a", "x", glossary_ids=["g"])) and series_has_assets(SeriesRecord("a", "x", cast=[CastMember("m", "甲")]))
    assert last_useful_series(store) is None
    made = store.create("空的")
    assert last_useful_series(store) is None
    made.glossary_ids = ["g"]
    store.save(made)
    assert last_useful_series(store).id == made.id


def test_only_an_untouched_copy_of_an_old_profile_is_hidden():
    copied = SeriesRecord("a", "x", provenance=[dict(kind="migrated_profile")])
    assert is_unused_profile_copy(copied) and not is_unused_profile_copy(None) and not is_unused_profile_copy(SeriesRecord("a", "x"))
    for change in (dict(cast=[CastMember("m", "甲")]), dict(break_rules=dict(zh="r")), dict(trust_ledger=dict(a=1)), dict(pipeline=dict(DEFAULT_PIPELINE, enabled=True)),
                   dict(provenance=[dict(kind="migrated_profile"), dict(kind="episode_settle")])):
        used = copy.deepcopy(copied)
        for name, value in change.items():
            setattr(used, name, value)
        assert not is_unused_profile_copy(used), change


def test_everything_in_a_scheme_is_read_back(store):
    made = store.create("節目", language="ja", recognition=dict(model="m"), glossary_ids=["g"], break_rules=dict(ja="r"), visual=dict(preset="p"), export=dict(codec="av1"),
                        pipeline=dict(DEFAULT_PIPELINE, enabled=True, run_speakers=False), source_profile_id="old", episode_count=4,
                        cast=[CastMember("m", "甲", "#123456", "主持", dict(bold=True), 7, True)])
    assert store.get(made.id) == made and store.list() == [made] and store.find_by_name(" 節目 ") == made


def test_old_recipes_are_brought_in_once(store, tmp_path):
    import json
    source = tmp_path / "memory.json"
    source.write_text(json.dumps(dict(entries=[
        dict(kind="note", text="別的"), "壞的", dict(kind="recipe", text=" "),
        dict(kind="recipe", text="節目", data=dict(style=dict(size=9), break_rule="短", language="ja", speakers=["甲", " ", "乙", "甲"])),
        dict(kind="recipe", text="第二", data="不是資料")])), "utf-8")
    store.create("節目", cast=[CastMember("m", "乙")], glossary_ids=["g"])
    before = source.read_bytes()
    assert store.migrate_legacy_sources(bunny_memory_path=source) == dict(recipes=2)
    show = store.find_by_name("節目")
    assert [m.name for m in show.cast] == ["乙", "甲"] and show.break_rules == dict(ja="短") and show.visual["style_overrides"] == dict(size=9) and show.glossary_ids == ["g"]
    assert {r.name for r in store.list()} == {"節目", "第二"} and source.read_bytes() == before
    store.delete(store.find_by_name("第二").id)
    assert store.migrate_legacy_sources(bunny_memory_path=source) == dict(recipes=0) and store.find_by_name("第二") is None, "刪掉的不會再冒出來"
