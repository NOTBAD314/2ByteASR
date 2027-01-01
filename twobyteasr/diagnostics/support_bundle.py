"""Consistent, bounded, twice-sanitized support ZIPs and retention."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import math
import re
import os
import platform
from pathlib import Path
import sys
import threading
import time
import uuid
import zipfile

from .event_log import (FORMAT_VERSION, FILE_BYTES, MAX_EVENT_BYTES, TOTAL_BYTES,
                        RETENTION_DAYS, Sanitizer, now, readable, _NULL_DEFAULTS, expand_journal)

try:
    import orjson
except ImportError:
    orjson = None


def _encoded_row(row):
    if orjson is not None:
        try:
            return orjson.dumps(row)
        except TypeError:
            pass
    return json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")


MAX_EXPORT_BYTES = 32 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 256 * 1024
MAX_CONTEXT_BYTES = 4 * 1024 * 1024
MAX_EVENTS_BYTES = 24 * 1024 * 1024


def _stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _event_order(row):
    def number(value):
        try:return int(value)
        except (TypeError, ValueError, OverflowError):return 0
    return (_stamp(row.get('time')) or 0, number(row.get('pid')), number(row.get('sequence')))


def _alive(row):
    from .editor_diagnostics import _session_process_alive
    try: return _session_process_alive(row)
    except Exception: return True  # Cannot prove ownership ended: never prune it.


def maintain_sessions(root, *, current=None, clear=False, days=RETENTION_DAYS, total_bytes=TOTAL_BYTES):
    """Only managed session files; preserve running peers and private dumps."""
    root = Path(root).resolve()
    rows, removed, failures = [], 0, 0
    for directory in root.iterdir():
        if not directory.is_dir() or directory.is_symlink() or directory == current:
            continue
        metadata=directory/"session.json"
        try:
            row=json.loads(metadata.read_text("utf8"))
            if row.get("status")=="running" and _alive(row): continue
            files=[p for p in directory.iterdir() if p.is_file() and not p.is_symlink() and
                   (p.name in {"session.json","native-fault.txt","worker-fault.txt","session.tmp"} or
                    p.name.startswith(("events", "readable")) and p.suffix in {".log",".jsonl"})]
            rows.append((metadata.stat().st_mtime,directory,files,sum(p.stat().st_size for p in files)))
        except (OSError,ValueError):
            failures+=1
    used=sum(r[3] for r in rows)
    current_bytes=sum(p.stat().st_size for p in current.iterdir() if p.is_file()) if current and current.exists() else 0
    cutoff=time.time()-days*86400
    for stamp,directory,files,size in sorted(rows):
        if not clear and stamp>=cutoff and used+current_bytes<=total_bytes:
            continue
        try:
            if not directory.resolve().is_relative_to(root): continue
            for p in files: p.unlink(missing_ok=True)
            used-=size; removed+=1
            try: directory.rmdir()
            except OSError: pass
        except OSError: failures+=1
    return dict(result="partial" if failures else "completed", removed_sessions=removed,
                failed_sessions=failures, retained_bytes=used+current_bytes,
                retention_days=days, total_limit_bytes=total_bytes,
                note="存活程序及非管理檔案不刪除；容量超限會在後續維護重試")


def _session_files(directory, missing):
    files={}
    for path in directory.iterdir():
        if path.name == "session.json" or (path.name.startswith("events") and path.suffix == ".jsonl"):
            try:
                with path.open("rb") as stream:
                    size=os.fstat(stream.fileno()).st_size
                    data=stream.read(min(size, FILE_BYTES+MAX_EVENT_BYTES))
                files[path.name]=data
                if size > len(data): missing.append(dict(session=directory.name, file=path.name, reason="size_limit", omitted_bytes=size-len(data)))
            except OSError as exc:
                missing.append(dict(session=directory.name,file=path.name,reason=type(exc).__name__))
    return files


class _Pending:
    """One stored record that is parsed but not scrubbed yet.

    ``collect`` chooses by time, session, project and task before scrubbing. Those come from the
    stored line; the three identities go through the same scrub as the whole record would give
    them (remembered per value in ``identity``), so the choice is the one the scrubbed record
    would have had. ``finish`` does the full scrub and the checks, once; a record that fails
    them is noted as unreadable and left out. Only the stored line is kept (not the parsed
    record), so a whole scan can be remembered for the export that follows the viewer."""
    __slots__=('raw','legacy_session','session','file','line','started','session_id','project_id','task_id',
               'stamp','order','clean','_done','_told')

    def __init__(self,row,raw,legacy_session,session,file,line,started,identity):
        self.raw=raw;self.legacy_session=legacy_session
        self.session=session;self.file=file;self.line=line;self.started=started
        self.clean=None;self._done=False;self._told=None
        self.session_id=self._identity(row.get('session_id'),'session_id',identity)
        self.project_id=self._identity(row.get('project_id'),'project_id',identity)
        self.task_id=self._identity(row.get('task_id'),'task_id',identity)
        # A record without a time gets its session's start, as the scrubbed record does.
        self.stamp=_stamp(row['time'] if 'time' in row else (started or now()))
        def number(value):
            try:return int(value)
            except (TypeError, ValueError, OverflowError):return 0
        self.order=(self.stamp or 0,number(row.get('pid')),number(row.get('sequence')))

    @property
    def raw_bytes(self):
        return len(self.raw)

    @staticmethod
    def parse(line,legacy_session):
        """The stored line as a record, or ValueError. Also refuses what the scrub leaves as it
        is and then refuses, so an unreadable record is reported whether or not it is chosen."""
        if not line.endswith(b"\n"):
            raise ValueError("incomplete_line")
        row=json.loads(line)
        if not isinstance(row,dict): raise ValueError("not_object")
        if "@j1" in row and "format_version" not in row:
            expand_journal(row)
        if row.get("format_version") == FORMAT_VERSION:
            for field in _NULL_DEFAULTS:
                row.setdefault(field, None)
        if "event_name" not in row:
            row.update(format_version=0,event_name=str(row.get("kind","legacy")).lower().replace("_","."),
                       level="INFO",message="舊版技術狀態記錄",result="observed",session_id=legacy_session)
        for key in ('level','result','time'):
            if key in row and not isinstance(row[key],str):raise ValueError('invalid_event_field')
        for key in ('session_id','task_id'):
            value=row.get(key)
            if value is not None and not isinstance(value,str) \
                    and not (isinstance(value,float) and not math.isfinite(value)):
                raise ValueError('invalid_event_identity')
        return row

    @staticmethod
    def _identity(value,key,identity):
        if value is None:return None
        if not isinstance(value,str):return ('?',key)      # not text: ``finish`` decides what it is
        memo=identity.get((key,value))
        if memo is None:
            memo=identity[(key,value)]=identity['sanitizer'].clean(value,key)
        return memo

    def finish(self,sanitizer,missing,call, search=None):
        """The scrubbed record, or None (noted in ``missing`` once per ``call``)."""
        if not self._done:
            clean=None
            try:
                row=self.parse(self.raw,self.legacy_session)
                # Keep only schema keys that were explicitly populated; scrub twice.
                message=sanitizer.string(row.get("message","技術狀態記錄"))
                clean=sanitizer.clean(row)
                clean["message"]=message
                clean["event_name"]=sanitizer.string(row["event_name"])
                for key,default in (('level','INFO'),('result','observed'),('time',self.started or now())):
                    clean.setdefault(key,default)
                    if not isinstance(clean[key],str):raise ValueError('invalid_event_field')
                for key in ('session_id','task_id','project_id'):
                    if clean.get(key) is not None and not isinstance(clean[key],str):
                        raise ValueError('invalid_event_identity')
                encoded = _encoded_row(clean)
                if search is not None:
                    search[id(clean)] = encoded.decode('utf8').casefold()
            except (ValueError,TypeError,UnicodeError):
                clean=None
            self.clean=clean;self._done=True
        if self.clean is None and self._told is not call:
            self._told=call
            missing.append(dict(session=self.session,file=self.file,line=self.line,reason="invalid_or_partial_line"))
        return self.clean


# 2026-11-19: one scan per ended session, kept while 「回报问题」 is open (``reuse_scans``): the
# viewer's background pass reads the old sessions once and the export that follows uses them.
# Per session folder: (its files' names, sizes and times; the scrub's salt; records; unreadable
# lines; bytes read). A session that changed or another salt is read again.
_SCANS={}
_SCANS_LOCK=threading.Lock()


def forget_scans():
    """Drop the remembered scans (the viewer closed)."""
    with _SCANS_LOCK:_SCANS.clear()


def _session_signature(directory):
    rows=[]
    for path in directory.iterdir():
        if path.name == "session.json" or (path.name.startswith("events") and path.suffix == ".jsonl"):
            state=path.stat()
            rows.append((path.name,state.st_size,state.st_mtime_ns))
    return tuple(sorted(rows))


def _newest_record_time(directory):
    """When the session's records were last written (0 when that cannot be read)."""
    newest=0.0
    try:
        for path in directory.iterdir():
            if path.name.startswith("events") and path.suffix == ".jsonl":
                newest=max(newest,path.stat().st_mtime)
    except OSError:
        return 0.0
    return newest


def _scan_session(directory,files,meta,identity,checkpoint):
    """(records, unreadable lines, bytes) of one session's stored event files."""
    records=[];unreadable=[];size=0
    legacy_session=meta.get("session_id",directory.name);started=meta.get('started_at')
    for name,data in files.items():
        if not name.endswith(".jsonl"):continue
        size+=len(data)
        lines = data.splitlines(keepends=True)
        for index,line in enumerate(lines):
            if index % 256 == 0:
                checkpoint()
                time.sleep(.001)
            try:
                row=_Pending.parse(line,legacy_session)
                records.append(_Pending(row,line,legacy_session,directory.name,name,index+1,started,identity))
            except (ValueError,TypeError,UnicodeError):
                detail = ("unterminated_final_line" if index == len(lines) - 1
                          and not line.endswith(b"\n") else "invalid_record")
                unreadable.append(dict(session=directory.name,file=name,line=index+1,
                                       reason="invalid_or_partial_line",detail=detail))
    return records,unreadable,size


def collect(root, *, instance=None, scope="recent", start=None, end=None, report=None,
            cancelled=None, deadline=None, context_records=True, recent_only=False, reuse_scans=False,
            warm_ended_only=False, search=None):
    """Runs on an export/viewer worker, never on the GUI thread.

    The viewer asks for less, so it is there at once (2026-11-19, user: it took over ten seconds):

    * ``context_records=False``: the background records of this project and task outside the
      range are counted by their stored size (``context_count``), not scrubbed and returned;
    * ``recent_only=True``: sessions whose records were all written before the range are not
      read at all (so nothing of them is counted either), except the last one that did not end
      cleanly and this one.

    ``reuse_scans=True`` keeps each ended session's scan for the next call (``forget_scans``)."""
    root=Path(root)
    def checkpoint():
        if cancelled and cancelled():raise InterruptedError('diagnostic collection cancelled')
        if deadline is not None and time.monotonic()>deadline:
            raise TimeoutError('diagnostic collection deadline exceeded')
    checkpoint()
    missing=[]; sessions=[]; events=[]; losses=Counter(); consumed=0; cutoff=None
    identity={}; call=object()
    # Hidden date controls belong only to the explicit range. A report can
    # remain open for hours: recent must use one fresh, consistent clock.
    upper=_stamp(end) if scope=='range' and end else _stamp(now())
    lower=_stamp(start) if scope=='range' and start else (upper-900 if scope!='range' else None)
    try:
        sanitizer=instance.sanitizer if instance else Sanitizer((root/".alias-key").read_bytes() if (root/".alias-key").is_file() else None)
    except OSError as exc:
        missing.append(dict(stage='alias_key',reason=type(exc).__name__))
        sanitizer=Sanitizer()
    identity['sanitizer']=sanitizer
    snapshot=None
    try:
        if not warm_ended_only and instance and instance.root.resolve()==root.resolve():
            snapshot=instance.snapshot()
    except Exception as exc:
        missing.append(dict(stage='session_snapshot',reason=type(exc).__name__))
    if snapshot:
        cutoff=snapshot["cutoff"]
        if snapshot.get("write_error"): missing.append(dict(reason="writer_error",error=snapshot["write_error"]))
    directories=[]
    try:
        for p in root.iterdir():
            checkpoint()
            try:
                if p.is_dir() and not p.is_symlink():
                    if (p/'session.json').is_file():directories.append((p.stat().st_mtime,p))
                    else:missing.append(dict(session=p.name,reason='missing_session_metadata'))
            except OSError as exc:missing.append(dict(session=p.name,reason=type(exc).__name__))
    except OSError as exc:missing.append(dict(stage='session_listing',reason=type(exc).__name__))
    directories=[p for _mtime,p in sorted(directories,key=lambda item:item[0],reverse=True)]
    # Read metadata before spending the event budget. A long healthy current
    # session must not crowd the last abnormal session out of the ZIP.
    previous_id = None
    metadata = {}
    for directory in directories:
        checkpoint()
        try:
            meta = json.loads((directory/'session.json').read_text('utf8'))
            if not isinstance(meta, dict):
                continue
            if (meta.get('status') == 'running'
                    and not (instance and directory == instance.directory) and not _alive(meta)):
                meta['status'] = 'previous_not_cleanly_ended'
            metadata[directory] = meta
            if previous_id is None and meta.get('status') in {'previous_not_cleanly_ended','not_cleanly_ended'}:
                previous_id = meta.get('session_id', directory.name)
        except (OSError,ValueError,TypeError):
            continue
    directories.sort(key=lambda p: (0 if metadata.get(p,{}).get('session_id',p.name)==previous_id else
                                   1 if instance and p==instance.directory else 2))
    for directory in directories:
        checkpoint()
        if consumed >= MAX_EXPORT_BYTES:
            missing.append(dict(reason="scan_limit",session=directory.name)); continue
        try:
            if warm_ended_only and instance and directory == instance.directory:
                continue
            live=bool(snapshot and directory==instance.directory)
            if recent_only and not live and scope!='previous' \
                    and metadata.get(directory,{}).get('session_id',directory.name)!=previous_id:
                # Nothing of it can be in the range: its last record is older (a minute's slack
                # for clocks and for a write still on its way to the file).
                written=_newest_record_time(directory)
                if scope=='session' or (lower is not None and written and written<lower-60):
                    continue
            signature=None;scan=None
            if reuse_scans and not live:
                signature=(_session_signature(directory),sanitizer.salt)
                with _SCANS_LOCK:kept=_SCANS.get(str(directory))
                if kept is not None and kept[0]==signature:scan=kept[1:]
            files=None
            if scan is None:
                files=snapshot["files"] if live else _session_files(directory,missing)
            meta=metadata.get(directory) or json.loads((files or {}).get("session.json",b"{}"))
            if not isinstance(meta,dict) or not meta:
                missing.append(dict(session=directory.name,reason="missing_session_metadata"));continue
            if meta.get('session_id') is not None and not isinstance(meta['session_id'],str):
                raise ValueError('invalid_session_id')
            current=instance is not None and directory==instance.directory and meta.get('session_id')==instance.session_id
            if meta.get("status")=="running" and not current and not _alive(meta): meta["status"]="previous_not_cleanly_ended"
            meta["directory"]=directory.name
            sessions.append(sanitizer.clean(meta))
            if scan is None:
                scan=_scan_session(directory,files,meta,identity,checkpoint)
                if signature is not None:
                    with _SCANS_LOCK:_SCANS[str(directory)]=(signature,*scan)
            records,unreadable,size=scan
            events.extend(records);missing.extend(unreadable);consumed+=size
            for key,value in (meta.get('losses') or {}).items() if isinstance(meta.get('losses'),dict) else ():
                if isinstance(value,(int,float)) and math.isfinite(value) and value>=0:losses[key]+=value
                else:missing.append(dict(session=directory.name,reason='invalid_loss_counter',field=str(key)[:80]))
            if isinstance(meta.get('dropped'),(int,float)) and math.isfinite(meta['dropped']) and meta['dropped']>0:losses['legacy_dropped']+=meta['dropped']
        except (OSError,ValueError,TypeError,UnicodeError) as exc:
            missing.append(dict(session=directory.name,reason=type(exc).__name__))
    if warm_ended_only:
        return  # Only the parsed scan cache is reused by export.
    # 2026-11-19 (user: 「回报问题」 took over ten seconds to load, the export as long again): every
    # line of every retained session (up to 32 MiB, ~30,000 records) used to be scrubbed here
    # (8.3 s of 8.3 s measured), and only the last 15 minutes plus this project's background were
    # kept. Now the lines are only parsed; what is kept is chosen by time, session, project and
    # task (values the scrub leaves as they are, see ``_Pending``), and only that is scrubbed.
    events.sort(key=lambda e:e.order)
    sessions.sort(key=lambda s:_stamp(s.get('started')) or 0, reverse=True)
    newest=max(sessions,key=lambda s:_stamp(s.get('started')) or 0) if sessions else {}
    newest=newest.get('session_id',newest.get('directory'))
    current_id=instance.session_id if snapshot else newest
    if scope=="session":
        selected=[e for e in events if e.session_id==current_id]
    elif scope=="previous":
        prior=next((s for s in sessions if s.get("status") in {"previous_not_cleanly_ended","not_cleanly_ended"}),None)
        selected=[e for e in events if prior and e.session_id==prior.get("session_id",prior.get("directory"))]
        if prior is None:missing.append(dict(reason="no_retained_unclean_session"))
    else:
        selected=[e for e in events if e.stamp is not None
                  and (lower is None or e.stamp>=lower) and e.stamp<=upper]
    # The scrub loop is CPU-bound Python. Yield the GIL between small
    # batches so GUI events and playback callbacks can run, and honor close.
    readable = []
    encoded_rows = {} if search is not None else None
    for index, event in enumerate(selected):
        if index % 128 == 0:
            checkpoint()
            if cancelled is not None and index % 256 == 0:
                time.sleep(.001)
        if event.finish(sanitizer, missing, call, encoded_rows) is not None:
            readable.append(event)
    selected = readable
    # Pull the retained upstream provenance for this project/task, even across sessions.
    project_ids={e.project_id for e in selected if e.project_id}
    task_ids={e.task_id for e in selected if e.task_id}
    if report and report.get("project_id"):project_ids.add(sanitizer.alias(report["project_id"],"project"))
    for e in events:
        if e.project_id in project_ids and e.task_id:task_ids.add(e.task_id)
    included={id(e) for e in selected}
    context=[]; context_bytes=0; context_count=0; misses=0
    if scope in {'recent','session'} and previous_id:
        # Reserve bounded terminal context, independent of the user's current
        # project/task and of the 15 minute range. Never invent an exit code.
        tail=[]
        for e in reversed([e for e in events if e.session_id==previous_id]):
            if e.finish(sanitizer,missing,call) is not None:tail.append(e)     # its last 160 readable records
            if len(tail)>=160:break
        for e in tail:
            if id(e) in included:
                continue
            clean=e.clean
            size=len(json.dumps(clean,ensure_ascii=False).encode('utf8','replace'))
            if context_bytes+size>min(MAX_CONTEXT_BYTES,512*1024):
                losses['previous_tail_omitted_by_budget']+=1
                continue
            context.append(dict(clean,context_only=True,previous_abnormal_tail=True))
            context_bytes+=size
            included.add(id(e))
    for e in events:
        if id(e) not in included and ((e.project_id and e.project_id in project_ids) or (e.task_id and e.task_id in task_ids)):
            if not context_records:
                if context_bytes+e.raw_bytes>MAX_CONTEXT_BYTES:losses['context_omitted_by_budget']+=1
                else:context_count+=1;context_bytes+=e.raw_bytes
                continue
            if misses>=32:
                # The budget is used up (32 records in a row did not fit): the rest is counted,
                # not scrubbed only to be measured and dropped.
                losses['context_omitted_by_budget']+=1
                continue
            clean=e.finish(sanitizer,missing,call)
            if clean is None:
                continue
            size=len(json.dumps(clean,ensure_ascii=False).encode('utf8','replace'))
            if context_bytes+size>MAX_CONTEXT_BYTES:
                losses['context_omitted_by_budget']+=1;misses+=1
                continue
            misses=0
            context.append(dict(clean,context_only=True));context_bytes+=size
    selected = [e.clean for e in selected]
    selected.sort(key=_event_order)
    if search is not None:
        search.extend(encoded_rows.get(id(row)) or _encoded_row(row).decode("utf8").casefold() for row in selected)
    if reuse_scans:
        selected = [dict(row) for row in selected]  # a remembered scan keeps its own
    used_ids={e.get("session_id") for e in selected+context}
    selected_sessions=[s for s in sessions if s.get("session_id",s.get("directory")) in used_ids or s.get("session_id") in {current_id,previous_id}]
    for meta in selected_sessions:
        meta.setdefault('exit_code', 'unknown')
        meta.setdefault('exit_code_source', 'not_observed')
        meta.setdefault('native_dump_path', 'unknown')
    return dict(events=selected,context_events=context,context_count=len(context)+context_count,
                sessions=selected_sessions,missing=missing[:128],missing_count=len(missing),
                losses=dict(losses),cutoff_sequence=cutoff,scope=scope,upstream_task_ids=sorted(task_ids),
                scanned_bytes=consumed,sanitizer=sanitizer)


SCOPE_LABELS = {"recent": "最近 15 分钟（含相关操作）", "session": "本次运行",
                "previous": "上次没有正常结束的运行", "range": "指定时间范围"}


def _report_build(data):
    """Read process receipts or bundled metadata; never run source Git scans.

    A bare/minimum recorder may not have an initialized build receipt. Export
    and its viewer must still work without invoking development-time probes.
    """
    root=Path(__file__).resolve().parents[2]
    payload={}
    for name in ('2byteasr_version.json','2byteasr_build.json'):
        try:
            value=json.loads((root/name).read_text('utf-8-sig'))
            if isinstance(value,dict):payload.update(value)
        except (OSError,ValueError,UnicodeError):pass
    session=next((s for s in data.get('sessions',[]) if isinstance(s.get('build'),dict) and s['build']),{})
    receipt=session.get('build',{})
    aliases={'app_version':'version','git_sha':'commit','build_channel':'channel',
             'source_sha256':'source_sha256','source_file_count':'source_file_count','build_time':'build_time'}
    result={key:receipt.get(alias) or payload.get(key) or payload.get(alias) or 'unknown'
            for key,alias in aliases.items()}
    return result


def summary(data, report_id, description="", report=None):
    """README.txt and the copied text: conclusion, starting step, then the trail."""
    from ..i18n import tr
    from .support_triage import analyze, render_summary
    analysis = data.get("analysis") or analyze(data, report)
    sessions = data.get("sessions") or []
    session = next((s for s in sessions if isinstance(s.get("build"), dict)), sessions[0] if sessions else {})
    build = session.get("build") if isinstance(session.get("build"), dict) else {}
    if not build:
        identity=data.get('public_build') or _report_build(data)
        build=dict(version=identity['app_version'],channel=identity['build_channel'],
                   commit=identity['git_sha'],source_sha256=identity['source_sha256'])
        session=dict(session,frozen=bool(getattr(sys,'frozen',False)))
    version = str(tr("版本：{version} · {channel} · commit {commit} · 来源指纹 {fingerprint} · {mode}",
                     version=build.get("version") or "?", channel=build.get("channel") or "?",
                     commit=str(build.get("commit") or "?")[:12], fingerprint=str(build.get("source_sha256") or "?")[:16],
                     mode=tr("打包程序") if session.get("frozen") else tr("源码运行")))
    extra = []
    if data.get('public_build'):
        extra.append(tr("引擎、设备、耗时、线程和工程计数见 diagnostics.json。空值表示没有观测。"))
    if data.get("cutoff_sequence") is not None:
        extra.append(tr("本程序记录截至 #{sequence}，其他进程只读完整的行", sequence=data["cutoff_sequence"]))
    if data.get("missing"):
        extra.append(tr("读不到的部分：{detail}", detail=json.dumps(data["missing"][:8], ensure_ascii=False)))
    background=len(data.get('context_events') or ()) or int(data.get('context_count') or 0)
    if background:
        extra.append(tr('另附 {count} 笔范围外的工程/任务背景记录，不计入本页时间轴。',count=background))
    generated = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    scope = data.get("scope") or "recent"
    return render_summary(analysis, report_id=report_id, description=description, generated=generated, version=version,
                          scope=tr(SCOPE_LABELS[scope]) if scope in SCOPE_LABELS else scope,
                          event_count=len(data.get("events") or []), extra_notes=extra)


def export_report(target, *, root, instance=None, scope="recent", start=None, end=None,
                  description="", report=None, content=None, settings=None, reuse_scans=False, studio=None):
    from . import support_privacy as privacy, support_snapshot as evidence
    if scope not in SCOPE_LABELS:
        raise ValueError('unsupported diagnostic range')
    data=collect(root,instance=instance,scope=scope,start=start,end=end,report=report,reuse_scans=reuse_scans)
    sanitizer=data.pop("sanitizer")
    report_id=privacy.identity((report or {}).get("report_id"), sanitizer) or "report-"+uuid.uuid4().hex[:16]
    report=dict(report or {},report_id=report_id)
    report.setdefault('marked_at',now())
    settings=dict(settings) if isinstance(settings,dict) else {}
    data['missing'].extend(settings.pop('_missing',[]) or [])
    if not data['events']:
        data['missing'].append(dict(stage='collection',reason='no_events_in_selected_range'))
        data['events']=[dict(time=now(),event_name='diagnostics.range_empty',level='WARN',
                             result='partial',message='所选范围没有可读取事件；保留回报标记与缺失原因。',
                             report_id=report_id)]
    # Only two explicit UI inputs can carry free text: the description and
    # the separate, opt-in previewed attachment. Never trust legacy messages.
    description=privacy.explicit_text(description, sanitizer)
    sessions = data["sessions"]
    inventory = [row for row in data['events'] if row.get('event_name') == 'graphics']
    # Resolve local manifests by their original ID. ZIP names, events and
    # diagnostics use the same alias, never a raw token-shaped identifier.
    jobs = list(dict.fromkeys(
        row['task_id'] for row in reversed(data['events'])
        if isinstance(row.get('task_id'), str) and re.fullmatch('[a-fA-F0-9]{16,64}', row['task_id'])
        and (str(row.get('event_name', '')).startswith('video.export.') or row.get('action') == 'video.export')
    ))
    data["sessions"] = [privacy.technical(row, sanitizer) for row in sessions]
    data["upstream_task_ids"] = [privacy.identity(value, sanitizer) for value in data["upstream_task_ids"]]
    data["losses"] = {k: v for k, v in data["losses"].items() if k in privacy.LOSSES}
    # Bound the actual serialized output, not just the input JSONL scan. The
    # readable copy used to double large ranges and fail the entire report.
    encoded=[]; event_bytes=0; retained=[]
    def priority(row):
        important=(row.get('level') in {'ERROR','WARN'} or row.get('edit_session_id')
                   or row.get('event_name') in {'problem.marked','project.saved','project.save_failed'}
                   or str(row.get('event_name','')).startswith('video.export'))
        return (not bool(row.get('previous_abnormal_tail')),bool(row.get('context_only')),
                not bool(important),-(_stamp(row.get('time')) or 0),-_event_order(row)[2])
    # Preserve the old byte limit even if dropping private fields makes a
    # row much smaller. The summary and both logs use the same projection.
    selected = {id(row): privacy.technical(row, sanitizer) for row in data['events']}
    for row in sorted([*data['events'],*data.get('context_events',[])],key=priority):
        try:raw=(json.dumps(row,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode('utf8')
        except (ValueError,TypeError,UnicodeError):
            data['missing'].append(dict(stage='serialization',reason='invalid_event',sequence=row.get('sequence')))
            continue
        if event_bytes+len(raw)>MAX_EVENTS_BYTES:
            data['losses']['export_events_omitted_by_budget']=data['losses'].get('export_events_omitted_by_budget',0)+1
            continue
        retained.append(selected.get(id(row)) or privacy.technical(row, sanitizer));event_bytes+=len(raw)
    data["events"] = list(selected.values())
    if not retained:
        data['missing'].append(dict(stage='serialization',reason='no_serializable_events'))
        retained=[dict(time=now(),event_name='diagnostics.records_unavailable',level='WARN',result='partial',
                       message='事件资料不足；保留回报标记、应用环境与缺失说明。',report_id=report_id)]
    retained.sort(key=_event_order)
    encoded=[(json.dumps(row,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode('utf8') for row in retained]
    readable_parts=[]; readable_bytes=0
    for row in retained:
        try:raw=readable(row).encode('utf8')
        except (KeyError,ValueError,TypeError,UnicodeError):
            data['missing'].append(dict(stage='readable',reason='invalid_readable_event',sequence=row.get('sequence')))
            continue
        if readable_bytes+len(raw)>4*1024*1024:
            data['losses']['readable_omitted_by_budget']=data['losses'].get('readable_omitted_by_budget',0)+1
            continue
        readable_parts.append(raw);readable_bytes+=len(raw)
    environment_events=[r for r in data['events'] if r.get('event_name') in {'host','qt','screens','graphics','media','modules','player.modules'}]
    if len(environment_events)>64 or len(data['sessions'])>64:
        data['missing'].append(dict(stage='environment',reason='environment_records_limited_to_latest_64'))
    # Always provide application-level identity, even without logs or Studio.
    environment=dict(build=privacy.technical(_report_build(data), sanitizer),system=platform.system(),
                     system_release=platform.release(),machine=platform.machine(),
                     python=sys.version.split()[0],frozen=bool(getattr(sys,'frozen',False)))
    data['public_build'] = environment['build']
    try:
        clean_settings=privacy.technical(sanitizer.clean(settings), sanitizer)
        json.dumps(clean_settings,allow_nan=False)
    except Exception as exc:
        clean_settings={}
        data['missing'].append(dict(stage='settings_serialization',reason=type(exc).__name__))
    files={"README.txt":b"",
           "events.jsonl":b''.join(encoded),
           "readable.log":b''.join(readable_parts),
           "environment.json":json.dumps(dict(application=environment,sessions=data["sessions"][:64],settings=clean_settings,
               environment_events=environment_events[-64:]),ensure_ascii=False,indent=2).encode("utf8")}
    if sys.platform == 'darwin':
        from ..system.macos_compatibility import host_diagnostics
        files['macos-compatibility.json'] = json.dumps(privacy.technical(sanitizer.clean(host_diagnostics()), sanitizer),ensure_ascii=False,indent=2).encode('utf8')
        from ..runtime_paths import user_data_root
        for name in ('macos-startup.json','macos-startup-failure.json'):
            path=user_data_root()/'logs'/name
            try:
                if path.is_file() and path.stat().st_size <= MAX_ATTACHMENT_BYTES:
                    host=sanitizer.clean(json.loads(path.read_text('utf8')))
                    if isinstance(host,dict):
                        files[name]=json.dumps(privacy.technical(host, sanitizer),ensure_ascii=False,indent=2).encode('utf8')
            except (OSError,ValueError):
                pass
    if content:
        # Only explicitly previewed/selected rows. Never read the project file here.
        selected=[]
        for row in content[:50]:
            try:
                clean=privacy.selected_row(row, sanitizer)
                json.dumps(clean,allow_nan=False)
                selected.append(clean)
            except (TypeError,ValueError,AttributeError,UnicodeError):
                data['missing'].append(dict(stage='selected_content',reason='invalid_selected_record'))
        raw=json.dumps(selected,ensure_ascii=False,indent=2).encode("utf8")
        if len(raw)>MAX_ATTACHMENT_BYTES:data['missing'].append(dict(stage='attachment',reason='selected_content_exceeds_256KiB'))
        else:files["selected-content.json"]=raw
    capture=getattr(instance,'playback_capture',None) if instance is not None else None
    if isinstance(capture,dict) and capture:
        try:
            raw=json.dumps(privacy.technical(sanitizer.clean(capture), sanitizer),ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')
            if len(raw)<=4*1024*1024:files['playback-diagnostic.json']=raw
            else:data['missing'].append(dict(reason='playback_capture_exceeds_4MiB'))
        except (TypeError,ValueError,UnicodeError) as exc:
            data['missing'].append(dict(stage='playback_capture',reason=type(exc).__name__))
    exports, crashes = [], []
    # Only explicitly referenced jobs from this live recorder. Keep technical
    # manifests; never copy raw renderer props, subtitle text or process output.
    if instance is not None and Path(root).resolve()==instance.root.resolve():
        export_root=Path(root).parent.parent/'SubtitleStudioPreview/logs/exports'
        allowed={'job_id','project_revision','caption_canvas','requested_encoder','requested_settings','settings',
                 'runtime','worker_pid','worker_thread','burn_in','render_backend','last_encoding'}

        def modified(path):
            try:return path.stat().st_mtime
            except OSError:return -1
        for job_id in jobs[:8]:
            public_job = privacy.identity(job_id, sanitizer)
            folder=export_root/job_id
            if not folder.is_dir() or folder.is_symlink():continue
            for index, path in enumerate(sorted(folder.glob('*/manifest.json'),key=modified,reverse=True)[:3]):
                try:
                    if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
                        continue
                    with path.open('rb') as stream:
                        raw = stream.read(MAX_ATTACHMENT_BYTES + 1)
                    if len(raw) > MAX_ATTACHMENT_BYTES:
                        data['missing'].append(dict(stage='export_manifest', reason='size_limit', task_id=job_id))
                        continue
                    manifest=json.loads(raw)
                    if not isinstance(manifest,dict):raise ValueError('export manifest must be an object')
                    if manifest.get('job_id') != job_id:
                        raise ValueError('wrong export job')
                    technical={key:value for key,value in manifest.items() if key in allowed}
                    settings_keys={'container','codec','encoder','quality_mode','quality','bitrate_kbps','max_bitrate_kbps',
                        'width','height','fps','audio_codec','audio_bitrate_kbps','audio_sample_rate','audio_channels',
                        'preset','profile','level','pixel_format','gop','b_frames','font_directory','output_kind','audio_bit_depth'}
                    for field in ('settings','requested_settings'):
                        value=technical.get(field)
                        if isinstance(value,dict):
                            technical[field]={key:val for key,val in value.items() if key in settings_keys}
                            if technical[field].get('font_directory'):
                                technical[field]['font_directory']=sanitizer.alias(technical[field]['font_directory'],'path')
                    runtime=technical.get('runtime')
                    if isinstance(runtime,dict):
                        keys={'executable_path','argv0','packaged','module_path','schema_version','app_version','git_sha',
                            'git_dirty','build_time','build_channel','source_sha256','source_file_count'}
                        technical['runtime']={key:val for key,val in runtime.items() if key in keys}
                    technical = privacy.technical(sanitizer.clean(technical), sanitizer)
                    if isinstance(manifest.get('render_coverage'),dict):
                        coverage = evidence.coverage(manifest['render_coverage'])
                        technical['render_coverage'] = coverage
                        exports.append(dict(coverage, job_id=public_job, attempt_from_latest=index))
                    files[f'exports/{public_job}-{index}.json']=json.dumps(technical,ensure_ascii=False,indent=2).encode('utf8')
                except (OSError,ValueError,TypeError,UnicodeError) as exc:
                    data['missing'].append(dict(stage='export_manifest',reason=type(exc).__name__,task_id=job_id))
    # Crash stacks have no source lines/locals; raw native files are never copied.
    for s in sessions[:64]:
        directory=Path(root)/s["directory"]
        if directory.is_symlink() or directory.resolve().parent!=Path(root).resolve():continue
        public_id=privacy.identity(s["directory"], sanitizer)
        candidates=[(directory/'native-fault.txt','native'),(directory/'worker-fault.txt','worker')]
        if type(s.get('pid')) is int:
            candidates.append((Path(root).parent/f"gui-hang-{s['pid']}.txt",'hang'))
        for path,kind in candidates:
            try:
                if path.is_file() and not path.is_symlink() and path.stat().st_size:
                    size=path.stat().st_size
                    with path.open('rb') as stream:
                        stream.seek(max(0, size - 128*1024))
                        raw=stream.read(128*1024).decode('utf8','replace')
                    lines=list(privacy.crash_lines(raw))
                    name=f"crash/{public_id}-{kind}.txt"
                    files[name]='\n'.join(lines).encode('utf8')
                    crashes.append(dict(session=public_id, kind=kind, lines=lines[-12:]))
                    if size>128*1024:data['missing'].append(dict(reason='attachment_truncated',attachment=kind,omitted_bytes=size-128*1024))
            except OSError as exc:data['missing'].append(dict(reason=type(exc).__name__,attachment=kind))
    live = studio if scope in ('session', 'recent') else None
    details = evidence.snapshot(data['events'], environment['build'], live, exports, crashes, inventory)
    files['diagnostics.json'] = json.dumps(details, ensure_ascii=False, indent=2, allow_nan=False).encode('utf8')
    # Optional duplicates/captures must not make every event unrecoverable.
    for name in ['readable.log','playback-diagnostic.json',*[k for k in files if k.startswith('crash/')],
                 *reversed([k for k in files if k.startswith('exports/')])]:
        if sum(map(len,files.values()))<=MAX_EXPORT_BYTES-128*1024:break
        if name in files:
            omitted=len(files.pop(name))
            data['missing'].append(dict(stage='budget',reason='optional_attachment_omitted',attachment=name,bytes=omitted))
    # Include attachment failures in both views of the same export result.
    data['missing'] = privacy.missing(data['missing'], sanitizer)
    note=summary(data,report_id,description,report)
    files['README.txt']=note.encode('utf8')
    manifest=dict(format_version=FORMAT_VERSION,report_id=report_id,created=now(),scope=scope,
                  cutoff_sequence=data["cutoff_sequence"],event_count=len(data["events"]),
                  context_event_count=len(data.get('context_events',[])),serialized_event_count=len(retained),
                  status="partial" if data["missing"] or any(v for k,v in data["losses"].items() if any(word in k for word in ('failed','dropped','rotated','truncated','suppressed','omitted'))) else "complete",
                  missing=data["missing"][:128],missing_count=len(data['missing']),losses=data["losses"],upstream_task_ids=data["upstream_task_ids"],
                  content_included='selected-content.json' in files,dumps_included=False,
                  files=[dict(name=k,bytes=len(v)) for k,v in files.items()])
    files["manifest.json"]=json.dumps(manifest,ensure_ascii=False,indent=2).encode("utf8")
    if sum(map(len,files.values()))>MAX_EXPORT_BYTES:raise ValueError("診斷內容超過 32 MiB，請縮小時間範圍")
    target=Path(target).absolute()
    temp=target.with_name(target.name+"."+uuid.uuid4().hex[:8]+".tmp")
    phase='zip_packaging'
    try:
        with zipfile.ZipFile(temp,"w",zipfile.ZIP_DEFLATED) as z:
            for name,value in files.items():z.writestr(name,value)
        phase='zip_verification'
        with zipfile.ZipFile(temp) as z:
            required={'README.txt','manifest.json','environment.json','events.jsonl','diagnostics.json'}
            if z.testzip() is not None or not required.issubset(z.namelist()):raise OSError("ZIP verification failed")
            checked=json.loads(z.read('manifest.json'))
            checked_environment=json.loads(z.read('environment.json'))
            checked_events=[json.loads(line) for line in z.read('events.jsonl').splitlines() if line.strip()]
            if (checked.get('report_id')!=report_id or not checked_environment.get('application')
                    or not z.read('README.txt').strip() or not checked_events
                    or len(checked_events)!=len(retained)):
                raise ValueError('Diagnostic ZIP content verification failed')
            for item in checked['files']:
                if z.getinfo(item['name']).file_size!=item['bytes']:
                    raise ValueError('Diagnostic ZIP manifest size mismatch')
        phase='atomic_publication'
        written_bytes=temp.stat().st_size
        os.replace(temp,target)
    except Exception as exc:
        try:exc.diagnostic_stage=phase
        except Exception:pass
        raise
    finally:
        try:temp.unlink(missing_ok=True)
        except OSError:pass
    return dict(report_id=report_id,status=manifest["status"],files=len(files),bytes=written_bytes,summary=note,target=str(target))


def export_failure_details(exc):
    """Copyable technical evidence; never infer disk capacity from a type."""
    from .event_log import exception_info
    chain=exception_info(exc)
    frames=[frame for item in chain.get('chain',[]) for frame in item.get('frames',[])]
    stage='collection' if any(f.get('function') in {'collect','snapshot','_session_files'} for f in frames) else 'export'
    stage=getattr(exc,'diagnostic_stage',stage)
    if not getattr(exc,'diagnostic_stage',None) and any(f.get('function') in {'writestr','_open_to_write','replace'} for f in frames):stage='write_or_package'
    reason='no_events' if isinstance(exc,ValueError) and '沒有可用事件' in str(exc) else type(exc).__name__
    details=dict(stage=stage,reason_code=reason,errno=getattr(exc,'errno',None),winerror=getattr(exc,'winerror',None),exception=chain)
    return dict(error=type(exc).__name__,stage=stage,reason_code=reason,
                details=json.dumps(details,ensure_ascii=False,indent=2))
