"""Opt-in incremental handoff for a single, unchanged source timeline.

Only read_batch runs on the checkpoint worker. Deliver its immutable result via
a queued connection. All LiveEdit methods belong to the Studio thread.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt

from ..projects.document_read import read_records_only, read_selected
from ..projects.studio_project import StudioCue
from ..timeline.caption_locks import CaptionWrites, command_blocked
from ..timeline.studio_commands import SpliceCuesCommand


@dataclass(frozen=True)
class Ticket:
    session: str
    job: str
    source: str
    index: int
    version: str


@dataclass(frozen=True)
class Batch:
    ticket: Ticket
    rows: tuple[tuple[int, int, str, str, int], ...]

    def caption_writes(self):
        return CaptionWrites(destinations={row[3] for row in self.rows})


def read_batch(pipeline, ticket, kind, event):
    """Use the owning LongMediaPipeline's validator. Never submit work on a miss."""
    from ..recognition.streaming_recognition import _digest

    if (pipeline.context.job_id != ticket.job
            or _digest(pipeline.cache_context['identity']) != ticket.source):
        return None
    i, v = ticket.index, ticket.version
    key = f'r{i+1:03}'
    if (kind not in ('ready_shard_completed', 'ready_shard_cache_hit')
            or event.get('shard_id') != key or event.get('input_version') != v):
        return None
    with pipeline.lock:
        spec = pipeline.inputs.get(i, {})
        if spec.get('version') != v or getattr(pipeline, 'recording_mode', False):
            return None
        path = pipeline.root / f'{key}-{v}.json'
    result = pipeline._load(path, v)
    if result is None or result.index != i or len(result.cues) != event.get('cues', len(result.cues)):
        return None
    with pipeline.lock:
        if pipeline.inputs.get(i, {}).get('version') != v:
            return None
    try:
        rows = tuple(sorted(
            (round(c.start*1000), round(c.end*1000), c.text, c.speaker or 'S00', int(c.cue_id))
            for c in result.cues))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return Batch(ticket, rows)


LABELS = {'asr':'识别', 'grouped':'断句', 'polished':'校对', 'proxy':'代理', 'waveform':'波形'}
STATES = {'waiting':'等待', 'ready':'待接入', 'inserted':'已接入', 'protected':'保留原稿',
          'locked':'轨道已锁', 'silent':'无字幕', 'failed':'待检查', 'cancelled':'已取消',
          'stale':'工程已切换', 'busy':'等待编辑完成', 'redo':'保留重做'}


class LiveEdit:
    def __init__(self, page, job, source, ranges, *, receipt=None, total=None):
        self.page, self.project = page, page.project
        self.job, self.source = job, source
        self.media = (self.project.media.path, self.project.media.fingerprint)
        self.ranges = [None]*total if ranges is None else tuple((int(a), int(b)) for a,b in ranges)
        if not job or not source or not self.ranges or ranges is not None and any(
                a < 0 or a >= b or i and self.ranges[i-1][1] > a
                for i,(a,b) in enumerate(self.ranges)):
            raise ValueError('invalid task or ranges')
        self.identity = [job, source, self.project.project_id, list(self.media), [list(r) for r in self.ranges] if ranges is not None else total]
        self.consumed = set()
        if receipt is not None:
            if (receipt['identity'] != self.identity or not isinstance(receipt['consumed'], list)
                    or any(type(i) is not int or not 0 <= i < len(self.ranges) for i in receipt['consumed'])):
                raise ValueError('unrelated handoff receipt')
            self.consumed.update(receipt['consumed'])
        self.versions = {}
        self.pending = OrderedDict()
        self.failed = set()
        self.started = set()
        self.progress = [dict.fromkeys(LABELS, 0) for _ in self.ranges]
        self.states = ['protected' if i in self.consumed else 'waiting' for i in range(len(self.ranges))]
        self.session = uuid4().hex
        self.revision = 0

    def snapshot(self):
        """Store with the job, separate from the project. Undo never rearms an import."""
        return dict(identity=self.identity, consumed=sorted(self.consumed))

    def cancel(self):
        self.revision += 1
        self.session = ''
        self.pending.clear()

    def resume(self):
        if not self.session and self.matches():
            self.revision += 1
            self.session = uuid4().hex
            self.failed.clear()
            for i in self.versions:
                if i not in self.consumed:
                    self.states[i] = 'waiting'

    def expect(self, i, version):
        """Bind only from current task state, never from an untrusted late reply."""
        if not self.session or not self.matches() or not 0 <= i < len(self.ranges) or not version:
            raise ValueError('inactive shard')
        if self.versions.get(i) != version:
            self.revision += 1
            self.pending.pop(i, None)
            self.versions[i] = version
            self.failed.discard(i)
            if i not in self.consumed:
                self.states[i] = 'waiting'
                self.started.difference_update((i, k) for k in LABELS)
                self.progress[i] = dict.fromkeys(LABELS, 0)
        return self.ticket(i)

    def ticket(self, i):
        return Ticket(self.session, self.job, self.source, i, self.versions[i])

    def matches(self):
        return (self.page.project is self.project and self.project.project_id == self.identity[2]
                and self.media == (self.project.media.path, self.project.media.fingerprint))

    def current(self, ticket):
        return bool(self.session and self.matches()
                    and ticket.index in self.versions and ticket == self.ticket(ticket.index))

    def bind_shard(self, record, index):
        """Use a snapshot from TaskJournal, including queued shards restored by cache hits."""
        if record['job_id'] != self.job or not self.matches():
            raise ValueError('wrong task or project')
        shard = record['task']['shards'][f'r{index+1:03}']
        ticket = self.expect(index, shard['version'])
        if shard['status'] == 'failed' and index not in self.consumed:
            self.failed.add(index)
            self.pending.pop(index, None)
            self.states[index] = 'failed'
            self.revision += 1
        return ticket

    def update(self, ticket, phase, percent):
        if self.current(ticket) and phase in LABELS:
            row = self.progress[ticket.index]
            value = max(row[phase], min(100, int(percent)))
            if value != row[phase]:
                self.revision += 1
                row[phase] = value

    def status(self, i):
        state = self.states[i]
        if not self.matches():
            state = 'stale'
        elif not self.session and i not in self.consumed:
            state = 'cancelled'
        def display(k):
            if k in getattr(self,'media_values',{}):
                return self.media_values[k]
            if (i, k) in self.started and not self.progress[i][k]:
                return '待确认'
            return f'{self.progress[i][k]}%'
        values = ' · '.join(f'{name} {display(k)}' for k,name in LABELS.items())
        return f'第 {i+1} 段　{STATES[state]}　{values}'

    def event(self, ticket, kind, payload):
        """Forward events with the ticket captured at dispatch. A phase end alone
        isn't proof of success (long_pipeline_progress also fires on errors)."""
        if not self.current(ticket):
            return
        i = ticket.index
        if kind == 'long_pipeline_progress' and payload.get('request_index') == i:
            if payload.get('phase') in ('grouped', 'polished'):
                self.started.add((i, payload['phase']))
                self.revision += 1
        elif (payload.get('shard_id') == f'r{i+1:03}'
              and payload.get('input_version') == ticket.version):
            if kind == 'ready_shard_queued':
                self.update(ticket, 'asr', 100)
            elif kind == 'ready_shard_failed' and i not in self.consumed:
                self.pending.pop(i, None)
                self.failed.add(i)
                self.states[i] = 'failed'
                self.revision += 1

    def offer(self, batch):
        if batch is None or not self.current(batch.ticket):
            return False
        i = batch.ticket.index
        if i in self.consumed or i in self.pending or i in self.failed:
            return False
        for phase in ('asr','grouped','polished'):
            self.update(batch.ticket, phase, 100)
        self.revision += 1
        self.pending[i] = batch
        self.states[i] = 'ready'
        return True

    def protect(self, start, end):
        """Call for source edits, including deletions which leave no row to inspect."""
        for i,span in enumerate(self.ranges):
            if span and span[0] < end and span[1] > start:
                self.pending.pop(i, None)
                self.revision += 1
                self.consumed.add(i)
                self.states[i] = 'protected'

    def tick(self, *, busy=False):
        if not self.matches() or getattr(self.page, '_close_requested', False):
            self.cancel()
            return
        stack = self.page.undo_stack
        if (busy or not self.pending or getattr(stack, 'macro_depth', 0)
                or getattr(self.page, '_caption_split_session', None) is not None
                or getattr(self.project, '_caption_preview_active', False)):
            return
        i, batch = self.pending.popitem(last=False)
        if not self.current(batch.ticket):
            return
        if command_blocked(self.project, batch, self.page):
            state = 'locked'
        elif stack.canRedo():
            state = 'redo'
        else:
            state = self._insert(i, batch.rows)
        if self.states[i] != state:
            self.revision += 1
        self.states[i] = state
        if state in ('locked', 'redo'):
            self.pending[i] = batch
        elif state != 'failed':
            self.consumed.add(i)
        return state

    def _insert(self, i, rows):
        if not rows:
            return 'silent'
        a,b = self.ranges[i]
        if any(not a <= start < end <= b or not isinstance(text, str) or not text.strip()
               or not isinstance(speaker, str) for start,end,text,speaker,_ in rows):
            return 'failed'
        position = 0
        for cue in read_records_only(self.project):
            if cue.start_ms < b and cue.end_ms > a:
                return 'protected'
            if cue.start_ms < a:
                position += 1
        cues = [StudioCue(f'live-{self.job}-{i}-{key}', start, end, text, speaker)
                for start,end,text,speaker,key in rows]
        if read_selected(self.project, (c.id for c in cues)):
            return 'protected'
        try:
            command = SpliceCuesCommand(self.project, position, 0, cues, f'接入第 {i+1} 段字幕')
            if command_blocked(self.project, command, self.page):
                return 'locked'
            self.page.undo_stack.push(command)
        except (RuntimeError, ValueError):
            return 'failed'
        return 'inserted' if len(read_selected(self.project, (c.id for c in cues))) == len(cues) else 'failed'


class LiveEditPump(QObject):
    """Connect worker output to Studio without polling files on the GUI thread."""
    received = Signal(object)
    progress = Signal(object, str, int)
    unavailable = Signal(object)

    def __init__(self, live, busy, *, parent=None):
        super().__init__(parent)
        self.live, self.busy = live, busy
        page = live.page
        if getattr(page, '_live_edit_pump', None) is not None:
            raise ValueError('detach previous handoff first')
        self.old_note = getattr(page, '_recognition_lane_note', None)
        label = getattr(page, 'recognition_chip_label', None)
        self.old_tip = label.toolTip() if label is not None else ''
        page._live_edit_pump = self
        self.last = self.rendered = None
        self.received.connect(self._receive, Qt.ConnectionType.QueuedConnection)
        self.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        self.unavailable.connect(self._unavailable, Qt.ConnectionType.QueuedConnection)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)
        self.timer.start(40)

    def checkpoint(self, pipeline, ticket, kind, payload):
        """Worker entry point. A missing checkpoint is visible, never retried here."""
        if (kind not in ('ready_shard_completed', 'ready_shard_cache_hit')
                or payload.get('input_version') != ticket.version
                or payload.get('shard_id') != f'r{ticket.index+1:03}'):
            return
        batch = read_batch(pipeline, ticket, kind, payload)
        if batch is None:
            self.unavailable.emit(ticket)
        else:
            self.received.emit(batch)

    @Slot(object)
    def _unavailable(self, ticket):
        live = self.live
        i = ticket.index
        if live.current(ticket) and i not in live.consumed and i not in live.pending:
            live.states[i] = 'failed'
            live.revision += 1

    @Slot(object)
    def _receive(self, batch):
        self.live.offer(batch)

    @Slot(object, str, int)
    def _progress(self, ticket, phase, percent):
        self.live.update(ticket, phase, percent)

    def step(self):
        live = self.live
        page = live.page
        if not live.matches() or getattr(page, '_close_requested', False):
            self.close()
            return
        if getattr(page, '_recognition_cancelling', False) and live.session:
            live.cancel()
        if self.busy():
            return
        live.tick()
        if not live.matches():
            self.close()
            return
        if isinstance(live, StudioShards):
            live.media_status()
        owner = getattr(page, '_live_edit_task', None)
        if owner and owner.pump is self and owner.finished:
            if not live.pending or all(live.states[i] in ('locked','redo') for i in live.pending):
                finish(page, owner.snapshot)
                return
        if self.rendered == live.revision:
            return
        self.rendered = live.revision
        text = '\n'.join(live.status(i) for i in range(len(live.ranges)))
        if text != self.last:
            self.last = text
            count = sum(state == 'inserted' for state in live.states)
            page.set_recognition_lane_note(getattr(live,'fault','') or f'已接入 {count}/{len(live.ranges)} 段')
            label = getattr(page, 'recognition_chip_label', None)
            if label is not None:
                label.setToolTip(text)
                bar = getattr(page, 'live_edit_bar', None)
                if bar is not None:
                    remaining = next((i for i in range(len(live.states)) if i not in live.consumed),None)
                    label.setText(getattr(live,'fault','') or f'已接入 {count}/{len(live.ranges)} 段'
                                  + (f' · 第 {remaining+1} 段 {STATES[live.states[remaining]]}' if remaining is not None else ''))
                    if remaining is not None and not getattr(live, 'fault', ''):
                        label.setText(label.text() + '\n' + live.status(remaining).split('　')[-1])
                    bar.show()

    def close(self):
        self.timer.stop()
        self.live.cancel()
        page = self.live.page
        if getattr(page, '_live_edit_pump', None) is self:
            page._live_edit_pump = None
            if getattr(page,'live_edit_bar',None) is not None:
                page.live_edit_bar.hide()
            if self.live.matches() and not getattr(page, '_close_requested', False):
                page.set_recognition_lane_note(self.old_note)
                label = getattr(page, 'recognition_chip_label', None)
                if label is not None and label.toolTip() == self.last:
                    label.setToolTip(self.old_tip)

class StudioShards(LiveEdit):
    """One durable consumption record per job, even if its edit is later undone."""

    def __init__(self, page, job, snapshot, total):
        from ..recognition.task_journal import TaskJournal, digest
        self.path = TaskJournal(job).directory / 'studio-shards.json'
        self.duration = snapshot['duration_ms']
        self.sequence = snapshot.get('sequence')
        self.generation = page.session.generation
        self.source_revisions = {}
        self.fault = ''
        receipt = None
        if self.path.exists():
            record = json.loads(self.path.read_text(encoding='utf8'))
            receipt = record['receipt']
            if not isinstance(receipt, dict) or digest(receipt) != record['digest']:
                raise ValueError('分片接入记录损坏')
        # Ranges are discovered from validated caption times, never duration/total.
        super().__init__(page, job, snapshot['fingerprint'], None, receipt=receipt, total=total)
        self.manual = [(c['start_ms'], c['end_ms']) for c in snapshot.get('project', {}).get('cues', ())]
        self.applied = set()
        self.media_values = {}
        self.media_poll = 0

    def media_status(self):
        import re
        from time import monotonic
        if monotonic() < self.media_poll:
            return
        self.media_poll = monotonic()+0.25
        path = self.project.media.path
        kind = getattr(self.page, '_preview_source_kinds', {}).get(path)
        status = '已就绪' if kind == 'proxy' else '未启用'
        if kind != 'proxy':
            from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
            info = GLOBAL_INDEXED_MEDIA.status(path)
            if info.get('state') == 'RUNNING':
                status = f"索引 {round(100*info['progress'])}%"
        wave = getattr(self.page.timeline, 'waveform_state', '')
        note = str(getattr(self.page, '_waveform_last_progress_text', ''))
        match = re.search(r'(\d+)%', note)
        values = dict(proxy=status, waveform=('不可用' if wave=='ERROR' else
            '100%' if getattr(self.page,'_completed_waveform_progress',None) else
            match.group() if match else '就绪' if wave=='READY' else '等待'))
        if values != self.media_values:
            self.media_values = values
            self.revision += 1

    def matches(self):
        return super().matches() and self.page.session.generation == self.generation

    def persist(self, *extra):
        from ..storage.atomic_files import write_text_atomic
        from ..recognition.task_journal import digest
        receipt = self.snapshot()
        receipt['consumed'] = sorted(self.consumed.union(extra))
        write_text_atomic(self.path, json.dumps(dict(receipt=receipt,digest=digest(receipt))))

    def _insert(self, i, rows):
        if self.sequence:
            from ..timeline.studio_edit_sequence import sequence_of
            if sequence_of(self.project).to_dict() != self.sequence:
                self.fault = '剪辑时间轴已变，余下分片留在完整结果'
                return 'protected'
        if rows:
            a, b = min(row[0] for row in rows), max(row[1] for row in rows)
            if a < 0 or b > self.duration or not a < b:
                return 'failed'
            self.ranges[i] = (a,b)
            if any(start < b and end > a for start,end in self.manual):
                return 'protected'
        try:
            # Write ahead. A crash must not resurrect deleted/undone captions.
            self.persist(i)
        except OSError as error:
            self.fault = f'接入记录写入失败，未改字幕：{error}'
            return 'failed'
        outcome = super()._insert(i, rows)
        if outcome in ('failed','locked'):
            try:
                self.persist()
            except OSError:
                self.fault = '接入记录未确认，请保留当前剪辑并检查完整结果'
        if outcome == 'inserted':
            self.fault = ''
            self.applied.add(i)
        return outcome


class StudioTask:
    def __init__(self, page, job, snapshot):
        self.page, self.project, self.job = page, page.project, job
        self.snapshot = snapshot
        self.generation = page.session.generation
        self.pump = None
        self.problem = ''
        self.attempted = False
        self.finished = False

    def current(self):
        return (self.page.project is self.project and self.page.session.generation == self.generation
                and self.project.project_id == self.snapshot['project_id']
                and not getattr(self.page, '_close_requested', False))

    def busy(self):
        from PySide6.QtWidgets import QApplication
        return bool(getattr(self.page, '_caption_draft', None) or QApplication.mouseButtons() or getattr(self.page.timeline, '_inline_editor', None)
                    or getattr(self.page, '_caption_edit_locked', False)
                    or getattr(self.page, '_canvas_editor', None)
                    or getattr(self.page, '_caption_submitting', False))

    def event(self, kind, payload):
        if not self.current() or self.job != payload.get('job_id'):
            return
        if kind in ('media_cancelled','queue_cancelled','media_failed','queue_failed'):
            detach(self.page)
            return
        meta = payload.get('studio_shard')
        if payload.get('studio_shard_error'):
            self.problem = '分片验证失败，完整结果另存'
            self.page.set_recognition_lane_note(self.problem)
        if not isinstance(meta,dict) or meta.get('source') != self.snapshot['fingerprint'] or meta.get('project') != self.project.project_id:
            return
        self.attempted = True
        try:
            i, total = meta['index'], meta['total']
            if type(i) is not int or type(total) is not int or not 0 <= i < total <= 10000 or payload['shard_id'] != f'r{i+1:03}':
                raise ValueError('分片编号无效')
            if self.pump is None:
                live = StudioShards(self.page,self.job,self.snapshot,total)
                self.pump = LiveEditPump(live,self.busy,parent=self.page)
            live = self.pump.live
            if not live.session or total != len(live.ranges):
                raise ValueError('分片清单已变')
            rev = meta['revision']
            if type(rev) is not int or rev < 0:
                raise ValueError('分片版本无效')
            prior = live.source_revisions.get(i,-1)
            version = payload['input_version']
            if rev < prior or (rev == prior and live.versions.get(i) != version):
                return
            live.source_revisions[i] = rev
            ticket = live.expect(i,version)
            live.event(ticket,kind,payload)
            if meta.get('error'):
                self.pump._unavailable(ticket)
                self.problem = str(meta['error'])
            elif 'rows' in meta and kind in ('ready_shard_completed', 'ready_shard_cache_hit'):
                rows = tuple(tuple(row) for row in meta['rows'])
                if any(len(row) != 5 or type(row[0]) is not int or type(row[1]) is not int
                       or type(row[4]) is not int or not isinstance(row[2], str)
                       or not isinstance(row[3], str) for row in rows):
                    raise ValueError('分片字幕格式无效')
                live.offer(Batch(ticket,tuple(sorted(rows))))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.problem = f'无法接入分片，保留完整结果：{exc}'
            self.page.set_recognition_lane_note(self.problem)


def begin(page, job, snapshot):
    detach(page)
    if snapshot.get('live_edit') and page.project and page.project.project_id == snapshot['project_id']:
        page._live_edit_task = StudioTask(page,job,snapshot)


def detach(page):
    task = getattr(page, '_live_edit_task', None)
    if task is not None:
        page._live_edit_task = None
        if task.pump:
            task.pump.close()
            task.pump.deleteLater()


def finish(page, snapshot):
    """Untouched unsupported sources retain Studio's verified whole-file merge."""
    task = getattr(page, '_live_edit_task', None)
    if task is None or task.snapshot is not snapshot:
        return True
    current = task.current()
    live = task.pump.live if task.pump else None
    if current and live and live.pending and not task.finished:
        task.finished = True
        page.save_state.setText('完整结果已保存，正在等待当前编辑完成再接入分片')
        return True
    if current and live and (live.pending or live.applied or live.consumed):
        message = f'已接入 {len(live.applied)}/{len(live.ranges)} 段，保留当前剪辑。完整结果可在完成页查看。'
    else:
        message = task.problem or '未接入分片，请在完成页查看完整结果。'
    detach(page)
    if not current:
        return True
    if not task.attempted and not task.problem:
        return False
    page._recognition_replace_baseline_ids = None
    page.save_state.setText(message)
    page._recognition_status_sticky = message
    page._recognition_stage_message = message
    page._update_recognition_elapsed(force=True)
    return True


def resume_context(page, options):
    """Restore only a resumed job belonging to the actual open document."""
    from pathlib import Path
    snap = json.loads(options.recognition_snapshot_json)
    if not snap.get('live_edit') or page is None or page.project is None:
        return None
    if (page.project.project_id != snap['project_id'] or not page.project_path
            or Path(page.project_path).resolve() != Path(snap['project_path']).resolve()):
        return None
    page._recognition_running = True
    page._recognition_cancelling = False
    page._recognition_subtitle_task = None
    page._recognition_show_status('正在恢复识别分片')
    return dict(snapshot=snap,project_id=snap['project_id'],project_path=snap['project_path'],
                media_path=page.project.media.path,recognition_purpose='final',audio_lanes=[])

