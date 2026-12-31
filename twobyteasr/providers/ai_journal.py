"""One record of the paid text requests of the program: what was sent, what came back, what may be used again.

A request is written down before it leaves and its answer before anybody uses it. The key is the request itself, as it
goes to the service. The same request in a later run therefore gets the answer that was paid for, whatever happened in
between: the film recognised again, an option changed that does not change the words sent, the run stopped, another
batch refused, the program killed. The caches of the features come first and are not touched.

A feature takes part by asking inside ``keeping('its name')``. Within one run the n-th identical question gets the n-th
answer of earlier runs, so that two votes stay two votes; only an answer that reached the one who asked counts as given.
An answer the feature could not use (its block raised) is ``rejected`` and never given again.

Written down: a fingerprint of the request, its size, the feature, the service and the model, and the answer. Never the
request's text, an address with parameters, or a key. Project sentence checks require a usable receipt.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
import functools
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit
import uuid

VERSION = 1
KEEP_DAYS = 90
KEEP_BYTES = 300 * 1024 * 1024
AFTER_STOP = 180.                       # seconds a request that was sent may still be answered after its run stopped
PATIENCE = 4.                           # seconds to wait for a file another program writes, before going on without it

# The life of a request. ``submitted`` is written before the first byte leaves; what is found in that state without a
# living program behind it is ``unknown``: it may have been answered and billed, nobody can tell from here.
SUBMITTED, RECEIVED, ACCEPTED, REJECTED, FAILED, REFUSED, CANCELLED, UNKNOWN = (
    'submitted', 'received', 'accepted', 'rejected', 'failed', 'refused', 'cancelled', 'unknown')
USABLE = (ACCEPTED, RECEIVED)
STATES = (SUBMITTED, *USABLE, REJECTED, FAILED, REFUSED, CANCELLED, UNKNOWN)

# Not part of the question: who asks, how long, where the diagnostics go.
_ASIDE = frozenset({
    'timeout', '_timeout_policy', '_total_deadline', '_task_failure_scope', '_adapter_stage', '_scheduler_stage', 'stage',
    'request_diagnostics', 'batch_index', 'cancel_check', 'on_stream_event', '_model_limits', '_user_limits',
    'operation_kind', 'input_scope', 'key_source', '_review_ids'})
_SERVICE = ('provider', 'base_url', 'url', 'model', 'protocol', 'reasoning_profile', 'thinking_protocol', 'enable_thinking',
            'extra_body', 'structured_output', 'strict_output', 'region')
# The service did no work for these: a refusal at the door.
_NOT_BILLED = frozenset({'auth_error', 'auth_config', 'authentication_required', 'permission_denied', 'forbidden',
                         'quota_exhausted', 'rate_limit', 'rate_limited', 'request_too_large', 'payload_too_large',
                         'configuration_error', 'unknown_model', 'model_unavailable', 'model_not_supported',
                         'unsupported_parameters', 'request_rejected', 'connect_timeout', 'connection', 'provider_busy',
                         'queue_timeout'})
_REFUSED = _NOT_BILLED - {'connect_timeout', 'connection', 'provider_busy', 'queue_timeout'}


def _said(error: BaseException) -> str:
    """What went wrong, in one word: the category of the program's own errors, the name of the others."""
    return str(getattr(error, 'category', '') or type(error).__name__)


def _unsure(category: str) -> bool:
    """It left, and nobody can tell from here what became of it: the wait ended, or the line broke."""
    name = category.lower()
    return category not in _NOT_BILLED and (name in ('cancelled', 'cancellederror', 'transport_error') or 'timeout' in name
                                            or 'connection' in name or 'chunked' in name)


@dataclass
class _Keep:
    feature: str
    fresh: bool
    job: str
    run: str
    press: '_Press | None' = None
    project_id: str = ''
    tickets: list = field(default_factory=list)

    @property
    def require_receipt(self):
        return (self.feature in {'proofread_moves', 'proofreading'}
                and bool(self.project_id or (self.job and self.job != self.run)))

    def refuse(self, error: BaseException) -> None:
        """What was answered could not be used. Who only stopped waiting says nothing about an answer that came."""
        category = _said(error)
        if _unsure(category):
            for ticket in self.tickets:
                ticket.left(self.run)
            return
        for ticket in self.tickets:
            ticket.judged(False, category)

    def leaves_open(self, items, error: BaseException) -> None:
        """The answer is good as far as it goes, and says nothing usable about ``items``. A step that asks for them again
        itself (``second_tries``) decides at its end; anybody else has no use for the answer."""
        tries = _tries.get()
        if tries is None:
            return self.refuse(error)
        tries.rows.append((self, frozenset(items), error))


@dataclass
class _Press:
    """One press of a button with everything it asks."""
    window: bool
    fresh: bool
    project_id: str = ''
    tickets: list = field(default_factory=list)
    whole: bool = True                      # nothing failed, nothing was stopped


@dataclass
class _Tries:
    rows: list = field(default_factory=list)

    def still_open(self, items) -> None:
        """What nobody answered in the end: the answers that left it open are not given again."""
        items = set(items)
        for keep, left, error in self.rows:
            if left & items:
                keep.refuse(error)


_asking: ContextVar[_Keep | None] = ContextVar('twobyteasr_ai_keeping', default=None)
_pressed: ContextVar[_Press | None] = ContextVar('twobyteasr_ai_press', default=None)
_tries: ContextVar[_Tries | None] = ContextVar('twobyteasr_ai_tries', default=None)
_shown: Counter = Counter()             # (file, row): how often this program gave the answer in a press that came to its end


def _started(pid: int) -> int:
    import psutil
    return round(psutil.Process(pid).create_time() * 1000)


def _name_of_this_program() -> str:
    """Its number and when it began: the number alone belongs to another program sooner or later."""
    try:
        return f'{os.getpid()}-{_started(os.getpid())}'
    except Exception:  # noqa: BLE001 - without psutil
        return f'{os.getpid()}-{uuid.uuid4().hex[:12]}'


_program = _name_of_this_program()
_books: dict[str, 'Journal'] = {}
_books_lock = threading.Lock()


@contextmanager
def keeping(feature: str, *, stage: str = '', fresh: bool = False, judge: bool = True, job: str = '', run: str = '',
            project_id: str = ''):
    """Requests asked inside are recorded, and answered from the record when an earlier run paid for the same ones.

    Read and check the answer inside: an exception leaving the block marks it as unusable. ``fresh``: the person asked
    for new answers; one that comes replaces what is on record for the question. ``run``: which run asks; without it the
    recognition task as it was started now (resumed, it is another run and gets its own answers back). ``stage``: the
    recognition step whose 「重新请求」 switch counts as ``fresh``. ``judge=False``: the caller says ``refuse(error)``
    itself, when an answer is checked further away; until then it counts as usable."""
    if stage and not fresh:
        from ..recognition.cache import api_stage_force_refresh
        fresh = api_stage_force_refresh(stage)
    press = _pressed.get()
    if not run:
        job, run = _task()
    mine = _Keep(str(feature), bool(fresh or press and press.fresh), str(job or run), str(run), press,
                 str(project_id or (press.project_id if press else '')))
    token = _asking.set(mine)
    try:
        yield mine
    except BaseException as error:
        mine.refuse(error)
        raise
    else:
        for ticket in mine.tickets if judge else ():
            ticket.judged(True)
    finally:
        _asking.reset(token)


@contextmanager
def _press(mine: _Press):
    token = _pressed.set(mine)
    try:
        yield mine
    except BaseException:
        mine.whole = False
        raise
    finally:
        _pressed.reset(token)
        if mine.whole and not mine.project_id:
            with _books_lock:
                _shown.update((str(ticket.journal.path), ticket.row) for ticket in mine.tickets)


@contextmanager
def of_a_window(again: bool = False, *, project_id: str = ''):
    """Everything asked inside comes from one press of a button. The same answer is shown twice at most in one start of the
    program (the window was closed by mistake); who presses once more wants another one, and pays for it. A press that was
    stopped or failed does not count. ``again``: the button stands beside a finished result and says so."""
    parent = _pressed.get()
    if parent is not None and not again and (not project_id or project_id == parent.project_id):
        yield _pressed.get()                            # a part of what is already asked for
        return
    with _press(_Press(True, bool(again or parent and parent.fresh), project_id or (parent.project_id if parent else ''))) as mine:
        yield mine


def one_press(ask):
    """A function of a window that asks many questions: together they are one press."""
    @functools.wraps(ask)
    def run(*args, **options):
        with of_a_window():
            return ask(*args, **options)
    return run


def new_answers():
    """Everything asked inside is asked because what is there was not good enough: 「重试」, 「交给兔白」."""
    return _press(_Press(False, True))


@contextmanager
def asking(feature: str, **options):
    """``keeping`` for one question of a window, see ``of_a_window``."""
    with of_a_window(), keeping(feature, run=uuid.uuid4().hex, **options) as kept:
        yield kept


@contextmanager
def second_tries():
    """A step that asks again itself for what an answer left open, see ``leaves_open``."""
    mine = _Tries()
    token = _tries.set(mine)
    try:
        yield mine
    finally:
        _tries.reset(token)


class NewerRecord(RuntimeError):
    """The file was written by a later version of the program."""


def _task() -> tuple[str, str]:
    try:
        from ..recognition.run_context import get_runtime_context
        context = get_runtime_context()
        root = getattr(context, 'root_context', None) or context
        name = vars(root).setdefault('_ai_run', uuid.uuid4().hex)
        return str(context.job_id), str(name)
    except Exception:  # noqa: BLE001 - outside a recognition task
        return _program, _program


def asked() -> _Keep | None:
    """What the calling feature declared, for the service that is about to send its request."""
    return _asking.get()


def question(messages, schema, options: Mapping[str, Any], adapter, transport) -> tuple[str, dict] | None:
    """The fingerprint of a request as the service will see it, and what is said about it; None when it has none."""
    endpoint = getattr(adapter, 'endpoint', None)
    endpoint = dict(endpoint) if isinstance(endpoint, Mapping) else {}
    service = {name: endpoint[name] for name in _SERVICE if endpoint.get(name) not in (None, '')}
    service.update(transport=str(getattr(transport, 'value', transport)), model=str(getattr(adapter, 'model', '') or service.get('model', '')))
    try:
        raw = json.dumps([VERSION, list(messages), schema, {k: v for k, v in options.items() if k not in _ASIDE and v is not None}, service],
                         ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        size = len(json.dumps(list(messages), ensure_ascii=False))
    except (TypeError, ValueError):
        return None                                     # pictures as objects, callbacks: not a question of words
    if not service['model']:
        return None                                     # a command-line program picks the model itself, and may pick another one
    host = urlsplit(str(endpoint.get('base_url') or endpoint.get('url') or '')).hostname or ''
    return hashlib.sha256(raw.encode('utf-8', 'surrogatepass')).hexdigest(), dict(
        provider=str(getattr(adapter, 'provider_id', '') or endpoint.get('provider', '')), host=host,
        model=service['model'], chars=size)


class Ticket:
    """One question of one run: answered from the record, or on its way to the service."""

    def __init__(self, journal: 'Journal', row: int, answer: Any = None, reused: bool = False):
        self.journal, self.row, self.answer, self.reused = journal, row, answer, reused
        self.sent = False                               # the request may be on its way
        self.went = False                               # it left the program at least once
        self.press: _Press | None = None
        self.feature = ''

    def received(self, value: Any, usage: Mapping | None = None, *, handed: bool = True) -> None:
        """``handed``: the one who asked is still there. Otherwise the answer is for whoever asks next, also in this run.
        A file that is busy just now is written a little later: the answer is not held up for it."""
        self._surely(lambda: self.journal._answered(self.row, value, usage, handed))

    @staticmethod
    def _surely(note: Callable[[], None]) -> None:
        """Now, or as soon as the file is free."""
        def again():
            for _try in range(300):
                time.sleep(1.)
                try:
                    return note()
                except sqlite3.OperationalError:
                    continue
            _say('ai_journal_unusable', error='the file stayed busy')
        try:
            note()
        except sqlite3.OperationalError:
            threading.Thread(target=again, name='ai-answer-later', daemon=True).start()

    def give_back(self, run: str) -> None:
        """An answer from the record that reached nobody."""
        with self.journal._write() as base:
            base.execute('DELETE FROM uses WHERE request=? AND run=?', (self.row, run))

    def left(self, run: str) -> None:
        """Nobody waited for this answer any more, whether it came or is still to come: it was given to nobody."""
        self._spoils()
        def note():
            if self.reused:
                return self.give_back(run)
            with self.journal._write() as base:
                base.execute('UPDATE requests SET handed=0 WHERE id=? AND state IN (?,?)', (self.row, SUBMITTED, RECEIVED))
        settle(lambda: self._surely(note))

    def leaves(self) -> None:
        self.sent = self.went = True

    def _spoils(self) -> None:
        if self.press is not None:
            self.press.whole = False

    def failed(self, category: str) -> None:
        self._spoils()
        if (self.went and self.feature in {'proofread_moves', 'proofreading'}
                and category in ('server_error', 'transient', 'connection', 'connection_error',
                                 'connection_reset', 'submission_uncertain')):
            # A gateway error does not prove that the upstream never received the request.
            self.journal._failed(self.row, 'submission_uncertain', True, True)
        else:
            self.journal._failed(self.row, str(category or 'provider_error'), self.sent, self.went)

    def judged(self, usable: bool, why: str = '') -> None:
        settle(lambda: self.journal._judged(self.row, usable, why))     # unsaid it is given again, and judged again


def _damaged(error: Exception) -> bool:
    return any(word in str(error) for word in ('not a database', 'malformed', 'corrupt'))


def alive(program: str) -> bool:
    """Whether the program that wrote a row still runs. Without psutil every other program counts as gone."""
    if program == _program:
        return True
    try:
        number, began = program.split('-', 1)
        import psutil
        pid = int(number)
        if not psutil.pid_exists(pid) or abs(_started(pid) - int(began)) >= 2000:
            return False
        if os.name == 'nt':
            # Windows may still list a process just after it terminated. Check its
            # signalled state without waiting, even while the parent holds a handle.
            import _winapi
            try:
                handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
            except PermissionError:
                return True  # keep waiting until the deadline when access is limited
            try:
                return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
            finally:
                _winapi.CloseHandle(handle)
        return True
    except Exception:  # noqa: BLE001 - gone while we looked, or not ours to look at
        return False


class Journal:
    """The file. Several threads and several programs may use it at once."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.program = _program
        self._made = threading.Lock()
        self._ready = False

    # -- the file ---------------------------------------------------------------
    def _open(self, *, preserve=False) -> sqlite3.Connection:
        if self._ready and not self.path.exists():
            self._ready = False                         # deleted while the program runs
        if not self._ready:
            with self._made:
                if not self._ready:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        self._make()
                    except sqlite3.DatabaseError as error:
                        if preserve or not _damaged(error):
                            raise                       # locked, read only, a full drive: nothing is wrong with the file
                        self._set_aside()
                        self._make()
                    self._ready = True
                    threading.Thread(target=self._housekeeping, name='ai-answers-tidy', daemon=True).start()
        base = sqlite3.connect(self.path, timeout=PATIENCE, isolation_level=None)
        base.execute('PRAGMA synchronous=FULL')
        return base

    def _make(self) -> None:
        base = sqlite3.connect(self.path, timeout=PATIENCE, isolation_level=None)
        try:
            base.execute('PRAGMA auto_vacuum=INCREMENTAL')
            base.execute('PRAGMA journal_mode=WAL')     # on a drive that cannot, the older mode stays
            found = base.execute('PRAGMA user_version').fetchone()[0]
            if found > VERSION:
                raise NewerRecord(found)
            base.executescript(f'''
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS requests(
                    id INTEGER PRIMARY KEY, key TEXT NOT NULL, feature TEXT NOT NULL, job TEXT NOT NULL, run TEXT NOT NULL,
                    fresh INTEGER NOT NULL DEFAULT 0, handed INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', program TEXT NOT NULL,
                    sent_at REAL NOT NULL, changed_at REAL NOT NULL, until REAL NOT NULL,
                    provider TEXT NOT NULL DEFAULT '', host TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
                    chars INTEGER NOT NULL DEFAULT 0, tokens_in INTEGER, tokens_out INTEGER, answer TEXT);
                CREATE INDEX IF NOT EXISTS by_key ON requests(key, id);
                CREATE INDEX IF NOT EXISTS by_job ON requests(job);
                CREATE TABLE IF NOT EXISTS uses(
                    request INTEGER NOT NULL, run TEXT NOT NULL, job TEXT NOT NULL, program TEXT NOT NULL, at REAL NOT NULL,
                    PRIMARY KEY(request, run)) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS uses_by_job ON uses(job);
                PRAGMA user_version={VERSION};
                COMMIT;''')
        finally:
            base.close()

    def _housekeeping(self) -> None:
        time.sleep(20)
        settle(self.tidy)

    def renew(self) -> None:
        """The file broke while it was used. Several find that out at once; the first one puts it right."""
        with self._made:
            try:
                base = sqlite3.connect(self.path, timeout=PATIENCE)
                try:
                    if base.execute('PRAGMA quick_check(1)').fetchone()[0] == 'ok':
                        base.execute('SELECT COUNT(*) FROM requests, uses LIMIT 1').fetchone()
                        return
                finally:
                    base.close()
            except sqlite3.DatabaseError as error:
                if isinstance(error, sqlite3.OperationalError) and not _damaged(error) and 'no such table' not in str(error):
                    return                              # busy, not broken
            self._ready = False
            self._set_aside()

    def _set_aside(self) -> None:
        """A damaged file was paid for: it is kept under another name, never written over."""
        stamp = time.strftime('%Y%m%d-%H%M%S')
        for end in ('', '-wal', '-shm'):
            old = Path(str(self.path) + end)
            if old.exists():
                old.replace(Path(f'{self.path}.damaged-{stamp}{end}'))

    @contextmanager
    def _write(self, *, preserve=False):
        base = self._open(preserve=True) if preserve else self._open()
        try:
            base.execute('BEGIN IMMEDIATE')
            yield base
            base.execute('COMMIT')
        except BaseException:
            if base.in_transaction:
                base.execute('ROLLBACK')
            raise
        finally:
            base.close()

    # -- asking -------------------------------------------------------------------
    def ask(self, key: str, facts: Mapping, keep: _Keep, *, seconds: float, stopped: Callable[[], bool] = lambda: False,
            waited: Callable[[float], None] = lambda _seconds: None) -> Ticket:
        """The answer an earlier run paid for, or a new row that says this request is on its way.

        The same request of a run that was stopped may still be out: it is waited for rather than sent beside it, and
        ``waited`` hears how long, so that this one still has all of its own time. Not longer than that time, though:
        a request nobody will ever hear of again must not hold up the next one. The newest set of answers comes first."""
        # A saved Studio answer belongs to this document and feature. Only the digest is
        # stored. A new press after a stale preview or a cancellation never implies 'pay again'.
        if keep.project_id:
            scope = json.dumps([keep.project_id, keep.feature, key], ensure_ascii=True)
            key = hashlib.sha256(scope.encode('ascii')).hexdigest()
        at = time.monotonic()
        patience = at + max(1., seconds)
        while True:
            with self._write(preserve=keep.require_receipt) as base:
                self._give_up_dead(base, key)
                found = None if keep.fresh else base.execute(
                    '''SELECT id, answer, fresh FROM requests WHERE key=? AND (run<>? OR handed=0) AND state IN (?,?)
                       AND id NOT IN (SELECT request FROM uses WHERE run=?) ORDER BY fresh DESC, id LIMIT 1''',
                    (key, keep.run, *USABLE, keep.run)).fetchone()
                if found and not keep.project_id and keep.press is not None and keep.press.window and _shown[str(self.path), found[0]] >= 2:
                    found, keep = None, replace(keep, fresh=True, tickets=[])
                out = None if keep.fresh or time.monotonic() >= patience else base.execute(
                    '''SELECT fresh FROM requests WHERE key=? AND (run<>? OR handed=0) AND state=? AND until>?
                       ORDER BY fresh DESC LIMIT 1''', (key, keep.run, SUBMITTED, time.time())).fetchone()
                if found and out and out[0] > found[2]:
                    found = None                        # a newer one was asked for and is on its way
                if found:
                    base.execute('INSERT INTO uses(request, run, job, program, at) VALUES(?,?,?,?,?)',
                                 (found[0], keep.run, keep.job, self.program, time.time()))
                    return Ticket(self, found[0], json.loads(found[1]), True)
                if not out:
                    if keep.require_receipt and not keep.fresh:
                        # A project-scoped key already includes its owner. For ordinary
                        # ASR runs a different job with the same words remains independent.
                        prior = base.execute(
                            'SELECT state FROM requests WHERE key=? AND feature=? AND (? OR job=?) ORDER BY id DESC LIMIT 1',
                            (key, keep.feature, bool(keep.project_id), keep.job)).fetchone()
                        if prior and prior[0] in (UNKNOWN, SUBMITTED):
                            from .ai_providers import AIProviderError
                            raise AIProviderError('上次校对可能已受理，请先核对，未自动重发。',
                                                  category='submission_uncertain')
                    now = time.time()
                    # One refresh of a run is one set: its answers keep the order they were asked in.
                    fresh = keep.fresh and (base.execute('SELECT MAX(fresh) FROM requests WHERE key=? AND run=?', (key, keep.run)).fetchone()[0]
                                            or int(now * 1000))
                    # Never a number of an earlier file: an answer that comes late knows nothing but its number.
                    number = max(int(now * 1000), base.execute('SELECT COALESCE(MAX(id),0)+1 FROM requests').fetchone()[0])
                    row = base.execute(
                        '''INSERT INTO requests(id, key, feature, job, run, fresh, state, program, sent_at, changed_at, until,
                                                provider, host, model, chars) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (number, key, keep.feature, keep.job, keep.run, int(fresh), SUBMITTED, self.program, now, now, now + max(1., seconds) + AFTER_STOP,
                         facts.get('provider', ''), facts.get('host', ''), facts.get('model', ''), int(facts.get('chars', 0)))).lastrowid
                    return Ticket(self, row)
            if stopped():
                from .ai_providers import AIProviderError
                raise AIProviderError('AI 请求已取消。', category='cancelled')
            time.sleep(.1)
            waited(time.monotonic() - at)
            at = time.monotonic()

    def _give_up_dead(self, base, key: str | None = None) -> None:
        rows = base.execute('SELECT DISTINCT program FROM requests WHERE state=?' + (' AND key=?' if key else ''),
                            (SUBMITTED, key) if key else (SUBMITTED,)).fetchall()
        for (program,) in rows:
            if not alive(program):
                base.execute('UPDATE requests SET state=?, why=?, changed_at=? WHERE state=? AND program=?',
                             (UNKNOWN, 'the program ended while it was out', time.time(), SUBMITTED, program))
        base.execute('UPDATE requests SET state=?, why=?, changed_at=? WHERE state=? AND until<=?',
                     (UNKNOWN, 'no answer in time', time.time(), SUBMITTED, time.time()))

    def _answered(self, row: int, value: Any, usage: Mapping | None, handed: bool = True) -> None:
        usage = usage or {}
        try:
            answer = json.dumps(value, ensure_ascii=False)
            answer.encode('utf-8')
        except UnicodeEncodeError:                      # half a letter: escaped it can be kept as it came
            answer = json.dumps(value, ensure_ascii=True)
        with self._write() as base:
            base.execute('UPDATE requests SET state=?, why=?, changed_at=?, answer=?, tokens_in=?, tokens_out=?, handed=MIN(handed,?) WHERE id=? AND state IN (?,?)',
                         (RECEIVED, '', time.time(), answer, usage.get('input_tokens'),
                          usage.get('output_tokens'), int(handed), row, SUBMITTED, UNKNOWN))

    def _failed(self, row: int, category: str, sent: bool, went: bool) -> None:
        state = (CANCELLED if not went or not sent and category.lower().startswith('cancelled') else
                 UNKNOWN if sent and (_unsure(category) or category == 'submission_uncertain')
                 else REFUSED if category in _REFUSED else FAILED)
        with self._write() as base:
            base.execute('UPDATE requests SET state=?, why=?, changed_at=? WHERE id=? AND state=?',
                         (state, category[:80], time.time(), row, SUBMITTED))

    def _judged(self, row: int, usable: bool, why: str) -> None:
        with self._write() as base:
            base.execute('UPDATE requests SET state=?, why=?, changed_at=? WHERE id=? AND state IN (?,?)',
                         (ACCEPTED if usable else REJECTED, why[:80], time.time(), row, *USABLE))

    # -- looking --------------------------------------------------------------------
    def summary(self, job: str | None = None) -> dict:
        """Counts for the window: by state, answers used again, and what nobody can tell was billed."""
        with self._write() as base:
            self._give_up_dead(base)
        base = self._open()
        try:
            where, values = ('WHERE job=?', (job,)) if job else ('', ())
            states = dict(base.execute(f'SELECT state, COUNT(*) FROM requests {where} GROUP BY state', values).fetchall())
            reused = base.execute(f'SELECT COUNT(*), COALESCE(SUM(r.chars),0) FROM uses u JOIN requests r ON r.id=u.request '
                                  f'{"WHERE u.job=?" if job else ""}', values).fetchone()
            sent = base.execute(f'SELECT COALESCE(SUM(chars),0), SUM(tokens_in), SUM(tokens_out) FROM requests {where}', values).fetchone()
        finally:
            base.close()
        return dict(states={name: states.get(name, 0) for name in STATES}, asked=sum(states.values()), reused=reused[0],
                    chars_sent=sent[0], chars_saved=reused[1], tokens_in=sent[1], tokens_out=sent[2])

    def known(self, keys, run: str = '') -> dict[str, str]:
        """For each request that would be sent: ``reuse``, ``out``, ``unknown`` or ``new``."""
        base, said = self._open(), {}
        try:
            for key in keys:
                rows = {state for (state,) in base.execute('SELECT DISTINCT state FROM requests WHERE key=? AND run<>?', (key, run))}
                said[key] = ('reuse' if rows.intersection(USABLE) else 'out' if SUBMITTED in rows else
                             'unknown' if UNKNOWN in rows else 'new')
        finally:
            base.close()
        return said

    def tidy(self, *, now: float | None = None, days: float = KEEP_DAYS, most: int = KEEP_BYTES) -> int:
        """Old rows go; when the answers take too much room the oldest go first."""
        now = time.time() if now is None else now
        with self._write() as base:
            self._give_up_dead(base)
        base, size, gone = self._open(), 0, 0
        try:                                            # reading holds nobody up
            old = [row for (row,) in base.execute('SELECT id FROM requests WHERE changed_at<? AND state<>?', (now - days * 86400, SUBMITTED))]
            for row, length in base.execute('SELECT id, COALESCE(LENGTH(CAST(answer AS BLOB)),0) FROM requests WHERE state<>? ORDER BY id DESC',
                                            (SUBMITTED,)):
                size += length + 300
                if size > most:
                    old.append(row)
        finally:
            base.close()
        old = sorted(set(old))
        for at in range(0, len(old), 200):              # and writing only for a moment at a time
            with self._write() as base:
                for row in old[at:at + 200]:
                    gone += base.execute('DELETE FROM requests WHERE id=? AND state<>?', (row, SUBMITTED)).rowcount
                    base.execute('DELETE FROM uses WHERE request=?', (row,))
            time.sleep(.02)
        if gone:
            base = self._open()
            try:
                while base.execute('PRAGMA freelist_count').fetchone()[0] and base.execute('PRAGMA auto_vacuum').fetchone()[0]:
                    base.execute('PRAGMA incremental_vacuum(500)').fetchall()
                    time.sleep(.02)
            finally:
                base.close()
        return gone


def path() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'ai-answers' / f'answers-v{VERSION}.sqlite3'


def journal() -> Journal:
    where = str(path())
    with _books_lock:
        return _books.setdefault(where, Journal(Path(where)))


def take(keep: _Keep | None, messages, schema, options, adapter, transport, *, seconds: float,
         stopped: Callable[[], bool] = lambda: False, waited: Callable[[float], None] = lambda _seconds: None) -> Ticket | None:
    """The ticket for a request a feature wants kept; None when it goes out as it always did."""
    if keep is None:
        return None
    asked_for = question(messages, schema, options, adapter, transport)
    if asked_for is None:
        return None
    try:
        ticket = journal().ask(asked_for[0], asked_for[1], keep, seconds=seconds, stopped=stopped, waited=waited)
    except (sqlite3.Error, OSError, NewerRecord) as error:
        if keep.require_receipt:
            # Losing access to the journal is not proof that a previous POST failed.
            # Preserve even a damaged file for inspection and stop before dispatch.
            from .ai_providers import AIProviderError
            _say('ai_journal_unusable', error=type(error).__name__)
            raise AIProviderError('无法核对校对请求记录，未发送。请先核对上次结果。',
                                  category='submission_uncertain') from error
        if _damaged(error):
            settle(journal().renew)
        _say('ai_journal_unusable', error=type(error).__name__)
        return None                                     # no record is no reason not to ask
    ticket.feature = keep.feature
    keep.tickets.append(ticket)
    if keep.press is not None:
        ticket.press = keep.press
        keep.press.tickets.append(ticket)
    if ticket.reused:
        _say('ai_answer_reused', feature=keep.feature, model=asked_for[1]['model'], chars=asked_for[1]['chars'])
    return ticket


def settle(note: Callable[[], None]) -> None:
    """Writing down what became of a request never changes what becomes of it."""
    try:
        note()
    except (sqlite3.Error, OSError, RuntimeError, ValueError, TypeError) as error:
        _say('ai_journal_unusable', error=type(error).__name__)


def usage(diagnostics: Mapping | None) -> dict:
    said = diagnostics or {}
    return dict(input_tokens=said.get('prompt_tokens'), output_tokens=said.get('completion_tokens'))


def _say(event: str, **facts) -> None:
    try:
        from ..recognition.cache import record_run_event
        record_run_event(event, **facts)
    except Exception:  # noqa: BLE001 - a note must not fail a request
        pass
