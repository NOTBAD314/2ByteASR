"""Cutting as steps of an edit plan (2026-12-23): split, trim, move, delete, cut out, speed.

Each step runs the command the window's own handles and keys run, so a person undoes and changes the result like their
own. On the main track what follows closes up, with its captions and sounds: a hole there is a black picture. Such a
step is listed as one only Ctrl+Z takes back. On any other track nothing else moves.

Whose a clip is decides what may be done without being asked: the recording may be split, shortened and played faster
where nobody speaks; what a person put there or changed is left alone; what a cut sheet placed is changed in the sheet.
Times given and returned are timeline seconds.
"""
from __future__ import annotations

from .mcp_bridge import BridgeError
from .production_effects import SHORTEST_MS, _say

CLIP_WRITES = {"split_clip": "AI 切开片段", "trim_clip": "AI 修剪片段", "move_clip": "AI 移动片段", "delete_clip": "AI 删除片段",
               "cut_out": "AI 删掉一段时间", "set_clip_speed": "AI 改片段速度"}
FAR_MS = 86_400_000             # past any film: a picture may be as long as one likes
MOST_NAMED = 6
ALL_OF_IT = "用户点名要连它一起删，才用 cut_out 带 asked=true"
SHEET_TIMES = {"picture": "in、out（或 dur）和 speed", "layer": "at 和 dur", "sound": "at 和 dur", "music": "from 和 to"}


def _refused(message):
    return BridgeError("refused", message)


def _listed(names) -> str:
    names = list(dict.fromkeys(names))
    return "、".join(names[:MOST_NAMED]) + (f" 等 {len(names)} 个" if len(names) > MOST_NAMED else "")


def _overlaps(clip, start, end) -> bool:
    return clip.timeline_in_ms < end and clip.timeline_out_ms > start


def _free_start(others, length, near) -> int:
    """The start nearest to ``near`` where ``length`` fits between the other clips of a track."""
    starts, cursor = [], 0
    for other in sorted(others, key=lambda clip: clip.timeline_in_ms):
        if other.timeline_in_ms - cursor >= length:
            starts.append(min(max(near, cursor), other.timeline_in_ms - length))
        cursor = max(cursor, other.timeline_out_ms)
    return min([*starts, max(near, cursor)], key=lambda start: abs(start - near))


class ClipSteps:
    """Mixed into ``production_layers._Run``: one method per tool.

    ``self.writing``: the list of the AI's edits as the earlier steps left it. The project's own copy gets it when the
    whole plan is done."""

    # ---------------------------------------------------------------- which clip, and whose

    def _piece(self, clip_id):
        """``(kind, track, clip)`` of a video clip, or of a sound that stands on its own."""
        from ..timeline import audio_clip_trim
        project, wanted = self.project, str(clip_id)
        found = next(((kind, track, clip) for kind, tracks in (("video", project.video_tracks), ("audio", project.audio_tracks))
                      for track in tracks for clip in track.clips if clip.id == wanted), None)
        if found is None:
            raise BridgeError("not_found", f"找不到片段 {wanted}；请先用 inspect_timeline_layers 或 get_cut_context 读现在的时间轴")
        kind, track, clip = found
        if kind == "audio" and (belongs := audio_clip_trim.owner(project, clip.id)):
            _lane, picture = belongs
            raise _refused(f"这段声音是画面「{self._name(picture)}」自己的：clip_id 给画面的 {picture.id}，声音会跟着一起改")
        self._unlocked(track, clip)
        return kind, track, clip

    def _unlocked(self, track, clip=None):
        from ..timeline.studio_clip_edit import video_track_locked
        lanes = [track, *(lane for lane in self.project.audio_tracks if clip is not None
                          and any(sound.linked_video_clip_id == clip.id for sound in lane.clips))]
        locked = next((lane for lane in lanes if video_track_locked(self.project, lane)), None)
        if locked is not None:
            raise BridgeError("locked", f"轨道「{locked.name or locked.id}」锁住了，请用户先在工作台里解锁")

    def _asset(self, clip):
        return next((asset for asset in self.project.media_pool if asset.asset_id == clip.asset_id), None)

    def _name(self, clip) -> str:
        from ..timeline.cut_compile import clip_name
        return clip_name(clip, self._asset(clip))

    def _place(self, track, clip) -> str:
        return f"「{self._name(clip)}」（{track.name or track.id}，{_say(clip.timeline_in_ms)}–{_say(clip.timeline_out_ms)} 秒）"

    def _is_main(self, track) -> bool:
        from ..timeline.studio_media_pool import primary_video_track_id
        return track.id == primary_video_track_id(self.project)

    def _may(self, piece, doing, asked, free=False):
        """Refuse to change what a person placed or worked on, unless they asked for exactly this. ``free``: allowed on
        the recording itself."""
        from ..timeline import cut_compile as cc, cut_sheet as cs, edit_ledger as el
        from ..timeline.cut_ripple import recordings
        kind, track, clip = piece
        table = self.writing.table
        key = cc.ai_clips(self.project, table).get(clip.id)
        if key is not None and cs.is_item_key(key):
            raise _refused(self._in_the_sheet(key, clip, doing))
        if asked:
            return
        only = f"；用户点名要{doing}它才带 asked=true"
        if key is not None:
            changed = el.hand(self.writing.state, table["objects"][key])
            if changed:
                raise _refused(f"{self._place(track, clip)}是你加的，但{el.told(changed, who='用户')}{only}")
            return
        if any(row[2].id == clip.id for row in cc.recording_pieces(self.project, table)):
            if not (free and kind == "video"):
                raise _refused(f"{self._place(track, clip)}是录像本身，这样改会和字幕对不上{only}")
            return
        if free and doing != "删" and clip.id in recordings(self.project, table):     # another file they shot; not to take it out
            return
        raise _refused(f"{self._place(track, clip)}是用户放的，不要自己{doing}{only}")

    def _in_the_sheet(self, key, clip, doing) -> str:
        from ..timeline import cut_sheet as cs
        shot, role, item = key.split("/")
        where = f"music 里的 {item}" if shot == cs.MUSIC else f"镜头 {shot} 的 {cs.ROLES[role][0]} 里的 {item}"
        how = "拿掉它" if doing == "删" else f"改它的 {SHEET_TIMES.get(role, 'at 和 dur')}"
        return (f"「{self._name(clip)}」是剪辑稿放的，位置和长度由剪辑稿决定，这里改了下次应用又会回去。"
                f"在剪辑稿{where}{how}，再整份交给 apply_cut_sheet（先用 get_cut_context 读现在的剪辑稿）")

    # ---------------------------------------------------------------- times

    def _frame(self, track, clip, ms, extending=False) -> int:
        """The nearest moment where a frame of the clip begins. A sound stops on the millisecond."""
        from ..timeline.media_edit_time import asset_frame_rate, frame_time
        from ..timeline.studio_clip_edit import split_origin
        if all(lane.id != track.id for lane in self.project.video_tracks):
            return ms
        asset = self._asset(clip)
        origin = None if extending else split_origin(self.project, track, clip)
        return frame_time(clip, ms, asset_frame_rate(asset), origin=origin, extending=extending)[0]

    def _film_frame(self, ms) -> int:
        """A moment of the film on a frame of the main track's picture; an edge stays where it is."""
        for track in self.project.video_tracks:
            if self._is_main(track):
                for clip in track.clips:
                    if clip.timeline_in_ms < ms < clip.timeline_out_ms:
                        return self._frame(track, clip, ms)
        return ms

    # ---------------------------------------------------------------- what an edit changed besides

    def _state(self):
        from ..projects.document_read import read_cues
        from ..timeline import cut_compile as cc
        from .production_effects import transitions_on
        assets = {asset.asset_id: asset for asset in self.project.media_pool}
        return dict(clips={clip.id: (clip.timeline_in_ms, clip.source_in_ms, clip.source_out_ms,
                                     cc.clip_name(clip, assets.get(clip.asset_id)))
                           for _kind, _track, clip in cc.timeline_clips(self.project)},
                    cues={cue.id: (cue.start_ms, cue.end_ms, cue.speaker_id) for cue in read_cues(self.project)},
                    transitions={row["transition_id"]: row for row in transitions_on(self.project)})

    def _lost_transitions(self, before) -> list:
        now = {row["transition_id"] for row in self._transitions()}
        lost = {seam: _listed([f"{row['start_s']:g} 秒的「{row['name'] or '转场'}」" for key, row in before["transitions"].items()
                               if key not in now and (row["edge"] == "seam") == seam]) for seam in (True, False)}
        return [f"{said}：{lost[seam]}" for seam, said in ((True, "两边不再相接，少了转场"), (False, "跟着那段画面一起没了")) if lost[seam]]

    def _transitions(self):
        from .production_effects import transitions_on
        return transitions_on(self.project)

    def _moving_picture(self, clip) -> bool:
        from ..timeline.video_keyframes import MOTION
        return any(len(points) > 1 for points in ((clip.effects or {}).get(MOTION) or {}).values())

    def _spoken(self, start, end) -> list:
        """The captions said between two moments, in order."""
        from ..projects.document_read import read_cues
        from ..timeline.edit_ledger import SLACK_MS
        return [cue for cue in read_cues(self.project) if cue.start_ms < end - SLACK_MS and cue.end_ms > start + SLACK_MS]

    def _staying_captions(self, start) -> list:
        """The person switched following off for these speakers: their captions do not move with a cut."""
        from ..projects.document_read import read_cues
        from ..timeline.studio_caption_timeline import DISABLED_KEY
        off = set(self.project.studio_state.get(DISABLED_KEY) or ())
        count = sum(cue.speaker_id in off and cue.end_ms > start for cue in read_cues(self.project)) if off else 0
        return [f"有 {count} 句字幕的轨道关掉了「跟着剪辑移动」，留在原处"] if count else []

    def _pieces_known(self, before):
        """After a cut: what the plan's earlier steps know of a clip holds for its pieces, under the ids they have now."""
        from ..timeline.studio_edit_sequence import sequence_of
        lineage = sequence_of(self.project).segment_lineage
        for key, value in list(self.mine.items()):
            if isinstance(key, tuple):
                self.mine.update({(piece, key[1]): value for piece, wholes in lineage.items()
                                  if key[0] in wholes and (piece, key[1]) not in self.mine})
        now = self._state()["clips"]
        renamed = {}
        for gone in before["clips"].keys() - now.keys():
            _start, first, last, _name = before["clips"][gone]
            whole = next((name for name in self.writing.state.lineage.get(gone, ()) if name in now
                          and first <= now[name][1] and now[name][2] <= last), None)
            if whole is not None:
                renamed[gone] = whole
        for result in self.done if renamed else ():
            result.update({name: renamed[result[name]] for name in ("clip_id", "left_clip_id", "right_clip_id")
                           if result.get(name) in renamed})
        return renamed

    # ---------------------------------------------------------------- the main track

    def _cut(self, ranges, hint, own="", everything=False) -> dict:
        """Cut ``ranges`` out of the whole film. What went with them, for the answer: ``notes`` among it. ``own``: the clip
        this is about; ``everything``: the person asked to lose whatever lies there. ``hint``: how to get that."""
        from ..timeline import cut_compile as cc, cut_sheet as cs
        from ..timeline.cut_ripple import cut_out, locked_after, long_sounds, recording_ids, sound_notes
        from ..timeline.studio_edit_sequence import sequence_of
        main = next((track for track in self.project.video_tracks if self._is_main(track)), None)
        if main is None or not main.clips:
            raise _refused("这部片的主轨上没有画面，没有可以删的时间段")
        if all(any(start <= clip.timeline_in_ms and clip.timeline_out_ms <= end for start, end in ranges) for clip in main.clips):
            raise _refused("这样主画面一点都不剩了")
        if locked := locked_after(self.project, ranges[0][0], self.locked_speakers):
            raise BridgeError("locked", "；".join(locked[:MOST_NAMED]))
        from ..studio.cut_safety import in_the_way, refusal
        if why := refusal(in_the_way(self.project, ranges)):
            raise _refused(why)
        before, notes = self._state(), self._staying_captions(ranges[0][0])
        table, ours = self.writing.table, cc.ai_clips(self.project, self.writing.table)
        whats = {clip_id: table["objects"][key]["what"] for clip_id, key in ours.items()}
        mentioned = before["clips"].keys() - {own} - recording_ids(self.project, table)
        beside, music = long_sounds(self.project, ranges, table)
        try:
            cut_out(self.project, ranges, self.writing, label="AI 删掉一段时间", sounds_label="AI 声音跟着删段前移",
                    named=before["clips"].keys() if everything else {own}, locked_speakers=self.locked_speakers)
        except cs.CutSheetError as error:
            raise _refused(f"{error}；{hint}") from None
        renamed, now = self._pieces_known(before), self._state()
        lineage = sequence_of(self.project).segment_lineage
        left = {whole for piece in now["clips"] for whole in (piece, *lineage.get(piece, ()))} | renamed.keys()
        gone = [clip_id for clip_id in before["clips"] if clip_id in mentioned and clip_id not in left]
        for said, names in (("你之前加在这段里的也一起没了", [whats[clip_id] for clip_id in gone if clip_id in whats]),
                            ("用户放在这段里的也一起删了", [f"「{before['clips'][clip_id][3]}」" for clip_id in gone if clip_id not in whats])):
            if names:
                notes.append(f"{said}：{_listed(names)}")
        notes += sound_notes(beside, music)
        notes += self._lost_transitions(before)
        was, cues = before["cues"], now["cues"]
        shorter = [key for key in was if key in cues and cues[key][1] - cues[key][0] < was[key][1] - was[key][0]]
        return dict(notes=notes, captions_removed=[key for key in was if key not in cues], captions_shortened=shorter,
                    **({"renamed": renamed} if renamed else {}))

    def _answer(self, result, notes) -> dict:
        return {**result, **({"note": "；".join(notes)} if notes else {})}

    # ---------------------------------------------------------------- tools

    def split_clip(self, clip_id, at_s, asked=False):
        from ..timeline.studio_clip_edit import clip_edit_command
        from .production_layers import _bad, _ms, _seconds
        piece = kind, track, clip = self._piece(clip_id)
        if kind == "audio":
            raise _refused("单独的声音不能切开。要去掉开头或结尾用 trim_clip，整段去掉用 delete_clip，"
                           "要和画面一起去掉一段时间用 cut_out")
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        at = _ms(at_s, "at_s")
        if start < at < end:
            at = self._frame(track, clip, at)
        if not start < at < end:
            raise _bad(f"at_s 要在片段里面：{self._place(track, clip)}")
        self._may(piece, "切", asked, free=True)
        name, before, known = self._name(clip), self._state(), {other.id for other in track.clips}
        self.push(clip_edit_command(self.project, track.id, "split", clip_id=clip.id, time_ms=at,
                                    locked_speakers=self.locked_speakers))
        right = next(other.id for lane in self.project.video_tracks if lane.id == track.id for other in lane.clips
                     if other.id not in known)
        self._pieces_known(before)
        self.told.update(what=f"在 {_say(at)} 秒切开「{name}」", about="split", span=(at, at), fixed=True)
        return dict(track_id=track.id, clip_id=right, left_clip_id=clip.id, right_clip_id=right, at_s=_seconds(at),
                    left=[_seconds(start), _seconds(at)], right=[_seconds(at), _seconds(end)])

    def trim_clip(self, clip_id, start_s=None, end_s=None, asked=False):
        from ..timeline.audio_clip_trim import room, trim_command
        from ..timeline.studio_clip_edit import clip_edit_command
        from .production_layers import _bad, _find, _ms, _seconds
        piece = kind, track, clip = self._piece(clip_id)
        if start_s is None and end_s is None:
            raise _bad("start_s（新的开始）和 end_s（新的结束）至少给一个，都是时间轴上的秒数")
        was, name, (low, high) = (clip.timeline_in_ms, clip.timeline_out_ms), self._name(clip), room(self.project, track, clip)
        edges = []
        for given, field, old in ((start_s, "start_s", was[0]), (end_s, "end_s", was[1])):
            ms = old if given is None else _ms(given, field)
            if not low <= ms <= high:
                raise _refused(f"{self._place(track, clip)}只能在 " + (f"{_say(low)}–{_say(high)} 秒之间" if high < FAR_MS else
                                                                f"{_say(low)} 秒以后") + "：再往外没有素材，或者是别的片段")
            if ms != old:
                ms = min(high, max(low, self._frame(track, clip, ms, extending=not was[0] <= ms <= was[1])))
            edges.append(ms)
        start, end = edges
        if end - start < SHORTEST_MS:
            raise _bad(f"剪完至少要留 {SHORTEST_MS / 1000:g} 秒；整段不要就用 delete_clip")
        if (start, end) == was:
            raise _bad(f"它现在就是 {_say(start)}–{_say(end)} 秒")
        main, inward = self._is_main(track), start >= was[0] and end <= was[1]
        self._may(piece, "剪", asked, free=main and inward)
        said = "、".join(f"{edge}{'剪掉' if less > 0 else '放长'} {_say(abs(less))} 秒"
                        for edge, less in (("开头", start - was[0]), ("结尾", was[1] - end)) if less)
        result = dict(track_id=track.id, clip_id=clip.id)
        if main:
            notes = self._trim_main(track, clip, was, start, end, result)
            _track, clip = _find(self.project, clip.id)
            self.told.update(what=f"「{name}」{said}", about="trim", span=(clip.timeline_in_ms, clip.timeline_out_ms), fixed=True)
            return self._answer({**result, "start_s": _seconds(clip.timeline_in_ms), "end_s": _seconds(clip.timeline_out_ms)}, notes)
        self._wanted(f"trim:{clip.id}", start, asked)
        before = self._state()
        self.push(trim_command(self.project, {clip.id: (start, end)}) if kind == "audio" else clip_edit_command(
            self.project, track.id, "trim", clip_id=clip.id, start=start, end=end, locked_speakers=self.locked_speakers))
        self.told.update(what=f"「{name}」{said}", about=f"trim:{clip.id}")
        return self._answer({**result, "start_s": _seconds(start), "end_s": _seconds(end)}, self._lost_transitions(before))

    def _trim_main(self, track, clip, was, start, end, result) -> list:
        """Longer into the free place beside it, shorter by cutting that time out of the film."""
        from ..timeline.studio_clip_edit import clip_edit_command
        from .production_layers import _seconds
        before, wider = self._state(), (min(start, was[0]), max(end, was[1]))
        if wider != was:
            self.push(clip_edit_command(self.project, track.id, "trim", clip_id=clip.id, start=wider[0], end=wider[1],
                                        locked_speakers=self.locked_speakers))
        ranges = [stretch for stretch in ((was[0], start), (end, was[1])) if stretch[1] > stretch[0]]
        if not ranges:
            return self._lost_transitions(before)
        cut = self._cut(ranges, ALL_OF_IT, clip.id)
        notes = cut.pop("notes")
        less = sum(last - first for first, last in ranges)
        result.update(cut, cut_s=_seconds(less))
        return [f"主轨上剪掉的时间整部片一起去掉，后面的画面、字幕和声音提前了 {_say(less)} 秒，后面的时间要重新读", *notes]

    def move_clip(self, clip_id, to_s=None, track_id="", asked=False):
        from ..timeline.studio_clip_edit import clip_edit_command, reassign_clips_command
        from ..timeline.studio_selection import ClipSelection, move_selection_command
        from .production_layers import _bad, _ms, _seconds
        piece = kind, track, clip = self._piece(clip_id)
        if to_s is None and not track_id:
            raise _bad("to_s（新的开始时间，秒）和 track_id（新的轨道）至少给一个")
        target = self._lane(kind, track_id) if track_id else track
        if kind == "audio" and target.id != track.id:
            raise _refused("单独的声音只能在自己的轨道上移动，不能换轨道：不给 track_id，只给 to_s")
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        to, length, name = start if to_s is None else _ms(to_s, "to_s"), end - start, self._name(clip)
        if to == start and target.id == track.id:
            raise _bad(f"它现在就在 {_say(start)} 秒")
        self._may(piece, "移", asked)
        self._unlocked(target)
        if target.id != track.id:
            self._takes_its_sound(track, target)
        self._room_for(target, clip, to, length)
        self._wanted(f"move:{clip.id}", to, asked)
        main, before, spoken = self._is_main(track) or self._is_main(target), self._state(), self._spoken(start, end)
        if kind == "audio":
            command = move_selection_command(self.project, ClipSelection(audio_ids={clip.id}), to - start)
        elif target.id == track.id:
            command = clip_edit_command(self.project, track.id, "move", clip_id=clip.id, start=to,
                                        locked_speakers=self.locked_speakers)
        else:
            command = reassign_clips_command(self.project, track.id, target.id, [clip.id], start=to,
                                             locked_speakers=self.locked_speakers)
        self.push(command)
        notes = self._lost_transitions(before)
        if self._is_main(track):
            notes.append(f"主轨 {_say(start)}–{_say(end)} 秒空出来了，没有别的画面盖住的地方是黑的")
            if spoken:
                notes.append(f"那里的 {len(spoken)} 句字幕留在原处（{_listed([str(cue.id) for cue in spoken])}）")
        self.told.update(about=f"move:{clip.id}", what=f"「{name}」移到"
                         + (f"轨道「{target.name or target.id}」" if target.id != track.id else "")
                         + (f" {_say(to)} 秒" if to != start else ""))
        if main:
            self.told.update(about="move", span=(to, to + length), fixed=True)
        return self._answer(dict(track_id=target.id, track=target.name, clip_id=clip.id, start_s=_seconds(to),
                                 end_s=_seconds(to + length), was_start_s=_seconds(start)), notes)

    def _lane(self, kind, track_id):
        tracks, others = ((self.project.video_tracks, self.project.audio_tracks) if kind == "video" else
                          (self.project.audio_tracks, self.project.video_tracks))
        lane = next((track for track in tracks if track.id == str(track_id)), None)
        if lane is None:
            if any(track.id == str(track_id) for track in others):
                raise _refused("画面只能放在画面轨道上，声音只能放在声音轨道上")
            listed = _listed([f"{track.id}（{track.name}）" for track in tracks])
            raise BridgeError("not_found", f"没有轨道 {track_id}；现在有：{listed}")
        return lane

    def _takes_its_sound(self, track, target):
        """A picture brings the sound linked to it: the other track needs a lane for it."""
        linked = {group.video_track_id for group in self.project.av_track_groups if group.linked}
        if track.id not in linked or target.id in linked:
            return
        lanes = [f"{lane.name}（track_id={lane.id}）" for lane in self.project.video_tracks if lane.id in linked - {track.id}]
        raise _refused(f"这个画面带着自己的声音，轨道「{target.name or target.id}」没有声音轨，放不下"
                       + (f"；有声音轨的：{_listed(lanes)}" if lanes else "；请用户在工作台里把它拖到新轨道"))

    def _room_for(self, target, clip, to, length):
        """Refuse a place that is taken, with the nearest one that is free."""
        from ..timeline.studio_clip_edit import video_track_locked
        others = [other for other in target.clips if other.id != clip.id]
        taken = [other for other in others if _overlaps(other, to, to + length)]
        if not taken:
            return
        said = f"轨道「{target.name or target.id}」的 {_say(to)}–{_say(to + length)} 秒已经有{_listed([f'「{self._name(other)}」' for other in taken])}"
        near = _free_start(others, length, to)
        free = [f"{track.name}（track_id={track.id}）" for track in self.project.video_tracks
                if track.id != target.id and not self._is_main(track) and not video_track_locked(self.project, track)
                and all(not _overlaps(other, to, to + length) for other in track.clips if other.id != clip.id)
                ] if target in self.project.video_tracks else []
        raise _refused(said + f"。这条轨道上最近的空位从 {_say(near)} 秒开始"
                       + (f"；那段时间空着的轨道：{_listed(free)}" if free else ""))

    def delete_clip(self, clip_id, asked=False):
        from ..timeline import parenting
        from ..timeline.studio_selection import ClipSelection, delete_selection_command
        from .production_layers import _seconds
        piece = kind, track, clip = self._piece(clip_id)
        start, end, name, main = clip.timeline_in_ms, clip.timeline_out_ms, self._name(clip), self._is_main(track)
        self._may(piece, "删", asked, free=main)
        family = parenting.Family.of(self.project)
        followers = [f"「{self._name(family.clips[child])}」" for child in family.children_of(clip.id)] if kind == "video" else []
        notes = [f"跟着它动的{_listed(followers)}不再跟随"] if followers else []
        result = dict(track_id=track.id, deleted_clip_id=clip.id, start_s=_seconds(start), end_s=_seconds(end))
        if main:
            cut = self._cut([(start, end)], ALL_OF_IT, clip.id)
            notes = [f"这段时间整部片一起去掉，后面的画面、字幕和声音提前了 {_say(end - start)} 秒，后面的时间要重新读",
                     *notes, *cut.pop("notes")]
            self.told.update(what=f"删掉「{name}」（{(end - start) / 1000:.1f} 秒）", about="cut", span=(start, start), fixed=True)
            return self._answer({**result, **cut, "cut_s": _seconds(end - start)}, notes)
        self._wanted(f"delete:{clip.id}", start, asked)
        before = self._state()
        self.push(delete_selection_command(self.project, ClipSelection(**{f"{kind}_ids": {clip.id}}),
                                           locked_speakers=self.locked_speakers))
        self.told.update(what=f"删掉「{name}」", about=f"delete:{clip.id}")
        return self._answer(result, [*notes, *self._lost_transitions(before)])

    def grouped_cuts(self, plan):
        """Map independent cuts back to the uncut recording before touching the draft.

        A step names the film left by its predecessors. Crossings, partial
        captions, extra layers and ambiguous frame edges require observation
        after each step, so they stay with the sequential interpreter.
        """
        if len(plan) < 2 or not all(tool == "cut_out" for tool, _ in plan):
            return None
        from bisect import bisect_right
        from ..projects.document_read import read_cues
        from ..timeline.cut_clock import STEMS
        from ..timeline.studio_caption_timeline import DISABLED_KEY
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from .production_layers import _ms
        p = self.project
        if (p.studio_state.get(DISABLED_KEY) or p.studio_state.get(STEMS)
                or any(not c.linked_video_clip_id for t in p.audio_tracks for c in t.clips)
                or self.writing.table["objects"] or self._transitions()):
            return None
        lanes = [t for t in p.video_tracks if t.clips]
        if len(lanes) != 1 or not self._is_main(lanes[0]):
            return None
        clips = lanes[0].clips
        duration = timeline_duration_ms(p)
        if (clips[0].timeline_in_ms or clips[-1].timeline_out_ms != duration
                or any(a.timeline_out_ms != b.timeline_in_ms for a, b in zip(clips, clips[1:]))
                or any(c.playback_rate != 1 or set(c.effects or ()) - {"blendMode", "chromaKey"}
                       or (c.effects or {}).get("blendMode", "normal") != "normal"
                       or ((c.effects or {}).get("chromaKey") or {}).get("enabled") for c in clips)):
            return None
        entries = []
        for _, args in plan:
            if (args.keys() - {"start_s", "end_s", "why", "asked"}
                    or not {"start_s", "end_s"} <= args.keys() or args.get("asked", False) is not False):
                return None
            try:
                start = _ms(args["start_s"], "start_s")
                end = _ms(args["end_s"], "end_s")
            except BridgeError:
                return None  # use the ordinary diagnostic with the failing step number
            if start <= 0 or end >= duration or end-start < SHORTEST_MS:
                return None
            a, b = start, end
            for left, right, *_ in reversed(entries):
                if b < left:
                    continue
                if a <= left:
                    return None
                a, b = a + right-left, b + right-left
            if self._film_frame(a) != a or self._film_frame(b) != b:
                return None
            duration -= end-start
            entries.append((start, end, a, b, duration, str(args.get("why") or "").strip()[:200]))
        ordered = sorted((a, b) for _, _, a, b, *_ in entries)
        starts = [a for a, _ in ordered]
        removed = {a: [] for a in starts}
        for cue in read_cues(p):
            rank = bisect_right(starts, cue.start_ms) - 1
            if rank + 1 < len(starts) and cue.end_ms > starts[rank+1]:
                return None
            if rank >= 0:
                a, b = ordered[rank]
                if cue.start_ms < b:
                    if cue.end_ms > b:
                        return None
                    removed[a].append(cue.id)
        return entries, ordered, removed

    def cut_together(self, grouped):
        from ..timeline.cut_clock import after_cut
        from ..timeline.cut_sheet import short_time
        from .production_layers import _seconds
        entries, ranges, removed = grouped
        cut = self._cut(ranges, "用户点名要连它一起删才带 asked=true")
        if (cut["captions_shortened"]
                or set(cut["captions_removed"]) != {key for keys in removed.values() for key in keys}):
            raise _refused("批量删除后的字幕与计划不一致，请重新读取时间轴")
        notes = []
        for start, end, a, b, duration, why in entries:
            length = end-start
            notes.append(dict(what=f"删掉 {short_time(start)}–{short_time(end)}（{length / 1000:.1f} 秒）",
                              why=why, about="cut", span=(after_cut(a, ranges),) * 2, fixed=True))
            detail = [f"后面的画面、字幕和声音都提前了 {_say(length)} 秒，后面的时间要重新读"]
            if not self.done:
                detail.extend(cut["notes"])
            self.done.append(self._answer(dict(start_s=_seconds(start), end_s=_seconds(end),
                                              cut_s=_seconds(length), film_s=_seconds(duration),
                                              captions_removed=removed[a], captions_shortened=[]), detail))
        for result, change in zip(self.done, self.writing.note_each(notes)):
            result["edit_id"] = change["id"]

    def cut_out(self, start_s, end_s, asked=False):
        from ..timeline.cut_sheet import short_time
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from .production_layers import _bad, _ms, _seconds
        start, end, film = _ms(start_s, "start_s"), _ms(end_s, "end_s"), timeline_duration_ms(self.project)
        if end <= start:
            raise _bad("end_s 须大于 start_s")
        if start > film - SHORTEST_MS:
            raise _bad(f"start_s 不在片子里（0–{_say(film)} 秒）。剪掉过内容的话，后面的时间都提前了，请重新读时间")
        start, end = self._film_frame(start), self._film_frame(min(end, film))
        if end - start < SHORTEST_MS:
            raise _bad(f"要删的时间太短：至少 {SHORTEST_MS / 1000:g} 秒")
        cut = self._cut([(start, end)], "用户点名要连它一起删才带 asked=true", everything=asked)
        self.told.update(what=f"删掉 {short_time(start)}–{short_time(end)}（{(end - start) / 1000:.1f} 秒）", about="cut",
                         span=(start, start), fixed=True)
        notes = [f"后面的画面、字幕和声音都提前了 {_say(end - start)} 秒，后面的时间要重新读", *cut.pop("notes")]
        return self._answer(dict(start_s=_seconds(start), end_s=_seconds(end), cut_s=_seconds(end - start),
                                 film_s=_seconds(timeline_duration_ms(self.project)), **cut), notes)

    def set_clip_speed(self, clip_id, speed, asked=False):
        from ..timeline.clip_speed import FASTEST, SLOWEST, clip_speed_command
        from ..timeline.cut_ripple import long_sounds
        from .production_layers import _find, _number, _seconds
        piece = kind, track, clip = self._piece(clip_id)
        speed = _number(speed, "speed", SLOWEST, FASTEST)
        if kind == "audio":
            raise _refused("单独的声音不能变速；变速画面时，它自己的声音会跟着")
        start, end, was, name, main = (clip.timeline_in_ms, clip.timeline_out_ms, float(clip.playback_rate or 1.),
                                       self._name(clip), self._is_main(track))
        self._may(piece, "变速", asked, free=main)
        spoken = self._spoken(start, end) if main else []
        if spoken and not asked:
            raise _refused(f"{self._place(track, clip)}里有人说话（{len(spoken)} 句字幕：{_listed([str(cue.id) for cue in spoken])}），"
                           "变速后说话也会变快或变慢。没有人说话的地方可以直接变速：先用 split_clip 把那一段切出来；"
                           "用户点名要说话的地方也变速才带 asked=true")
        if not main:
            self._beside(track, clip, speed)
            self._wanted(f"speed:{clip.id}", start, asked)
        before, notes = self._state(), self._staying_captions(start) if main else []
        beside, music = long_sounds(self.project, [(start, end)], self.writing.table) if main else ((), ())
        self.push(clip_speed_command(self.project, track.id, clip.id, speed, locked_speakers=self.locked_speakers))
        _track, clip = _find(self.project, clip.id)
        later = clip.timeline_out_ms - end
        self.told.update(what=f"「{name}」变成 {speed:g} 倍速", about=f"speed:{clip.id}")
        if main:
            self.told.update(about="speed", span=(start, clip.timeline_out_ms), fixed=True)
            notes.insert(0, f"后面的画面、字幕和声音都{'推后' if later > 0 else '提前'}了 {_say(abs(later))} 秒，后面的时间要重新读")
            if spoken:
                notes.append(f"这段里的 {len(spoken)} 句字幕跟着{'拉长' if later > 0 else '缩短'}")
        if beside:
            notes.append(f"和录像一起录的{_listed(beside)}跟着一起变速")
        if music:
            notes.append(f"{_listed(music)}当成配乐，没有变速；它要是和录像同时录的声音，现在就和画面对不上了，请用户按 Ctrl+Z")
        if self._moving_picture(clip):
            notes.append(f"片段上的运镜跟着{'变快' if speed > was else '变慢'}")
        notes += self._lost_transitions(before)
        if speed != 1:
            notes.append("声音的音高不变。有变速的片子不能导出到 Premiere、EDL，也不能用精确导出；一般导出没有影响")
        return self._answer(dict(track_id=track.id, clip_id=clip.id, speed=speed, was_speed=was, start_s=_seconds(start),
                                 end_s=_seconds(clip.timeline_out_ms), was_end_s=_seconds(end)), notes)

    def _beside(self, track, clip, speed):
        """Refuse a clip that would run into the next one on its track, with the slowest speed that does not."""
        import math
        end = clip.timeline_in_ms + round((clip.source_out_ms - clip.source_in_ms) / speed)
        after = min((other for other in track.clips if other.timeline_in_ms >= clip.timeline_out_ms),
                    key=lambda other: other.timeline_in_ms, default=None)
        if after is not None and end > after.timeline_in_ms and end > clip.timeline_out_ms:
            least = math.ceil((clip.source_out_ms - clip.source_in_ms) / (after.timeline_in_ms - clip.timeline_in_ms) * 100) / 100
            raise _refused(f"放慢到 {speed:g} 倍要到 {_say(end)} 秒，会撞到后面的{self._place(track, after)}。"
                           f"最慢 {least:g} 倍；或先移开后面的片段，或先剪短它")
