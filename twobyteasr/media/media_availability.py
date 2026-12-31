"""Bounded media checks. Filesystem access stays in a disposable worker.

Availability is runtime state, separate from the user's clip/track edits.
The persisted offline flag is refreshed rather than trusted after reopening.
"""
from __future__ import annotations

import multiprocessing
import os
import threading
import time

# A reusable worker exits by itself after this long without requests, so a
# hidden Studio does not keep an extra interpreter alive.
_WORKER_IDLE_SECONDS = 60.0
# A new worker says when its interpreter is up. Only then does a file's own
# time limit start: a slow start is not a slow file (2026-12-08, an export
# failed because the checker took 8 s to start against a 6 s limit).
_WORKER_START_SECONDS = 20.0
_READY = 'ready'


def probe_due(previous, now=None):
    """Memory-only policy; a foreground event never wakes a disk."""
    return (time.monotonic() if now is None else now) >= float(previous.get('next_probe_monotonic', 0))


def record_probe(result, previous, *, started, now=None):
    now = time.monotonic() if now is None else now
    failures = 0 if result['status'] == 'available' else int(previous.get('failures', 0)) + 1
    delay = 15. if not failures else (3., 10., 30.)[min(failures-1, 2)]
    return dict(result, checked_monotonic=now, next_probe_monotonic=now+delay,
                failures=failures, probe_count=int(previous.get('probe_count', 0))+1,
                last_verified_identity=(result.get('identity') if result['status']=='available'
                    else previous.get('identity') or previous.get('last_verified_identity')),
                probe_elapsed_ms=round((now-started)*1000, 2))


def availability_identity(result):
    """Only a usable-file transition invalidates decoder/render state."""
    return (result.get('status') == 'available' or bool(result.get('verified_available')),
            result.get('signature'), result.get('identity'))


def playback_identity_changed(previous, current):
    """Whether a new availability result must rebuild decoder/render state.

    Opening a project only stats its files (no stream identity). The first
    periodic decode probe ~15 s later then adds the identity of the very same
    file. That is a verification, not a change: treating it as one reset the
    active preview binding and re-seeked the player mid-piece once per open
    (2026-11-27). A file that was usable and keeps its signature is unchanged
    when its identity was simply not known before.
    """
    if (previous.get('file_revision') and current.get('file_revision')
            and previous['file_revision'] != current['file_revision']):
        return True
    before, after = availability_identity(previous), availability_identity(current)
    if before == after:
        return False
    return not (before[0] and after[0] and before[1] is not None and before[1] == after[1]
                and before[2] is None)


# One short opportunity per entire project, never a delay per clip. Any
# remaining confirmations stay unavailable until the normal background poll.
_OPEN_IDENTITY_WINDOW = .25


def stat_sources_in_reader(sources, *, cancel_check=lambda: False, bindings=()):
    """Read the opening snapshot on the reader thread, before any canvas loads."""
    if cancel_check and cancel_check():
        return {}
    known = {a.canonical_source for a in bindings if _stream_fingerprint(getattr(a, 'fingerprint', ''))}
    prior = recent_results(known, decode=True)
    # A sleeping volume can outlive Python thread cancellation. All volume
    # access stays with the disposable worker, which can actually be reaped.
    rows = probe_sources(sources, timeout=6., cancel_check=cancel_check)
    if not known:
        return rows

    pending = []
    rows = dict(rows)
    for path, row in rows.items():
        if path not in known or row.get('status') != 'available' or row.get('identity'):
            continue
        earlier = prior.get(path, {})
        if (earlier.get('identity') and earlier.get('file_revision')
                and earlier['file_revision'] == row.get('file_revision')
                and earlier.get('signature') == row.get('signature')):
            # A fresh version check authorizes reuse of the decoded facts.
            # apply_availability still compares them to this project's take.
            rows[path] = dict(row, identity=earlier['identity'], last_verified_identity=earlier['identity'])
            continue
        rows[path] = _pending_reconnect(row)
        pending.append(path)
    if not pending or threading.current_thread() is threading.main_thread():
        return rows

    # A remount can precede the first device event. Never release a take on
    # the strength of a stat. The editor can open before a slow probe finishes.
    deadline = time.monotonic() + _OPEN_IDENTITY_WINDOW

    def retired():
        return (cancel_check and cancel_check()) or time.monotonic() >= deadline

    for path in pending:
        if retired():
            break
        try:
            checked = probe_sources([path], decode=True, timeout=6., cancel_check=retired).get(path, {})
        except InterruptedError:
            break
        if (checked.get('status') == 'available' and checked.get('identity')
                or checked.get('status') in {'missing', 'offline', 'unreadable', 'decode_failed'}):
            rows[path] = checked
    return {} if cancel_check and cancel_check() else rows


def _require_readable_byte(source):
    with open(source, 'rb') as stream:
        if not stream.read(1):
            raise EOFError('素材读取中断，未读到数据')


def _probe_worker(connection, idle_seconds=None):
    try:
        connection.send(_READY)
        while True:
            if idle_seconds is not None and not connection.poll(idle_seconds):
                return
            request = connection.recv()
            if request is None:
                return
            source, decode, previous = request
            # Only inherited owned-profile audits may delay a disposable reader.
            if os.environ.get('TWOBYTEASR_TEST_ROOT') and os.environ.get('TWOBYTEASR_TEST_MEDIA_DELAY'):
                time.sleep(min(5.,max(0.,float(os.environ['TWOBYTEASR_TEST_MEDIA_DELAY']))))
            result = {'path': source, 'status': 'available', 'reason': ''}
            started=time.monotonic()
            try:
                stat = os.stat(source)
                _require_readable_byte(source)
                from ..system.cache_identity import file_revision
                result['signature'] = [stat.st_size, stat.st_mtime_ns]
                result['file_revision'] = file_revision(source)
                same = (previous.get('signature') == result['signature']
                        and previous.get('file_revision') == result['file_revision'])
                result['path_probe_ms']=round((time.monotonic()-started)*1000,2)
                if decode and same and previous.get('identity'):
                    result['identity'] = previous['identity']
                    result['ffprobe_count']=0
                elif decode:
                    from ..studio.studio_helpers import probe_media_identity
                    try:
                        identity = dict(probe_media_identity(source))
                    except FileNotFoundError:
                        # ffprobe and the media can both raise FileNotFoundError.
                        # Recheck the file before marking it as unavailable.
                        current = os.stat(source)
                        _require_readable_byte(source)
                        result['signature'] = [current.st_size, current.st_mtime_ns]
                        result.update(status='probe_unavailable', reason='素材可读，媒体探测工具不可用',
                                      verified_available=True)
                        if same and file_revision(source) == result['file_revision']:
                            result['identity'] = previous.get('identity')
                    else:
                        if not identity.get('has_video') and not identity.get('has_audio'):
                            raise ValueError('没有可解码的音频或视频流')
                        if file_revision(source) != result['file_revision']:
                            raise OSError('探测期间素材已改变')
                        result['identity'] = identity
                        result['ffprobe_count'] = 1
                    result['decode_probe_ms']=round((time.monotonic()-started)*1000-result['path_probe_ms'],2)
            except FileNotFoundError:
                drive=os.path.splitdrive(source)[0]
                offline=bool(drive and not os.path.isdir(drive+os.sep))
                result.update(status='offline' if offline else 'missing',
                              reason='素材所在设备离线或盘符不可用' if offline else '文件不存在')
            except EOFError as exc:
                result.update(status='unreadable', reason=str(exc))
            except PermissionError:
                result.update(status='unreadable', reason='文件存在但没有读取权限')
            except OSError as exc:
                result.update(status='unavailable', reason=f'位置不可用或读取失败（{exc.winerror if hasattr(exc, "winerror") else exc.errno}）')
            except Exception as exc:
                result.update(status='decode_failed', reason=f'解码失败或格式不支持：{type(exc).__name__}')
            connection.send(result)
    except (EOFError, BrokenPipeError, OSError):
        pass
    finally:
        connection.close()


class _ProbeProcess:
    """One spawned probe worker. Killed (never reused) after any timeout,
    cancellation or protocol error, so a late reply cannot reach a new caller."""

    def __init__(self, idle_seconds=None):
        from ..system.windows_ipc import process_pipe
        context = multiprocessing.get_context('spawn')
        self.connection, child = process_pipe(context)
        self.process = context.Process(target=_probe_worker, args=(child, idle_seconds), daemon=True)
        self.process.start()
        child.close()
        self.ready = False

    def alive(self):
        return self.process is not None and self.process.is_alive()

    def close(self, *, graceful=False):
        connection, process = self.connection, self.process
        self.connection = self.process = None
        if connection is not None and process is not None and graceful and process.is_alive():
            try:
                connection.send(None)
                process.join(timeout=.3)
            except (BrokenPipeError, OSError):
                pass
        if connection is not None:
            connection.close()
        if process is not None:
            if process.is_alive():
                # This worker may own an ffprobe child. Reap only this tree.
                import psutil
                try:
                    children = psutil.Process(process.pid).children(recursive=True)
                except psutil.Error:
                    children = []
                for child in reversed(children):
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
                process.kill()
            process.join(timeout=1)
            try:
                process.close()
            except ValueError:
                # Killed but not gone within the second (busy machine). The
                # caller's result must not be replaced by this error; the
                # handle is released when the object is collected.
                pass


# Studio checks media every few seconds. Spawning a fresh interpreter for each
# check cost ~0.15-0.3 s CPU every 3 s, so one idle-bounded worker is reused.
_SHARED_LOCK = threading.Lock()
_shared_worker = None

# The last usable answer per file in this process. An export that starts right
# after Studio's own check reuses it instead of starting the checker again.
_RECENT_LIMIT = 256
_RECENT_LOCK = threading.Lock()
_recent = {}


def recent_results(sources, *, decode=False):
    """What this process last learned about these files, for ``previous=``.

    Metadata is a hint. Before reusing it for a decode the reader checks
    the file version, saving a second media probe when it still matches.
    With ``decode`` only answers that include the media identity count: a
    check that merely found the file does not stand in for reading it.
    """
    with _RECENT_LOCK:
        return {source: dict(_recent[source]) for source in (str(p) for p in sources if p)
                if source in _recent and (not decode or _recent[source].get('identity'))}


def forget_recent(paths):
    """A device notification retires cached export preflight without touching the drive."""
    with _RECENT_LOCK:
        for path in paths:
            _recent.pop(str(path), None)


def _remember(result):
    with _RECENT_LOCK:
        _recent.pop(result['path'], None)
        if result['status'] == 'available':
            _recent[result['path']] = result
            while len(_recent) > _RECENT_LIMIT:
                del _recent[next(iter(_recent))]


def _shared_probe_process():
    global _shared_worker
    if _shared_worker is None or not _shared_worker.alive():
        if _shared_worker is not None:
            _shared_worker.close()
        _shared_worker = _ProbeProcess(_WORKER_IDLE_SECONDS)
    return _shared_worker


def _discard_shared_probe_process():
    global _shared_worker
    if _shared_worker is not None:
        _shared_worker.close()
        _shared_worker = None


def shutdown_probe_worker():
    """Stop the reusable worker (application exit or tests)."""
    with _SHARED_LOCK:
        global _shared_worker
        if _shared_worker is not None:
            _shared_worker.close(graceful=True)
            _shared_worker = None


def probe_sources(sources, *, timeout=3.0, cancel_check=None, decode=False, previous=None, require_current=False):
    """Call on a background thread. Never wait indefinitely on a remote path."""
    # Coalesce all callers through the one disposable reader. Contention is
    # cancellable; it must not create another process waking the same drive.
    while not _SHARED_LOCK.acquire(timeout=.05):
        if cancel_check and cancel_check():
            raise InterruptedError('媒体探测已取消')
    shared = True
    worker = None
    results = {}
    clean = False

    def discard():
        nonlocal worker
        if shared:
            _discard_shared_probe_process()
        elif worker is not None:
            worker.close()
        worker = None

    def acquire():
        nonlocal worker
        if worker is None:
            worker = _shared_probe_process() if shared else _ProbeProcess()
        return worker

    try:
        for source in dict.fromkeys(str(p) for p in sources if p):
            if cancel_check and cancel_check():
                raise InterruptedError('媒体探测已取消')
            prior = (previous or {}).get(source, {})
            # The polling interval controls scheduling, not permission to
            # reuse a positive media verdict for a requested decode. Ask the
            # disposable reader to check the version even inside the window.
            # With a matching version it still avoids a second FFprobe.
            # Old status-only observations can still throttle non-authoritative
            # polling. They must never authorize export. Real decoded results
            # always carry a revision so even direct readers recheck them.
            verify = require_current or (decode and prior.get("status") == "available"
                                         and prior.get("file_revision"))
            if prior and not verify and not probe_due(prior):
                results[source] = prior
                continue
            started = time.monotonic()
            request = (source, decode, prior)
            source_timeout = min(30., float(timeout) * 2**min(int(prior.get('failures', 0)), 3))
            # A reused worker may exit on its idle limit just as a request
            # arrives. That is not a media failure: retry once on a new one.
            retries = 1 if shared else 0
            while True:
                try:
                    acquire().connection.send(request)
                except (BrokenPipeError, EOFError, OSError):
                    discard()
                    if retries:
                        retries -= 1
                        continue
                    results[source] = dict(path=source, status='probe_failed', reason='媒体探测进程退出')
                    break
                deadline = time.monotonic() + (source_timeout if worker.ready else _WORKER_START_SECONDS)
                reply = None
                while True:
                    if cancel_check and cancel_check():
                        raise InterruptedError('媒体探测已取消')
                    if worker.connection.poll(.025):
                        try:
                            reply = worker.connection.recv()
                        except EOFError:
                            reply = 'eof'
                            break
                        if reply == _READY:
                            worker.ready = True
                            deadline = time.monotonic() + source_timeout
                            continue
                        break
                    if time.monotonic() >= deadline:
                        reply = 'timeout' if worker.ready else 'not_started'
                        break
                if isinstance(reply, dict) and reply.get('path') == source:
                    results[source] = reply
                    break
                discard()
                if reply in ('timeout', 'not_started'):
                    results[source] = dict(path=source, status='slow',
                        reason='素材读取较慢，尚未确认缺失' if reply == 'timeout' else '素材检查程序启动较慢，尚未确认素材状态',
                        verified_available=bool(prior.get('status')=='available' or prior.get('verified_available')),
                        signature=prior.get('signature'), identity=prior.get('identity'),
                        file_revision=prior.get('file_revision'),
                        probe_timeout_seconds=source_timeout)
                    break
                if reply == 'eof' and retries:
                    retries -= 1
                    continue
                results[source] = dict(path=source, status='probe_failed', reason='媒体探测进程退出')
                break
            results[source] = record_probe(results[source], prior, started=started)
            if cancel_check and cancel_check():
                raise InterruptedError('媒体探测已取消')
            _remember(results[source])
        clean = True
        return results
    finally:
        if shared:
            if not clean:
                # Cancelled or failed mid-request: the worker may still answer.
                _discard_shared_probe_process()
            _SHARED_LOCK.release()
        elif worker is not None:
            worker.close(graceful=clean)


def recheck_selection(selected, cancel, probe=probe_sources):
    """Recheck the exact answers shown to a user after a modal confirmation."""
    answers = probe([row['path'] for row in selected], decode=True, timeout=6, cancel_check=cancel)
    for original in selected:
        fresh = answers.get(original['path'], {})
        if fresh.get('status') != 'available' or any(
                original.get(key) != fresh.get(key) for key in ('path', 'signature', 'identity', 'file_revision')):
            raise ValueError('确认期间素材已变化或离线，请重新定位')


# A saved checkpoint may predate a loss already observed in this process.
# Retain only a refusal for the existing path-dependent stream fingerprint.
# No media, successful verdict or private path is stored here.
_interrupted_bindings = set()


def _stream_fingerprint(value):
    return isinstance(value, str) and len(value) == 20 and all(c in '0123456789abcdef' for c in value)


def _observe_binding(asset, result):
    expected = getattr(asset, 'fingerprint', '')
    if not _stream_fingerprint(expected):
        return
    with _RECENT_LOCK:
        if asset.offline:
            _interrupted_bindings.add(expected)
        elif result.get('status') == 'available' and result.get('identity'):
            # Only a confirmed project binding can retire this refusal.
            _interrupted_bindings.discard(expected)


def _pending_reconnect(row, reference=None):
    return dict(row, status='reconnect_pending', reason='正在核对重新接入的素材',
                next_probe_monotonic=0, verified_available=False, last_verified_identity=reference or {})


def binding_result(asset, result, previous):
    """A readable file may belong to a different take at the same location.

    The media service's 20-hex stream fingerprint is path dependent. Other
    producers (for example nested pictures) use unrelated identifiers.
    Never change a shared worker result to express one project's decision.
    """
    if result.get('status') not in ('available', 'probe_unavailable'):
        return result
    previous = previous or {}
    reference = previous.get('last_verified_identity') or previous.get('identity') or {}
    expected = getattr(asset, 'fingerprint', '') or reference.get('fingerprint') or ''
    if not _stream_fingerprint(expected):
        return result
    identity = result.get('identity') or {}
    if not identity:
        # Reopening a previous online checkpoint must not erase a loss
        # observed by the editor. An unchanged opening still needs no decode.
        with _RECENT_LOCK:
            interrupted = expected in _interrupted_bindings
        changed = any(previous.get(k) and result.get(k) and previous[k] != result[k]
                      for k in ('file_revision', 'signature'))
        if not asset.offline and not interrupted and not changed:
            return result
        if result['status'] == 'probe_unavailable':
            return dict(result, verified_available=False, last_verified_identity=reference)
        return _pending_reconnect(result, reference)
    if identity.get('fingerprint') == expected:
        return result
    from .relocation_identity import fingerprint_at_source
    sources = [asset.canonical_source]
    if reference.get('fingerprint') == expected and reference.get('source_path'):
        sources.append(reference['source_path'])
    if any(fingerprint_at_source(identity, path) == expected for path in sources):
        return result
    return dict(result, status='identity_changed', reason='当前文件与原素材不符，请核对后重新链接',
                identity=None, verified_available=False, last_verified_identity=reference)


def binding_generation(project):
    return getattr(project, '_media_binding_generation', 0)


def changed_bindings(before, after, *, explicit=False):
    """Find retained assets whose source changed during a document checkout.

    A first probe can fill previously absent metadata. That alone is not a
    relink. Do not treat a rename of the display label as a media change.
    """
    old = {asset.asset_id: asset for asset in before}
    changed = set()
    for current in after:
        previous = old.get(current.asset_id)
        if previous is None:
            continue
        changed_file = previous.canonical_source != current.canonical_source
        changed_id = (previous.fingerprint and current.fingerprint
                      and previous.fingerprint != current.fingerprint)
        relink = 'relinked' in (previous.relink_state, current.relink_state)
        if (changed_file or (relink and (changed_id or previous.offline != current.offline))
                or (explicit and relink and (previous.fingerprint, previous.duration_ms) !=
                    (current.fingerprint, current.duration_ms))):
            changed.add(current.asset_id)
    return frozenset(changed)


def rebind_sources(project, asset_ids, *, superseded=None):
    """Retire work from the previous binding, including A → B → undo to A."""
    project._media_binding_generation = binding_generation(project) + 1
    old = getattr(project, '_media_availability', {})
    current = {}
    for asset in project.media_pool:
        source = asset.canonical_source
        row = old.get(source)
        if asset.asset_id in asset_ids:
            if superseded and superseded.get(source) is row:
                row = None
            # Undo restores an edit, not the file behind a reused name.
            # Keep its latest observation separate from permission to use it.
            observed = row.get('_relink_observation', row) if row else None
            if asset.offline:
                row = dict(path=source, status='offline', reason='素材脱机，请重新链接')
            elif observed:
                row = binding_result(asset, observed, {})
                if not availability_identity(row)[0] and row['status'] not in ('slow', 'timeout', 'probing', 'cancelled'):
                    asset.offline = True
                    asset.relink_state = 'offline'
            if row:
                row = dict(row, next_probe_monotonic=0)
                if asset.offline and observed and observed.get('status') == 'available' and observed.get('identity'):
                    # Only a deliberate redo of the matching binding may use
                    # this. A device event or a fresh result retires it.
                    row['_relink_observation'] = observed
            if row is not None:
                _observe_binding(asset, row)
        if row is not None:
            current[source] = row
    project._media_availability = current
    forget_recent(path for path in old if path not in current or current[path] is not old[path])


def apply_availability(project, results):
    """Store current probe results and report changes visible in the editor."""
    previous = getattr(project, '_media_availability', {})
    results = dict(results)
    for asset in project.media_pool:
        path = asset.canonical_source
        if path in results:
            results[path] = binding_result(asset, results[path], previous.get(path))
    changed = False
    current = {}
    for asset in project.media_pool:
        source = asset.canonical_source
        old = previous.get(source)
        result = results.get(source, old)
        if result is None:
            continue
        current[source] = result
        status=result['status']
        # A sleeping/slow device is not evidence that its file disappeared.
        # Keep the last offline flag until an authoritative result arrives.
        offline = (asset.offline if status in {'slow','timeout','probing','cancelled'}
                   else not availability_identity(result)[0])
        changed |= (asset.offline != offline or old is None
                    or old.get('status') != status or old.get('reason') != result.get('reason')
                    or playback_identity_changed(old, result))
        asset.offline = offline
        if offline:
            asset.relink_state = 'offline'
        elif asset.relink_state == 'offline':
            asset.relink_state = 'linked'
        if source in results:
            _observe_binding(asset, result)
    project._media_availability = current
    return changed


def media_available(project, source):
    """Cached GUI-side lookup; no filesystem or network IO."""
    result = getattr(project, '_media_availability', {}).get(str(source))
    if result is not None:
        return result['status']=='available' or bool(result.get('verified_available'))
    asset = next((a for a in project.media_pool if a.canonical_source == str(source)), None)
    return bool(source) and (asset is None or not asset.offline)


def picture_sources(graph, start_ms=0, end_ms=float('inf')):
    """Non-clip files read by the picture program over this half-open interval."""
    background = graph.get("canvas_background") or {}
    if background.get("mode") == "image" and background.get("image"):
        yield str(background["image"])
    bar = graph.get("chapter_bar") or {}
    if bar.get("enabled") and bar.get("chapters"):
        from ..playback.chapter_progress_bar import IMAGE_KEYS, image_path
        for field in IMAGE_KEYS:
            if field == "playhead_image" and bar.get("playhead") != "image":
                continue
            if path := image_path(bar.get(field)):
                yield str(path)
    assets = None
    for track in graph.get("video_tracks", ()):
        if not track.get("enabled", True):
            continue
        for clip in track.get("clips", ()):
            if (not clip.get("effects") or not clip.get("enabled", True) or clip["timeline_in_ms"] >= end_ms
                    or start_ms >= clip["timeline_out_ms"]):
                continue
            fx = clip.get("effects") or {}
            for grade in (fx.get("colorGradeV1"),
                          (((fx.get("looksV1") or {}).get("tools") or {}).get("grade") or {}).get("grade")):
                lut = grade.get("lut") if isinstance(grade, dict) else None
                if isinstance(lut, dict) and lut.get("path") and lut.get("strength", 1.):
                    yield str(lut["path"])
            if not fx.get("contentLayer"):
                continue
            from ..timeline.content_paint import layer_of
            layer = layer_of(fx)
            if layer is None:
                continue
            if assets is None:
                assets = {a["asset_id"]: a["canonical_source"] for a in graph.get("media_pool", ())}
            doc = layer["doc"]
            used = {name for item in doc["drawings"] for name in item.get("media", ())}
            for name in sorted(used):
                row = doc["media"][name]
                yield str(assets.get(row.get("asset")) or row["path"])


def export_sources(graph, start_ms=0, end_ms=float('inf')):
    """Referenced visible/audible media in the requested export interval."""
    ids = set()
    for kind in ('video_tracks', 'audio_tracks'):
        for track in graph.get(kind, ()):
            if not track.get('enabled', True) or (kind == 'audio_tracks' and track.get('muted')):
                continue
            for clip in track.get('clips', ()):
                if (clip.get('enabled', True) and clip['timeline_in_ms'] < end_ms
                        and start_ms < clip['timeline_out_ms']):
                    ids.add(clip['asset_id'])
    from .reference_identity import require_current as check_reference
    active = [a for a in graph.get('media_pool', ()) if a['asset_id'] in ids]
    for asset in active:
        check_reference(asset)
    clips = [a['canonical_source'] for a in active]
    return list(dict.fromkeys([*clips, *picture_sources(graph, start_ms, end_ms)]))


def require_available(results):
    failed = [r for r in results.values() if r['status'] != 'available']
    if failed:
        details = '\n'.join(f"{r['path']}\n  {r['reason']}" for r in failed)
        raise ValueError(f'导出范围内有 {len(failed)} 份素材不可用，请在媒体池重新链接后再导出。\n{details}')
