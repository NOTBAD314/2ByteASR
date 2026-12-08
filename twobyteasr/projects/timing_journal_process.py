"""Scalar timing-journal preparation on a private child pipe for large immutable roots."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
import marshal
import multiprocessing
from weakref import WeakKeyDictionary


@dataclass(frozen=True, slots=True)
class _TimingCue:
    id: str
    start_ms: int
    end_ms: int
    speaker_id: str
    text: str

    @classmethod
    def read(cls, data):
        return cls(str(data["id"]), int(data["start_ms"]), int(data["end_ms"]), str(data.get("speaker_id", "")), str(data["text"]))

    def with_interval(self, start, end):
        return replace(self, start_ms=start, end_ms=end)


class _JournalTrees:
    def __init__(self):
        self.base = None
        self.recent = OrderedDict()

    def read(self, source, edits):
        from ..timeline.caption_interval_tree import CaptionTree, EditCost
        if source is not None:
            self.base = CaptionTree.capture(_TimingCue.read(row) for row in marshal.loads(source))
            self.recent.clear()
        tree = self.base
        for token, start, end, locked, geometry, split, replaced in edits:
            if token in self.recent:
                tree = self.recent[token]
                continue
            def boundary(cue):
                return [_TimingCue.read(row) for row in marshal.loads(geometry[cue.id])]
            if replaced is not None:
                for identity, rows in marshal.loads(replaced):
                    tree = tree.replace_row(identity, [_TimingCue.read(row) for row in rows], EditCost())
            elif split:
                tree = tree.replace_row(split[0], boundary(tree.get_by_id(split[0])), EditCost())
            else:
                tree, _, _ = tree.apply(start, end, locked, boundary)
            self.recent[token] = tree
            if len(self.recent) > 12:
                self.recent.popitem(last=False)
        return tree


def _serve(pipe):
    from collections import deque
    from types import SimpleNamespace
    from .timing_journal import TimingJournal, _Batch
    journal = TimingJournal.__new__(TimingJournal)
    journal._pending = deque()
    trees = _JournalTrees()
    try:
        while True:
            packet = pipe.recv()
            if packet is None:
                return
            seed, source, edits, revision, action, stamp = packet
            if seed is not None:
                journal._starts, journal._ends = seed
            tree = trees.read(source, edits)
            # A complete revision supplies every timing, including removals.
            batch = _Batch(revision, action, stamp, SimpleNamespace(after=True), None, tree, True)
            journal._record(batch, None)
            pipe.send_bytes(journal._pending.popleft()[1] if journal._pending else b"")
    except (EOFError, OSError):
        pass
    finally:
        pipe.close()


class JournalProcess:
    """The parent keeps disk ownership, retries and an exact local fallback."""
    def __init__(self):
        ctx = multiprocessing.get_context("spawn")
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(target=_serve, args=(child,), name="studio-timing-journal", daemon=True)
        try:
            self.process.start()
        except BaseException:
            self.pipe.close()
            raise
        finally:
            child.close()
        self.base = None
        self.tokens = WeakKeyDictionary()
        self.serial = 0

    def record(self, root, batch, seed):
        chain = []
        node = root
        while node.parent is not None:
            token = self.tokens.get(node)
            if token is None:
                self.serial += 1
                self.tokens[node] = token = self.serial
            chain.append((token,node.start,node.end,node.locked,dict(node.wire_geometry),getattr(node,"split_ids",()),
                          getattr(node,"splice_operations",None)))
            node = node.parent
        source = None if self.base is node else node.wire_cues
        self.pipe.send((seed, source, list(reversed(chain)), batch.revision, batch.action, batch.stamp))
        if not self.pipe.poll(8):
            raise TimeoutError("Timing journal process did not acknowledge the revision")
        result = self.pipe.recv_bytes()
        self.base = node
        return result

    def close(self):
        try:
            self.pipe.send(None)
        except (EOFError, OSError, ValueError):
            pass
        self.pipe.close()
        self.process.join(.3)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(1)
        self.process.close()
