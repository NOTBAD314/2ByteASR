"""Test the adapter without launching Studio, a codec or an encoder."""
from pathlib import Path
import tempfile
import unittest
import json

from snapshot import build, load, sample_id, Unsupported


def project():
    # Only the adapter stats this file. Worker media probing is tested separately.
    src = str(Path(__file__).with_name("schema.example.json").resolve())
    return dict(
        schema_version=1, project_id="fixture",
        media=dict(path=src, width=640, height=360, duration_ms=1000),
        media_pool=[dict(asset_id="src", canonical_source=src, duration_ms=1000,
                         video_metadata=dict(width=640, height=360, fps=30, has_video=True),
                         audio_metadata=dict(has_audio=True))],
        video_tracks=[dict(id="V1", name="V1", clips=[
            dict(id="video", asset_id="src", source_out_ms=1000, timeline_out_ms=1000)])],
        cues=[dict(id="c", start_ms=0, end_ms=900, text="你好")],
        render_settings=dict(_cue_domain="timeline"), studio_state={},
    )


class SnapshotTests(unittest.TestCase):
    def test_sample_windows_and_same_size_replacement(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "source"
            path.write_bytes(b"abc")
            self.assertEqual(sample_id(path), "c0ef233e2c9ecda8")
            content = bytes(range(256)) * 80
            path.write_bytes(content)
            initial = sample_id(path)
            self.assertEqual(initial, "1268ce6b7935b325")
            for offset in (0, len(content) // 2, len(content) - 1):
                other = bytearray(content)
                other[offset] ^= 1
                path.write_bytes(other)
                self.assertNotEqual(initial, sample_id(path))

    def test_light_reader_has_no_dependency_on_key_order(self):
        p = project()
        p["edit_history"] = ["old"]
        p["asr_evidence"] = {"old": True}
        p["studio_state"] = dict(
            follow_playhead=True,
            editor_branch_journal_v1={"delta": [{"quoted": '}, "follow_playhead": {\\'}, "🤗"]},
            audio_track_gain_db={"A2": -15},
        )
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "測試 影片 & [2].2byteproj"
            path.write_text(json.dumps(p, indent=2, ensure_ascii=False), encoding="utf-8")
            data = load(path)
        self.assertNotIn("editor_branch_journal_v1", data["studio_state"])
        self.assertNotIn("edit_history", data)
        self.assertNotIn("asr_evidence", data)
        self.assertEqual(data["studio_state"]["audio_track_gain_db"], {"A2": -15})

    def test_detached_without_copying_history(self):
        p = project()
        p["studio_state"]["editor_branch_journal_v1"] = object()
        p["asr_evidence"] = p["edit_history"] = object()
        clip = p["video_tracks"][0]["clips"][0]
        clip["transform"] = dict(scale_x=2., scale_y=2., position_x=.7)
        plan = build(p)
        p["cues"][0]["text"] = "changed"
        clip["transform"]["scale_x"] = 3.
        self.assertEqual(plan["video"][0]["sx"], 2.)
        self.assertEqual(plan["video"][0]["x"], .7)
        self.assertIn("你好", plan["ass"])
        self.assertEqual(plan["ass"].count("Dialogue:"), 1)
        self.assertNotIn("anchor_x", clip["transform"])
        self.assertEqual(len(plan["assets"]), 1)
        self.assertEqual(plan.keys(), json.loads(Path(__file__).with_name("schema.example.json").read_bytes()).keys())

    def test_split_mix_preserves_gain_and_fades(self):
        p = project()
        p["video_tracks"][0]["clips"] = [
            dict(id=f"v{i}", asset_id="src", source_in_ms=i, source_out_ms=i + 500,
                 timeline_in_ms=i, timeline_out_ms=i + 500) for i in (0, 500)]
        p["audio_tracks"] = [dict(id="A2", name="A2", clips=[
            dict(id="bgm", asset_id="src", source_out_ms=1000, timeline_out_ms=1000, gain_db=-2.)])]
        p["studio_state"].update(audio_track_gain_db={"A2": -10.}, project_gain_db=1., clip_transitions=[
            dict(id="start", media="audio", type="equal_power", edge="in", track_id="A2",
                 right_clip_id="bgm", duration_ms=150, start_ms=0, end_ms=150),
            dict(id="end", media="audio", type="equal_power", edge="out", track_id="A2",
                 left_clip_id="bgm", duration_ms=300, start_ms=700, end_ms=1000)])
        plan = build(p)
        self.assertEqual([len(t) for t in plan["audio"]], [2, 1])
        self.assertEqual(plan["audio"][1][0], dict(asset=0, source=0, start=0, end=1000,
                                                   gain_db=-11., fade_in=150, fade_out=300))
        p["audio_tracks"][0]["muted"] = True
        self.assertEqual(len(build(p)["audio"]), 1)

    def test_reject_even_in_rescue_mode(self):
        for change in [
            lambda p: p.update(schema_version=2),
            lambda p: p["studio_state"].update(clip_transitions=[dict(media="video")]),
            lambda p: p["studio_state"].update(audio_keyframes={"A2": [1, 2]}),
            lambda p: p["studio_state"].update(caption_timeline={"instances": {"c": {"parentRef": {"id": "v"}}}}),
            lambda p: p["cues"][0].update(effect_id="bounce"),
            lambda p: p["cues"][0].update(transform=dict(keyframes={"opacity": [[0, 1]]})),
            lambda p: p["video_tracks"][0]["clips"][0].update(effects=dict(unknownEffect=True)),
            lambda p: p["video_tracks"][0]["clips"][0].update(playback_rate=1.5),
            lambda p: p["video_tracks"][0]["clips"][0].update(transform=dict(rotation=90)),
            lambda p: p["media_pool"][0]["video_metadata"].update(fps=29.97),
        ]:
            p = project()
            change(p)
            with self.subTest(change=change), self.assertRaises(Unsupported):
                build(p, rescue_ass=True)

    def test_only_soft_shadow_has_an_explicit_rescue_option(self):
        p = project()
        p["cues"][0]["style_id"] = "default"
        p["style_recipes"] = {"default": dict(name="shadow", outline=dict(shadow=dict(
            enabled=True, blur=15., opacity=.78, offset_x=10., offset_y=10.)))}
        with self.assertRaisesRegex(Unsupported, "--rescue-ass"):
            build(p)
        with self.assertWarnsRegex(UserWarning, "柔化字影"):
            self.assertIn("你好", build(p, rescue_ass=True)["ass"])
        p["style_recipes"]["default"]["engine"] = "remotion"
        with self.assertRaises(Unsupported):
            build(p, rescue_ass=True)


if __name__ == "__main__":
    unittest.main()
