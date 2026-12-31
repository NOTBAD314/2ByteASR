"""Exercise a real Rust process and isolated storage fault points.

TWOBYTE_DOCUMENT_EXE selects the normal binary. For the two injection tests set
TWOBYTE_DOCUMENT_TEST_EXE to the libtest binary from cargo test --no-run.
All edits use disposable fixtures. Only test builds contain fault hooks.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import zlib

from twobyteasr.studio.document_client import DocumentClient, executable


def edit(doc, text):
    doc.edit(op="text", id="cue:a", text=text)


def finish(doc):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = doc.poll_save()
        if result is not None:
            return result
        time.sleep(.005)
    raise AssertionError("background save timeout")


class DocumentRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.exe = executable().resolve()
        if not self.exe.is_file():
            self.skipTest("build rust-document or set TWOBYTE_DOCUMENT_EXE")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.legacy = self.root / "舊版.2byteproj"
        self.native = self.root / "新版.2byteproj"
        self.copy = self.root / "恢復.2byteproj"
        cue = dict(id="a", text="原文", start_ms=10, end_ms=200, speaker_id="sp")
        project = dict(schema_version=1, media={}, cues=[cue])
        self.original = json.dumps(project, ensure_ascii=False).encode("utf-8-sig")
        self.legacy.write_bytes(self.original)
        with self.client(self.legacy) as doc:
            self.assertFalse(doc.info["native"])
            edit(doc, "first")
            self.assertEqual(doc.save(self.native)["saved_revision"], 1)
        self.prefix = self.native.read_bytes()
        self.assertEqual(self.legacy.read_bytes(), self.original)

    @contextmanager
    def client(self, path):
        with DocumentClient(path, exe=self.exe) as doc:
            timer = threading.Timer(15, doc.proc.kill)
            timer.start()
            try:
                yield doc
            finally:
                timer.cancel()
                timer.join()

    def check(self, path, *texts):
        with self.client(path) as doc:
            self.assertTrue(doc.info["native"])
            self.assertEqual(doc.revision, len(texts))
            for expected in reversed(texts):
                self.assertEqual(doc.request("get", id="cue:a")["text"], expected)
                doc.undo()
            self.assertEqual(doc.request("get", id="cue:a")["text"], "原文")
            self.assertFalse(doc.info["can_undo"])
            for expected in texts:
                doc.redo()
                self.assertEqual(doc.request("get", id="cue:a")["text"], expected)

    def refused(self, path):
        proc = subprocess.run([self.exe, path], input=b'{"op":"info"}\n',
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 1, proc)
        self.assertFalse(proc.stdout, proc)
        self.assertTrue(proc.stderr, proc)

    def recover(self, path, allowed):
        before = path.read_bytes()
        proc = subprocess.run([self.exe, "recover", path, self.copy],
                              capture_output=True, timeout=10)
        self.assertEqual(path.read_bytes(), before)
        if allowed:
            self.assertEqual(proc.returncode, 0, proc)
            self.assertEqual(json.loads(proc.stdout), {"ok": True, "records": 1})
            self.assertEqual(self.copy.read_bytes(), self.prefix)
            self.check(self.copy, "first")
        else:
            self.assertEqual(proc.returncode, 1, proc)
            self.assertFalse(self.copy.exists())

    def worker(self, stage, fault, *, save_as=False):
        worker = os.environ.get("TWOBYTE_DOCUMENT_TEST_EXE")
        if not worker:
            self.skipTest("set TWOBYTE_DOCUMENT_TEST_EXE to the cargo test binary")
        env = dict(os.environ, TWOBYTE_TEST_STORE_STAGE=stage, TWOBYTE_TEST_STORE_FAULT=fault)
        env.pop("TWOBYTE_TEST_SAVE_AS", None)
        if save_as:
            env["TWOBYTE_TEST_SAVE_AS"] = "1"
        proc = subprocess.run([Path(worker).resolve(), "--ignored", "--exact",
                               "store::tests::interrupted_save"],
                              cwd=self.root, env=env, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 87 if fault == "exit" else 0, proc)
        if fault != "exit":
            self.assertIn(b"1 passed", proc.stdout, proc)

    def test_faults_rollback_or_recover_the_committed_prefix(self):
        path = self.root / "input.2byteproj"
        for stage in ("payload", "sync"):
            for fault in ("full", "denied"):
                with self.subTest(stage=stage, fault=fault):
                    path.write_bytes(self.prefix)
                    self.worker(stage, fault)
                    self.assertEqual(path.read_bytes(), self.prefix)
                    self.check(path, "first")
                    with self.client(path) as doc:
                        edit(doc, "retry")
                        doc.save()
                    self.check(path, "first", "retry")
        path.write_bytes(self.prefix)
        self.worker("payload", "exit")
        self.assertGreater(path.stat().st_size, len(self.prefix))
        self.refused(path)
        self.recover(path, True)

    def test_interrupted_migration_and_save_as_never_publish(self):
        path = self.root / "input.2byteproj"
        for stage, data, fault in [
            ("snapshot", self.original, "exit"),
            ("publish", self.original, "exit"),
            ("publish", self.prefix, "exit"),
            ("snapshot", self.original, "full"),
            ("publish", self.prefix, "denied"),
        ]:
            with self.subTest(stage=stage, legacy=data == self.original, fault=fault):
                path.write_bytes(data)
                self.worker(stage, fault, save_as=True)
                self.assertFalse((self.root / "output.2byteproj").exists())
                self.assertEqual(path.read_bytes(), data)
                with self.client(path) as doc:
                    self.assertEqual(doc.revision, int(data == self.prefix))

    def test_pending_autosave_cannot_acknowledge_newer_edit(self):
        with self.client(self.native) as doc:
            edit(doc, "auto")
            doc.start_save()
            edit(doc, "manual")
            with self.assertRaisesRegex(RuntimeError, "save in progress"):
                doc.save()
            self.assertEqual(finish(doc)["saved_revision"], 2)
            self.assertEqual((doc.saved_revision, doc.revision), (2, 3))
            self.check(self.native, "first", "auto")
            self.assertEqual(doc.save()["records"], 1)
            doc.proc.kill()
            doc.proc.wait(timeout=5)
        self.check(self.native, "first", "auto", "manual")

    def test_two_instances_and_late_completion(self):
        with self.client(self.native) as stale, self.client(self.native) as writer:
            edit(stale, "late")
            edit(writer, "winner")
            writer.save()
            winner = self.native.read_bytes()
            stale.start_save()
            with self.assertRaisesRegex(RuntimeError, "changed"):
                finish(stale)
            with self.assertRaisesRegex(RuntimeError, "changed"):
                stale.save(self.copy)
            self.assertEqual(stale.saved_revision, 1)
            self.assertFalse(self.copy.exists())
            stale.start_checkpoint(self.copy)
            self.assertTrue(finish(stale)['checkpoint'])
            self.check(self.copy, "first", "late")
            self.assertEqual(stale.saved_revision, 1)
            fork = self.root / 'branch.2byteproj'
            stale.start_branch_copy(fork)
            self.assertEqual(finish(stale)['saved_revision'], 2)
            self.assertEqual(stale.path, fork)
            self.check(fork, "first", "late")
            self.assertEqual(self.native.read_bytes(), winner)
        self.check(self.native, "first", "winner")

    def test_concurrent_autosave_and_manual_save_have_one_winner(self):
        with self.client(self.native) as auto, self.client(self.native) as manual:
            edit(auto, "auto")
            edit(manual, "manual")
            auto.start_save()
            winners = []
            for name, save in [("manual", manual.save), ("auto", lambda: finish(auto))]:
                try:
                    result = save()
                except RuntimeError as exc:
                    self.assertRegex(str(exc), "document busy|changed")
                else:
                    self.assertEqual(result["saved_revision"], 2)
                    winners.append(name)
        self.assertEqual(len(winners), 1)
        self.check(self.native, "first", winners[0])

    def test_replaced_branch_at_same_revision_is_detected(self):
        self.copy.write_bytes(self.prefix)
        for path, text in [(self.native, "left"), (self.copy, "right")]:
            with self.client(path) as doc:
                edit(doc, text)
                doc.save()
        with self.client(self.native) as doc:
            edit(doc, "late")
            self.copy.replace(self.native)
            with self.assertRaisesRegex(RuntimeError, "changed"):
                doc.save()
            with self.assertRaisesRegex(RuntimeError, "changed"):
                doc.save(self.copy)
            self.assertFalse(self.copy.exists())
        self.check(self.native, "first", "right")

    def test_save_as_keeps_all_history_and_rejects_render_snapshot(self):
        render = self.root / "render.json"
        with self.client(self.native) as doc:
            edit(doc, "copy")
            self.assertEqual(doc.save(self.copy)["records"], 1)
            doc.request("render", path=render)
        self.assertTrue(self.copy.read_bytes().startswith(self.prefix))
        self.assertEqual(self.native.read_bytes(), self.prefix)
        self.check(self.copy, "first", "copy")
        self.assertTrue(json.loads(render.read_bytes())["_render_snapshot_only"])
        self.refused(render.rename(render.with_suffix(".2byteproj")))

    def test_autosave_corruption_recovers_only_to_a_new_file(self):
        with self.client(self.native) as doc:
            edit(doc, "auto")
            doc.start_save()
            finish(doc)
        data = bytearray(self.native.read_bytes())
        data[-1] ^= 1
        self.native.write_bytes(data)
        self.refused(self.native)
        self.recover(self.native, True)
        proc = subprocess.run([self.exe, "recover", self.native, self.legacy],
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.legacy.read_bytes(), self.original)

    def test_snapshot_index_base_and_future_version_fail_closed(self):
        index_size, = struct.unpack_from("<Q", self.prefix, 8)
        for position in (16, 16 + index_size, 48 + index_size):
            with self.subTest(position=position):
                data = bytearray(self.prefix)
                data[position] ^= 1
                self.native.write_bytes(data)
                self.refused(self.native)
                self.recover(self.native, False)
        self.native.write_bytes(self.prefix + b"2BYTEJ99")
        self.refused(self.native)
        self.recover(self.native, False)

    def test_valid_checksum_broken_history_must_not_publish(self):
        # A valid frame and digest do not prove its cursor can be replayed.
        raw = b'[{"v":1,"cursor":999}]'
        packed = zlib.compress(raw)
        frame = b"2BYTEJ01" + struct.pack("<QQQ", len(packed), len(raw), 1) + packed
        digest = sha256(self.prefix[-32:] + frame).digest()
        self.native.write_bytes(self.prefix + frame + digest + b"torn")
        self.refused(self.native)
        self.recover(self.native, False)


if __name__ == "__main__":
    unittest.main()
