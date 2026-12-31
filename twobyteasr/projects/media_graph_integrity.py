"""Integrity envelope for autosaves, without changing the project schema."""
import hashlib
import json

from ..storage.half_characters import AS_JSON

GRAPH_FIELDS = ("media_pool", "video_tracks", "audio_tracks", "av_track_groups")


def graph_counts(payload):
    counts = {}
    for field in GRAPH_FIELDS:
        items = payload.get(field, [])
        if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
            raise ValueError(f"invalid media graph: {field}")
        counts[field] = len(items)
        if field in {"video_tracks", "audio_tracks"}:
            clips = {}
            for track in items:
                entries = track.get("clips", [])
                if not isinstance(entries, list) or any(not isinstance(x, dict) for x in entries):
                    raise ValueError(f"invalid clips: {track.get('id')}")
                clips[track["id"]] = len(entries)
            counts[field + "_clips"] = clips
    return counts


def graph_integrity(payload):
    encoded = json.dumps({key: payload.get(key, []) for key in GRAPH_FIELDS},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {"counts": graph_counts(payload), "sha256": hashlib.sha256(encoded.encode("utf-8", "whole-characters")).hexdigest()}


def sealed_integrity(root):
    """The same envelope for a checkpoint, whose own block checksums already seal the content.

    ``root`` keeps its tracks packed. Rust counted the clips while writing them;
    the counts still catch a reader that drops one while rebuilding the project.
    """
    counted = root["persistence_sha256"]["graph"]
    counts = {field: len(root.get(field, [])) for field in ("media_pool", "av_track_groups")}
    for field in ("video_tracks", "audio_tracks"):
        counts[field], counts[field + "_clips"] = len(counted[field]), dict(counted[field])
    return {"counts": counts, "sealed": True}


def validate_autosave_integrity(payload):
    expected = (payload.get("autosave") or {}).get("media_graph_integrity")
    if isinstance(expected, dict) and expected.get("sealed") is True:
        if expected.get("counts") != graph_counts(payload):
            raise ValueError("恢复快照的媒体轨道/片段校验失败；保留原工程，不自动修复此快照。")
        return expected
    if expected is not None and expected != graph_integrity(payload):
        raise ValueError("恢复快照的媒体轨道/片段校验失败；保留原工程，不自动修复此快照。")
    return expected
