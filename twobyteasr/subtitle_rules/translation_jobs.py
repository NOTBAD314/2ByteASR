"""Answers that were paid for, on disk from the moment they arrive until a saved project had its use of them.

One run is one file of JSON lines, appended and flushed one by one: what was sent, what came back, what passed the
checks, what the project took. The next run checks recoverable answers before dispatch.
For file-backed projects an unanswered intent requires reconciliation before another paid request. A save ends the answers the project was given.

An answer belongs to a caption, its words, the target language, the model and the wording rules. When one of those is
different now, the answer stays in its file and is not used. The run that sent a request checks its answer, also when
it comes after the run was stopped. An answer the open project was given once is not offered to it again: who undoes
it and asks once more wants other words.

The source text is kept as a fingerprint (an answer repeats the first letters of each line); the answers lie in the
user's data folder like the translation cache. No address, setting or key is written.
"""
from __future__ import annotations

from collections.abc import MutableMapping
from datetime import datetime, timezone
from itertools import count
import hashlib
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Iterable, Mapping
from uuid import uuid4

VERSION = 1
KEEP_DAYS = 30
NOT_YET = ('project_changed', 'locked')     # reasons the window promises to come back to
SHOWN = ('manual',)             # not written, but the person has seen it as a suggestion
UNDER_WAY = 3600               # seconds: how long a request of another program may still be answered
_HERE = uuid4().hex            # stands for a run without a project of its own
_live: dict[str, list['TranslationJob']] = {}
_started = count()
_known: dict[Path, tuple] = {}  # what the window counted in a file, and the state of the file then
_ended: dict[str, tuple] = {}   # the opened project and the state of its files after its last save


def folder() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'translation-jobs'


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def opened_project(project: Any) -> str:
    """A name for this project as it is open now: opened again, from its file or a recovered one, it has another."""
    if project is None:
        return _HERE
    try:
        return vars(project).setdefault('_translation_answers', uuid4().hex)
    except TypeError:
        return _HERE


def _owner(project) -> str:
    """File owners survive atomic saves. An unsaved owner is valid only for this open document."""
    version = getattr(project, '_studio_disk_version', None)
    if isinstance(version, tuple) and version and isinstance(version[0], str) and version[0]:
        return hashlib.sha256(os.fsencode(os.path.normcase(version[0]))).hexdigest()
    if project is not None:
        # Even a deep copy can carry the project ID and the ephemeral
        # _translation_answers attribute. Neither proves a shared session.
        identity = f"{_HERE}:{id(project)}:{opened_project(project)}"
        return hashlib.sha256(identity.encode("ascii")).hexdigest()
    return ''


def _uncertain_failure(why):
    # Persisted categories from already dispatched requests, including old journals.
    return why in {'request_error', 'timeout', 'read_timeout', 'total_timeout',
                   'transport_error', 'connection', 'connection_error', 'server_error',
                   'transient', 'provider_inactivity_timeout', 'charge_unknown'}


def _belongs(job, owner):
    return job['header'].get('owner', '') == owner


def _files(project_id: str, where: Path | None = None) -> list[Path]:
    root = where or folder()
    return sorted(root.glob(hashlib.sha256(project_id.encode()).hexdigest()[:16] + '-*.jsonl')) if project_id else []


def read(path: Path) -> dict:
    """What one file says, caption by caption. A line that was cut in half says nothing; a file that cannot be read
    has no ``header``, and nobody may take it for an empty one."""
    job = dict(path=path, header={}, captions={}, answers={}, unchecked={}, cache={}, requests={}, given={}, cached=set(),
               damaged=0)
    try:
        lines = path.read_bytes().split(b'\n')
    except OSError:
        return job
    for raw in lines:
        if not raw.strip():
            continue
        try:
            line = json.loads(raw.decode('utf-8'))
            kind = line['t']
        except (ValueError, KeyError, TypeError):
            job['damaged'] += 1
            continue
        captions, answers = job['captions'], job['answers']
        if kind == 'job':
            job['header'] = line
            if line.get('version', 0) > VERSION:
                return job                              # a newer program wrote it: nothing in it is ours to judge
            for cue_id, sha in (line.get('captions') or {}).items():
                captions[cue_id] = dict(state='waiting', sha=sha)
        elif kind == 'sent':
            job['requests'][line['n']] = 'sent'
            for cue_id in line['ids']:
                captions.setdefault(cue_id, {}).update(state='sent')
            job['unchecked'][line['n']] = dict(ids=line['ids'], of=line.get('of') or {}, payload=None)
        elif kind == 'back':
            job['requests'][line['n']] = 'back'
            job['unchecked'].setdefault(line['n'], dict(ids=[], of={}))['payload'] = line['payload']
            for cue_id in job['unchecked'][line['n']]['ids']:
                captions.setdefault(cue_id, {}).update(state='back')
        elif kind == 'checked':
            job['requests'][line['n']] = 'checked'
            prior = job['unchecked'].pop(line['n'], None)
            unresolved = {cid: prior['of'][cid] for cid, row in line['refused'].items()
                          if prior and cid in prior['of'] and str(row.get('why')).startswith('charge_unknown:')}
            if unresolved:
                job['unchecked'][line['n']] = dict(ids=list(unresolved), of=unresolved, payload=None)
            for cue_id, answer in line['good'].items():
                captions.setdefault(cue_id, {}).update(state='good', why='')
                answers[cue_id] = dict(answer)
            for cue_id, row in line['refused'].items():
                captions.setdefault(cue_id, {}).update(state='refused', why=row.get('why', ''), text=row.get('text', ''))
        elif kind == 'failed':
            job['requests'][line['n']] = 'failed'
            if not (job['header'].get('owner') and job['header'].get('provider') != 'local'
                    and _uncertain_failure(line['why'])):
                job['unchecked'].pop(line['n'], None)
            for cue_id in line['ids']:
                captions.setdefault(cue_id, {}).update(state='failed', why=line['why'])
        elif kind == 'cache':
            job['cache'].update(line['items'])
        elif kind == 'cached':
            job['cached'].update(line['keys'])
        elif kind == 'written':
            for cue_id in line['ids']:
                captions.setdefault(cue_id, {}).update(state='written', revision=line.get('revision'))
                job['given'][cue_id] = line.get('by') or 'before'
        elif kind == 'left':
            for cue_id, why in line['items'].items():
                captions.setdefault(cue_id, {}).update(state='left', why=why)
                if why in SHOWN:
                    job['given'][cue_id] = line.get('by') or 'before'
        elif kind == 'saved':
            for cue_id in line['ids']:
                captions.setdefault(cue_id, {}).update(state='saved')
                answers.pop(cue_id, None)
    return job


def _read_staged(job):
    """After a failed append, a crash can precede the rescue file's rename.

    Borrow only a complete envelope matching an existing durable intent.
    Never promote it, delete it or treat its payload as a checked translation.
    """
    path = job['path']
    pending = job['unchecked']
    if not any(item['payload'] is None for item in pending.values()):
        return
    for staged in path.parent.glob(path.stem + '-reply-*.partial'):
        try:
            if staged.is_symlink():
                continue
            raw = staged.read_bytes()
            if staged.name != path.stem + '-reply-' + hashlib.sha256(raw).hexdigest() + '.partial':
                continue
            if not raw.endswith(b'\n') or raw.count(b'\n') != 3:
                continue
            header, sent, reply = (json.loads(line) for line in raw.splitlines())
            if not all(isinstance(row, dict) for row in (header, sent, reply)):
                continue
            if header != {**job['header'], 'at': header.get('at')}:
                continue
            n = sent.get('n')
            if type(n) is not int or n not in pending or sent.get('t') != 'sent':
                continue
            item = pending[n]
            if not item['of'] or sent.get('of') != item['of'] or sent.get('ids') != item['ids']:
                continue
            if reply.get('t') == 'back' and reply.get('n') == n and item['payload'] is None:
                item['payload'] = reply.get('payload')
        except (OSError, ValueError, RecursionError):
            continue


def _says(job: Mapping, facts: Mapping) -> set[str]:
    """The answer as it was given to a project: as it came, and as a refined run polished it."""
    from .refined_translation import refine_key
    polished = job['cache'].get(refine_key(str(facts.get('full') or ''), facts['text']))
    return {facts['text'], str(polished.get('text') or '') if isinstance(polished, Mapping) else ''} - {''}


def _raw(line: Mapping) -> bytes:
    """Escaped, so that no character an answer may hold can make the line unwritable."""
    return json.dumps(line, ensure_ascii=True, separators=(',', ':')).encode('ascii') + b'\n'


def _append(path: Path, line: Mapping) -> None:
    try:
        whole = path.read_bytes()[-1:] in (b'', b'\n')
        with open(path, 'ab') as stream:
            stream.write((b'' if whole else b'\n') + _raw(line))
    except OSError:
        pass                                            # said again by the next save


class _Following(MutableMapping):
    """The answer cache of a run, whose new entries are on disk at once."""
    def __init__(self, inner, job):
        self.inner, self.job = inner, job

    def __getitem__(self, key):
        return self.inner[key]

    def __setitem__(self, key, value):
        self.inner[key] = value
        self.job.taken.add(key)
        self.job._line('cache', items={key: value})

    def __delitem__(self, key):
        del self.inner[key]

    def __iter__(self):
        return iter(self.inner)

    def __len__(self):
        return len(self.inner)


class TranslationJob:
    """One run. A file-backed paid request requires a durable intent before dispatch."""

    def __init__(self, project_id: str, *, where: Path | None = None, revision: Any = None, project: Any = None):
        self.project_id, self.revision, self.error, self.done = str(project_id or ''), revision, '', False
        self.where, self.by = where or folder(), opened_project(project)
        # Files are read in the order of their names, and the newest answer counts: the name tells runs of one moment apart.
        self.id = f'{datetime.now(timezone.utc):%Y%m%d%H%M%S%f}-{next(_started):05d}-{uuid4().hex[:8]}'
        self.path = self.where / f'{hashlib.sha256(self.project_id.encode()).hexdigest()[:16]}-{self.id}.jsonl'
        self._lock, self._stream, self._seq = threading.Lock(), None, 0
        self.owner = _owner(project)
        self.project_instance = id(project) if project is not None else 0
        self._header = {}
        self._unknown = set()
        self._observed = {}
        self._unreadable = False
        self._clear_old()
        self.earlier: list[dict] = []                   # read when the run begins, off the window's thread
        self.out: dict[int, dict[str, Mapping]] = {}    # requests under way: caption to what its answer will belong to
        self.steps: dict[str, list[str]] = {}           # requests of the later steps of a refined run, under way
        self.taken: set[str] = set()                    # keys of its files that are in the cache it was given
        self.good: dict[str, str] = {}
        self.settled: set[str] = set()
        if self.project_id:
            _live.setdefault(self.project_id, []).append(self)

    # -- what earlier runs left ----------------------------------------------
    def join_earlier(self, asked: Mapping[str, tuple[str, str]], stopped) -> None:
        """A run that was stopped still gets the answers under way; asking the same again beside them would pay twice.
        ``asked``: caption to ``(fingerprint, rules)``. A run that is still going on is not waited for."""
        others = self._stopped_beside()
        while any(asked.get(cue_id) == (facts['sha'], facts['key']) for job in others for request in list(job.out.values())
                  for cue_id, facts in request.items()) and not stopped():
            time.sleep(.05)
        self._read_earlier()

    def _read_earlier(self) -> None:
        self.earlier = []
        self._unknown.clear()
        self._observed.clear()
        self._unreadable = False
        for path in _files(self.project_id, self.where):
            if path == self.path:
                continue
            self._observed[path] = _state(path)
            job = read(path)
            header = job['header']
            if not header or header.get('version', 0) > VERSION:
                if not header and not self.owner and not job['damaged'] and job['answers']:
                    self.earlier.append(job)  # pre-header, memory-only cache entries
                elif self.owner:
                    try:
                        self._unreadable |= path.stat().st_size > 0
                    except OSError:
                        self._unreadable = True
                continue
            if header.get('project') != self.project_id:
                continue
            if not _belongs(job, self.owner):
                # A sibling or a Save As destination must not consume the other
                # file's answer. An outstanding exact match is not proof of non-dispatch.
                if self.owner and header.get('provider') != 'local':
                    for cid, row in job['answers'].items():
                        self._unknown.add((cid, row.get('sha'), row.get('key')))
                    for item in job['unchecked'].values():
                        for cid, row in item['of'].items():
                            self._unknown.add((cid, row.get('sha'), row.get('key')))
                continue
            if self.owner:
                _read_staged(job)
            self.earlier.append(job)
            self._unreadable |= bool(job['damaged'])
            for item in job['unchecked'].values():
                # A raw reply can be used only after full local validation.
                # If it cannot be recovered, don't silently issue another request.
                if item['payload'] is None or self.owner:
                    for cid, row in item['of'].items():
                        self._unknown.add((cid, row.get('sha'), row.get('key')))

    def owns(self, project):
        return self.project_id == str(project.project_id) and self.owner == _owner(project)

    def needs_review(self, cid, sha, key):
        return self._unreadable or (cid, sha, key) in self._unknown

    def fill(self, cache: MutableMapping) -> None:
        """What earlier refined runs were paid for, under the exact keys: polished lines and answers of their steps."""
        for job in self.earlier:
            for key, value in job['cache'].items():
                cache.setdefault(key, value)
                self.taken.add(key)

    def cached(self) -> None:
        """The cache this run was given has been saved: the files need not hold those answers any longer."""
        if self.taken:
            self._line('cached', keys=sorted(self.taken))

    def kept(self, asked: Mapping[str, tuple[str, str]], shown: Mapping[str, str] | None = None) -> tuple[dict, list]:
        """What earlier runs hold for ``asked``: the checked answers, and the requests whose answer came back in the
        moment the program ended, ``(caption to facts, answer)``. Those count whole or not at all: whose line an answer
        stands on shows only beside the others.

        The newest answer counts, and none this open project was given before. ``shown`` is for a wish for other words:
        what the captions say now is not what was asked for."""
        newest: dict[str, Any] = {}
        requests = []
        for job in self.earlier:
            for item in job['unchecked'].values():
                if item['payload'] is not None and item['of'] and all(
                        asked.get(cue_id) == (facts.get('sha'), facts.get('key')) for cue_id, facts in item['of'].items()):
                    requests.append(item)
                    newest.update(dict.fromkeys(item['of'], item))
            for cue_id, facts in job['answers'].items():
                if asked.get(cue_id) == (facts.get('sha'), facts.get('key')):
                    seen = job['given'].get(cue_id) == self.by or (shown and shown.get(cue_id) in _says(job, facts))
                    newest[cue_id] = None if seen else facts
        return ({cue_id: facts for cue_id, facts in newest.items() if facts and 'payload' not in facts},
                [(item['of'], item['payload']) for item in requests if all(newest[cue_id] is item for cue_id in item['of'])])

    def _stopped_beside(self) -> list['TranslationJob']:
        return [job for job in _live.get(self.project_id, ()) if job is not self and job.done and job.owner == self.owner]

    def groups(self) -> list[list[str]]:
        """Captions whose review is still under way for a run that was stopped, request by request."""
        return [ids for job in self._stopped_beside() for ids in list(job.steps.values()) if ids]

    def await_step(self, key: str, stopped) -> bool:
        """Whether a run that was stopped had exactly this request of a later step under way. Waits for the answer."""
        others = [job for job in self._stopped_beside() if key in job.steps]
        while any(key in job.steps for job in others) and not stopped():
            time.sleep(.05)
        if others:
            self._read_earlier()
        return bool(others)

    def step(self, key: str, value: Mapping) -> None:
        """A later step of a refined run was answered. Kept as it came: its result shows only when all steps are through."""
        self._line('cache', items={key: value})

    # -- this run ---------------------------------------------------------------
    def _line(self, kind: str, **fields) -> bool:
        if not self.project_id:
            return False
        ok = False
        raw = (b'\n' if self.error else b'') + _raw(dict(t=kind, at=_now(), **fields))
        with self._lock:
            try:
                if self._stream is None:
                    self.where.mkdir(parents=True, exist_ok=True)
                    self._stream = open(self.path, 'ab')
                if self._stream.write(raw) != len(raw):
                    raise OSError("short journal write")
                self._stream.flush()
                os.fsync(self._stream.fileno())
                ok = True
            except (OSError, ValueError) as exc:
                self.error = type(exc).__name__ + ': ' + str(getattr(exc, 'strerror', '') or exc)[:200]
        if self.done:
            self.close()
        return ok

    def begin(self, *, captions: Mapping[str, str], **facts) -> None:
        self._header = dict(version=VERSION, job=self.id, project=self.project_id, revision=self.revision,
                            captions=dict(captions), **facts)
        if self.owner:
            self._header['owner'] = self.owner
        self._line('job', **self._header)

    def sent(self, facts: Mapping[str, Mapping]) -> int:
        """``facts``: what the answer to each caption will belong to, as ``checked`` keeps it."""
        paid = self.owner and self._header.get('provider') != 'local'
        if not paid:
            return self._record_intent(facts, False)
        # Publish a durable intent before a competing process can also win.
        # Never run the provider or wait for an answer under this lock.
        from ..storage.durable import locked
        with locked(self.where / (self.path.name.split('-', 1)[0] + '.dispatch')):
            for path in _files(self.project_id, self.where):
                if path == self.path or self._observed.get(path) == _state(path):
                    continue
                peer = read(path)
                if not peer['header'] or peer['damaged']:
                    self._unreadable = True
                    continue
                if peer['header'].get('project') != self.project_id or peer['header'].get('provider') == 'local':
                    continue
                for rows in [peer['answers'], *(item['of'] for item in peer['unchecked'].values())]:
                    for cid, row in rows.items():
                        self._unknown.add((cid, row.get('sha'), row.get('key')))
            return self._record_intent(facts, True)

    def _record_intent(self, facts, paid):
        if paid and (self._unreadable or any((cid, row.get('sha'), row.get('key')) in self._unknown
                                             for cid, row in facts.items())):
            self.error = '上次请求的结果或归属待核对，已阻止重复发送。'
            raise RuntimeError(self.error)
        if paid and (self.error or not self._header):
            raise RuntimeError('无法保存翻译请求，未发送。')
        with self._lock:
            self._seq += 1
            number = self._seq
            self.out[number] = dict(facts)
        if not self._line('sent', n=number, ids=list(facts), of=dict(facts)) and paid:
            self.over(number)
            self._line('failed', n=number, ids=list(facts), why='not dispatched')
            raise RuntimeError('无法保存翻译请求，未发送。')
        return number

    def back(self, number: int, payload: Any) -> None:
        try:
            json.dumps(payload)
        except (TypeError, ValueError):
            payload = str(payload)
        if self._line('back', n=number, payload=payload) or not self.owner:
            return
        # The original stream can be locked or torn. Publish a self-contained
        # recovery job with the original request facts, never a checked answer.
        facts = self.out.get(number)
        if not facts or not self._header:
            return
        rescue = self.path.with_name(self.path.stem + '-reply-' + uuid4().hex + '.jsonl')
        now = _now()
        data = b''.join((_raw(dict(t='job', at=now, **self._header)),
                         _raw(dict(t='sent', at=now, n=number, ids=list(facts), of=facts)),
                         _raw(dict(t='back', at=now, n=number, payload=payload))))
        staging = self.path.with_name(self.path.stem + '-reply-' + hashlib.sha256(data).hexdigest() + '.partial')
        try:
            with staging.open('xb') as stream:
                if stream.write(data) != len(data):
                    raise OSError('short recovery write')
                stream.flush()
                os.fsync(stream.fileno())
            staging.rename(rescue)
        except OSError:
            self.error = '翻译回覆未能写入，请保留当前工程。重新打开后需核对费用。'

    def checked(self, number: int, good: Mapping[str, Mapping], refused: Mapping[str, Mapping]) -> None:
        self.good.update({cue_id: row['sha'] for cue_id, row in good.items()})
        self._line('checked', n=number, good=dict(good), refused=dict(refused))

    def had(self, good: Mapping[str, Mapping]) -> None:
        """Answers that needed no request. This file holds them too, so the earlier one can go."""
        if good:
            self.checked(0, good, {})

    def uncertain(self, why):
        return bool(self.owner and self._header.get('provider') != 'local' and _uncertain_failure(why))

    def failed(self, number: int, ids: Iterable[str], why: str) -> None:
        from ..providers.provider_diagnostics import redact_diagnostics
        if self.uncertain(why):
            with self._lock:
                for cid, facts in self.out.get(number, {}).items():
                    self._unknown.add((cid, facts.get('sha'), facts.get('key')))
        self._line('failed', n=number, ids=list(ids), why=str(redact_diagnostics(str(why)))[:200])

    def over(self, request: int | str) -> None:
        """Nothing more comes of this request, or of this later step."""
        self.out.pop(request, None)
        self.steps.pop(request, None)

    def following(self, cache: MutableMapping | None) -> MutableMapping:
        return _Following({} if cache is None else cache, self)

    # -- what became of it ------------------------------------------------------
    def written(self, ids: Iterable[str], revision: Any = None) -> None:
        ids = list(ids)
        self.settled.update(ids)
        if ids:
            self._line('written', ids=ids, revision=revision, by=self.by)

    def left(self, reasons: Mapping[str, str]) -> None:
        """Not written: changed, removed, locked, worded by hand. ``settled`` is what the window makes no promise about."""
        self.settled.update(key for key, why in reasons.items() if why not in NOT_YET)
        if reasons:
            self._line('left', items=dict(reasons), by=self.by)

    def finish(self) -> None:
        self.done = True
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._stream is not None:
                try:
                    self._stream.close()
                except OSError:
                    self.error = '翻译记录无法关闭，请先核对保存结果。'
                finally:
                    self._stream = None

    def _clear_old(self) -> None:
        try:
            for path in _files(self.project_id, self.where):
                if time.time() - path.stat().st_mtime > KEEP_DAYS * 86400:
                    prior = read(path)
                    if (_belongs(prior, self.owner) and prior['header'].get('version') == VERSION and not prior['damaged']
                            and not prior['unchecked'] and not prior['answers'] and not prior['cache']):
                        _remove(path)
        except OSError:
            pass


def _remove(path: Path) -> None:
    _known.pop(path, None)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass                                            # another window reads it; the next save tries again


def _state(path: Path) -> tuple[int, int]:
    try:
        now = path.stat()
    except OSError:
        return 0, 0
    return now.st_mtime_ns, now.st_size


def _under_way(job: Mapping, done: set) -> bool:
    """A request of it may still be answered, by this program or another one, for a caption that needs the answer."""
    return any(item['payload'] is None and any((cue_id, facts.get('sha'), facts.get('key')) not in done
                                               for cue_id, facts in item['of'].items())
               for item in job['unchecked'].values()) and time.time() - _state(job['path'])[0] / 1e9 < UNDER_WAY


def project_saved(project) -> None:
    """The file of ``project`` holds everything the window showed; called once a save is confirmed.

    An answer is done with when the project was given it, or one that came later for the same words under the same
    rules, or when the recovered project shows what an earlier opening was given. A file without any other answer goes."""
    key = str(getattr(project, 'project_id', '') or '')
    if not _live.get(key):
        return
    by, files = opened_project(project), _files(key)
    owner = _owner(project)
    busy = {job.path for job in _live[key] if not job.done or job.out or job.steps}
    if _ended.get(key) == (by, busy, [(path, _state(path)) for path in files]):
        return                                          # nothing was translated since the last save
    from .subtitle_translation import read_records
    records = read_records(project)
    done, cached = set(), set()
    for path in reversed(files):
        job = read(path)
        if not job['header'] or job['header'].get('version', 0) > VERSION:
            continue                                    # held by another program, damaged or newer: not ours to judge
        if not _belongs(job, owner) or job['header'].get('project') != key or job['damaged']:
            continue
        cached |= job['cached']
        ends, waits = [], bool(set(job['cache']) - cached)
        for cue_id, facts in job['answers'].items():
            asked, given = (cue_id, facts.get('sha'), facts.get('key')), job['given'].get(cue_id)
            if given and (records.get(cue_id) or {}).get('text') in _says(job, facts):
                done.add(asked)
            if asked in done and (records.get(cue_id) or {}).get('text') in _says(job, facts):
                ends.append(cue_id)
            else:
                waits = True
        waits = waits or any((cue_id, facts.get('sha'), facts.get('key')) not in done for item in job['unchecked'].values()
                             if owner or item['payload'] is not None for cue_id, facts in item['of'].items())
        if path in busy:
            continue                                    # its run writes to it; the next save looks again
        if not waits and not _under_way(job, done):
            _remove(path)
        elif ends:
            _append(path, dict(t='saved', at=_now(), ids=ends))
    _live[key] = [job for job in _live[key] if not job.done or job.out or job.steps or job.path.exists()]
    _ended[key] = by, busy, [(path, _state(path)) for path in _files(key)]


def _left_for(path: Path, owner: str):
    """Cache only the small per-caption summary, never the answer bodies."""
    now = _state(path)
    if (known := _known.get(path)) is None or known[0] != (now, owner):
        job = read(path)
        if not _belongs(job, owner):
            return '', {}, {}
        if owner:
            _read_staged(job)
        pending = {cid: (row.get('sha'), 'verify' if item.get('payload') is not None else 'unknown')
                   for item in job['unchecked'].values() for cid, row in item['of'].items()}
        known = _known[path] = ((now, owner), str(job['header'].get('target') or ''),
                                {cue_id: (answer.get('sha'), job['given'].get(cue_id, ''))
                                 for cue_id, answer in job['answers'].items()}, pending)
    return known[1:]


def recovery_items(project, target: str) -> dict[str, list[str]]:
    """A display hint by owner, source and language. Dispatch also checks model and rules."""
    result = {'ready': [], 'verify': [], 'unknown': []}
    from .subtitle_translation import read_records, source_sha
    files = _files(str(getattr(project, 'project_id', '') or ''))
    if not files:
        return result
    from ..projects.document_read import read_records_only
    records, by, newest = read_records(project), opened_project(project), {}
    words = {cue.id: source_sha(cue.text) for cue in read_records_only(project)
             if not (records.get(cue.id) or {}).get('cleared')
             and not str((records.get(cue.id) or {}).get('text') or '').strip()}
    owner = _owner(project)
    for path in files:
        language, answers, pending = _left_for(path, owner)
        if language != target:
            continue
        for cid, (sha, state) in pending.items():
            if words.get(cid) == sha:
                newest[cid] = state
        for cid, (sha, given) in answers.items():
            if words.get(cid) == sha:
                newest[cid] = 'ready' if given != by else None
    for cid in words:
        if newest.get(cid):
            result[newest[cid]].append(cid)
    return result


def waiting(project, target: str) -> list[str]:
    return recovery_items(project, target)['ready']
