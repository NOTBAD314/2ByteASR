"""Who changes the open project without the writer: ``TWOBYTE_TRACE_WRITES=1``.

After each transaction, each assignment of a field and at each save the formal content is compared with what it was.
What the projection of an accepted step brought is expected. Everything else is a row: which field, from where, for how
long the window was ahead, and whether the writer accepted it afterwards. Slow; off unless asked for.

``TWOBYTE_TRACE_WRITES_FILE``: the rows, one JSON object a line. Default: beside the project's working copy.
"""
from __future__ import annotations

import atexit
from contextlib import contextmanager
from functools import wraps
import json
import os
import sys
import time
import weakref

ON = os.environ.get('TWOBYTE_TRACE_WRITES') == '1'
_watching = False
_traces = {}                                                # id of the project: its trace
_OWN = ('write_trace', 'studio_runtime_state', 'save_ownership', 'contextlib')


def _stack(depth=5):
    frame, found = sys._getframe(2), []
    while frame is not None and len(found) < depth:
        name = os.path.splitext(os.path.basename(frame.f_code.co_filename))[0]
        if name not in _OWN:
            found.append(f'{name}:{frame.f_lineno} {frame.f_code.co_name}')
        frame = frame.f_back
    return found


def _content(project):
    """``{field: its formal content}``; settings by their keys, captions by their ids."""
    from ..projects import project_fields as table
    from ..projects.save_ownership import access
    from ..studio.history_drawer_ui import FIELDS, _plain
    found = {}
    write = lambda value: json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)
    with access(project):
        for name in FIELDS:
            value = _plain(project, name, capture=True)
            if name in table.GROUPS:
                found.update((f'{name}.{key}', write(item)) for key, item in value.items()
                             if table.kind(name, key) == table.FORMAL and item not in (None, {}, []))
            elif name == 'media_pool':
                found[name] = write([table.formal_media(row) for row in value])
            elif name == 'cues':
                found[name] = write([{key: item for key, item in row.items() if key != 'appearance_generation'}
                                     for row in value])
            elif name != 'asr_evidence':
                found[name] = write(value)
    return found


class Trace:
    def __init__(self, project, path):
        self.project, self.path = weakref.ref(project), path
        self.held = _content(project)
        self.accepted, self.pending, self.showing = dict(self.held), [], 0

    def look(self, how):
        project = self.project()
        if project is None or self.showing:
            return
        now, at = _content(project), time.perf_counter()
        for field in sorted(now.keys() | self.held.keys()):
            value = now.get(field)
            if value == self.held.get(field):
                continue
            if value == self.accepted.get(field):
                self.settle('taken back', field)
                continue
            action = getattr(getattr(vars(project).get('_studio_state_runtime'), 'last_delta', None), 'action_id', '')
            self.pending.append(dict(field=field, how=how, action=action if how == 'transaction' else '', stack=_stack(), at=at))
        self.held = now

    def settle(self, end, field=None):
        left, now = [], time.perf_counter()
        with open(self.path, 'a', encoding='utf8') as out:
            for row in self.pending:
                if field is not None and row['field'] != field:
                    left.append(row)
                    continue
                out.write(json.dumps(dict(row, at=None, ahead_ms=round((now - row['at']) * 1000, 1), end=end,
                                          test=os.environ.get('PYTEST_CURRENT_TEST', '')), ensure_ascii=False) + '\n')
        self.pending = left

    def rebase(self):
        project = self.project()
        now = _content(project)
        for field in now.keys() | self.held.keys():
            if now.get(field) != self.held.get(field):
                self.accepted[field] = now.get(field)
                self.settle('replaced by an accepted step', field)
        self.held = now


def _of(project):
    trace = _traces.get(id(project))
    return trace if trace is not None and trace.project() is project else None


def start(project, folder):
    """From here on the writer owns the project."""
    global _watching
    if not _watching:
        _watching = True
        _watch()
    path = os.environ.get('TWOBYTE_TRACE_WRITES_FILE') or os.path.join(folder, 'writes.jsonl')
    _traces[id(project)] = Trace(project, path)


def end(project):
    trace = _traces.pop(id(project), None)
    if trace is not None:
        trace.settle('never accepted')


def look(project, how):
    if (trace := _of(project)) is not None:
        trace.look(how)


def decided(project, accepted):
    """The commands that had run on the open project were accepted, or taken back."""
    if (trace := _of(project)) is not None:
        if accepted:
            trace.settle('accepted afterwards')
            trace.accepted = dict(trace.held)
        else:
            trace.look('rollback')


@contextmanager
def projecting(project):
    trace = _of(project)
    if trace is None:
        yield
        return
    trace.look('before a projection')
    trace.showing += 1
    try:
        yield
    finally:
        trace.showing -= 1
        if not trace.showing:
            trace.rebase()


def _around(owner, name, make):
    setattr(owner, name, wraps(getattr(owner, name))(make(getattr(owner, name))))


def _watch():
    """Put the trace around the places that write. The program itself has one check, where a project is bound."""
    from ..projects.save_ownership import OwnedProject
    from ..projects.studio_runtime_state import StateTransaction
    from ..projects.unified_document import Unified
    from ..studio import field_projection, native_intent, splice_proposal
    from ..studio.history_drawer_ui import HistoryStack

    def shows(project_of):
        def make(function):
            def traced(*args, **options):
                with projecting(project_of(*args)):
                    return function(*args, **options)
            return traced
        return make
    _around(field_projection, 'project_records', shows(lambda page, *_: page.project))
    _around(native_intent, 'project_patch', shows(lambda _session, page, *_: page.project))
    _around(splice_proposal, 'install', shows(lambda command: command.project))

    def after(told):
        def make(function):
            def traced(self, *args, **options):
                result = function(self, *args, **options)
                told(self, *args)
                return result
            return traced
        return make

    def left(self, *_args):
        if self._parent is None:
            look(self.project, 'transaction')

    def assigned(self, name, *_args):
        trace = _of(self)
        if trace is not None and (name in self.__dataclass_fields__ or name == '_edit_sequence_runtime'):
            state = vars(self).get('_studio_state_runtime')
            if state is None or state._active is None:
                look(self, 'assignment')
    _around(StateTransaction, '__exit__', after(left))
    _around(OwnedProject, '__setattr__', after(assigned))
    _around(HistoryStack, '_rollback_staged', after(lambda self: decided(self.bound, False)))

    def finish(function):
        def traced(self, project, *args, **options):
            result = function(self, project, *args, **options)
            if options.get('direct') is None:
                decided(project, True)
            return result
        return traced
    _around(HistoryStack, '_finish', finish)

    def before(function):
        def traced(self, *args, **options):
            if (project := self._project_ref()) is not None:
                look(project, 'found at a save')
            return function(self, *args, **options)
        return traced
    _around(Unified, 'freeze', before)

    def closing(function):
        def traced(self, *args, **options):
            if (project := self._project_ref()) is not None:
                end(project)
            return function(self, *args, **options)
        return traced
    _around(Unified, 'close', closing)


@atexit.register
def _close():
    for trace in _traces.values():
        trace.settle('never accepted')
