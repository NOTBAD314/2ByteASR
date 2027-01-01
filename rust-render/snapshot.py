"""Studio schema 1 -> detached worker schema 1. No editor window or user-data writes."""
from __future__ import annotations

import mmap
import os
from pathlib import Path
import re
import subprocess
import sys
import warnings

import orjson

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class Unsupported(ValueError):
    """Keep this project on the Studio renderer."""


def sample_id(path: Path) -> str:
    """FNV-1a across three bounded windows, including overlaps on small assets."""
    value = 0xCBF29CE484222325
    with path.open("rb") as f:
        size = os.fstat(f.fileno()).st_size
        for offset in (0, size // 2, max(0, size - 4096)):
            f.seek(offset)
            for byte in f.read(4096):
                value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def _require(ok, reason):
    if not ok:
        raise Unsupported(reason)


def _read_without_worker(path):
    """Portable fallback. Skip a balanced object, never assume adjacent key names."""
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        journal = re.search(rb'(?<!\\)"editor_branch_journal_v1"\s*:\s*(?=\{)', raw)
        if not journal:
            return orjson.loads(memoryview(raw))
        start = journal.end()
        depth = 0
        # Skip quoted strings, including escaped quotes and braces in edit text.
        tokens = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"|[{}]')
        for token in tokens.finditer(raw, start):
            char = raw[token.start()]
            depth += (char == 123) - (char == 125)
            if depth == 0:
                marker = os.urandom(16).hex()
                data = orjson.loads(raw[:start] + orjson.dumps(marker) + raw[token.end():])
                if data.get("studio_state", {}).pop("editor_branch_journal_v1", None) != marker:
                    raise ValueError("無法確認編輯歷史的位置")
                return data
        raise ValueError("工程的編輯歷史不完整")


def load(path: Path, worker: Path | None = None) -> dict:
    path = Path(path).resolve(strict=True)
    if worker is None:
        data = _read_without_worker(path)
    else:
        result = subprocess.run(
            [str(Path(worker).resolve(strict=True)), "strip", str(path)],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise ValueError("無法讀取工程 " + result.stderr.decode("utf-8", "replace")[-1000:])
        data = orjson.loads(result.stdout)
    return _inputs(data)


def _inputs(data):
    # Select before detaching. Never serialize, validate or deepcopy a live journal.
    timeline = data.get("studio_state", {}).get("caption_timeline") or {}
    _require(not any(row.get("parentRef") for row in timeline.get("instances", {}).values()),
             "字幕綁定父級需要進階渲染")
    doc = {k: data[k] for k in (
        "schema_version", "project_id", "media", "media_pool", "video_tracks", "audio_tracks",
        "av_track_groups", "render_settings", "cues", "styles", "speakers", "style_recipes", "effects",
    ) if k in data}
    doc["studio_state"] = {k: v for k, v in data.get("studio_state", {}).items() if k not in {
        "editor_branch_journal_v1", "segmentation_review_records", "caption_timeline",
        "glossary_proofread_review", "layout", "source_monitor", "mission_plan", "initial_subtitle_layout",
        "timeline_view", "cue_statuses", "manual_caption_text", "danmaku_binding", "playhead_ms",
    }}
    doc["generation_metadata"] = {k: v for k, v in data.get("generation_metadata", {}).items()
                                  if k in {"timeline_recognition", "translations", "language", "source_language",
                                           "speaker_names", "subtitle_punctuation", "subtitle_imports"}}
    doc["edit_sequence"] = {k: v for k, v in data.get("edit_sequence", {}).items()
                            if k not in {"clip_candidates", "segment_lineage", "markers"}}
    return doc


def _guard(doc):
    _require(doc.get("schema_version") == 1, "不支援的工程版本")
    state = doc["studio_state"]
    _require(not state.get("audio_keyframes"), "暫不支援音訊關鍵幀")
    for item in state.get("clip_transitions", ()):
        _require(item.get("media") == "audio" and item.get("edge") in ("in", "out")
                 and item.get("type", "equal_power") == "equal_power", "暫不支援轉場或交叉淡化")
    # The rescue and Studio routes must agree about neutral A1 and linked V1 pitch.
    from twobyteasr.exports.smart_render import Incompatible, _guard_inputs
    try:
        doc = _guard_inputs(doc)
    except Incompatible as exc:
        raise Unsupported(f"音訊效果需要完整渲染：{exc}") from exc
    for track in doc.get("video_tracks", []):
        for clip in track.get("clips", []):
            fx = clip.get("effects", {})
            _require(not set(fx).difference({"blendMode", "chromaKey"})
                     and fx.get("blendMode", "normal") == "normal" and not fx.get("chromaKey", {}).get("enabled"),
                     "暫不支援影片特效、蒙版、關鍵幀或混合圖層")
    for track in doc.get("video_tracks", []) + doc.get("audio_tracks", []):
        for clip in track.get("clips", []):
            _require(clip.get("playback_rate", 1) == 1, "暫不支援變速")
            if clip.get("timeline_out_ms"):
                _require(clip["timeline_out_ms"] - clip.get("timeline_in_ms", 0)
                         == clip["source_out_ms"] - clip.get("source_in_ms", 0), "素材與時間軸長度不符")
    for cue in doc.get("cues", []):
        transform = cue.get("transform", {})
        _require(cue.get("effect_id", "none") in ("", "none") and not cue.get("raw_ass_override")
                 and not transform.get("keyframes")
                 and not any(x.get("keyframes") for x in transform.get("language_layers", {}).values()),
                 "暫不支援字幕動畫、關鍵幀或自訂 ASS 標籤")


def _ass(snapshot, fps, rescue_ass):
    from twobyteasr.caption_style.bilingual_layout import project_display_cues
    from twobyteasr.caption_style.style_recipe import route_recipe
    from twobyteasr.caption_style.style_resolution import recipe_for_cue, resolve_cue_visual
    from twobyteasr.rendering.ass_compiler import compile_ass

    soft_shadow = False
    displayed = project_display_cues(snapshot, snapshot.cues)
    for cue in displayed:
        _require(not resolve_cue_visual(snapshot, cue).style.font_file, "尚未支援外部字型檔")
        recipe = recipe_for_cue(snapshot.style_recipes, cue)
        if not recipe:
            continue
        route = route_recipe(recipe)
        motion = recipe.get("motion", {})
        _require(motion.get("mode", "none") == "none" and motion.get("preset", "none") == "none"
                 and all((motion.get(k) or {}).get("type", "none") == "none" for k in ("entry", "exit"))
                 and recipe.get("wordHighlight", {}).get("mode", "none") == "none", "暫不支援字幕動畫")
        if route.engine != "native":
            if route.reasons == ("capability shadow requires full: soft glyph shadow",):
                _require(rescue_ass, "柔化字影需要進階渲染。--rescue-ass 可明確選擇舊版救援 ASS，字影會不同")
                soft_shadow = True
            else:
                raise Unsupported("字幕需要進階渲染 " + ", ".join(route.reasons))
    if soft_shadow:
        warnings.warn("已選擇救援 ASS，無法完整呈現柔化字影", stacklevel=2)
    return compile_ass(snapshot, frame_rate=fps, display_cues=displayed) if snapshot.cues else ""


def _cut(clip, asset):
    start, end = clip["timeline_in_ms"], clip["timeline_out_ms"]
    source = clip["source_in_ms"]
    _require(clip["playback_rate"] == 1 and source >= 0 and end > start >= 0
             and clip["source_out_ms"] - source == end - start, "片段時間或變速不受支援")
    return dict(asset=asset, start=start, end=end, source=source)


def _audio(layers, index):
    # Studio splits every active lane at *all* other lanes' boundaries.
    # Rejoin only consecutive pieces of the same source clip before applying fades.
    tracks = {}
    for row in layers:
        _require(not row["stream_index"] and not row["stream_start_ms"], "暫不支援多串流或音訊起始偏移")
        track = tracks.setdefault(row["audio_track_id"], [])
        if track:
            prev = track[-1]
            _require(prev["timeline_out_ms"] <= row["timeline_in_ms"], "單一音軌有重疊片段")
            if (prev["timeline_out_ms"] == row["timeline_in_ms"] and prev["source_out_ms"] == row["source_in_ms"]
                    and all(prev[k] == row[k] for k in ("asset_id", "audio_clip_id", "gain_db", "project_gain_db",
                                                        "playback_rate", "audio_envelopes"))):
                prev.update(timeline_out_ms=row["timeline_out_ms"], source_out_ms=row["source_out_ms"])
                continue
        track.append(dict(row))
    result = []
    for track in tracks.values():
        cuts = []
        for row in track:
            cut = _cut(row, index(row["asset_id"]))
            cut.update(gain_db=row["gain_db"] + row["project_gain_db"], fade_in=0, fade_out=0)
            for env in row["audio_envelopes"]:
                role = env["role"]
                _require(role in ("in", "out") and env["curve"] == "equal_power", "不支援的音量曲線")
                key = "fade_" + role
                a, b = env["start_ms"], env["end_ms"]
                _require(not cut[key] and cut["start"] <= a < b <= cut["end"]
                         and (a == cut["start"] if role == "in" else b == cut["end"]), "無法保留音訊淡入淡出")
                cut[key] = b - a
            _require(cut["fade_in"] + cut["fade_out"] <= cut["end"] - cut["start"], "淡入淡出重疊")
            cuts.append(cut)
        result.append(cuts)
    return result


def _plan(graph):
    width, height, fps = graph["width"], graph["height"], graph["fps"]
    _require(all(16 <= n <= 8192 and n % 2 == 0 for n in (width, height)), "需要有效的偶數寬高")
    _require(1 <= fps <= 120 and int(fps) == fps, "需要已知的整數幀率")
    _require(not graph.get("canvas_background") and not graph.get("chapter_bar"), "畫布背景或章節條需要合成")
    pool = {r["asset_id"]: r for r in graph["media_pool"]}
    assets, indices = [], {}

    def index(key):
        if key not in indices:
            asset = pool[key]
            path = Path(asset["canonical_source"])
            _require(not asset["offline"] and path.is_absolute() and path.is_file(), f"素材離線 {path}")
            stat = path.stat()
            indices[key] = len(assets)
            assets.append(dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns, sample=sample_id(path)))
        return indices[key]

    video = []
    tracks = [t for t in graph["video_tracks"] if t["enabled"] and any(c["enabled"] for c in t["clips"])]
    _require(len(tracks) == 1, "需要單一連續畫面軌")
    cursor = 0
    for clip in sorted(tracks[0]["clips"], key=lambda c: c["timeline_in_ms"]):
        if not clip["enabled"]:
            continue
        meta = pool[clip["asset_id"]]["video_metadata"]
        _require((meta.get("width"), meta.get("height"), meta.get("fps")) == (width, height, fps)
                 and not meta.get("rotation") and not meta.get("vfr"), "需要同尺寸、同幀率且未旋轉的 CFR 影片")
        cut = _cut(clip, index(clip["asset_id"]))
        _require(cut["start"] == cursor, f"畫面有空隙或重疊 {cursor} ms")
        _require((cut["end"] * fps + 999) // 1000 > (cursor * fps + 999) // 1000,
                 f"片段不含任何輸出幀 {cursor} ms")
        cursor = cut["end"]
        t = clip["transform"]
        _require(t["rotation"] == 0 and t["opacity"] == 1 and t["anchor_x"] == t["anchor_y"] == .5,
                 "不支援旋轉、透明度或偏移錨點")
        for axis in ("x", "y"):
            scale, position = t["scale_" + axis], t["position_" + axis]
            _require(1 <= scale <= 8 and 1 - scale / 2 <= position <= scale / 2, "不支援縮小或露出畫布")
            cut["s" + axis], cut[axis] = scale, position
        video.append(cut)
    _require(0 <= graph["duration_ms"] - cursor <= 100, "影片與時間軸尾端相差過大")
    audio = _audio(graph["audio_mix"], index)
    return dict(version=1, width=width, height=height, fps=int(fps), duration_ms=graph["duration_ms"],
                assets=assets, video=video, audio=audio, encoder="h264_nvenc", bitrate_k=10000, maxrate_k=12000)


def build(data: dict, *, rescue_ass=False) -> dict:
    doc = _inputs(data)
    _guard(doc)
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms

    app = QApplication.instance() or QApplication(["twobyte-render", "-platform", "offscreen"])
    project = SubtitleProject.from_dict(orjson.loads(orjson.dumps(doc)), owned=True)
    snapshot = export_project_snapshot(project, start_ms=0, end_ms=timeline_duration_ms(project),
                                       width=project.media.width, height=project.media.height)
    plan = _plan(capture_video_graph(snapshot))
    plan["ass"] = _ass(snapshot, plan["fps"], rescue_ass)
    return plan
