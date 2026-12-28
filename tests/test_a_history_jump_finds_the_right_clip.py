"""歷史記的是「第幾段」。片段、軌道、樣式在歷史之外增減過以後，跳回去仍然要改到當時那一段，不能改到現在站在那個位置的另一段。

和字幕是同一個問題（``test_a_history_jump_finds_the_right_caption.py``）：不認識這份歷史的舊版刪掉前面一段，後面每一段都往前移一格；
兩段的設定剛好相同時，以前會改到另一段，畫面沒有提示。每一步現在另外記下它動的是哪幾段；舊版留下的歷史沒有記，
確定位置變過就拒絕並保持原樣。
"""
import copy
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import BOTH, content, head, prepared, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.edit_journal import JournalRecords, changes
from twobyteasr.projects.edit_journal_replay import CaptionPlaces, replay_step
from twobyteasr.projects.edit_journal_rows import named_rows, part
from twobyteasr.projects.studio_project import StudioSpeaker, VideoTrack, load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline import studio_media_pool as pool
from twobyteasr.timeline.clip_effect_command import property_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_commands import media_graph_command

CUTS = (20000, 40000, 60000, 80000)


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


# ---- 剪輯 -----------------------------------------------------------------------

def lane(project, name="V1"):
    return next(track for track in (*project.video_tracks, *project.audio_tracks) if track.id == name)


def clip(project, key):
    return next(item for track in (*project.video_tracks, *project.audio_tracks) for item in track.clips if item.id == key)


def blend(key, value="screen"):
    def edit(project):
        track = next(track for track in project.video_tracks if any(item.id == key for item in track.clips))
        return property_command(project, track.id, key, "blendMode", clip(project, key).effects["blendMode"], value, "混合模式")
    return edit


def graph(change):
    return lambda project: media_graph_command(project, "素材", change)


def off(key):
    return graph(lambda working: pool.set_video_clip_enabled(working, "V1", key, False))


def quieter(key):
    """這一段的聲音。"""
    def change(working):
        next(item for item in lane(working, "A1").clips if item.linked_video_clip_id == key).gain_db = -6.0
    return graph(change)


def lift(*keys):
    """片段連同它的聲音和主畫面的那一段都拿掉，後面的不動。"""
    def edit(project):
        from twobyteasr.timeline.studio_clip_edit import _finalize_edit, _working_copy
        working = _working_copy(project)
        for track in working.video_tracks:
            track.clips = [item for item in track.clips if item.id not in keys]
        for track in working.audio_tracks:
            track.clips = [item for item in track.clips if item.linked_video_clip_id not in keys]
        return _finalize_edit(project, working, "刪除片段")
    return edit


def cut_up(folder, managed, cuts=CUTS):
    """主畫面切成幾段的工程。"""
    project, stack = prepared(folder, managed)
    for at in cuts:
        stack.push(clip_edit_command(project, "V1", "split", clip_id=lane(project).clips[-1].id, time_ms=at))
    return project, stack, [item.id for item in lane(project).clips]


def modes(project):
    return {item.id: (item.effects["blendMode"], item.enabled) for track in project.video_tracks for item in track.clips}


def gains(project):
    return {item.linked_video_clip_id: item.gain_db for item in lane(project, "A1").clips}


def media(project):
    """每一段畫面、聲音和主畫面的每一段，連同它在哪一軌。"""
    known = content(project)
    rows = {(track["id"], item["id"]): item for name in ("video_tracks", "audio_tracks") for track in known[name] for item in track["clips"]}
    return {**rows, **{("主畫面", item["id"]): item for item in sequence_of(project).to_dict()["segments"]}}


# ---- 在歷史之外改 ---------------------------------------------------------------

def outside(project, folder, managed, change, older=False):
    """存檔、在歷史之外改過、再打開。``older``：這份歷史是還沒有記編號的版本寫的。"""
    path = save_project(project, folder / "outside.2byteproj")
    project = load_project(path)
    change(project)
    if older:
        for node in project.studio_state[EDIT_JOURNAL_KEY]["nodes"].values():
            node.pop("rows", None)
    save_project(project, path)
    project = opened(path) if managed else load_project(path)
    return project, workspace(project)[1]


def first_gone(project):
    lift(lane(project).clips[0].id)(project).redo()


def two_gone(project):
    lift(*(item.id for item in lane(project).clips[:2]))(project).redo()


def one_more(project):
    """最前面多一段。原來的第一段讓出位置。"""
    first_gone(project)
    for start in (0, 2000):
        pool.add_video_clip(project, "V1", project.media_pool[0].asset_id, timeline_in_ms=start, source_in_ms=0, source_out_ms=1500)


OUTSIDE = pytest.mark.parametrize("change", [first_gone, two_gone, one_more], ids=["one gone", "two gone", "one more"])


def refuses(project, stack, target, said):
    before, here = content(project), head(project)
    with pytest.raises(ValueError, match=said):
        stack.checkout(target)
    assert content(project) == before and head(project) == here


# ---- 改回當時那一段 --------------------------------------------------------------

@BOTH
@OUTSIDE
@pytest.mark.parametrize("edit, seen", [(blend, modes), (off, modes), (quieter, gains)], ids=["effect", "switched off", "sound"])
def test_the_clip_that_was_edited_is_the_one_that_changes_back(tmp_path, managed, change, edit, seen):
    project, stack, keys = cut_up(tmp_path, managed)
    plain, steps = seen(project), [head(project)]
    for key in (keys[3], keys[2]):
        stack.push(edit(key)(project))
        steps.append(head(project))
    edited = seen(project)
    assert [key for key in keys if plain[key] != edited[key]] == keys[2:4]
    project, stack = outside(project, tmp_path, managed, change)

    def now():
        return {key: seen(project)[key] for key in keys[2:]}
    assert stack.checkout(steps[1])
    assert now() == {**{key: plain[key] for key in keys[2:]}, keys[3]: edited[keys[3]]}
    assert stack.checkout(steps[0])
    assert now() == {key: plain[key] for key in keys[2:]}
    stack.undo()
    assert now()[keys[3]] == edited[keys[3]] and now()[keys[2]] == plain[keys[2]]
    assert stack.checkout(steps[2])
    assert now() == {key: edited[key] for key in keys[2:]}


@BOTH
def test_every_step_is_still_reached_after_a_clip_went_missing(tmp_path, managed):
    """中間各種剪輯都有。少掉的那一段除外，每一步都要和當時一模一樣。"""
    project, stack, keys = cut_up(tmp_path, managed)

    def shown():
        gone = {keys[0], next((item.id for item in lane(project, "A1").clips if item.linked_video_clip_id == keys[0]), "")}
        return {key: item for key, item in media(project).items() if key[1] not in gone and item.get("linked_video_clip_id") != keys[0]}
    steps = [(head(project), shown())]
    for edit in (blend(keys[3]), blend(keys[2]), off(keys[4]), quieter(keys[2]),
                 lambda p: clip_edit_command(p, "V1", "split", clip_id=keys[2], time_ms=50000),
                 lift(keys[3]), blend(keys[1]),
                 lambda p: clip_edit_command(p, "V1", "move", clip_id=keys[2], start=300000),
                 graph(lambda working: pool.create_video_track(working)),
                 graph(lambda working: pool.add_video_clip(working, "V2", working.media_pool[0].asset_id, timeline_in_ms=5000,
                                                           source_in_ms=0, source_out_ms=3000)),
                 graph(lambda working: pool.set_video_track_state(working, "V2", muted=True)),
                 lambda p: ripple_ranges_command(p, [(90000, 95000)]), blend(keys[4])):
        stack.push(edit(project))
        steps.append((head(project), shown()))
    project, stack = outside(project, tmp_path, managed, first_gone)
    assert shown() == steps[-1][1]
    for here in (0, 7, 3, 12, 5, 13, 1, 9, 2, 13, 0):
        node, then = steps[here]
        if head(project) != node:
            assert stack.checkout(node)
        assert shown() == then, here


@BOTH
def test_several_edits_in_one_step_each_find_their_clip(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    before = modes(project), head(project)
    stack.beginMacro("一次做幾件事")
    stack.push(blend(keys[3])(project))
    stack.push(clip_edit_command(project, "V1", "split", clip_id=keys[1], time_ms=30000))
    piece = lane(project).clips[2].id
    stack.push(blend(keys[2])(project))
    stack.push(blend(piece)(project))
    stack.endMacro()
    after = modes(project), head(project)
    project, stack = outside(project, tmp_path, managed, first_gone)

    assert stack.checkout(before[1])
    assert modes(project) == {key: value for key, value in before[0].items() if key != keys[0]}
    assert stack.checkout(after[1])
    assert modes(project) == {key: value for key, value in after[0].items() if key != keys[0]}


@BOTH
def test_a_deleted_clip_comes_back_to_its_place(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    before, there = head(project), media(project)
    stack.push(lift(keys[2])(project))
    project, stack = outside(project, tmp_path, managed, first_gone)
    assert stack.checkout(before)
    assert [item.id for item in lane(project).clips] == keys[1:]
    now = media(project)
    assert now == {key: there[key] for key in now} and ("主畫面", keys[2]) in now


@BOTH
def test_a_track_put_in_between_does_not_take_the_edits_of_another(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed, ())
    for _ in range(2):
        stack.push(graph(lambda working: pool.create_video_track(working))(project))
    start = head(project)
    stack.push(graph(lambda working: pool.set_video_track_state(working, "V3", muted=True))(project))

    def one_below(changed):
        changed.video_tracks.insert(1, VideoTrack("V9", "V9", muted=True))
        changed.video_tracks[1].z_index = 9
    project, stack = outside(project, tmp_path, managed, one_below)
    assert {track.id: track.muted for track in project.video_tracks}["V3"]
    assert stack.checkout(start)
    assert {track.id: track.muted for track in project.video_tracks} == {"V1": False, "V2": False, "V9": True, "V3": False}


# ---- 找不到就拒絕 ----------------------------------------------------------------

@BOTH
def test_a_clip_that_is_gone_is_not_replaced_by_another(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    start = head(project)
    for key in (keys[2], keys[3]):
        stack.push(blend(key)(project))
    project, stack = outside(project, tmp_path, managed, lambda changed: lift(keys[2])(changed).redo())
    refuses(project, stack, start, "这一步改过的片段已被移走或删除")


@BOTH
def test_a_clip_that_went_to_another_track_is_left_alone(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    stack.push(graph(lambda working: pool.create_video_track(working))(project))
    start = head(project)
    for key in (keys[3], keys[2]):
        stack.push(blend(key)(project))

    def up(changed):
        moved = clip(changed, keys[2])
        lane(changed).clips.remove(moved)
        lane(changed, "V2").clips.append(moved)
    project, stack = outside(project, tmp_path, managed, up)
    refuses(project, stack, start, "这一步改过的片段已被移走或删除")


@BOTH
def test_a_clip_edited_outside_is_still_protected(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    start = head(project)
    stack.push(blend(keys[2])(project))

    def edited(changed):
        first_gone(changed)
        clip(changed, keys[2]).effects["blendMode"] = "multiply"
    project, stack = outside(project, tmp_path, managed, edited)
    refuses(project, stack, start, "已在历史之外改变")


# ---- 其他也按位置記的清單 ----------------------------------------------------------

LISTS = {
    "media files": (["media_pool"], "asset_id"), "tracks": (["video_tracks"], "id"), "sound tracks": (["audio_tracks"], "id"),
    "linked tracks": (["av_track_groups"], "id"), "main picture": (["edit_sequence", "segments"], "id"),
    "markers": (["edit_sequence", "markers"], "id"), "highlights": (["edit_sequence", "clip_candidates"], "id"),
    "styles": (["styles"], "id"), "speakers": (["speakers"], "id"),
    "clips": (["video_tracks", 0, "clips"], "id"), "sounds": (["audio_tracks", 0, "clips"], "id"),
    "nest": (["studio_state", "nestedSequences", "n", "video_tracks"], "id"),
    "clips of a nest": (["studio_state", "nestedSequences", "n", "video_tracks", 0, "clips"], "id"),
}


def holding(path, rows):
    """只有這一個清單的工程。"""
    for key in reversed(path):
        rows = [{"id": "T", **rows}] if key == 0 else {key: rows}
    return rows


def at(data, path):
    for key in path:
        data = data[key]
    return data


def document(path, own, letters, **values):
    """``letters`` 每個字母是一列；``values`` 是其中幾列的值，其餘是 0。"""
    return holding(path, [{own: letter, "timeline_in_ms": 10 * "abcdex".index(letter), "value": values.get(letter, 0)}
                          for letter in letters])


def step(path, old, new):
    records = []
    changes(old, new, [], records)
    return records, named_rows(records, lambda key: at(new, key))


def names(path, places):
    return [[["T" if key == 0 else key for key in path], places]]


@pytest.mark.parametrize("name", LISTS)
@pytest.mark.parametrize("now, reverse", [("bcd", True), ("xabcd", True), ("bcd", False), ("dcba", False)])
def test_every_list_of_the_project_is_followed(name, now, reverse):
    path, own = LISTS[name]
    old, new = document(path, own, "abcd"), document(path, own, "abcd", c=1)
    records, rows = step(path, old, new)
    assert [entry for entry in rows if entry[0][-1] == path[-1]] == names(path, {"c": 2})
    data = document(path, own, now, **({"b": 1, "c": 1, "d": 1} if reverse else {}))
    replay_step(data, records, reverse, rows=rows)
    assert {row[own]: row["value"] for row in at(data, path)} == (
        {**dict.fromkeys(now, 0), "b": 1, "d": 1} if reverse else {**dict.fromkeys(now, 0), "c": 1})


@pytest.mark.parametrize("name", LISTS)
def test_what_stood_last_is_not_looked_for_behind_the_end(name):
    path, own = LISTS[name]
    records, rows = step(path, document(path, own, "abcd"), document(path, own, "abcd", d=1))
    data = document(path, own, "abc")
    with pytest.raises(ValueError, match="已被移走或删除"):
        replay_step(data, records, True, rows=rows)
    assert data == document(path, own, "abc")
    with pytest.raises(ValueError, match="位置已在历史之外改变"):
        replay_step(data, records, True)


@pytest.mark.parametrize("now, after", [("bcde", "bde"), ("xabcde", "xabde"), ("abcde", "abde")])
def test_a_row_taken_out_goes_and_comes_back_between_its_neighbours(now, after):
    path, own = LISTS["clips"]
    records, rows = step(path, document(path, own, "abcde"), document(path, own, "abde"))
    assert rows[-1:] == names(path, {"b": 1, "d": 2})
    data = document(path, own, now)
    replay_step(data, records, False, rows=rows)
    assert data == document(path, own, after)
    replay_step(data, records, True, rows=rows)
    assert data == document(path, own, now)


@pytest.mark.parametrize("name, now, back", [
    ("clips", "ae", "ace"), ("clips", "e", "ce"), ("clips", "", "c"), ("clips", "bx", "bcx"), ("clips", "xd", "xcd"),
    ("tracks", "bx", "bcx"), ("tracks", "xd", "xcd"), ("tracks", "", "c"), ("styles", "ae", None), ("tracks", "e", None)])
def test_without_its_neighbours_a_clip_goes_by_its_time_and_the_rest_is_refused(name, now, back):
    """「xd」：x 站在別的位置，時間卻最晚；c 仍然回到 d 的前面。軌道和樣式沒有時間，次序又有意思，猜不得。"""
    path, own = LISTS[name]

    def without_time(data):
        for row in at(data, path) if name != "clips" else ():
            del row["timeline_in_ms"]
        return data
    records, rows = step(path, without_time(document(path, own, "abcd")), without_time(document(path, own, "abd")))
    data = without_time(document(path, own, now))
    if back is None:
        with pytest.raises(ValueError, match="位置已在历史之外改变"):
            replay_step(data, records, True, rows=rows)
    else:
        replay_step(data, records, True, rows=rows)
        assert data == without_time(document(path, own, back))


def swapped():
    """兩段對調：每一格逐項改寫，編號也在內。"""
    path, own = LISTS["clips"]
    old = document(path, own, "abcd", b=7)
    new = copy.deepcopy(old)
    rows = at(new, path)
    rows[1], rows[2] = rows[2], rows[1]
    records, named = step(path, old, new)
    assert any(record[0][-1] == "id" for record in records)
    return path, own, records, named


@pytest.mark.parametrize("now, after", [("abcd", "acbd"), ("bcd", "cbd"), ("xabc", "xacb"), ("abcxd", "acbxd")])
def test_two_clips_that_changed_places_change_back(now, after):
    path, own, records, rows = swapped()
    data = document(path, own, now, b=7)
    replay_step(data, records, False, rows=rows)
    assert data == document(path, own, after, b=7)
    replay_step(data, records, True, rows=rows)
    assert data == document(path, own, now, b=7)


@pytest.mark.parametrize("now", ["abxcd", "acbd", "bacd", "adcbx", "abd", "acd"])
def test_two_clips_that_no_longer_stand_side_by_side_are_not_exchanged(now):
    path, own, records, rows = swapped()
    data = document(path, own, now, b=7)
    with pytest.raises(ValueError, match="已在历史之外改变|已被移走或删除"):
        replay_step(data, records, False, rows=rows)


def test_a_clip_that_a_step_takes_elsewhere_in_its_track_is_found_twice_for_a_moment():
    """先放到新的位置、再從原來的位置拿走；中間它在清單裡有兩個。"""
    path, own = LISTS["clips"]
    row = {letter: at(document(path, own, letter), path)[0] for letter in "abcdx"}
    moved = {**row["d"], "timeline_in_ms": 5}
    records = [[path, [], [moved], 1], [path, [row["d"]], [], 4]]
    rows = named_rows(records, lambda key: at(holding(path, [row["a"], moved, row["b"], row["c"]]), key))
    for before, after in (([row["a"], row["b"], row["c"], row["d"]], [row["a"], moved, row["b"], row["c"]]),
                          ([row["b"], row["c"], row["d"]], [moved, row["b"], row["c"]]),
                          ([row["a"], row["b"], row["d"]], [row["a"], moved, row["b"]]),
                          ([row["x"], row["a"], row["b"], row["c"], row["d"]], [row["x"], row["a"], moved, row["b"], row["c"]])):
        data = copy.deepcopy(holding(path, before))
        replay_step(data, records, False, rows=rows)
        assert data == holding(path, after)
        replay_step(data, records, True, rows=rows)
        assert data == holding(path, before)


def tracks(*lanes):
    """``("V1", 開關, "abc", {"b": 1})``：一條軌道、它的開關、它的片段和其中幾段的值。"""
    return {"video_tracks": [{"id": name, "muted": muted, "clips": at(document(["clips"], "id", letters, **values), ["clips"])}
                             for name, muted, letters, values in lanes]}


def test_a_track_and_its_clips_changed_in_one_step_are_each_found():
    old, new = tracks(("V1", 0, "a", {}), ("V2", 0, "bcd", {})), tracks(("V1", 0, "a", {}), ("V2", 1, "bcd", {"d": 1}))
    records, rows = step(["video_tracks"], old, new)
    data = tracks(("V9", 1, "x", {}), ("V2", 1, "cd", {"c": 1, "d": 1}))
    replay_step(data, records, True, rows=rows)
    assert data == tracks(("V9", 1, "x", {}), ("V2", 0, "cd", {"c": 1}))
    replay_step(data, records, False, rows=rows)
    assert data == tracks(("V9", 1, "x", {}), ("V2", 1, "cd", {"c": 1, "d": 1}))


@pytest.mark.parametrize("seed", range(40))
def test_whatever_a_step_does_it_does_to_the_same_clips_later(seed):
    """一步裡隨意做幾件事，再在歷史之外拿掉、插入這一步沒有碰過的片段和軌道：來回都要對，次序也要對。

    只有兩種情況可以拒絕：增減過軌道而別的軌道不見了；同一步裡增減過軌道、又有片段越過別段。"""
    pick = random.Random(seed)
    for _ in range(25):
        letters, times = iter("abcdefghijklmnopqrstuvwxyz"), iter(pick.sample(range(1000), 60))

        def new_row():
            return {"id": next(letters), "timeline_in_ms": next(times), "value": pick.randrange(2)}

        def ordered(lane):
            lane["clips"].sort(key=lambda row: row["timeline_in_ms"])
        first = {"video_tracks": [{"id": name, "muted": pick.randrange(2), "clips": [new_row() for _ in range(pick.randrange(1, 6))]}
                                  for name in ("V1", "V2", "V3")]}
        for lane_ in first["video_tracks"]:
            ordered(lane_)
        now, records, touched, moved, lanes_changed = copy.deepcopy(first), [], set(), False, False
        for _ in range(pick.randrange(1, 5)):
            before, lanes = copy.deepcopy(now), now["video_tracks"]
            lane_ = pick.choice(lanes)
            row = pick.choice(lane_["clips"]) if lane_["clips"] else None
            what = pick.choice(("value", "value", "mute", "put", "take", "move", "lane", "no lane"))
            if what == "value" and row:
                row["value"] = 1 - row["value"]
                touched |= {row["id"], lane_["id"]}
            elif what == "mute":
                lane_["muted"] = 1 - lane_["muted"]
                touched.add(lane_["id"])
            elif what == "put":
                lane_["clips"].append(new_row())
                touched |= {lane_["clips"][-1]["id"], lane_["id"]}
            elif what == "take" and row:
                lane_["clips"].remove(row)
                touched |= {row["id"], lane_["id"]}
            elif what == "move" and row:        # 一段越過別段時，經過的每一格都整格改寫
                row["timeline_in_ms"] = next(times)
                touched |= {lane_["id"], *(item["id"] for item in lane_["clips"])}
                moved = True
            elif what == "lane" and len(lanes) < 5:
                lanes.insert(pick.randrange(len(lanes) + 1), {"id": "V" + next(letters), "muted": 0, "clips": [new_row()]})
                made = next(item for item in lanes if item not in before["video_tracks"])
                touched |= {made["id"], made["clips"][0]["id"]}
                lanes_changed = True
            elif what == "no lane" and len(lanes) > 2:
                lanes.remove(lane_)
                touched |= {lane_["id"], *(item["id"] for item in lane_["clips"])}
                lanes_changed = True
            for item in lanes:
                ordered(item)
            changes(before, copy.deepcopy(now), [], records)
        rows = named_rows(records, lambda key: at(now, key))
        both = {item["id"] for item in first["video_tracks"]} & {item["id"] for item in now["video_tracks"]}
        gone = {item["id"] for lane_ in now["video_tracks"] for item in lane_["clips"] if item["id"] not in touched and pick.random() < .4}
        if pick.random() < .3:
            gone |= {name for name in both - touched if pick.random() < .5}
        extra = {name: new_row() for name in sorted(both - gone) if pick.random() < .4 and not moved}

        def elsewhere(document_):
            """同一份內容，少了拿掉的、多了插入的。"""
            result = copy.deepcopy(document_)
            result["video_tracks"] = [item for item in result["video_tracks"] if item["id"] not in gone]
            for item in result["video_tracks"]:
                item["clips"] = [row for row in item["clips"] if row["id"] not in gone] + [
                    dict(extra[name]) for name in [item["id"]] if name in extra]
                ordered(item)
            return result
        data = elsewhere(now)
        for reverse, wanted in ((True, first), (False, now), (True, first)):
            try:
                replay_step(data, records, reverse, rows=rows)
            except ValueError as error:
                assert ("轨道的位置" in str(error) and lanes_changed and gone & both
                        or "片段的位置" in str(error) and moved and lanes_changed), (seed, reverse, records, rows, gone, extra)
                break
            for item in data["video_tracks"]:
                ordered(item)       # 載入工程時也會照時間排好
            assert data == elsewhere(wanted), (seed, reverse, records, rows, gone, extra)


def test_a_nest_that_came_as_a_whole_does_not_lend_its_names():
    """同一步裡先整個換掉嵌套序列、再改裡面的一段：換掉以前的位置不能拿來認人。"""
    nest = LISTS["clips of a nest"][0]
    whole = nest[:3]
    after = document(nest, "id", "abc", b=1)
    records = [[[*nest, 1, "value"], [0], [5]], [whole, [{}], [at(after, whole)]], [[*nest, 1, "value"], [0], [1]]]
    rows = named_rows(records, lambda key: at(after, key))
    assert rows == [[nest[:4], {"T": 0}], *names(nest, {"b": 1})]
    places = CaptionPlaces()
    places.rows.begin(after, records, rows, False)
    assert not places.rows.names.get(tuple(nest[:4])) or places.rows.names[tuple(nest[:4])][0][0] is None


def test_a_main_picture_that_came_as_a_whole_does_not_lend_its_names():
    path = LISTS["main picture"][0]
    after = document(path, "id", "abc", b=1)
    records = [[[*path, 1, "value"], [0], [5]], [["edit_sequence"], [None], [after["edit_sequence"]]], [[*path, 1, "value"], [0], [1]]]
    places = CaptionPlaces()
    places.rows.begin(after, records, names(path, {"b": 1}), False)
    assert not places.rows.names.get(tuple(path))


def test_a_step_that_edits_a_nest_and_then_takes_it_away_names_nobody():
    """整個拿掉的嵌套序列已經不在工程裡，問不到裡面有誰，也不必問：那一條自己就記著全部內容。"""
    project = recognised(2, 4)
    nest = LISTS["clips of a nest"][0]
    records = [[[*nest, 1, "value"], [0], [5]], [nest[:3], [at(document(nest, "id", "abc", b=5), nest[:3])], []]]
    assert history._named_rows(project, records) == []


def test_a_step_about_a_nest_that_is_gone_is_refused():
    nest = LISTS["clips of a nest"][0]
    records, rows = step(nest, document(nest, "id", "ab"), document(nest, "id", "ab", b=1))
    data = {"studio_state": {"nestedSequences": {}}}
    with pytest.raises((ValueError, KeyError)):       # 歷史面板兩種都接住，不跳轉
        replay_step(data, records, True, rows=rows)
    assert data == {"studio_state": {"nestedSequences": {}}}


def test_a_list_that_was_not_there_yet_is_made():
    row = {"id": "a", "value": 1}
    data = {}
    replay_step(data, [[["styles"], [], [row], 0]], False, rows=[[["styles"], {}]])
    assert data == {"styles": [row]}


def test_only_what_a_ripple_has_written_out_is_read_for_its_names(monkeypatch):
    """波紋的字幕那一半很大，不為了記編號而寫出來；嵌套序列可能有一部分在那一半裡，因此不只憑看得到的那幾條去認。"""
    project = recognised(2, 4)
    nest = LISTS["clips of a nest"][0]
    track = [["video_tracks", 0, "muted"], [False], [True]]
    project.studio_state["nestedSequences"] = {nest[2]: at(document(nest, "id", "abc", b=1), nest[:3])}
    records = JournalRecords.of([track, [[*nest, 1, "value"], [0], [1]]])
    monkeypatch.setattr(JournalRecords, "expand", lambda self: pytest.fail("整份都寫出來了"))
    assert history._named_rows(project, records) == names(["video_tracks"], {project.video_tracks[0].id: 0})


def speaker(project, key):
    return next(item for item in project.speakers if item.id == key)


def test_a_speaker_that_was_recoloured_is_the_one_that_changes_back(tmp_path):
    project, stack = prepared(tmp_path, False)
    start, was = head(project), speaker(project, "S01").color
    people = copy.deepcopy(project.speakers)
    next(item for item in people if item.id == "S01").color = "#123456"
    stack.push(commands.SpeakerStateCommand(project, people, list(project.cues), "說話人"))
    assert last(project)["rows"] == [[["speakers"], {"S01": [item.id for item in project.speakers].index("S01")}]]

    def one_before(changed):
        changed.speakers.insert(0, StudioSpeaker("S09", "多出來的", color="#123456"))
        changed.speakers.insert(0, StudioSpeaker("S08", "多出來的", color="#123456"))
    project, stack = outside(project, tmp_path, False, one_before)
    assert stack.checkout(start)
    assert {item.id: item.color for item in project.speakers if item.id != "S00"} == {
        "S01": was, "S08": "#123456", "S09": "#123456"}


def last(project):
    known = history.journal(project)
    return known["nodes"][known["head"]]


# ---- 舊版留下的歷史 --------------------------------------------------------------

@pytest.mark.parametrize("first", [True, False], ids=["seen first", "seen later"])
def test_a_step_that_names_nobody_is_not_guessed_once_a_clip_stands_elsewhere(first):
    """整段拿掉或放回的那一條記著編號，看得出位置變了；沒有編號的另一條，不論排在前面還是後面，都不能再照位置改。"""
    path = LISTS["clips"][0]
    put = [path, [], at(document(path, "id", "c"), path), 2]
    value = [[*path, 1 if first else 3, "value"], [0], [1]]
    records = [value, put] if first else [put, value]
    data = document(path, "id", "bcde", b=1, c=0, d=1, e=1)
    with pytest.raises(ValueError, match="片段的位置已在历史之外改变"):
        replay_step(data, records, True)
    unmoved = document(path, "id", "abcde", b=1, d=1)
    replay_step(unmoved, records, True)
    assert unmoved == document(path, "id", "abde", **({"d": 1} if first else {"b": 1}))


@pytest.mark.parametrize("name, other, refused", [
    ("clips", "sounds", True), ("clips", "main picture", True), ("tracks", "clips", True), ("clips", "styles", False),
    ("styles", "clips", False), ("styles", "speakers", False), ("speakers", "styles", False)])
@pytest.mark.parametrize("now", ["bcd", "ad"])
def test_what_moved_in_one_list_makes_an_older_step_about_a_related_list_uncertain(name, other, refused, now):
    """畫面、聲音和軌道是一起動的；樣式和說話人各自獨立。同一次跳轉裡，新的一步先看出位置變了，再輪到舊的一步。"""
    path, own = LISTS[name]
    values = {} if now == "ad" else {"c": 1}
    old, new = (document(path, own, "abcd"), document(path, own, "abd")) if now == "ad" else (
        document(path, own, "abcd"), document(path, own, "abcd", c=1))
    records, rows = step(path, old, new)
    if now == "ad" and name != "clips":
        now, values = "bcd", {"c": 1}
        records, rows = step(path, document(path, own, "abcd"), document(path, own, "abcd", c=1))
    elif now == "ad":
        now = "x"           # 兩邊的鄰居都不在了，照時間放回去
    path_, own_ = LISTS[other]
    older, _ = step(path_, document(path_, own_, "abcd"), document(path_, own_, "abcd", b=1))
    data, places = document(path, own, now, **values), CaptionPlaces()
    replay_step(data, records, True, places=places, rows=rows)
    other_data = document(path_, own_, "abcd", b=1)
    if refused:
        with pytest.raises(ValueError, match="位置已在历史之外改变"):
            replay_step(other_data, older, True, places=places)
    else:
        replay_step(other_data, older, True, places=places)
        assert other_data == document(path_, own_, "abcd")


@BOTH
@pytest.mark.parametrize("back", [True, False], ids=["back", "forward"])
def test_an_older_step_that_names_nobody_is_refused_once_the_places_have_shifted(tmp_path, managed, back):
    """刪除的那一步記著整段的內容，認得出位置變了；同一次跳轉裡，沒有記編號的混合模式就不再照位置猜。"""
    project, stack, keys = cut_up(tmp_path, managed)
    steps = [head(project)]
    for edit in (blend(keys[4]), lift(keys[2]), blend(keys[3])):
        stack.push(edit(project))
        steps.append(head(project))
    if not back:
        assert stack.checkout(steps[0])
    project, stack = outside(project, tmp_path, managed, first_gone, older=True)
    refuses(project, stack, steps[0] if back else steps[-1], "已在历史之外改变")


@BOTH
def test_an_older_history_of_an_untouched_project_goes_everywhere(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    steps = [(head(project), media(project))]
    for edit in (blend(keys[3]), blend(keys[2]), lift(keys[1]), off(keys[3]), blend(keys[2], "multiply")):
        stack.push(edit(project))
        steps.append((head(project), media(project)))
    project, stack = outside(project, tmp_path, managed, lambda changed: None, older=True)
    for here in (0, 3, 1, 5, 2, 4, 0):
        assert stack.checkout(steps[here][0])
        assert media(project) == steps[here][1]


# ---- 記了什麼 -------------------------------------------------------------------

@BOTH
def test_a_step_names_its_clips_and_the_records_stay_as_they_were(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed)
    stack.push(blend(keys[3])(project))
    assert last(project)["rows"] == [[["video_tracks"], {"V1": 0}], [["video_tracks", "V1", "clips"], {keys[3]: 3}]]
    assert list(last(project)["delta"]) == [[["video_tracks", 0, "clips", 3, "effects", "blendMode"], ["normal"], ["screen"]]]
    stack.push(lift(keys[1])(project))
    said = {tuple(path): places for path, places in last(project)["rows"]}
    assert said[("video_tracks", "V1", "clips")] == {keys[0]: 0, keys[2]: 1}
    assert said[("edit_sequence", "segments")].items() >= {keys[0]: 0, keys[2]: 1}.items()
    stack.push(commands.SetCueFieldsCommand(project, "c5", {"text": "好"}, "字幕"))
    assert "rows" not in last(project) and last(project)["captions"] == {"c5": 5}


@BOTH
def test_a_ripple_names_the_clips_it_moves(tmp_path, managed):
    project, stack, keys = cut_up(tmp_path, managed, (100000, 120000, 140000))
    stack.push(ripple_ranges_command(project, [(90000, 95000)]))
    node = last(project)
    said = {tuple(path): places for path, places in node["rows"]}
    order = [item.id for item in lane(project).clips]
    assert order[-3:] == keys[1:]
    assert said[("video_tracks", "V1", "clips")].items() >= {key: order.index(key) for key in keys[1:]}.items()


def test_a_ripple_in_a_long_project_names_its_clips_too(tmp_path):
    """字幕多的工程，波紋那一步的字幕要到存檔才寫出來；片段不必等它。"""
    project = opened(save_project(recognised(5, 150), tmp_path / "long.2byteproj"))
    stack = workspace(project)[1]
    for place in CUTS:
        stack.push(clip_edit_command(project, "V1", "split", clip_id=lane(project).clips[-1].id, time_ms=place))
    project = opened(save_project(project, tmp_path / "long.2byteproj"))
    stack = workspace(project)[1]
    keys, start, before = [item.id for item in lane(project).clips], head(project), media(project)
    stack.push(ripple_ranges_command(project, [(90000, 95000)]))
    node = last(project)
    assert isinstance(node["delta"], JournalRecords) and node["delta"].deferred
    assert keys[4] in dict((tuple(path), places) for path, places in node["rows"])[("video_tracks", "V1", "clips")]
    project, stack = outside(project, tmp_path, True, first_gone)
    assert stack.checkout(start)
    now = media(project)
    assert now == {key: before[key] for key in now} and [item.id for item in lane(project).clips] == keys[1:]


def test_the_names_are_kept_in_the_saved_project(tmp_path):
    project, stack, keys = cut_up(tmp_path, True)
    stack.push(blend(keys[3])(project))
    node, rows = head(project), last(project)["rows"]
    for _ in range(2):
        project = opened(save_project(project, tmp_path / "kept.2byteproj"))
        assert history.journal(project)["nodes"][node]["rows"] == rows


def test_a_part_of_an_object_and_of_a_dictionary_are_read_alike():
    assert part({"id": "a"}, "id") == part(VideoTrack("a", "a"), "id") == "a" and part(["a"], 0) == "a"
