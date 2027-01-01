"""Sound effects, music and shouted lines at levels measured with one ruler (2026-12-22).

``add_sounds`` puts files of the user (or sounds the app makes, ``media.sound_synth``) on the 「音效」 and 「配乐」
tracks, each at the volume that brings it to its place under the speech: an effect's loudest tenth of a second
4 dB under the median spoken line, music 12 dB under it from end to end. ``lower_loud_lines`` cuts the recording in
the pauses beside a shouted line and turns that piece down. Not with the track's volume keyframes: those keep their
time when something before them is cut, and would then lower another line.

Measuring decodes audio, so it runs in the worker of a job, from values read on the GUI thread beforehand; the
timeline is written when the job comes back, as one undo step with one row of the AI's list per sound or line.
The volume is set on the clip itself, so what a person sees and changes there is the whole of it.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .mcp_bridge import BridgeError
from .production_cut import _project_path
from .production_media import _path

SOUND_OPERATIONS = frozenset({"list_sounds", "add_sounds", "lower_loud_lines"})

EFFECT_UNDER_DB = 4.            # an effect's loudest 0.1 s below the median line's
MUSIC_UNDER_DB = 12.            # music from end to end below the median line's loudest 0.1 s
NO_SPEECH_DB = -16.             # stands in for the lines when none is heard: effects at -20, music at -28
OFFSET_DB = 1.5                 # how far one sound may be asked away from the others
MOST_BOOST_DB = 24.             # the loudest a clip can be set; a file that needs more is noise by then
CALMER_DB = 3.                  # a shout ends up this far above the median line, still the loudest thing said
BESIDE_MS = 150                 # the recording is cut this far from the line, or in the middle of a shorter pause
NEAR_MS = 40                    # an edge of the recording this close to where it should be cut serves as the cut
FADE_OUT_MS = 1500              # music that is cut off goes out over this long, at most over half of it
FADE_IN_MS = 30                 # music that begins in the middle of the song: only so that it does not click
AT_ONCE_S, UNHEARD_DB = .07, 20.    # an effect this far under its loudest for the first two frames is heard later
DOUBLED_MS = 300                # the same sound this close to itself is one sound put there twice
MOST_SOUNDS = 60
MOST_LISTED = 200
TRACKS = {"effect": "音效", "music": "配乐"}
TRACKS_SAY = {"effect": "音效", "music": "音乐"}       # in the list, when the AI did not say what happens there
KEYS = ("sound", "file", "at_s", "land", "from_s", "end_s", "offset_db", "role", "moment", "why")
NOT_HEARD = "这句的时候听不到录像的声音"
NOT_LOUDER = "已经不比目标响"
CHANGED = "量声音的时候，用户动过这一句（时间、音量或删掉了），先重新读再决定"
OVERLAPS = "和上一句重叠，已经跟着上一句一起压低"
NO_VOLUME = "录像的声音在这里没有自己的片段，调不了音量"
MIXED_NOTE = "台词的响度按录像里的声音量，游戏声混在里面时一起算。"
NO_SPEECH_NOTE = "没有听得到的台词可以比：音效按固定的 -20 dB 放，音乐按 -28 dB 放，请让用户听一下大小。"


def _bad(message):
    return BridgeError("bad_params", message)


def _number(value, name):
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if isinstance(value, bool) or not math.isfinite(number):
        raise _bad(f"{name} 须是数字")
    return number


def _file(value, where) -> str:
    try:
        return str(_path(value))
    except BridgeError as error:
        raise BridgeError(error.code, f"{where}：{error}（{value}）") from None


def _reason(why) -> str:
    return str(why or "").strip()[:200]


def _rounded(level):
    """A level for the answer; silence has none."""
    return round(level, 1) if math.isfinite(level) else None


def _like(path) -> str:
    """What a sound is the same as: the made kind, whichever variant of it, else its file."""
    from ..timeline.cut_compile import same_file
    made = re.fullmatch(r"made-(\w+)-\d+-v\d+\.wav", Path(path).name)
    return made[1] if made else same_file(path)


# ---------------------------------------------------------------- what is asked for

def _wanted(sounds, film_ms) -> list:
    """The asked sounds checked, times in ms; the first problem is named with the sound's number."""
    from ..media.sound_synth import KINDS
    if not isinstance(sounds, list) or not sounds:
        raise _bad('sounds 须是非空列表：[{"sound": "hit", "at_s": 9.6}, {"file": "D:/音效/叮.wav", "at_s": 12, "land": "peak"}]')
    if len(sounds) > MOST_SOUNDS:
        raise _bad(f"一次最多放 {MOST_SOUNDS} 个声音")
    result, made, placed = [], {}, {}
    for number, raw in enumerate(sounds, 1):
        where = f"第 {number} 个声音"
        if not isinstance(raw, dict):
            raise _bad(f"{where}须是对象")
        if unknown := sorted(set(raw) - set(KEYS)):
            raise _bad(f"{where}没有 {'、'.join(unknown)} 这个参数；可用：{'、'.join(KEYS)}")
        kind, file = str(raw.get("sound") or ""), str(raw.get("file") or "")
        if not kind and not file:
            raise _bad(f"{where}要给 sound（合成的编号）或 file（声音文件的完整路径）")
        if kind and kind not in KINDS:
            raise _bad(f"{where}：没有合成音效 {kind}；有 " + "、".join(f"{key}（{about['name']}）" for key, about in KINDS.items()))
        role, land = raw.get("role") or "effect", raw.get("land") or "start"
        if role not in TRACKS:
            raise _bad(f"{where}：role 须是 effect（音效）或 music（音乐）")
        if role == "music" and not file:
            raise _bad(f"{where}：音乐要给 file，软件只会合成音效")
        if land not in ("start", "peak"):
            raise _bad(f"{where}：land 须是 start（从 at_s 开始）或 peak（最响的一刻落在 at_s）")
        if raw.get("at_s") is None:
            raise _bad(f"{where}没写 at_s（时间轴上的秒数）")
        at = round(_number(raw["at_s"], f"{where}的 at_s") * 1000)
        if not 0 <= at < film_ms:
            raise _bad(f"{where}的 at_s 不在片子里（0–{film_ms / 1000:.1f} 秒）")
        end = film_ms if raw.get("end_s") is None else round(_number(raw["end_s"], f"{where}的 end_s") * 1000)
        if end <= at:
            raise _bad(f"{where}的 end_s 须大于 at_s")
        begin = round(_number(raw.get("from_s") or 0., f"{where}的 from_s") * 1000)
        if begin < 0:
            raise _bad(f"{where}的 from_s 须是 0 或更大：从文件里的第几秒开始放")
        offset = _number(raw.get("offset_db") or 0., f"{where}的 offset_db")
        if abs(offset) > OFFSET_DB:
            raise _bad(f"{where}的 offset_db 须在 ±{OFFSET_DB} 以内：音效要一样响，不靠某一个突然变大来突出")
        seed, file = 0, _file(file, where) if file else ""
        if (first := placed.setdefault((_like(file) if file else kind, at, land), number)) != number:
            raise _bad(f"{where}和第 {first} 个是同一个声音、同一时刻，只留一个")
        if kind and not file:                       # the same sound again is a slightly different one
            seed = made[kind] = made.get(kind, -1) + 1
        result.append({"number": number, "sound": kind, "file": file, "seed": seed, "at": at, "end": min(end, film_ms),
                       "land": land, "from": begin, "offset": offset, "role": role,
                       "moment": str(raw.get("moment") or "").strip()[:40], "why": _reason(raw.get("why"))})
    offsets = [item["offset"] for item in result if item["role"] == "effect"]
    if offsets and max(offsets) - min(offsets) > OFFSET_DB:
        raise _bad(f"同一批音效的 offset_db 彼此最多差 {OFFSET_DB}")
    return result


def _about(item) -> str:
    """The name a sound is remembered by when a person takes it back: a made kind, or the file's name."""
    return "sound:" + (Path(item["file"]).stem if item["file"] else item["sound"])


def _taken_back(project, asked_for, **near) -> list:
    """Why the person would not want each of ``[(about, ms)]``: what they took back or deleted there, else ''."""
    from ..timeline import edit_ledger
    table = edit_ledger.read(project)
    known = {row.get("about") for row in (*table["unwanted"], *table["objects"].values())}
    return [edit_ledger.refusal(project, table, about, at_ms, **near) if about in known else ""
            for about, at_ms in asked_for]


def _refuse(project, asked_for):
    """Stop when the person took one of these sounds back near where it would go."""
    if found := [message for message in _taken_back(project, asked_for) if message]:
        raise BridgeError("not_wanted", "；".join(dict.fromkeys(found)))


def _refuse_doubled(project, wanted):
    """Stop when one of these sounds, ``[(its number, _like, start ms)]``, is on the timeline there already."""
    from ..timeline import edit_ledger
    here = [clip for track in project.audio_tracks for clip in track.clips if not clip.linked_video_clip_id]
    used = {clip.asset_id for clip in here}
    pool = {asset.asset_id: (_like(asset.canonical_source), asset.display_name) for asset in project.media_pool
            if asset.asset_id in used}
    edits = {part["id"]: change["id"] for change in edit_ledger.read(project)["changes"] if change["state"] == "on"
             for part in change["parts"] if part["field"] == "" and part["before"] is None}
    for number, like, start in wanted:
        for clip in here:
            if pool[clip.asset_id][0] != like or abs(clip.timeline_in_ms - start) > DOUBLED_MS:
                continue
            edit, name = edits.get(clip.id), Path(pool[clip.asset_id][1]).stem
            raise BridgeError("already_there", f"第 {number} 个声音：{clip.timeline_in_ms / 1000:.2f} 秒已经有" + (
                f"「{name}」（{edit}），再放一份只会更吵。要换就先用 withdraw_edits 撤掉 {edit}；" if edit else
                f"用户自己放的「{name}」，再放一份只会更吵。") + "用户点名要再加一份才用 asked=true。")


# ---------------------------------------------------------------- in the worker

def _stand_in(name) -> str:
    """The made sound for a file that is too quiet: the kind its name speaks of, else a plain whoosh."""
    from ..media.sound_synth import KINDS
    name = name.casefold()
    return next((kind for kind, about in KINDS.items() if kind in name or about["name"] in name), "whoosh")


def _fitted(path, item, **reading) -> dict:
    """Which stretch of a file goes where, and how loud that stretch is."""
    from ..media import sound_levels
    from ..timeline.cut_compile import probe
    identity = probe(path)
    if identity is None or not identity.get("has_audio") or not identity.get("duration_ms"):
        raise BridgeError("bad_sound", f"{Path(path).name} 不存在、打不开，或者里面没有声音")
    length, start, skipped = int(identity["duration_ms"]), item["at"], item["from"]
    if skipped >= length:
        raise _bad(f"from_s 超出了 {Path(path).name}，它只有 {length / 1000:.1f} 秒")
    if item["land"] == "peak":
        start -= round(sound_levels.loudest(path, skipped / 1000, **reading)[1] * 1000) - skipped
        start, skipped = max(0, start), skipped + max(0, -start)
    used = min(length - skipped, item["end"] - start)
    stretch = (skipped / 1000, used / 1000)
    fitted = {"path": str(path), "identity": identity, "start": start, "end": start + used, "source_in": skipped,
              "source_out": skipped + used, "fade_in": 0, "fade_out": 0}
    if item["role"] == "music":
        return {**fitted, "level": sound_levels.whole(path, *stretch, **reading), "fade_in": FADE_IN_MS if skipped else 0,
                "fade_out": min(FADE_OUT_MS, used // 2) if skipped + used < length else 0}
    level, moment = sound_levels.loudest(path, *stretch, **reading)
    return {**fitted, "level": level, "loudest": start + round(moment * 1000) - skipped}


def _levelled(item, reference, folder, **reading) -> dict:
    """One sound measured, with the volume that brings it to its place under the speech."""
    from ..media import sound_levels, sound_synth
    target = reference - (MUSIC_UNDER_DB if item["role"] == "music" else EFFECT_UNDER_DB) + item["offset"]
    name, notes, about = Path(item["file"]).stem, [], _about(item)
    fitted = _fitted(item["file"], item, **reading) if item["file"] else None
    if fitted and target - fitted["level"] > MOST_BOOST_DB:
        level = _rounded(fitted["level"])
        quiet = f"{Path(item['file']).name} " + ("没有声音" if level is None else f"太小声（最响 {level:.0f} dB）")
        if item["role"] == "music":
            raise BridgeError("too_quiet", f"{quiet}，调到最大也不够，请换一首")
        item = {**item, "file": "", "from": 0, "sound": item["sound"] or _stand_in(name)}
        fitted, about = None, _about(item)
        notes.append(f"{quiet}，硬拉上来只剩杂音，改用合成的「{sound_synth.KINDS[item['sound']]['name']}」")
    if fitted is None:
        name = sound_synth.KINDS[item["sound"]]["name"]
        fitted = _fitted(sound_synth.make(item["sound"], folder, seed=item["seed"]), item, **reading)
    if item["role"] == "music" and fitted["end"] < item["end"]:
        notes.append(f"音乐只有这么长，{fitted['end'] / 1000:.1f} 秒以后没有音乐")
    if item["role"] == "effect" and item["land"] == "start" and sound_levels.loudest(
            fitted["path"], fitted["source_in"] / 1000, AT_ONCE_S, **reading)[0] < fitted["level"] - UNHEARD_DB:
        notes.append(f"开头听不到，最响在 {fitted['loudest'] / 1000:.2f} 秒，比 at_s 晚；要让它正好落在 at_s，"
                     "撤掉这一条，改用 land=\"peak\" 再放")
    return {**item, **fitted, "name": name, "about": about, "target": target, "notes": notes,
            "gain": round(max(-60., min(MOST_BOOST_DB, target - fitted["level"])), 1)}


# ---------------------------------------------------------------- writing

def _one_step(page, project, label, write) -> None:
    """``write(project, push, writing)`` as one undo step with its rows in the AI's list, or nothing at all."""
    from ..i18n import tr
    from ..studio.rehearsal import one_step
    from ..timeline.edit_ledger_commands import Writing
    with one_step(page.undo_stack, project, tr(label)) as step:
        writing = Writing(step.project, step.push)
        write(step.project, step.push, writing)
        writing.close()


def _place(working, sound) -> str:
    """Put a levelled sound on the first track of its name that is free there; the clip's id."""
    from ..timeline.cut_compile import _audio_track, _metadata
    from ..timeline.studio_media_pool import add_audio_clip, add_media_asset
    from ..timeline.studio_transitions import set_transition
    duration, video, audio = _metadata(sound["path"], sound["identity"])
    asset = add_media_asset(working, sound["path"], fingerprint=str(sound["identity"].get("fingerprint") or ""),
                            duration_ms=duration, video_metadata=video, audio_metadata=audio, materialize_audio=False)
    if not sound["file"] and asset.display_name == Path(sound["path"]).name:
        asset.display_name = sound["name"]
    track = _audio_track(working, TRACKS[sound["role"]], sound["start"], sound["end"])
    clip = add_audio_clip(working, track.id, asset.asset_id, timeline_in_ms=sound["start"],
                          source_in_ms=sound["source_in"], source_out_ms=sound["source_out"])
    clip.gain_db = sound["gain"]
    if sound["fade_in"]:
        set_transition(working, "audio", track.id, right_clip_id=clip.id, edge="in", duration_ms=sound["fade_in"])
    if sound["fade_out"]:
        set_transition(working, "audio", track.id, left_clip_id=clip.id, edge="out", duration_ms=sound["fade_out"])
    return clip.id


def _track_notes(project, track) -> list:
    """What a person set on the track that changes how the new sound is heard."""
    from ..timeline.studio_track_gain import track_gain_db
    gain = track_gain_db(project, track.id)
    return ([f"「{track.name}」轨道现在是静音的，听不到"] if track.muted or not track.enabled else []) + (
        [f"「{track.name}」轨道的音量是 {gain:+.1f} dB，会在这之上再加"] if gain else [])


def _with_pauses(cues) -> dict:
    """``{cue id: (start, end)}``: every line with some of the pause on both sides, where its volume may change
    without being heard in the middle of a word."""
    cues = sorted(cues, key=lambda cue: cue.start_ms)
    result, said_until = {}, 0
    for cue, following in zip(cues, [*cues[1:], None]):
        before = (cue.start_ms - said_until) // 2
        after = (following.start_ms - cue.end_ms) // 2 if following else BESIDE_MS
        result[str(cue.id)] = (cue.start_ms - max(0, min(BESIDE_MS, before)), cue.end_ms + max(0, min(BESIDE_MS, after)))
        said_until = max(said_until, cue.end_ms)
    return result


def _picture_of(working, lane, clip):
    """``(track, clip)`` of the picture a sound is cut together with; None for a sound of its own."""
    follows = lane.stream_ordinal >= 0 or any(group.linked and group.audio_track_id == lane.id
                                              for group in working.av_track_groups)
    return next(((track, picture) for track in working.video_tracks for picture in track.clips
                 if follows and picture.id == clip.linked_video_clip_id), None)


def _cut(working, lane, moments) -> None:
    """Cut a track's sounds at these moments, pictures with their sound. An edge nearly there serves as the cut."""
    from ..timeline.studio_clip_edit import _split
    for clip in list(lane.clips):
        edge, cuts = clip.timeline_in_ms, []
        for at in sorted(moments):
            if edge + NEAR_MS < at < clip.timeline_out_ms - NEAR_MS:
                cuts.append(at)
                edge = at
        picture = _picture_of(working, lane, clip) if cuts else None
        for at in reversed(cuts):                       # the last one first: the clip stays the left part
            if picture is None:
                right = copy.deepcopy(clip)
                right.id = "audio-" + uuid4().hex[:12]
                clip.source_out_ms = right.source_in_ms = clip.source_in_ms + round(
                    (at - clip.timeline_in_ms) * clip.playback_rate)
                clip.timeline_out_ms = right.timeline_in_ms = at
                lane.clips.append(right)
            # Splitting a picture also creates siblings on its other streams.
            # Their audio edges are synced after this loop. Trust the current
            # picture bounds so another stream cannot split the same edge twice.
            elif picture[1].timeline_in_ms < at < picture[1].timeline_out_ms:
                _split(working, *picture, at)


def _turned_down(page, project, wanted):
    """One command that cuts out every stretch in ``wanted`` (``[(audio track ids, start, end, dB)]``) and changes its
    volume by so much, with the ids of the pieces of each. One for all of them: it copies the whole timeline."""
    from ..projects.studio_project import sync_linked_av_contract
    from ..timeline.clip_gain import clamped
    from ..timeline.studio_clip_edit import _finalize_edit, _split_preserves_captions, _working_copy
    working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
    for lane in list(working.audio_tracks):
        _cut(working, lane, {at for lanes, start, end, _change in wanted if lane.id in lanes for at in (start, end)})
    sync_linked_av_contract(working)                    # gives the sounds of a cut picture their new edges
    pieces = []
    for lanes, start, end, change in wanted:
        found = [clip for lane in working.audio_tracks if lane.id in lanes for clip in lane.clips
                 if start <= (clip.timeline_in_ms + clip.timeline_out_ms) / 2 <= end]
        for clip in found:
            clip.gain_db = clamped(clip.gain_db + change)
        pieces.append({clip.linked_video_clip_id or clip.id for clip in found})
    return _finalize_edit(project, working, "压低喊叫", page=page), pieces


def _sound_of(line):
    """What was measured of a line, wherever the line is now; volume keyframes stay at their time when a line moves."""
    return line and [replace(part, start_ms=part.start_ms - line.start_ms, end_ms=part.end_ms - line.start_ms,
                             curves=part.curves and (line.start_ms, part.curves)) for part in line.parts]


def _said(cue) -> str:
    text = " ".join(str(cue.text or "").split())
    return text[:16] + ("…" if len(text) > 16 else "")


class SoundOperations:
    """Mixed into the production service next to the layer and cut operations."""

    def op_list_sounds(self, project_id="", revision=None, query=""):
        from ..media.sound_synth import KINDS
        from ..studio.local_asset_vault import AssetVault, tools_dir
        self.require_access()
        own, total = [], 0
        if (tools_dir() / "vault.sqlite3").is_file():           # nothing mounted yet: reading must not make one
            vault = AssetVault()
            for kind, role in (("sfx", "effect"), ("bgm", "music")):
                total += vault.count(kind=kind)
                own += [{"file": row["path"], "name": Path(row["path"]).stem, "role": role, "tags": row["tags"],
                         "favorite": bool(row["favorite"]),
                         **({"length_s": round(row["duration_ms"] / 1000, 2)} if row["duration_ms"] else {})}
                        for row in vault.search(str(query or ""), kind=kind, limit=MOST_LISTED)]
        made = [{"sound": key, "name": about["name"], "role": "effect", "length_s": about["length_s"],
                 "peak_s": about["peak_s"], "suits": about["suits"]} for key, about in KINDS.items()]
        note = ("用户的素材库里没有声音文件；请用户在素材库挂载音效文件夹，或先用合成的。" if not total else
                "" if own else f"用户的 {total} 个声音文件里没有「{query}」。")
        return {"sounds": own + made, "own_total": total, **({"note": note} if note else {})}

    def _sound_page(self, project_id, revision):
        """The page, its project, its folder and what the AI knows of it, when the AI may write there."""
        from ..timeline import edit_ledger, edit_ledger_commands
        page, project, seen = self.require_known(project_id, revision)
        path = _project_path(page)
        if edit_ledger.newer(project):
            raise BridgeError("newer_project", edit_ledger_commands.NEWER)
        return page, project, path.parent, seen

    def _still(self, seen, project, job, **goes_by):
        """When a job comes back to write: the user may have edited since, but not what it goes by. For its answer: what
        they changed."""
        page, now = self.require_project(seen.project_id, self.bridge.revision, idle=False)
        if now is not project or str(getattr(page.session, "project_path", "") or "") != job["project_path"]:
            raise BridgeError("stale_project", "量声音的时候，工程重新打开过或存到了别处，没有写入；请重新读工程，再试一次")
        seen.catch_up(self.bridge.book.look(project), self.bridge.revision)
        self.refuse_clashes(seen.clashes(project, **goes_by))
        return self.meanwhile(seen, project)

    def op_add_sounds(self, project_id, revision, sounds, why="", asked=False):
        from ..media import sound_levels
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from ..timeline.studio_media_commands import media_graph_command
        page, project, folder, seen = self._sound_page(project_id, revision)
        items = _wanted(sounds, timeline_duration_ms(project))
        moments = dict(spans=[(item["at"], item["at"]) for item in items], look=False)      # what happens there
        self.refuse_clashes(seen.clashes(project, **moments))
        if not asked:
            _refuse(project, [(_about(item), item["at"]) for item in items])
            _refuse_doubled(project, [(item["number"], _like(item["file"]) if item["file"] else item["sound"], item["at"])
                                      for item in items if item["land"] == "start"])
        lines = sound_levels.spread(sound_levels.heard(project))

        def work(token, progress):
            from ..playback.audio_engine import studio_ffmpeg_path
            reading = {"ffmpeg": studio_ffmpeg_path(), "cancelled": lambda: token.is_cancelled}
            progress({"stage": "measure_speech", "done": 0, "total": len(lines)})
            speech = sound_levels.summary(sound_levels.measure(lines, **reading))
            reference, ready = speech["level"] if speech else NO_SPEECH_DB, []
            for item in items:
                progress({"stage": "measure_sounds", "done": len(ready), "total": len(items)})
                try:
                    ready.append(_levelled(item, reference, folder / "generated-media", **reading))
                except (BridgeError, ValueError) as error:
                    code = getattr(error, "code", "bad_sound")
                    raise BridgeError(code, f"第 {item['number']} 个声音：{error}。一个都没有放。") from None
            return {"speech": speech, "sounds": ready}

        def apply(result, job):
            meanwhile = self._still(seen, project, job, **moments)
            if not asked:
                _refuse(project, [(sound["about"], sound["start"]) for sound in result["sounds"]])
                _refuse_doubled(project, [(sound["number"], _like(sound["path"]), sound["start"]) for sound in result["sounds"]])
            rows = []

            def write(project, push, writing):
                placed = []                                     # all in one command: each copies the whole timeline
                push(media_graph_command(project, "放声音", lambda working: placed.extend(
                    _place(working, sound) for sound in result["sounds"])))
                changes = writing.note_each([
                    dict(what=f"{sound['moment'] or TRACKS_SAY[sound['role']]}：{sound['name']}", why=sound["why"] or _reason(why),
                         about=sound["about"], only={clip_id}) for clip_id, sound in zip(placed, result["sounds"])])
                found = {clip.id: (track, clip) for track in project.audio_tracks for clip in track.clips}
                for clip_id, change, sound in zip(placed, changes, result["sounds"]):
                    track, clip = found[clip_id]
                    rows.append({"edit_id": change["id"], "track": track.name, "clip_id": clip.id, "name": sound["name"],
                                 "file": sound["path"], "at_s": sound["at"] / 1000, "start_s": sound["start"] / 1000,
                                 "end_s": sound["end"] / 1000, "gain_db": clip.gain_db, "measured_db": _rounded(sound["level"]),
                                 "target_db": round(sound["target"], 1), "notes": sound["notes"] + _track_notes(project, track),
                                 **{f"{name}_s": sound[key] / 1000 for name, key in (
                                     ("from", "source_in"), ("loudest_at", "loudest"), ("fade_in", "fade_in"),
                                     ("fade_out", "fade_out")) if sound.get(key)}})
            _one_step(page, project, "AI 剪辑：放声音", write)
            self._sounds_changed(page)
            speech = result["speech"]
            return {**self.snapshot(page, project), "sounds": rows, "undoable": True,
                    "speech_db": speech and speech["level"], "lines_measured": speech["lines"] if speech else 0,
                    "note": MIXED_NOTE if speech else NO_SPEECH_NOTE, **meanwhile}
        return self.run_job("add_sounds", self.snapshot(page, project), work, apply, check_before_apply=False)

    def op_lower_loud_lines(self, project_id, revision, cue_ids=None, to_db=None, why="", asked=False):
        from ..media import sound_levels
        from ..timeline.studio_track_gain import audio_track_locked
        page, project, _folder, seen = self._sound_page(project_id, revision)
        if to_db is not None and not -60 <= _number(to_db, "to_db") <= 0:
            raise _bad("to_db 须在 -60 到 0 之间")
        cues = {str(cue.id): cue for cue in project.cues}
        if cue_ids is not None:
            if not isinstance(cue_ids, list) or not cue_ids:
                raise _bad("cue_ids 须是字幕 id 的列表；不给就处理全片明显的喊叫")
            cue_ids = list(dict.fromkeys(map(str, cue_ids)))
            if missing := [cue_id for cue_id in cue_ids if cue_id not in cues]:
                self.refuse_clashes(seen.clashes(project, cue_ids=missing))
                raise BridgeError("not_found", f"找不到字幕 {', '.join(missing[:5])}")
            self.refuse_clashes(seen.clashes(project, cue_ids=cue_ids))
        lines = sound_levels.heard(project)
        ruler = sound_levels.spread(lines) if cue_ids else lines
        measured = {line.cue_id: line for line in (*ruler, *(line for line in lines if line.cue_id in (cue_ids or ())))}

        def open_lanes():
            if any(audio_track_locked(project, part.lane) for line in measured.values() for part in line.parts):
                raise BridgeError("locked", "录像的音轨已锁定，请先在 Studio 里解锁")
            return {track.id for track in project.audio_tracks}
        open_lanes()

        def work(token, progress):
            from ..playback.audio_engine import studio_ffmpeg_path
            levels = sound_levels.measure(
                tuple(measured.values()), ffmpeg=studio_ffmpeg_path(), cancelled=lambda: token.is_cancelled,
                progress=lambda done, total: progress({"stage": "measure_speech", "done": done, "total": total}))
            return levels, sound_levels.summary({line.cue_id: levels[line.cue_id] for line in ruler})

        def apply(result, job):
            meanwhile, lanes, (levels, speech) = self._still(seen, project, job), open_lanes(), result
            if speech is None:
                raise BridgeError("no_speech", "没有听得到的台词，没有可以压低的")
            wanted = cue_ids or [row["cue_id"] for row in speech["loud"]]
            target = round(speech["level"] + CALMER_DB, 1) if to_db is None else float(to_db)
            cues, heard = {str(cue.id): cue for cue in project.cues}, {line.cue_id: line for line in sound_levels.heard(project)}
            moved = [cue_id for cue_id in wanted if cue_id not in cues or _sound_of(heard.get(cue_id)) != _sound_of(measured.get(cue_id))]
            wanted = [cue_id for cue_id in wanted if cue_id not in moved]
            refused = {} if asked else dict(zip(wanted, _taken_back(
                project, [("sound:lower", cues[cue_id].start_ms) for cue_id in wanted], near_ms=200)))
            around, until, lowered, stretches = _with_pauses(project.cues), 0, [], []
            skipped = [{"cue_id": cue_id, "why": CHANGED, **({"text": _said(cues[cue_id]), "at_s": cues[cue_id].start_ms / 1000}
                                                            if cue_id in cues else {})} for cue_id in moved]
            for cue_id in sorted(wanted, key=lambda item: cues[item].start_ms):
                start, end = max(around[cue_id][0], until), around[cue_id][1]
                on = lanes & {part.lane for part in measured[cue_id].parts} if cue_id in measured else ()
                reason = (NOT_HEARD if cue_id not in measured else NOT_LOUDER if levels[cue_id] - target < .5
                          else refused.get(cue_id) or (NO_VOLUME if not on else OVERLAPS if end - start <= 2 * NEAR_MS else ""))
                row = {"cue_id": cue_id, "text": _said(cues[cue_id]), "at_s": cues[cue_id].start_ms / 1000}
                if reason:
                    skipped.append({**row, "why": reason})
                    continue
                change, until = round(target - levels[cue_id], 1), end
                lowered.append({**row, "measured_db": _rounded(levels[cue_id]), "change_db": change})
                stretches.append((on, start, end, change))

            def write(project, push, writing):
                command, pieces = _turned_down(page, project, stretches)
                push(command)
                changes = writing.note_each([
                    dict(what=f"压低一句喊叫 {-row['change_db']:.0f} dB：「{row['text']}」", why=_reason(why), about="sound:lower",
                         only=found, span=(cues[row["cue_id"]].start_ms, cues[row["cue_id"]].end_ms))
                    for row, found in zip(lowered, pieces)])
                for row, change in zip(lowered, changes):
                    row["edit_id"] = change["id"] if change else None
            if lowered:
                _one_step(page, project, "AI 剪辑：压低喊叫", write)
                self._sounds_changed(page)
            return {**self.snapshot(page, project), "undoable": bool(lowered), "speech_db": speech["level"],
                    "target_db": target, "lowered": lowered, "skipped": skipped,
                    "note": MIXED_NOTE + ("" if wanted or moved else "没有哪一句比别的明显响。"), **meanwhile}
        return self.run_job("lower_loud_lines", self.snapshot(page, project), work, apply, check_before_apply=False)

    @staticmethod
    def _sounds_changed(page):
        """New tracks and volumes on screen, as after a cut sheet."""
        for name in ("_ensure_timeline_lane_space", "_sync_video_empty_state", "_refresh_edit_playback_state"):
            if hasattr(page, name):
                getattr(page, name)()
        timeline = getattr(page, "timeline", None)
        if timeline is not None and hasattr(timeline, "refresh_media_graph"):
            timeline.refresh_media_graph()
