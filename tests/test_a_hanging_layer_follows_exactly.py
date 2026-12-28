"""父子連動：綁上、換爸爸、拿掉爸爸都不能讓畫面跳動；沒有失去爸爸的圖層一個值都不能動。"""
import copy
import random

import pytest

from tests.test_layer3d import HEIGHT, WIDTH, clip, corners, deep, find, project, same
from tests.test_parenting import corners as flat_corners
from twobyteasr.timeline import layer3d, parenting


def pose(pick):
    size = pick.uniform(.2, .6)
    return dict(position_x=pick.uniform(.2, .8), position_y=pick.uniform(.2, .8), scale_x=size, scale_y=size, rotation=pick.uniform(-170, 170))


def moving(pick, length):
    middle = pick.randrange(300, length - 300)
    return {"video_keyframes": {"position_x": [[0, .2, "linear"], [middle, .7, "easeOut"], [length, .4, "linear"]], "rotation": [[0, 0., "linear"], [length, pick.uniform(-200, 200), "linear"]]}}


def trip(pick, space):
    """爺爺、爸爸、孩子，各有自己的開始時間、素材起點與速度。"""
    clips = []
    for name in ("grand", "parent", "child"):
        rate = pick.choice((.5, 1., 2.))
        begins, inside = pick.randrange(0, 1500), pick.randrange(0, 900)
        effects = moving(pick, 4000)
        if space:
            effects.update(deep(position_z=pick.uniform(-.4, .4), rotation_y=pick.uniform(-60, 60), keys=dict(rotation_x=[(0, 0.), (4000, pick.uniform(-60, 60))])))
        clips.append(clip(name, pose(pick), effects, timeline_in_ms=begins, timeline_out_ms=begins + 6000, source_in_ms=inside, source_out_ms=inside + int(6000 * rate), playback_rate=rate))
    return project(*clips)


@pytest.mark.parametrize("space", [False, True], ids=["flat", "in space"])
@pytest.mark.parametrize("seed", range(8))
def test_binding_and_letting_go_never_jump_whatever_the_speed(seed, space):
    pick = random.Random(seed * 2 + space)
    film, seen = trip(pick, space), corners if space else flat_corners
    now = pick.randrange(1600, 5000)
    for child, parent in (("parent", "grand"), ("child", "parent")):
        before = seen(film, child, now)
        parenting.bind(film, child, parent, now)
        assert same(seen(film, child, now), before, 1e-3)
    later = now + 700
    carried, stored = seen(film, "child", later), copy.deepcopy(find(film, "parent"))
    parenting.release(film, "child", later)
    assert same(seen(film, "child", later), carried, 1e-2) and vars(find(film, "parent")) == vars(stored)


@pytest.mark.parametrize("rate", [.5, 1., 3.])
def test_a_child_in_space_follows_the_picture_its_parent_shows(rate):
    parent = clip("parent", dict(scale_x=.5, scale_y=.5), deep(keys=dict(position_z=[(500, 0.), (3500, 3.)])), timeline_in_ms=1000, source_in_ms=500, source_out_ms=9500, timeline_out_ms=1000 + int(9000 / rate), playback_rate=rate)
    film = project(parent, clip("child", dict(position_x=.7, scale_x=.1, scale_y=.1), deep()))
    parenting.bind(film, "child", "parent", 1000)
    start = corners(film, "child", 1000)
    for after in (0, 200, 600, 1000):                                                              # 時間軸上過了多久
        depth = min(after * rate, 3000) / 1000
        assert same(corners(film, "child", 1000 + after), [(x, y, z + depth * HEIGHT) for x, y, z in start], 1e-3), after


def test_only_the_children_of_what_is_gone_are_let_go():
    film = project(clip("gone"), clip("stays"), clip("orphan", dict(position_x=.8, scale_x=.2, scale_y=.2)), clip("happy", dict(position_y=.3)), clip("free", dict(rotation=30)), clip("lost", dict(rotation=5)))
    parenting.bind(film, "orphan", "gone", 0)
    parenting.bind(film, "happy", "stays", 0)
    find(film, "lost").effects = {parenting.KEY: dict(kind="clip", clip_id="never there", rest={})}      # 本來就找不到爸爸：不關這次的事
    find(film, "gone").transform.position_x, find(film, "stays").transform.rotation = .7, 40
    before = {name: flat_corners(film, name) for name in ("orphan", "happy", "free", "lost")}
    others = {name: (copy.deepcopy(vars(find(film, name).transform)), copy.deepcopy(find(film, name).effects)) for name in ("happy", "free", "lost")}
    family = parenting.Family.of(film)
    film.video_tracks[0].clips = []
    assert parenting.release_orphans(film, family, 0) == ["orphan"]
    assert all(same(flat_corners(film, name), was) for name, was in before.items())
    assert others == {name: (vars(find(film, name).transform), find(film, name).effects) for name in others}
    assert parenting.release_orphans(film, parenting.Family.of(film), 0) == []


def test_a_group_copied_together_stays_together():
    refs = {"b": dict(kind="clip", clip_id="a", rest={}), "c": dict(kind="clip", clip_id="outside", rest={}), "d": dict(kind="mask_anchor", clip_id="a", mask_id="m", rest={}), "e": "damaged"}
    made = parenting.remap(refs, {"a": "a2", "b": "b2"})
    assert set(made) == {"b", "d"} and made["b"]["clip_id"] == "a2" and made["d"]["clip_id"] == "a2" and made["d"]["mask_id"] == "m" and refs["b"]["clip_id"] == "a"


def test_a_place_on_the_canvas_and_back():
    film = project(clip("parent", dict(position_x=.3, scale_x=.5, scale_y=.5)), clip("child"))
    parenting.bind(film, "child", "parent", 0)
    parent = find(film, "parent").transform
    parent.position_x, parent.position_y, parent.rotation, parent.scale_x, parent.scale_y = .5, .4, 90., 1., 1.
    rig = parenting.Family.of(film).rig(find(film, "child").effects[parenting.KEY])
    for own in ({}, dict(position_x=.5, position_y=.5), dict(position_x=.1, position_y=.9)):
        held = parenting.carried(own, rig, 0)
        shown = parenting.on_canvas(held, WIDTH, HEIGHT)
        # 爸爸放大一倍、轉 90 度：離爸爸的距離加倍並轉向
        across, down = (own.get("position_x", .5) - .3) * WIDTH * 2, (own.get("position_y", .5) - .5) * HEIGHT * 2
        assert (shown["position_x"] * WIDTH, shown["position_y"] * HEIGHT) == pytest.approx((.5 * WIDTH - down, .4 * HEIGHT + across))
        back = parenting.from_canvas(shown, WIDTH, HEIGHT)
        assert (back["position_x"], back["position_y"]) == pytest.approx((own.get("position_x", .5), own.get("position_y", .5)))
    plain = dict(position_x=.2)
    assert parenting.on_canvas(plain, WIDTH, HEIGHT) == plain and parenting.from_canvas(plain, WIDTH, HEIGHT) == plain and parenting.on_canvas(plain, WIDTH, HEIGHT) is not plain


def test_the_clock_of_the_parents_moves_only_when_asked():
    rig = [dict(marker=1)]
    held = parenting.carried(dict(position_x=.2), rig, 500)
    held[layer3d.CAMERA] = (["camera"], 500.)
    assert parenting.at(held, 900)[parenting.FOLLOW] == (rig, 900.) and parenting.at(held, 900)[layer3d.CAMERA] == (["camera"], 900.)
    assert parenting.later(held, 40)[parenting.FOLLOW] == (rig, 540.) and parenting.later(held, 40)[layer3d.CAMERA] == (["camera"], 540.) and held[parenting.FOLLOW] == (rig, 500.)
    plain = dict(position_x=.2)
    assert parenting.at(plain, 9) is plain and parenting.later(plain, 9) is plain and parenting.carried(plain, None, 5) is plain
    held[layer3d.SPACE] = dict(z=1)
    assert parenting.own(held) == plain


def test_what_is_exported_carries_its_parents_along_even_when_they_are_left_out():
    film = project(clip("parent", dict(position_x=.3)), clip("child", dict(position_x=.8)), clip("alone"), clip("lost"))
    parenting.bind(film, "child", "parent", 0)
    find(film, "parent").transform.position_x = .6
    find(film, "lost").effects = {parenting.KEY: dict(kind="clip", clip_id="nowhere", rest={}), "blur": 3}
    tracks = [dict(id=track.id, clips=[dict(id=item.id, asset_id=item.asset_id, transform=dict(vars(item.transform)), effects=item.effects, timeline_in_ms=0, source_in_ms=0, playback_rate=1.) for item in track.clips]) for track in film.video_tracks] + [dict(id="empty", clips=None)]
    untouched = copy.deepcopy(tracks)
    frozen = {item["id"]: item for track in parenting.freeze_tracks(tracks, film.media_pool) for item in track["clips"]}
    assert tracks == untouched
    assert parenting.on_canvas(frozen["child"]["transform"], WIDTH, HEIGHT)["position_x"] == pytest.approx(1.1)
    assert frozen["lost"]["effects"] == {"blur": 3} and frozen["alone"] == untouched[2]["clips"][0] and frozen["parent"] == untouched[0]["clips"][0]
