"""MCP adapters for Bunny. SDK, discovery and network stay on the chat worker."""
from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import Future, TimeoutError
from functools import lru_cache
from pathlib import Path
from contextvars import ContextVar

from PySide6.QtCore import Qt, Slot, QObject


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
    elif ticket.get('project_id'):
        bridge._production.check_snapshot(ticket)


def _check_access(bridge, method, params, confirmed):
    from . import bunny_files, bunny_hands, bunny_permissions
    values = bunny_permissions.load()
    bunny_hands.check_mcp(method, params, values, confirmed=confirmed)
    if method in ('puppet_observe_snapshot', 'puppet_render_preview_strip') or params.get('observe'):
        if not values.get('see_screen'):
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
    from ..design.widget_teardown import thread_of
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


def local_call(worker, name, arguments):
    def send(method, ctx=None, **params):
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
    return data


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
