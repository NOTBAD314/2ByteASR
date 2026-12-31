"""Trace the selected caption. Only an explicit, still-current choice may edit it."""
from difflib import SequenceMatcher
from html import escape
from os.path import normcase, normpath

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QMessageBox,
                               QPushButton, QTextBrowser, QVBoxLayout)

from ..design.elided_label import ElidedLabel
from ..timeline.caption_locks import locked_ids
from ..timeline.studio_commands import seal_undo_merge
from .caption_trace import inspect_caption


def difference(before, after):
    if len(before) + len(after) > 3000:
        return escape(before) + '<hr>' + escape(after)
    result = []
    for op, i, j, a, b in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op == 'equal':
            result.append(escape(before[i:j]))
        if i != j and op != 'equal':
            result.append('<span style="color:#ed817d;text-decoration:line-through">' + escape(before[i:j]) + '</span>')
        if a != b and op != 'equal':
            result.append('<u style="color:#34b69b">' + escape(after[a:b]) + '</u>')
    return ''.join(result).replace('\n', '<br>')


def _range_origin(project, task, receipt, spans, key, ms):
    """Resolve the recorded window by its original cue IDs, never a pasted display offset."""
    from ..projects.document_read import read_value
    from .caption_trace import mapping, rows

    def ids(values):
        return {v for v in values if isinstance(v, str) and v} if isinstance(values, (list, tuple)) else set()

    parents = ids([s.get('source_cue_id') for s in spans]) or ids(receipt.get('source_cue_ids'))
    parents = parents or ids([receipt.get('source_cue_id') or key])
    bound = ids([s.get('task_fingerprint') for s in spans])
    if len(bound) > 1:
        return None
    current = mapping(task.get('range'))
    if not current and task.get('range_ms'):
        current = task
    recorded = rows(read_value(project, 'generation_metadata', 'range_recognitions'))
    choices = set()
    captured = False
    for entry in ([current] if current else []) + recorded:
        if not parents.intersection(ids(entry.get('cue_ids'))):
            continue
        fp = (task if entry is current else entry).get('fingerprint')
        if bound and (not isinstance(fp, str) or fp not in bound):
            return None
        window = entry.get('window_ms', entry.get('range_ms'))
        if (not isinstance(window, (list, tuple)) or len(window) != 2
                or any(type(v) is not int for v in window)
                or not 0 <= window[0] <= window[0] + ms < window[1]):
            return None
        choices.add(tuple(window))
        captured |= entry is current
    if len(choices) == 1:
        return choices.pop()[0] + ms, captured
    if choices or recorded or current or bound or task or parents != {key}:
        return None
    # Legacy identity projects without ancestry only have the original offset.
    offset = receipt.get('evidence_clock_offset_ms')
    if type(offset) is int and offset >= 0 and not spans:
        return offset + ms, False
    return None


def audio_position(project, ms, cue_start, *, key=None, ref=""):
    """Locate the recorded sound, never the next surviving frame after a deletion."""
    from ..projects.document_read import read_value
    from ..timeline.studio_edit_sequence import EditSequence, sequence_of, segment_at
    from ..timeline.studio_sequence_mapper import timeline_to_source
    from .caption_trace import mapping, rows

    if type(ms) is not int or ms < 0:
        return None
    sequence = sequence_of(project)
    state = mapping(read_value(project, 'studio_state', 'caption_timeline'))
    receipt = mapping(mapping(state.get('instances')).get(key))
    spans = rows(receipt.get('source_spans'))
    owned = [span for span in spans if isinstance(span.get('evidence_refs'), (tuple, list))
             and ref in span['evidence_refs']]
    task = mapping(read_value(project, 'generation_metadata', 'timeline_recognition'))
    clips = []
    if ref.startswith(('range-', 'cue-align:range-')):
        refs = receipt.get('evidence_refs')
        if (spans and not owned) or (refs and (not isinstance(refs, (tuple, list)) or ref not in refs)):
            return None
        origin = _range_origin(project, task, receipt, owned, key, ms)
        if origin is None:
            return None
        ms, captured = origin
        clips = [clip for span in owned for clip in rows(span.get('instances'))]
        if not captured:
            # A Studio splice can retain the window but not its historical edit list.
            # Reusing today's cut or speed as a historical one would seek the wrong audio.
            if not sequence.is_identity() or not 0 <= ms < sequence.timeline_duration_ms:
                return None
            part = segment_at(sequence, ms)
            if part is None or (clips and not any(c.get('clip_id') == part.id
                    and _same_path(c.get('source_path'), part.source_path or sequence.source_path)
                    for c in clips)):
                return None
            return ms

    path, clip_id, lineage = project.media.path, None, ()
    if task:
        # The recogniser heard the captured timeline. Map it back to source
        # exactly once, then into this specific surviving clip or split child.
        raw = mapping(task.get('sequence'))
        if not raw.get('segments') or any(s.get('task_fingerprint') and
                s['task_fingerprint'] != task.get('fingerprint') for s in owned):
            return None
        try:
            captured = EditSequence.from_dict(raw)
            if ms >= captured.timeline_duration_ms:
                return None
            point = timeline_to_source(captured, ms)
        except (ValueError, KeyError, TypeError, OverflowError):
            return None
        if point is None:
            return None
        path, ms, clip_id = point.source_path, point.source_ms, point.segment_id
        if clips and not any(c.get('clip_id') == clip_id and _same_path(c.get('source_path'), path)
                             for c in clips):
            return None
        lineage = captured.segment_lineage.get(clip_id, ())

    candidates = []
    for part in sequence.segments:
        if clip_id and not (part.id == clip_id or clip_id in sequence.segment_lineage.get(part.id, ())
                            or part.id in lineage):
            continue
        if (_same_path(part.source_path or sequence.source_path, path)
                and part.source_in_ms <= ms < part.source_out_ms and part.duration_ms > 0):
            delta = round((ms - part.source_in_ms) * part.duration_ms / part.source_duration_ms)
            candidates.append(part.timeline_in_ms + min(part.duration_ms - 1, delta))
    return min(candidates, key=lambda t: abs(t-cue_start), default=None)


def verified_position(project, target, cue_start, *, key, ref):
    """Both the queue and the trace dialog must check the current media on each click."""
    try:
        position = audio_position(project, target, cue_start, key=key, ref=ref)
        if position is None:
            return None, '原音不在当前时间轴，无法定位。'
        from ..playback.listen_clip import identity_status
        from ..timeline.studio_edit_sequence import sequence_of, segment_at
        sequence = sequence_of(project)
        part = segment_at(sequence, position)
        path = (part.source_path if part else '') or sequence.source_path
        if path:
            status = identity_status(project, {'media': {'identity': {'path': path}}})
            if status.get('state') != 'same':
                return None, status.get('message') or '无法核对原音文件，请先确认素材。'
    except (OSError, TypeError, ValueError, OverflowError, KeyError):
        return None, '无法核对原音文件，请先确认素材。'
    return position, ''


def _same_path(a, b):
    return normcase(normpath(str(a or ''))) == normcase(normpath(str(b or '')))


class CaptionTraceDialog(QDialog):
    located = Signal()

    def __init__(self, page, key):
        super().__init__(page)
        self.page, self.key = page, key
        self.project, self.generation = page.project, page.session.generation
        self.trace = inspect_caption(self.project, key)
        self.setWindowTitle('逐句追溯')
        self.resize(860, 540)
        layout = QVBoxLayout(self)
        heading = ElidedLabel(f'{key}   ·   {self.trace.identity[1]/1000:.3f} 秒')
        heading.setTextFormat(Qt.PlainText)
        layout.addWidget(heading)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        self.list = QListWidget()
        self.list.setMinimumWidth(210)
        self.list.setSpacing(3)
        self.list.addItems([s.name for s in self.trace.stages])
        body.addWidget(self.list)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.setOpenExternalLinks(False)
        self.detail.anchorClicked.connect(self.locate_word)
        self.detail.setAccessibleName('当前字幕与来源对照，点击词时定位原音')
        body.addWidget(self.detail, 3)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for name, label, action in [('seek', '定位原音', self.locate), ('restore', '还原此阶段…', self.confirm),
                                    ('close_button', '关闭', self.reject)]:
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            buttons.addWidget(button)
            setattr(self, name, button)
        from ..design.studio_theme import apply_secondary_surface_theme
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        apply_secondary_surface_theme(self)
        self.link_color = theme_definition(theme_key()).text
        self.list.currentRowChanged.connect(self.display)
        self.list.setCurrentRow(0)

    def current(self):
        if self.page.project is not self.project or self.generation != self.page.session.generation:
            return False
        try:
            return inspect_caption(self.project, self.key) == self.trace
        except (KeyError, ValueError, OSError, TypeError):
            return False

    def blocked(self, stage, *, validate=True):
        if self.page.project is not self.project or (validate and not self.current()):
            return '工程或证据已变化，请重新打开追溯。'
        if locked_ids(self.project, self.page, [self.key], layer=stage.layer):
            return '字幕或轨道已锁定。'
        if getattr(self.page, '_caption_draft', None) is not None or getattr(self.page, '_close_requested', False):
            return '请先完成当前编辑。'
        if not isinstance(stage.value, str) or not stage.value.strip():
            return '只读 · 没有可独立还原的完整单句。'
        if self.baseline(stage) == stage.value:
            return '与当前文字相同。'
        return ''

    def baseline(self, stage):
        return self.trace.translation if stage.layer == 'translation' else self.trace.original

    def display(self, index):
        stage = self.trace.stages[index]
        now = self.baseline(stage)
        html = '<b>当前' + ('译文' if stage.layer == 'translation' else '原文') + '</b><p>' + escape(now or '（空）') + '</p>'
        html += '<hr><b>' + escape(stage.name) + '</b>'
        if stage.word_starts:
            lines = stage.detail.split('\n')
            html += '<p>' + escape(lines[0]) + '</p><p>点击词语或时间，定位这段原音。</p>'
            for i, (line, start) in enumerate(zip(lines[1:], stage.word_starts)):
                label = escape(line).replace('   ', '&nbsp;&nbsp;&nbsp;')
                if start is not None:
                    label = f'<a href="word:{i}" style="color:{self.link_color}">{label}</a>'
                html += '<div style="line-height:160%">' + label + '</div>'
        else:
            html += '<p>' + escape(stage.detail).replace('\n', '<br>') + '</p>'
        if isinstance(stage.value, str):
            html += '<hr><b>还原预览 · 删除线为移除，下划线为新增</b><p>' + difference(now, stage.value) + '</p>'
        elif stage.compare and stage.compare != now:
            html += '<hr><b>当前文字与该阶段的差异 · 仅供核对</b><p>' + difference(now, stage.compare) + '</p>'
        self.detail.setHtml(html)
        reason = self.blocked(stage, validate=False)
        self.message.setText(reason or '仅更改本句选定文字，确认后可撤销。')
        self.restore.setEnabled(not reason)
        self.seek.setEnabled(stage.audio_ms is not None and self.page.project is self.project)

    def locate_word(self, url):
        from re import fullmatch
        match = fullmatch(r"word:([0-9]{1,8})", url.toString())
        row = self.list.currentRow()
        if not match or not 0 <= row < len(self.trace.stages):
            return
        starts = self.trace.stages[row].word_starts
        index = int(match[1])
        if index < len(starts) and starts[index] is not None:
            self._locate(starts[index])

    def locate(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.trace.stages):
            self._locate(self.trace.stages[row].audio_ms)

    def _locate(self, target):
        if not self.current():
            self.message.setText('工程或证据已变化，请重新打开追溯。')
            return
        stage = self.trace.stages[self.list.currentRow()]
        position, reason = verified_position(self.project, target, self.trace.identity[1],
                                             key=self.key, ref=stage.reference)
        if position is None:
            self.message.setText(reason)
            return
        self.page._seek(position / 1000)
        self.accept()
        self.located.emit()

    def confirm(self):
        index = self.list.currentRow()
        stage = self.trace.stages[index]
        reason = self.blocked(stage)
        if reason:
            self.message.setText(reason)
            return
        question = QMessageBox(self)
        question.setTextFormat(Qt.PlainText)
        question.setWindowTitle('确认还原')
        question.setText(f'仅还原本句{"译文" if stage.layer == "translation" else "原文"}到「{stage.name}」？'
                         f'\n当前：{self.baseline(stage) or "（空）"}\n改为：{stage.value}')
        question.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        question.button(QMessageBox.Yes).setText('确认还原')
        question.setDefaultButton(QMessageBox.Cancel)
        if question.exec() != QMessageBox.Yes:
            return
        reason = self.blocked(stage)
        if reason or self.list.currentRow() != index:
            self.message.setText(reason or '选择已改变，请重新确认。')
            return
        controller = self.page.cue_controller
        stack = self.page.session.undo_stack
        seal_undo_merge(stack)
        try:
            if stage.layer == 'translation':
                ok = controller.set_translation(self.key, stage.value, target=self.trace.target)
            else:
                ok = controller.set_text(self.key, stage.value, command_text='还原 · ' + stage.name)
            if ok and self.baseline_after(stage) == stage.value:
                self.accept()
                return
        except (KeyError, OSError, RuntimeError, ValueError):
            pass
        finally:
            seal_undo_merge(stack)
        self.message.setText('还原未确认成功，请检查工程状态。')
        self.restore.setEnabled(False)

    def baseline_after(self, stage):
        trace = inspect_caption(self.project, self.key)
        return trace.translation if stage.layer == 'translation' else trace.original


def show_trace(page, key):
    if not page.project or not key:
        return
    try:
        dialog = CaptionTraceDialog(page, key)
    except (KeyError, ValueError, OSError, TypeError):
        page.save_state.setText('没有可读取的字幕记录。')
        return
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.open()
