"""One cancellable Studio preview. GUI slices supply detached rows with bounded back-pressure."""
from __future__ import annotations

from dataclasses import dataclass, replace
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import perf_counter
from weakref import finalize

from ..projects.save_ownership import access
from ..subtitle_rules.subtitle_translation import clean_translation
from .batch_edit_rules import Program, Result
from .batch_edit_source import Line, Manuscript, Scope, STALE


@dataclass(frozen=True, slots=True)
class Change:
    line: Line
    result: Result

    @property
    def allowed(self):
        return not self.result.reason and self.line.text != self.result.after


def _evaluate(program, line, stop):
    if line.reason:
        return Result(line.text, reason=line.reason)
    result = program.apply(line.text, stop, language=line.target.language)
    if line.target.storage == 'translation' and not result.reason and result.hits:
        # The writer strips translation lines. Display the exact value that would be stored.
        value = clean_translation(result.after)
        if not value or value == line.text:
            return replace(result, after=line.text, reason='保存时会清空或不变')
        result = replace(result, after=value)
    return result


def _work(stop, inputs, outputs, rules, mode, scope, terms, solo, sample):
    def send(value):
        while not stop.is_set():
            try:
                outputs.put(value, timeout=.05)
                return
            except Full:
                continue
        raise InterruptedError

    try:
        program = Program(rules, mode, terms=terms, solo=solo)
        send(('ready', program.warnings))
        scanned = included = tried = 0
        while not stop.is_set():
            try:
                batch = inputs.get(timeout=.05)
            except Empty:
                continue
            if batch is None:
                send(('done', None))
                return
            scanned, lines = batch
            changes = []
            for line in lines:
                if stop.is_set():
                    return
                if not scope.matches(line):
                    continue
                included += 1
                if not line.reason:
                    tried += 1
                result = _evaluate(program, line, stop.is_set)
                if result.hits or result.reason:
                    changes.append(Change(line, result))
                if sample and tried >= sample:
                    break
            send(('batch', (scanned, included, tried, changes)))
            if sample and tried >= sample:
                send(('done', None))
                return
    except InterruptedError:
        return
    except Exception as exc:
        if not stop.is_set():
            try:
                send(('error', (str(exc), getattr(exc, 'number', 0))))
            except InterruptedError:
                pass


class Preview:
    """The GUI owns this object. Only value objects and queues cross the thread boundary."""

    def __init__(self, page, rules, mode='parallel', scope=Scope(), *, solo=None, sample=0, cached=None, held=None):
        self.source = Manuscript(page)
        self.scope, self.solo, self.sample = scope, solo, sample
        self.complete = False
        self.error = ''
        self.invalid_rule = 0
        self.scanned = self.included = self.tried = 0
        self.warnings = []
        self.rows = []
        self.excluded = set()
        self.held = held if held is not None else (
            set(cached.held) if cached and cached.source.version == self.source.version else set())
        self.changed = self.skipped = self.conflicts = self.hits = 0
        self.blocks = []
        self.reused = bool(cached and cached.complete and not cached.sample and self.source.root is not None
                           and self.source.root is cached.source.root and self.source.version == cached.source.version
                           and self.source.policy == cached.source.policy)
        if self.reused:
            self.source.speakers.update(cached.source.speakers)
            self.source.languages.update(cached.source.languages)
            self.source.track_names.update(cached.source.track_names)
        self._source = iter(cached.blocks) if self.reused else self.source.blocks()
        self._stop = Event()
        # A parent widget can be deleted without sending closeEvent to its children.
        finalize(self, self._stop.set)
        self._inputs = Queue(maxsize=4)
        self._outputs = Queue(maxsize=6)
        self.worker = Thread(target=_work, name='StudioBatchPreview', daemon=True, args=(
            self._stop, self._inputs, self._outputs, tuple(rules), mode, scope, self.source.terms, solo, sample))
        self.worker.start()

    @property
    def can_apply(self):
        return self.complete and not self.sample and not self._stop.is_set() and self.accepted > 0

    @property
    def accepted(self):
        return self.changed - len(self.excluded)

    def cancel(self, reason='已取消，本次没有写入。'):
        self._stop.set()
        self._source = None
        self.complete, self.error = False, reason

    def pump(self, page, append=None, budget=.005):
        """Called by a GUI timer. No nested event loop and no unbounded queue flush."""
        if self.complete or self._stop.is_set():
            return False
        if not self.source.current(page):
            self.cancel(STALE)
            return False
        until = perf_counter() + budget
        try:
            while perf_counter() < until:
                if self._source is not None and not self._inputs.full():
                    with access(self.source.project):
                        block = next(self._source, None)
                    if block is None:
                        self._source = None
                    else:
                        self.blocks.append(block)
                    self._inputs.put_nowait(block)
                try:
                    kind, payload = self._outputs.get_nowait()
                except Empty:
                    if self._inputs.full() or self._source is None:
                        break
                    continue
                if kind == 'done':
                    self._source = None
                    self.complete = True
                    return False
                if kind == 'error':
                    error, self.invalid_rule = payload
                    self.cancel(error)
                    return False
                if kind == 'ready':
                    self.warnings = payload
                    continue
                self.scanned, self.included, self.tried, items = payload
                if items:
                    for index, item in enumerate(items, len(self.rows)):
                        if self.held and item.allowed and item.line in self.held:
                            self.excluded.add(index)
                        self.changed += int(item.allowed)
                        self.skipped += int(not item.allowed)
                        self.conflicts += int(bool(item.result.conflicts))
                        self.hits += sum(k for _, k in item.result.hits)
                    if append:
                        append(self.rows, items)
                    else:
                        self.rows.extend(items)
            return True
        except Exception as exc:
            self.cancel(f'无法读取字幕 · {exc}')
            return False

    def choose(self, index, include):
        if self.rows[index].allowed:
            if include:
                self.excluded.discard(index)
                self.held.discard(self.rows[index].line)
            else:
                self.excluded.add(index)
                self.held.add(self.rows[index].line)

    def selected(self):
        return (row for i, row in enumerate(self.rows) if i not in self.excluded and row.allowed)
