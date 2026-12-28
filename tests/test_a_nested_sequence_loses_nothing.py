"""把幾個片段收成嵌套序列：裡面的片段、轉場、名稱與時間都完整；裡面改短了，外面的片段跟著改；復原後和原來一樣。只看資料，不畫圖。"""
import copy

import pytest

from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.studio_transitions import set_transition


@pytest.fixture
def draw():
    """每畫一次就給一個新的檔名，看得出有沒有重畫。"""
    count = []

    def render(_project, record):
        count.append(copy.deepcopy(record))
        return dict(path=f"nest-{len(count)}.mkv", digest=f"digest-{len(count)}", width=64, height=36, fps=25.)

    render.drawn = count
    return render


def film():
    """錄影軌之外：V2 有首尾相接的 a、b、c（a|b 與 b|c 之間有轉場），V3 有 d。"""
    project = SubtitleProject(media=StudioMedia("film.mkv", "film.mkv", 9000, "film", width=64, height=36))
    project.validate()
    project.media_pool.append(MediaAsset("still", "still.mkv", "still", "still", 9000, {"has_video": True, "width": 64, "height": 36, "fps": 25.}, {"has_audio": False}))
    rows = {"V2": dict(a=(1000, 3000), b=(3000, 5000), c=(5000, 7000)), "V3": dict(d=(1500, 4000))}
    for number, (track, clips) in enumerate(rows.items(), 1):
        project.video_tracks.append(VideoTrack(track, track, [VideoClip(name, "still", 1000, 1000 + end - start, start, end, audio_enabled=False) for name, (start, end) in clips.items()], z_index=number))
    project.validate()
    for left, right in ("ab", "bc"):
        set_transition(project, "video", "V2", left_clip_id=left, right_clip_id=right, duration_ms=400)
    return project


def seams(rows):
    return {(row.get("left_clip_id"), row.get("right_clip_id")) for row in rows or ()}


def state(project):
    data = project.to_dict()
    return {key: data[key] for key in ("video_tracks", "audio_tracks", "media_pool", "studio_state", "av_track_groups")}


def host(project, info):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == info["clip_id"])


def test_transitions_between_nested_clips_go_in_and_the_others_do_not(draw):
    project = film()
    before = state(project)
    assert seams(project.studio_state["clip_transitions"]) == {("a", "b"), ("b", "c")}
    command, info = nests.nest_command(project, ["a", "b"], playhead_ms=0, render=draw)
    command.redo()
    record = nests.record_of(project, info["sequence_id"])
    assert seams(record["clip_transitions"]) == {("a", "b")} and seams(project.studio_state["clip_transitions"]) == set()
    assert [(row["id"], row["timeline_in_ms"], row["timeline_out_ms"], row["source_in_ms"], row["source_out_ms"]) for row in record["video_tracks"][0]["clips"]] == [
        ("a", 0, 2000, 1000, 3000), ("b", 2000, 4000, 1000, 3000)]
    clip = host(project, info)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, record["duration_ms"]) == (1000, 5000, 0, 4000, 4000)
    assert [item.id for track in project.video_tracks[1:] for item in track.clips if item.id in "abcd"] == ["c", "d"]
    after = state(project)
    command.undo()
    assert state(project) == before
    command.redo()
    assert state(project) == after


def test_other_transitions_stay_when_a_layer_with_its_own_is_nested(draw):
    project = film()
    set_transition(project, "video", "V3", right_clip_id="d", edge="in", duration_ms=300)
    command, info = nests.nest_command(project, ["d"], render=draw)
    command.redo()
    assert seams(nests.record_of(project, info["sequence_id"])["clip_transitions"]) == {("", "d")}               # 自己的淡入跟著走
    assert seams(project.studio_state["clip_transitions"]) == {("a", "b"), ("b", "c")}


def test_the_new_nest_gets_a_name_nobody_else_has(draw):
    project = film()
    names = []
    for chosen, wanted in ((["a"], ""), (["b"], "  我的片頭  "), (["c"], "嵌套序列 3"), (["d"], "")):
        command, info = nests.nest_command(project, chosen, name=wanted, render=draw)
        command.redo()
        names.append(nests.record_of(project, info["sequence_id"])["name"])
    assert names == ["嵌套序列 1", "我的片頭", "嵌套序列 3", "嵌套序列 4"]


@pytest.mark.parametrize("choose, reason", [([], "先选中"), (["不存在"], "不在时间轴"), (["a", "不存在"], "不在时间轴")])
def test_what_cannot_be_nested_says_why_and_changes_nothing(draw, choose, reason):
    project = film()
    before = state(project)
    with pytest.raises(ValueError, match=reason):
        nests.nest_command(project, choose, render=draw)
    assert state(project) == before and draw.drawn == []


def test_making_the_inside_shorter_shortens_the_clip_outside(draw):
    project = film()
    command, info = nests.nest_command(project, ["a", "b"], render=draw)
    command.redo()
    host(project, info).playback_rate, host(project, info).timeline_out_ms = 2.0, 3000                                                              # 外面是兩倍速：4 秒的內容放 2 秒
    before = state(project)
    inner = nests.subproject(project, info["sequence_id"])
    assert seams(inner.studio_state["clip_transitions"]) == {("a", "b")} and inner.cues == [] and inner.project_id != project.project_id
    inner.video_tracks[0].clips = [clip for clip in inner.video_tracks[0].clips if clip.id == "a"]
    inner.video_tracks[0].clips[0].timeline_out_ms, inner.video_tracks[0].clips[0].source_out_ms = 1000, 2000
    inner.studio_state["clip_transitions"] = []
    edit = nests.write_back_command(project, info["sequence_id"], inner, render=draw)
    assert state(project) == before
    edit.redo()
    clip, record = host(project, info), nests.record_of(project, info["sequence_id"])
    assert (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (0, 1000, 1000, 1500)
    assert record["duration_ms"] == 1000 and record["clip_transitions"] == [] and record["render"]["digest"] == "digest-2"
    asset = next(row for row in project.media_pool if row.asset_id == clip.asset_id)
    assert (asset.canonical_source, asset.fingerprint, asset.duration_ms) == ("nest-2.mkv", "digest-2", 1000)
    edit.undo()
    assert state(project) == before


def test_making_the_inside_longer_leaves_the_clip_outside(draw):
    project = film()
    command, info = nests.nest_command(project, ["a", "b"], render=draw)
    command.redo()
    outside = copy.deepcopy(host(project, info))
    inner = nests.subproject(project, info["sequence_id"])
    last = inner.video_tracks[0].clips[-1]
    last.timeline_out_ms, last.source_out_ms = last.timeline_out_ms + 1500, last.source_out_ms + 1500
    nests.write_back_command(project, info["sequence_id"], inner, render=draw).redo()
    assert host(project, info) == outside and nests.record_of(project, info["sequence_id"])["duration_ms"] == 5500


def test_a_nest_changed_inside_another_nest_comes_back_with_its_picture(draw):
    project = film()
    command, outer = nests.nest_command(project, ["a", "b", "d"], render=draw)
    command.redo()
    window = nests.subproject(project, outer["sequence_id"])
    assert nests.changed_inside(window, outer["sequence_id"]) == {}
    command, inner = nests.nest_command(window, ["d"], render=draw)
    command.redo()
    assert set(nests.changed_inside(window, outer["sequence_id"])) == {inner["sequence_id"]}
    nests.write_back_command(project, outer["sequence_id"], window, render=draw).redo()
    first = next(row for row in project.media_pool if (row.video_metadata or {}).get(nests.CLIP_KEY) == inner["sequence_id"])
    old = first.canonical_source

    window = nests.subproject(project, outer["sequence_id"])
    assert nests.changed_inside(window, outer["sequence_id"]) == {}                                      # 還沒動過
    deepest = nests.subproject(window, inner["sequence_id"])
    deepest.video_tracks[0].clips[0].transform.position_x = .25
    nests.write_back_command(window, inner["sequence_id"], deepest, render=draw).redo()
    assert set(nests.changed_inside(window, outer["sequence_id"])) == {inner["sequence_id"]}
    drawn = len(draw.drawn)
    nests.write_back_command(project, outer["sequence_id"], window, render=draw).redo()
    asset = next(row for row in project.media_pool if (row.video_metadata or {}).get(nests.CLIP_KEY) == inner["sequence_id"])
    record = nests.record_of(project, inner["sequence_id"])
    assert record["video_tracks"][0]["clips"][0]["transform"]["position_x"] == .25
    assert asset.canonical_source == record["render"]["path"] != old and asset.fingerprint == record["render"]["digest"] and len(draw.drawn) == drawn + 1


def test_an_empty_or_foreign_window_is_never_written_back(draw):
    project = film()
    command, info = nests.nest_command(project, ["a"], render=draw)
    command.redo()
    command, other = nests.nest_command(project, ["c"], render=draw)
    command.redo()
    before = state(project)
    empty = nests.subproject(project, info["sequence_id"])
    empty.video_tracks[0].clips = []
    for edited in (empty, nests.subproject(project, other["sequence_id"]), film()):
        with pytest.raises(ValueError):
            nests.write_back_command(project, info["sequence_id"], edited, render=draw)
    window = nests.subproject(project, info["sequence_id"])
    del project.studio_state[nests.KEY][info["sequence_id"]]
    with pytest.raises(KeyError):
        nests.write_back_command(project, info["sequence_id"], window, render=draw)
    with pytest.raises(KeyError):
        nests.subproject(project, info["sequence_id"])
    assert state(project)["video_tracks"] == before["video_tracks"]


def test_a_saved_project_still_has_its_nests(draw, tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = film()
    command, info = nests.nest_command(project, ["a", "b"], name="片頭", render=draw)
    command.redo()
    save_project(project, tmp_path / "工程.2byteproj")
    again = load_project(tmp_path / "工程.2byteproj")
    assert nests.record_of(again, info["sequence_id"]) == nests.record_of(project, info["sequence_id"]) and [clip.id for _track, clip in nests.host_clips(again, info["sequence_id"])] == [info["clip_id"]]
