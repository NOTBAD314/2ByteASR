"""Document plan and preview transport. No media files, decoder or audio device."""
from fractions import Fraction
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from twobyteasr.studio.document_client import DocumentClient, executable


def clip(key, start, end, source=0, *, rate=1., asset="m", **fields):
    return dict(id=key, asset_id=asset, timeline_in_ms=start, timeline_out_ms=end,
                source_in_ms=source, source_out_ms=source+round((end-start)*rate),
                playback_rate=rate, **fields)


class DocumentPlaybackTest(unittest.TestCase):
    def setUp(self):
        self.exe = executable()
        if not self.exe.is_file():
            self.skipTest("Build rust-document or set TWOBYTE_DOCUMENT_EXE")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {"2BYTEASR_USER_DATA_ROOT": temp.name,
                                      "LOCALAPPDATA": temp.name, "APPDATA": temp.name})
        env.start()
        self.addCleanup(env.stop)

    def document(self, *, pool=True, **data):
        project = dict(schema_version=1, media=dict(path="original.mp4"), **data)
        if pool:
            project["media_pool"] = [dict(asset_id="m", canonical_source="A.mp4"),
                                     dict(asset_id="n", canonical_source="B.mp4"),
                                     dict(asset_id="offline", canonical_source="old.mp4", offline=True)]
        file = self.root / "source.2byteproj"
        file.write_text(json.dumps(project), encoding="utf-8")
        doc = DocumentClient(file, exe=self.exe)
        self.addCleanup(doc.close)
        return doc

    def test_sample_boundaries_and_solo(self):
        tracks = [dict(id="A1", soloed=True, clips=[clip("one", 9, 2009, 7, rate=1.2345)]),
                  dict(id="A2", clips=[clip("two", 0, 2009)]),
                  dict(id="A3", soloed=True, muted=True, clips=[clip("three", 0, 2009)])]
        doc = self.document(audio_tracks=tracks)
        for offset in (-1, 0, 1, 41, 90, 123, 999, 1999, 2000):
            with self.subTest(offset=offset):
                rows = doc.request("playback", at=offset+9)["audio"]
                if not 0 <= offset < 2000:
                    self.assertEqual(rows, [])
                    continue
                self.assertEqual([r["id"] for r in rows], ["one"])
                exact = 7 + offset * Fraction(12345, 10000)
                self.assertEqual(rows[0]["source_us"], round(exact*1000))
                self.assertEqual(rows[0]["sample_48k"], round(exact*48))

    def test_keyframes_follow_source_and_keep_existing_curve(self):
        bezier = "bezier:0.25,0.1,0.25,1"
        keys = dict(position_x=[[3000, 0, "linear"], [3001, 1, "linear"]],
                    scale_x=[[3000, 1, "ease-in"], [3300, 3, "linear"]],
                    scale_y=[[3000, 1, bezier], [3300, 3, "linear"]])
        row = clip("v", 10, 810, 3000, rate=.75, effects={"video_keyframes": keys})
        doc = self.document(video_tracks=[dict(id="V1", clips=[row])])
        first = doc.request("playback", at=11)["video"][0]
        self.assertEqual(first["source_us"], 3000750)
        self.assertEqual(first["transform"]["position_x"], 1)
        self.assertEqual(doc.request("playback", at=210)["video"][0]["transform"]["scale_x"], 1.5)
        with self.assertRaises(RuntimeError):
            doc.edit(op="keyframe", id="video:v", field="scale_y", source_ms=3600, value=2)
        doc.edit(op="keyframe", id="video:v", field="scale_y", source_ms=3000, value=2)
        doc.undo()
        original = self.root / "original.2byteproj"
        doc.request("legacy", path=original)
        restored = json.loads(original.read_text(encoding="utf-8"))["video_tracks"][0]["clips"][0]
        self.assertEqual(restored["effects"]["video_keyframes"], keys)
        doc.redo()
        legacy = self.root / "legacy.2byteproj"
        doc.request("legacy", path=legacy)
        saved = json.loads(legacy.read_text(encoding="utf-8"))["video_tracks"][0]["clips"][0]
        self.assertEqual(saved["effects"]["video_keyframes"]["scale_y"][0], [3000, 2, bezier])

    def test_half_open_seams_offline_and_visibility(self):
        v1 = [clip("a", 20, 60), clip("b", 60, 90, asset="offline"),
              clip("c", 90, 150, enabled=False), clip("d", 150, 200)]
        doc = self.document(video_tracks=[dict(id="V1", clips=v1),
                                          dict(id="V2", enabled=False, clips=[clip("e", 10, 100)])],
                            studio_state={"subtitle_track_visibility": {"hidden": False}},
                            cues=[dict(id="s", start_ms=0, end_ms=200, text="a", speaker_id="hidden")])
        for at, expected, seam in [(0, [], 20), (20, ["a"], 60), (59, ["a"], 60),
                                   (60, [], 150), (115, [], 150), (150, ["d"], 200),
                                   (200, [], None)]:
            plan = doc.request("playback", at=at)
            self.assertEqual([r["id"] for r in plan["video"]], expected)
            self.assertEqual(plan["cue"], [])
            self.assertEqual(plan["next_seam"], seam)

    def test_source_limit_is_a_seam(self):
        short = dict(clip("a", 100, 600, 1000, rate=2), source_out_ms=1020)
        doc = self.document(video_tracks=[dict(id="V1", clips=[short, clip("b", 600, 700)])])
        self.assertEqual(doc.request("playback", at=109)["next_seam"], 110)
        gap = doc.request("playback", at=110)
        self.assertEqual((gap["video"], gap["next_seam"]), ([], 600))

    def window(self, doc):
        from PySide6.QtWidgets import QApplication
        from twobyteasr.studio.document_window import DocumentWindow
        self.app = QApplication.instance() or QApplication([])
        window = DocumentWindow(doc)
        canvas = window.player
        canvas.controller = Mock(running=True, source_epoch=0, _video_masked=False)
        canvas._hold_media_cache = Mock()
        canvas._publish_first_picture = Mock()
        canvas._ensure_controller_started = Mock()
        canvas._defer_media_callback = Mock()
        self.addCleanup(window.close)
        self.addCleanup(setattr, canvas, "controller", None)
        return window

    def test_source_eof_gap_caption_and_long_inpoint(self):
        doc = self.document(video_tracks=[dict(id="V1", clips=[
            clip("a", 0, 400, 3000, rate=.75), clip("b", 450, 600, 102000, asset="n")])],
            cues=[dict(id="gap", start_ms=401, end_ms=450, text="Gap")])
        w = self.window(doc)
        c = w.player
        ctrl = c.controller
        w.preview()
        self.assertEqual(ctrl.post_load_at.call_args.args, ("A.mp4", 3.))
        ctrl.post_set_speed.assert_called_with(.75)
        c._startup_state = "READY"
        self.assertTrue(w.perform("play"))
        c._offer_project_eof()
        self.assertEqual((w.position_ms, w.clip_end, w.paused, c._clock_only), (400, 450, False, True))
        w.tick(.411)
        self.assertEqual(w.caption.text(), "Gap")
        w.tick(.452)
        self.assertEqual(ctrl.post_load_at.call_args.args, ("B.mp4", 102.))
        self.assertEqual((w.position_ms, c._base_time, c._duration), (450, .45, .6))
        self.assertEqual(w.caption.text(), "")
        self.assertTrue(c.play_requested())
        c._startup_state = "READY"
        c.resume_requested_playback()
        w.tick(.61)
        self.assertEqual((w.position_ms, w.paused), (600, True))
        self.assertTrue(w.perform("play"))
        self.assertEqual((w.source, w.position_ms), ("A.mp4", 0))
        ctrl.post_set_audio_enabled.assert_not_called()

    def test_audio_only_gap_seek_never_plays_reference_picture(self):
        w = self.window(self.document(audio_tracks=[dict(id="A1", clips=[clip("a", 0, 1000)])]))
        w.preview()
        w.select(None, 500)
        self.assertTrue(w.player._clock_only)
        self.assertEqual(w.player.visual_position(), .5)
        w.player.controller.post_load_at.assert_not_called()
        self.assertTrue(w.perform("play"))
        self.assertFalse(w.paused)

    def test_same_file_new_rate_and_clock(self):
        doc = self.document(video_tracks=[dict(id="V1", clips=[
            clip("a", 0, 400, 3000), clip("b", 400, 800, 102000, rate=2)])])
        w = self.window(doc)
        c = w.player
        w.preview()
        c._startup_state = "READY"
        self.assertTrue(w.perform("play"))
        w.tick(.401)
        self.assertEqual(c.controller.post_load_at.call_count, 1)
        self.assertEqual(c.controller.post_seek.call_args.args[0], 102.)
        c.controller.post_set_speed.assert_called_with(2.)
        self.assertEqual(c._source_position_to_project_ms(102.2), 500.)
        clock = c._playback_clock
        snap, accepted, reason = clock.observe(
            400, source_generation=clock.generation, actor_sequence=1, observed_monotonic_ts=0,
            playback_rate=2., paused=False, seeking=False, seek_completed=True, now=0)
        self.assertTrue(accepted, reason)
        self.assertEqual(snap.playback_rate, 1.)
        self.assertEqual(clock.presentation_position_ms(elapsed_ms=100), 500.)

    def test_parked_source_resumes_without_reloading(self):
        doc = self.document(video_tracks=[dict(id="V1", clips=[
            clip("a", 0, 400), clip("b", 500, 800, 102000)])])
        w = self.window(doc)
        c = w.player
        w.preview()
        c._startup_state = "READY"
        self.assertTrue(w.perform("play"))
        w.tick(.401)
        w.tick(.501)
        self.assertEqual(c.controller.post_load_at.call_count, 1)
        self.assertEqual(c.controller.post_unpark_at.call_args.args, (102.,))
        self.assertEqual((w.position_ms, w.paused, c._clock_only), (500, False, False))

    def test_initial_load_uses_latest_project_seek_and_play_intent(self):
        w = self.window(self.document(pool=False, video_tracks=[
            dict(id="V1", clips=[clip("a", 100, 600, 102000)])]))
        c = w.player
        controller, c.controller = c.controller, None
        c._initial_player_request = pending = {}
        with patch("twobyteasr.studio.canvas_media_binding.sys.platform", "win32"):
            w.select(None, 200)
            w.select(None, 300)
        self.assertTrue(w.perform("play"))
        c._receive_initial_player(pending, controller, "")
        self.assertEqual(controller.post_load_at.call_args.args, ("original.mp4", 102.2))
        self.assertEqual(c._base_time, .3)
        self.assertTrue(c.play_requested())
        self.assertTrue(w.perform("play"))
        self.assertFalse(c.play_requested())
