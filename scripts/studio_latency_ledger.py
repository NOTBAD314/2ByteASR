"""Optional wall/CPU ledger for verify_document_matched.py. Not loaded by the app.

Only the GUI thread's exclusive wall spans can be summed. The nested record
of IPC is an envelope, not another time to add. CPU ns on Windows may have
coarse accounting; thread cycles are recorded separately by the driver.
"""
import functools
import threading
from time import perf_counter_ns, thread_time_ns

book = None
stack = []
owner = threading.get_ident()


def begin(kind):
    if book is None or threading.get_ident() != owner:
        return None
    token = [book, kind, perf_counter_ns(), thread_time_ns(), 0, 0]
    stack.append(token)
    return token


def finish(token):
    if token is None:
        return
    result, kind, tick, cpu, nested, nested_cpu = token
    wall, used = perf_counter_ns() - tick, thread_time_ns() - cpu
    if stack.pop() is not token:
        raise RuntimeError("Unbalanced measurement")
    if stack:
        stack[-1][4] += wall
        stack[-1][5] += used
    row = result.setdefault('spans', {}).setdefault(kind,[0,0,0])
    row[0] += 1
    row[1] += wall - nested
    row[2] += used - nested_cpu
    result.setdefault('timeline', []).append((kind, tick, tick + wall, len(stack)))


def wrap(target, method, name):
    original = getattr(target, method)

    @functools.wraps(original)
    def measured(*args, **kwargs):
        token = begin(name)
        try:
            value = original(*args, **kwargs)
            if name == 'ipc' and token is not None:
                token[0].setdefault('wire', []).append(dict(operation=args[1] if len(args)>1 else kwargs.get("op"), **args[0].transport_stats))
            return value
        finally:
            finish(token)
    setattr(target, method, measured)


def application(base):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import native_intent, studio_playback_flow, document_client
    from twobyteasr.timeline import native_projection
    from twobyteasr.studio.studio_cue_table import CueTableModel
    for mod, method, kind in [
        (document_client.DocumentClient,'request','ipc'),
        (native_intent,'push','intent'),
        (native_intent,'refresh','refresh'),
        (native_projection,'apply_patch','projection'),
        (studio_playback_flow.StudioPlaybackFlowMixin,'_seek','seek'),
    ]:
        wrap(mod,method,kind)
    init = CueTableModel.__init__

    def record(name, count=1):
        if book is not None and threading.get_ident() == owner:
            book[name] = book.get(name,0) + count

    def on_data(first,last,*_):
        record('dataChanged')
        record('rows_changed', last.row()-first.row()+1)

    def model_init(self,*args,**kwargs):
        init(self,*args,**kwargs)
        self.modelReset.connect(lambda:record('model_reset'))
        self.dataChanged.connect(on_data)

    CueTableModel.__init__ = model_init
    names = {QEvent.Paint:'paint', QEvent.UpdateRequest:'update', QEvent.LayoutRequest:'layout',
             QEvent.MetaCall:'queued', QEvent.Timer:'timer', QEvent.KeyPress:'key',
             QEvent.MouseButtonPress:'mouse', QEvent.MouseButtonRelease:'mouse'}
    class Metered(base):
        def notify(self, receiver, event):
            if book is None or threading.get_ident() != owner:
                return super().notify(receiver,event)
            code = event.type()
            if code == QEvent.Polish and isinstance(receiver,QWidget):
                record('widget_polish')
            kind = names.get(code)
            if kind is None:
                return super().notify(receiver,event)
            if kind == 'paint':
                kind += '.' + type(receiver).__name__
                record('paint_pixels',sum(r.width()*r.height() for r in event.region()))
            token = begin(kind)
            try:
                return super().notify(receiver,event)
            finally:
                finish(token)
    return Metered

def summarize(file):
    """Export disjoint GUI wall time by operation, plus separate overlapping IPC counters."""
    import collections
    import json
    import math
    from pathlib import Path
    report = json.loads(Path(file).read_bytes())
    if report.get('errors') or not report.get('completed') or not report.get('rows'):
        raise ValueError('A completed matched run is required')
    transactions = Path(file).parent/'profile/rust-transactions.jsonl'
    core = []
    if transactions.exists():
        for raw in transactions.read_bytes().splitlines():
            event = json.loads(raw)
            if event['op'] in ('studio_native', 'studio_checkout'):
                core.append(event)
    consumed = 0
    groups = collections.defaultdict(list)
    for row in report['rows']:
        ledger = row['ledger']
        spans = ledger['spans']
        elapsed = row['elapsed']
        sample = dict(wall_ms=elapsed, ui_mcycles=row['ui_mcycles'], gc_ms=row['gc_ms'])
        for key, (_, wall, cpu) in spans.items():
            category = key.split('.')[0]
            for unit, value in (('wall', wall), ('thread', cpu)):
                column = f'{category}_{unit}_ms'
                sample[column] = sample.get(column, 0) + value/1e6
        measured = sum(w for _,w,_ in spans.values())/1e6
        if not 0 <= measured-elapsed < max(2,elapsed*.1):
            raise ValueError(f"Clock mismatch {measured} vs {elapsed}")
        sample['meter_margin_ms'] = measured-elapsed
        for col in ('dataChanged','rows_changed','model_reset','widget_polish','paint_pixels'):
            sample[col] = ledger.get(col,0)
        for col in ('request_bytes','response_bytes','encode_ms','decode_ms','roundtrip_ms'):
            sample[col] = sum(m[col] for m in ledger.get('wire',()))
        sample['requests'] = len(ledger.get('wire',()))
        # Nested core and wire data are already inside ipc_wall_ms.
        for wire in ledger.get('wire', ()):
            if wire['operation'] in ('studio_native','studio_checkout'):
                tx = core[consumed]
                consumed += 1
                if (tx['op'] != wire['operation'] or tx['revision'] != consumed
                        or any(tx[k] != wire[k] for k in ('roundtrip_ms','request_bytes','response_bytes'))):
                    raise ValueError('Revision or transport mismatch')
                sample['worker_core_ms'] = tx['core_us']/1000
                sample['other_wire_ms'] = sample['roundtrip_ms'] - sample['worker_core_ms']
                sample['shifted'] = tx['shifted']
        groups[row['name']].append(sample)
    if consumed != len(core):
        raise ValueError('Unmatched native edits')

    def stats(values):
        ordered = sorted(values)
        return {f'p{pct}':round(ordered[math.ceil(len(values)*pct/100)-1],4)
                for pct in (50,95,99,100)}
    return {op: dict(n=len(samples), **{col:stats([s.get(col,0) for s in samples])
                                       for col in sorted(set().union(*samples))})
            for op,samples in groups.items()}


if __name__ == '__main__':
    import json
    import sys
    print(json.dumps(summarize(sys.argv[1]), indent=2))
