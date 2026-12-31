"""Offline integration, no user libraries, no physical window or audio output."""
import os
import time
import unittest
import tempfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np
from PySide6.QtWidgets import QApplication

from twobyteasr.media.footage_index import _key
from twobyteasr.media.shot_detection import ScanResult, ShotEvent
from twobyteasr.projects.studio_project import (StudioCue, StudioSpeaker, SubtitleProject,
                                                StudioMedia, MediaAsset)
from twobyteasr.studio.recording_find import Event, Index, from_project
from twobyteasr.studio.recording_find_panel import RecordingFindPanel, SearchFilmstrip

QUERY = "找出队友关门后主播尖叫"


def movie(path):
    with av.open(str(path), "w") as out:
        stream = out.add_stream("ffv1", rate=10)
        stream.width, stream.height, stream.pix_fmt = 128, 72, "yuv420p"
        for n in range(100):
            pixels = np.full((72, 128, 3), (n*2, 80, 150) if n < 70 else (0, 0, 0), dtype=np.uint8)
            if n < 70:
                pixels[12:62, 36:90] = (180, 130, 80)
                pixels[17:62, 40:86] = (60, 38, 30)
                pixels[17:62, 40:min(86, 42+2*n)] = (200, 155, 98)
                pixels[38:42, min(80, 40+2*n):min(84, 44+2*n)] = (255, 220, 100)
            frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
            frame.pts = n
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return str(path)


def project(path):
    return SubtitleProject(StudioMedia(path, duration_ms=10000),
                           media_pool=[MediaAsset("video", path, duration_ms=10000)],
                           speakers=[StudioSpeaker("a", "隊友"), StudioSpeaker("b", "小白", is_host=True)],
                           cues=[StudioCue("x", 2000, 2600, "我把门关上了", "a"),
                                 StudioCue("y", 3100, 3500, "尖叫", "b"),
                                 StudioCue("z", 4000, 4700, "快跑！後面有黑屏", "b")])


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.root = Path(tempfile.mkdtemp(prefix="find-", dir=os.environ["TWOBYTEASR_TEST_ROOT"]))
        cls.path = movie(cls.root/"source.mkv")
        cls.rec = from_project("A", "同名", project(cls.path))

    def setUp(self):
        self.index = Index()
        self.index.refresh([self.rec])

    def test_order(self):
        self.assertEqual(self.rec.asset_id, "video")
        hit, = self.index.search("找出队友关门后主播尖叫").hits
        self.assertEqual((hit.start, hit.end), (1200, 4700))
        self.assertIn("字幕", hit.reason)
        self.assertNotIn("畫面", hit.reason)
        self.assertFalse(self.index.search("主播尖叫後隊友關門").hits)
        self.assertFalse(self.index.search("主播關門後主播尖叫").hits)
        self.assertFalse(self.index.search("畫面：黑屏").hits)
        self.assertFalse(self.index.search("聲音：尖叫").hits)
        self.assertTrue(self.index.search("原話「快跑！後面」").hits)
        self.assertFalse(self.index.search("「快跑!」").hits)
        self.assertIn("降级", self.index.search(QUERY).notices[0])
        for events in [
            (Event("caption", 2000, 2600, "沒有關門", "隊友"), self.rec.events[1]),
            (self.rec.events[0], Event("audio", 2100, 3000, "尖叫", "主播")),
            (self.rec.events[0], Event("audio", 15400, 16000, "尖叫", "主播")),
        ]:
            self.index.refresh([replace(self.rec, duration=20000, events=events)])
            self.assertFalse(self.index.search(QUERY).hits)

    def test_channels(self):
        doc = SimpleNamespace(events=[SimpleNamespace(time_ms=300, text="爆笑")])
        footage = dict(path=self.path, step_ms=2000, index_key=_key(self.path, 2000, True, 1000),
                       text=[dict(from_ms=1200, to_ms=1900, text="安全出口")], cuts_ms=[7000])
        scan = ScanResult((ShotEvent("black", 7000, 10000, 30, 1.),), (), source_stamp=self.rec.stamp)
        p = project(self.path)
        p.studio_state["sound_event_notes"] = [dict(id="s", kind="laugh", start_ms=5100, end_ms=5700)]
        rec = from_project("B", "同名", p, document=doc, chat_offset=900, scan=scan, footage=footage)
        self.index.refresh([rec])
        for query, t in [("弹幕：笑声", 1200), ("OCR：出口", 1200), ("画面：黑屏", 7000),
                         ("畫面：切鏡", 7000), ("聲音：笑聲", 5100)]:
            with self.subTest(query=query):
                self.assertEqual(self.index.search(query).hits[0].evidence[0].start, t)
        self.assertTrue(self.index.search("聲音：笑聲 + 畫面：黑屏").hits)
        self.assertFalse(self.index.search("畫面：出口").hits)
        with self.assertRaises(ValueError):
            from_project("B", "同名", p, footage=dict(footage, index_key="old"))
        with self.assertRaises(ValueError):
            from_project("B", "同名", p, scan=replace(scan, source_stamp=()))

    def test_incremental_cancel(self):
        old, = self.index.search(QUERY).hits
        other = replace(self.rec, project_id="B")
        self.assertEqual(self.index.refresh([self.rec, other]), 1)
        self.assertEqual(self.index.refresh([self.rec, other]), 0)
        changed = replace(other, events=other.events[1:])
        self.assertEqual(self.index.refresh([self.rec, changed]), 1)
        self.assertEqual(len(self.index.search(QUERY).hits), 1)
        progress = []
        with self.assertRaises(InterruptedError):
            self.index.refresh([other], lambda: bool(progress), lambda i, n: progress.append(i))
        self.assertFalse(self.index.valid(old))
        self.assertFalse(self.index.search(QUERY).hits)
        self.index.refresh([replace(self.rec, events=self.rec.events[:1]), changed])
        self.assertFalse(self.index.search(QUERY).hits)

    def test_invalidated(self):
        src = self.root/"change.mkv"
        src.write_bytes(Path(self.path).read_bytes())
        self.index.refresh([from_project("A", "同名", project(str(src)))])
        hit, = self.index.search(QUERY).hits
        before = src.stat()
        src.write_bytes(b"x"*before.st_size)
        os.utime(src, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertFalse(self.index.valid(hit))
        self.assertFalse(self.index.search(QUERY).hits)
        self.assertIn("变动", self.index.search(QUERY).notices[-1])

    def test_ranking(self):
        sources = []
        for i in range(8):
            events = (Event("visual", 1100, 1600, "關門", "隊友"),
                      Event("audio", 1900+i*100, 2300+i*100, "尖叫", "主播"))
            if i >= 5:
                events = self.rec.events
            sources.append(replace(self.rec, project_id=str(i), events=events))
        start = time.perf_counter()
        self.index = Index()
        self.index.refresh(sources[::-1])
        cold = self.index.search(QUERY, 5)
        middle = time.perf_counter()
        warm = self.index.search(QUERY, 5)
        end = time.perf_counter()
        self.assertEqual(cold, warm)
        ids = [h.recording.project_id for h in cold.hits]
        self.assertEqual(ids, list("01234"))
        print("top5", ids, "cold_build_query_ms", round((middle-start)*1000, 3),
              "warm_query_ms", round((end-middle)*1000, 3), flush=True)

    def wait_until(self, predicate):
        deadline = time.monotonic()+12
        while not predicate():
            self.app.processEvents()
            time.sleep(.005)
            self.assertLess(time.monotonic(), deadline, self.panel.status.text())

    def test_panel(self):
        cache = SearchFilmstrip(cache_root=self.root/"tiles")
        self.addCleanup(cache.thread.join, 3)
        self.addCleanup(cache.close)
        panel = self.panel = RecordingFindPanel(cache)
        from PySide6.QtGui import QFont, QFontDatabase
        font = Path(os.getenv("WINDIR", "C:/Windows"))/"Fonts"/"msjh.ttc"
        if font.is_file():
            ident = QFontDatabase.addApplicationFontFromData(font.read_bytes())
            family = QFontDatabase.applicationFontFamilies(ident)[0]
            panel.setFont(QFont(family, 10))
            self.addCleanup(QFontDatabase.removeApplicationFont, ident)
        self.addCleanup(panel.close)
        self.addCleanup(panel.pool.shutdown)
        def idle():
            self.wait_until(lambda: panel.future is None)
        panel.set_sources(lambda cancel: [self.rec])
        panel.stop.click()
        idle()
        self.assertFalse(panel.go.isEnabled())
        panel.rebuild.click()
        idle()
        self.assertTrue(panel.ready, panel.status.text())
        other = movie(self.root/"other.mkv")
        panel.set_sources(lambda cancel: [self.rec, from_project("B", "同名", project(other))])
        idle()
        panel.query.setText(QUERY)
        panel.go.click()
        idle()
        self.assertEqual(panel.rows.count(), 2, panel.status.text())
        self.wait_until(lambda: all(not panel.rows.item(i).icon().isNull() for i in range(2)))
        panel.rows.item(1).icon().pixmap(128, 72).save(str(self.root/"thumb.png"))
        panel.rows.setCurrentRow(1)
        panel.resize(720, 390)
        self.assertTrue(panel.grab().save(str(self.root/"panel.png")))
        previews, added = [], []
        panel.previewRequested.connect(previews.append)
        panel.candidateAdded.connect(lambda h, c: added.append((h, c)))
        panel.play.click()
        idle()
        hit, = previews
        self.assertEqual(hit.recording.path, other)
        with av.open(other) as video:
            video.seek(hit.start*1000)
            frames = [round(f.time*1000) for f in video.decode(video=0) if hit.start <= f.time*1000 < hit.end]
        self.assertEqual(frames, list(range(1200, 4700, 100)))
        panel.add.click()
        idle()
        panel.add.click()
        self.assertEqual(len(added), 1)
        candidate = added[0][1]
        self.assertEqual((candidate.source_path, candidate.source_in_ms, candidate.source_out_ms),
                         (other, 1200, 4700))
        print("panel", panel.rows.item(1).text(), "frames", len(frames), "basket", candidate.id,
              "thumb", cache.metrics["decoded"], flush=True)
        panel.rows.setCurrentRow(0)
        panel.add.click()
        idle()
        self.assertEqual(len(panel.basket), 2)
        cache.close()
        cache.thread.join(3)
        self.assertFalse(cache.thread.is_alive())
        Path(other).write_bytes(b"replacement")
        panel.rows.setCurrentRow(1)
        panel.play.click()
        idle()
        self.assertEqual(len(previews), 1)
        self.assertEqual(len(panel.basket), 1)
        self.assertIn("变动", panel.status.text())
        panel.set_sources(lambda cancel: [])
        idle()
        self.assertFalse(panel.basket)
        self.assertFalse(panel.rows.count())

    def test_phrases(self):
        for q in ["找出隊友把門關上之後主播突然尖叫的片段", "原話：後面有黑屏", "後面", "字幕「快跑！」"]:
            with self.subTest(q=q):
                self.assertTrue(self.index.search(q).hits)
        for q in ["", "後", "隊友關門後", "字幕：", "聲音：", "a+b+c"]:
            with self.assertRaises(ValueError):
                self.index.search(q)
        rec = replace(self.rec, events=self.rec.events + (
            Event("chat", 2660, 2900, "主播尖叫"), Event("audio", 3400, 3700, "尖叫", "主播")))
        self.index.refresh([rec])
        self.assertEqual(self.index.search(QUERY).hits[0].evidence[-1].channel, "audio")

    def test_offset_and_tail(self):
        length = 21600000
        cues = tuple(Event("caption", i, i+800, "沿著走廊往前走", "路人") for i in range(0, length, 2000))
        target = (Event("visual", length-7000, length-6500, "關門", "隊友", 4000),
                  Event("audio", length-1900, length-100, "驚叫", "實況主"))
        rec = replace(self.rec, duration=length, events=cues+target)
        start = time.perf_counter()
        self.index.refresh([rec])
        hit, = self.index.search(QUERY).hits
        middle = time.perf_counter()
        self.assertEqual(self.index.search(QUERY).hits, (hit,))
        end = time.perf_counter()
        self.assertEqual((hit.start, hit.end), (length-3800, length))
        print("simulated 6h events", len(rec.events), "cold_ms", round((middle-start)*1000, 3),
              "warm_ms", round((end-middle)*1000, 3), "tail", hit.start, hit.end, flush=True)
        ticks = iter(range(200))
        with self.assertRaises(InterruptedError):
            Index().refresh([rec], lambda: next(ticks) > 100)
        with self.assertRaises(InterruptedError):
            self.index.search("走廊", cancel=lambda: True)

    def test_scanned_pixels(self):
        from twobyteasr.media.shot_detection import scan_source
        scan = scan_source(self.path, cache_root=self.root/"shots")
        rec = from_project("pixel", "實測黑畫面", project(self.path), scan=scan)
        self.index.refresh([rec])
        hit, = self.index.search("畫面：黑屏").hits
        self.assertEqual(hit.evidence[0].start, 7000)
        print("decoded black", hit.reason, flush=True)

    def test_duplicates_and_scope(self):
        with self.assertRaises(ValueError):
            self.index.refresh([self.rec, self.rec])
        self.assertFalse(self.index.search(QUERY).hits)
        rec = replace(self.rec, events=(self.rec.events[0],
                      Event("audio", 3100, 3300, "惊叫", "副主播")))
        self.index.refresh([rec])
        self.assertFalse(self.index.search(QUERY).hits)
        rec = replace(rec, events=(rec.events[0], replace(rec.events[1], speaker="实况主")))
        self.index.refresh([rec])
        self.assertTrue(self.index.search("队友关门后声音：主播尖叫").hits)

    def test_source_time(self):
        from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
        p = project(self.path)
        segment = VideoSegment("trim", self.path, 3000, 9000, 0, 6000)
        p.edit_sequence = EditSequence(source_path=self.path, source_duration_ms=10000,
                                       segments=[segment]).to_dict()
        p.studio_state["sound_event_notes"] = [
            dict(id="kept", kind="laugh", start_ms=1100, end_ms=1600),
            dict(id="cross", kind="cry", start_ms=5800, end_ms=6400)]
        rec = from_project("trim", "剪輯", p)
        self.index.refresh([rec])
        hit, = self.index.search("聲音：笑聲").hits
        self.assertEqual((hit.evidence[0].start, hit.evidence[0].end), (4100, 4600))
        self.assertFalse(self.index.search("聲音：哭聲").hits)
        print("timeline 1100..1600 -> source 4100..4600; boundary excluded", flush=True)
