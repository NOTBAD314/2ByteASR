"""How a clip is laid on what is under it, as steps of an edit plan (2026-12-23): blend mode, fades.

Both leave what the window's own controls leave: ``effects['blendMode']``, and the 淡入/淡出 records among the
project's transitions. Times given and returned are timeline seconds.
"""
from __future__ import annotations

from .effect_search import _bad
from .mcp_bridge import BridgeError
from .production_effects import SHORTEST_MS, _layers, _look_name, _say

BLEND_WRITES = {"set_blend_mode": "AI 混合方式", "set_fade": "AI 淡入淡出"}
SIDES = {"in": "right_clip_id", "out": "left_clip_id"}      # the clip's place in the record of a fade at that end
ENDS = {"in": "淡入", "out": "淡出"}
WHAT = {"video": "picture", "audio": "sound"}
WORDS = {"picture": "画面", "sound": "声音", "both": ""}


def _mode(name):
    """The blend mode with this id or Chinese name, in either script. ``blend_modes.known`` would read a wrong one as
    normal and so take away what the clip has."""
    from ..playback.blend_modes import GROUPS, LABELS
    from ..studio.palette_match import fold
    ids = {fold(text): mode for mode, label in LABELS.items() for text in (mode, label, label.partition("（")[0])}
    found = ids.get(fold(str(name or "")))
    if found is None:
        listed = "；".join("、".join(f"{mode}（{LABELS[mode]}）" for mode in group) for group in GROUPS)
        raise _bad(f"没有混合方式 {name}；可用的：{listed}")
    return found


def _bare_from(project, track, clip):
    """The first moment (ms) at which no picture is under a clip; None when there is one all along."""
    at = clip.timeline_in_ms
    for lane, below, _asset in sorted(_layers(project, at, clip.timeline_out_ms), key=lambda layer: layer[1].timeline_in_ms):
        if lane.z_index < track.z_index and below.timeline_in_ms <= at:
            at = max(at, below.timeline_out_ms)
    return at if at < clip.timeline_out_ms else None


def _at_end(project, media, clip, edge):
    """``(fade, transition into the neighbour)`` at one end of a clip, None for what is not there."""
    from ..timeline.studio_transitions import transition_records
    rows = {row["edge"]: row for row in transition_records(project, media) if row.get(SIDES[edge]) == clip.id}
    return rows.get(edge), rows.get("seam")


class BlendSteps:
    """Mixed into ``production_layers._Run``."""

    def _drawn(self, clip_id):
        """``(track, clip, asset)`` of a clip that shows something."""
        from ..playback.adjustment_transform import is_control
        track, clip = self._clip("", clip_id)
        if not clip.enabled:
            raise BridgeError("refused", "这个片段停用了，看不到")
        if is_control(clip.effects):
            raise BridgeError("refused", "这是控制图层，它自己没有画面；请用跟着它走的那个片段")
        return track, clip, next((item for item in self.project.media_pool if item.asset_id == clip.asset_id), None)

    # ---- the blend mode
    def set_blend_mode(self, clip_id, mode, asked=False):
        from ..playback.blend_modes import LABELS, known
        from ..projects.studio_project import asset_has_video
        from ..timeline import clip_matte, edit_ledger
        from ..timeline.object_masks import is_adjustment
        from ..timeline.studio_edit_sequence import sequence_of
        mode, (track, clip, asset) = _mode(mode), self._drawn(clip_id)
        if is_adjustment(clip, asset):
            raise BridgeError("refused", "调整图层没有混合方式，它改的是下面的画面；请对要叠上去的那个片段用")
        if asset is not None and not asset_has_video(asset):
            raise BridgeError("refused", "这个片段只有声音，没有画面")
        mattes = clip_matte.links(self.project.video_tracks)
        if mattes and mattes.serves(clip.id):
            raise BridgeError("refused", "这个片段是别的图层的遮罩，混合方式对遮罩不起作用；请对被它裁切的那个片段用")
        now, about = known(clip.effects.get("blendMode")), f"blend:{clip.id}"
        if now == mode:
            raise BridgeError("already_there", f"这个片段的混合方式已经是「{LABELS[mode]}」")
        self._wanted(about, clip.timeline_in_ms, asked)
        ours = self.mine.get((clip.id, "blend")) or edit_ledger.written(
            edit_ledger.read(self.project), sequence_of(self.project).segment_lineage, clip.id).get("e.blendMode") or "normal"
        if now != ours and not asked:
            raise BridgeError("not_wanted", f"用户自己把这个片段的混合方式设成了「{LABELS[now]}」，不要换掉；用户点名要才换（asked=true）")
        self._effects(BLEND_WRITES["set_blend_mode"], track, clip, {"blendMode": mode})
        self.mine[clip.id, "blend"] = mode
        self.told.update(what=f"混合方式：{LABELS[mode]}", about=about, span=(clip.timeline_in_ms, clip.timeline_out_ms))
        bare = None if mode == "normal" else _bare_from(self.project, track, clip)
        note = {} if bare is None else {"note": f"{_say(bare)} 秒起它下面没有画面，会和背景（没设画布背景就是黑色）混合"}
        return dict(track_id=track.id, track=track.name, clip_id=clip.id, mode=mode, name=LABELS[mode], **note)

    # ---- fades
    def set_fade(self, clip_id, in_s=None, out_s=None, what="both", asked=False):
        from ..timeline.studio_transitions import KEY, set_transition
        from .production_layers import _number, _seconds
        given = {edge: round(_number(value, f"{edge}_s", 0., 3600.) * 1000)
                 for edge, value in (("in", in_s), ("out", out_s)) if value is not None}
        if not given:
            raise _bad("in_s（淡入几秒）和 out_s（淡出几秒）至少给一个；0 是拿掉")
        if what not in WORDS:
            raise _bad("what 须是 picture（画面）、sound（声音）或 both（都要）")
        places = self._to_fade(clip_id, what)
        clip, kinds = places[0][2], {WHAT[media] for media, _track, _piece in places}
        kind = "both" if len(kinds) > 1 else kinds.pop()
        self._free_ends(places, given, asked)
        given, notes = self._that_fit(places, given)
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        edges = [edge for edge, length in given.items() if length]
        for edge in edges:
            self._wanted(f"fade:{edge}:{clip.id}", start if edge == "in" else end - given[edge], asked)
            self._wanted(f"fade:in+out:{clip.id}", start, asked)
        changes = [(media, track, piece, edge, length, fade) for media, track, piece in places for edge, length in given.items()
                   for fade, _seam in (_at_end(self.project, media, piece, edge),)
                   if length != (fade["duration_ms"] if fade else 0) or fade and fade.get("look")]
        if not changes:
            now = "、".join(f"{ENDS[edge]} {_say(length)} 秒" if length else f"没有{ENDS[edge]}" for edge, length in given.items())
            raise BridgeError("already_there", "；".join([f"没有要改的，现在就是{now}", *notes]))

        def mutate(working):
            for media, track, piece, edge, length, fade in changes:
                if length:
                    set_transition(working, media, track.id, edge=edge, duration_ms=length, look=None, **{SIDES[edge]: piece.id})
                else:
                    working.studio_state[KEY] = [row for row in working.studio_state[KEY] if row.get("id") != fade["id"]]
        self._graph(BLEND_WRITES["set_fade"], mutate)
        for media, _track, piece, edge, length, _fade in changes:
            if length:
                fade, _seam = _at_end(self.project, media, piece, edge)
                self.mine[fade["id"]] = {"look": None, "duration": fade["duration_ms"]}
        reach = {edge: max([given[edge], *(fade["duration_ms"] for *_rest, at, _length, fade in changes if fade and at == edge)])
                 for edge in given}
        self.told.update(what="、".join(f"{WORDS[kind]}{ENDS[edge]} {_say(length)} 秒" if length else f"拿掉{WORDS[kind]}{ENDS[edge]}"
                                       for edge, length in given.items()),
                         about=f"fade:{'+'.join(edges)}:{clip.id}" if edges else "",
                         span=(start if "in" in given else end - reach["out"], end if "out" in given else start + reach["in"]))
        media, track, _clip = places[0]
        if media == "video" and any(other.timeline_out_ms == start and "in" in edges or other.timeline_in_ms == end and "out" in edges
                                    for other in track.clips):
            notes.append("旁边紧接着别的片段：画面会淡到黑或下面的画面，不会和它叠在一起；要叠化用 add_transition")
        shown = {f"{edge}_s": _seconds(fade["duration_ms"]) if fade else 0. for edge in ENDS
                 for fade, _seam in (_at_end(self.project, media, clip, edge),)}
        return dict(track_id=track.id, track=track.name, clip_id=clip.id, what=kind, **shown,
                    **({"note": "；".join(notes)} if notes else {}))

    def _to_fade(self, clip_id, what):
        """``[(media, track, clip)]``: the picture first, the sounds that go with it; or a sound of its own."""
        from ..projects.studio_project import asset_has_video
        from ..timeline.edit_ledger import sounds_of
        from ..timeline.studio_track_gain import audio_track_locked
        project = self.project
        found = [("audio", track, clip) for track in project.audio_tracks for clip in track.clips if clip.id == str(clip_id)]
        if not found:
            track, clip, asset = self._drawn(clip_id)
            found = [("video", track, clip)] if asset is None or asset_has_video(asset) else []
            found += [("audio", *sound) for sound in sounds_of(project).get(clip.id, ())]
        found = [place for place in found if what in ("both", WHAT[place[0]])]
        if not found:
            raise BridgeError("refused", f"这个片段没有{WORDS[what] or '画面和声音'}")
        for media, track, _clip in found:
            if media == "audio" and audio_track_locked(project, track.id):
                raise BridgeError("locked", f"声音在轨道「{track.name}」上，它已锁定，请先在 Studio 里解锁"
                                  + ("；只要画面淡就用 what=picture" if len(found) > 1 else ""))
        return found

    def _free_ends(self, places, given, asked):
        """Refuse to change a person's own fade, or to fade an end that a transition already joins to the next clip."""
        for media, _track, piece in places if not asked else ():
            for edge, length in given.items():
                fade, seam = _at_end(self.project, media, piece, edge)
                whose = WORDS[WHAT[media]]
                if fade and not self._ai_transition(fade):
                    raise BridgeError("not_wanted", f"用户自己给{whose}加了{_look_name(fade)} {_say(fade['duration_ms'])} 秒，"
                                                    "不要改；用户点名要才改（asked=true）")
                if seam and length:
                    cut = piece.timeline_in_ms if edge == "in" else piece.timeline_out_ms
                    raise BridgeError("refused", f"{_say(cut)} 秒的剪接点上{whose}已经有转场「{_look_name(seam)}」，再加{ENDS[edge]}"
                                                 "会叠在一起；先拿掉那个转场，用户点名要叠才用 asked=true")

    def _that_fit(self, places, given):
        """``(lengths, notes)``: a fade ends where the one at the other end begins, or both would darken the middle."""
        clip, wanted = places[0][2], sum(given.values())
        length = clip.timeline_out_ms - clip.timeline_in_ms
        others = [(fade["duration_ms"], ENDS[edge]) for media, _track, piece in places for edge in ENDS if edge not in given
                  for fade, _seam in (_at_end(self.project, media, piece, edge),) if fade]
        taken, other = max(others, default=(0, ""))
        fitted = {edge: ms if wanted <= length - taken else ms * (length - taken) // wanted for edge, ms in given.items()}
        there = f"片段只有 {_say(length)} 秒" + (f"，{other}已经占了 {_say(taken)} 秒" if taken else "")
        if any(given[edge] and ms < SHORTEST_MS for edge, ms in fitted.items()):
            raise _bad(f"{there}，放不下：每一个淡入淡出至少要 {_say(SHORTEST_MS)} 秒")
        return fitted, [] if fitted == given else [
            f"{there}，实际是" + "、".join(f"{ENDS[edge]} {_say(ms)} 秒" for edge, ms in fitted.items())]
