"""Full Studio uses a Rust writer. A Qt command supplies a reversible proposal.

Keep process handles out of project copies and frozen renderer DTOs. The
compatibility writer receives immutable content from the accepted Rust head.
"""
from __future__ import annotations

from ..system import studio_mode
from ..diagnostics.document_receipts import append as append_receipt
from dataclasses import replace
from copy import deepcopy
from datetime import datetime, timezone
import json
import atexit
from collections.abc import Mapping
import os
from pathlib import Path
import queue
import shutil
import tempfile
import time
import weakref
import threading
from uuid import uuid4

from . import request_log
from .save_ownership import access

_sessions = {}
_swept_homes = set()
ANCHOR = 'rust_anchor_v1'
RESTARTS, RESTART_WINDOW = 3, 120.        # a worker that keeps dying is reported, not started for ever
OUT_OF_REACH = '这一步的记录接不上现在的工程内容，回不去了。当前内容没有改动。'


def _abandon_ticket(directory, process):
    """A cancelled consumer can disappear while Rust still owns the folder."""
    path = Path(directory.name)
    def finished():
        return process.poll() is not None or (path / 'sha256').exists() or (path / 'error').exists()
    def cleanup():
        until = time.monotonic() + 90
        while not finished() and time.monotonic() < until:
            time.sleep(.02)
        directory.cleanup()
    if finished():
        directory.cleanup()
    else:
        threading.Thread(target=cleanup, daemon=True, name='studio-ticket-cleanup').start()


class FrozenTicket:
    """Single version across the process boundary, valid after the editor closes."""
    def __init__(self, session, *, storage=False, within=None):
        from .rust_native_commands import binary_only
        self._lock=threading.Lock()
        self._data=None
        self.received = False
        self._new_folder=session.ticket_folder
        # Retain the exact dictionary advertised to the worker. A later
        # background read may finish first and publish a different dictionary.
        self._binary = storage and binary_only()
        self._blocks = getattr(session, '_ticket_blocks', {}) if self._binary else {}
        if self._binary:
            self._cache_owner = weakref.ref(session)
        try:
            ack=session._send('studio_freeze', again=self._folder, path=self._folder()['path'], storage=storage,
                              **({'known_cues':list(self._blocks)} if self._blocks else {}),
                              **({'within': within} if within is not None else {}))
        except Exception as error:
            if within is not None and hasattr(self, '_directory'):
                # Only a definite try_send refusal guarantees no Rust writer
                # will publish a receipt. rmdir atomically requires emptiness.
                if type(error) is RuntimeError and error.args == ("snapshot queue full; retry after saving",):
                    try:
                        self._path.rmdir()
                    except OSError:
                        _abandon_ticket(self._directory, session.client.proc)
                    else:
                        self._directory.cleanup()
                else:
                    _abandon_ticket(self._directory, session.client.proc)
            raise
        # Read after the answer: asking can bring in a new worker with its own revisions.
        self.head=session.head
        self.revision=session.client.revision
        self._process=session.client.proc
        self._retire=weakref.finalize(self, _abandon_ticket, self._directory, self._process)
        self._retire.atexit=False
        self._verify(ack)

    def _folder(self):
        """A folder of its own for every try: a worker that died may have begun to write into the one before."""
        self._directory=self._new_folder()
        self._path=Path(self._directory.name)
        return dict(path=self._path)

    def _verify(self,response):
        if response['head']!=self.head or response['revision']!=self.revision:
            raise RuntimeError('Rust 固定版本与工程不匹配')

    def ready_for_qc(self, obsolete):
        """Skip deserializing a superseded QC ticket. Saves still read it.

        Wait for the writer to finish before relinquishing its directory.
        A stalled or failed writer takes the ordinary read/error path.
        """
        error = self._path / 'error'
        until = time.monotonic() + 90
        while self._data is None and self._ready() is None:
            if error.exists() or self._process.poll() is not None:
                return True
            if time.monotonic() >= until:
                raise TimeoutError('等待 Rust 质检快照超时')
            time.sleep(.005)
        return not obsolete()

    def _ready(self):
        """The worker's checksum once it is published, else None.

        Its name can appear while the worker still holds the handle that
        renamed it. Windows then refuses to open it: not ready, not broken.
        """
        try:
            digest = (self._path / 'sha256').read_text(encoding='ascii')
        except (FileNotFoundError, PermissionError):
            return None
        if len(digest) != 64 or any(ch not in '0123456789abcdef' for ch in digest):
            raise ValueError('Rust 快照摘要格式错误，保留上次恢复点')
        return digest

    def read(self):
        import orjson
        with self._lock:
            if self._data is not None:
                return self._data
            file=self._path/'revision.json'
            error=self._path/'error'
            limit=time.monotonic()+90
            while (digest := self._ready()) is None:
                if error.exists():
                    raise OSError(error.read_text(encoding='utf8') or 'Rust projection failed')
                if self._process.poll() is not None and self._ready() is None:
                    from ..studio.document_client import WorkerLost
                    raise WorkerLost('快照尚未完成时 Rust 进程退出，未写入工程')
                if time.monotonic()>=limit:
                    raise TimeoutError('等待 Rust 只读快照超时')
                time.sleep(.005)
            # No recovery fallback to local fields after we receive the
            # writer's answer, even if the receipt fails its checksum.
            self.received = True
            from hashlib import sha256
            raw=file.read_bytes()
            if sha256(raw).hexdigest()!=digest:
                raise RuntimeError('背景快照校验不符，已停止写入')
            if raw.startswith((b'2BYTET02', b'2BYTET03')):
                from .unified_storage import read_ticket
                status,payload=(read_ticket(raw, known=self._blocks) if raw.startswith(b'2BYTET03')
                                else read_ticket(raw))
            else:
                if self._binary:
                    raise ValueError('二进制保存未收到原生数据块，已停止写入')
                status,payload=orjson.loads(raw)
            self._verify(status)
            if self._binary and (owner := self._cache_owner()) is not None:
                from .rust_native_commands import remember_blocks
                remember_blocks(owner, payload['cues'])
                self._blocks = {}
            self._data=payload
            self._retire()
            return self._data


def _path_edges(graph, source, target, verifier=None):
    from ..studio.history_drawer_ui import _ancestors,readable
    graph=readable(graph)
    back=list(_ancestors(graph,source))
    forward=list(_ancestors(graph,target))
    targets=set(forward)
    common=next(k for k in back if k in targets)
    route=[]
    for ids,reverse in ((back[:back.index(common)],True),(reversed(forward[:forward.index(common)]),False)):
        for key in ids:
            node=graph['nodes'][key]
            if verifier is not None:
                verifier.verify_import(key, node)
            route.append(dict(node=key, parent=node['parent'], reverse=reverse,
                              delta=list(node['delta']), rust_fields_v1=node.get('rust_fields_v1') is True))
    return route


def _targets(project, records):
    """Stable identities for non-structural edits. Splices carry complete old rows."""
    from .document_read import read_records_only
    omitted = set()
    addresses = set()
    for record in records:
        path = record[0]
        if not path or path[0] not in ('cues', 'video_tracks', 'audio_tracks'):
            continue
        if len(path) < 3 or path[2] == 'id':
            omitted.add(path[0])
        else:
            addresses.add((path[0], path[1]))
    result = []
    with access(project):
        # At a single rank a multitrack tree searches for the start time across
        # every lane. For a large field edit, one ordered walk yields the same
        # rank -> ID mapping. Never substitute time order for retained file order.
        caption_ids = None
        if 'cues' not in omitted and len(addresses) >= 64:
            count = sum(group == 'cues' for group, _ in addresses)
            if count >= 64:
                from ..timeline.caption_interval_tree import CaptionTree
                tree = read_records_only(project)
                if (isinstance(tree, CaptionTree) and tree.original_order is None
                        and len(tree.lanes) > 1 and count * 200 >= len(tree)):
                    caption_ids = tuple(row.id for row in tree)
        for group, rank in sorted(addresses):
            if group in omitted:
                continue
            if group == 'cues' and caption_ids is not None:
                result.append([group, rank, caption_ids[rank]])
                continue
            rows = read_records_only(project) if group == 'cues' else getattr(project, group)
            # A managed tree can retain the old, unsorted file order.
            original = getattr(rows, 'original_order', None)
            key = (original[rank] if original is not None and rank < len(original)
                   else None if original is not None else rows[rank].id)
            result.append([group, rank, key])
    return result


def check_destination(path):
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1':
        if studio_mode.daily():
            target = Path(path).expanduser().absolute()
            if target.exists() and not studio_mode.editable(target):
                raise PermissionError('不能覆盖旧版工程，请另存 2.0 副本。')
            return
        folder = os.environ.get('TWOBYTE_UNIFIED_HOME')
        if not folder or not path or not Path(path).resolve().is_relative_to(Path(folder).resolve()):
            raise PermissionError('隔离试用只能保存到本次试用工程库')


def _encode(value):
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(type(value).__name__)


def _writer_number(value):
    """Only the legacy integer overflow path needs a second traversal.

    The reader preserves exact integer types. The document engine accepts
    i64, u64 and f64. A value outside the integer range may cross the
    boundary only if that projection has precisely the same numeric value.
    """
    if type(value) is int and not -(2 ** 63) <= value < 2 ** 64:
        try:
            projected = float(value)
        except OverflowError as exc:
            raise ValueError("工程包含无法精确保存的整数") from exc
        if projected != value:
            raise ValueError("工程包含无法精确保存的整数")
        return projected
    if isinstance(value, Mapping):
        return {k: _writer_number(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_writer_number(v) for v in value]
    return value


def encode_writer(value, option):
    import orjson
    try:
        return orjson.dumps(value, default=_encode, option=option)
    except TypeError as exc:
        if "Integer exceeds 64-bit range" not in str(exc):
            raise
    return orjson.dumps(_writer_number(value), default=_encode, option=option)


def _initial_bytes(project):
    """Serialize borrowed schema fields synchronously, without a second project.

    No live reference leaves access(). The journal travels separately, and
    an external archive is verified and encoded before opening the next.
    """
    import orjson
    from ..studio.history_drawer_ui import FIELDS, KEY
    from ..timeline.studio_edit_sequence import sequence_of
    from .document_read import FieldDirectory, read_fields, root_of, thawed_fields
    from .recognition_evidence_store import EvidenceDirectory, EvidenceRef, read_field
    from .studio_project import borrowed_record
    from .studio_revisions import FrozenBlob

    def encode(value):
        return encode_writer(value, orjson.OPT_NON_STR_KEYS | orjson.OPT_SERIALIZE_NUMPY)

    def bank(directory, history):
        # A ReadFields view can expose dict subclasses whose lookup is lazy;
        # their backing dict alone is not a serialization of the field.
        import marshal
        frozen = directory.frozen_map(history=history)
        data, other = {}, set()
        for key, item in frozen.items:
            if isinstance(item, FrozenBlob):
                data[key] = orjson.Fragment(encode(marshal.loads(item.data)))
            elif isinstance(item, EvidenceRef):
                data[key] = orjson.Fragment(encode(item.thaw()))
            else:
                other.add(key)
        if other:
            data.update(thawed_fields(frozen, only=other))
        return data

    def initial_field(name):
        if name == 'cues':
            root = root_of(project)
            if root is not None:
                return [row.to_dict() for row in root.tree]
        elif name == 'edit_sequence':
            return sequence_of(project).to_dict(borrow_lineage=True)
        elif name in ('studio_state', 'generation_metadata'):
            view = read_fields(project, name)
            if isinstance(getattr(view, 'directory', None), FieldDirectory):
                return bank(view.directory, history=name != 'studio_state')
            if name == 'studio_state':
                return {k: view[k] for k in view if k != KEY}
            if isinstance(view, EvidenceDirectory):
                data = dict(view.plain)
                for key, ref in view.attachments().items():
                    data[key] = orjson.Fragment(encode(ref.thaw()))
                return data
            return view
        elif name == 'asr_evidence':
            external = vars(project).get('_external_asr')
            if external:
                return orjson.Fragment(encode(read_field(*external)))
            return project.asr_evidence
        return borrowed_record(getattr(project, name))

    with access(project):
        state = {name: initial_field(name) for name in FIELDS if name != 'asr_evidence'}
        state['asr_evidence'] = initial_field('asr_evidence')
        state.update(schema_version=project.schema_version, project_id=project.project_id,
                     created_at=project.created_at, updated_at=project.updated_at)
        return encode(state)


def _settle_records(project):
    """Give old text-only translations their records before the writer takes the project over.

    The first edit used to make them on its way, beside its own step, and each kind of edit
    counted them in its own words: the writer and the editor then held two histories."""
    from ..studio.history_drawer_ui import _save, journal
    from ..subtitle_rules import subtitle_translation as st
    from ..timeline.managed_caption_fields import ensure_records, managed_root
    from .document_read import read_value
    with access(project):
        texts = read_value(project, 'generation_metadata', st.RENDER_KEY) or {}
        held = read_value(project, 'generation_metadata', st.RECORDS_KEY)
        if (st._valid_container(held) or not isinstance(texts, Mapping)
                or not any(str(text or '').strip() for text in texts.values())):
            return
        root = managed_root(project)
        if root is not None:
            ensure_records(project, root)
        else:
            st.migrate(project)
        graph = journal(project)
        if graph.get(ANCHOR) is not None or not graph['nodes']:
            return                          # an anchored history notes the difference itself
        records = [[['generation_metadata', st.RECORDS_KEY], [] if held is None else [held],
                    # A copy: the records are read by caption, and a plain walk over that view finds none.
                    [json.loads(json.dumps(deepcopy(read_value(project, 'generation_metadata', st.RECORDS_KEY)), default=_encode))]]]
        _save(project, _tidied(graph, uuid4().hex, records))


_PLACES = frozenset({'text', 'start_ms', 'source_in_ms', 'source_out_ms', 'timeline_in_ms'})


def _tidied(graph, node, records):
    from .edit_journal import compact_node
    step = dict(parent=graph['head'], time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                label='打开时自动整理', delta=records, star=False)
    return {**graph, 'nodes': {**graph['nodes'], node: compact_node(step)}, 'head': node}


def _anchor(head, content):
    if len(content) > 256*1024**2:
        return None
    import hashlib
    import zlib
    return dict(head=head, size=len(content), defaults_tracked=True, sha256=hashlib.sha256(content).hexdigest(),
                data=zlib.compress(content, 1).hex())


def attached(project):
    pair = _sessions.get(id(project))
    return pair[1] if pair and pair[0]() is project else None


def release(project, *, wait=True):
    """``wait=False``: a window that shows another project already does not wait for this writer to end."""
    value = _sessions.pop(id(project), None)
    if not value:
        return
    # A parked project can outlive its writer. Drop this binding before the
    # asynchronous close so that it can never clear a newly attached writer.
    owner = vars(project).get('_formal_owner')
    if getattr(owner, 'rust', None) is value[1]:
        owner.rust = None
    if wait:
        value[1].close()
    else:
        _close_aside(value[1])


_ending = set()             # threads that still have a writer to end and its folder to clear away


def _close_aside(session):
    thread = threading.Thread(target=session.close, name='studio-document-close')
    _ending.difference_update([ended for ended in _ending if not ended.is_alive()])
    thread.start()
    _ending.add(thread)


def wait_for_closed_writers():
    """The program is about to end its own process, which would cut these threads off half way."""
    while _ending:
        _ending.pop().join()


def bind(project):
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1':
        return None
    if not studio_mode.writer_home():
        raise RuntimeError('Rust Studio requires an isolated data root')
    if (old := attached(project)) is not None:
        return old
    return _register(project, Unified(project))


def bind_steps(project):
    """``bind`` for a window that is still opening the project: it goes on painting meanwhile.

    Starting the writer, handing it the whole content and packing the starting point took the UI
    thread 0.5-0.9 s. Nobody else holds a project that is not shown yet, so a thread can do it.
    Yields until it is done; a loading that is given up takes its writer with it."""
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1' or attached(project) is not None:
        return bind(project)
    if not studio_mode.writer_home():
        raise RuntimeError('Rust Studio requires an isolated data root')
    made, given_up = [], threading.Event()
    def discard():
        try:
            session = made.pop()            # one of the two threads gets it
        except IndexError:
            return
        if isinstance(session, Unified):
            session.close() if threading.current_thread() is thread else _close_aside(session)
    def work():
        try:
            made.append(Unified(project))
        except BaseException as error:      # noqa: BLE001 - raised again where it was asked for
            made.append(error)
        if given_up.is_set():
            discard()
    thread = threading.Thread(target=work, name='studio-document-bind', daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            yield
    except BaseException:
        _ending.add(thread)
        given_up.set()
        discard()
        raise
    session = made.pop()
    if isinstance(session, BaseException):
        raise session
    session.client.adopt()
    return _register(project, session)


def _register(project, session):
    key = id(project)
    def clean(ref):
        if (pair := _sessions.get(key)) and pair[0] is ref:
            _sessions.pop(key)[1].close()
    _sessions[key] = weakref.ref(project, clean), session
    owner=vars(project).get('_formal_owner')
    if owner is not None:
        owner.rust=session
    from ..diagnostics import write_trace
    if write_trace.ON:
        write_trace.start(project, session.dir.name)
    return session


def _tidy_home(log):
    """Once a program: the copies of programs that were killed, each as large as its project, and a trace that only grew."""
    try:
        if log.stat().st_size > 8 << 20:
            os.replace(log, log.with_suffix('.previous.jsonl'))
    except OSError:
        pass
    import psutil
    from itertools import chain
    for folder in chain(log.parent.glob('document-*-*'), log.parent.glob('studio-ticket-*-*')):
        prefix = 'document-' if folder.name.startswith('document-') else 'studio-ticket-'
        pid, _, suffix = folder.name[len(prefix):].partition('-')
        if not pid.isdigit() or not suffix or folder.is_symlink():
            continue
        try:
            # A number that is in use again belongs to a program that started after the copy was made.
            if pid.isdigit() and psutil.Process(int(pid)).create_time() <= folder.stat().st_mtime + 1:
                continue
        except psutil.NoSuchProcess:
            pass
        except (psutil.Error, OSError):
            continue
        shutil.rmtree(folder, ignore_errors=True)


class Unified:
    def __init__(self, project):
        from ..studio.document_client import DocumentClient
        from ..studio.history_drawer_ui import journal
        self.broken = False
        self._suspect = False
        self._restarts = []
        self.unmatched = ''         # why the saved steps do not lead to the saved content, when they do not
        self._project_ref=weakref.ref(project)
        self.project_id=project.project_id
        source=vars(project).get('_rust_delivery_path')
        if source:
            from hashlib import sha256
            self.delivery_scope=f'{self.project_id}/{sha256(source.encode()).hexdigest()}'
        else:
            self.delivery_scope=self.project_id
        home = studio_mode.writer_home()
        if home is None:
            raise RuntimeError('工程核心目录不可用')
        home.mkdir(parents=True, exist_ok=True)
        self.log = home/'rust-transactions.jsonl'
        if self.log not in _swept_homes:
            _swept_homes.add(self.log)
            threading.Thread(target=_tidy_home, args=(self.log,), daemon=True, name='studio-tidy').start()
        self.dir = tempfile.TemporaryDirectory(prefix=f'document-{os.getpid()}-', dir=self.log.parent, ignore_cleanup_errors=True)
        self._folders = queue.SimpleQueue()
        path=Path(self.dir.name)/'base.2byteproj'
        _settle_records(project)
        initial=_initial_bytes(project)
        with access(project):
            graph=journal(project)
            self.head=graph['head']
        path.write_bytes(initial)
        restoring=graph.get(ANCHOR) is not None
        self.anchor=graph[ANCHOR] if restoring else None
        packed=[]
        packing=None if restoring else threading.Thread(target=lambda: packed.append(_anchor(self.head, initial)),
                                                        name='studio-anchor', daemon=True)
        if packing is not None:
            packing.start()                 # while the writer reads the same content
        self.checked_tracks={}
        self.metrics=[]
        self._unlisted=set()
        self.client=DocumentClient(path)
        atexit.register(self.close)
        try:
            ready = self._send('studio_bind',head=self.head)
            self.field_intents = ready.get('field_intents_v1') is True
            if packing is not None:
                packing.join()
                self.anchor=packed.pop()
            if restoring:
                graph=self._restore(project, graph, initial)
            del initial
            from .unified_projection import ProjectionVerifier
            self._verifier=ProjectionVerifier(self.anchor, graph)
            self.reconcile()
        except BaseException:
            self.close()
            raise

    def _restore(self, project, graph, initial):
        """The saved content always opens. Its history comes along as far as it leads there.

        Opening tidies a project, and older versions wrote parts of it beside the history. The steps
        still replay then, and one more step holds the difference. Where they do not replay, the
        content is a new starting point: the steps stay in the list, but no longer lead back."""
        from ..studio.history_drawer_ui import _save
        node=uuid4().hex
        try:
            result=self._send('studio_restore',anchor=self.anchor,tidy=node,
                              path_edges=_path_edges(graph,self.anchor['head'],self.head))
        except (RuntimeError,ValueError,KeyError,IndexError,TypeError) as error:
            if self.client._failed:
                raise
            self.note('compatibility',reason='history_restarted',error=str(error))
            self.unmatched=str(error) or type(error).__name__
            self.anchor=_anchor(self.head,initial)
            graph={key:value for key,value in graph.items() if key!=ANCHOR}
            if self.anchor is not None:
                graph[ANCHOR]=self.anchor
        else:
            if not result.get('tidied'):
                return graph
            self.note('compatibility',reason='history_tidied',records=len(result['tidied']))
            # No opening tidies these. The file was changed outside the program, or is damaged.
            moved=[path for path in (row[0] for row in result['tidied'])
                   if path[0] in ('cues','video_tracks','audio_tracks') and path[-1] in _PLACES]
            if moved:
                self.unmatched='the history leads to other values of '+', '.join('/'.join(map(str,path)) for path in moved[:5])
            graph=_tidied(graph,node,result['tidied'])
        with access(project):
            return _save(project,graph)

    @property
    def lost(self):
        """No worker holds the project, and none could be started: nothing can be accepted or saved now."""
        return self.broken or self.client.lost

    def distrust(self):
        """Rust accepted a step that the window could not show, and could not take it back.

        The next request starts a worker from the steps the window did publish."""
        from ..studio.history_drawer_ui import journal
        self._suspect = True
        self.client.abandon()
        project = self._project_ref()
        with access(project):
            self.head = journal(project)['head']

    def _restart(self):
        """A new worker from the steps the lost one had accepted, never from what the window happens to show.

        A step is accepted once it is in the published history. One that was on its way is not in there: nobody
        was told that it succeeded, and it can be sent again."""
        from ..studio.document_client import DocumentClient, WorkerLost
        from ..studio.history_drawer_ui import journal
        from .unified_projection import ProjectionVerifier
        started=time.perf_counter()
        project=self._project_ref()
        self._restarts=[at for at in self._restarts if time.monotonic()-at<RESTART_WINDOW]
        if project is None or self.anchor is None or len(self._restarts)>=RESTARTS:
            raise WorkerLost('剪辑核心已中断，暂时不能编辑或保存。画面上的内容会写入恢复点。')
        self._restarts.append(time.monotonic())
        self.client.abandon()
        try:
            self.client.path.unlink(missing_ok=True)
        except OSError:
            pass                                    # the folder goes with the session
        path=Path(self.dir.name)/f'restart-{uuid4().hex}.2byteproj'
        path.write_bytes(_initial_bytes(project))
        with access(project):
            graph=journal(project)
        head=graph['head']
        try:
            client=DocumentClient(path)
            try:
                ready = client.request('studio_bind',head=head)
                self.field_intents = ready.get('field_intents_v1') is True
                result=client.request('studio_restore',anchor=self.anchor,accepted=True,
                                      path_edges=_path_edges(graph,self.anchor['head'],head))
            except BaseException:
                client.abandon()
                raise
        except (OSError,RuntimeError) as error:
            self.note('worker_lost',error=str(error))
            raise WorkerLost('剪辑核心已中断，暂时不能编辑或保存。画面上的内容会写入恢复点。') from error
        self.client, self.head = client, head
        self._verifier=ProjectionVerifier(self.anchor, graph)
        self._last_binary=self._last_storage=self._last_frozen=lambda: None
        self.playback_revision=getattr(getattr(project, '_studio_state_runtime', None), 'playback_revision', 0)
        beyond=result.get('unpublished')
        self.broken=self._suspect and bool(beyond)
        self._suspect=False
        elapsed=round((time.perf_counter()-started)*1000,1)
        self.note('worker_restarted',unpublished=beyond,elapsed_ms=elapsed)
        from ..diagnostics.event_log import emit
        emit('project.worker_restarted',module=__name__,level='WARNING',elapsed_ms=elapsed,
             unpublished=(beyond or {}).get('count',0),recent=len(self._restarts))
        if self.broken:
            raise RuntimeError('文件版本不一致，请重新载入副本')

    def close(self):
        atexit.unregister(self.close)
        self.client.close()
        self.dir.cleanup()
        folders=self._folders                       # not ``self``: a closed writer must not live on in that thread
        def drop():
            while not folders.empty():
                folders.get_nowait().cleanup()
        request_log.run(drop)

    def note(self,op,**payload):
        if not os.getenv('TWOBYTE_STUDIO_TRACE') and op not in ('compatibility','worker_restarted','worker_lost'):
            return
        append_receipt(self.log, json.dumps(dict(op=op, head=self.head, revision=self.client.revision,
                                                 **payload), ensure_ascii=False)+'\n')

    def _send(self, op, *, again=None, **data):
        """``again``: what is different when the question goes to a new worker."""
        if self.broken:
            raise RuntimeError('文件版本不一致，请重新载入副本')
        from ..studio.document_client import WorkerLost
        t=time.perf_counter()
        candidate = hint = None
        if op in ('studio_native', 'studio_checkout'):
            from .accepted_caption_order import prepare
            candidate, hint = prepare(self, op, data)
        try:
            if hint is not None:
                result = self.client.request(op, known_order=hint, **data)
            else:
                result = self.client.request(op, **data)
        except WorkerLost:
            candidate = None  # never advertise a pin across a worker restart
            if op in ('studio_bind','studio_restore') or (op == 'studio_freeze' and data.get('within') is not None):
                raise
            self._restart()
            if op=='studio_checkout' and self.head==data['target']:
                return dict(head=self.head)         # taking a step back that the new worker never had
            result=self.client.request(op, **{**data, **(again() if again else {})})
        if candidate is not None:
            patch = result.get('patch') or {}
            if (patch.get('op') == 'ripple' and not patch.get('reverse')
                    and result.get('revision') == self.client.revision
                    and candidate.matches(self._project_ref(), self.client, self.head,
                                          result.get('head'), self.client.revision)):
                self.client._accepted_order = candidate
        if op=='studio_snapshot':
            result['delivery_scope']=self.delivery_scope
        if op not in ('studio_snapshot','studio_projection','studio_plan','playback'):
            self.head=result['head']
            self.playback_revision=getattr(getattr(self._project_ref(), '_studio_state_runtime', None), 'playback_revision', 0)
        receipt={k:result[k] for k in ('core_us','live_bytes','history_bytes','rust_fields_v1') if k in result}
        patch=result.get('patch') or {}
        receipt.update(self.client.transport_stats)
        receipt.update(boundary_rows=len(patch.get('rows',())),shifted=patch.get('shifted',0),
                       intent=data.get('command',{}).get('op') or data.get('field_intent',{}).get('kind'),
                       wire_bytes=len(result.get('wire','')))
        self.last_receipt=receipt
        append_receipt(self.log, json.dumps(dict(op=op,head=self.head,pid=self.client.proc.pid,
            revision=self.client.revision,records=len(result.get('accepted_delta',data.get('delta',[]))),
            elapsed_ms=round((time.perf_counter()-t)*1000,3),**receipt))+'\n')
        return result

    def commit(self,parent,target,records,decision=None):
        if self.head!=parent:
            raise RuntimeError('Studio head changed')
        from .rust_native_commands import FieldIntent
        token=getattr(self,'_publishing_token',None)
        try:
            if isinstance(records, FieldIntent):
                if not token or decision is not None or not self.field_intents:
                    raise RuntimeError('当前工程无法接受这次局部编辑')
                return self._send('studio_edit', parent=parent, target=target, publish_token=token,
                                  field_intent=records.body)
            delta=records if isinstance(records,list) else list(records)
            return self._send('apply_listen_decision' if decision else 'studio_edit',
                              **({'publish_token':token} if token else {}),
                              parent=parent,target=target,delta=delta,decision=decision,
                              targets=_targets(self._project_ref(),delta))
        except RuntimeError as error:
            if self.client._failed or self.broken or not str(error).startswith('locked '):
                raise
            self.note('compatibility',reason='locked',error=str(error))
            raise RuntimeError('字幕或轨道已锁定，未修改。') from error

    def abort_projection(self, target, parent, token):
        if self.head != target:
            raise RuntimeError('拒绝撤回非当前版本')
        return self._send('studio_checkout',parent=target,target=parent,discard_unpublished=token)

    def checkout(self, target):
        if self.head != target:
            try:
                result=self._send('studio_checkout',parent=self.head,target=target)
            except RuntimeError as exc:
                if 'outside current Rust history' not in str(exc):
                    raise
                from ..studio.history_drawer_ui import journal
                route=_path_edges(journal(self._project_ref()),self.head,target,self._verifier)
                try:
                    result=self._send('studio_checkout',parent=self.head,target=target,route=route)
                except RuntimeError as error:
                    if self.client._failed or self.broken:
                        raise
                    self.note('compatibility',reason='step_out_of_reach',error=str(error))
                    raise RuntimeError(OUT_OF_REACH) from error
            from ..diagnostics.native_ownership import record_write
            record_write(self, 'checkout')
            self.reconcile()
            return result

    def reconcile(self):
        try:
            from ..glossary.listen_outbox import reconcile,has_entries
        except ModuleNotFoundError:
            return
        if has_entries(self.delivery_scope):
            reconcile(self._send('studio_snapshot'))

    def ticket_folder(self):
        """One made ahead, and the next are made where nobody waits: on a busy disk that took 0.4 s and more."""
        folders,home=self._folders,self.log.parent
        def make():
            return tempfile.TemporaryDirectory(prefix=f'studio-ticket-{os.getpid()}-',dir=home, ignore_cleanup_errors=True)
        def refill():
            while folders.qsize()<3:
                folders.put(make())
        folder=None
        while folder is None:
            try:
                folder=folders.get_nowait()
                if not os.path.isdir(folder.name):      # something that tidies up took it: it was empty
                    folder=None
            except queue.Empty:
                folder=make()
        request_log.run(refill)
        return folder

    def freeze(self, *, storage=False, within=None):
        from .rust_native_commands import binary_only
        key = ('_last_binary' if binary_only() else '_last_storage') if storage else '_last_frozen'
        previous=getattr(self,key,lambda:None)()
        if previous and previous.revision==self.client.revision and previous.head==self.head and not self.broken:
            return previous
        ticket=FrozenTicket(self, storage=storage, within=within)
        setattr(self, key, weakref.ref(ticket))
        return ticket

    def pin(self, revision, *, root=None, rust_tracks=False, expected_head=None, writes=False):
        """``writes``: a save follows and takes the caption receipts this check has read."""
        from .studio_revisions import RenderCueDTO, FrozenBlob, thaw_json
        from .studio_project import StudioCue
        from ..timeline.caption_interval_tree import CaptionTree
        from ..studio.history_drawer_ui import _whole
        if rust_tracks and (root is None or revision.content_token is None
                            or not isinstance(revision.cues, CaptionTree)):
            raise RuntimeError('缺少固定的 Rust 工程版本，已停止保存')
        if root is None:
            root=self._send('studio_projection')
        self._verifier.check(revision, root, self.head if expected_head is None else expected_head)
        if not writes:
            self._verifier.take_captions(None)
        for name in self._verifier.unlisted - self._unlisted:
            # Kept and saved. It belongs in project_fields.json all the same.
            self._unlisted.add(name)
            self.note('compatibility', reason='unclassified', key=name)
        if revision.media.to_dict()!=root['media']:
            from .unified_background import UnpublishedMedia
            changed=[key for key,value in revision.media.to_dict().items() if root['media'].get(key)!=value]
            self.note('bypass', field='media', keys=changed)
            raise UnpublishedMedia('素材来源与 Rust 不一致，已停止保存 ('+', '.join(changed)+')')
        if (thaw_json(revision.render_settings)!=root['render_settings']
                or list(revision.glossary_ids)!=root['glossary_ids']):
            raise RuntimeError('渲染设置或词库与 Rust 版本不一致，已停止保存')
        fields={}
        same = self._verifier.check_cues(revision.cues, root['cues'])
        from .unified_storage import CueBlocks
        if not (same and (isinstance(revision.cues, CaptionTree) and revision.content_token is not None
                          or writes and isinstance(root['cues'], CueBlocks) and isinstance(revision.cues, tuple))):
            fields['cues']=tuple(RenderCueDTO.capture(StudioCue(**row)) for row in root['cues'])
        for name in ('styles','speakers'):
            rows=_whole([r.to_dict() for r in getattr(revision,name)],name)
            if rows!=_whole(root[name],name):
                raise RuntimeError(f'{name} 与 Rust 不一致，已停止保存')
        for name in ('effects','style_recipes'):
            if thaw_json(getattr(revision,name))!=root[name]:
                raise RuntimeError(f'{name} 与 Rust 不一致，已停止保存')
        for name in ('video_tracks','audio_tracks','av_track_groups','media_pool','edit_sequence'):
            payload=root[name]
            # BackgroundRevision already checked the bytes of exposed rows.
            # Only the pinned Rust fields are used to produce the save.
            from_ticket = rust_tracks and name in ('video_tracks', 'audio_tracks', 'edit_sequence')
            if from_ticket:
                from .studio_revisions import DeferredJSON
                if isinstance(payload, DeferredJSON):
                    fields[name] = payload
                    continue
            elif name in ('video_tracks', 'audio_tracks', 'edit_sequence'):
                from .studio_revisions import DeferredJSON
                if isinstance(payload, DeferredJSON):
                    payload = payload.thaw()
            held = None if from_ticket else thaw_json(getattr(revision,name))
            if name == 'media_pool':
                # What a probe or a missing disk says about a file is the editor's to note.
                from . import project_fields
                accepted = project_fields.with_observed_media(payload, held)
                if [project_fields.formal_media(row) for row in held] == [
                        project_fields.formal_media(row) for row in payload]:
                    payload = held = accepted
            if not from_ticket and _whole(held,name)!=_whole(payload,name):
                from .unified_background import UnpublishedMedia
                raise UnpublishedMedia(f'{name} 投影与 Rust 不一致，已停止保存')
            fields[name]=FrozenBlob.capture(payload)
        return replace(revision,**fields)


def pin(project, revision):
    session=attached(project)
    return session.pin(revision) if session else revision


def verify_export(project):
    session=attached(project)
    if session:
        from .studio_save import _capture_projection
        from types import SimpleNamespace
        session.pin(_capture_projection(SimpleNamespace(),project,session.client.revision))
