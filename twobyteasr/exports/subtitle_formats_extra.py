"""WebVTT, Bilibili BCC, FCPXML and 剪映 draft subtitle exports (2026-12-09).

Each format has a writer and a parser; ``export_subtitle_artifacts`` writes
through the same staging, read-back and publication path as SRT/ASS/TXT/JSON
and ``verify_rows`` compares what was parsed back with what was meant.

* WebVTT: ``HH:MM:SS.mmm``; ``& < >`` escaped; an empty line inside a caption
  (which would end the cue) is written as ``&nbsp;``.
* BCC (Bilibili CC JSON): seconds with three decimals, ``location`` 2
  (bottom), lines joined by ``\\n``.
* FCPXML 1.9: one Basic Title per caption on a gap, one lane per speaker;
  the start and the end each go to the nearest whole frame of the project's
  frame rate, so captions that touch still touch, and read-back allows for
  that rounding.
* 剪映: a draft folder ``<name>_剪映草稿`` with ``draft_content.json`` (text
  tracks per speaker, or one 原文 and one 译文 track) and
  ``draft_meta_info.json``; captions that overlap inside one track move to an
  extra track of the same name, because a 剪映 track cannot overlap itself.
  The schema follows the unencrypted drafts of 剪映专业版 5.x.
"""
from __future__ import annotations

import html
import json
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable, Sequence

EXTRA_FORMATS = ("vtt", "bcc", "fcpxml", "jianying")
JIANYING_MODES = ("speaker", "bilingual")
JIANYING_FOLDER_SUFFIX = "_剪映草稿"
_FPS = {23.976: (1001, 24000), 24.0: (100, 2400), 25.0: (100, 2500), 29.97: (1001, 30000), 30.0: (100, 3000),
        50.0: (100, 5000), 59.94: (1001, 60000), 60.0: (100, 6000)}
BASIC_TITLE = ".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti"


@dataclass(frozen=True)
class Row:
    start_ms: int
    end_ms: int
    text: str
    track: str = ""


def artifact_name(stem: str, format_name: str) -> str:
    if format_name == "jianying":
        return f"{stem}{JIANYING_FOLDER_SUFFIX}/draft_content.json"
    return f"{stem}.{format_name}"


def display_name(artifact) -> str:
    """How an export receipt names a written file: the 剪映 draft with its folder."""
    path = artifact.path
    return f"{path.parent.name}/{path.name}" if getattr(artifact, "format", "") == "jianying" else path.name


def _lines(text: str) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n")


# ---------------------------------------------------------------------------
# WebVTT


def _vtt_time(ms: int) -> str:
    ms = max(0, int(ms))
    return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def vtt_text(text: str) -> str:
    """The caption text as it reads back from our VTT (empty lines become NBSP)."""
    return "\n".join(line if line.strip() else " " for line in _lines(text).split("\n"))


def compile_vtt(cues: Iterable) -> str:
    blocks = ["WEBVTT", ""]
    for index, cue in enumerate(cues, 1):
        body = "\n".join(html.escape(line, quote=False) if line != " " else "&nbsp;"
                         for line in vtt_text(cue.text).split("\n"))
        blocks += [str(index), f"{_vtt_time(cue.start_ms)} --> {_vtt_time(cue.end_ms)}", body, ""]
    return "\n".join(blocks)


_VTT_TIME = r"(?:(\d{2,}):)?([0-5]\d):([0-5]\d)\.(\d{3})"
_VTT_CUE = re.compile(rf"^{_VTT_TIME}[ \t]+-->[ \t]+{_VTT_TIME}[^\n]*$", re.M)


def _vtt_ms(h, m, s, ms) -> int:
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def parse_vtt(content: str) -> list[Row]:
    content = _lines(content).rstrip("\n")
    if not content.lstrip("﻿").startswith("WEBVTT"):
        raise ValueError("缺少 WEBVTT 文件头")
    rows = []
    for block in re.split(r"\n{2,}", content):
        lines = block.split("\n")
        for index, line in enumerate(lines):
            match = _VTT_CUE.match(line)
            if match:
                g = match.groups()
                text = "\n".join(html.unescape(part.replace("&nbsp;", " ")) for part in lines[index + 1:])
                rows.append(Row(_vtt_ms(*g[:4]), _vtt_ms(*g[4:]), text))
                break
    return rows


# ---------------------------------------------------------------------------
# Bilibili BCC


def compile_bcc(cues: Iterable, *, language: str = "") -> str:
    body = [{"from": round(cue.start_ms / 1000, 3), "to": round(cue.end_ms / 1000, 3), "sid": index,
             "location": 2, "content": _lines(cue.text)} for index, cue in enumerate(cues, 1)]
    payload = {"font_size": 0.4, "font_color": "#FFFFFF", "background_alpha": 0.5, "background_color": "#9C27B0",
               "Stroke": "none", "type": "subtitle", "lang": language or "zh", "version": "v1.6.0.4", "body": body}
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def parse_bcc(content: str) -> list[Row]:
    payload = json.loads(content)
    body = payload.get("body") if isinstance(payload, dict) else None
    if not isinstance(body, list):
        raise ValueError("BCC 缺少 body 列表")
    return [Row(int(round(float(item["from"]) * 1000)), int(round(float(item["to"]) * 1000)), str(item["content"]))
            for item in body]


# ---------------------------------------------------------------------------
# FCPXML


def frame_rate(fps: float | None) -> tuple[float, int, int]:
    """(nominal fps, frame duration numerator, denominator) for the nearest supported rate."""
    value = float(fps or 30.0)
    nominal = min(_FPS, key=lambda key: abs(key - value))
    num, den = _FPS[nominal]
    return nominal, num, den


def _frame(ms: int, num: int, den: int) -> int:
    """The whole frame nearest to a time."""
    return round(Fraction(int(ms), 1000) * den / num)


def _frame_span(cue, num: int, den: int) -> tuple[int, int]:
    """(first frame, frame after the last): both ends rounded by themselves, never shorter than one frame."""
    start = _frame(cue.start_ms, num, den)
    return start, max(start + 1, _frame(cue.end_ms, num, den))


def _rational(frames: int, num: int, den: int) -> str:
    return f"{frames * num}/{den}s" if frames else "0s"


def _parse_rational(value: str) -> Fraction:
    value = str(value or "0s").rstrip("s")
    if "/" in value:
        a, b = value.split("/", 1)
        return Fraction(int(a), int(b))
    return Fraction(value)


def compile_fcpxml(cues: Sequence, *, name: str, fps: float | None = None, width: int = 0, height: int = 0,
                   lanes: dict | None = None) -> str:
    nominal, num, den = frame_rate(fps)
    width, height = int(width or 1920), int(height or 1080)
    cues = list(cues)
    spans = [_frame_span(cue, num, den) for cue in cues]
    total = max([end for _, end in spans] or [_frame(1000, num, den)])
    lanes = lanes or {}
    root = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(root, "resources")
    ET.SubElement(resources, "format", id="r1", name=f"2ByteASR {height}p{nominal:g}",
                  frameDuration=f"{num}/{den}s", width=str(width), height=str(height))
    ET.SubElement(resources, "effect", id="r2", name="Basic Title", uid=BASIC_TITLE)
    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="2ByteASR")
    project = ET.SubElement(event, "project", name=name)
    sequence = ET.SubElement(project, "sequence", format="r1", duration=_rational(total, num, den),
                             tcStart="0s", tcFormat="DF" if nominal in (29.97, 59.94) else "NDF")
    spine = ET.SubElement(sequence, "spine")
    gap = ET.SubElement(spine, "gap", name="Gap", offset="0s", start="0s", duration=_rational(total, num, den))
    y = -int(height * 0.42)
    for index, (cue, (start, end)) in enumerate(zip(cues, spans), 1):
        text = _lines(cue.text)
        title = ET.SubElement(gap, "title", ref="r2", lane=str(lanes.get(cue.speaker_id, 1)),
                              offset=_rational(start, num, den), duration=_rational(end - start, num, den),
                              name=text.replace("\n", " ")[:40] or "字幕")
        ET.SubElement(title, "param", name="Position", key="9999/999166631/999166633/1/100/101",
                      value=f"0 {y}")
        holder = ET.SubElement(title, "text")
        ET.SubElement(holder, "text-style", ref=f"ts{index}").text = text
        definition = ET.SubElement(title, "text-style-def", id=f"ts{index}")
        ET.SubElement(definition, "text-style", font="PingFang SC", fontSize=str(max(36, height // 20)),
                      fontColor="1 1 1 1", alignment="center", strokeColor="0 0 0 1", strokeWidth="2")
    ET.indent(root, space="  ")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'
            + ET.tostring(root, encoding="unicode") + "\n")


def parse_fcpxml(content: str) -> tuple[list[Row], float]:
    """Rows and the frame duration in ms (for the read-back tolerance)."""
    root = ET.fromstring(content.split("<!DOCTYPE fcpxml>", 1)[-1].strip() if "<!DOCTYPE" in content else content)
    fmt = root.find("./resources/format")
    frame = _parse_rational(fmt.get("frameDuration")) if fmt is not None else Fraction(1, 30)
    rows = []
    for title in root.iter("title"):
        start = _parse_rational(title.get("offset"))
        duration = _parse_rational(title.get("duration"))
        text = "".join(node.text or "" for node in title.iter("text-style") if node.get("ref"))
        rows.append(Row(int(round(start * 1000)), int(round((start + duration) * 1000)), text,
                        title.get("lane", "1")))
    return rows, float(frame * 1000)


# ---------------------------------------------------------------------------
# 剪映 draft


def _id() -> str:
    return str(uuid.uuid4()).upper()


def allot_tracks(rows: Sequence[Row]) -> list[tuple[str, list[Row]]]:
    """Group rows by track name; overlapping rows of one name go to an extra track ``name 2`` …"""
    order: list[str] = []
    grouped: dict[str, list[Row]] = {}
    for row in rows:
        if row.track not in grouped:
            order.append(row.track)
            grouped[row.track] = []
        grouped[row.track].append(row)
    tracks: list[tuple[str, list[Row]]] = []
    reserved = set(order)
    for name in order:
        lanes: list[list[Row]] = []
        for row in sorted(grouped[name], key=lambda item: (item.start_ms, item.end_ms)):
            lane = next((lane for lane in lanes if lane[-1].end_ms <= row.start_ms), None)
            if lane is None:
                lane = []
                lanes.append(lane)
            lane.append(row)
        tracks.append((name, lanes[0]))
        suffix = 2
        for lane in lanes[1:]:
            while f"{name} {suffix}" in reserved:
                suffix += 1
            extra_name = f"{name} {suffix}"
            reserved.add(extra_name)
            tracks.append((extra_name, lane))
    return tracks


def _text_material(text: str, *, size: float = 8.0) -> dict:
    content = {"styles": [{"fill": {"alpha": 1.0, "content": {"render_type": "solid",
                                                              "solid": {"alpha": 1.0, "color": [1.0, 1.0, 1.0]}}},
                           "range": [0, len(text)], "size": size, "bold": False, "italic": False, "underline": False,
                           "strokes": [{"content": {"solid": {"alpha": 1.0, "color": [0.0, 0.0, 0.0]}}, "width": 0.08}]}],
               "text": text}
    return {"id": _id(), "content": json.dumps(content, ensure_ascii=False), "type": "subtitle",
            "typesetting": 0, "alignment": 1, "letter_spacing": 0.0, "line_spacing": 0.02, "line_feed": 1,
            "line_max_width": 0.82, "force_apply_line_max_width": False, "check_flag": 7, "global_alpha": 1.0,
            "font_size": size, "text_alignment": 1, "words": {"end_time": [], "start_time": [], "text": []},
            "fonts": [], "font_path": "", "font_id": "", "font_resource_id": "", "text_color": "#FFFFFF",
            "text_size": 30, "border_color": "#000000", "border_width": 0.08, "recognize_type": 0,
            "is_rich_text": False, "language": "", "name": ""}


def _segment(material_id: str, row: Row, render_index: int, y: float) -> dict:
    return {"id": _id(), "material_id": material_id,
            "target_timerange": {"start": int(row.start_ms) * 1000, "duration": max(1, row.end_ms - row.start_ms) * 1000},
            "source_timerange": None, "speed": 1.0, "volume": 1.0, "visible": True, "reverse": False,
            "clip": {"alpha": 1.0, "flip": {"horizontal": False, "vertical": False}, "rotation": 0.0,
                     "scale": {"x": 1.0, "y": 1.0}, "transform": {"x": 0.0, "y": y}},
            "uniform_scale": {"on": True, "value": 1.0}, "extra_material_refs": [], "common_keyframes": [],
            "keyframe_refs": [], "render_index": render_index, "track_render_index": 0, "track_attribute": 0,
            "enable_adjust": True, "enable_color_correct_adjust": False, "enable_color_curves": True,
            "enable_color_match_adjust": False, "enable_color_wheels": True, "enable_lut": True,
            "enable_smart_color_adjust": False, "last_nonzero_volume": 1.0, "is_tone_modify": False,
            "is_placeholder": False, "template_id": "", "template_scene": "default", "group_id": "",
            "cartoon": False, "intensifies_audio": False, "responsive_layout": {"enable": False,
                "horizontal_pos_layout": 0, "size_layout": 0, "target_follow": "", "vertical_pos_layout": 0}}


_MATERIAL_LISTS = (
    "ai_translates", "audio_balances", "audio_effects", "audio_fades", "audio_track_indexes", "audios", "beats",
    "canvases", "chromas", "color_curves", "digital_humans", "drafts", "effects", "flowers", "green_screens",
    "handwrites", "hsl", "images", "log_color_wheels", "loudnesses", "manual_deformations", "masks",
    "material_animations", "material_colors", "multi_language_refs", "placeholders", "plugin_effects",
    "primary_color_wheels", "realtime_denoises", "shapes", "smart_crops", "smart_relights",
    "sound_channel_mappings", "speeds", "stickers", "tail_leaders", "text_templates", "texts", "time_marks",
    "transitions", "video_effects", "video_trackings", "videos", "vocal_beautifys", "vocal_separations")


def compile_jianying(rows: Sequence[Row], *, name: str, fps: float | None = None, width: int = 0,
                     height: int = 0, folder: str = "") -> tuple[str, str]:
    """(draft_content.json, draft_meta_info.json) text."""
    width, height = int(width or 1920), int(height or 1080)
    platform = {"app_id": 3704, "app_source": "lv", "app_version": "5.9.0", "device_id": "", "hard_disk_id": "",
                "mac_address": "", "os": "windows", "os_version": ""}
    materials = {key: [] for key in _MATERIAL_LISTS}
    tracks = []
    allotted = allot_tracks(rows)
    for index, (track_name, lane) in enumerate(allotted):
        y = -0.8 + 0.16 * (len(allotted) - 1 - index) if len(allotted) > 1 else -0.8
        segments = []
        for row in lane:
            material = _text_material(row.text)
            materials["texts"].append(material)
            segments.append(_segment(material["id"], row, 14000 + index, round(max(-0.95, min(0.95, y)), 3)))
        tracks.append({"attribute": 0, "flag": 0, "id": _id(), "is_default_name": False, "name": track_name,
                       "segments": segments, "type": "text"})
    duration = max([row.end_ms for row in rows] or [0]) * 1000
    now = int(time.time() * 1_000_000)
    draft_id = _id()
    content = {
        "canvas_config": {"height": height, "ratio": "original", "width": width}, "color_space": 0,
        "config": {"adjust_max_index": 1, "attachment_info": [], "combination_max_index": 1, "export_range": None,
                   "extract_audio_last_index": 1, "lyrics_recognition_id": "", "lyrics_sync": True,
                   "lyrics_taskinfo": [], "maintrack_adsorb": True, "material_save_mode": 0,
                   "multi_language_current": "none", "multi_language_list": [], "multi_language_main": "none",
                   "multi_language_mode": "none", "original_sound_last_index": 1, "record_audio_last_index": 1,
                   "sticker_max_index": 1, "subtitle_keywords_config": None, "subtitle_recognition_id": "",
                   "subtitle_sync": True, "subtitle_taskinfo": [], "system_font_list": [], "video_mute": False,
                   "zoom_info_params": None},
        "cover": None, "create_time": 0, "duration": duration, "extra_info": None, "fps": float(frame_rate(fps)[0]),
        "free_render_index_mode_on": False, "group_container": None, "id": draft_id, "keyframe_graph_list": [],
        "keyframes": {key: [] for key in ("adjusts", "audios", "effects", "filters", "handwrites", "stickers",
                                          "texts", "videos")},
        "last_modified_platform": platform, "materials": materials, "mutable_config": None, "name": name,
        "new_version": "110.0.0", "platform": platform, "relationships": [], "render_index_track_mode_on": False,
        "retouch_cover": None, "source": "default", "static_cover_image_path": "", "time_marks": None,
        "tracks": tracks, "update_time": 0, "version": 360000}
    meta = {"draft_cloud_last_action_download": False, "draft_cloud_purchase_info": "",
            "draft_cloud_template_id": "", "draft_cloud_tutorial_info": "", "draft_cloud_videocut_purchase_info": "",
            "draft_cover": "", "draft_deeplink_url": "", "draft_enterprise_info": {
                "draft_enterprise_extra": "", "draft_enterprise_id": "", "draft_enterprise_name": "",
                "enterprise_material": []},
            "draft_fold_path": folder, "draft_id": draft_id, "draft_is_ai_packaging_used": False,
            "draft_is_ai_shorts": False, "draft_is_ai_translate": False, "draft_is_article_video_draft": False,
            "draft_is_from_deeplink": "false", "draft_is_invisible": False,
            "draft_materials": [{"type": kind, "value": []} for kind in (0, 1, 2, 3, 6, 7, 8)],
            "draft_materials_copied_info": [], "draft_name": name, "draft_new_version": "",
            "draft_removable_storage_device": "", "draft_root_path": "", "draft_segment_extra_info": [],
            "draft_timeline_materials_size_": 0, "draft_type": "", "tm_draft_cloud_completed": "",
            "tm_draft_cloud_modified": 0, "tm_draft_create": now, "tm_draft_modified": now, "tm_draft_removed": 0,
            "tm_duration": duration}
    return (json.dumps(content, ensure_ascii=False, indent=1) + "\n",
            json.dumps(meta, ensure_ascii=False, indent=1) + "\n")


def valid_draft_pair(content, meta, folder):
    """Both documents must describe the same draft at its final location."""
    try:
        draft, info = json.loads(content), json.loads(meta)
        return bool(draft["id"] and draft["id"] == info["draft_id"]
                    and draft["duration"] == info["tm_duration"]
                    and info["draft_name"] == folder.name and info["draft_fold_path"] == str(folder))
    except (TypeError, KeyError, ValueError) as exc:
        raise OSError(f"剪映草稿内容和伴档不一致：{folder.name}") from exc


def _check_movable(path):
    # Renaming a folder can succeed even though an editor still holds its companion.
    if os.name != "nt" or not path.exists():
        return
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    # DELETE, FILE_SHARE_READ | WRITE | DELETE, OPEN_EXISTING. No changes to the file.
    handle = kernel.CreateFileW(str(path), 0x10000, 7, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.CloseHandle(ctypes.c_void_p(handle))


def publish_draft(staged, folder):
    """Install the entire verified folder. Keep old drafts, including any assets added by the editor."""
    kept = None
    if folder.exists():
        if not folder.is_dir() or folder.is_symlink():
            raise FileExistsError(str(folder))
        for name in ("draft_content.json", "draft_meta_info.json"):
            _check_movable(folder / name)
        kept = folder.with_name(f"{folder.name} (原来的 {uuid.uuid4().hex[:10]})")
        os.rename(folder, kept)
    try:
        os.rename(staged, folder)
    except OSError:
        if kept is not None:
            try:
                os.rename(kept, folder)
            except OSError as error:
                raise OSError(f"原剪映草稿完整保留在 {kept}") from error
        raise
    return kept


def parse_jianying(content: str) -> list[Row]:
    payload = json.loads(content)
    texts = {item["id"]: json.loads(item["content"]).get("text", "") for item in payload["materials"]["texts"]}
    rows = []
    for track in payload.get("tracks", []):
        if track.get("type") != "text":
            continue
        for segment in track.get("segments", []):
            span = segment["target_timerange"]
            start = int(span["start"]) // 1000
            rows.append(Row(start, start + int(span["duration"]) // 1000, texts[segment["material_id"]],
                            track.get("name", "")))
    return rows


# ---------------------------------------------------------------------------
# Rows to write and read-back


def speaker_track_names(project) -> dict:
    names = {speaker.id: speaker.name for speaker in getattr(project, "speakers", ())}
    if len(set(names.values())) != len(names):
        from ..projects.speaker_names import transcript_speaker_names
        return transcript_speaker_names(project)
    return names


def speaker_rows(project, cues: Sequence) -> list[Row]:
    """剪映 tracks by speaker: one track per speaker name, captions as shown."""
    names = speaker_track_names(project)
    return [Row(cue.start_ms, cue.end_ms, _lines(cue.text), names.get(cue.speaker_id, cue.speaker_id) or "字幕")
            for cue in cues]


def bilingual_rows(original: Sequence, translated: Sequence) -> list[Row]:
    """剪映 bilingual tracks: 原文 and 译文, each as its own text track."""
    return ([Row(c.start_ms, c.end_ms, _lines(c.text), "原文") for c in original]
            + [Row(c.start_ms, c.end_ms, _lines(c.text), "译文") for c in translated])


def verify_rows(format_name: str, content: str, expected: Sequence[Row]) -> tuple[int, list[dict], bool]:
    """(rows read back, mismatches, structure ok) for one written file."""
    shortest = 0.0                                              # ms the format makes a caption last at least
    try:
        if format_name == "vtt":
            actual = parse_vtt(content)
            tolerance = 0.0
            expected = [Row(r.start_ms, r.end_ms, vtt_text(r.text), r.track) for r in expected]
        elif format_name == "bcc":
            actual, tolerance = parse_bcc(content), 0.0
        elif format_name == "fcpxml":
            actual, shortest = parse_fcpxml(content)            # one frame
            tolerance = shortest / 2 + 1
        elif format_name == "jianying":
            actual, tolerance = parse_jianying(content), 0.0
        else:
            raise ValueError(format_name)
    except (ValueError, KeyError, TypeError, ET.ParseError) as exc:
        return 0, [{"subtitle_number": 1, "field": "structure", "reason": f"文件无法解析：{exc}"}], False
    mismatches: list[dict] = []
    if format_name == "jianying":
        key = lambda r: (r.start_ms, r.end_ms, r.text)          # noqa: E731 - track order is the draft's
        actual_sorted, expected_sorted = sorted(actual, key=key), sorted(expected, key=key)
    else:
        actual_sorted, expected_sorted = list(actual), list(expected)
    for index, (got, want) in enumerate(zip(actual_sorted, expected_sorted), 1):
        end_ms = max(want.end_ms, got.start_ms + shortest)
        if abs(got.start_ms - want.start_ms) > tolerance or abs(got.end_ms - end_ms) > tolerance:
            mismatches.append({"subtitle_number": index, "field": "timestamps", "reason": "时间戳核对不一致",
                               "actual": [got.start_ms, got.end_ms], "expected": [want.start_ms, want.end_ms]})
        if got.text != want.text:
            mismatches.append({"subtitle_number": index, "field": "text", "reason": "文字核对不一致",
                               "actual": got.text, "expected": want.text})
    if len(actual) != len(expected):
        mismatches.append({"subtitle_number": min(len(actual), len(expected)) + 1, "field": "count",
                           "reason": f"字幕条数核对不一致（预期 {len(expected)}，实际 {len(actual)}）"})
    return len(actual), mismatches, True
