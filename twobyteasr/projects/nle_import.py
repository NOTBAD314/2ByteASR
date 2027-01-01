"""Read OTIO, FCPXML and XMEML edits into a new, independent Studio document.

Parsing does not open media, load a DTD, resolve network references or run an
editor. Unsupported time mappings fail explicitly instead of flattening edits.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from copy import deepcopy
from fractions import Fraction
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import warnings
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from ..exports import cut_frames
from ..exports.nle_exchange import (
    CAPTIONS, KEY, MAX_BYTES, META, PREFIX, Item, Lane, Timeline, fps_fraction,
)
from .studio_project import (
    AVTrackGroup, AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker,
    SubtitleProject, VideoClip, VideoTrack, save_project, span_fits_speed,
)


def _number(value) -> Fraction:
    text = str(value).strip()
    if len(text) > 64 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:/\d+|[eE][+-]?\d{1,2})?", text):
        raise ValueError("无效的时间、帧率或变速值")
    return Fraction(text)


def _yes(value):
    if str(value).lower() in ("true", "1"):
        return True
    if str(value).lower() in ("false", "0"):
        return False
    raise ValueError(f"不支持的开关值：{value}")


def _note(value):
    if not value or not value.startswith(PREFIX):
        return {}
    return json.loads(value[len(PREFIX):])


def _source_path(uri, windows):
    if not uri:
        raise ValueError("找不到片段对应的媒体地址")
    parts = urlsplit(uri)
    if parts.scheme.lower() == "file":
        path = unquote(parts.path, errors="strict")
        if re.match(r"^/[a-zA-Z]:/", path):
            path = path[1:]
        if parts.netloc and parts.netloc.lower() != "localhost":
            path = "//" + parts.netloc + path
    elif uri.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[/\\]", uri):
        # Editors may replace a file: URL with a native absolute pathname.
        # A literal %20 in such a filename must not be decoded twice.
        path = uri
    elif not parts.scheme:
        path = unquote(uri, errors="strict")
    else:
        raise ValueError("只能导入本地文件或共享卷路径")
    if not path or any(c in path for c in "\0\r\n") or "://" in path:
        raise ValueError("无效的媒体地址")
    if windows and (re.match(r"^[A-Za-z]:/", path) or path.startswith("//")):
        return path.replace("/", "\\")
    return path


def _lane(kind, meta, active=None, name=None):
    lane = Lane(kind, name or meta.get("name", ""), dict(meta))
    if active is not None and active != lane.active:
        # A native unmute must beat both older 'muted' and 'disabled' flags.
        lane.meta["enabled"] = active
        if active and kind == "audio":
            lane.meta["muted"] = False
    return lane


def _editable_text(name, value, meta):
    # Text generators in some editors expose only the clip name. A changed
    # generator parameter wins if both fields were edited independently.
    digest = meta.get("text_digest")
    if digest and value != name and hashlib.sha256(value.encode("utf-8")).hexdigest() == digest:
        return name
    return value


def _media_time(info, duration, fps):
    """A replaced asset can change length even when old comments survive."""
    prior = info.get("media_ms")
    if prior is None or abs(_ms(duration, fps) - int(prior)) > _ms(1, fps):
        info["media_ms"] = _ms(duration, fps)


class _RichText(HTMLParser):
    """Read visible title text only. Embedded style and URL values are never used."""

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def _generator_text(child, ref, info):
    params = ref.get("parameters", {})
    blender = child.get("metadata", {}).get("blender", {}).get("strip", {})
    texts = []
    if "text" in params:
        texts.append(params["text"])
    if "text" in blender:
        texts.append(blender["text"])
    for effect in params.get("Resolve_OTIO", []):
        for param in effect.get("Parameters", []):
            if "Title HTML" in param:
                title = _RichText()
                title.feed(param["Title HTML"])
                title.close()
                texts.append("".join(title.parts))
    name = child.get("name", "")
    if not texts:
        return name or ref.get("name", "")
    # Some applications update only their own title field. Respect an
    # edited value even when the original plain-text fallback survives.
    digest = info.get("text_digest")
    changed = [t for t in texts if hashlib.sha256(t.encode("utf-8")).hexdigest() != digest]
    if digest and len(set(changed)) > 1:
        raise ValueError("OTIO 的多个字幕字段被改成不同内容，请核对后再回导")
    return _editable_text(name, (changed or texts)[0], info)


def _otio(root):
    def meta(value):
        return value.get("metadata", {}).get(META, {})

    def rate(value):
        return _number(value["rate"])

    def frames(value):
        src = rate(value)
        # Audio samples can use an arbitrary clock, e.g. 48000 Hz.
        if 1 <= src <= 240:
            src = fps_fraction(src)
        if src <= 0:
            raise ValueError("OTIO 时间基准无效")
        return _number(value["value"]) * fps / src

    def markers(owner, offset=0, scalar=1):
        for mark in owner.get("markers", []):
            span = mark["marked_range"]
            start = offset + frames(span["start_time"]) / scalar
            end = start + frames(span["duration"]) / scalar
            detail = dict(meta(mark))
            if owner is stack and not detail:
                digest = hashlib.sha256(mark.get("name", "").encode("utf-8")).hexdigest()
                options = hints.get(f"{round(start)}/{digest}")
                if options:
                    detail = options.popleft()
                    old = detail.get("frames")
                    if old and end - start <= 1:
                        end = old[1]
            if detail.get("chapter") and mark.get("comment"):
                detail["summary"] = mark["comment"]
            out.marks.append(Item(round(start), round(end), mark.get("name", ""), detail))

    if root.get("OTIO_SCHEMA") != "Timeline.1" or root["tracks"]["OTIO_SCHEMA"] != "Stack.1":
        raise ValueError("需要一条 OTIO Timeline")
    stack = root["tracks"]
    clock = root.get("global_start_time")
    if clock and 1 <= rate(clock) <= 240:
        fps = fps_fraction(rate(clock))
    else:
        fallback = next((rate(c["source_range"]["duration"]) for t in stack["children"]
                         for c in t["children"] if c.get("source_range")
                         and 1 <= rate(c["source_range"]["duration"]) <= 240), 30)
        fps = fps_fraction(meta(root).get("fps", fallback))
    out = Timeline(root.get("name", ""), fps, meta(root))
    hints = {k: deque(v) for k, v in out.meta.get("marker_hints", {}).items()}
    markers(stack)
    if stack.get("source_range") or stack.get("effects"):
        raise ValueError("请先展开裁切或变速的 OTIO 轨道组")
    for track in stack["children"]:
        if track["OTIO_SCHEMA"] != "Track.1" or track.get("source_range") or track.get("effects"):
            raise ValueError("不支持嵌套或单独裁切的 OTIO 轨")
        kind = {"Video": "video", "Audio": "audio"}[track["kind"]]
        detail = dict(meta(track))
        if not detail:
            indexes = Counter(meta(c)["lane_index"] for c in track["children"] if "lane_index" in meta(c))
            headers = out.meta.get("lanes", [])
            if indexes:
                index = indexes.most_common(1)[0][0]
                if 0 <= index < len(headers) and (headers[index]["kind"] == "audio") == (kind == "audio"):
                    detail = dict(headers[index])
        resolve = track.get("metadata", {}).get("Resolve_OTIO", {})
        if "Locked" in resolve:
            detail["locked"] = _yes(resolve["Locked"])
        if kind == "video" and detail.get("kind") in CAPTIONS:
            kind = detail["kind"]
        lane = _lane(kind, detail, _yes(track.get("enabled", True)), track.get("name"))
        markers(track)
        cursor = Fraction(0)
        for child in track["children"]:
            schema = child["OTIO_SCHEMA"]
            if schema not in ("Gap.1", "Clip.1", "Clip.2"):
                raise ValueError(f"请展开 OTIO 转场或嵌套项：{schema}")
            ref = child.get("media_reference") or child.get("media_references", {}).get(
                child.get("active_media_reference_key", "DEFAULT_MEDIA"), {})
            available = ref.get("available_range")
            span = child.get("source_range") or available
            if not span:
                raise ValueError("OTIO 片段没有可读的区间")
            duration = frames(span["duration"])
            if duration < 0:
                raise ValueError("OTIO 区间长度不能为负数")
            first = cursor
            cursor += duration
            if schema == "Gap.1":
                markers(child, first)
                continue
            speed = Fraction(1)
            for effect in child.get("effects", []):
                if _yes(effect.get("enabled", True)):
                    if effect["OTIO_SCHEMA"] == "Effect.1" and effect.get("effect_name") == "Resolve Effect":
                        resolve = effect.get("metadata", {}).get("Resolve_OTIO", {})
                        if resolve.get("Effect Name") == "Retime and Scaling" and any(
                                p.get("Parameter ID") != "scale" for p in resolve.get("Parameters", [])):
                            raise ValueError("无法确认 Resolve 的时间变换")
                        warnings.warn("只回导剪辑和字幕。Resolve 的画面或混音效果不会应用。", UserWarning)
                        continue
                    if effect["OTIO_SCHEMA"] != "LinearTimeWarp.1":
                        raise ValueError("OTIO 只支持恒定变速效果")
                    speed *= _number(effect["time_scalar"])
            opening = frames(span["start_time"])
            markers(child, first - opening / speed, speed)
            base = frames(available["start_time"]) if available else 0
            name = child.get("name", "")
            info = dict(meta(child))
            strip = child.get("metadata", {}).get("blender", {}).get("strip", {})
            if kind == "audio" and "stream_index" in strip:
                info["stream_index"] = int(strip["stream_index"])
            if ref.get("OTIO_SCHEMA") == "GeneratorReference.1":
                if ref.get("generator_kind", "").lower() not in ("text", "title", "subtitle", "rich"):
                    raise ValueError("无法把该 OTIO 生成器作为字幕导入")
                if lane.kind not in CAPTIONS:
                    if lane.items or lane.kind == "audio":
                        raise ValueError("请把 OTIO 字幕放在单独的视频轨")
                    lane.kind = info.get("lane_kind", "original")
                name = _generator_text(child, ref, info)
            elif lane.kind in CAPTIONS or not ref.get("target_url"):
                raise ValueError("OTIO 片段缺少素材或可编辑的文字")
            if available:
                _media_time(info, frames(available["duration"]), fps)
            lane.items.append(Item(round(first), round(cursor), name, info, ref.get("target_url", ""),
                                   round(opening - base), speed, _yes(child.get("enabled", True))))
        out.lanes.append(lane)
    return out


def _seconds(value):
    if not value.endswith("s"):
        raise ValueError("FCPXML 时间必须以秒为单位")
    return _number(value[:-1])


def _fcptime(node, start):
    points = node.findall("timeMap/timept")
    if not points:
        return start, Fraction(1)
    if len(points) < 2 or any(p.get("interp", "linear") != "linear" for p in points):
        raise ValueError("FCPXML 只支持正向线性变速")
    samples = [(_seconds(p.get("time")), _seconds(p.get("value"))) for p in points]
    x, y = samples[0]
    slope = (samples[1][1] - y) / (samples[1][0] - x)
    if slope <= 0 or any(a >= b or v - u != (b - a) * slope
                         for (a, u), (b, v) in zip(samples, samples[1:])):
        raise ValueError("FCPXML 不支持反向或非恒定变速")
    return y + (start - x) * slope, slope


def _fcpxml(root):
    def metadata(node):
        row = node.find(f"metadata/md[@key='{KEY}']")
        return json.loads(row.get("value")) if row is not None else {}

    def at(value):
        return cut_frames.frame_index(value * 1000, 0, fps)

    def lane_for(kind, number, role):
        key = kind, number
        if key not in lanes:
            info = {}
            if kind in CAPTIONS and "?captionFormat=" in role:
                info["language"] = role.rsplit(".", 1)[-1]
            lanes[key] = _lane(kind, info, name=role)
        return lanes[key]

    def read(node, first, parent_lane=0, depth=0, *, bounds=None, active=True):
        if depth > 32:
            raise ValueError("FCPXML 嵌套层数过多")
        tag = node.tag
        asset = assets.get(node.get("ref"))
        media_start = _seconds(asset.get("start", "0s")) if asset is not None else Fraction(0)
        start = _seconds(node.get("start", "0s")) if "start" in node.attrib else media_start
        default = asset.get("duration") if asset is not None else None
        duration = _seconds(node.get("duration") or default or "")
        if duration <= 0:
            raise ValueError("FCPXML 片段时长无效")
        number = int(node.get("lane", "0")) or parent_lane
        absolute = first - start
        enabled = active and _yes(node.get("enabled", "1"))
        if bounds is not None:
            # Contained audio/video components are trimmed by their clip.
            # Connected lanes may extend beyond their anchor.
            visible = max(first, bounds[0])
            end = min(first + duration, bounds[1])
            if end <= visible:
                return end
            start += visible - first
            first, duration = visible, end - visible
        if tag in ("caption", "title"):
            role = node.get("role", "")
            info = _note(node.findtext("note"))
            kind = "translation" if role.startswith("Translation ") else info.get("lane_kind", "original")
            if ("translation", number) in lanes and ("original", number) not in lanes:
                kind = "translation"
            lane = lane_for(kind, number, role)
            text = "\n".join("".join(t.itertext()) for t in node.findall("text"))
            if not node.findall("text"):
                raise ValueError("FCPXML 标题缺少可编辑文字")
            lane.items.append(Item(at(first), at(first + duration), text,
                                   info, enabled=enabled))
        elif tag in ("asset-clip", "video", "audio"):
            if asset is None:
                raise ValueError("FCPXML 素材引用不存在")
            rep = asset.find("media-rep[@kind='original-media']")
            if rep is None:
                rep = asset.find("media-rep")
            uri = rep.get("src") if rep is not None else asset.get("src", "")
            source, speed = _fcptime(node, start)
            detail = metadata(node) or _note(node.findtext("note"))
            if default:
                _media_time(detail, _seconds(default) * fps, fps)
            take = node.get("srcEnable", "all") if tag == "asset-clip" else tag
            kinds = []
            if take == "all":
                if asset.get("hasVideo", "1") == "1":
                    kinds.append("video")
                if asset.get("hasAudio") == "1" or not kinds:
                    kinds.append("audio")
            elif take in ("video", "audio"):
                kinds.append(take)
            else:
                raise ValueError("无法识别 FCPXML 素材分量")
            for kind in kinds:
                lane = lane_for(kind, number, node.get(kind + "Role", node.get("role", "")))
                info = dict(detail)
                if kind == "audio" and node.get("srcID"):
                    info["stream_index"] = int(node.get("srcID")) - 1
                volume = node.find("adjust-volume")
                if kind == "audio" and volume is not None and volume.get("amount"):
                    info["gain_db"] = float(volume.get("amount").removesuffix("dB"))
                name = node.get("name") or asset.get("name", "")
                lane.items.append(Item(at(first), at(first + duration), name, info, uri,
                                       at(source - media_start), speed, enabled))
        elif tag not in ("gap", "clip"):
            raise ValueError(f"请先展开 FCPXML 转场或复合片段：{tag}")
        elif node.find("timeMap") is not None:
            raise ValueError("请先展开复合片段的时间映射")
        for child in node:
            if child.tag in ("marker", "chapter-marker"):
                stamp = absolute + _seconds(child.get("start"))
                info = _note(child.get("note"))
                chapter = child.tag == "chapter-marker"
                info["chapter"] = chapter
                end = stamp + (_seconds(child.get("duration", "0s")) if chapter else 0)
                out.marks.append(Item(at(stamp), at(end), child.get("value", ""), info))
            elif child.tag in ("asset-clip", "video", "audio", "caption", "title", "clip"):
                offset = _seconds(child.get("offset")) if child.get("offset") else start
                limit = (first, first + duration) if tag == "clip" and not int(child.get("lane", "0")) else None
                read(child, absolute + offset, number, depth + 1, bounds=limit, active=enabled)
            elif child.tag in ("ref-clip", "mc-clip", "sync-clip", "audition", "spine", "transition"):
                raise ValueError(f"请先展开 FCPXML 的 {child.tag}")
        return first + duration

    projects = root.findall(".//project")
    if len(projects) != 1 or projects[0].find("sequence/spine") is None:
        raise ValueError("FCPXML 需要一个含时间轴的项目")
    seq = projects[0].find("sequence")
    formats = {f.get("id"): f for f in root.findall("resources/format")}
    assets = {a.get("id"): a for a in root.findall("resources/asset")}
    fmt = formats[seq.get("format")]
    fps = fps_fraction(1 / _seconds(fmt.get("frameDuration")))
    data = metadata(seq)
    data.update(width=int(fmt.get("width", 1920)), height=int(fmt.get("height", 1080)))
    out = Timeline(projects[0].get("name", ""), fps, data)
    lanes = {(h["kind"], int(number)): _lane(h["kind"], h)
             for number, h in data.get("lanes", {}).items()}
    base = _seconds(seq.get("tcStart", "0s"))
    cursor = Fraction(0)
    for child in seq.find("spine"):
        first = _seconds(child.get("offset")) - base if child.get("offset") else cursor
        cursor = read(child, first)
    # JSON serializers may reorder the header. The signed lane number is the
    # actual stacking order, independent of resource or element order.
    out.lanes = [lane for _, lane in sorted(lanes.items(), key=lambda pair: abs(pair[0][1]))]
    for lane in out.lanes:
        # FCPXML combines track and clip mute into a single switch. If
        # just one item was turned on, its siblings must stay off.
        if not lane.active:
            if any(item.enabled for item in lane.items):
                lane.meta.update(enabled=True, muted=False)
            else:
                for item in lane.items:
                    item.enabled = _yes(item.meta.get("enabled", True))
    return out


def _xrate(node):
    base = int(node.findtext("rate/timebase"))
    return fps_fraction(Fraction(base * 1000, 1001) if _yes(node.findtext("rate/ntsc", "FALSE")) else base)


def _xsource(node, origin):
    for effect in node.findall("filter/effect"):
        if effect.findtext("effectid", "").lower() != "timeremap":
            continue
        params = {p.findtext("parameterid", "").lower(): p for p in effect.findall("parameter")}

        def value(key, default):
            return params[key].findtext("value", default) if key in params else default

        if _yes(value("variablespeed", 0)) or _yes(value("reverse", 0)):
            raise ValueError("Premiere XML 只支持正向恒定变速")
        graph = params.get("graphdict")
        keys = [] if graph is None else [(int(k.findtext("when")), _number(k.findtext("value")))
                                         for k in graph.findall("keyframe")]
        if "speed" in params:
            speed = _number(value("speed", 0)) / 100
        elif len(keys) >= 2:
            speed = (keys[-1][1] - keys[0][1]) / (keys[-1][0] - keys[0][0])
        else:
            raise ValueError("Premiere 时间映射缺少速度")
        offset = Fraction(0)
        if keys:
            pos, media = keys[0]
            offset = media - pos * speed
            if any(abs(s - t * speed - offset) > Fraction(1, 1000) for t, s in keys[1:-1]):
                raise ValueError("Premiere 速度曲线不是恒定变速")
        return round(origin * speed + offset), speed
    return origin, Fraction(1)


def _xmeml(root):
    sequences = root.findall("sequence") or root.findall(".//children/sequence")
    if len(sequences) != 1:
        raise ValueError("Premiere XML 需要一条序列")
    seq = sequences[0]
    if seq.find(".//transitionitem") is not None:
        raise ValueError("请先把 Premiere 转场展开为普通切点")
    fps = _xrate(seq)
    data = _note(seq.findtext("comments/mastercomment1"))
    for key in ("width", "height"):
        size = seq.findtext("media/video/format/samplecharacteristics/" + key)
        if size:
            data[key] = int(size)
    out = Timeline(seq.findtext("name", ""), fps, data)
    files = {f.get("id"): f for f in root.iter("file") if f.get("id") and f.findtext("pathurl")}
    for kind in ("video", "audio"):
        headers = data.get("lanes", {}).get(kind, [])
        for index, track in enumerate(seq.findall("media/" + kind + "/track")):
            notes = {node: _note(node.findtext("comments/clipcommenta")) for node in track
                     if node.tag in ("clipitem", "generatoritem")}
            indexes = Counter(d["lane_index"] for d in notes.values() if "lane_index" in d)
            number = indexes.most_common(1)[0][0] if indexes else index
            header = headers[number] if 0 <= number < len(headers) else {}
            category = header.get("kind", kind)
            if track.find("clipitem") is not None and category in CAPTIONS:
                category, header = kind, {}
            if not header and notes:
                category = next(iter(notes.values())).get("lane_kind", category)
            if track.find("generatoritem") is not None and category not in CAPTIONS:
                category = "original"
            lane = _lane(category, header, _yes(track.findtext("enabled", "TRUE")), track.findtext("name"))
            lane.meta["locked"] = _yes(track.findtext("locked", "FALSE"))
            out.lanes.append(lane)
            for node in track:
                if node.tag not in ("clipitem", "generatoritem"):
                    continue
                if node.find("rate/timebase") is not None and _xrate(node) != fps:
                    raise ValueError("请先统一 Premiere 序列和片段的帧率")
                first, last = (int(node.findtext(k)) for k in ("start", "end"))
                origin = int(node.findtext("in", "0"))
                info = notes[node]
                name = node.findtext("name", "")
                active = _yes(node.findtext("enabled", "TRUE"))
                if node.tag == "generatoritem":
                    text = next((p.findtext("value", "") for p in node.findall("effect/parameter")
                                 if p.findtext("parameterid", "").lower() in ("str", "text")), None)
                    if text is None:
                        raise ValueError("无法把 Premiere 生成器还原为文字")
                    lane.items.append(Item(first, last, _editable_text(name, text, info), info, enabled=active))
                    continue
                if category in CAPTIONS:
                    raise ValueError("请把字幕与媒体分轨后再交换")
                file = node.find("file")
                if file is None:
                    raise ValueError("Premiere 片段没有引用素材")
                if not file.findtext("pathurl"):
                    file = files[file.get("id")]
                source, speed = _xsource(node, origin)
                if kind == "audio":
                    info["stream_index"] = int(node.findtext("sourcetrack/trackindex", 1)) - 1
                if file.findtext("duration"):
                    _media_time(info, int(file.findtext("duration")), fps)
                lane.items.append(Item(first, last, name or file.findtext("name", ""), info,
                                       file.findtext("pathurl"), source, speed, active))
    for marker in seq.findall("marker"):
        first = int(marker.findtext("in"))
        last = int(marker.findtext("out", -1))
        comment = marker.findtext("comment", "")
        info = _note(comment.removeprefix("<CHAPTER>").lstrip())
        info["chapter"] = comment.startswith("<CHAPTER>")
        out.marks.append(Item(first, max(first, last), marker.findtext("name", ""), info))
    return out


def parse_nle(data: bytes | str) -> Timeline:
    """Read the native edit list. Only a bare DOCTYPE is permitted."""
    if len(data) > MAX_BYTES:
        raise ValueError("交换文件超过 128 MiB")
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        data = data.lstrip("\ufeff \t\r\n")
        if data.startswith("{"):
            timeline = _otio(json.loads(data))
        else:
            data = re.sub(r"<!DOCTYPE\s+(fcpxml|xmeml)\s*>", "", data, count=1)
            if "\0" in data or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", data, re.I):
                raise ValueError("交换文件不能声明实体或外部 DTD")
            root = ET.fromstring(data)
            timeline = {"fcpxml": _fcpxml, "xmeml": _xmeml}[root.tag](root)
        for lane in timeline.lanes:
            if lane.kind not in ("video", "audio", *CAPTIONS):
                raise ValueError("未知的轨道类型")
            for item in lane.items:
                item.check()
        return timeline
    except (TypeError, KeyError, AttributeError, IndexError, RecursionError, ArithmeticError, ET.ParseError) as exc:
        raise ValueError(f"时间轴字段缺失或无效：{exc}") from exc


def _unique(used, suggested, prefix):
    key = str(suggested or "").strip()
    if not key or key in used:
        # Editors may duplicate the original item's custom data on both
        # halves of a razor cut. The second instance needs its own identity.
        index = len(used) + 1
        key = prefix + str(index)
        while key in used:
            index += 1
            key = prefix + str(index)
    used.add(key)
    return key


def _ms(frame, fps):
    return round(frame * 1000 / fps)


def _bounds(item, fps):
    """Keep authored sub-frame precision only on a native range left intact."""
    old = item.meta.get("ms")
    if item.meta.get("frames") == [item.first, item.last] and isinstance(old, list) and len(old) == 2:
        a, b = old
        if type(a) is int and type(b) is int and 0 <= a <= b:
            first, last = (cut_frames.frame_index(t, 0, fps) for t in (a, b))
            if item.meta.get("snapped_gap"):
                # Preserve the identical authored interval on both sides of
                # a linked A/V cut, including followers on the sound lane.
                first = cut_frames.snap_subframe_gap(first, item.first, a, 0, fps)
            if (first, last) == (item.first, item.last):
                return a, b
    return _ms(item.first, fps), _ms(item.last, fps)


def _clip(item, fps, asset, key, video):
    info = item.meta
    if "speed" in info:
        authored = _number(info["speed"])
        if abs(authored - item.speed) * item.duration < Fraction(1, 1000000):
            item.speed = authored
    a, b = _bounds(item, fps)
    start = _ms(item.source, fps)
    end = start + max(1, round((b - a) * item.speed))
    stored = info.get("source_ms")
    if (info.get("frames") == [item.first, item.last] and info.get("source_frame") == item.source
            and info.get("speed") == str(item.speed) and info.get("ms") == [a, b]
            and isinstance(stored, list) and len(stored) == 2 and all(type(t) is int for t in stored)
            and 0 <= stored[0] < stored[1] and abs(start - stored[0]) <= _ms(10, fps)
            and span_fits_speed(b - a, stored[1] - stored[0], float(item.speed))):
        start, end = stored
    kw = dict(id=key, asset_id=asset.asset_id, source_in_ms=start, source_out_ms=end,
              timeline_in_ms=a, timeline_out_ms=b, playback_rate=float(item.speed), enabled=item.enabled)
    if not info.get("media_ms"):
        asset.duration_ms = max(asset.duration_ms, end)
    if video:
        asset.video_metadata["has_video"] = True
        return VideoClip(**kw, audio_enabled=_yes(info.get("audio_enabled", False)))
    asset.audio_metadata["has_audio"] = True
    return AudioClip(**kw, stream_index=int(info.get("stream_index", 0)), gain_db=float(info.get("gain_db", 0)),
                     link_group_id=info.get("link_group_id", ""),
                     linked_video_clip_id=info.get("linked_video_clip_id", ""))


def _geometry(c):
    return (c.asset_id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, c.playback_rate)


def _link_audio(project, groups):
    """Do not let automatic A/V repair resurrect deleted sound or overwrite a split edit."""
    video = {t.id: t for t in project.video_tracks}
    audio = {t.id: t for t in project.audio_tracks}
    pictures = {c.id: c for t in video.values() for c in t.clips}
    grouped = set()
    primary = {}
    sources = {a.asset_id: a for a in project.media_pool}
    for data in groups:
        track = video.get(data.get("video_track_id"))
        sound = audio.get(data.get("audio_track_id"))
        if track is None or sound is None:
            continue
        group = AVTrackGroup(**data)
        primary[track.id] = sound
        if group.linked:
            by_id = {c.linked_video_clip_id: c for c in sound.clips if c.linked_video_clip_id}
            linked = {c.id: c for c in track.clips}
            if any(k not in linked or _geometry(c) != _geometry(linked[k]) for k, c in by_id.items()):
                group.linked = False
            else:
                for clip in track.clips:
                    if clip.id not in by_id and sources[clip.asset_id].audio_metadata["has_audio"]:
                        clip.audio_enabled = False
        grouped.add(track.id)
        project.av_track_groups.append(group)
    for track in video.values():
        if track.id not in grouped:
            for clip in track.clips:
                clip.audio_enabled = False
    for track in audio.values():
        if track.linked_video_track_id not in video:
            track.linked_video_track_id = ""
        if track.stream_ordinal >= 0:
            # An edited follower becomes a freestanding lane. Otherwise
            # validation mirrors V1 and silently throws away the edits.
            owner = video.get(track.linked_video_track_id)
            main = primary.get(track.linked_video_track_id)
            played = {c.linked_video_clip_id: c.stream_index for c in main.clips} if main else {}
            present = {c.linked_video_clip_id for c in track.clips}
            expected = set()
            for c in owner.clips if owner else ():
                if not c.audio_enabled and c.id not in played and c.id not in present:
                    continue
                streams = sources[c.asset_id].audio_metadata.get("streams", [])
                if played.get(c.id) != track.stream_ordinal and any(
                        s["ordinal"] == track.stream_ordinal for s in streams):
                    expected.add(c.id)
            if (expected != present or any(c.stream_index != track.stream_ordinal for c in track.clips)
                    or any(_geometry(c) != _geometry(pictures[c.linked_video_clip_id]) for c in track.clips)):
                track.stream_ordinal = -1
        for clip in track.clips:
            if clip.linked_video_clip_id not in pictures:
                clip.linked_video_clip_id = clip.link_group_id = ""


def _tracks(project, timeline):
    fps = timeline.fps
    clips, tracks = defaultdict(set), defaultdict(set)
    media, asset_ids, merged = {}, set(), {}
    silenced = set()
    for lane in timeline.lanes:
        if lane.kind in CAPTIONS:
            continue
        video = lane.kind == "video"
        info = lane.meta
        rows = project.video_tracks if video else project.audio_tracks
        key = info.get("id")
        identity = (lane.kind, key)
        if info.get("part") and identity in merged:
            track = merged[identity]
        else:
            key = _unique(tracks[lane.kind], key, "V" if video else "A")
            cls = VideoTrack if video else AudioTrack
            track = cls(id=key, name=lane.name or key, z_index=int(info.get("z_index", len(rows))),
                        **{k: _yes(info[k]) for k in ("enabled", "muted", "soloed", "locked") if k in info})
            if not video:
                track.stream_ordinal = int(info.get("stream_ordinal", -1))
                track.linked_video_track_id = info.get("linked_video_track_id", "")
            rows.append(track)
            merged[identity] = track
        for item in lane.items:
            path = _source_path(item.uri, item.meta.get("windows_path"))
            label = item.meta.get("asset_id")
            # The same ID with a new URL represents an external replacement.
            if (label, path) not in media:
                aid = _unique(asset_ids, label, "asset-")
                asset = MediaAsset(aid, path, item.name, duration_ms=int(item.meta.get("media_ms", 0)),
                                   video_metadata=dict(has_video=False, fps=float(fps)),
                                   audio_metadata=dict(has_audio=False))
                streams = timeline.meta.get("streams", {}).get(label)
                if streams:
                    asset.audio_metadata["streams"] = streams
                project.media_pool.append(asset)
                media[label, path] = asset
            cid = _unique(clips[lane.kind], item.meta.get("id"), "clip-" if video else "audio-")
            if item.meta.get("silenced_by_video") and not item.enabled:
                silenced.add(cid)
            track.clips.append(_clip(item, fps, media[label, path], cid, video))
    # The editor may have reordered layers while keeping old clip metadata.
    # Leave untouched z values (including sparse ones) alone on a round trip.
    layers = [(v.z_index, v.id) for v in project.video_tracks]
    if layers != sorted(layers):
        for index, track in enumerate(project.video_tracks):
            track.z_index = index
    for asset in project.media_pool:
        if asset.audio_metadata.get("streams"):
            asset.audio_metadata["stream_lanes_for"] = list(tracks["video"])
    _link_audio(project, timeline.meta.get("groups", []))
    linked = {g.audio_track_id for g in project.av_track_groups if g.linked}
    for sound in project.audio_tracks:
        if sound.stream_ordinal >= 0 or sound.id in linked:
            for clip in sound.clips:
                if clip.id in silenced:
                    clip.enabled = True
    if project.media_pool:
        main = next((a for a in project.media_pool if a.video_metadata["has_video"]), project.media_pool[0])
        project.media.path = main.canonical_source
        project.media.duration_ms = main.duration_ms
    primary = timeline.meta.get("primary")
    if primary in tracks["video"]:
        project.studio_state["primary_video_track_id"] = primary


def _captions(project, timeline):
    from ..subtitle_rules import subtitle_translation as trans

    for speaker in timeline.meta.get("speakers", []):
        project.speakers.append(StudioSpeaker(**speaker))
    if timeline.meta.get("speaker_roles"):
        project.studio_state["speaker_roles"] = timeline.meta["speaker_roles"]
    if timeline.meta.get("language") not in (None, "und"):
        project.generation_metadata["language"] = {"code": timeline.meta["language"]}
    speaker_ids = {s.id for s in project.speakers}
    paired = defaultdict(deque)
    used, records, translations = set(), {}, {}

    def make(item, text):
        key = _unique(used, item.meta.get("id"), "cue-")
        start, end = _bounds(item, timeline.fps)
        cue = StudioCue(key, start, end, text, speaker_id=item.meta.get("speaker_id", "S00"))
        speaker = item.meta.get("speaker")
        if speaker and speaker["id"] == cue.speaker_id and cue.speaker_id not in speaker_ids:
            project.speakers.append(StudioSpeaker(**speaker))
            speaker_ids.add(cue.speaker_id)
        for owner in ("manual", "auto"):
            if owner + "_role" in item.meta:
                roles = project.studio_state.setdefault("speaker_roles", {})
                roles.setdefault(owner, {}).setdefault(cue.speaker_id, item.meta[owner + "_role"])
        project.cues.append(cue)
        return cue

    def translate(cue, text, target):
        target = trans.normalize_target(target or trans.DEFAULT_TARGET)
        records[cue.id] = trans._record(text, cue.text, origin=trans.ORIGIN_MANUAL, target=target,
                                        cleared=True if not text else None)
        if text:
            translations[cue.id] = text

    for kind in CAPTIONS:
        for lane in timeline.lanes:
            if lane.kind != kind:
                continue
            for item in lane.items:
                key = item.meta.get("id"), item.first, item.last, item.meta.get("speaker_id")
                target = item.meta.get("target") or lane.meta.get("language")
                if kind == "original":
                    cue = make(item, item.name)
                    paired[key].append(cue)
                    if item.meta.get("cleared"):
                        translate(cue, "", target)
                else:
                    # An independently trimmed translation no longer shares
                    # an interval with the original. Keep it on its own cue.
                    cue = paired[key].popleft() if paired[key] else make(item, "")
                    translate(cue, item.name, target)
    project.cues.sort(key=lambda c: (c.start_ms, c.end_ms))
    if records:
        container = trans._empty_container(next(iter(records.values()))["target"])
        container["records"] = records
        project.generation_metadata.update(translations=translations, translation_records=container)


def _sequence(project, timeline):
    from ..timeline.studio_edit_sequence import EditSequence, TimelineMarker, VideoSegment, store_sequence
    from ..timeline.studio_media_pool import primary_video_track_id

    assets = {a.asset_id: a for a in project.media_pool}
    primary = next((v for v in project.video_tracks if v.id == primary_video_track_id(project)), None)
    sequence = EditSequence(source_path=project.media.path, source_duration_ms=project.media.duration_ms,
                            video_track_locked=bool(primary and primary.locked),
                            empty_timeline=not primary or not primary.clips)
    if primary:
        sequence.segments = [VideoSegment(c.id, assets[c.asset_id].canonical_source,
                                           c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
                             for c in primary.clips]
    chapters, marks, chapter_ids = [], set(), set()
    for mark in timeline.marks:
        if mark.first < 0:
            raise ValueError("标记位于时间轴起点之前")
        start, end = _bounds(mark, timeline.fps)
        info = mark.meta
        if info.get("chapter"):
            key = _unique(chapter_ids, info.get("id"), "chapter-")
            chapters.append(dict(id=key, start_ms=start, end_ms=end, title=mark.name,
                                 **{k: info[k] for k in ("color", "summary") if k in info}))
        else:
            key = _unique(marks, info.get("id"), "mark-")
            sequence.markers.append(TimelineMarker(key, start, mark.name, info.get("kind", "note")))
    if chapters:
        chapters.sort(key=lambda c: c["start_ms"])
        for i, chapter in enumerate(chapters):
            if chapter["end_ms"] <= chapter["start_ms"]:
                chapter["end_ms"] = (chapters[i + 1]["start_ms"] if i + 1 < len(chapters)
                                     else _ms(timeline.duration, timeline.fps))
        project.studio_state["chapter_bar"] = dict(enabled=timeline.meta.get("chapters_enabled", True),
                                                  chapters=chapters)
    store_sequence(project, sequence)


def loads_nle(data: bytes | str) -> SubtitleProject:
    """Return a validated, detached project with a fresh identity."""
    tl = parse_nle(data)
    try:
        media = StudioMedia("", tl.name, width=int(tl.meta.get("width", 1920)), height=int(tl.meta.get("height", 1080)))
        project = SubtitleProject(media, render_settings=dict(fps=float(tl.fps), _cue_domain="timeline"))
        _tracks(project, tl)
        _captions(project, tl)
        _sequence(project, tl)
        project.validate()
        return project
    except (TypeError, KeyError, AttributeError, IndexError, RecursionError, ArithmeticError) as exc:
        raise ValueError(f"无法还原剪辑属性：{exc}") from exc


def import_nle(source, destination=None) -> SubtitleProject:
    """Open an exchange file and optionally publish a new .2byteproj without replacing any file."""
    with Path(source).open("rb") as handle:
        project = loads_nle(handle.read(MAX_BYTES + 1))
    if destination is not None:
        from .portable_bundle import _publish
        from .studio_project import require_private_output

        target = require_private_output(Path(destination))
        if target.suffix.lower() != ".2byteproj":
            raise ValueError("回导的新文件须以 .2byteproj 结尾")
        if os.path.lexists(target):
            raise FileExistsError(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".nle-") as temp:
            saved = save_project(project, Path(temp) / target.name)
            _publish(saved, target)
    return project


def _external_delta(native, exported, returned):
    """Only transfer changes that the exchange format actually represented.

    Examples of invisible fields are a clip transform and a cue's style.
    Their defaults on an imported copy say nothing about an editor's intent.
    """
    if exported == returned:
        return native
    if isinstance(returned, dict) and isinstance(exported, dict) and isinstance(native, dict):
        result = dict(native)
        for key in exported.keys() - returned.keys():
            result.pop(key, None)
        for key, value in returned.items():
            if key not in exported:
                result[key] = value
            elif exported[key] != value:
                result[key] = _external_delta(native.get(key), exported[key], value)
        return result
    if (isinstance(native, list) and isinstance(exported, list) and isinstance(returned, list)
            and all(isinstance(r, dict) and "id" in r for rows in (native, exported, returned) for r in rows)):
        from .semantic_merge import _rows
        actual, before, after = map(_rows, (native, exported, returned))
        keep = [r for key, r in actual.items() if key not in before and key not in after]
        return [_external_delta(actual[key], before[key], row)
                if key in actual and key in before else row for key, row in after.items()] + keep
    return returned


def _external_captions(master, before, after, remote):
    from ..subtitle_rules import subtitle_translation as trans
    from ..timeline.studio_edit_sequence import map_timing_to_source, source_cue_id_of

    source = {c.id: c for c in master.cues}
    raw = {r["id"]: r for r in remote["cues"]}
    old, new = ({r["id"]: r for r in data["cues"]} for data in (before, after))
    meta = remote["generation_metadata"]
    imports = [p["generation_metadata"].get("translation_records", {}).get("records", {})
               for p in (before, after)]
    native = {key: key if key in source else source_cue_id_of(key) for key in old}
    appearances = Counter(native.values())
    for key in dict.fromkeys((*old, *new)):
        uid = native.get(key, key)
        left, right = old.get(key), new.get(key)
        old_record, new_record = (r.get(key, {}) for r in imports)
        translated = any(old_record.get(k) != new_record.get(k) for k in ("text", "target", "cleared"))
        if left == right and not translated:
            continue
        if (left and (uid not in source or appearances[uid] > 1)) or (not left and uid in source):
            raise ValueError("同一原句有多个片段或身份不明，请先在独立副本核对回剪")
        if not right:
            raw.pop(uid, None)
            meta.get("translations", {}).pop(uid, None)
            meta.get("translation_records", {}).get("records", {}).pop(uid, None)
            continue
        if not left:
            if master.render_settings.get("_cue_domain") != "timeline":
                from ..timeline.studio_edit_sequence import sequence_of
                if not sequence_of(master).is_identity():
                    raise ValueError("新增的外部字幕没有唯一原声位置，请先核对回剪")
            raw[uid] = deepcopy(right)
        else:
            for name in ("text", "speaker_id"):
                if left[name] != right[name]:
                    raw[uid][name] = right[name]
            if left["text"] != right["text"]:
                from ..caption_style.text_marks import remapped_override
                from ..subtitle_rules.punctuation_style import punctuation_epoch
                state = remote["studio_state"]
                state.setdefault("manual_caption_text", {})[uid] = right["text"]
                override = raw[uid]["appearance_override"] = remapped_override(source[uid], right["text"])
                override["manual_punctuation_epoch"] = punctuation_epoch(state)
                override["text_alignment"] = dict(text=right["text"], status="needs_alignment")
            if any(left[k] != right[k] for k in ("start_ms", "end_ms")):
                times = map_timing_to_source(master, source[uid], right["start_ms"], right["end_ms"])
                if not times or not 0 <= times[0] < times[1]:
                    raise ValueError("回剪字幕跨越剪口，无法无损还原原声计时")
                raw[uid]["start_ms"], raw[uid]["end_ms"] = times
        if translated:
            target = new_record.get("target") or old_record.get("target") or trans.DEFAULT_TARGET
            records = meta.setdefault("translation_records", trans._empty_container(target))["records"]
            value = new_record.get("text", "")
            records[uid] = trans._record(value, raw[uid]["text"], origin=trans.ORIGIN_MANUAL, target=target,
                                         cleared=True if not value else None,
                                         previous=trans._pushed_previous(records.get(uid)))
            if value:
                meta.setdefault("translations", {})[uid] = value
            else:
                meta.get("translations", {}).pop(uid, None)
    remote["cues"] = list(raw.values())
    if new.keys() - old.keys():
        remote["cues"].sort(key=lambda row: (row["start_ms"], row["end_ms"]))


class NleLayerRemoval(ValueError):
    """An entire layer may have been omitted by an export option."""


def _check_exchange_ids(before, after, allow_layer_removal):
    def identities(timeline, kind):
        return {item.meta["id"]: item.meta for lane in timeline.lanes
                if lane.kind == kind for item in lane.items}

    for kind in (*CAPTIONS, "video", "audio"):
        old, new = identities(before, kind), identities(after, kind)
        if old and not new and not allow_layer_removal:
            raise NleLayerRemoval(f"回剪缺少整个图层，请确认是否有意删除 {kind}")
        if old and new and old.keys().isdisjoint(new):
            raise ValueError("回剪对象与发件版本没有共同编号，请在独立副本中核对")
        for key in old.keys() & new.keys():
            for field in ("text_digest", "asset_id"):
                if field in old[key] and field in new[key] and old[key][field] != new[key][field]:
                    raise ValueError("回剪对象与发件版本不属于同一来源")


def merge_nle(base, ours, source, *, exported=None, fps=None, allow_layer_removal=False):
    """Return a semantic MergePlan for Premiere XML, FCPXML or OTIO.

    Pass the project as it stood at export and the current local project.
    Supply the original exchange file when export used a custom frame rate.
    Imported paths never trigger media access or replace a local binding.
    """
    from .semantic_merge import MergePlan, payload
    from .portable_bundle import read_bundle_source
    from ..exports.nle_exchange import dumps_nle

    def project(value):
        if isinstance(value, (str, os.PathLike)):
            return read_bundle_source(value)
        return SubtitleProject.from_dict(payload(value))

    def read(path):
        if isinstance(path, bytes):
            return path
        with Path(path).open("rb") as handle:
            return handle.read(MAX_BYTES + 1)

    master, local = project(base), project(ours)
    if master.project_id != local.project_id:
        raise ValueError("回剪祖先和当前工程身份不同")
    raw = read(source)
    timeline = parse_nle(raw)
    if not timeline.meta.get("version") or any(
            not item.meta.get("id") for lane in timeline.lanes for item in lane.items):
        raise ValueError("回剪缺少稳定编号，请在独立副本中导入核对")
    fmt = "otio" if raw.lstrip().startswith(b"{") else "fcpxml" if b"<fcpxml" in raw[:4096] else "xml"
    expected = dumps_nle(master, fmt, fps=fps)
    original = read(exported) if exported is not None else expected
    original_timeline = parse_nle(original)
    if exported is not None and original_timeline != parse_nle(
            dumps_nle(master, fmt, fps=fps or original_timeline.fps, name=original_timeline.name)):
        raise ValueError("外部剪辑的发件文件与所选祖先不匹配")
    if timeline.fps != original_timeline.fps:
        raise ValueError("回剪帧率与发件版本不一致，请核对剪口")
    _check_exchange_ids(original_timeline, timeline, allow_layer_removal)
    before, after = (loads_nle(data).to_dict() for data in (original, raw))
    media = {a["asset_id"]: a["canonical_source"] for a in before["media_pool"]}
    for asset in after["media_pool"]:
        if media.get(asset["asset_id"]) != asset["canonical_source"]:
            raise ValueError("回剪包含新增或替换的素材，请先在独立工程中重新链接")
    root = master.to_dict()
    remote = deepcopy(root)
    for name in ("video_tracks", "audio_tracks", "av_track_groups", "speakers"):
        remote[name] = _external_delta(root[name], before[name], after[name])
    for group, keys in (("edit_sequence", ("segments", "markers", "empty_timeline", "video_track_locked")),
                        ("studio_state", ("chapter_bar", "primary_video_track_id", "speaker_roles"))):
        for key in keys:
            left, right = before[group].get(key), after[group].get(key)
            if left != right:
                if right is None:
                    remote[group].pop(key, None)
                else:
                    remote[group][key] = _external_delta(root[group].get(key), left, right)
    _external_captions(master, before, after, remote)
    if isinstance(source, (str, os.PathLike)):
        from datetime import datetime, timezone
        remote["updated_at"] = datetime.fromtimestamp(Path(source).stat().st_mtime, timezone.utc).isoformat(
            timespec="seconds")
    else:
        remote["updated_at"] = after["updated_at"]
    return MergePlan(root, local.to_dict(), remote)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="将 OTIO、FCPXML 或 Premiere XML 回导为独立的新工程")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        project = import_nle(args.source, args.destination)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"回导失败，{exc}\n")
    print(f"{args.destination}　视频 {len(project.video_tracks)} 轨，音频 {len(project.audio_tracks)} 轨，"
          f"字幕 {len(project.cues)} 条")


if __name__ == "__main__":
    main()
