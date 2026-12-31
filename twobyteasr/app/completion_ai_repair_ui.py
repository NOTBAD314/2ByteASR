"""兔白处理 on the completion page: her card at the top and its window.

2026-11-21 (user chose 乙1 from the third round of drafts,
``tmp/completion-ai-drafts-20261117/index.html``): 兔白 says how many items she can
fix, what it may cost and offers 「交给兔白」. 2026-12-24: that button starts the
work (a card of her own, one click); the window is for choosing the kinds, a bar
per kind while it runs (cancel, or keep going in the background), then what was
fixed and what is left and why. Every change is written at once and can be
undone on its own; the whole run can be restored.

The work itself is :mod:`completion_ai_repair`; this module only shows it.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..design.main_ui_dialogs import SpringDialog
from ..design.soft_message import soft_information, soft_question
from ..design.theme_manager import theme_key
from ..design.ui_theme import blend_hex, theme_definition
from ..i18n import tr
from . import completion_ai_repair as repair
from .completion_widgets import COMPLETION_RADIUS_CARD


def _theme():
    return theme_definition(theme_key())


def _ai_color(theme):
    return theme.zone_colors.get('ai', theme.accent_text)


def _face(size, widget):
    label = QLabel(widget)
    label.setFixedSize(size, size)
    label.setStyleSheet('background:transparent; border:0;')
    try:
        from ..design.bunny_mascot import bunny_face_pixmap
        label.setPixmap(bunny_face_pixmap(size, widget.devicePixelRatioF() or 1.0))
    except Exception:  # noqa: BLE001 - the words still work without the face
        pass
    return label


def _clock(ms):
    seconds, _ = divmod(max(0, int(ms)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


# ---------------------------------------------------------------- worker

class RepairWorker(QThread):
    progressed = Signal(object)
    finished_ok = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, plan, selected, parent=None):
        super().__init__(parent)
        self.plan, self.selected = plan, set(selected)

    def run(self):
        from ..providers.usage_ledger import usage_scope
        try:
            from ..system.processes import process_action_scope
            with process_action_scope('completion.ai-repair'), usage_scope(
                    project_id=self.plan.project_path, task_label=tr('兔白处理')):
                result = repair.run_repair(self.plan, self.selected, cancelled=self.isInterruptionRequested,
                                           progress=self.progressed.emit)
        except repair.RepairCancelled:
            self.cancelled.emit()
            return
        except Exception as exc:  # noqa: BLE001 - the page says why; nothing was written
            self.failed.emit(' '.join(str(exc).split())[:300] or type(exc).__name__)
            return
        self.finished_ok.emit(result)


class RepairController(QObject):
    """One 兔白处理 at a time for the completion page; outlives its window."""

    changed = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.plan = None             # of the film the page shows; while she works, of the film she works on
        self.shown = ''              # the project file of the film the page shows
        self.run_plan = None         # what the running, waiting or finished work belongs to
        self.worker = None
        self.cancel_requested = False
        self._state = 'idle'         # idle running waiting done failed cancelled
        self.progress = {}           # category -> (done, total, phase)
        self.result = None
        self.record = None
        self.message = ''
        self.selected = set()
        self.dialog = None

    # --- which film -----------------------------------------------------
    @property
    def state(self):
        """Where the work stands, for the film the page shows: what is finished for another one is not its state."""
        return 'idle' if self._state in {'done', 'failed', 'cancelled'} and self.elsewhere else self._state

    @state.setter
    def state(self, value):
        self._state = value

    @property
    def elsewhere(self):
        """The work belongs to another film than the page shows."""
        return bool(self.shown and self.run_plan is not None and Path(self.shown) != Path(self.run_plan.project_path))

    def film(self, path=None):
        from .completion_hero import film_title
        path = path or (self.run_plan.project_path if self.run_plan is not None else '')
        name = film_title(Path(path).stem)[0] if path else ''
        return name if len(name) <= 24 else name[:23] + '…'

    def _recall(self):
        """The film on the page has a run of hers in its file: show it, also after the program was closed."""
        if self._state in {'running', 'waiting'} or self._state != 'idle' and not self.elsewhere:
            return
        if self.plan is not None and self.plan.record is not None:
            self.reset()
            self._show_record(self.plan)

    def _show_record(self, plan):
        self.run_plan, self.record, self.result = plan, plan.record, repair.result_of(plan.record)
        self._state = 'done'

    def choose_again(self):
        """From a finished run to choosing what to do next; :meth:`_recall` brings the run back."""
        if self.state == 'done':
            self.reset()

    def show_plan(self, project_path, plan):
        """The page shows this film now. Work under way keeps the plan it was started with."""
        self.shown = str(project_path or '')
        if self._state not in {'running', 'waiting'}:
            self.plan = plan
            self._recall()
        self.changed.emit()

    def _catch_up(self):
        """The page went on to another film meanwhile: that one gets its own plan again."""
        if self.elsewhere:
            self.plan = None
            again = getattr(self.window, '_select_completion_task', None)
            if again is not None:
                again(self.window.result_task_selector.currentIndex())

    # --- planning -------------------------------------------------------
    def refresh(self, project_path, report, project):
        """Re-plan for the selected task (the page calls this on every refresh)."""
        self.shown = str(project_path or '')
        if self.state in {'running', 'waiting'}:
            self.changed.emit()
            return
        self.plan = None
        if project is None or not project_path or not isinstance(report, dict):
            self.changed.emit()
            return
        try:
            self.plan = repair.plan_repair(project, report, project_path)
        except Exception as exc:  # noqa: BLE001 - no bubble rather than a broken page
            import sys
            print(f'[ai-repair] plan failed: {type(exc).__name__}: {exc}', file=sys.stderr)
            self.plan = None
        self._recall()
        self.changed.emit()

    def reset(self):
        self.state, self.result, self.record, self.message, self.progress = 'idle', None, None, '', {}

    def _notice_parent(self):
        """Notices sit over the 兔白 window while it is open, else over the main window."""
        dialog = self.dialog
        try:
            if dialog is not None and dialog.isVisible():
                return dialog
        except RuntimeError:
            pass
        return self.window

    # --- running --------------------------------------------------------
    def _studio_with(self, path):
        """The workbench page while it has this project open."""
        studio = self.window.built_page('studio') if hasattr(self.window, 'built_page') else None
        open_path = getattr(studio, 'project_path', None)
        return studio if open_path and Path(open_path).resolve() == Path(path).resolve() else None

    def _release_studio(self, path, then):
        """Put the project away in the workbench first; ``then`` follows by itself once a save is done.

        True when nothing holds the file. Unsaved work is asked about by the
        workbench's own question; without any it closes by itself (2026-12-24:
        this used to be a refusal that told the user to do it by hand)."""
        studio = self._studio_with(path)
        if studio is None:
            return True
        if not studio._confirm_leave_project(tr('交给兔白'), on_saved=then):
            return False
        return bool(studio.show_project_hub(skip_dirty_guard=True))

    def _if_still(self, path, then):
        """``then`` for after a save, unless the page shows another film by then: a click is about one film."""
        def follow():
            if Path(self.shown or path) == Path(path):
                then()
            else:
                soft_information(self._notice_parent(), tr('先没有动'),
                                 tr('《{name}》存好了，不过这一页已经换成另一部。回到那一部再点一次就行。', name=self.film(path)))
        return follow

    def blocked_reason(self, path=None):
        window = self.window
        if getattr(window, '_run_in_progress', False) or getattr(window, '_completion_retry_in_progress', False):
            return tr('识别或重试还在运行，结束后再交给兔白')
        if path is None and self.plan is None:
            return tr('这个结果没有可以处理的工程')
        if path is None:
            path = self.plan.project_path
        if self._studio_with(path) is not None:
            return tr('字幕工作台还开着这个工程')
        proofread = getattr(window, 'glossary_proofread_page', None)
        if proofread is not None and not proofread.settle_writes(path):
            return tr('AI 词库校对的修改还在保存，稍等再交给兔白')
        state = (getattr(window, '_proofread_save_states', {}).get(path) or {}).get('state')
        if state in ('pending', 'error'):
            return tr('最新修改还没保存好，先等保存完成')
        return ''

    def begin(self):
        """The card's button. False when the window should ask first: no price, or more than a few cents."""
        plan = self.plan
        if plan is None or self.state in {'running', 'waiting'}:
            return False
        chosen = {item.key for item in plan.categories if item.automatic}
        if not chosen or not plan.estimate(chosen).small:
            self.choose_again()
            return False
        self.start(chosen, small=True)
        return True

    def start(self, selected, *, small=False):
        """``small``: only while the price needs no question; what was saved meanwhile may cost more."""
        if self.state in {'running', 'waiting'}:
            return False
        path = self.plan.project_path if self.plan is not None else ''
        if path and self._studio_with(path) is not None:
            if not self._release_studio(path, self._if_still(path, lambda: self.start(selected, small=small))):
                return False
        if path and repair.changed_since(self.plan):
            self.window._ai_repair_saved(path)        # saved in the workbench meanwhile: plan on what is there now
        reason = self.blocked_reason()
        if reason:
            soft_information(self._notice_parent(), tr('现在不能交给兔白'), reason, tone='warning')
            return False
        selected = {key for key in selected if getattr(self.plan.category(key), 'automatic', False)}
        if not selected:
            self.changed.emit()
            return False
        if small and not self.plan.estimate(selected).small:
            self.choose_again()
            open_repair(self.window)
            return False
        self.selected = set(selected)
        self.run_plan = self.plan
        self.cancel_requested = False
        self.progress = {key: (0, self.plan.category(key).count, '') for key in self.selected
                         if self.plan.category(key) is not None}
        self.state, self.message, self.result, self.record = 'running', '', None, None
        worker = self.worker = RepairWorker(self.plan, self.selected, self)
        worker.progressed.connect(self._progressed)
        worker.finished_ok.connect(self._finished)
        worker.failed.connect(self._failed)
        worker.cancelled.connect(self._cancelled)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        self.changed.emit()
        return True

    def cancel(self):
        if self.worker is not None and self.state == 'running':
            self.cancel_requested = True
            self.worker.requestInterruption()
            self.message = tr('正在停下…做到一半的不会保存')
            self.changed.emit()

    def phase(self):
        """What she is doing right now, in a few words."""
        for key in repair.ORDER:
            done, total, phase = self.progress.get(key, (0, 0, ''))
            if done < total and phase:
                return phase
        return '可以先看别的，做完这页的数字会自己更新'

    def percent(self):
        done = sum(value[0] for value in self.progress.values())
        total = sum(max(1, value[1]) for value in self.progress.values()) or 1
        return max(1, min(99, round(done * 100 / total))) if self.state == 'running' else 100

    def _progressed(self, event):
        key = event.get('category')
        if key in self.progress or key in self.selected:
            total = int(event.get('total') or self.progress.get(key, (0, 1, ''))[1] or 1)
            self.progress[key] = (min(int(event.get('done') or 0), total), total, str(event.get('phase') or ''))
            self.changed.emit()

    def _finished(self, result):
        if self.cancel_requested:
            self._cancelled()
            return
        self.worker = None
        self.result = result
        self.state = 'waiting'
        path = self.run_plan.project_path
        reason = self.blocked_reason(path)
        if reason:
            # Someone opened the project in the workbench while she worked: the
            # result waits for one click instead of being thrown away.
            self.message = tr('{reason}，写之前会先帮你收起来', reason=reason) if self._studio_with(
                path) is not None else reason
            self.changed.emit()
            return
        self._commit_result(result)

    def write(self):
        """Save a result that was waiting."""
        if self.state != 'waiting' or self.result is None:
            return
        path = (self.run_plan or self.plan).project_path
        if not self._release_studio(path, self.write):
            return
        reason = self.blocked_reason(path)
        if reason:
            soft_information(self._notice_parent(), tr('现在还不能写'), reason, tone='warning')
            return
        self._commit_result(self.result)

    def _commit_result(self, result):
        plan = self.run_plan or self.plan
        try:
            self.record = repair.commit_repair(plan, result)
        except OSError:
            # Another program holds the file, or the disk is full: what she did is kept for another click.
            self.message = tr('工程文件写不进去（被占用、只读或磁盘满了），结果先留着，可以再点一次')
            self.changed.emit()
            return
        except Exception as exc:  # noqa: BLE001
            self._stopped('failed', tr('结果没有写入：{reason}', reason=str(exc)[:200]))
            return
        self.result, self.state, self.message = result, 'done', ''
        self.record = repair.read_record(plan.project_path) or self.record
        self.window._ai_repair_saved(plan.project_path)
        self._catch_up()
        self.changed.emit()

    def _failed(self, message):
        self._stopped('failed', tr('这次没做完，上次修好的还在：{reason}', reason=message) if self._ran_before()
                      else tr('兔白停下了，什么都没改：{reason}', reason=message))

    def _cancelled(self):
        self._stopped('cancelled', tr('这次停下了，上次修好的还在') if self._ran_before() else tr('已经停下，什么都没改'))

    def _ran_before(self):
        return self.run_plan is not None and self.run_plan.record is not None

    def _stopped(self, state, message):
        """Nothing was written: what an earlier run did, and the way back from it, are still there."""
        self.worker = self.result = None
        self.state, self.message = state, message
        if self._ran_before():
            self._show_record(self.run_plan)
        self._catch_up()
        self.changed.emit()

    def may_close(self):
        """Asked when the program closes: a result that is not in the project yet would be gone."""
        return self._state != 'waiting' or soft_question(
            self._notice_parent(), tr('兔白修好的还没写进工程'),
            tr('《{name}》修好了 {count} 项，还没写进工程。现在关掉，这些就没有了，工程保持原样。', name=self.film(), count=self.result.fixed),
            accept_text=tr('仍要关掉'), reject_text=tr('先不关'), destructive=True)

    # --- after ----------------------------------------------------------
    def undo_change(self, change_id, undone, record=None):
        record = record or self.record
        if record is None:
            return False
        path = record['project_path']
        if not self._release_studio(path, lambda: self.undo_change(change_id, undone, record)):
            return None
        reason = self.blocked_reason(path)
        if reason:
            soft_information(self._notice_parent(), tr('现在不能改'), reason, tone='warning')
            return None
        try:
            ok = repair.set_change_undone(record, change_id, undone)
        except (OSError, ValueError) as exc:
            self._not_written(exc)
            return None
        if ok:
            self.window._ai_repair_saved(path)
        self.changed.emit()
        return ok

    def _not_written(self, exc):
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)[:200]
        soft_information(self._notice_parent(), tr('没有改成'), tr('工程保持原样：{reason}', reason=reason), tone='warning')

    def restore(self, record=None):
        record = record or (self.record if self.state == 'done' else None)
        record = record or (repair.read_record(self.plan.project_path) if self.plan else None)
        if record is None:
            return False
        if not self._release_studio(record['project_path'], lambda: self.restore(record)):
            return False
        reason = (tr('兔白正在修另一部，等她做完再还原') if self._state in {'running', 'waiting'} else
                  self.blocked_reason(record['project_path']))
        if reason:
            soft_information(self._notice_parent(), tr('现在不能改'), reason, tone='warning')
            return False
        if repair.edited_since(record):
            if not soft_question(self._notice_parent(), tr('还原到兔白处理前'),
                                 tr('兔白处理之后，《{name}》又被改过（工作台或 AI 词库校对）。还原会把这些修改也一起丢掉。仍要还原吗？',
                                    name=self.film(record['project_path'])),
                                 accept_text=tr('仍要还原'), reject_text=tr('先不还原'), destructive=True):
                return False
        try:
            repair.restore_before_repair(record)
        except (OSError, ValueError) as exc:
            self._not_written(exc)
            return False
        path = record['project_path']
        if self.record is None or Path(self.record['project_path']) == Path(path):
            self.reset()
        self.window._ai_repair_saved(path)
        self.changed.emit()
        return True


# ---------------------------------------------------------------- card

class RepairCard(QFrame):
    """兔白's own card at the top of the page: one click and she starts.

    2026-12-24 (user: 「交给兔白」 is hard to use): it was a small bubble inside the
    result card whose button opened a window with the same button again. Now the
    button starts at once when the price is known and small, the progress shows
    right here, and 「挑着修」 opens the window that chooses the kinds."""

    start_requested = Signal()
    open_requested = Signal()

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName('aiRepairCard')
        self.setProperty('uiZoomOwnSize', True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(18, 16, 18, 16)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)
        self.face = _face(64, self)
        self.words = QWidget(self)
        words = QVBoxLayout(self.words)
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(3)
        self.title = QLabel(self.words)
        self.title.setObjectName('aiRepairCardTitle')
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.title.setWordWrap(True)
        words.addWidget(self.title)
        self.note = QLabel(self.words)
        self.note.setObjectName('aiRepairCardNote')
        self.note.setWordWrap(True)
        words.addWidget(self.note)
        self.bar = QProgressBar(self)
        self.bar.setObjectName('aiRepairCardBar')
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setRange(0, 100)
        self.bar.hide()
        self.buttons = QWidget(self)
        row = QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.button = QPushButton(self.buttons)
        self.button.setObjectName('aiRepairGo')
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self._primary)
        self.pick = QPushButton(self.buttons)
        self.pick.setObjectName('aiRepairPick')
        self.pick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick.clicked.connect(self._secondary)
        row.addWidget(self.button, 1)
        row.addWidget(self.pick)
        self._upright = None
        self.set_upright(True)
        controller.changed.connect(self.refresh)
        self.refresh_theme_palette()
        self.hide()

    def set_upright(self, upright):
        """Face and words over the buttons, or all of it in one line."""
        if upright == self._upright:
            return
        self._upright = upright
        for widget in (self.face, self.words, self.bar, self.buttons):
            self.grid.removeWidget(widget)
        middle = Qt.AlignmentFlag.AlignVCenter
        self.grid.addWidget(self.face, 0, 0, middle)
        self.grid.addWidget(self.words, 0, 1, middle)
        self.grid.setColumnStretch(1, 1)
        if upright:
            self.grid.addWidget(self.bar, 1, 0, 1, 2)
            self.grid.addWidget(self.buttons, 2, 0, 1, 2)
        else:
            self.grid.addWidget(self.buttons, 0, 2, middle)
            self.grid.addWidget(self.bar, 1, 0, 1, 3)
        self.grid.setRowStretch(0, 1)
        self.updateGeometry()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit()
        super().mouseReleaseEvent(event)

    def _primary(self):
        c = self.controller
        if c.state in {'idle', 'failed', 'cancelled'}:
            self.start_requested.emit()
        elif c.state == 'waiting':
            c.write()
        else:
            self.open_requested.emit()

    def _secondary(self):
        c = self.controller
        if c.state == 'running':
            c.cancel()
        elif c.state == 'done':
            self.start_requested.emit()
        else:
            self.open_requested.emit()

    def refresh_theme_palette(self):
        t = _theme()
        ai = _ai_color(t)
        from ..design.typography import TITLE_FONT_STACK
        heavy = f'font-family:{TITLE_FONT_STACK}; font-weight:800;'
        self.setStyleSheet(f"""
QFrame#aiRepairCard {{ background:{t.surface_elevated}; border:1px solid {blend_hex(t.surface, ai, 0.4)};
 border-radius:{COMPLETION_RADIUS_CARD}px; }}
QFrame#aiRepairCard:hover {{ border-color:{ai}; }}
QLabel#aiRepairCardTitle {{ color:{t.text}; font-size:19px; {heavy} background:transparent; }}
QLabel#aiRepairCardNote {{ color:{t.text_secondary}; font-size:13px; font-weight:500; background:transparent; }}
QProgressBar#aiRepairCardBar {{ background:{blend_hex(t.surface, ai, 0.16)}; border:0; border-radius:4px; }}
QProgressBar#aiRepairCardBar::chunk {{ background:{ai}; border-radius:4px; }}
QPushButton#aiRepairGo {{ background:{ai}; color:{t.on_vivid}; border:1px solid {ai}; border-radius:12px;
 font-size:15px; {heavy} padding:0 20px; min-height:42px; }}
QPushButton#aiRepairGo:hover {{ background:{blend_hex(ai, t.on_vivid, 0.12)}; }}
QPushButton#aiRepairGo:focus {{ border:1px solid {t.focus}; }}
QPushButton#aiRepairPick {{ background:{blend_hex(t.surface_elevated, ai, 0.12)}; color:{t.text}; border:1px solid transparent; border-radius:12px;
 font-size:14px; {heavy} padding:0 14px; min-height:42px; }}
QPushButton#aiRepairPick:hover {{ background:{blend_hex(t.surface_elevated, ai, 0.22)}; }}
QPushButton#aiRepairPick:focus {{ border:1px solid {t.focus}; }}
""")
        self.refresh()

    def _say(self, title, note, primary, secondary='', *, progress=None):
        self.title.setText(title)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.button.setText(primary)
        self.pick.setText(secondary)
        self.pick.setVisible(bool(secondary))
        self.bar.setVisible(progress is not None)
        if progress is not None:
            self.bar.setValue(progress)
        self.show()

    def refresh(self):
        c = self.controller
        ai = _ai_color(_theme())
        plan = c.plan
        if c.state == 'running':
            percent = c.percent()
            self._say(tr('正在修… <b style="color:{color}">{percent}%</b>', color=ai, percent=percent),
                      c.message or (tr('在修另一部：{name}', name=c.film()) if c.elsewhere else tr(c.phase())), tr('看进度'), tr('停下'), progress=percent)
            return
        if c.state == 'waiting' and c.result is not None:
            self._say(tr('修好 <b style="color:{color}">{fixed}</b> 项，还没写进工程', color=ai, fixed=c.result.fixed),
                      f'{c.film()}：{c.message}' if c.elsewhere else c.message, tr('写进工程'), tr('看改了什么'))
            return
        if c.state in {'failed', 'cancelled'}:
            if plan is None or plan.fixable <= 0:
                self.hide()
                return
            self._say(tr('兔白停下了'), c.message, tr('再试一次'), tr('挑着修'))
            return
        if c.state == 'done' and c.result is not None:
            left = plan.fixable + plan.manual if plan is not None else c.result.left
            again = plan.fixable if plan is not None else 0
            self._say(tr('修好 <b style="color:{color}">{fixed}</b> 项', color=ai, fixed=c.result.fixed),
                      c.message or (tr('还有 {left} 项要你看一眼，原因都写着', left=left) if left else tr('没有剩下的了')),
                      tr('看改了什么'), tr('再修 {count} 项', count=again) if again else '')
            return
        if plan is None or plan.fixable <= 0:
            self.hide()
            return
        estimate = plan.estimate()
        self._say(tr('<b style="color:{color}">{count}</b> 项我能修', color=ai, count=plan.fixable),
                  tr('{cost}，{time}', cost=tr(estimate.cost_text()), time=tr(estimate.time_text())),
                  tr('交给兔白'), tr('挑着修'))


# ---------------------------------------------------------------- window

class _FlowLayout(QLayout):
    """Children left to right, wrapping to the next line (the category chips)."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):  # noqa: N802 - Qt override
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):  # noqa: N802 - Qt override
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):  # noqa: N802 - Qt override
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802 - Qt override
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width):  # noqa: N802 - Qt override
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):  # noqa: N802 - Qt override
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self):  # noqa: N802 - Qt override
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802 - Qt override
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect, apply):
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x, y, line = rect.x(), y + line + self._gap, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._gap
            line = max(line, hint.height())
        return y + line - rect.y()


class _BunnyRing(QWidget):
    """兔白 (the still) with a progress ring round her while 兔白 works (design B, 2026-11-22)."""

    def __init__(self, size=104, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.progress = None          # None: no ring; 0..1 while running
        self.ring = QColor('#7b5778')
        self.track = QColor('#e8e0d6')
        self._still = None
        try:
            from ..design.bunny_mascot import _still_source
            source = _still_source()
            self._still = None if source.isNull() else source
        except Exception:  # noqa: BLE001 - the ring still works without the picture
            self._still = None

    def set_progress(self, value):
        self.progress = None if value is None else max(0.0, min(1.0, float(value)))
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        side = min(self.width(), self.height())
        inset = 7
        if self._still is not None:
            box = QRectF(inset, inset, side - 2 * inset, side - 2 * inset)
            image = self._still.size()
            scale = min(box.width() / max(1, image.width()), box.height() / max(1, image.height()))
            w, h = image.width() * scale, image.height() * scale
            painter.drawPixmap(QRectF(box.center().x() - w / 2, box.bottom() - h, w, h), self._still,
                               QRectF(0, 0, image.width(), image.height()))
        if self.progress is not None:
            pen_width = 5
            arc = QRectF(pen_width / 2, pen_width / 2, side - pen_width, side - pen_width)
            painter.setPen(QPen(self.track, pen_width))
            painter.drawEllipse(arc)
            pen = QPen(self.ring, pen_width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(arc, 90 * 16, -round(360 * 16 * self.progress))
        painter.end()


class _Tile(QFrame):
    """One of the three big numbers: what 兔白 does locally, with AI, and what she leaves."""

    def __init__(self, tone, parent=None):
        super().__init__(parent)
        self.setObjectName('aiRepairTile')
        self.setProperty('tone', tone)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.icon = QLabel(self)
        self.icon.setObjectName('aiRepairTileIcon')
        self.icon.setProperty('tone', tone)
        self.icon.setFixedSize(30, 30)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.icon)
        self.label = QLabel(self)
        self.label.setObjectName('aiRepairTileLabel')
        head.addWidget(self.label, 1)
        box.addLayout(head)
        self.value = QLabel(self)
        self.value.setObjectName('aiRepairTileValue')
        self.value.setProperty('tone', tone)
        self.value.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(self.value)
        self.note = QLabel(self)
        self.note.setObjectName('aiRepairTileNote')
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        box.addStretch(1)

    def set(self, icon, color, label, value, unit, note):
        import qtawesome as qta
        self.icon.setPixmap(qta.icon(icon, color=color).pixmap(QSize(15, 15)))
        self.label.setText(label)
        self.value.setText(f'{value}<span style="font-size:13px; font-weight:400"> {unit}</span>')
        self.note.setText(note)


class RepairDialog(SpringDialog):
    """Choose → running → result, in one window.

    2026-11-22 (user picked draft B of ``tmp/repair-window-drafts-20261122``: the old window was
    not good-looking — make it simpler, nicer, easier): 兔白 says the point first in a speech
    bubble, three big numbers say what she fixes locally, what with AI and what she leaves to
    you; the kinds are small chips behind 「调整要修的类别」. While running a ring goes round her
    and a short list ticks off; afterwards the three numbers become fixed / pending / yours and
    the changes are browsed kind by kind, each one undoable. Frameless and rounded like the app's
    other dialogs; modeless, so 「在后台继续」 hides it while the work goes on.
    """

    def __init__(self, controller, parent=None):
        self.controller = controller
        super().__init__(parent, backdrop=False)
        self.setObjectName('aiRepairDialog')
        self.setWindowTitle(tr('交给兔白'))
        self.resize(720, 460)
        self.cards = {}            # automatic kind -> its chip (choosing while idle)
        self.result_chips = {}     # kind -> its chip (browsing the changes when done)
        self.chosen = set()
        self.detail_key = ''
        self.adjusting = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top = self.top = QFrame(self)
        top.setObjectName('aiRepairTop')
        top.mousePressEvent = self._move_window
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(26, 12, 12, 0)
        top_row.addStretch(1)
        self.close_button = QPushButton('×', top)
        self.close_button.setObjectName('aiRepairClose')
        self.close_button.setFixedSize(32, 32)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setToolTip(tr('关闭'))
        self.close_button.setAccessibleName(tr('关闭'))
        self.close_button.clicked.connect(self._close_clicked)
        top_row.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        outer.addWidget(top)

        scroll = self.scroll = QScrollArea(self)
        scroll.setObjectName('aiRepairScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        body.setObjectName('aiRepairBody')
        layout = QVBoxLayout(body)
        layout.setContentsMargins(26, 0, 26, 8)
        layout.setSpacing(16)

        hero = QHBoxLayout()
        hero.setSpacing(18)
        self.bunny = _BunnyRing(112, body)
        self.bunny.mousePressEvent = self._move_window
        hero.addWidget(self.bunny, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speech = QFrame(body)
        self.speech.setObjectName('aiRepairSpeech')
        words = QVBoxLayout(self.speech)
        words.setContentsMargins(18, 14, 18, 14)
        words.setSpacing(6)
        self.title = QLabel(self.speech)
        self.title.setObjectName('aiRepairTitle')
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.title.setWordWrap(True)
        words.addWidget(self.title)
        self.subtitle = QLabel(self.speech)
        self.subtitle.setObjectName('aiRepairSubtitle')
        self.subtitle.setWordWrap(True)
        words.addWidget(self.subtitle)
        hero.addWidget(self.speech, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(hero)

        self.tiles_row = QWidget(body)
        tiles = QHBoxLayout(self.tiles_row)
        tiles.setContentsMargins(0, 0, 0, 0)
        tiles.setSpacing(10)
        self.tiles = [_Tile(tone, self.tiles_row) for tone in ('free', 'ai', 'mine')]
        for tile in self.tiles:
            tiles.addWidget(tile, 1)
        layout.addWidget(self.tiles_row)

        # While running: one line per chosen kind.
        self.steps = QWidget(body)
        self.steps_list = QVBoxLayout(self.steps)
        self.steps_list.setContentsMargins(4, 0, 4, 0)
        self.steps_list.setSpacing(6)
        layout.addWidget(self.steps)

        # Choosing: the kinds, behind a disclosure.
        self.adjust_area = QFrame(body)
        self.adjust_area.setObjectName('aiRepairAdjust')
        adjust = QVBoxLayout(self.adjust_area)
        adjust.setContentsMargins(0, 10, 0, 0)
        adjust.setSpacing(8)
        self.adjust_button = QPushButton(self.adjust_area)
        self.adjust_button.setObjectName('aiRepairDisclose')
        self.adjust_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.adjust_button.clicked.connect(self._toggle_adjust)
        adjust.addWidget(self.adjust_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.chips_host = QWidget(self.adjust_area)
        self.chips = _FlowLayout(self.chips_host, 6)
        adjust.addWidget(self.chips_host)
        self.chips_host.hide()
        layout.addWidget(self.adjust_area)

        # Done: one chip per kind with changes, and that kind's changes.
        self.detail = QFrame(body)
        self.detail.setObjectName('aiRepairAdjust')
        detail_layout = QVBoxLayout(self.detail)
        detail_layout.setContentsMargins(0, 10, 0, 0)
        detail_layout.setSpacing(8)
        self.result_chips_host = QWidget(self.detail)
        self.result_chips_layout = _FlowLayout(self.result_chips_host, 6)
        detail_layout.addWidget(self.result_chips_host)
        self.detail_title = QLabel(self.detail)
        self.detail_title.setObjectName('aiRepairDetailTitle')
        detail_layout.addWidget(self.detail_title)
        self.detail_rows = QWidget(self.detail)
        self.detail_list = QVBoxLayout(self.detail_rows)
        self.detail_list.setContentsMargins(0, 0, 0, 0)
        self.detail_list.setSpacing(5)
        detail_layout.addWidget(self.detail_rows)
        self.jump_button = QPushButton(self.detail)
        self.jump_button.setObjectName('aiRepairJump')
        self.jump_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.jump_button.clicked.connect(self._jump)
        detail_layout.addWidget(self.jump_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.detail.hide()
        layout.addWidget(self.detail)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        foot = self.foot = QFrame(self)
        foot.setObjectName('aiRepairFoot')
        foot_row = QHBoxLayout(foot)
        foot_row.setContentsMargins(26, 12, 22, 18)
        foot_row.setSpacing(10)
        self.foot_note = QLabel(foot)
        self.foot_note.setObjectName('aiRepairFootNote')
        self.foot_note.setWordWrap(True)
        foot_row.addWidget(self.foot_note, 1)
        self.secondary = QPushButton(foot)
        self.secondary.setObjectName('aiRepairSecondary')
        self.secondary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.secondary.clicked.connect(self._secondary)
        foot_row.addWidget(self.secondary)
        self.primary = QPushButton(foot)
        self.primary.setObjectName('aiRepairPrimary')
        self.primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary.setDefault(True)
        self.primary.clicked.connect(self._primary)
        foot_row.addWidget(self.primary)
        outer.addWidget(foot)
        self.refresh_theme_palette()
        controller.changed.connect(self.refresh)
        self._build_cards()
        self.refresh()

    # --- look ---------------------------------------------------------------
    def _move_window(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle() is not None:
            self.windowHandle().startSystemMove()

    def _close_clicked(self):
        # Closing while it runs only hides the window, like 「在后台继续」.
        if self.controller.state == 'running':
            self.hide()
        else:
            self.reject()

    def refresh_theme_palette(self):
        self._applied_theme_key = None          # SpringDialog then always lays its base sheet again
        SpringDialog.refresh_theme_palette(self)
        base = self.styleSheet()
        t = _theme()
        ai = _ai_color(t)
        from ..design.typography import TITLE_FONT_STACK
        heavy = f'font-family: {TITLE_FONT_STACK}; font-weight: 800;'
        on_ai = t.on_vivid
        soft = {'free': (t.success_soft, t.success), 'ai': (blend_hex(t.surface, ai, 0.16), ai),
                'mine': (t.warning_soft, t.warning)}
        if hasattr(self, 'bunny'):
            self.bunny.ring = QColor(ai)
            self.bunny.track = QColor(t.panel)
            self.bunny.update()
        self.setStyleSheet(base + f"""
QDialog#aiRepairDialog, QFrame#aiRepairTop, QWidget#aiRepairBody, QScrollArea#aiRepairScroll,
QScrollArea#aiRepairScroll > QWidget > QWidget {{ background:{t.surface}; border:0; }}
QPushButton#aiRepairClose {{ background:transparent; color:{t.text_muted}; border:0; border-radius:16px; font-size:20px; padding:0; }}
QPushButton#aiRepairClose:hover {{ background:{t.panel}; color:{t.text}; }}
QFrame#aiRepairSpeech {{ background:{t.surface_elevated}; border:1px solid {t.border};
 border-top-left-radius:20px; border-top-right-radius:20px; border-bottom-right-radius:20px; border-bottom-left-radius:6px; }}
QLabel#aiRepairTitle {{ color:{t.text}; font-size:21px; {heavy} background:transparent; }}
QLabel#aiRepairSubtitle {{ color:{t.text_muted}; font-size:13px; background:transparent; }}
QFrame#aiRepairTile {{ background:{t.surface_elevated}; border:1px solid {t.border}; border-radius:16px; }}
QLabel#aiRepairTileIcon {{ border-radius:10px; }}
QLabel#aiRepairTileIcon[tone="free"] {{ background:{soft['free'][0]}; }}
QLabel#aiRepairTileIcon[tone="ai"] {{ background:{soft['ai'][0]}; }}
QLabel#aiRepairTileIcon[tone="mine"] {{ background:{soft['mine'][0]}; }}
QLabel#aiRepairTileLabel {{ color:{t.text_secondary}; font-size:13px; {heavy} background:transparent; }}
QLabel#aiRepairTileValue {{ color:{t.text}; font-size:30px; {heavy} background:transparent; }}
QLabel#aiRepairTileValue[tone="mine"] {{ color:{t.warning}; }}
QLabel#aiRepairTileValue[tone="done"] {{ color:{t.success}; }}
QLabel#aiRepairTileNote {{ color:{t.text_muted}; font-size:12px; background:transparent; }}
QFrame#aiRepairAdjust {{ background:transparent; border:0; border-top:1px dashed {t.border}; }}
QPushButton#aiRepairDisclose {{ background:transparent; border:0; color:{t.text_secondary}; font-size:13px; {heavy} padding:4px 0; text-align:left; }}
QPushButton#aiRepairDisclose:hover {{ color:{t.text}; }}
QPushButton#aiRepairChip {{ background:{t.surface_elevated}; color:{t.text}; border:1px solid {t.border}; border-radius:15px;
 padding:5px 12px; font-size:13px; text-align:left; }}
QPushButton#aiRepairChip:hover {{ border-color:{t.border_strong}; }}
QPushButton#aiRepairChip[chosen="true"] {{ border-color:{blend_hex(t.surface, ai, 0.5)}; }}
QPushButton#aiRepairChip[chosen="false"] {{ color:{t.text_muted}; text-decoration:line-through; }}
QPushButton#aiRepairChip[current="true"] {{ border:2px solid {ai}; padding:4px 11px; }}
QLabel#aiRepairStep {{ color:{t.text_secondary}; font-size:14px; background:transparent; }}
QLabel#aiRepairStepCount {{ color:{t.text_muted}; font-family:Consolas, monospace; font-size:12px; background:transparent; }}
QLabel#aiRepairDetailTitle {{ color:{t.text}; font-size:13px; {heavy} background:transparent; }}
QFrame#aiRepairChange {{ background:{t.surface_elevated}; border:0; border-radius:10px; }}
QLabel#aiRepairChangeText {{ color:{t.text}; font-size:13px; background:transparent; }}
QLabel#aiRepairChangeTime {{ color:{t.text_muted}; font-size:12px; background:transparent; }}
QPushButton#aiRepairUndo {{ background:transparent; color:{ai}; border:0; font-size:12px; {heavy} text-decoration:underline; }}
QPushButton#aiRepairJump {{ background:{t.panel}; color:{t.text}; border:0; border-radius:10px; padding:6px 12px; font-size:12px; }}
QFrame#aiRepairFoot {{ background:{t.surface}; border:0; }}
QLabel#aiRepairFootNote {{ color:{t.text_muted}; font-size:12px; background:transparent; }}
QPushButton#aiRepairSecondary {{ background:transparent; color:{t.text_secondary}; border:0; border-radius:12px;
 padding:9px 16px; font-size:14px; {heavy} }}
QPushButton#aiRepairSecondary:hover {{ background:{t.panel}; color:{t.text}; }}
QPushButton#aiRepairPrimary {{ background:{ai}; color:{on_ai}; border:0; border-radius:12px; font-size:14px; {heavy} padding:10px 22px; }}
QPushButton#aiRepairPrimary:hover {{ background:{blend_hex(ai, on_ai, 0.12)}; }}
QPushButton#aiRepairPrimary:disabled {{ background:{t.panel}; color:{t.disabled}; }}
""")
        if hasattr(self, 'tiles'):
            self.refresh()

    # --- choosing -------------------------------------------------------
    def _chip(self, parent, text, kind):
        button = QPushButton(text, parent)
        button.setObjectName('aiRepairChip')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        t = _theme()
        colour = {'free': t.success, 'ai': _ai_color(t), 'mine': t.warning}[kind]
        import qtawesome as qta
        button.setIcon(qta.icon('fa5s.circle', color=colour))
        button.setIconSize(QSize(8, 8))
        return button

    def _build_cards(self):
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self.cards = {}
        plan = self.controller.plan
        if plan is None:
            return
        if self.controller.state == 'running':
            self.chosen = set(self.controller.selected)
        else:
            self.chosen = {item.key for item in plan.categories if item.automatic}
        for category in plan.categories:
            if not category.automatic:
                continue
            kind = 'free' if category.key in repair.LOCAL else 'ai'
            chip = self._chip(self.chips_host, f'{tr(category.label)} · {category.count}', kind)
            chip.setToolTip(tr(category.method))
            chip.clicked.connect(lambda _checked=False, key=category.key: self._card_clicked(key))
            self.chips.addWidget(chip)
            self.cards[category.key] = chip
        self._mark_chips()

    def _mark_chips(self):
        for key, chip in self.cards.items():
            chip.setProperty('chosen', key in self.chosen)
            chip.style().unpolish(chip)
            chip.style().polish(chip)

    def _toggle_adjust(self):
        self.adjusting = not self.adjusting
        self.refresh()

    def _card_clicked(self, key):
        c = self.controller
        if c.state != 'idle':
            return
        category = c.plan.category(key) if c.plan else None
        if category is None or not category.automatic:
            return
        self.chosen ^= {key}
        self._mark_chips()
        self.refresh()

    # --- states ---------------------------------------------------------
    def _counts(self):
        plan = self.controller.plan
        local = sum(item.count for item in plan.categories if item.automatic and item.key in self.chosen
                    and item.key in repair.LOCAL)
        ai = sum(item.count for item in plan.categories if item.automatic and item.key in self.chosen
                 and item.key not in repair.LOCAL)
        return local, ai, plan.manual

    def _show_parts(self, *, tiles=True, steps=False, adjust=False, detail=False):
        self.tiles_row.setVisible(tiles)
        self.steps.setVisible(steps)
        self.adjust_area.setVisible(adjust)
        self.detail.setVisible(detail)

    def refresh(self):
        self._refresh_state()
        self._fit()
        QTimer.singleShot(0, self._fit)       # once more after the new rows are laid out

    def _refresh_state(self):
        c = self.controller
        plan = c.plan
        t = _theme()
        ai = _ai_color(t)
        self.bunny.set_progress(None)
        if c.state == 'idle':
            if plan is None:
                self.title.setText(tr('这个结果没有可以交给兔白的'))
                self.subtitle.setText('')
                self._show_parts(tiles=False)
                self.foot_note.setText('')
                self.secondary.setText(tr('关闭'))
                self.primary.setText(tr('交给我吧'))
                self.primary.setEnabled(False)
                return
            if set(self.cards) != {item.key for item in plan.categories if item.automatic}:
                self._build_cards()
            local, with_ai, mine = self._counts()
            estimate = plan.estimate(self.chosen)
            cost = estimate.cost_text()
            if len(cost) <= 12:      # a short price belongs in the sentence; a long caveat below it
                self.title.setText(tr('我能修 <b style="color:{color}">{count}</b> 项，{time}，{cost}。',
                                      color=ai, count=local + with_ai, time=tr(estimate.time_text()), cost=tr(cost)))
                self.subtitle.setText(tr('改完每条都能撤回；不会打开字幕工作台。'))
            else:
                self.title.setText(tr('我能修 <b style="color:{color}">{count}</b> 项，大约 {time}。',
                                      color=ai, count=local + with_ai, time=tr(estimate.time_text())))
                self.subtitle.setText(tr('改完每条都能撤回；不会打开字幕工作台。'))
            self.tiles[0].set('fa5s.stopwatch', t.success, tr('本机修'), local, tr('项'),
                              tr('时间太短、太快的字幕：用空档延长，不够就向旁边借一点或合成一行。免费。'))
            self.tiles[1].set('fa5s.microphone', ai, tr('用 AI 修'), with_ai, tr('项'),
                              tr('漏掉的台词、没切准的句子、听法不一的字。'))
            self.tiles[2].set('fa5s.user-tag', t.warning, tr('留给你'), mine, tr('项'),
                              tr('说话人和其他要你看的，兔白不猜。'))
            self._set_tone(self.tiles[2], 'mine')
            self._show_parts(adjust=bool(self.cards))
            self.chips_host.setVisible(self.adjusting)
            self.adjust_button.setText(('▾  ' if self.adjusting else '▸  ') + tr('调整要修的类别'))
            notes = [tr(cost)] if len(cost) > 12 else []      # the long price caveat sits down here
            if estimate.audio_seconds:
                notes.append(tr('有 {seconds} 秒音频要送到云端再听一次' if estimate.cloud else '要再听 {seconds} 秒音频',
                                seconds=round(estimate.audio_seconds)))
            self.foot_note.setText(' · '.join(str(note) for note in notes))
            self.secondary.setText(tr('先不要'))
            self.primary.setText(tr('交给我吧'))
            self.primary.setEnabled(local + with_ai > 0)
        elif c.state == 'running':
            if not self.cards:
                self._build_cards()
            percent = c.percent()
            self.bunny.set_progress(percent / 100)
            self.title.setText(tr('正在修… <b style="color:{color}">{percent}%</b>', color=ai, percent=percent))
            self.subtitle.setText(c.message or tr('可以关掉这个窗，我会在后台做完；取消的话做到一半的不保存。'))
            self._show_steps()
            self._show_parts(tiles=False, steps=True)
            self.foot_note.setText('')
            self.secondary.setText(tr('取消'))
            self.primary.setText(tr('在后台继续'))
            self.primary.setEnabled(True)
        elif c.state in {'waiting', 'done'} and c.result is not None:
            result = c.result
            waiting = c.state == 'waiting'
            self.title.setText(tr('修好了 <b style="color:{color}">{fixed}</b> 项！', color=ai, fixed=result.fixed))
            self.subtitle.setText(c.message if waiting or c.message else tr('剩下的我在结果页标出来了；下面可以逐条撤回。'))
            self.tiles[0].set('fa5s.check', t.success, tr('修好'), result.fixed, tr('项'), tr('每条都能撤回。'))
            self._set_tone(self.tiles[0], 'done')
            pending = sum(item.left for key, item in result.categories.items() if key not in repair.MANUAL)
            self.tiles[1].set('fa5s.eye', ai, tr('待处理'), pending, tr('项'), tr('原因写在每一类下面。'))
            self.tiles[2].set('fa5s.user-tag', t.warning, tr('留给你'), plan.manual - plan.seen if plan else 0, tr('项'),
                              tr('说话人和其他，兔白没碰。'))
            self._show_parts(detail=True)
            self._show_result_chips()
            self.foot_note.setText(tr('调用了 {count} 次文字 AI（实际花费见「用量与费用」）', count=result.requests)
                                   if result.requests else tr('没有调用文字 AI，不花钱'))
            self.secondary.setText(tr('关闭') if waiting else tr('还原到兔白处理前'))
            self.primary.setText(tr('写进工程') if waiting else tr('好'))
            self.primary.setEnabled(True)
        else:
            self.title.setText(c.message or tr('兔白停下了'))
            self.subtitle.setText(tr('工程没有被改动。'))
            self._show_parts(tiles=False)
            self.foot_note.setText('')
            self.secondary.setText(tr('关闭'))
            self.primary.setText(tr('再试一次'))
            self.primary.setEnabled(plan is not None and plan.fixable > 0)

    def _fit(self):
        """The window is as tall as what it shows (design B: no empty space under a short state),
        up to what fits on the screen; past that the middle scrolls."""
        from shiboken6 import isValid
        if not isValid(self):
            return
        body = self.scroll.widget()
        layout = body.layout()
        layout.activate()
        width = max(1, self.width())
        inner = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else layout.totalSizeHint().height()
        wanted = self.top.sizeHint().height() + inner + self.foot.sizeHint().height() + 2
        screen = self.screen().availableGeometry().height() if self.screen() is not None else 900
        height = max(260, min(wanted, 720, screen - 60))
        if abs(self.height() - height) > 2:
            self.resize(width, height)

    @staticmethod
    def _set_tone(tile, tone):
        tile.value.setProperty('tone', tone)
        tile.value.style().unpolish(tile.value)
        tile.value.style().polish(tile.value)

    def _clear(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()            # gone now, not when the deferred delete runs
                item.widget().deleteLater()

    def _show_steps(self):
        c = self.controller
        t = _theme()
        self._clear(self.steps_list)
        plan = c.plan
        for key in repair.ORDER:
            if key not in c.selected or plan is None or plan.category(key) is None:
                continue
            done, total, phase = c.progress.get(key, (0, plan.category(key).count, ''))
            if done >= total:
                mark, colour = '✓', t.success
            elif done > 0 or phase:
                mark, colour = '●', _ai_color(t)
            else:
                mark, colour = '○', t.border_strong
            row = QWidget(self.steps)
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(10)
            sign = QLabel(mark, row)
            sign.setFixedWidth(16)
            sign.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sign.setStyleSheet(f'color:{colour}; background:transparent; font-weight:800;')
            line.addWidget(sign)
            name = QLabel(tr(phase) if phase and 0 < done < total else tr(repair.CATEGORIES[key][0]), row)
            name.setObjectName('aiRepairStep')
            line.addWidget(name, 1)
            count = QLabel(f'{done}/{total}', row)
            count.setObjectName('aiRepairStepCount')
            line.addWidget(count)
            self.steps_list.addWidget(row)

    def _show_result_chips(self):
        c = self.controller
        self._clear(self.result_chips_layout)
        self.result_chips = {}
        keys = [key for key in repair.ORDER if key not in repair.MANUAL and c.result.categories.get(key) is not None
                and (c.result.categories[key].changes or c.result.categories[key].left)]
        if self.detail_key not in keys:
            self.detail_key = next((key for key in keys if c.result.categories[key].changes), keys[0] if keys else '')
        for key in keys:
            result = c.result.categories[key]
            kind = 'free' if key in repair.LOCAL else 'ai'
            chip = self._chip(self.result_chips_host, f'{tr(repair.CATEGORIES[key][0])} · {result.fixed}', kind)
            chip.setProperty('current', key == self.detail_key)
            chip.clicked.connect(lambda _checked=False, key=key: self._select_detail(key))
            self.result_chips_layout.addWidget(chip)
            self.result_chips[key] = chip
        self._show_detail()

    def _select_detail(self, key):
        self.detail_key = key
        for other, chip in self.result_chips.items():
            chip.setProperty('current', other == key)
            chip.style().unpolish(chip)
            chip.style().polish(chip)
        self._show_detail()

    def _show_detail(self):
        c = self.controller
        key = self.detail_key
        self._clear(self.detail_list)
        result = c.result.categories.get(key) if c.result else None
        if result is None:
            self.detail_title.setText('')
            self.jump_button.hide()
            return
        label = tr(repair.CATEGORIES.get(key, (key,))[0])
        self.detail_title.setText(tr('{label} · 修好 {fixed} · 剩 {left}', label=label, fixed=result.fixed, left=result.left))
        undone = {row['change_id']: row.get('undone') for row in (c.record or {}).get('changes', ())}
        for change in result.changes[:300]:
            self.detail_list.addWidget(self._change_row(change, bool(undone.get(change.change_id))))
        for count, reason in result.reasons:
            note = QLabel(tr('剩 {count}：{reason}', count=count, reason=tr(reason)), self.detail_rows)
            note.setObjectName('aiRepairChangeTime')
            note.setWordWrap(True)
            self.detail_list.addWidget(note)
        self.jump_button.setVisible(bool(result.left))
        self.jump_button.setText(tr('到工作台看这 {count} 条', count=result.left))

    def _change_row(self, change, undone):
        t = _theme()
        frame = QFrame(self.detail_rows)
        frame.setObjectName('aiRepairChange')
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(10)
        when = QLabel(_clock(change.at_ms), frame)
        when.setObjectName('aiRepairChangeTime')
        row.addWidget(when)
        old, new = change.describe()
        import html
        if old and new and old == new:
            text = f'<b>{html.escape(new)}</b>'
        elif old and new:
            text = (f'<span style="color:{t.text_muted}; text-decoration:line-through">{html.escape(old)}</span>'
                    f' → <b>{html.escape(new)}</b>')
        elif new:
            text = f'<b>{html.escape(new)}</b>'
        else:
            text = html.escape(tr(change.note))
        if change.note and (old or new):
            text += f' <span style="color:{t.text_muted}">· {html.escape(tr(change.note))}</span>'
        if undone:
            text = f'<span style="color:{t.text_muted}">{text}</span>'
        words = QLabel(text, frame)
        words.setObjectName('aiRepairChangeText')
        words.setTextFormat(Qt.TextFormat.RichText)
        words.setWordWrap(True)
        row.addWidget(words, 1)
        if self.controller.state == 'waiting':
            return frame
        button = QPushButton(tr('改回兔白的') if undone else tr('撤回这条'), frame)
        button.setObjectName('aiRepairUndo')
        button.setCursor(Qt.CursorShape.PointingHandCursor)

        def toggle(_checked=False, change_id=change.change_id, now=undone):
            record = self.controller.record
            if self.controller.undo_change(change_id, not now) is False:
                later = repair.changed_again(record, change_id)
                soft_information(self, tr('没有撤回'),
                                 tr('兔白后来又改过这条字幕，先撤回后面那一处（{note}），再撤这一处。', note=tr(later['note'])) if later else
                                 tr('这条字幕在兔白之后又被改过，为了不盖掉你的修改，没有动它。'), tone='warning')
        button.clicked.connect(toggle)
        row.addWidget(button)
        return frame

    # --- buttons --------------------------------------------------------
    def _jump(self):
        c = self.controller
        window = c.window
        key = self.detail_key
        plan = c.plan
        category = plan.category(key) if plan else None
        rows = [row for row in (category.rows if category else ()) if isinstance(row, dict)]
        self.accept()
        if key == 'speech':
            window._open_ai_repair_speech()
        elif rows and (rows[0].get('cue_ids') or rows[0].get('target') == 'speakers'):
            window._open_completion_review_row(rows[0])
        else:
            window._show_completion_review_details()

    def _secondary(self):
        c = self.controller
        if c.state == 'idle':
            self.reject()
        elif c.state == 'running':
            c.cancel()
        elif c.state == 'done':
            if c.restore():
                self.accept()
        else:
            self.reject()

    def _primary(self):
        c = self.controller
        if c.state == 'idle':
            c.start(self.chosen)
        elif c.state == 'running':
            self.hide()
        elif c.state == 'done':
            self.accept()
        elif c.state == 'waiting':
            c.write()
        else:
            c.reset()
            self.detail_key = ''
            self._build_cards()
            self.refresh()


def begin_repair(window):
    """「交给兔白」: she starts at once, or the window says first what it costs."""
    if not window._ai_repair.begin():
        open_repair(window)


def open_repair(window):
    """The card's click: the window for the current state (one at a time)."""
    controller = window._ai_repair
    dialog = controller.dialog
    if dialog is not None:
        try:
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            return dialog
        except RuntimeError:
            controller.dialog = None
    dialog = RepairDialog(controller, window)
    controller.dialog = dialog

    def closed(_result=0):
        if controller.dialog is dialog:
            controller.dialog = None
            controller._recall()
            controller.changed.emit()
        dialog.deleteLater()
    dialog.finished.connect(closed)
    dialog.show()
    return dialog
