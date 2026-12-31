"""Shared, session-local quality queue. No inference, learning or project storage."""
from __future__ import annotations

from pprint import pformat

from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QPlainTextEdit,
    QPushButton, QSplitter, QVBoxLayout,
)

from ..subtitle_rules import listen_candidates as lc, listen_label_set
from ..subtitle_rules.studio_qc import review_candidates
from ..timeline.listen_commands import locked_reason
from .studio_reasr import protected_reasr_ids


def categories(item):
    ev = item['evidence']
    labels = [ev['proof_label']] if ev.get('proof_label') else []
    if ev.get('unmatched_ms'):
        labels.append('疑似漏字')
    if ev.get('issue', {}).get('kind') == 'terminology_mismatch':
        labels.append('人名与术语')
    for kind in (item['kind'], *ev.get('merged', ())):
        name = {'speech_gap': '疑似漏字', 'word_timing': '时序异常',
                'line_break': '断句异常', 'wrong_owner': '断句异常',
                'model_dispute': '模型分歧', 'repeated': '疑似重字'}.get(kind)
        labels.append(name or lc.kind_label(kind))
    return tuple(dict.fromkeys(labels))


def support(item):
    """Two distinct readings, or direct measurements. Never infer correctness from a vote."""
    ev = item['evidence']
    primary = ev.get('primary') or {}
    readings = [(primary.get('model'), primary.get('text')),
                ('firered', (ev.get('firered') or {}).get('text'))]
    readings.extend((v.get('model'), v.get('text')) for v in ev.get('others', ()) if isinstance(v, dict))
    known = {(str(m).lower(), t) for m, t in readings if m and isinstance(t, str) and t.strip()}
    if len({m for m, _ in known}) > 1 and len({t for _, t in known}) > 1:
        return 2, '可核对模型原文'
    if ev.get('word_span_ms') and 'start_delta_ms' in ev:
        return 2, '可对照原词时间'
    if ev.get('unmatched_ms'):
        return 2, '重叠识别窗有新文字' if item.get('reason', {}).get('code') == 'overlapping_window' else '分窗复听有新文字'
    if ev.get('overlap_ms'):
        return 2, '字幕区间重叠'
    if ev.get('range_basis') != 'estimated' and (
            ev.get('words') and item['kind'] == 'word_timing'
            or ev.get('coverage') and ev.get('firered', {}).get('text')):
        return 2, '有字时或空段听写'
    if ev.get('proposals') or known or ev.get('issue') or ev.get('sound') or ev.get('words') or ev.get('coverage'):
        return 1, '线索有限'
    return 0, '无可核对资料'


def ranked(items):
    unique = {}
    for item in items:
        if item['state'] != 'open':
            continue
        key = (item['cue_id'], item['kind'], tuple(item['span'] or ()),
               tuple(item['source_range']), item['id'] if item['cue_id'] is None else None)
        if key not in unique or support(item) > support(unique[key]):
            unique[key] = item
    return sorted(unique.values(), key=lambda x: (-support(x)[0], -x['priority'], x['time_ms'], x['id']))


def protected(page, cue):
    if not cue or not cue.text.strip():
        return '留空或无对应字幕'
    if getattr(cue, 'original_text', '') and cue.text != cue.original_text:
        return '已修改的字幕，仅供复核'
    if getattr(page, '_caption_draft', None) is not None:
        return '请先结束编辑'
    reason = locked_reason(page.project, cue, page)
    if reason:
        return reason
    if protected_reasr_ids(page.project, [cue], page.timeline.locked_speakers):
        return '人工编辑、已确认或已锁定'
    return ''


def choices(page, item):
    cue = page._cue_lookup.get(item['cue_id'])
    reason = protected(page, cue)
    if reason:
        return [], reason
    if cue.text != item['text']:
        return [], '字幕已变动'
    result = []
    marks = page._review_suggestions_for(cue, review_candidates(page.project, cue), complete=True)
    for mark in marks:
        if mark.kind not in ('model', 'glossary'):
            continue
        span = item.get('span')
        if span and (mark.end < span[0] or mark.start > span[1]
                     or mark.start < mark.end and (mark.end == span[0] or mark.start == span[1])):
            continue
        if mark.kind == 'model' and not support(item)[0]:
            continue
        for index, option in enumerate(mark.options):
            value = mark.apply(cue.text, index)
            if value.strip() and value != cue.text:
                result.append((mark, index, value))
    return result, '' if result else '仅供试听或定位，暂无可采用的局部建议'


def commit(page, item, choice):
    from ..recognition.asr_source_evidence import current_suggestion_option
    if choice not in choices(page, item)[0]:
        return False
    cue = page._cue_lookup[item['cue_id']]
    mark, index, value = choice
    target = page._resolve_caption_edit_target(cue.id, 'original')
    if (not target or target.cue_id != cue.id or target.layer != 'original'
            or target.read(page.project) != item['text']
            or not current_suggestion_option(page.project, cue, mark, index)):
        return False
    return page._commit_target_text_patch(
        target, mark.start, mark.end, mark.options[index].text, kind=mark.kind,
        options={mark.original, *(o.text for o in mark.options)}, label='智慧复核采用'
    ) and target.read(page.project) == value


def add_entry(menu, page):
    action = menu.addAction('字幕质量 · 智慧复核…')
    action.setEnabled(page.project is not None and listen_label_set.info(page.project) is None)
    project, generation = page.project, page.session.generation
    action.triggered.connect(lambda: page._open_quality_review(project, generation))
    menu.addSeparator()


def open_queue(page):
    if page.project is not None and listen_label_set.info(page.project) is None:
        dialog = QualityReview(page)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()


class QualityReview(QDialog):
    def __init__(self, page, *, proof=False):
        super().__init__(page.owner if proof else page)
        self.proof = proof
        # The existing assistant guard refuses press/set throughout a listen panel.
        self.setObjectName('listenPanel')
        self.page, self.project = page, page.project
        self.generation = page.generation if self.proof else page.session.generation
        self.player = None
        self.skipped = set()
        self.closed = False
        self.history = []
        self.future = []
        self.setWindowTitle('字幕质量 · 智慧复核')
        self.resize(930, 530)
        box = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        heading = QHBoxLayout()
        heading.addWidget(self.summary, 1)
        self.trace_button = QPushButton('追溯原词  F7')
        self.trace_button.setAutoDefault(False)
        self.trace_button.clicked.connect(self.trace_current)
        heading.addWidget(self.trace_button)
        box.addLayout(heading)
        split = QSplitter()
        self.rows = QListWidget()
        self.rows.setSpacing(3)
        self.rows.currentRowChanged.connect(self.detail)
        self.rows.setAccessibleName('按证据排序的疑点')
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        split.addWidget(self.rows)
        split.addWidget(self.notes)
        split.setSizes([330, 600])
        box.addWidget(split, 1)
        self.options = QComboBox()
        self.options.setAccessibleName('选择要采用的改法')
        self.options.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.addWidget(self.options)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        bar = QHBoxLayout()
        box.addLayout(bar)
        self.buttons = []
        self.keys = {QKeySequence('F7')[0].toCombined(): self.trace_button}
        self.composing = None
        for label, key, handler in (
            ('前后句原音', 'F4', self.play), ('定位', 'F5', self.locate),
            ('同类预览', 'F6', self.preview), ('采用', 'Ctrl+Return', self.adopt),
            ('略过', 'Ctrl+K', self.skip), ('撤销', 'Ctrl+Z', self.undo),
            ('重做', 'Ctrl+Y', self.redo),
        ):
            button = QPushButton(f'{label}  {key}')
            button.setAutoDefault(False)
            button.clicked.connect(handler)
            self.keys[QKeySequence(key)[0].toCombined()] = button
            bar.addWidget(button)
            self.buttons.append(button)
        for target in (self, self.rows, self.notes, self.options, self.trace_button, *self.buttons):
            target.installEventFilter(self)
        self.finished.connect(self.shutdown)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.live)
        self.timer.start(200)
        from ..design.studio_theme import apply_secondary_surface_theme
        apply_secondary_surface_theme(self)
        self.reload()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.InputMethod:
            self.composing = watched if event.preeditString() else None
        elif event.type() == QEvent.FocusOut and watched is self.composing:
            self.composing = None
        # A Studio shortcut (e.g. Ctrl+K splits video) must never win inside this modal.
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            button = self.keys.get(event.keyCombination().toCombined())
            if button is not None:
                event.accept()
                if self.composing is not None:
                    return True
                if event.type() == QEvent.KeyPress and not event.isAutoRepeat() and self.live():
                    button.click()
                return True
        return super().eventFilter(watched, event)

    def live(self):
        if self.closed:
            return False
        generation = self.page.generation if self.proof else self.page.session.generation
        if generation == self.generation and self.page.project is self.project:
            return True
        self.reject()
        return False

    def shutdown(self, *_):
        self.closed = True
        self.timer.stop()
        if self.player:
            self.player.shutdown()
            self.player = None

    def following(self, key):
        # Keep the old ranking across edits, even if the current issue disappears.
        rows = iter(self.data)
        for item in rows:
            if item['id'] == key:
                break
        return next((item['id'] for item in rows if item['id'] not in self.skipped), None)

    def reload(self, prefer=None):
        self.data = ranked(self.page.collect() if self.proof else lc.build(self.project).items)
        self.rows.clear()
        self.rows.setUniformItemSizes(True)
        for item in self.data:
            seconds = item['time_ms'] // 1000
            missing = item['evidence'].get('unmatched_ms')
            if missing and item.get('cue_id'):
                from .caption_trace_ui import audio_position
                mapped = audio_position(self.project, missing[0], item['time_ms'],
                                        key=item['cue_id'], ref=item['evidence'].get('source_ref', ''))
                if mapped is not None:
                    seconds = mapped // 1000
            self.rows.addItem(f"{seconds//60:02}:{seconds%60:02}  {' / '.join(categories(item))}  ·  {support(item)[1]}")
            self.rows.item(self.rows.count()-1).setHidden(item['id'] in self.skipped)
        self.advance(prefer)

    def advance(self, prefer=None):
        visible = [i for i, item in enumerate(self.data) if item['id'] not in self.skipped]
        scope = '当前筛选的原文  ·  ' if self.proof else ''
        self.summary.setText(scope + f'待复核 {len(visible)}  ·  本次略过 {len(self.skipped)}  ·  仅采用会改字。无提示不代表没有错误。')
        row = next((i for i in visible if self.data[i]['id'] == prefer), visible[0] if visible else -1)
        self.rows.setCurrentRow(row)
        if row < 0:
            self.detail(-1)

    def current(self):
        row = self.rows.currentRow()
        if self.live() and 0 <= row < len(self.data):
            item = self.data[row]
            if item['id'] not in self.skipped:
                return item

    def detail(self, row):
        if self.player:
            self.player.stop()
        self.options.clear()
        self.notes.clear()
        self.available = []
        item = self.current() if row >= 0 else None
        studio = getattr(self.page, 'studio', None) if self.proof else self.page
        self.trace_button.setEnabled(bool(item and self.trace_key(item) and studio is not None
                                          and getattr(studio, 'project', None) is self.project))
        for button in self.buttons[:-2]:
            button.setEnabled(bool(item))
        if not item:
            self.message.setText('暂无待复核项。可撤销本次操作或关闭返回。')
            return
        self.available, reason = self.page.choices(item) if self.proof else choices(self.page, item)
        self.buttons[3].setEnabled(bool(self.available))
        self.message.setText(reason or '请核对选中的改法。略过仅在本次清单有效。')
        lines = [str(lc.reason_text(item)), '', '上句  '+item['prev_text'], '本句  '+item['text'],
                 '下句  '+item['next_text'], '', '原音范围（秒） '+str(item['source_range'])]
        ev = item['evidence']
        readings = [ev.get('primary') or {}, dict(ev.get('firered') or {}, model='FireRed'),
                    *ev.get('others', ())]
        seen = set()
        for source in readings:
            if isinstance(source, dict) and source.get('text'):
                label = source.get('model') or '主识别'
                pair = (str(label).lower(), str(source['text']))
                if pair not in seen:
                    lines.append(f"{label}  {source['text']}")
                    seen.add(pair)
        for mark, index, value in self.available:
            opt = mark.options[index]
            source = ' / '.join(opt.sources) or ('词库' if mark.kind == 'glossary' else '候选')
            label = f'{mark.original or "∅"} → {opt.text or "∅"}  ·  {source}  ·  {value}'
            self.options.addItem(label)
            lines.append(label)
        if ev.get('word_span_ms'):
            a, b = ev['word_span_ms']
            lines.extend(['', f'原词范围  {a/1000:.3f}–{b/1000:.3f} 秒',
                          f"字幕起点  {ev['start_delta_ms']:+d} ms    终点  {ev['end_delta_ms']:+d} ms"])
        if ev.get('unmatched_ms'):
            a, b = ev['unmatched_ms']
            source = '重叠识别窗' if item.get('reason', {}).get('code') == 'overlapping_window' else '分窗复听'
            lines.extend(['', f'{source}  {a/1000:.3f}–{b/1000:.3f} 秒',
                          str(ev.get('candidate', '')), '未写入正文。可在「追溯原词」中定位这段原音。'])
        self.notes.setPlainText('\n'.join(lines + ['', '原始证据', pformat(item['evidence'], width=60)]))

    def preview(self):
        item = self.current()
        if not self.fresh(item):
            return
        group = categories(item)[0]
        lines = [group+' · 同类预览（只读，逐条采用）']
        for other in self.data:
            if group in categories(other) and other['id'] not in self.skipped:
                options, reason = self.page.choices(other) if self.proof else choices(self.page, other)
                lines.append(f"\n{other['time_ms']/1000:.2f}s  {other['text']}  {reason}")
                lines.extend('  → '+value for _, _, value in options)
        preview = QDialog(self)
        preview.setWindowTitle(group)
        view = QPlainTextEdit(preview)
        view.setReadOnly(True)
        view.setPlainText('\n'.join(lines))
        QVBoxLayout(preview).addWidget(view)
        preview.resize(650, 400)
        preview.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        preview.finished.connect(lambda _: self.rows.setFocus() if self.live() else None)
        preview.open()

    def fresh(self, item):
        if not item:
            return False
        if self.proof:
            current = next((row for row in self.page.collect() if row['id'] == item['id']), None)
        else:
            current = lc.build(self.project).by_id.get(item['id'])
        if current == item:
            return True
        self.reload()
        self.message.setText('证据已变化，请重新核对。')
        return False

    @staticmethod
    def trace_key(item):
        return item.get('cue_id') or item['evidence'].get('clock_cue_id')

    def trace_current(self):
        item = self.current()
        studio = getattr(self.page, 'studio', None) if self.proof else self.page
        if (not self.fresh(item) or not self.trace_key(item) or studio is None
                or getattr(studio, 'project', None) is not self.project):
            return
        # Keep the review queue and the current rank when the trace is closed.
        from .caption_trace_ui import CaptionTraceDialog
        if self.player:
            self.player.stop()
        try:
            dialog = CaptionTraceDialog(studio, self.trace_key(item))
        except (KeyError, OSError, TypeError, ValueError):
            self.message.setText('来源已变化，请重新核对。')
            return
        # Open at the same interval the reviewer selected, even when a
        # neighbouring cue owns a missing-speech receipt.
        evidence = item['evidence']
        missing = evidence.get('unmatched_ms')
        for i, stage in enumerate(dialog.trace.stages):
            if (missing and stage.name in ('分窗疑似漏句', 'FireRed 重叠窗未对齐')
                    and stage.audio_ms == missing[0] and stage.reference == evidence.get('source_ref')):
                dialog.list.setCurrentRow(i)
                break
            if not missing and evidence.get('word_span_ms') and stage.name.startswith('逐字来源'):
                dialog.list.setCurrentRow(i)
                break
        dialog.setParent(self, dialog.windowFlags())
        dialog.located.connect(self.accept)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda _: self.reload(item['id']) if self.live() else None)
        dialog.open()

    def locate(self):
        item = self.current()
        if not self.fresh(item):
            return
        cue = self.page._cue_lookup.get(item['cue_id'])
        # For a timing warning, the owner may be several seconds away from
        # the evidence. F5 must agree with the source jump in the F7 dialog.
        evidence = item['evidence']
        original = evidence.get('unmatched_ms') or evidence.get('word_span_ms')
        if not self.proof and cue and original and evidence.get('source_ref'):
            from .caption_trace_ui import verified_position
            position, reason = verified_position(self.project, original[0], cue.start_ms,
                                                 key=cue.id, ref=evidence['source_ref'])
            if position is None:
                self.message.setText(reason)
                return
            if self.player:
                self.player.stop()
            self.page._seek(position / 1000)
            self.accept()
            return
        self.accept()
        if self.proof:
            self.page.locate(item)
        elif cue:
            self.page._go_to_listed_cue(cue)
        else:
            self.page._seek(item['time_ms']/1000)

    def play(self):
        item = self.current()
        if not self.fresh(item):
            return
        if self.player and self.player.state:
            self.player.stop()
            return
        from ..playback.listen_clip import ListenPlayer
        if self.proof:
            self.page.pause()
        else:
            listen = self.page._listen_check()
            listen._pause_main()
            if listen.player:
                listen.player.stop()
        if not self.player:
            self.player = ListenPlayer(self)
            self.player.failed.connect(lambda _, msg: self.message.setText(msg))
        owner = self.page.studio if self.proof else self.page
        if owner and hasattr(owner, 'volume_slider'):
            self.player.player.volume = owner.volume_slider.value()/100
        if self.player.play(self.project, item, scope='neighbours'):
            scope = (self.player.last_request or {}).get('scope')
            self.message.setText({'neighbours': '正在连听前后句原音', 'line': '相邻原音不可用，仅听本句'
                                  }.get(scope, '只能播放疑点附近的原音'))

    def skip(self):
        item = self.current()
        if item:
            self.future.clear()
            self.skipped.add(item['id'])
            self.history.append(('skip', item['id'], None))
            self.rows.currentItem().setHidden(True)
            self.advance(self.following(item['id']))

    def adopt(self):
        item = self.current()
        index = self.options.currentIndex()
        if index < 0 or not self.fresh(item):
            return
        stack = self.page.undo_stack
        before = stack.index()
        choice = self.available[index]
        try:
            changed = self.page.commit(item, choice) if self.proof else commit(self.page, item, choice)
        except (OSError, RuntimeError) as error:
            # The command owner is responsible for atomicity. Never repeat a failed write.
            if self.live():
                self.reload(item['id'])
                self.message.setText(f'写入中断，请核对当前字幕和历史。{error}')
            return
        if not changed:
            self.message.setText('未采用，请检查锁定状态、人工编辑和候选来源。')
            return
        self.future.clear()
        if stack.index() == before+1:
            self.history.append(('edit', item['id'], (stack.index(), stack.command(before), item)))
        if self.live():
            self.reload(self.following(item['id']))

    def undo(self):
        if not self.live() or not self.history:
            return
        kind, key, receipt = self.history[-1]
        if kind == 'skip':
            self.skipped.remove(key)
            self.reload(key)
        else:
            stack = self.page.undo_stack
            if stack.index() != receipt[0] or stack.command(stack.index()-1) is not receipt[1]:
                self.message.setText('历史已改变，请回工作台检查。')
                return
            self.page._undo_interactive()
            if stack.index() != receipt[0]-1:
                return
            if self.live():
                self.reload(key)
        self.future.append(self.history.pop())

    def redo(self):
        if not self.live() or not self.future:
            return
        kind, key, receipt = self.future[-1]
        if kind == 'skip':
            self.skipped.add(key)
        else:
            stack = self.page.undo_stack
            position, command, item = receipt
            if (stack.index() != position-1 or not stack.canRedo()
                    or stack.command(position-1) is not command):
                self.message.setText('历史已改变，无法重做此次采用。')
                return
            cue = self.page._cue_lookup.get(item['cue_id'])
            if protected(self.page, cue) or cue.text != item['text']:
                self.message.setText('字幕已变动或受保护，无法重做。')
                return
            self.page._redo_interactive()
            if stack.index() != position:
                return
        self.history.append(self.future.pop())
        if self.live():
            self.reload(self.following(key))
