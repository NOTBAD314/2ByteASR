"""Moving redaction boxes (2026-11-30): model, interpolation, format, renderers."""
import copy
import json
import os
import subprocess
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from twobyteasr.media import redaction as R
from twobyteasr.projects.studio_project import (
    StudioMedia, SubtitleProject, VideoClip, normalize_clip_effects,
)

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ROOT / "tools" / "ffmpeg" / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")


def _box(**extra):
    frames = [dict(t=1000, x=.1, y=.2, w=.2, h=.1), dict(t=3000, x=.5, y=.4, w=.3, h=.2)]
    return dict(dict(kind="pixelate", strength=40, keyframes=frames), **extra)


def test_normalize_clamps_and_drops_unusable_boxes():
    boxes = R.normalize_redactions([
        _box(kind="laser", strength=900, color="red", start_ms=-5, end_ms=10),
        {"keyframes": [{"t": -1, "x": 0, "y": 0, "w": .1, "h": .1}]},
        "nonsense",
        {"keyframes": [{"t": 0, "x": 9, "y": -9, "w": 7, "h": 0}], "id": "same"},
        {"keyframes": [{"t": 0, "x": .1, "y": .1, "w": .1, "h": .1}], "id": "same"},
    ])
    assert len(boxes) == 3
    first = boxes[0]
    assert first["kind"] == "pixelate" and first["strength"] == 100 and first["color"] == "#000000"
    assert first["start_ms"] == 0 and first["end_ms"] == 3000  # covers its keyframes
    clamped = boxes[1]["keyframes"][0]
    assert clamped["w"] == 1.0 and clamped["h"] == 0.002 and clamped["x"] == 1.0 and clamped["y"] == -0.002
    assert boxes[1]["id"] != boxes[2]["id"]


def test_rect_at_interpolates_and_bounds():
    box = R.normalize_redaction(_box(start_ms=500, end_ms=4000))
    assert R.rect_at(box, 499) is None and R.rect_at(box, 4000) is None
    assert R.rect_at(box, 600) == (.1, .2, .2, .1)        # before the first keyframe: hold
    x, y, w, h = R.rect_at(box, 2000)                      # halfway
    assert (round(x, 6), round(y, 6), round(w, 6), round(h, 6)) == (.3, .3, .25, .15)
    assert R.rect_at(box, 3500) == (.5, .4, .3, .2)       # after the last: hold


def test_set_keyframe_inserts_replaces_and_extends():
    box = R.normalize_redaction(_box())
    moved = R.set_keyframe(box, 2000, (.9, .9, .05, .05))
    assert [f["t"] for f in moved["keyframes"]] == [1000, 2000, 3000]
    assert R.rect_at(moved, 2000) == (.9, .9, .05, .05)
    replaced = R.set_keyframe(moved, 2000, (.1, .1, .1, .1))
    assert len(replaced["keyframes"]) == 3 and replaced["keyframes"][1]["x"] == .1
    later = R.set_keyframe(box, 5000, (.2, .2, .2, .2))
    assert later["end_ms"] == 5001
    assert box["keyframes"][0]["t"] == 1000 and len(box["keyframes"]) == 2  # input untouched


def test_simplify_keeps_corners_only():
    line = [dict(t=t, x=t / 10000, y=.5, w=.1, h=.1) for t in range(0, 2001, 100)]
    corner = line + [dict(t=2000 + t, x=.2, y=.5 - t / 10000, w=.1, h=.1) for t in range(100, 2001, 100)]
    kept = R.simplify_keyframes(corner, 0.0005)
    assert [f["t"] for f in kept] == [0, 2000, 4000]


def test_clip_effects_round_trip_through_project(tmp_path):
    project = SubtitleProject(media=StudioMedia(str(tmp_path / "game.mp4"), duration_ms=10_000, width=1280, height=720))
    project.validate()
    clip = project.video_tracks[0].clips[0]
    clip.effects = normalize_clip_effects({"blendMode": "normal", "redactions": [_box(id="face")]})
    payload = json.loads(json.dumps(project.to_dict()))
    stored = payload["video_tracks"][0]["clips"][0]["effects"]["redactions"]
    assert stored[0]["id"] == "face" and len(stored[0]["keyframes"]) == 2
    reopened = SubtitleProject.from_dict(payload)
    again = reopened.video_tracks[0].clips[0].effects["redactions"]
    assert again == stored


def test_projects_without_boxes_write_no_key(tmp_path):
    project = SubtitleProject(media=StudioMedia(str(tmp_path / "plain.mp4"), duration_ms=5_000))
    project.validate()
    effects = project.to_dict()["video_tracks"][0]["clips"][0]["effects"]
    assert "redactions" not in effects
    emptied = normalize_clip_effects({"redactions": []})
    assert "redactions" not in emptied


def _older_build_normalize(value):
    """normalize_clip_effects as shipped before 2026-11-30 (verbatim logic)."""
    effects = dict(value) if isinstance(value, dict) else {}
    blend = str(effects.get("blendMode") or "normal")
    if blend not in {"normal", "screen", "multiply", "overlay", "softLight", "addition"}:
        blend = "normal"
    effects["blendMode"] = blend
    raw_key = effects.get("chromaKey")
    key = dict(raw_key) if isinstance(raw_key, dict) else {}
    effects["chromaKey"] = {"enabled": bool(key.get("enabled")), "color": str(key.get("color") or "#00FF00"),
                            "similarity": 0.32, "smoothness": 0.10, "spillSuppression": True}
    return effects


def test_older_builds_keep_the_key_without_errors(tmp_path):
    project = SubtitleProject(media=StudioMedia(str(tmp_path / "game.mp4"), duration_ms=10_000))
    project.validate()
    project.video_tracks[0].clips[0].effects = normalize_clip_effects({"redactions": [_box()]})
    clip_payload = json.loads(json.dumps(project.to_dict()))["video_tracks"][0]["clips"][0]
    old = _older_build_normalize(clip_payload["effects"])
    assert old["redactions"] == clip_payload["effects"]["redactions"]  # carried, not drawn
    # The older build's direct-export gate sends unknown effects to the raster
    # route, which ignores them: no failure, just no box.
    assert set(old) - {"blendMode", "chromaKey"} == {"redactions"}


def test_effects_panel_commit_keeps_boxes():
    from twobyteasr.timeline.studio_media_pool import merged_clip_effects
    current = normalize_clip_effects({"redactions": [_box(id="keep")]})
    merged = merged_clip_effects(current, {"blendMode": "screen", "chromaKey": {"enabled": False}})
    assert merged["blendMode"] == "screen" and merged["redactions"][0]["id"] == "keep"


def test_export_gates():
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.export_media import identity_video_graph
    clip = dict(id="c", asset_id="a", source_in_ms=0, source_out_ms=1000, timeline_in_ms=0, timeline_out_ms=1000,
                playback_rate=1, enabled=True, transform={}, effects=normalize_clip_effects({"redactions": [_box()]}))
    graph = dict(media_pool=[dict(asset_id="a", canonical_source="x.mp4", video_metadata={"has_video": True})],
                 video_tracks=[dict(id="V1", clips=[clip])], audio_mix=None, clip_transitions=[])
    assert direct_video_layout(dict(graph, audio_mix=[])) is not None
    assert identity_video_graph(graph, "x.mp4") is False
    plain = copy.deepcopy(graph)
    plain["video_tracks"][0]["clips"][0]["effects"] = normalize_clip_effects({})
    assert identity_video_graph(plain, "x.mp4") is True


def test_filter_text_shape():
    boxes = R.normalize_redactions([_box(), _box(kind="solid", color="#112233"), _box(kind="blur")])
    graph = ";".join(R.ffmpeg_redaction_filters(boxes, 1280, 720, in_label="0:v", out_label="out", time_offset_s=2))
    assert graph.startswith("[0:v]sendcmd=c='") and graph.endswith("[out]")
    assert "pixelize=w=" in graph and "boxblur=" in graph and "color=0x112233" in graph
    # The seek offset moves times: the 1000 ms keyframe starts at 0 (cut), 3000 ms at 1.
    assert "0-1 [expr]" in graph
    vf = R.mpv_redaction_filter(boxes, 1280, 720)
    assert vf.startswith("format=fmt=nv12,lavfi=[sendcmd=c='") and not vf.endswith("[out]]")
    assert R.mpv_redaction_filter([], 1280, 720) == ""


def test_numpy_route_draws_only_inside_the_box():
    pixels = np.random.default_rng(1).integers(0, 255, (72, 128, 4), dtype=np.uint8)
    before = pixels.copy()
    box = R.normalize_redaction(dict(kind="solid", color="#FF8000", keyframes=[dict(t=0, x=.25, y=.5, w=.25, h=.25)], end_ms=100))
    assert R.apply_redactions_array(pixels, 50, [box], 1280, 720, channel_order="BGRA")
    changed = np.argwhere((pixels != before).any(axis=2))
    assert changed[:, 1].min() == 32 and changed[:, 1].max() == 63 and changed[:, 0].min() == 36 and changed[:, 0].max() == 53
    assert tuple(pixels[40, 40]) == (0, 128, 255, 255)
    assert not R.apply_redactions_array(pixels, 500, [box], 1280, 720)


@pytest.mark.skipif(not FFMPEG.is_file(), reason="bundled FFmpeg not collected")
@pytest.mark.parametrize("kind", ["pixelate", "blur", "solid"])
def test_ffmpeg_matches_numpy(kind):
    width, height = 320, 180
    box = R.normalize_redaction(dict(kind=kind, strength=50, color="#204060", end_ms=2000, keyframes=[
        dict(t=0, x=.1, y=.1, w=.25, h=.3), dict(t=2000, x=.6, y=.5, w=.3, h=.4)]))
    source = f"testsrc2=s={width}x{height}:r=10,format=yuv420p"

    def frame(graph):
        command = [str(FFMPEG), "-v", "error", "-f", "lavfi", "-i", source, "-filter_complex",
                   graph + ";[fx]trim=start=1.0,setpts=PTS-STARTPTS[o]", "-map", "[o]",
                   "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        out = subprocess.run(command, capture_output=True, check=True, timeout=60).stdout
        return np.frombuffer(out, np.uint8).reshape(height, width, 3)

    plain = frame("[0:v]null[fx]")
    drawn = frame(";".join(R.ffmpeg_redaction_filters([box], width, height, in_label="0:v", out_label="fx")))
    expected = plain.copy()
    R.apply_redactions_array(expected, 1000, [box], width, height, channel_order="RGB")
    difference = np.abs(drawn.astype(int) - expected.astype(int))
    changed = np.abs(drawn.astype(int) - plain.astype(int)).sum(axis=2) > 0
    # At 1 s: x = .35 * 320 = 112, w = .275 * 320 = 88; y = .3 * 180 = 54,
    # h = .35 * 180 = 63. Chroma subsampling may touch one more pixel.
    outside = np.ones_like(changed)
    outside[53:118, 111:201] = False
    assert not changed[outside].any()
    assert changed.any()
    if kind == "solid":
        rows, cols = np.nonzero(changed)
        assert (cols.min(), rows.min()) in {(112, 54), (111, 53), (112, 53), (111, 54)}
    assert difference.mean() < 1.5


@pytest.mark.skipif(not FFMPEG.is_file(), reason="bundled FFmpeg not collected")
def test_tracker_follows_and_reports_loss(tmp_path):
    pytest.importorskip("cv2")
    import math
    from twobyteasr.media.redaction_tracker import track_box
    clip = tmp_path / "moving.mp4"
    # A textured 70 px object on an animated background, gone after 3 s.
    subprocess.run([str(FFMPEG), "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:rate=30,trim=duration=4",
                    "-f", "lavfi", "-i", "mandelbrot=s=70x70:rate=30:start_scale=0.3,trim=end_frame=1,"
                    "loop=loop=-1:size=1,trim=duration=4,setpts=N/30/TB",
                    "-filter_complex", "[1:v]format=yuv420p,drawbox=color=white:t=2[o];"
                    "[0:v][o]overlay=x='280+150*sin(t)':y='150+60*sin(t/2)':shortest=1:enable='lt(t,3)',format=yuv420p",
                    "-c:v", "libx264", "-preset", "veryfast", "-g", "30", "-t", "4", str(clip)],
                   check=True, timeout=60)
    start = 0.5
    rect = ((280 + 150 * math.sin(start)) / 640, (150 + 60 * math.sin(start / 2)) / 360, 70 / 640, 70 / 360)
    result = track_box(str(clip), int(start * 1000), rect, max_wall_seconds=60)
    assert result.status == "lost" and 2900 <= result.end_ms <= 3300
    box = R.normalize_redaction(dict(keyframes=result.keyframes, end_ms=result.end_ms + 1))
    for ms in range(600, 2900, 200):
        x, y, _, _ = R.rect_at(box, ms)
        t = ms / 1000
        assert abs(x * 640 - (280 + 150 * math.sin(t))) <= 3
        assert abs(y * 360 - (150 + 60 * math.sin(t / 2))) <= 3
