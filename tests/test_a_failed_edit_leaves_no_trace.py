"""一次編輯不是整個成功，就是完全沒發生：中途失敗後，工程、選取、畫面索引都要和之前一模一樣，下一次編輯也要正常。"""
import copy
import json
import random

import pytest

from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleStyle,
                                                SubtitleProject, VideoClip, VideoTrack)
from twobyteasr.projects.studio_runtime_state import DirtyDomain as D
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions


def project():
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), speakers=[StudioSpeaker("S0", "甲"), StudioSpeaker("S1", "乙")],
                        cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 800, f"第{n}句", speaker_id="S0") for n in range(8)])
    p.media_pool = [MediaAsset("m", "a.mp4", duration_ms=60_000)]
    p.video_tracks = [VideoTrack("V1", "V1", clips=[VideoClip("v", "m", 0, 9000, 0, 9000)])]
    p.audio_tracks = [AudioTrack("A1", "A1", clips=[AudioClip("s", "m", 0, 9000, 0, 9000)])]
    p.studio_state.update(one={"a": [1, 2]}, two=2)
    p.generation_metadata.update(translations={"c1": "譯文"}, note={"x": 1})
    p.validate()
    ensure_independent_captions(p)  # 工作室打開任何工程時都會先做這一步
    return p


def everything(p):
    payload = json.loads(json.dumps(p.to_dict(), ensure_ascii=False))
    payload.pop("updated_at", None)
    return payload


def indexes_agree(p):
    """索引裡的字幕就是工程裡的字幕，任何時間點查到的都對。"""
    state = state_for(p)
    assert state.cue_by_id.keys() == {cue.id for cue in p.cues} and all(state.cue_by_id[cue.id] is cue for cue in p.cues)
    for moment in range(0, 9000, 250):
        assert {cue.id for cue in state.cues_at(moment)} == {cue.id for cue in p.cues if cue.start_ms <= moment < cue.end_ms}


CUES = D.CUE_CONTENT | D.CUE_TIMING


def edit_text(p, pick):
    cue = pick.choice(p.cues[:4])
    cue.text, cue.start_ms = "改過", cue.start_ms + 37
    cue.transform["position_x"] = pick.random()


def edit_list(p, pick):
    p.cues.pop(pick.randrange(4))
    p.cues.insert(1, StudioCue(f"new{pick.random()}", 1, 500, "新的"))
    p.cues[0].text = "也改"


def edit_styles(p, pick):
    p.styles.append(SubtitleStyle("另一個", "另一個"))
    p.styles[0].font_size += 7
    p.effects["fx"] = {"x": pick.random()}


def edit_metadata(p, pick):
    p.studio_state["one"]["a"].append(3)
    p.studio_state.pop("two", None)
    p.studio_state["three"] = 3
    p.generation_metadata["translations"]["c1#v"] = "別的譯文"
    p.generation_metadata.pop("note", None)
    p.render_settings["fps"] = pick.randint(1, 99)
    p.media.duration_ms += 1


def edit_media(p, pick):
    p.video_tracks[0].clips[0].timeline_out_ms = 5000
    p.audio_tracks.append(AudioTrack("A2", "A2", clips=[]))
    p.media_pool[0].display_name = "換了名字"


KINDS = [(CUES, edit_text), (D.CUE_MODEL, edit_list), (D.CUE_STYLE, edit_styles), (D.PROJECT_METADATA, edit_metadata), (D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_POOL, edit_media)]
FOUR = [f"c{n}#v" for n in range(4)]


class Failed(Exception):
    pass


def attempt(p, chosen, pick, *, nested=False, scoped=False):
    state = state_for(p)
    ids = FOUR if scoped and not any(domain & D.CUE_MODEL for domain, _ in chosen) else ()
    with pytest.raises(Failed):
        with state.transaction(p, action_id="test", dirty=chosen[0][0], affected_cue_ids=ids, selection_after="c7#v") as outer:
            chosen[0][1](p, pick)
            for domain, change in chosen[1:]:
                if nested:
                    with state.transaction(p, action_id="inner", dirty=domain, affected_cue_ids=ids):
                        change(p, pick)
                else:
                    outer.mark_dirty(domain, cue_ids=ids)
                    change(p, pick)
            raise Failed


@pytest.mark.parametrize("nested", [False, True], ids=["one step", "steps inside steps"])
@pytest.mark.parametrize("scoped", [False, True], ids=["whole project", "named captions"])
def test_whatever_was_being_changed_comes_back(nested, scoped):
    pick = random.Random(f"{nested}{scoped}")
    for _ in range(40):
        p = project()
        state = state_for(p)
        state.selected_cue_id = "c2#v"
        told = []
        state.subscribe(told.append)
        before, revision = everything(p), state.revision
        # 只宣告自己會動的那一類；別類在宣告之後才動
        chosen = pick.sample(KINDS, pick.randint(1, len(KINDS)))
        attempt(p, chosen, pick, nested=nested, scoped=scoped)
        assert everything(p) == before and state.selected_cue_id == "c2#v"
        assert told == [] and state.revision == revision and state._active is None
        indexes_agree(p)
        with state.transaction(p, action_id="next", dirty=CUES, affected_cue_ids=["c3#v"]):
            next(cue for cue in p.cues if cue.id == "c3#v").text = "下一次正常"
        indexes_agree(p)
        assert [delta.action_id for delta in told] == ["next"] and everything(p)["cues"][3]["text"] == "下一次正常"


@pytest.mark.parametrize("domain, damage, message", [
    (D.CUE_MODEL, lambda p: p.cues.append(StudioCue("c0#v", 0, 500, "同一個編號")), "duplicate"),
    (CUES, lambda p: setattr(p.cues[1], "end_ms", 0), ""),
    (D.CUE_STYLE, lambda p: setattr(p.styles[0], "id", ""), "style.id"),
    (D.CUE_STYLE, lambda p: setattr(p.styles[0], "font_size", "很大"), ""),
    (D.VIDEO_TRACKS, lambda p: setattr(p.video_tracks[0].clips[0], "asset_id", "沒有這個素材"), ""),
], ids=["same id twice", "ends before it starts", "style without a name", "impossible size", "missing material"])
def test_an_edit_that_would_break_the_project_is_refused_whole(domain, damage, message):
    p = project()
    before, told = everything(p), []
    state_for(p).subscribe(told.append)
    with pytest.raises((ValueError, KeyError), match=message or None):
        with state_for(p).transaction(p, action_id="bad", dirty=domain | CUES):
            p.cues[5].text = "同一步裡正常的部分"
            damage(p)
    assert everything(p) == before and told == []
    indexes_agree(p)


def test_named_settings_come_back_even_when_an_inner_step_reaches_further():
    """外層只說會改 ``one``；內層又改了別的設定。整步失敗時，全部都要回來。"""
    for inner in (dict(studio_state_keys=("two", "new")), dict()):
        p = project()
        before, state = everything(p), state_for(p)
        with pytest.raises(Failed):
            with state.transaction(p, action_id="outer", dirty=D.PROJECT_METADATA, studio_state_keys=("one",), generation_metadata_keys=("translations",)):
                p.studio_state["one"]["a"].append(9)
                p.generation_metadata["translations"]["c1#v"] = "外層改的"
                with state.transaction(p, action_id="inner", dirty=D.PROJECT_METADATA, **inner):
                    p.studio_state["two"], p.studio_state["new"] = "內層", 1
                    if not inner:
                        p.generation_metadata["note"]["x"] = 2
                        p.render_settings["fps"] = 5
                raise Failed
        assert everything(p) == before


def test_everything_done_in_one_step_is_announced_once_after_it_is_true():
    p = project()
    state, told = state_for(p), []
    state.subscribe(lambda delta: told.append((delta, [cue.text for cue in p.cues], set(state.cue_by_id))))
    with state.transaction(p, action_id="Big Step!", dirty=CUES, affected_cue_ids=["c1#v"], affected_ranges=[(-5, 100)], selection_after="c4#v"):
        p.cues[1].text = "一"
        with state.transaction(p, action_id="inner", dirty=D.CUE_MODEL, affected_cue_ids=["c2#v"], affected_ranges=[(5, 6)], selection_after="c5#v"):
            p.cues.pop(2)
        assert told == []
    (delta, texts, known), = told
    assert delta.action_id == "big_step" and delta.affected_cue_ids >= {"c1#v", "c2#v"} and delta.touches(D.CUE_MODEL) and delta.touches(D.CUE_CONTENT)
    assert delta.affected_ranges == ((0, 100), (5, 6)) and (delta.selection_after, state.selected_cue_id) == ("c5#v", "c5#v")
    assert texts[1] == "一" and "c2#v" not in known and len(texts) == 7


def test_a_broken_panel_does_not_undo_or_block_the_edit():
    p = project()
    state, told = state_for(p), []

    def broken(_delta):
        raise RuntimeError("panel")
    state.subscribe(broken)
    state.subscribe(told.append)
    with pytest.warns(RuntimeWarning, match="panel"):
        with state.transaction(p, action_id="edit", dirty=CUES, affected_cue_ids=["c1#v"]):
            p.cues[1].text = "一"
    assert p.cues[1].text == "一" and len(told) == 1 and state.subscriber_errors


def test_editing_a_caption_withdraws_only_its_own_keep_it_empty_decision():
    p = project()
    p.studio_state["intentional_empty_sources"] = {"c1#v": True, "c2#v": True}
    state = state_for(p)
    with state.transaction(p, action_id="look", dirty=D.CUE_STYLE, affected_cue_ids=["c1#v"]):
        pass
    assert set(p.studio_state["intentional_empty_sources"]) == {"c1#v", "c2#v"}
    with state.transaction(p, action_id="edit", dirty=D.CUE_CONTENT, affected_cue_ids=["c1#v"]):
        p.cues[1].text = "有字了"
    assert set(p.studio_state["intentional_empty_sources"]) == {"c2#v"}


def test_versions_move_only_for_what_really_changed():
    """播放、檢查、翻譯各自看自己的版本號決定要不要重做；選取字幕不該讓它們重做，改字一定要。"""
    p = project()
    state = state_for(p)

    def moved(domain, ids=("c1#v",)):
        before = state.playback_revision, state.qc_revision, state.language_source_revision, state.presentation_revision, state.content_revisions.get("c1#v")
        with state.transaction(p, action_id="x", dirty=domain, affected_cue_ids=ids):
            pass
        after = state.playback_revision, state.qc_revision, state.language_source_revision, state.presentation_revision, state.content_revisions.get("c1#v")
        return [a != b for a, b in zip(before, after)]
    assert moved(D.CUE_SELECTION | D.TIMELINE_PIXELS) == [False] * 5
    assert moved(D.CUE_CONTENT) == [True, True, True, False, True]
    assert moved(D.CUE_CONTENT, ("c2#v",))[4] is False
    assert moved(D.CUE_STYLE) == [True, True, False, True, False]
    assert moved(D.VIDEO_TRACKS, ()) == [True, True, False, False, False]
    assert moved(D.AUTOSAVE) == [False] * 5


def test_a_copy_of_the_project_is_edited_on_its_own():
    p = project()
    told = []
    state_for(p).subscribe(told.append)
    twin = copy.deepcopy(p)
    before = everything(p)
    with state_for(twin).transaction(twin, action_id="twin", dirty=D.CUE_MODEL, affected_cue_ids=["c1#v"]):
        twin.cues.pop(1)
    assert everything(p) == before and told == [] and state_for(twin) is not state_for(p)
    indexes_agree(p)
    indexes_agree(twin)
