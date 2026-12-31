"""Exercise the real process against a small, independent history tree."""
import json
from pathlib import Path
import random
import tempfile
import unittest

from twobyteasr.studio.document_client import DocumentClient, executable


class DocumentHistoryTest(unittest.TestCase):
    def setUp(self):
        self.exe = executable()
        if not self.exe.is_file():
            self.skipTest("Build rust-document or set TWOBYTE_DOCUMENT_EXE")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "原始.2byteproj"
        self.native = self.source.with_name("保存.2byteproj")
        self.cues = [dict(id=str(i), start_ms=i*1000+100, end_ms=i*1000+500,
                          speaker_id=str(i % 2), text=f"第{i}句🐇") for i in range(8)]
        self.source.write_text(json.dumps(dict(schema_version=1, media={}, cues=self.cues)))

    def test_bad_branch_never_falls_back_to_latest(self):
        with DocumentClient(self.source, exe=self.exe) as doc:
            for text in ["first", "second"]:
                doc.edit(op="text", id="cue:0", text=text)
                doc.undo()
            for branch in [0, 3, -1, "1", True, 1.5]:
                with self.assertRaises(RuntimeError, msg=repr(branch)):
                    doc.redo(branch)
                self.assertEqual(doc.request("stats")["revision"], 4)
                self.assertEqual(doc.info["branches"], [1, 2])
            doc.redo()
            self.assertEqual(doc.request("get", id="cue:0")["text"], "second")

    def test_sibling_splits_reusing_id(self):
        with DocumentClient(self.source, exe=self.exe) as doc:
            for offset in [1, 3]:
                doc.edit(op="split", id="cue:0", new_id="right", at=300, offset=offset)
                self.assertEqual(doc.info["counts"]["cue"], 9)
                result = doc.edit(op="move", ids=["cue:right"], by=offset)
                self.assertEqual(result["ids"], ["cue:right"])
                doc.undo()
                doc.undo()
            self.assertEqual(doc.info["branches"], [1, 3])
            doc.save(self.native)
        with DocumentClient(self.native, exe=self.exe) as doc:
            for branch in [3, 1, 3]:
                doc.redo(branch)
                doc.redo()
                row = doc.request("get", id="cue:right")
                self.assertEqual((row["start"], row["text"]), (300+branch, "第0句🐇"[branch:]))
                doc.undo()
                doc.undo()
                self.assertEqual(doc.info["counts"]["cue"], 8)
                with self.assertRaises(RuntimeError):
                    doc.request("get", id="cue:right")

    def test_ripple_is_one_node(self):
        cues = [dict(id=str(i), start_ms=i*100, end_ms=i*100+80, text="字幕")
                for i in range(501)]
        self.source.write_text(json.dumps(dict(schema_version=1, media={}, cues=cues)))
        with DocumentClient(self.source, exe=self.exe) as doc:
            assert doc.edit(op="ripple", start=80, end=100)["shifted"] == 500
            assert doc.request("get", id="cue:1")["start"] == 80
            doc.undo()
            assert doc.request("get", id="cue:1")["start"] == 100
            doc.redo()
            assert doc.request("get", id="cue:1")["start"] == 80
        with DocumentClient(self.source, exe=self.exe) as doc:
            result = doc.edit(op="ripple", start=0, end=100)
            self.assertEqual(result["shifted"], 500)
            self.assertEqual(result["range"], [0, 50080])
            self.assertEqual(doc.request("stats")["nodes"], 1)
            self.assertEqual(doc.save(self.native)["records"], 1)
        with DocumentClient(self.native, exe=self.exe) as doc:
            for removed in [True, False, True]:
                page = doc.request("page", limit=1000)
                self.assertEqual([(r["id"], r["start"], r["end"]) for r in page],
                                 [(str(i+removed), i*100, i*100+80) for i in range(501-removed)])
                if removed:
                    doc.undo()
                else:
                    doc.redo()

    def test_mixed_tree(self):
        rng = random.Random(43121)
        # Only the test oracle retains full states. Branch numbers are node IDs.
        states = [({c["id"]: (c["start_ms"], c["end_ms"], c["text"], None)
                    for c in self.cues}, set())]
        parent, children = [None], [[]]
        cursor = revision = 0

        def verify():
            rows, locked = states[cursor]
            stats = doc.request("stats")
            for k, v in dict(revision=revision, cursor=cursor, nodes=len(states)-1,
                             branches=children[cursor]).items():
                self.assertEqual(stats[k], v, (k, revision))
            self.assertEqual(doc.revision, revision)
            self.assertEqual(doc.info["can_undo"], cursor != 0)
            self.assertEqual(doc.info["can_redo"], bool(children[cursor]))
            self.assertEqual(doc.info["branches"], children[cursor])
            self.assertEqual(doc.info["counts"]["cue"], len(rows))
            self.assertEqual({t["id"] for t in doc.info["tracks"] if t["locked"]}, locked)
            page = doc.request("page", kind="cue")
            self.assertEqual([r["id"] for r in page],
                             sorted(rows, key=lambda k: (*rows[k][:2], k)))
            self.assertEqual({r["id"]: (r["start"], r["end"], r["text"], r["style_id"])
                              for r in page}, rows, revision)
            self.assertEqual(doc.request("range", start=500, end=5100),
                             [r for r in page if r["start"] < 5100 and r["end"] > 500])

        def change(i):
            nonlocal cursor, revision
            rows, locked = states[cursor]
            if cursor and (len(rows) < 3 or rng.random() < .33):
                doc.undo()
                cursor = parent[cursor]
            elif children[cursor] and rng.random() < .4:
                cursor = rng.choice(children[cursor])
                doc.redo(cursor)
            else:
                key = rng.choice(list(rows))
                lane = str(int(key) % 2)
                selected = [key]
                start, end, text, style = rows[key]
                after = rows.copy()
                op = rng.choice(["move", "move", "lock", "text", "timing", "style", "delete"])
                command = dict(op=op, id="cue:"+key)
                if op == "lock":
                    command.update(id="cue:"+lane, locked=lane not in locked)
                    locked = locked ^ {lane}
                elif op in ("move", "delete"):
                    selected = rng.sample(list(rows), 2)
                    command = dict(op=op, ids=["cue:"+k for k in selected])
                    for k in selected:
                        a, b, t, s = after.pop(k)
                        if op == "move":
                            command["by"] = 17
                            after[k] = (a+17, b+17, t, s)
                elif op == "timing":
                    command.update(start=start, end=end+11)
                    after[key] = (start, end+11, text, style)
                elif op == "style":
                    command.update(style_id=f"style-{i}")
                    after[key] = (start, end, text, command["style_id"])
                else:
                    command.update(text=f"換行\n🐇{i}")
                    after[key] = (start, end, command["text"], style)
                if op != "lock" and any(str(int(k) % 2) in locked for k in selected):
                    with self.assertRaisesRegex(RuntimeError, "locked"):
                        doc.edit(**command)
                    return
                doc.edit(**command)
                children[cursor].append(len(states))
                parent.append(cursor)
                cursor = len(states)
                children.append([])
                states.append((after, locked))
            revision += 1

        for block in range(4):
            with DocumentClient(self.native if block else self.source, exe=self.exe) as doc:
                verify()
                for i in range(50*block, 50*(block+1)):
                    if i % 10 == 0:
                        with self.assertRaisesRegex(RuntimeError, "stale"):
                            doc.request("edit", revision=revision+1,
                                        command=dict(op="text", id="cue:0", text="invalid"))
                        verify()
                    change(i)
                    verify()
                result = doc.save(self.native)
                self.assertEqual(result["saved_revision"], revision)
        self.assertTrue(any(len(c) > 1 for c in children))
        with DocumentClient(self.native, exe=self.exe) as doc:
            verify()
            while cursor:
                doc.undo()
                cursor = parent[cursor]
                revision += 1
                verify()

            def walk():
                nonlocal cursor, revision
                for child in children[cursor]:
                    doc.redo(child)
                    cursor = child
                    revision += 1
                    verify()
                    walk()
                    doc.undo()
                    cursor = parent[child]
                    revision += 1
                    verify()

            walk()


if __name__ == "__main__":
    unittest.main()
