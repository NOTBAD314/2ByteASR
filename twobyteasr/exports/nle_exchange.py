"""Editable frame-based interchange. The project is an input, never a save target.

The receiving editor owns edits, positions, speeds, media URLs and text.
2ByteASR metadata supplies the original millisecond precision, component
identities and properties that the target format cannot express.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from fractions import Fraction
import hashlib
from html import escape
import json
import math
from os import PathLike
from pathlib import Path
import re
import tempfile
from urllib.parse import quote
from xml.etree import ElementTree as ET

from . import cut_frames
from ..timeline.cut_sheet import frame_rate

META = "2byteasr"
KEY = "com.2byteasr.timeline.v1"
PREFIX = "2ByteASR/1 "
CAPTIONS = ("original", "translation")
MAX_BYTES = 128 * 1024 * 1024


def fps_fraction(value) -> Fraction:
    """Use the editor's NTSC aliases even for decimal rates read from OTIO."""
    fps = Fraction(str(value))
    if not 1 <= fps <= 240:
        raise ValueError("时间轴帧率必须在 1 至 240 之间")
    return frame_rate(fps)


@dataclass
class Item:
    first: int
    last: int
    name: str
    meta: dict = field(default_factory=dict)
    uri: str = ""
    source: int = 0
    speed: Fraction = Fraction(1)
    enabled: bool = True

    @property
    def duration(self):
        return self.last - self.first

    def check(self):
        if self.first < 0 or self.duration <= 0 or self.source < 0:
            raise ValueError(f"需要非负入点和至少一帧的区间：{self.name}")
        if not Fraction(1, 100) <= self.speed <= 8:
            raise ValueError("只支持 0.01 至 8 倍的正向恒定速度")


@dataclass
class Lane:
    kind: str
    name: str
    meta: dict
    items: list[Item] = field(default_factory=list)

    @property
    def active(self):
        return self.meta.get("enabled", True) and not (
            self.kind == "audio" and self.meta.get("muted", False))

    def description(self):
        return dict(self.meta, name=self.name, kind=self.kind)


@dataclass
class Timeline:
    name: str
    fps: Fraction
    meta: dict
    lanes: list[Lane] = field(default_factory=list)
    marks: list[Item] = field(default_factory=list)

    @property
    def duration(self):
        return max(1, max((i.last for lane in self.lanes for i in lane.items), default=0),
                   max((m.last for m in self.marks), default=0))


def _uri(path):
    if not path or "\0" in path:
        raise ValueError("剪辑中的素材缺少有效路径")
    if path.startswith("file:"):
        return path
    if "://" in path:
        raise ValueError("只交换本地或共享卷上的素材路径")
    value = quote(path.replace("\\", "/"), safe="/:")
    if value.startswith("//"):
        return "file:" + value
    if re.match("^[A-Za-z]:/", value):
        return "file:///" + value
    return "file://" + value if value.startswith("/") else value


def _select(obj, names):
    return {key: getattr(obj, key) for key in names.split()}


def _stamp(first, last, start_ms, end_ms, **values):
    return dict(values, frames=[first, last], ms=[start_ms, end_ms])


def _put(lanes, item):
    """Parallel tracks for overlapping captions or takes. Never turn an overlap into a ripple."""
    item.check()
    for lane in lanes:
        if not lane.items or lane.items[-1].last <= item.first:
            lane.items.append(item)
            return
    first = lanes[0]
    lanes.append(Lane(first.kind, first.name, dict(first.meta, part=len(lanes)), [item]))


def _media_lanes(track, assets, fps, lowest):
    state = _select(track, "id enabled muted locked soloed z_index")
    if track.kind == "audio":
        state.update(_select(track, "linked_video_track_id stream_ordinal"))
    lanes = [Lane(track.kind, track.name, state)]
    clips = sorted(track.clips, key=lambda c: c.timeline_in_ms)
    fields = "id asset_id source_in_ms source_out_ms timeline_in_ms timeline_out_ms playback_rate enabled"
    rows = cut_frames.in_slices([_select(c, fields) for c in clips])
    count = cut_frames.frame_index(max((c.timeline_out_ms for c in clips), default=0), 0, fps)
    cursor = 0
    for clip, row in zip(clips, rows):
        asset = assets[clip.asset_id]
        first, last = cut_frames.clip_frames(row, 0, fps, count, cursor if lowest and clip.enabled else None)
        if clip.enabled:
            cursor = max(last, cursor)
        speed = Fraction(str(clip.playback_rate))
        # Sample the real cut, including razor siblings and sub-frame gaps.
        if track.kind == "video":
            stamp, ahead = cut_frames.snapped_source(row, vars(asset), Fraction(first, 1) / fps, fps, speed)
            opening = max(0, math.floor((stamp + ahead) * fps))
            specific = dict(audio_enabled=clip.audio_enabled,
                            snapped_gap=first != cut_frames.frame_index(clip.timeline_in_ms, 0, fps))
        else:
            opening = cut_frames.frame_index(clip.source_in_ms, 0, fps)
            specific = _select(clip, "linked_video_clip_id link_group_id stream_index gain_db")
        extra = _stamp(first, last, clip.timeline_in_ms, clip.timeline_out_ms,
                       id=clip.id, asset_id=asset.asset_id, source_frame=opening, speed=str(speed),
                       source_ms=[clip.source_in_ms, clip.source_out_ms],
                       media_ms=asset.duration_ms, windows_path="\\" in asset.canonical_source, **specific)
        _put(lanes, Item(first, last, asset.display_name or asset.asset_id, extra,
                         _uri(asset.canonical_source), opening, speed, clip.enabled))
    return lanes


def _align_linked_audio(project, timeline):
    """A linked waveform and its picture refer to the same first source sample."""
    owners = {g.audio_track_id: g.video_track_id for g in project.av_track_groups if g.linked}
    pictures = {(l.meta["id"], i.meta["id"]): (l, i) for l in timeline.lanes
                if l.kind == "video" for i in l.items}
    primary = {(owners[l.meta["id"]], i.meta["linked_video_clip_id"]) for l in timeline.lanes
               if l.kind == "audio" and l.meta["id"] in owners for i in l.items}
    for lane in timeline.lanes:
        if lane.kind != "audio":
            continue
        follower = lane.meta["stream_ordinal"] >= 0
        owner = lane.meta["linked_video_track_id"] if follower else owners.get(lane.meta["id"])
        for item in lane.items:
            key = owner, item.meta["linked_video_clip_id"]
            if key not in pictures:
                continue
            video, picture = pictures[key]
            if any(item.meta[k] != picture.meta[k] for k in ("asset_id", "ms", "source_ms", "speed")):
                continue
            item.first, item.last, item.source = picture.first, picture.last, picture.source
            item.meta.update(frames=[item.first, item.last], source_frame=item.source,
                             snapped_gap=picture.meta["snapped_gap"])
            # Store the user's independent component switch as well as the
            # effective state exported to editors without paired tracks.
            audible = (picture.enabled and video.active and (follower or not video.meta["muted"])
                       and (picture.meta["audio_enabled"] or follower and key not in primary))
            if item.enabled and not audible:
                item.meta["silenced_by_video"] = True
                item.enabled = False


def _captions(project, timeline):
    from ..projects.document_read import read_value
    from ..subtitle_rules.subtitle_translation import translation_view
    from ..timeline.studio_edit_sequence import projected_cues, source_cue_id_of

    view = translation_view(project, include_status=False)
    records = (read_value(project, "generation_metadata", "translation_records") or {}).get("records", {})
    rows = sorted(projected_cues(project), key=lambda c: (c.start_ms, c.end_ms))
    count = cut_frames.frame_index(max((c.end_ms for c in rows), default=0), 0, timeline.fps)
    speakers = {s.id: _select(s, "id name color is_host hidden") for s in project.speakers}
    roles = timeline.meta["speaker_roles"]
    layers = {}
    for index, cue in enumerate(rows):
        first, last = cut_frames.row_frames(cue.start_ms, cue.end_ms, 0, timeline.fps, count)
        key = cue.id if cue.id in view else source_cue_id_of(cue.id)
        translation = view.get(key, {})
        cleared = bool((records.get(key) or {}).get("cleared"))
        detail = _stamp(first, last, cue.start_ms, cue.end_ms, id=cue.id, speaker_id=cue.speaker_id,
                        order=index, cleared=cleared, target=translation.get("target", ""))
        speaker = speakers.get(cue.speaker_id)
        if speaker:
            detail["speaker"] = speaker
        for owner in ("manual", "auto"):
            if cue.speaker_id in (roles.get(owner) or {}):
                detail[owner + "_role"] = roles[owner][cue.speaker_id]
        for kind, text in (("original", cue.text), ("translation", translation.get("text", ""))):
            if kind == "translation" and (not text or cleared):
                continue
            language = timeline.meta["language"] if kind == "original" else translation["target"]
            if (kind, language) not in layers:
                label = "原文" if kind == "original" else "译文"
                layers[kind, language] = [Lane(kind, f"{label} · {language}", dict(language=language))]
            info = dict(detail, lane_kind=kind, text_digest=hashlib.sha256(text.encode("utf-8")).hexdigest())
            _put(layers[kind, language], Item(first, last, text, info,
                                              enabled=not (speaker and speaker["hidden"])))
    for lanes in layers.values():
        timeline.lanes.extend(lanes)


def timeline_from_project(project, *, fps=None, name=None) -> Timeline:
    """Project current cuts and bilingual text into one rational, half-open frame domain."""
    from ..projects.document_read import read_value
    from ..media.audio_streams import asset_streams
    from ..projects.studio_project import canvas_asset
    from ..timeline.media_edit_time import asset_frame_rate
    from ..timeline.studio_edit_sequence import sequence_of
    from ..timeline.studio_media_pool import primary_video_track_id

    if isinstance(project, (str, PathLike)):
        from ..projects.portable_bundle import read_bundle_source
        project = read_bundle_source(project)
    elif (not project.video_tracks and not project.audio_tracks and project.media.path
          and not project.edit_sequence.get("empty_timeline")):
        # A caller can pass an unsaved, pre-track project. Materialize its
        # identity cut without borrowing the caller's mutable project.
        project = deepcopy(project)
        project.validate()
    if fps is None:
        fps = project.render_settings.get("fps") or asset_frame_rate(canvas_asset(project)) or 30
    fps = fps_fraction(fps)
    language = read_value(project, "generation_metadata", "language")
    if isinstance(language, dict):
        language = language.get("code") or language.get("adopted") or language.get("requested")
    chapter_bar = read_value(project, "studio_state", "chapter_bar") or {}
    roles = read_value(project, "studio_state", "speaker_roles") or {}
    meta = dict(version=1, fps=str(fps), width=project.media.width or 1920, height=project.media.height or 1080,
                language=language or "und", primary=primary_video_track_id(project),
                speakers=[asdict(s) for s in project.speakers],
                speaker_roles={k: roles[k] for k in ("manual", "auto", "expanded", "grouped", "cap",
                                                      "policy", "cap_chosen", "rule", "counts", "media_ms", "source")
                               if k in roles},
                groups=[asdict(g) for g in project.av_track_groups], chapters_enabled=chapter_bar.get("enabled", False))
    timeline = Timeline(name or project.media.display_name or "2ByteASR", fps, meta)
    assets = {a.asset_id: a for a in project.media_pool}
    stream_keys = {"ordinal", "index", "codec", "channels", "channel_layout", "sample_rate", "language",
                   "title", "default", "decodable", "start_ms", "duration_ms"}
    meta["streams"] = {a.asset_id: [{k: v for k, v in row.items() if k in stream_keys} for row in rows]
                       for a in project.media_pool if (rows := asset_streams(a))}
    tracks = sorted(project.video_tracks, key=lambda t: (t.z_index, t.id))
    bottom = next((t for t in tracks if t.enabled), None)
    for track in [*tracks, *project.audio_tracks]:
        timeline.lanes.extend(_media_lanes(track, assets, fps, track is bottom))
    _align_linked_audio(project, timeline)
    _captions(project, timeline)
    for mark in sequence_of(project).markers:
        at = cut_frames.frame_index(mark.time_ms, 0, fps)
        info = _stamp(at, at, mark.time_ms, mark.time_ms, id=mark.id, kind=mark.kind)
        timeline.marks.append(Item(at, at, mark.label, info))
    for chapter in chapter_bar.get("chapters", []):
        start, end = chapter["start_ms"], chapter["end_ms"]
        a, b = (cut_frames.frame_index(t, 0, fps) for t in (start, end))
        if a >= b:
            raise ValueError("章节不足一个输出帧")
        info = _stamp(a, b, start, end, chapter=True,
                      **{k: chapter[k] for k in ("id", "color", "summary") if k in chapter})
        timeline.marks.append(Item(a, b, chapter["title"], info))
    return timeline


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _text_reference(item, lane, height):
    # GeneratorReference has no standardized subtitle parameters. Retain
    # plain text and supply both VSE and Resolve's editable title fields.
    offset = 0.17 if lane.kind == "original" else 0.08
    offset += 0.18 * lane.meta.get("part", 0)
    position = [0.5, min(0.95, offset)]
    size = max(12, round(height / 20))
    value = escape(item.name).replace("\n", "<br/>")
    rich = {"Effect Name": "Rich Text", "Name": "Rich Text", "Type": 24, "Enabled": True,
            "Parameters": [{"Parameter ID": "title blob", "Title HTML": f'<span style="font-size:{size}pt">{value}</span>'},
                           {"Parameter ID": "position", "Parameter Value": position, "Variant Type": "POINTF"}]}
    params = {"text": item.name, "Resolve_OTIO": [rich]}
    strip = dict(type="TEXT", text=item.name, location=position, font_size=float(size))
    return params, strip


def _otio(timeline):
    def time(value):
        return dict(OTIO_SCHEMA="RationalTime.1", value=value, rate=float(timeline.fps))

    def span(start, count):
        return dict(OTIO_SCHEMA="TimeRange.1", start_time=time(start), duration=time(count))

    def entity(schema, name, data=None, **values):
        return dict(OTIO_SCHEMA=schema, name=name, metadata={META: data} if data else {}, **values)

    def node(schema, name, data=None, **values):
        return entity(schema, name, data, **dict(dict(enabled=True, source_range=None,
                                                     markers=[], effects=[]), **values))

    top = node("Stack.1", "tracks", children=[])
    for mark in timeline.marks:
        chapter = mark.meta.get("chapter")
        top["markers"].append(entity("Marker.2", mark.name, mark.meta, color="BLUE" if chapter else "RED",
                                     comment=mark.meta.get("summary", ""), marked_range=span(mark.first, mark.duration)))
    headers = []
    channel = 1
    hints = {}
    for mark in timeline.marks:
        # Editors may retain clip metadata but strip marker/track metadata.
        # Match existing markers only. Never reconstruct missing objects.
        digest = hashlib.sha256(mark.name.encode("utf-8")).hexdigest()
        hints.setdefault(f"{mark.first}/{digest}", []).append(mark.meta)
    for lane in timeline.lanes:
        headers.append(lane.description())
        track = node("Track.1", lane.name, lane.description(), kind="Audio" if lane.kind == "audio" else "Video",
                     enabled=lane.active, children=[])
        track["metadata"]["Resolve_OTIO"] = {"Locked": lane.meta.get("locked", False)}
        # VSE imports LinearTimeWarp as a separate speed strip immediately
        # above its owner. Reserve that channel to prevent it from displacing
        # only the overlapping portion of a later sound or text track.
        track["metadata"]["blender"] = {"channel": channel}
        channel += 2 if any(i.speed != 1 for i in lane.items) else 1
        top["children"].append(track)
        cursor = 0
        for item in lane.items:
            if item.first > cursor:
                track["children"].append(node("Gap.1", "", source_range=span(0, item.first - cursor)))
            cursor = item.last
            strip = None
            if lane.kind in CAPTIONS:
                params, strip = _text_reference(item, lane, timeline.meta["height"])
                ref = entity("GeneratorReference.1", item.name, generator_kind="Rich",
                             parameters=params, available_range=span(0, item.duration), available_image_bounds=None)
                ref["metadata"]["Resolve_OTIO"] = {"Generator Type": "Rich"}
            else:
                ref = entity("ExternalReference.1", item.name, target_url=item.uri, available_image_bounds=None,
                             available_range=span(0, _media_length(item, timeline.fps)))
            if lane.kind == "audio":
                strip = dict(type="SOUND", stream_index=item.meta["stream_index"],
                             volume=10 ** (item.meta["gain_db"] / 20))
            clip = node("Clip.2", item.name, dict(item.meta, lane_index=len(headers) - 1), enabled=item.enabled,
                        source_range=span(item.source, item.duration), active_media_reference_key="DEFAULT_MEDIA",
                        media_references={"DEFAULT_MEDIA": ref})
            if strip:
                clip["metadata"]["blender"] = {"strip": strip}
            if item.speed != 1:
                clip["effects"].append(entity("LinearTimeWarp.1", "Speed", effect_name="LinearTimeWarp",
                                              time_scalar=float(item.speed)))
            track["children"].append(clip)
    info = dict(timeline.meta, lanes=headers, marker_hints=hints)
    result = entity("Timeline.1", timeline.name, info, global_start_time=time(0), tracks=top)
    result["metadata"]["Resolve_OTIO"] = {"Resolve OTIO Meta Version": "1.0"}
    return _json(result).encode("utf-8")


def _media_length(item, fps):
    return max(item.source + math.ceil(item.duration * item.speed),
               cut_frames.frame_index(item.meta["media_ms"], 0, fps))


def _sub(parent, tag, text=None, **attributes):
    node = ET.SubElement(parent, tag, {k: str(v) for k, v in attributes.items()})
    if text is not None:
        node.text = str(text)
    return node


def _xml(root):
    # Literal CR is normalized to LF on XML input. A character reference
    # preserves verbatim subtitle text across a parse.
    body = ET.tostring(root, encoding="utf-8").replace(b"\r", b"&#13;")
    if re.search(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]|\xef\xbf[\xbe\xbf]", body):
        raise ValueError("XML 不能表示文本中的控制字符")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE {root.tag}>\n'.encode() + body


def _fcpxml(timeline):
    def sec(frames):
        # FCPXML time is a 64-bit numerator over a 32-bit denominator.
        value = (Fraction(frames) / timeline.fps).limit_denominator(2**31 - 1)
        if abs(value.numerator) >= 2**63:
            raise ValueError("FCPXML 时间超过可表示范围")
        return str(value) + "s"

    def metadata(parent, values):
        _sub(_sub(parent, "metadata"), "md", key=KEY, value=_json(values), type="string",
             editable=1, source="custom", displayName="2ByteASR")

    root = ET.Element("fcpxml", version="1.11")
    resources = _sub(root, "resources")
    _sub(resources, "format", id="r1", frameDuration=sec(1), width=timeline.meta["width"],
         height=timeline.meta["height"], fieldOrder="progressive")
    refs = {}
    for lane in timeline.lanes:
        if lane.kind in CAPTIONS:
            continue
        for item in lane.items:
            if item.uri not in refs:
                asset = _sub(resources, "asset", id=f"r{len(refs) + 2}", name=item.name, start="0s")
                _sub(asset, "media-rep", kind="original-media", src=item.uri)
                refs[item.uri] = asset, 0
            asset, length = refs[item.uri]
            if lane.kind == "video":
                asset.attrib.update(hasVideo="1", format="r1")
            else:
                asset.attrib.update(hasAudio="1")
                streams = timeline.meta["streams"].get(item.meta["asset_id"], [])
                if streams:
                    asset.set("audioSources", str(len(streams)))
                    channels = sum(int(s.get("channels") or 0) for s in streams)
                    if channels:
                        asset.set("audioChannels", str(channels))
            length = max(length, _media_length(item, timeline.fps))
            asset.set("duration", sec(length))
            refs[item.uri] = asset, length
    project = _sub(_sub(_sub(root, "library"), "event", name="2ByteASR"), "project", name=timeline.name)
    seq = _sub(project, "sequence", format="r1", duration=sec(timeline.duration), tcStart="0s", tcFormat="NDF")
    # A single gap owns the project clock. Connected clips on either side of
    # it can be deleted without also deleting the other tracks' anchors.
    gap = _sub(_sub(seq, "spine"), "gap", name="Gap", offset="0s", start="0s", duration=sec(timeline.duration))
    headers = {}
    video = audio = 0
    for lane in timeline.lanes:
        if lane.kind == "audio":
            audio -= 1
            number = audio
        else:
            video += 1
            number = video
        headers[str(number)] = lane.description()
        for item in lane.items:
            attrs = dict(name=item.name, offset=sec(item.first), start=sec(item.source), duration=sec(item.duration),
                         lane=number, enabled=int(lane.active and item.enabled))
            if lane.kind in CAPTIONS:
                role = "Original" if lane.kind == "original" else "Translation"
                language = lane.meta["language"]
                node = _sub(gap, "caption", **attrs, role=f"{role} {number}?captionFormat=ITT.{language}")
                text = _sub(node, "text", placement="bottom" if lane.kind == "original" else "top")
                _sub(text, "text-style", item.name)
                _sub(node, "note", PREFIX + _json(item.meta))
                continue
            ref = refs[item.uri][0].get("id")
            if lane.kind == "audio":
                # Keep the track clock on a regular clip and select the
                # actual component, including non-primary language streams.
                wrapper = _sub(gap, "clip", **attrs)
                node = _sub(wrapper, "audio", name=item.name, start=sec(item.source), offset=sec(item.source),
                            duration=sec(item.duration), ref=ref, srcID=item.meta["stream_index"] + 1)
                _sub(node, "note", PREFIX + _json(dict(item.meta, enabled=item.enabled)))
            else:
                node = _sub(gap, "asset-clip", **attrs, ref=ref, srcEnable="video")
            if item.speed != 1:
                mapping = _sub(node, "timeMap")
                for step in (0, item.duration):
                    _sub(mapping, "timept", time=sec(item.source + step),
                         value=sec(item.source + step * item.speed), interp="linear")
            if lane.kind == "video":
                metadata(node, dict(item.meta, enabled=item.enabled))
            elif item.meta["gain_db"]:
                _sub(node, "adjust-volume", amount=f'{item.meta["gain_db"]}dB')
    for mark in timeline.marks:
        _sub(gap, "chapter-marker" if mark.meta.get("chapter") else "marker", start=sec(mark.first),
             duration=sec(max(mark.duration, 1)), value=mark.name, note=PREFIX + _json(mark.meta))
    metadata(seq, dict(timeline.meta, lanes=headers))
    return _xml(root)


def _rate(parent, fps):
    base = round(fps)
    if fps not in (base, Fraction(base * 1000, 1001)):
        raise ValueError("Premiere XML 需要整数帧率或 NTSC 分数帧率")
    rate = _sub(parent, "rate")
    _sub(rate, "timebase", base)
    _sub(rate, "ntsc", str(fps != base).upper())


def _effect(parent, name, key, kind, media="video"):
    effect = _sub(parent, "effect")
    for tag, value in (("name", name), ("effectid", key), ("effecttype", kind), ("mediatype", media)):
        _sub(effect, tag, value)
    return effect


def _parameter(effect, key, name, value=None):
    param = _sub(effect, "parameter")
    _sub(param, "parameterid", key)
    _sub(param, "name", name)
    if value is not None:
        _sub(param, "value", value)
    return param


def _speed_graph(node, item, origin, length, kind):
    """XMEML in/out and when live on the retimed clock. Value addresses the source."""
    effect = _effect(_sub(node, "filter"), "Time Remap", "timeremap", "motion", kind)
    _parameter(effect, "variablespeed", "variablespeed", 0)
    _parameter(effect, "speed", "speed", float(item.speed * 100))
    _parameter(effect, "reverse", "reverse", "FALSE")
    graph = _parameter(effect, "graphdict", "graphdict")
    offset = item.source - origin * item.speed
    for when in sorted({0, origin, origin + item.duration, length}):
        key = _sub(graph, "keyframe")
        _sub(key, "when", when)
        _sub(key, "value", float(offset + when * item.speed))
        flag = ("speedkfin" if when == origin else "speedkfout" if when == origin + item.duration
                else "speedkfstart" if not when else "speedkfend")
        _sub(key, flag, "TRUE")
        if when == origin and offset:
            _sub(key, "anchoroffset", float(offset))


def _xmeml(timeline):
    root = ET.Element("xmeml", version="5")
    seq = _sub(root, "sequence", id="sequence-1")
    _sub(seq, "name", timeline.name)
    _sub(seq, "duration", timeline.duration)
    _rate(seq, timeline.fps)
    sections = {"video": [], "audio": []}
    media = _sub(seq, "media")
    for kind, headers in sections.items():
        section = _sub(media, kind)
        layout = _sub(_sub(section, "format"), "samplecharacteristics")
        if kind == "video":
            _rate(layout, timeline.fps)
            _sub(layout, "width", timeline.meta["width"])
            _sub(layout, "height", timeline.meta["height"])
        else:
            _sub(layout, "depth", 16)
            _sub(layout, "samplerate", 48000)
        for lane in timeline.lanes:
            if (kind == "audio") != (lane.kind == "audio"):
                continue
            headers.append(lane.description())
            track = _sub(section, "track")
            _sub(track, "enabled", str(lane.active).upper())
            _sub(track, "locked", str(lane.meta.get("locked", False)).upper())
            for index, item in enumerate(lane.items):
                key = f"{kind}-{len(headers)}-{index}"
                caption = lane.kind in CAPTIONS
                node = _sub(track, "generatoritem" if caption else "clipitem", id=key)
                _sub(node, "name", item.name)
                _rate(node, timeline.fps)
                origin = math.floor(item.source / item.speed)
                size = item.duration if caption else _media_length(item, timeline.fps)
                length = max(origin + item.duration, math.ceil(size / item.speed))
                for tag, value in (("enabled", str(item.enabled).upper()), ("duration", length),
                                   ("start", item.first), ("end", item.last), ("in", origin),
                                   ("out", origin + item.duration)):
                    _sub(node, tag, value)
                # XMEML has no track ID. Clip-local references survive the
                # deletion of a whole track before this one.
                info = dict(item.meta, lane_index=len(headers) - 1, lane_kind=lane.kind)
                _sub(_sub(node, "comments"), "clipcommenta", PREFIX + _json(info))
                if caption:
                    _parameter(_effect(node, "Text", "Text", "generator"), "str", "Text", item.name)
                    continue
                # Each reference is self-contained. Deleting the first use of
                # an asset must not strand all subsequent edits in the file.
                file = _sub(node, "file", id="file-" + key)
                _sub(file, "name", item.name)
                _sub(file, "pathurl", item.uri)
                _rate(file, timeline.fps)
                _sub(file, "duration", size)
                _sub(_sub(file, "media"), kind)
                source = _sub(node, "sourcetrack")
                _sub(source, "mediatype", kind)
                _sub(source, "trackindex", item.meta.get("stream_index", 0) + 1)
                if item.speed != 1:
                    _speed_graph(node, item, origin, length, kind)
    for mark in timeline.marks:
        node = _sub(seq, "marker")
        _sub(node, "name", mark.name)
        _sub(node, "in", mark.first)
        _sub(node, "out", mark.last if mark.duration else -1)
        prefix = "<CHAPTER>\n" if mark.meta.get("chapter") else ""
        _sub(node, "comment", prefix + PREFIX + _json(mark.meta))
    _sub(_sub(seq, "comments"), "mastercomment1", PREFIX + _json(dict(timeline.meta, lanes=sections)))
    return _xml(root)


def dumps_nle(project, format: str, *, fps=None, name=None) -> bytes:
    """Serialize directly to OTIO JSON, FCPXML 1.11 or Premiere/FCP 7 XMEML v5."""
    writer = {"otio": _otio, "fcpxml": _fcpxml, "xml": _xmeml}.get(format.lower().lstrip("."))
    if writer is None:
        raise ValueError("请选择 .otio、.fcpxml 或 .xml")
    data = writer(timeline_from_project(project, fps=fps, name=name))
    if len(data) > MAX_BYTES:
        raise ValueError("交换文件超过 128 MiB")
    return data


def export_nle(project, destination, *, fps=None, name=None) -> Path:
    """Write a new exchange file. Refuse replacement, including links to the original."""
    from ..projects.portable_bundle import _publish

    path = Path(destination)
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    data = dumps_nle(project, path.suffix, fps=fps, name=name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".nle-") as temp:
        stage = Path(temp) / "timeline"
        stage.write_bytes(data)
        _publish(stage, path)
    return path


def main():
    import argparse

    parser = argparse.ArgumentParser(description="把当前剪辑导出到新建的 OTIO、FCPXML 1.11 或 Premiere XML 文件")
    parser.add_argument("project", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--fps", help="例如 30000/1001 或 29.97。默认读取工程帧率")
    parser.add_argument("--name", help="序列名称")
    args = parser.parse_args()
    try:
        print(export_nle(args.project, args.destination, fps=args.fps, name=args.name))
    except (OSError, ValueError, ArithmeticError, RuntimeError) as exc:
        parser.exit(1, f"导出失败，{exc}\n")


if __name__ == "__main__":
    main()
