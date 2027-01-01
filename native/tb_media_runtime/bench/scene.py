"""Freeze the W15 Studio source fixture. Run with the checkout .venv-main Python.

    python native/tb_media_runtime/bench/scene.py <directory-under-tmp>

Only generated fixtures go here. FFmpeg encodes each source once. On subsequent
runs verify the hashes, round trips and every sampled operator without encoding.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from fractions import Fraction
import json
import os
from pathlib import Path
import sys

from scene_media import WIDTH, HEIGHT, RATE, SECONDS, SOURCES, digest, make, save

ROOT = Path(__file__).resolve().parents[3]
DURATION = 10_000
N = DURATION * RATE // 1000
BLACK = range(420, 435)
DISSOLVE = range(282, 318)

# Clip, project-in/out, source-in/out. Discontinuities are intentional. Even
# the expanded transition has real source samples at both ends, no hold tail.
BASE = [("main-a", 0, 4000, 0, 4000),
        ("main-b", 4000, 7000, 4250, 8000),
        ("main-c", 7250, 10000, 8500, 10700)]
PIP = [("pip-a", 0, 5000, 500, 5500),
       ("pip-b", 5000, 7000, 6500, 8500),
       ("pip-c", 7250, 10000, 8750, 11500)]
LINES = [
    (0, 2300, "两条画面，一起出发 🚀", "Two views, one journey 🚀"),
    (2300, 4400, "镜头慢慢靠近 👩🏽‍💻", "Move in closer 👩🏽‍💻"),
    (4400, 7000, "光影在这里交叠 🌈", "Watch the colors blend 🌈"),
    (7250, 10000, "再见，下一站见 🇨🇳", "See you at the next stop 🇨🇳"),
]


def clips(codec, ranges):
    for i, (name, a, b, u, v) in enumerate(ranges):
        data = dict(id=name, asset_id=codec, source_in_ms=u, source_out_ms=v,
                    timeline_in_ms=a, timeline_out_ms=b, playback_rate=(v-u)/(b-a))
        if codec == "hevc":
            scale = [[u, .32, "linear"], [(u+v)//2, .46, "linear"], [v, .36, "linear"]]
            data.update(transform=dict(position_x=(.73, .685, .71)[i], position_y=.385,
                                       scale_x=.32, scale_y=.32, opacity=.88),
                        effects=dict(blendMode="screen",
                                     crop=dict(left=2, right=2, top=2, bottom=6, feather=1.5),
                                     video_keyframes=dict(scale_x=scale, scale_y=scale),
                                     colorGradeV1=dict(version=1, contrast=.12, saturation=.22,
                                                       temperature=-.15)))
        else:
            data.update(effects=dict(colorGradeV1=dict(version=1, exposure=-.25, contrast=.07)))
        yield data


def fixture(out):
    from twobyteasr.projects.studio_project import SubtitleProject, PROJECT_SCHEMA_VERSION
    from twobyteasr.timeline.studio_transitions import set_transition

    media, tracks, audio, groups = [], [], [], []
    for i, (codec, ranges) in enumerate((("h264", BASE), ("hevc", PIP)), 1):
        path = str(out/f"{codec}.mp4")
        meta = dict(has_video=True, width=WIDTH, height=HEIGHT, fps=RATE, vfr=False,
                    codec=codec, color_space="bt709", color_range="tv")
        media.append(dict(asset_id=codec, canonical_source=path, duration_ms=SECONDS*1000,
                          video_metadata=meta,
                          audio_metadata=dict(has_audio=True, sample_rate=48000,
                                              channels=2, codec="aac")))
        vid, aid, group = f"V{i}", f"A{i}", f"av{i}"
        video = list(clips(codec, ranges))
        tracks.append(dict(id=vid, name=vid, z_index=i-1, clips=video))
        sounds = [dict(id=f"a-{c['id']}", asset_id=codec, linked_video_clip_id=c["id"],
                       link_group_id=group, stream_index=0, **{k: c[k] for k in (
                           "source_in_ms", "source_out_ms", "timeline_in_ms",
                           "timeline_out_ms", "playback_rate")}) for c in video]
        audio.append(dict(id=aid, name=aid, linked_video_track_id=vid, clips=sounds))
        groups.append(dict(id=group, video_track_id=vid, audio_track_id=aid, linked=True))
    primary = media[0]["canonical_source"]
    segments = [dict(id=name, source_path=primary, timeline_in_ms=a, timeline_out_ms=b,
                     source_in_ms=u, source_out_ms=v) for name, a, b, u, v in BASE]
    cues = [dict(id=f"cue-{i}", start_ms=a, end_ms=b, text=cn, style_id="mixed", effect_id="bounce",
                 transform=dict(language_motion=dict(translation_effect_id="bounce")))
            for i, (a, b, cn, _) in enumerate(LINES)]
    translations = {f"cue-{i}": en for i, (_, _, _, en) in enumerate(LINES)}
    recipe = dict(name="W15", engine="remotion",
                  typography=dict(fontFamily="Source Han Sans SC Medium", fontSize=54),
                  layout=dict(alignment=2, marginV=116),
                  colors=dict(fill="#FFFDF5"),
                  outline=dict(layers=[dict(width=4, color="#FF0A1633")],
                               shadow=dict(offset_x=3, offset_y=6, blur=9, color="#CC000000")),
                  effects=dict(glow=dict(color="#42CCFF", radius=18, opacity=.65)))
    motion = dict(entry=dict(type="char_pop", duration=320),
                  exit=dict(type="char_drop_out", duration=230),
                  loop=dict(type="loop_wave", duration=620))
    stamp = "2027-01-01T00:00:00+00:00"
    project = SubtitleProject.from_dict(dict(
        schema_version=PROJECT_SCHEMA_VERSION, project_id="w15-frozen-4k60",
        created_at=stamp, updated_at=stamp,
        media=dict(path=primary, width=WIDTH, height=HEIGHT, duration_ms=SECONDS*1000),
        media_pool=media, video_tracks=tracks, audio_tracks=audio, av_track_groups=groups,
        edit_sequence=dict(version=1, source_path=primary, source_duration_ms=SECONDS*1000,
                           video_track_locked=False, segments=segments),
        render_settings=dict(_cue_domain="timeline", fps=RATE, width=WIDTH, height=HEIGHT),
        studio_state=dict(primary_video_track_id="V1", audio_master_mode="mix_all",
                          bilingual=dict(mode="bilingual", order="translation_first", layout="ink_v1",
                                         original_scale=1., translation_scale=.78)),
        cues=cues, generation_metadata=dict(translations=translations),
        speakers=[dict(id="S00", name="W15")], style_recipes=dict(mixed=recipe),
        effects=dict(bounce=motion)))
    seam = set_transition(project, "video", "V2", "pip-a", "pip-b", duration_ms=600)
    seam["id"] = "transition-w15"
    return project


def rows(project, plan):
    for track in project.video_tracks:
        for clip in track.clips:
            item = asdict(clip)
            span = plan.windows.get((track.id, clip.id), {})
            for k in ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms",
                      "hold_tail", "envelopes"):
                if k in span:
                    item[k] = span[k]
            yield dict(item, track_id=track.id, source_w=WIDTH, source_h=HEIGHT,
                       grade_origin_ms=clip.timeline_in_ms)


def verify(project):
    from twobyteasr.playback.playback_plan import playback_plan
    from twobyteasr.playback.native_plan import project_edl
    from twobyteasr.playback.render_frame_ir import evaluate_frame
    from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_project, supports_native_caption_fx

    plan = playback_plan(project)
    edl = project_edl(project, plan)
    assert edl["duration_ms"] == DURATION and edl["fps"] == [RATE, 1], edl
    assert len(edl["video"]) == 6 and {s["track_id"] for s in edl["audio"]} == {"A1", "A2"}, edl
    assert {s["playback_rate"] for s in edl["audio"]} == {.8, 1., 1.25}
    seam, = project.studio_state["clip_transitions"]
    assert (seam["type"], seam["start_ms"], seam["end_ms"]) == ("cross_dissolve", 4700, 5300)
    fx = compile_caption_fx_project(project, width=WIDTH, height=HEIGHT, fps=RATE,
                                    duration_ms=DURATION, advanced_only=True)
    assert supports_native_caption_fx(fx), fx.reason
    assert len(fx.cues) == 2*len(LINES), [(c["id"], c["text"]) for c in fx.cues]
    assert {c["text"] for c in fx.cues} == {text for row in LINES for text in row[2:]}
    for c in fx.cues:
        assert len(c["units"]) > 1 and any(u.get("cycle") for u in c["units"]), c["id"]
        assert {"stroke", "shadow", "glow"} <= {layer["kind"] for layer in c["layers"]}, c["id"]
    effects = list(rows(project, plan))
    frames, stacks, widths = [], Counter(), set()
    for index in range(N):
        t = Fraction(index*1000, RATE)
        ir = evaluate_frame((WIDTH, HEIGHT), t, effects)
        active = [c for c in fx.cues if c["start_us"] <= ir.time_us < c["end_us"]]
        sound = [s for s in edl["audio"] if s["timeline_in_ms"] <= t < s["timeline_out_ms"]]
        stacks[len(ir.layers)] += 1
        if index in BLACK:
            assert not active and not sound and not ir.layers, (index, active, sound, ir)
        else:
            assert len(active) == len(sound) == 2 and {s["track_id"] for s in sound} == {"A1", "A2"}, index
            assert len({tuple(c["position"]) for c in active}) == 2
            assert [s["playback_rate"] for s in sound if s["track_id"] == "A1"] == [
                1. if index < 240 else 1.25 if index < BLACK.start else .8]
            assert len(ir.layers) == (3 if index in DISSOLVE else 2), (index, ir)
            assert all(not item.deferred and item.grade for item in ir.layers), ir
            for pip in ir.layers[1:]:
                assert pip.blend == "screen" and pip.crop and pip.crop.feather > 0, pip
                assert 0 < pip.rect[2] < WIDTH/2, pip
                widths.add(round(pip.rect[2], 3))
            if index in DISSOLVE:
                a, b = ir.layers[1:]
                assert abs(b.transition.opacity - (index-282)/36) < 1.e-6, b
                assert b.source_us - a.source_us == 1_000_000, (a, b)
        frames.append(ir.to_dict())
    assert len(widths) > 200 and stacks == {0: 15, 2: 549, 3: 36}, (len(widths), stacks)
    return edl, fx.to_dict(), frames, dict(layer_counts=dict(stacks), distinct_pip_widths=len(widths))


def main(out):
    if "tmp" not in out.parts or not __debug__:
        raise SystemExit("Use an isolated directory below tmp with Python assertions enabled")
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(out / "isolated")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, str(ROOT))
    assets = make(out)
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import SubtitleProject

    app = QApplication.instance() or QApplication([])
    candidate = fixture(out)
    data = json.loads(json.dumps(candidate.to_dict(), ensure_ascii=False))
    reloaded = SubtitleProject.from_dict(data)
    assert json.loads(json.dumps(reloaded.to_dict(), ensure_ascii=False)) == data
    edl, captions, frames, stats = verify(reloaded)
    receipts = {"edl.json": edl, "captions.json": captions, "frames.json": frames, "project.json": data}
    for name, payload in receipts.items():
        save(out / name, payload)
    summary = dict(size=[WIDTH, HEIGHT], fps=RATE, frames=N, duration_ms=DURATION,
                   black_frames=[BLACK.start, BLACK.stop], dissolve_frames=[DISSOLVE.start, DISSOLVE.stop],
                   assets={k: assets[k]["sha256"] for k in SOURCES},
                   sha256={name: digest(out/name) for name in receipts},
                   cues=len(captions["cues"]), audio_tracks=[track.id for track in reloaded.audio_tracks],
                   **stats)
    save(out / "manifest.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    app.processEvents()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
