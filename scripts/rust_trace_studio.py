"""Process-local probes. Times in milliseconds from the start of one QTest action.

Use --profile for broad event instrumentation, --frames for desktop readback.
Both are intentionally separate from the low-overhead series.
"""
from collections import Counter
from functools import wraps
from time import perf_counter as clock
import pstats

from PySide6.QtCore import QEvent, QEventLoop, QObject, QPoint, QTimer, Qt
from PySide6.QtWidgets import QApplication


def top20(profile):
    rows = pstats.Stats(profile).stats
    return [dict(function=f'{path}:{line}:{name}', calls=n, cumulative_ms=round(cum*1000, 3),
                 self_ms=round(own*1000, 3))
            for (path, line, name), (_, n, own, cum, _) in
            sorted(rows.items(), key=lambda pair: pair[1][3], reverse=True)[:20]]


def barcode():
    # 12 bits at 25 fps with leading white, black and trailing black, white guards.
    bands = ['drawbox=0:70:320:40:black:fill']
    for i in range(16):
        if i in (1, 14):
            continue
        condition = '' if i in (0, 15) else f":enable='bitand(n,{1 << (i-2)})'"
        bands.append(f'drawbox={20*i}:70:20:40:white:fill{condition}')
    return ','.join(bands)


def read_frame(canvas):
    screen = canvas.screen()
    width = min(canvas.width(), round(canvas.height()*16/9))
    image = screen.grabWindow(int(canvas.winId()), (canvas.width()-width)//2,
                              canvas.height()//2, width, 2).toImage()
    return decode_frame(image)


def decode_frame(image):
    if image.width() < 16:
        return None
    values = [image.pixelColor(int((i+.5)*image.width()/16), image.height()//2).green() for i in range(16)]
    bits = [int(value > 128) for value in values]
    if bits[:2]+bits[-2:] != [1, 0, 0, 1] or any(65 < v < 190 for v in values):
        return None
    return sum(v << i for i, v in enumerate(bits[2:14]))


class DetailedApp(QApplication):
    trace = None
    watched = {getattr(QEvent.Type, name): name for name in
               'Paint Polish PolishRequest LayoutRequest Resize Show StyleChange Timer MetaCall UpdateRequest'.split()}

    def notify(self, receiver, event):
        trace = self.trace
        if trace is None or trace.current is None or not (name := self.watched.get(event.type())):
            return super().notify(receiver, event)
        key = name + '.' + type(receiver).__name__
        start = clock()
        try:
            return super().notify(receiver, event)
        finally:
            trace.events[key] += 1
            trace.event_ms[key] += (clock()-start)*1000


class Trace(QObject):
    ready_type = QEvent.Type(QEvent.registerEventType())
    current = None

    def __init__(self, page_type):
        super().__init__()
        from twobyteasr.projects.studio_runtime_state import ProjectStateRuntime, StateTransaction
        from twobyteasr.timeline import studio_clip_edit as edit, rust_bridge, rust_edit, studio_ripple_target
        from twobyteasr.timeline.razor_splice import RazorSplice
        from twobyteasr.studio import published_caption_edit as published
        from twobyteasr.studio.studio_video_canvas import MpvCanvas
        self.hook(page_type, '_dispatch_shortcut_key _run_shortcut_callback _commit_playhead_edit '
                  '_sequence_changed _refresh_video_transform_panel _schedule_autosave _autosave '
                  '_autosave_ready _refresh_edit_playback_state _seek _seek_immediate '
                  '_sync_multitrack_preview_at _video_clip_selected _schedule_render_refresh')
        self.hook(studio_ripple_target, 'resolve')
        self.hook(edit, '_working_copy _prepare_playhead_edit _prepare_ripple_ranges _finalize_edit clip_edit_command')
        self.hook(rust_edit, 'cut travel split delete caption_shift')
        self.hook(rust_bridge.RustHistory, 'seed _step get')
        self.hook(rust_bridge.RustTimeline, '_publish')
        for cls in (edit.ClipEditCommand, RazorSplice):
            self.hook(cls, '__init__ _apply')
        self.hook(StateTransaction, '_validate_and_commit')
        self.hook(ProjectStateRuntime, '_emit')
        self.hook(published, 'install_table_root publish publish_fields')
        self.hook(published.AfterCaptionPaint, 'schedule finish')
        self.hook(MpvCanvas, '_seek_now begin_seek_trace mark_seek_stage')

    def hook(self, owner, names):
        for name in names.split():
            original = getattr(owner, name)
            label = owner.__name__.split('.')[-1]+'.'+name
            setattr(owner, name, self.wrapper(original, label))

    def wrapper(self, original, label):
        @wraps(original)
        def call(*args, **kwargs):
            if self.current is None:
                return original(*args, **kwargs)
            if label.endswith('._step'):
                fn = args[1]

                @wraps(fn)
                def timed(*params):
                    start = clock()
                    result = fn(*params)
                    self.span('DLL.'+fn.__name__, start, result)
                    return result
                args = (args[0], timed, *args[2:])
            start = clock()
            try:
                return original(*args, **kwargs)
            finally:
                detail = None
                if label.endswith('.mark_seek_stage'):
                    active = args[0]._active_seek_trace
                    if active:
                        detail = [args[1], active['generation'], active.get('frame_pts')]
                elif label.endswith('._validate_and_commit'):
                    detail = args[0].state.revision
                self.span(label, start, detail)
        return call

    def attach(self, page):
        self.page = page
        self.timeline = page.timeline
        self.table = page.cue_table.viewport()
        self.hook(type(self.timeline), 'paintEvent refresh_media_graph set_visible_window _publish_clip_selection')
        for widget in (self.timeline, self.table, page.video, page):
            widget.installEventFilter(self)
        for obj, names in ((page.undo_stack, 'indexChanged cleanChanged'),
                           (page.cue_table.model(), 'modelReset dataChanged layoutChanged rowsInserted rowsRemoved'),
                           (page.cue_table.selectionModel(), 'selectionChanged currentChanged')):
            for name in names.split():
                getattr(obj, name).connect(self.signal(name))

    def signal(self, name):
        def observe(*args):
            if self.current is not None:
                self.span('Signal.'+name, clock())
        return observe

    def ms(self, stamp):
        return round(1000*(stamp-self.begin), 4)

    def span(self, label, start, detail=None):
        now = clock()
        self.spans.append((label, self.ms(start), self.ms(now), detail))

    def eventFilter(self, obj, event):
        if self.current is not None:
            kind = event.type()
            if kind in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.MouseMove,
                        QEvent.ShortcutOverride, QEvent.Shortcut):
                self.current.setdefault('input_ms', self.ms(clock()))
            elif kind == QEvent.Paint:
                region = event.region().boundingRect()
                widget = 'timeline' if obj is self.timeline else 'table' if obj is self.table else type(obj).__name__
                self.span('Paint.'+widget, clock(), [region.width(), region.height(), region == obj.rect()])
            elif kind in (QEvent.LayoutRequest, QEvent.Polish, QEvent.PolishRequest):
                self.span(kind.name+'.'+type(obj).__name__, clock())
        return False

    def event(self, event):
        if event.type() == self.ready_type:
            event.row['ready_ms'] = round((clock()-event.start)*1000, 4)
            return True
        return super().event(event)

    def start(self, op):
        self.events, self.event_ms = Counter(), Counter()
        self.spans = []
        self.current = dict(operation_id=op, spans=self.spans)
        self.begin = clock()
        return self.begin

    def post(self):
        event = QEvent(self.ready_type)
        event.row, event.start = self.current, self.begin
        QApplication.postEvent(self, event)

    def wait_frame(self):
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        from twobyteasr.timeline.studio_sequence_mapper import timeline_to_source
        target = timeline_to_source(sequence_of(self.page.project), self.timeline.playhead_ms)
        if target is None:
            return
        expected = self.current['expected_frame'] = target.source_ms//40
        loop = QEventLoop()
        poll = QTimer(loop)
        poll.setTimerType(Qt.PreciseTimer)
        deadline = clock()+.6

        def check():
            actual = read_frame(self.page.video)
            if actual is None and getattr(self, 'capture_dir', None):
                from PySide6.QtGui import QImage
                shot = self.capture_dir / (self.current['operation_id'] + '.png')
                try:
                    self.page.video.controller.screenshot_to_file(shot, mode='video', fast=True)
                    actual = decode_frame(QImage(str(shot)))
                    self.current['frame_source'] = 'mpv-video'
                except (OSError, RuntimeError, TimeoutError) as exc:
                    self.current['readback_error'] = str(exc)
            self.current['observed_frame'] = actual
            pending = getattr(getattr(self.page, '_after_caption_paint', None), 'pending', None)
            if actual == expected and not pending:
                self.current['correct_frame_ms'] = self.ms(clock())
                loop.quit()
            elif clock() > deadline:
                self.current['frame_timeout'] = True
                loop.quit()

        poll.timeout.connect(check)
        poll.start(10)
        loop.exec()
        poll.stop()

    def finish(self, sent):
        row, self.current = self.current, None
        row['qt_counts'] = dict(self.events)
        row['qt_inclusive_ms'] = {k: round(v, 3) for k, v in self.event_ms.items()}
        for label, start, end, detail in sorted(self.spans, key=lambda s: s[2]):
            if label.endswith('.paintEvent'):
                row.setdefault('timeline_ms', end)
                row['last_timeline_ms'] = end
            elif label == 'StateTransaction._validate_and_commit':
                row['state_ms'] = end
            elif label == 'AfterCaptionPaint.finish':
                row['deferred_ui_ms'] = end
            elif label.endswith('.mark_seek_stage') and detail and detail[0] == 'T3_seek_command_posted':
                row['seek_post_ms'] = end
        row['deferred_ui_pending'] = bool(getattr(getattr(self.page, '_after_caption_paint', None), 'pending', None))
        row['post_dispatch_ms'] = round(self.ms(sent[1])-self.ms(sent[0]), 4)
        return row
