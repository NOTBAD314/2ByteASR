"""MCP adapters for Bunny. SDK, discovery and network stay on the chat worker."""
from __future__ import annotations

from ..design.widget_teardown import thread_of

import asyncio
import base64
import json
import time
from concurrent.futures import Future, TimeoutError
from functools import lru_cache
from pathlib import Path
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, Slot


_dispatch = ContextVar('bunny_dispatch')


def _send(method, ctx=None, **params):
    return _dispatch.get()(method, ctx, **params)


@lru_cache(maxsize=1)
def _server():
    from ..local_mcp.mcp_stdio import build_server
    return build_server(_send)


@lru_cache(maxsize=1)
def catalog():
    return {item.name: item for item in asyncio.run(_server().list_tools())}


_chat = ContextVar('bunny_mcp_chat', default=None)


def plan_kind(window, plan_id):
    bridge = getattr(window, '_bunny_bridge', None)
    return getattr(bridge.plans.get(str(plan_id)), 'kind', '') if bridge else ''


@contextmanager
def _hers(page):
    """What is begun on the workbench in here and written later by a worker is hers too: that writes in ``page._as_ai()``,
    which holds the locks as they are then (``studio_cut_flow``)."""
    from ..timeline.ai_review_commands import held
    if page is None:
        yield
        return
    before, page._as_ai = getattr(page, '_as_ai', None), lambda: held(page.project, page.undo_stack)
    try:
        yield
    finally:
        page._as_ai = before


@contextmanager
def own_write(window, later=True):
    """What her other tools change of the project is her doing too, not the user's (``McpBridge.own_write``), and what the
    user locked holds for it as well: refused in the words the timeline tools use. ``later``: not for a tool that reads."""
    from ..local_mcp.mcp_bridge import BridgeError
    from ..timeline.ai_review import locked
    from .bunny_tools import ToolError, _built
    bridge = getattr(window, '_bunny_bridge', None)
    if bridge is None and locked(getattr(_built(window, 'studio'), 'project', None)):
        bridge = _bridge(window)
    try:
        with nullcontext() if bridge is None else bridge.own_write(later=later), _hers(_built(window, 'studio')):
            yield
    except BridgeError as error:
        if error.code != 'locked_by_user':
            raise
        raise ToolError(str(error)) from None


LINGER_MS = 400             # a slider writes a moment after it was set: 260 ms in the colour panel
MOST_WAIT_S = 2.            # what she does next waits this long at most for it to begin, and then until it is over


class Late(QObject):
    """What a press, a command or a value of hers sets off once her turn is over, where ``own_write`` no longer looks
    (2026-12-23). What the user locked holds for it all the same: a step that changed it is taken back.

    It is over ``LINGER_MS`` after it ran, or when it opens a window, a card or a menu and waits in there (what is pressed
    in it is a turn of its own, the user's or hers), or when the user clicks, types or drops something: their own hand is
    never stopped."""

    def __init__(self, window, page, act, said):
        super().__init__()
        self.window, self.page, self.act, self.said = window, page, act, said
        self.refused, self.over, self.until, self.lock = '', False, None, None
        self.given_up = time.monotonic() + MOST_WAIT_S
        self.timer = QTimer(self, interval=10)
        self.timer.timeout.connect(self._look)

    def run(self):
        from PySide6.QtWidgets import QApplication
        from ..timeline.ai_review_commands import held
        for other in getattr(self.window, '_bunny_late', ()):
            if other is not self and other.until is not None:
                other.end()
        self.there = [*(top for top in QApplication.topLevelWidgets() if top.isVisible()), self._in_front()[-1]]
        self.page._before_keys = [*getattr(self.page, '_before_keys', ()), self.end]
        self.lock = held(self.page.project, self.page.undo_stack)
        self.lock.__enter__()
        QApplication.instance().installEventFilter(self)
        self.timer.start()
        try:
            with _hers(self.page):
                self.act()
        finally:
            self.until = time.monotonic() + LINGER_MS / 1000

    def _in_front(self):
        """The app's own dialogs and cards wait in a loop of their own and are not modal to Qt: with a lock standing she
        never went on after opening the settings (2026-12-23)."""
        from PySide6.QtWidgets import QApplication
        dialogs, host = getattr(QApplication.instance(), '_spring_dialog_guards', None), getattr(self.window, '_modal_host', None)
        return (QApplication.activeModalWidget(), QApplication.activePopupWidget(), dialogs[-1].dialog if dialogs else None,
                host._current_content if host is not None and host.isVisible() else None)

    def _look(self):
        from PySide6.QtWidgets import QProgressDialog
        from .busy_dialog import BusyDialog
        # A window that shows by itself once she is done (「导出完成」) ends nothing: what she set off may still be to come.
        if time.monotonic() >= self.until if self.until is not None else any(
                top is not None and top not in self.there and not isinstance(top, (BusyDialog, QProgressDialog))
                for top in self._in_front()):
            self.end()

    def eventFilter(self, _watched, event):  # noqa: N802 - Qt override
        # Letting go too: a drag they had begun is written then, and is theirs. On Windows the workbench takes its keys
        # before Qt makes an event of them: ``page._before_keys``. What they type to her is no work on the film, and an
        # input method that gives up its words because she took the focus is not their hand.
        kind = event.type()
        typed = kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) and event.spontaneous() or (
            kind == QEvent.Type.InputMethod and self.until is not None and bool(event.commitString() or event.preeditString()))
        if (kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
                     QEvent.Type.TabletPress, QEvent.Type.Wheel) and event.spontaneous()
                or kind == QEvent.Type.Drop or typed and not self._typing_to_her()):
            self.end()
        return False

    def _typing_to_her(self) -> bool:
        from PySide6.QtWidgets import QApplication
        there = QApplication.focusWidget()
        return there is not None and there.objectName() == 'bunnyChatInput'

    def end(self):
        from PySide6.QtWidgets import QApplication
        from ..i18n import tr
        from ..timeline.ai_review import Locked
        if self.over:
            return
        self.over = True
        self.page._as_ai = None                 # a window she opened: what the user begins in it is theirs
        self.page._before_keys = [act for act in getattr(self.page, '_before_keys', ()) if act != self.end]
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        try:
            self.lock.__exit__(None, None, None)
        except Locked as error:
            self.refused = str(error)
            hint = getattr(self.page, '_show_studio_hint', None)
            if hint is not None:
                hint(tr('兔白刚才那一步会动到你锁住的地方，已经退回'))

    def waiting(self) -> bool:
        return not self.over and (self.timer.isActive() or time.monotonic() < self.given_up)


def late(window, act, said='', owner=None):
    """Run ``act`` a moment later as hers (``Late``); ``said``: the receipt she got for it. ``owner``: a widget that may
    be gone by then."""
    from ..timeline.ai_review import locked
    from .bunny_tools import _built
    page = _built(window, 'studio')
    if locked(getattr(page, 'project', None)):
        run = Late(window, page, act, said)
        window._bunny_late = [*getattr(window, '_bunny_late', ()), run]

        def act():
            if getattr(page, '_scrub_active', False):   # the user drags a value: all until they let go is one step, theirs
                run.given_up = time.monotonic() + MOST_WAIT_S
                QTimer.singleShot(30, *there, act)
            else:
                run.run()
    there = [owner] if owner is not None else []
    QTimer.singleShot(0, *there, act)


def late_waiting(window) -> bool:
    return any(run.waiting() for run in getattr(window, '_bunny_late', ()))


def late_refused(window, receipts) -> list:
    """``receipts`` with what was taken back meanwhile told as not done; what has no receipt here gets a line."""
    lates, receipts = getattr(window, '_bunny_late', ()), list(receipts)
    for run in lates:
        if not run.refused:
            continue
        done = '：成功。' + run.said
        where = next((n for n, line in enumerate(receipts) if run.said and done in line), None)
        if where is None:
            receipts.append(f'- 刚才那一步：没做成。{run.refused}')
        else:
            receipts[where] = receipts[where].partition('：成功。')[0] + '：没做成。' + run.refused
    if lates:
        window._bunny_late = [run for run in lates if not run.over and (run.lock is not None or run.waiting())]
    return receipts


def _bridge(window):
    # A distinct owner for revisions, plans and jobs. Never call start(), apply_settings()
    # or stop() on this object: those manage the *external* pipe and credentials.
    bridge = getattr(window, '_bunny_bridge', None)
    if bridge is not None:
        return bridge
    from ..local_mcp.mcp_bridge import McpBridge, BridgeError
    from ..local_mcp.production import production_service_type

    class MemoryJobs(production_service_type()):
        def _can_create_in_library(self):
            from ..projects.studio_project import project_library_root
            from . import bunny_files
            path = project_library_root()
            return bunny_files.resolve(str(path), write=True)[0] == path

        def _require_open_scope(self, path):
            from . import bunny_files, bunny_permissions, bunny_tools
            try:
                values = bunny_permissions.load()
                if (values['level'] != 'guide' and values['read_subtitles'] and values['read_diagnostics']
                        and bunny_files.resolve(str(path), values)[0] == path):
                    return
            except (ValueError, RuntimeError, bunny_tools.ToolError):
                pass
            raise BridgeError('out_of_scope', '请使用兔白权限内的工程')

        def _load_jobs(self):
            pass

        def _persist(self):
            pass

        def run_job(self, kind, snapshot, work, apply=None, **options):
            guard = self.bridge.current_guard
            if apply is not None and guard:
                check, record = guard
                callback = apply

                def apply(result, job):
                    check()
                    return record(lambda: callback(result, job))

            return super().run_job(kind, snapshot, work, apply, **options)

    class ChatBridge(McpBridge):
        current_guard = None

        def start(self):
            raise PermissionError('兔白内部操作不开放外部访问')

        def stop(self, reason=''):
            self._production.stop(reason)

        def _ask(self, plan, *, undo):
            # Chat consent was checked for this operation, not for a prior preview.
            self._decided(plan.id, True, undo)
            if plan.status != ('undone' if undo else 'applied'):
                raise BridgeError('apply_failed', plan.message or '未能套用计划')

    bridge = ChatBridge(window)
    bridge.settings = dict(enabled=True, scope='current', allow_edits=True,
                           allow_glossary=True, allow_export=True, export_dir='')
    bridge._production = MemoryJobs(bridge)
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance()
    if app is not None:
        app.aboutToQuit.connect(bridge.stop)
    window._bunny_bridge = bridge
    return bridge


class GuiCalls(QObject):
    """One worker owns this queued connection. Never accept a late answer after cancellation."""

    def __init__(self, chat, worker):
        super().__init__(chat)
        self.chat = chat
        self.worker = worker
        worker.gui_call.connect(self.invoke, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self.deleteLater)

    @Slot(object)
    def invoke(self, request):
        future, method, params, deadline, *follow = request
        if not future.set_running_or_notify_cancel():
            return
        try:
            def active():
                return (time.monotonic() < deadline and self.chat._worker is self.worker
                        and not self.worker.isInterruptionRequested())

            if not active():
                raise PermissionError('本次请求已取消')
            if method == '_state':
                from .bunny_chat import app_state
                from .bunny_native import state_delta
                current = app_state(self.chat.window_, self.chat.ready)
                value = state_delta(self.chat._last_tool_state, current)
                self.chat._last_tool_state = current
            elif method == '_preview':
                from . import bunny_permissions, bunny_tools
                from .bunny_chat import MAX_SHOTS
                value = None
                if self.chat._shots < MAX_SHOTS:
                    result = bunny_tools.run_turn(self.chat.window_, [('look_screen', {})], bunny_permissions.load())
                    if result.images:
                        self.chat._shots += 1
                        value = result.images[0]
                        self.chat._show_shot(value)
            elif method == '_show':
                value = self.chat._show_shot(params['shot'])
            else:
                key = _chat.set(self.chat)
                try:
                    value = dispatch(self.chat.window_, method, params, active=active,
                                     confirmed=getattr(self.worker, '_hands_confirmed', False) is True)
                finally:
                    _chat.reset(key)
                if follow and follow[0] and isinstance(value, dict) and value.get('job_id') and value.get('status'):
                    value = self.follow(method, value)
            future.set_result(value)
        except Exception as exc:
            future.set_exception(exc)


    def follow(self, method, ticket):
        from shiboken6 import isValid
        from . import bunny_jobs, bunny_permissions
        from ..local_mcp.production import ACTIVE, PROTOCOL
        if ticket.get('protocol') != PROTOCOL:
            return ticket
        chat, worker = self.chat, self.worker
        bridge = _bridge(chat.window_)
        service = bridge._production
        job_id = ticket['job_id']
        job = service.get_owned_job(job_id)
        generation = chat._generation
        permissions = bunny_permissions.load()

        def check():
            if (not isValid(chat) or not isValid(worker) or chat._worker is not worker
                    or chat._generation != generation or worker.isInterruptionRequested()):
                raise PermissionError('本次请求已取消')
            if permissions != bunny_permissions.load():
                raise PermissionError('兔白权限已变化，已停止等待任务')
            if service.get_owned_job(job_id) is not job:
                raise PermissionError('原任务已替换')

        def cancel():
            if (method not in ('get_job', 'cancel_job') and service.jobs.get(job_id) is job
                    and job.get('status') in ('running', 'queued') and job_id in service.cancel_callbacks):
                service.op_cancel_job(job_id)

        def read():
            if job['status'] in ACTIVE:
                return job
            result = service.public_job(job)
            if method not in ('get_job', 'cancel_job'):
                verify_completion(bridge, result)
                chat._hands_record(None, f'- local_mcp({method})：任务已完成，已核对回执。')
            return result

        def progress(message):
            signal = getattr(worker, 'progress', None)
            if signal is not None:
                signal.emit(message)

        return bunny_jobs.watch(bridge, read, check, cancel, progress)


def verify_completion(bridge, ticket):
    status = ticket.get('status')
    data = ticket.get('result')
    if status != 'completed' or not isinstance(data, dict):
        error = ticket.get('error') or {}
        message = error.get('message') or ticket.get('message') or status
        raise ValueError(f'任务未完成：{str(message)[:160]}')
    if data.get('snapshot_fresh') is False or data.get('api_completed') is False or data.get('partial_failures'):
        raise ValueError('任务结果不完整或已过期，请核对原任务。')
    kind = ticket['kind']
    if kind in ('export_video', 'puppet_preview_video'):
        path = Path(data.get('output_path') or data.get('path') or '')
        size = path.stat().st_size if path.is_file() else 0
        if not size or size != data.get('size_bytes', size):
            raise ValueError('没有读回完整的导出文件。')
    elif kind in ('save_project', 'open_project', 'create_media_project', 'recognition'):
        page, project = bridge._project()
        path = Path(data.get('project_path') or '')
        current = Path(page.session.project_path or '')
        if not path.is_file() or path.resolve() != current.resolve() or data.get('project_id') != project.project_id:
            raise ValueError('任务返回的工程与当前工程不一致。')
        if kind == 'save_project':
            if not data.get('saved') or not data.get('size_bytes') or path.stat().st_size != data['size_bytes']:
                raise ValueError('工程保存未核实。')
        if kind == 'recognition' and data.get('cue_count') != len(project.cues):
            raise ValueError('识别结果与当前工程字幕数量不一致。')
    elif data.get('applied'):
        _, project = bridge._project()
        if data.get('puppet_id') and data.get('clip_id'):
            actual = bridge._production._puppet_at(project, data['puppet_id'], data['clip_id'])
            if actual.revision != data.get('puppet_revision'):
                raise ValueError('木偶修改与工作台当前内容不一致。')
        else:
            bridge._production.check_snapshot(data)
    elif 'started_at_revision' in ticket:       # it wrote; that the user has gone on editing since is no failure
        bridge._production.require_known(ticket['project_id'], ticket['revision'], permission=None, idle=False)
    elif ticket.get('project_id'):
        bridge._production.check_snapshot(ticket)


def _check_access(bridge, method, params, confirmed):
    from . import bunny_files, bunny_hands, bunny_permissions
    values = bunny_permissions.load()
    bunny_hands.check_mcp(method, params, values, confirmed=confirmed)
    if bunny_hands.needs_sight(method, params) and not values.get('see_screen'):
        raise PermissionError('请先允许兔白看图')
    if method == 'apply_plan' and plan_kind(bridge.window, params.get('plan_id')) == 'glossary' and not confirmed:
        raise PermissionError('写入术语库需要按「帮我做」')

    def file(path, **options):
        if isinstance(path, str) and path:
            if not Path(path).is_absolute():
                raise PermissionError('请使用授权目录内的完整路径')
            resolved, _ = bunny_files.resolve(path, values, **options)
            if Path(path) != resolved:
                raise PermissionError('请使用授权目录内的完整路径')

    for key in ('path', 'project_path', 'media_path', 'theme', 'subtitles'):
        arg = params.get(key)
        for path in arg if isinstance(arg, list) else [arg]:
            file(path)
    if method == 'draw_code_clip' and isinstance(params.get('images'), dict):
        for path in params['images'].values():
            file(path)
    if method == 'apply_cut_sheet':
        media = params['sheet'].get('media', {})
        for entry in media.values():
            raw = entry.get('path') if isinstance(entry, dict) else entry
            if not isinstance(raw, str) or not raw.strip():
                raise PermissionError('需要授权目录内的完整素材路径')
            file(raw.strip())
    if method in ('export_video', 'export', 'export_caption_theme'):
        if not confirmed:
            raise PermissionError('写文件需要按「帮我做」')
        if params.get('destination') == 'authorized_folder':
            folders = bunny_files.folders(values)
            if len(folders) != 1:
                raise PermissionError('请指定唯一的兔白授权文件夹')
            file(str(folders[0]), write=True)
            bridge.settings['export_dir'] = str(folders[0])
        else:
            from ..local_mcp.mcp_common import EXPORT_FOLDER
            page, _ = bridge._project()
            if not page.session.project_path:
                raise PermissionError('请先保存工程')
            file(str(Path(page.session.project_path).parent / EXPORT_FOLDER), write=True, must_exist=False)
    if method == 'create_media_project':
        from ..projects.studio_project import project_library_root
        file(str(project_library_root()), write=True)
    return values


def dispatch(window, method, params, *, active=lambda: True, confirmed=False):
    from . import bunny_tools
    from ..local_mcp.production import OPERATIONS
    from PySide6.QtCore import QThread
    if QThread.currentThread() != thread_of(window):
        raise RuntimeError('工作台只能在主线程操作')
    if not active():
        raise PermissionError('请求已取消')
    bridge = _bridge(window)
    handler = getattr(bridge, 'op_' + method, None)
    if method.endswith('huazi') or method == 'get_huazi_preview' or (method not in OPERATIONS and not callable(handler)):
        raise ValueError('未注册的兔白 MCP 操作')
    chat = _chat.get()
    generation = getattr(chat, '_generation', None)
    worker = getattr(chat, '_worker', None)

    def check():
        if chat is not None and (getattr(chat, '_generation', None) != generation or
                                 (worker is not None and (chat._worker is not worker or worker.isInterruptionRequested()))):
            raise PermissionError('原始问题已取消或替换')
        return _check_access(bridge, method, params, confirmed is True)

    def record(action):
        page = bridge._page()
        stack = getattr(page, 'undo_stack', None)
        before = stack.index() if stack is not None else 0
        from .bunny_readback import capture
        restore = capture(page) if stack is not None and getattr(page, 'project', None) is not None else None
        outcome = '执行中断，已有部分修改'
        try:
            answer = action()
            outcome = '成功'
            return answer
        finally:
            if (chat is not None and stack is not None and bridge._page() is page
                    and stack is page.undo_stack and stack.index() > before):
                item = bunny_tools._pushed(page, before, method)
                item.restore = restore
                chat._hands_record(item, f'- local_mcp({method})：{outcome}。{stack.command(before).text()}')

    def invoke():
        if not active():
            raise PermissionError('请求已取消')
        return bridge._production_call(method, params) if method in OPERATIONS else handler(**params)

    previous = bridge.current_guard
    bridge.current_guard = check, record
    try:
        values = check()
        result = record(invoke)
        if isinstance(result, dict) and result.get('undoable') is True:
            result.setdefault('applied', True)          # what the chat counts as done (bunny_progress.confirm_steps)
        if method == 'status':
            result['permissions'] = dict(read=values['read_subtitles'], level=values['level'],
                                         allow_paid=values['allow_paid'], see_screen=values['see_screen'])
        return result
    finally:
        bridge.current_guard = previous
        bridge.settings['export_dir'] = ''


def on_gui(worker, method, *, _follow_job=False, **params):
    future = Future()
    worker.gui_call.emit((future, method, params, time.monotonic() + 120, _follow_job))
    for _ in range(1200):
        if worker.isInterruptionRequested():
            break
        try:
            value = future.result(timeout=.1)
            if isinstance(value, Future):
                from .bunny_jobs import wait
                return wait(worker, value)
            return value
        except TimeoutError:
            if future.done():
                raise
    future.cancel()
    raise TimeoutError('等待工作台超时或已取消，请核对执行状态')


MOST_PICTURES = 12          # what one call of the timeline tools can give; each is sent to her AI once


def _pictures(worker, result):
    """The pictures a tool answered with go to her AI with the answer, and small into the chat."""
    from PySide6.QtGui import QImage
    from . import bunny_permissions
    from .bunny_vision import pasted
    found = [item for item in result.content if item.type == 'image']
    if not found:
        return ''
    if not bunny_permissions.load().get('see_screen'):          # a card she drew: the film may be in it by now
        return '图没有给你：用户没有打开「让兔白截图看 2ByteASR 的画面」。画好了，可以照常放上去，别说你看过画面。'
    if not worker.session.sees:
        return '图没有给你：现在用的 AI 模型看不了图。别说你看过画面。'
    room, before = max(0, MOST_PICTURES - len(worker._images)), getattr(worker, '_images_before', 0) + len(worker._images)
    shots = [pasted(QImage.fromData(base64.b64decode(item.data))) for item in found[:room]]
    for shot in shots:
        on_gui(worker, '_show', shot=shot)
    worker._images = (*worker._images, *shots)
    return ('图在这条消息后面，' + (f'这个工具的从第 {before + 1} 张开始，它说的第 1 张就是那一张；' if before and shots else '') + (
        '照图说；看不清就说看不清。' if len(shots) == len(found) else f'一次最多 {MOST_PICTURES} 张，只给了前 {len(shots)} 张。'))


def _notes_unseen(worker):
    """Why the user's notes come without their pictures; '' when she gets those too."""
    from . import bunny_permissions
    if not bunny_permissions.load().get('see_screen'):
        why = '用户没有打开「让兔白截图看 2ByteASR 的画面」'
    elif not worker.session.sees:
        why = '现在用的 AI 模型看不了图'
    else:
        return ''
    return f'意见的图没有给你：{why}。照文字和 where 做，别说你看过画面。'


def local_call(worker, name, arguments):
    unseen = ''

    def send(method, ctx=None, **params):
        nonlocal unseen
        if method == 'list_notes' and params.get('pictures'):       # what they wrote she may read all the same
            unseen = _notes_unseen(worker)
            params['pictures'] = not unseen
        return on_gui(worker, method, _follow_job=True, **params)

    token = _dispatch.set(send)
    try:
        result = asyncio.run(_server().call_tool(name, arguments))
    finally:
        _dispatch.reset(token)
    if result.is_error:
        raise ValueError(result.content[0].text)
    data = result.structured_content
    if data is None:
        data = [item.text for item in result.content if item.type == 'text']
        if len(data) == 1:
            try:
                data = json.loads(data[0])
            except ValueError:
                pass
    said = unseen if unseen and data['notes'] else _pictures(worker, result)
    if not said or not isinstance(data, dict):
        return data
    return {**data, 'pictures_note': ' '.join(filter(None, (data.get('pictures_note'), said)))}


def execute(worker, name, args):
    if name == 'local_mcp':
        return local_call(worker, args['name'], args.get('arguments', {}))
    from . import bunny_permissions
    from ..local_mcp import mcp_external_client as client

    def allowed():
        return (getattr(worker, '_hands_confirmed', False) is True and not worker.isInterruptionRequested()
                and bunny_permissions.load()['level'] != 'guide')

    if not allowed() or (name, args) not in getattr(worker, '_background', ()):
        raise PermissionError('调用外部服务需要按「帮我做」')
    if name == 'external_list':
        return client.discover()
    if name == 'external_call':
        return client.call_tool(args['server'], args['name'], args.get('arguments', {}), confirm=lambda _: allowed())
    raise ValueError('未知工具')
