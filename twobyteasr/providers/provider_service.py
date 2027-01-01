"""Persistent in-process broker for HTTP and one-shot CLI AI adapters."""

from __future__ import annotations

import hashlib
import copy
import json
import math
import queue
import threading
import time
import uuid
import contextvars
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Mapping, Sequence

from ..storage.half_characters import whole, whole_reply
from .ai_providers import (
    AIProvider,
    AIProviderError,
    AITransport,
    ProviderStatus,
    adapter_for_stage,
    transport_for_stage,
)
from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR, ResourceGovernor, ResourceKind
from . import ai_journal
from .provider_diagnostics import redact_diagnostics


ALONE_AT_ONCE = 64              # requests that go on after their run was stopped, without a place of their own


class ProviderHealthState(str, Enum):
    UNKNOWN = "UNKNOWN"
    READY = "READY"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    UPGRADE_REQUIRED = "UPGRADE_REQUIRED"


@dataclass(frozen=True)
class ProviderCapabilityManifest:
    text: bool = True
    vision: bool = False
    structured_output: bool = True
    structured_output_mode: str = "JSON_MODE"
    streaming: bool = False
    reasoning: bool = False
    tool_calling: bool = False
    max_context: int | None = None
    models: tuple[str, ...] = ()
    outer_json: bool | None = None
    native_schema: bool | None = None
    capability_state: str = 'unverified'


@dataclass(frozen=True)
class ProviderHealth:
    state: ProviderHealthState
    message: str
    checked_monotonic: float
    models: tuple[str, ...] = ()
    category: str = ''
    authenticated: bool | None = None
    request_succeeded: bool | None = None
    auth_evidence: str = ''
    diagnostics: Mapping[str, Any] = field(default_factory=dict)


LINE_AGAIN_SECONDS = 10.0       # how long "nobody answers there" is believed without asking again


@dataclass
class _ProviderRuntime:
    key: str
    stage: str
    transport: AITransport
    adapter: AIProvider | None
    manifest: ProviderCapabilityManifest
    configuration_error: str = ""
    health: ProviderHealth = field(default_factory=lambda: ProviderHealth(
        ProviderHealthState.UNKNOWN, "尚未检测", 0.0,
    ))
    failure_count: int = 0
    circuit_open_until: float = 0.0
    circuit_reason: str = ""
    probe_lock: Any = field(default_factory=threading.Lock)
    login_lock: Any = field(default_factory=threading.Lock)
    executable_identity: Any = None


@dataclass
class ProviderRequestHandle:
    request_id: str
    provider_id: str
    deadline_monotonic: float
    submitted_monotonic: float = field(default_factory=time.monotonic)
    _event: threading.Event = field(default_factory=threading.Event)
    _cancelled: threading.Event = field(default_factory=threading.Event)
    _value: Any = None
    _error: BaseException | None = None
    request_timeout_seconds: float | None = None
    timeout_category: str = "timeout"
    trace: dict[str, Any] = field(default_factory=dict)
    waited_seconds: float = 0.              # for the same request of another run, on top of its own time

    absolute_deadline: float | None = None

    def waited(self, seconds: float) -> None:
        # A journal wait may extend the queue allowance, never the owner's absolute budget.
        until = self.deadline_monotonic + seconds
        if self.absolute_deadline is not None:
            until = min(until, self.absolute_deadline)
        self.waited_seconds += until - self.deadline_monotonic
        self.deadline_monotonic = until

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def result(self, timeout: float | None = None) -> Any:
        if not self._event.wait(timeout):
            self.cancel()
            raise AIProviderError("AI 请求超时。", category=self.timeout_category)
        if self._error is not None:
            raise self._error
        return self._value


@dataclass(order=True)
class _QueuedProviderRequest:
    sort_priority: int
    sequence: int
    handle: ProviderRequestHandle = field(compare=False)
    runtime: _ProviderRuntime = field(compare=False)
    messages: Sequence[Mapping[str, Any]] = field(compare=False)
    schema: Mapping[str, Any] | None = field(compare=False)
    kwargs: dict[str, Any] = field(compare=False)
    external_cancel: Callable[[], bool] | None = field(compare=False, default=None)
    callbacks: dict[str, Callable[..., Any]] = field(compare=False, default_factory=dict)
    lane: str = field(compare=False, default='')
    call_context: Any = field(compare=False,default=None)
    keep: Any = field(compare=False, default=None)          # ai_journal: the feature wants this request on record


def _says_stop(check: Callable[[], bool] | None) -> bool:
    """Some callers answer True when they were stopped, others raise."""
    if check is None:
        return False
    try:
        return bool(check())
    except Exception:  # noqa: BLE001 - whatever it raises, it does not want to go on
        return True


@dataclass(frozen=True)
class _KeptCancellation:
    """The owner can revoke permission to send/deliver while we still collect a paid reply."""
    owner_stopped: Callable[[], bool]
    shutdown: Callable[[], bool]

    def __call__(self):
        return self.shutdown()

    def send_stopped(self):
        return self.shutdown() or self.owner_stopped()


class AIClient(AIProvider):
    """Thin request facade; the ProviderService owns lifecycle and policy."""

    def __init__(
        self,
        service: "ProviderService",
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
    ) -> None:
        self._service = service
        from .request_snapshot import freeze_request_settings
        self._settings = freeze_request_settings(settings, stage)
        self._stage = str(stage)
        self._sender = sender
        self.transport = transport_for_stage(settings, stage)
        models = settings.get("models", {}) if isinstance(settings, Mapping) else {}
        from .llm_config import endpoint_from_settings
        effective_endpoint = endpoint_from_settings(self._settings, stage)
        self.model = str(effective_endpoint.get('model') or '')
        self.native_chat_tools = (self.transport is AITransport.OPENAI_COMPATIBLE
                                  and effective_endpoint.get('protocol') in {'openai_compatible_chat', 'chat'}
                                  and bool(effective_endpoint.get('url')))
        if self.transport is AITransport.ANTIGRAVITY_CLI:
            self.provider_id = "google_antigravity"
        elif self.transport is AITransport.GROK_CLI:
            self.provider_id = "grok_oauth"
        elif self.transport is AITransport.CODEX_CLI:
            self.provider_id = "openai_codex_cli"
        elif self.transport.value.endswith("_cli"):
            from .agent_cli_providers import provider_class
            agent = provider_class(self.transport)
            self.provider_id = agent.provider_id if agent is not None else self.transport.value
        else:
            self.provider_id = str(effective_endpoint.get('provider') or "custom")
        self.last_timings: dict[str, float | bool] = {}

    def capabilities(self) -> ProviderCapabilityManifest:
        return self._service.capabilities(
            self._settings, self._stage, sender=self._sender,
        )

    def concurrent_client(self) -> "AIClient":
        """Own the last-request receipt while sharing bounded broker admission."""
        child = copy.copy(self)
        child._settings = copy.deepcopy(self._settings)
        child._last_request_trace = {}
        child.last_timings = {}
        return child

    def structured_output_mode(self) -> str:
        return self.capabilities().structured_output_mode

    def health(self, *, refresh: bool = False) -> ProviderHealth:
        return self._service.health(
            self._settings, self._stage, sender=self._sender, refresh=refresh,
        )

    def validate(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        use_cache: bool = True,
        on_progress=None,
    ) -> ProviderStatus:
        started = time.monotonic()
        previous_health = self.cached_health()
        health = self._service.health(
            self._settings,
            self._stage,
            sender=self._sender,
            refresh=not use_cache,
            timeout=max(0.1, float(timeout)),
            cancel_check=cancel_check,
            on_progress=on_progress,
        )
        elapsed = time.monotonic() - started
        self.last_timings = {
            **self.invocation_trace().get("timings", {}),
            "cache_hit": bool(use_cache and health is previous_health),
            "total_seconds": elapsed,
        }
        return ProviderStatus(
            health.state not in {ProviderHealthState.UNAVAILABLE},
            health.authenticated if health.authenticated is not None else health.state is ProviderHealthState.READY,
            health.message,
            health.models,
            category=health.category, request_succeeded=health.request_succeeded,
            auth_evidence=health.auth_evidence, diagnostics=health.diagnostics,
        )

    def cli_diagnostics(self):
        runtime = self._service._runtime_for(self._settings, self._stage, self._sender)
        getter = getattr(runtime.adapter, 'cli_diagnostics', None)
        return getter() if callable(getter) else {}

    def json_capabilities(self, *, probe=False, cancel_check=None):
        return self._service.json_capabilities(self._settings, self._stage,
            sender=self._sender, probe=probe, cancel_check=cancel_check)

    def cli_update_plan(self):
        runtime = self._service._runtime_for(self._settings, self._stage, self._sender)
        action = getattr(runtime.adapter, 'cli_update_plan', None)
        if not callable(action):
            raise AIProviderError('当前适配器没有已验证的自更新流程。', category='unsupported')
        self._service._claim_probe(runtime)
        try:
            return action()
        finally:
            runtime.probe_lock.release()

    def update_cli(self, plan, *, user_confirmed=False, cancel_check=None):
        runtime = self._service._runtime_for(self._settings, self._stage, self._sender)
        action = getattr(runtime.adapter, 'update_cli', None)
        if not callable(action):
            raise AIProviderError('当前适配器没有已验证的自更新流程。', category='unsupported')
        if not user_confirmed:
            raise AIProviderError('请先确认更新目标路径和动作。', category='explicit_update_required')
        with self._service._lock:
            self._service._assert_not_updating(runtime)
            peers = [other for other in self._service._runtimes.values() if other.transport is runtime.transport]
            provider_ids = {str(getattr(other.adapter, 'provider_id', 'unavailable')) for other in peers}
            busy = any(h.provider_id in provider_ids for h in (*self._service._handles.values(), *self._service._alone.values())) or any(
                other.login_lock.locked() or other.probe_lock.locked() for other in peers)
            if busy:
                raise AIProviderError('这份 CLI 仍有任务、检测或登录流程，请完成或取消后更新。', category='provider_busy')
            # Reservation and busy checks share submit/login's registration
            # lock. New work cannot slip between the check and the updater.
            self._service._updating_transports.add(runtime.transport)
        try:
            try:
                status = action(plan, user_confirmed=user_confirmed, cancel_check=cancel_check)
            except BaseException as exc:
                self._service.invalidate_cli(runtime.transport, preserve_adapter=runtime.adapter)
                category = getattr(exc, 'category', 'cli_update_failed')
                runtime.health = ProviderHealth(ProviderHealthState.UPGRADE_REQUIRED if category == 'upgrade_required'
                    else ProviderHealthState.UNKNOWN, str(exc), time.monotonic(), category=category,
                    request_succeeded=False, diagnostics=getattr(runtime.adapter, 'cli_diagnostics', lambda: {})())
                raise
            self._service.invalidate_cli(runtime.transport, preserve_adapter=runtime.adapter)
            runtime.health = ProviderHealth(self._service._health_from_status(status), status.message, time.monotonic(),
                tuple(status.models), category=status.category, authenticated=status.authenticated,
                request_succeeded=status.request_succeeded, auth_evidence=status.auth_evidence, diagnostics=status.diagnostics)
            return status
        finally:
            with self._service._lock:
                self._service._updating_transports.discard(runtime.transport)

    def cached_health(self):
        return self._service._runtime_for(self._settings,self._stage,self._sender).health

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        max_tokens: int = 3500,
        temperature: float = 0.2,
        timeout: float | tuple[float, float] = 120.0,
        cancel_check: Callable[[], bool] | None = None,
        stage: str = "",
        **kwargs: Any,
    ) -> str:
        seconds = max(timeout) if isinstance(timeout, tuple) else float(timeout)
        started = time.monotonic()
        self._last_request_trace = {}
        handle = self.submit(
            messages,
            timeout=seconds,
            cancel_check=cancel_check,
            max_tokens=max_tokens,
            temperature=temperature,
            stage=stage,
            **kwargs,
        )
        policy = kwargs.get("_timeout_policy")
        wait_seconds = policy.queue + policy.total if policy is not None else seconds
        try:
            if policy is not None:
                while not handle._event.wait(.02):
                    if cancel_check is not None and cancel_check():
                        handle.cancel()
                        raise AIProviderError("AI 请求已取消。", category="cancelled")
                    if time.monotonic() >= handle.deadline_monotonic:
                        handle.cancel()
                        diagnostics = kwargs.get("request_diagnostics")
                        cleanup_deadline = getattr(policy, 'cleanup_deadline_monotonic', None)
                        if cleanup_deadline is not None:
                            cleanup_started = time.monotonic()
                            handle._event.wait(max(0., cleanup_deadline-cleanup_started))
                            if diagnostics is not None:
                                cleanup_pending = bool(diagnostics.get('cleanup_pending')) or not handle._event.is_set()
                                diagnostics.update(cleanup_wait_ms=round((time.monotonic()-cleanup_started)*1000,3),
                                    cleanup_complete=handle._event.is_set() and not cleanup_pending,
                                    cleanup_pending=cleanup_pending)
                        if diagnostics is not None and handle.timeout_category == "queue_timeout":
                            diagnostics["queue_wait_ms"] = round((time.monotonic()-handle.submitted_monotonic)*1000, 3)
                        raise AIProviderError("AI 请求超时。", category=handle.timeout_category)
            value = self._result(handle, wait_seconds, cancel_check)
        finally:
            self._last_request_trace = copy.deepcopy(handle.trace)
            self._last_request_trace.setdefault('request_id', handle.request_id)
            self._last_request_trace.setdefault('receipt_status', 'complete' if handle._event.is_set() else 'cleanup_pending')
        self.last_timings = {**self.invocation_trace().get("timings", {}), "total_seconds": time.monotonic() - started}
        return str(value)

    @staticmethod
    def _result(handle: ProviderRequestHandle, seconds: float, cancel_check) -> Any:
        """The answer. A stop ends the wait for a kept request at once, not the request (``_execute``)."""
        limit = max(0.1, seconds) + 1.0
        if ai_journal.asked() is not None or cancel_check is not None:
            end = time.monotonic() + limit
            while not handle._event.wait(.05) and time.monotonic() < end + handle.waited_seconds:
                if handle.absolute_deadline is not None and time.monotonic() >= handle.absolute_deadline:
                    handle.cancel()
                    raise AIProviderError("AI 请求超时。", category=handle.timeout_category)
                if _says_stop(cancel_check):
                    handle.cancel()
                    raise AIProviderError("AI 请求已取消。", category="cancelled")
            limit = 0.
        result = handle.result(limit)
        if handle.cancelled or _says_stop(cancel_check):
            raise AIProviderError("AI 请求已取消。", category="cancelled")
        return result

    def submit(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        timeout: float | tuple[float, float] = 120.0,
        cancel_check: Callable[[], bool] | None = None,
        priority: int = 0,
        max_tokens: int = 3500,
        temperature: float = 0.2,
        stage: str = "",
        **kwargs: Any,
    ) -> ProviderRequestHandle:
        seconds = max(timeout) if isinstance(timeout, tuple) else float(timeout)
        kwargs.setdefault('_scheduler_stage',getattr(self,'scheduling_lane',self._stage))
        return self._service.submit(
            self._settings,
            self._stage,
            messages,
            sender=self._sender,
            timeout=seconds,
            cancel_check=cancel_check,
            priority=priority,
            max_tokens=max_tokens,
            temperature=temperature,
            _adapter_stage=stage,
            **kwargs,
        )

    def structured_complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        schema: Mapping[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        timeout = kwargs.pop("timeout", 120.0)
        adapter_stage = kwargs.pop("stage", "")
        seconds = max(timeout) if isinstance(timeout, tuple) else float(timeout)
        started = time.monotonic()
        from .llm_config import active_service_values
        selected = active_service_values(dict(self._settings), stage=self._stage)
        from .asr_provider_snapshot import snapshot_in_settings
        snapshot = snapshot_in_settings(self._settings)
        if self.transport is not AITransport.OPENAI_COMPATIBLE:
            kwargs.setdefault('native_structured_output', snapshot.structured_output if snapshot is not None
                              else bool(selected.get('structured_output', True)))
        self._last_request_trace = {}
        kwargs.setdefault('_scheduler_stage',getattr(self,'scheduling_lane',self._stage))
        handle = self._service.submit(
            self._settings,
            self._stage,
            messages,
            schema=dict(schema),
            sender=self._sender,
            timeout=seconds,
            _adapter_stage=adapter_stage,
            **kwargs,
        )
        try:
            value = self._result(handle, seconds, kwargs.get('cancel_check'))
        finally:
            self._last_request_trace = copy.deepcopy(handle.trace)
            self._last_request_trace.setdefault('request_id', handle.request_id)
            self._last_request_trace.setdefault('receipt_status', 'complete' if handle._event.is_set() else 'cleanup_pending')
        self.last_timings = {**self.invocation_trace().get("timings", {}), "total_seconds": time.monotonic() - started}
        if not isinstance(value, dict):
            raise AIProviderError("AI 服务返回的 JSON 不是对象。", category="structured_output")
        return value

    def login(
        self,
        *,
        timeout: float = 300.0,
        on_progress: Callable[[str], None] | None = None,
        cancel_check=None,
        user_initiated: bool = False,
    ) -> ProviderStatus:
        return self._service.login(
            self._settings, self._stage, sender=self._sender, timeout=timeout,
            on_progress=on_progress,
            cancel_check=cancel_check,
            user_initiated=user_initiated,
        )

    def logout(self, *, cancel_check=None):
        runtime = self._service._runtime_for(self._settings,self._stage,self._sender)
        action = getattr(runtime.adapter,"logout",None)
        if not callable(action):raise AIProviderError("当前服务不支持退出登录。",category="unsupported")
        with self._service._lock:
            self._service._assert_not_updating(runtime)
            if not runtime.login_lock.acquire(blocking=False):
                raise AIProviderError('当前登录操作尚未结束。', category='login_in_progress')
        try:
            status = action(cancel_check=cancel_check)
        finally:
            runtime.login_lock.release()
        runtime.health = ProviderHealth(ProviderHealthState.AUTH_REQUIRED,status.message,time.monotonic())
        return status

    def cancel_login(self):
        runtime = self._service._runtime_for(self._settings,self._stage,self._sender)
        return getattr(runtime.adapter,"cancel",lambda:False)()

    def discover_models(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        refresh: bool = False,
    ) -> tuple[str, ...]:
        return self._service.discover_models(
            self._settings,
            self._stage,
            sender=self._sender,
            timeout=timeout,
            cancel_check=cancel_check,
            refresh=refresh,
        )

    def invocation_trace(self) -> dict[str, Any]:
        """Return the redaction-ready trace from the actual owned adapter."""
        if hasattr(self, '_last_request_trace'):
            return copy.deepcopy(self._last_request_trace)
        return self._service.invocation_trace(
            self._settings, self._stage, sender=self._sender,
        )

    def record_validation(self, seconds: float, error: str = "") -> None:
        runtime = self._service._runtime_for(self._settings, self._stage, self._sender)
        if runtime.adapter is not None:
            from .provider_diagnostics import redact_diagnostics
            runtime.adapter.last_timings["schema_parse_seconds"] = seconds
            runtime.adapter.last_invocation_trace["schema_error"] = redact_diagnostics(error)


class ProviderService:
    """Persistent broker with typed health, deadlines, cancellation and circuit state."""

    def __init__(
        self,
        *,
        workers: int | None = None,
        governor: ResourceGovernor | None = None,
        circuit_failures: int = 3,
        circuit_seconds: float = 30.0,
    ) -> None:
        from ..system.task_resources import task_budget
        self._workers_requested = max(1, int(workers if workers is not None else task_budget().ai_requests))
        self._governor = governor or GLOBAL_RESOURCE_GOVERNOR
        self._circuit_failures = max(1, int(circuit_failures))
        self._circuit_seconds = max(1.0, float(circuit_seconds))
        self._lock = threading.RLock()
        self._runtimes: dict[str, _ProviderRuntime] = {}
        from .fair_request_queue import FairRequestQueue
        self._queue = FairRequestQueue(self._workers_requested)
        self._threads: list[threading.Thread] = []
        self._closed = 0
        self._alone: dict[str, ProviderRequestHandle] = {}  # kept requests nobody waits for, seen to their end
        self._refused: dict[str, float] = {}                # questions the service had no room for a moment ago
        self._handles: dict[str, ProviderRequestHandle] = {}
        self._updating_transports: set[AITransport] = set()
        self._sequence = 0
        self._telemetry: list[dict[str, Any]] = []

    def scheduling_capacity(self) -> dict[str, Any]:
        """Expose local admission limits; account/server concurrency is unknown."""
        snapshot = self._governor.snapshot()
        # 2026-10-28 (user's 1-hour stream): the local background limit (2,
        # meant for proxies/waveforms/previews) also capped these network
        # requests; 41 proofreading and 50 grouping batches ran two at a time
        # although 4 were configured. Playback and dragging still allow one.
        limit = self._workers_requested
        from ..system.task_resources import live_budget
        limit=min(limit,live_budget().ai_requests)
        if snapshot.playback or snapshot.dragging:
            limit = min(limit, 1)
        # 2026-11-25: a limit the server reported in a 429 caps new schedulers too.
        reported = [row.get('server_limit') for row in self._queue.snapshot().get('local_limits', ())
                    if row.get('server_limit')]
        account_limit = min(reported) if reported else None
        if account_limit:
            limit = min(limit, account_limit)
        return {"effective_workers": max(1, limit), "broker_workers": self._workers_requested,
                "background_limit": snapshot.background_limit,
                "interactive_limit": bool(snapshot.playback or snapshot.dragging),
                "account_limit": account_limit,
                "source": "server_reported_limit" if account_limit else "local_broker_and_resource_governor"}

    def _assert_not_updating(self, runtime):
        """Call while holding _lock, together with registering the operation."""
        if runtime.transport in self._updating_transports:
            raise AIProviderError('这份 CLI 正在更新，请更新完成后重试。', category='provider_busy')

    def _claim_probe(self, runtime, cancel_check=None):
        while True:
            with self._lock:
                self._assert_not_updating(runtime)
                if runtime.probe_lock.acquire(blocking=False):
                    return
            if cancel_check and cancel_check():
                raise AIProviderError('AI 检测已取消。', category='cancelled')
            time.sleep(.05)

    @staticmethod
    def _config_key(
        settings: Mapping[str, Any],
        stage: str,
        sender: Callable[..., str] | None,
    ) -> str:
        from .llm_config import endpoint_from_settings, active_service_values
        # Home and Studio differ in unrelated UI options, not provider identity.
        transport = transport_for_stage(settings, stage)
        endpoint = endpoint_from_settings(dict(settings), stage)
        model_settings = settings.get("models", {})
        if transport is not AITransport.OPENAI_COMPATIBLE:
            # API-only checkbox state and catalogue contents cannot split the
            # same official CLI session. Use the actual invocation identity.
            selected = active_service_values(dict(settings), stage=stage)
            material = [transport.value, endpoint.get("model") or '',
                        selected.get('json_mode', True), selected.get('structured_output', True)]
        else:
            material = [transport.value, endpoint,
                {name:model_settings.get(f"{stage}_{name}") for name in ("capabilities","max_context")}]
        encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return f"{digest}:{id(sender) if sender is not None else 0}"

    @staticmethod
    def _manifest(settings: Mapping[str, Any], stage: str, transport: AITransport) -> ProviderCapabilityManifest:
        models = settings.get("models", {}) if isinstance(settings, Mapping) else {}
        explicit = models.get(f"{stage}_capabilities")
        values: set[str] = set()
        if isinstance(explicit, Mapping):
            values = {str(key) for key, enabled in explicit.items() if enabled}
        elif isinstance(explicit, (list, tuple, set)):
            values = {str(item) for item in explicit}
        defaults = {"text", "structured_output"}
        values = values or defaults
        max_context = models.get(f"{stage}_max_context")
        from .llm_config import endpoint_from_settings
        model = str(endpoint_from_settings(dict(settings),stage).get('model') or '')
        protocol = str(endpoint_from_settings(dict(settings), stage).get('protocol') or '').casefold()
        if transport is not AITransport.OPENAI_COMPATIBLE:
            structured_mode = "TEXT_JSON"
        elif protocol == "responses":
            structured_mode = "STRICT_JSON_SCHEMA"
        else:
            structured_mode = "JSON_MODE"
        return ProviderCapabilityManifest(
            text="text" in values,
            vision="vision" in values,
            structured_output="structured_output" in values,
            structured_output_mode=structured_mode,
            # Current HTTP and CLI adapters return completed payloads only.
            streaming=False,
            reasoning="reasoning" in values,
            tool_calling="tool_calling" in values,
            max_context=int(max_context) if max_context not in {None, ""} else None,
            models=(model,) if model else (),
        )

    def _runtime_for(
        self,
        settings: Mapping[str, Any],
        stage: str,
        sender: Callable[..., str] | None,
    ) -> _ProviderRuntime:
        key = self._config_key(settings, stage, sender)
        with self._lock:
            existing = self._runtimes.get(key)
            if existing is not None:
                identity = getattr(existing.adapter, 'executable_identity', lambda: None)()
                if identity != existing.executable_identity:
                    existing.executable_identity = identity
                    existing.health = ProviderHealth(ProviderHealthState.UNKNOWN, 'CLI 已变化，请重新检测。', 0)
                    existing.failure_count = 0
                    existing.circuit_open_until = 0
                return existing
        transport = transport_for_stage(settings, stage)
        error = ""
        adapter: AIProvider | None = None
        try:
            adapter = adapter_for_stage(settings, stage, sender=sender)
        except Exception as exc:
            error = str(exc)
        runtime = _ProviderRuntime(
            key=key,
            stage=str(stage),
            transport=transport,
            adapter=adapter,
            manifest=self._manifest(settings, stage, transport),
            configuration_error=error,
            executable_identity=getattr(adapter, 'executable_identity', lambda: None)(),
        )
        if error and any(token in error.casefold() for token in ("api key", "密钥", "credential")):
            runtime.health = ProviderHealth(
                ProviderHealthState.AUTH_REQUIRED,
                error,
                time.monotonic(),
            )
        with self._lock:
            return self._runtimes.setdefault(key, runtime)

    @classmethod
    def _settle_circuit(cls, runtime: _ProviderRuntime) -> None:
        """The pause is over: the next request may try again.

        2026-12-20: DEGRADED used to outlive the pause, so after three failures every later
        request was refused without being sent until the app was restarted. ``failure_count``
        stays: one more failure starts the next pause at once, one success clears it.
        """
        if (runtime.health.state is ProviderHealthState.UNAVAILABLE and runtime.transport is AITransport.OPENAI_COMPATIBLE
                and not runtime.configuration_error
                and time.monotonic() - runtime.health.checked_monotonic >= LINE_AGAIN_SECONDS):
            # 2026-12-26: one check that nobody answered (offline, 503, 429) was kept for the rest of the
            # session too, so the first use of AI at a bad moment switched it off until the app was restarted.
            if hasattr(runtime.adapter, '_validation_cache'):
                runtime.adapter._validation_cache = None
            runtime.health = ProviderHealth(ProviderHealthState.UNKNOWN, '上次没有连上，等待下一次请求。', 0.0,
                                            runtime.health.models)
            return
        if runtime.health.state is not ProviderHealthState.DEGRADED:
            return
        if time.monotonic() >= runtime.circuit_open_until:
            runtime.health = ProviderHealth(ProviderHealthState.UNKNOWN, '暂停已结束，等待下一次请求。', 0.0,
                                            runtime.health.models)
        else:       # whoever asks now is told how long it still takes, not how long it was when the pause began
            runtime.health = ProviderHealth(ProviderHealthState.DEGRADED, cls._paused_message(runtime),
                                            runtime.health.checked_monotonic, runtime.health.models)

    @staticmethod
    def _paused_message(runtime: _ProviderRuntime) -> str:
        seconds = max(1, math.ceil(runtime.circuit_open_until - time.monotonic()))
        message = f'AI 服务连续失败，先暂停发送，{seconds} 秒后可以再试。'
        return message + '最后一次的原因：' + runtime.circuit_reason if runtime.circuit_reason else message

    @staticmethod
    def _health_from_status(status: ProviderStatus) -> ProviderHealthState:
        if getattr(status, 'category', '') == 'upgrade_required':
            return ProviderHealthState.UPGRADE_REQUIRED
        message = str(status.message or "").casefold()
        if "timed out" in message or "超时" in message:
            return ProviderHealthState.UNKNOWN
        if status.available and status.authenticated:
            if getattr(status, 'auth_evidence', '') == 'model_catalog' and getattr(status, 'request_succeeded', None) is not True:
                return ProviderHealthState.UNKNOWN
            return ProviderHealthState.READY
        if status.available:
            return ProviderHealthState.AUTH_REQUIRED
        return ProviderHealthState.UNAVAILABLE

    def invalidate_cli(self, transport, *, preserve_adapter=None):
        """Version/login/request caches expire together after explicit updates."""
        with self._lock:
            for runtime in self._runtimes.values():
                if runtime.transport is transport:
                    invalidate = getattr(runtime.adapter, 'invalidate_status_cache', None)
                    if callable(invalidate):
                        invalidate()
                    refresh = getattr(runtime.adapter, 'refresh_executable', None)
                    if callable(refresh):
                        refresh()
                    if runtime.adapter is not preserve_adapter:
                        for attribute, empty in (('cli_version', ''), ('auth_evidence', ''), ('request_succeeded', None),
                                                 ('failure_category', ''), ('last_cli_failure', {}), ('last_tested_at', '')):
                            if hasattr(runtime.adapter, attribute):
                                setattr(runtime.adapter, attribute, copy.deepcopy(empty))
                    runtime.executable_identity = getattr(runtime.adapter, 'executable_identity', lambda: None)()
                    runtime.health = ProviderHealth(ProviderHealthState.UNKNOWN, 'CLI 状态已失效，请重新检测。', 0)
                    runtime.failure_count = 0
                    runtime.circuit_open_until = 0

    def client_for_stage(
        self,
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
    ) -> AIClient:
        return AIClient(self, settings, stage, sender=sender)

    def capabilities(
        self,
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
    ) -> ProviderCapabilityManifest:
        runtime = self._runtime_for(settings, stage, sender)
        getter = getattr(runtime.adapter,"runtime_capabilities",None)
        if callable(getter):
            runtime.manifest = ProviderCapabilityManifest(**{**runtime.manifest.__dict__,**getter()})
        json_getter = getattr(runtime.adapter, 'json_capabilities', None)
        if callable(json_getter):
            evidence = json_getter()
            runtime.manifest = ProviderCapabilityManifest(**{**runtime.manifest.__dict__,
                'outer_json': evidence.get('outer_json'), 'native_schema': evidence.get('native_schema'),
                'capability_state': evidence.get('state', 'unverified'),
                'structured_output_mode': ('STRICT_JSON_SCHEMA' if evidence.get('native_schema') else
                    'TEXT_JSON' if evidence.get('native_schema') is False else 'UNVERIFIED')})
        return runtime.manifest

    def json_capabilities(self, settings, stage, *, sender=None, probe=False, cancel_check=None):
        runtime = self._runtime_for(settings, stage, sender)
        getter = getattr(runtime.adapter, 'json_capabilities', None)
        return getter(probe=probe, cancel_check=cancel_check) if callable(getter) else {}

    def invocation_trace(
        self,
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
    ) -> dict[str, Any]:
        runtime = self._runtime_for(settings, stage, sender)
        payload = getattr(runtime.adapter, "last_invocation_trace", {})
        result = dict(payload) if isinstance(payload, Mapping) else {}
        result['timings'] = dict(getattr(runtime.adapter,'last_timings',{}) or {})
        history = getattr(runtime.adapter, "process_trace_history", ())
        if isinstance(history, (list, tuple)):
            result["process_history"] = [dict(item) for item in history if isinstance(item, Mapping)]
        from .provider_diagnostics import diagnostic_phases, redact_diagnostics
        result["phases"] = diagnostic_phases(result)
        return redact_diagnostics(result)

    def health(
        self,
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
        refresh: bool = False,
        timeout: float = 1.5,
        cancel_check: Callable[[], bool] | None = None,
        on_progress=None,
    ) -> ProviderHealth:
        runtime = self._runtime_for(settings, stage, sender)
        now_mono = time.monotonic()
        if runtime.configuration_error:
            runtime.health = ProviderHealth(
                ProviderHealthState.UNAVAILABLE, runtime.configuration_error, now_mono,
            )
            return runtime.health
        self._settle_circuit(runtime)
        if runtime.circuit_open_until > now_mono:
            return ProviderHealth(
                ProviderHealthState.DEGRADED,
                self._paused_message(runtime),
                runtime.health.checked_monotonic,
                runtime.health.models,
            )
        if not refresh and (runtime.health.state is not ProviderHealthState.UNKNOWN
                            or runtime.health.auth_evidence == 'model_catalog') and now_mono-runtime.health.checked_monotonic<480:
            return runtime.health
        if cancel_check is not None and cancel_check():
            raise AIProviderError("AI 检测已取消。", category="cancelled")
        assert runtime.adapter is not None
        started = time.monotonic()
        self._claim_probe(runtime, cancel_check)
        try:
            if refresh:
                resolver = getattr(runtime.adapter, 'refresh_executable', None)
                if callable(resolver):
                    resolver()
                    runtime.executable_identity = getattr(runtime.adapter, 'executable_identity', lambda: None)()
                invalidate = getattr(runtime.adapter, 'invalidate_status_cache', None)
                if callable(invalidate):
                    invalidate()
            try:
                # Another UI may have completed the same probe while we waited.
                reuse = runtime.health.checked_monotonic > started
                if reuse:
                    return runtime.health
                runtime.adapter._probe_progress = on_progress
                status = runtime.adapter.validate(timeout=max(.1,float(timeout)),
                    cancel_check=cancel_check,use_cache=not refresh)
            finally:
                runtime.adapter._probe_progress = None
            state = self._health_from_status(status)
            if state is ProviderHealthState.UNKNOWN and getattr(status, 'auth_evidence', '') != 'model_catalog':
                invalidate = getattr(runtime.adapter, "invalidate_status_cache", None)
                if callable(invalidate):
                    invalidate()
            runtime.health = ProviderHealth(state, status.message, time.monotonic(), tuple(status.models),
                category=getattr(status, 'category', ''), authenticated=status.authenticated,
                request_succeeded=getattr(status, 'request_succeeded', None), auth_evidence=getattr(status, 'auth_evidence', ''),
                diagnostics=getattr(status, 'diagnostics', {}))
            if status.models:
                self._remember_models(settings, stage, status.models)
            self._record(runtime, "health", {
                "status": state.value,
                "total_ms": round((time.monotonic() - started) * 1000.0, 3),
            })
            return runtime.health
        except Exception as exc:
            if getattr(exc,'category','') in ('cancelled', 'provider_busy'):
                raise
            runtime.health = ProviderHealth(
                ProviderHealthState.UNAVAILABLE, str(exc), time.monotonic(),
            )
            return runtime.health
        finally:
            runtime.probe_lock.release()

    def login(
        self,
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
        timeout: float = 300.0,
        on_progress: Callable[[str], None] | None = None,
        cancel_check=None,
        user_initiated: bool = False,
    ) -> ProviderStatus:
        if not user_initiated:
            raise AIProviderError('请明确点击“登录”后启动官方认证；播放、预览与后台探测不会启动登录。',category='explicit_login_required')
        runtime = self._runtime_for(settings, stage, sender)
        login = getattr(runtime.adapter, "login", None)
        if not callable(login):
            return ProviderStatus(False, False, "当前服务不支持 OAuth CLI 登录")
        with self._lock:
            self._assert_not_updating(runtime)
            if not runtime.login_lock.acquire(blocking=False):
                raise AIProviderError("官方登录窗口正在等待认证，请回到已打开的登录流程。", category="login_in_progress")
        previous = runtime.health
        try:
            kwargs = {"timeout": timeout, "on_progress": on_progress}
            if runtime.transport in (AITransport.CODEX_CLI, AITransport.ANTIGRAVITY_CLI):
                kwargs["cancel_check"] = cancel_check
            try:
                from ..system.processes import process_action_scope
                with process_action_scope('user-click-provider-login'):
                    status = login(**kwargs)
            except Exception as exc:
                # Cancelling a new OAuth attempt cannot revoke an existing
                # session. Recheck Codex via its cheap official status command.
                detail = redact_diagnostics(str(exc))
                if runtime.transport is AITransport.CODEX_CLI:
                    try:
                        current = runtime.adapter.validate(timeout=5, use_cache=False)
                    except Exception:
                        current = None
                    if current is not None and current.authenticated:
                        status = ProviderStatus(True, True, detail + "；当前账号仍已登录。", current.models)
                    else:
                        raise
                elif previous and previous.state is ProviderHealthState.READY:
                    status = ProviderStatus(True, True, detail + "；保留已验证会话。", previous.models)
                else:
                    raise
        finally:
            runtime.login_lock.release()
        runtime.health = ProviderHealth(
            self._health_from_status(status),
            status.message,
            time.monotonic(),
            tuple(status.models),
            category=getattr(status, 'category', ''), authenticated=status.authenticated,
            request_succeeded=getattr(status, 'request_succeeded', None), auth_evidence=getattr(status, 'auth_evidence', ''),
            diagnostics=getattr(status, 'diagnostics', {}),
        )
        return status

    @staticmethod
    def _remember_models(settings, stage, models) -> None:
        """Keep a model list only under the address that gave it."""
        from .llm_config import active_service_values, cache_service_models, endpoint_from_settings, normalize_base_url
        settings = dict(settings)
        values = active_service_values(settings, stage='polish')
        asked = endpoint_from_settings(settings, stage).get('base_url')
        if stage == 'polish' or normalize_base_url(asked or '') == normalize_base_url(values.get('base_url') or ''):
            cache_service_models(values.get('service'), models, settings=settings)

    def discover_models(
        self,
        settings: Mapping[str, Any],
        stage: str,
        *,
        sender: Callable[..., str] | None = None,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        refresh: bool = False,
    ) -> tuple[str, ...]:
        runtime = self._runtime_for(settings, stage, sender)
        if runtime.adapter is None:
            raise AIProviderError(
                runtime.configuration_error or "Provider 配置无效。",
                category="model_discovery",
            )
        started = time.monotonic()
        self._claim_probe(runtime, cancel_check)
        try:
            models = runtime.adapter.discover_models(
                timeout=timeout,
                cancel_check=cancel_check,
                refresh=refresh,
            )
            runtime.manifest = ProviderCapabilityManifest(
                **{
                    **runtime.manifest.__dict__,
                    "models": tuple(models),
                }
            )
            runtime.health = ProviderHealth(
                runtime.health.state,
                runtime.health.message,
                time.monotonic(),
                tuple(models),
                category=runtime.health.category, authenticated=runtime.health.authenticated,
                request_succeeded=runtime.health.request_succeeded, auth_evidence=runtime.health.auth_evidence,
                diagnostics=runtime.health.diagnostics,
            )
            self._remember_models(settings, stage, models)
            self._record(runtime, "model_discovery", {
                "status": "OK",
                "model_count": len(models),
                "total_ms": round((time.monotonic() - started) * 1000.0, 3),
                "refresh": bool(refresh),
            })
            return tuple(models)
        finally:
            runtime.probe_lock.release()

    def _ensure_workers(self) -> None:
        with self._lock:
            while len(self._threads) < self._workers_requested:
                thread = threading.Thread(
                    target=self._worker,
                    daemon=True,
                    name=f"provider-service-{len(self._threads) + 1}",
                )
                self._threads.append(thread)
                thread.start()

    def submit(
        self,
        settings: Mapping[str, Any],
        stage: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        schema: Mapping[str, Any] | None = None,
        sender: Callable[..., str] | None = None,
        timeout: float = 120.0,
        cancel_check: Callable[[], bool] | None = None,
        priority: int = 0,
        **kwargs: Any,
    ) -> ProviderRequestHandle:
        # A project saved before replies were cleaned may hold half an emoji: it cannot be measured or sent.
        messages = whole(list(messages))
        # Validate operation budgets before queueing, including any implicit
        # HTTP readiness probe performed by _execute. Adapters repeat the
        # deterministic check at their own direct-call boundary.
        if kwargs.get('operation_kind') is not None:
            from .llm_config import endpoint_from_settings
            from .model_discovery import model_limits
            endpoint=endpoint_from_settings(dict(settings),stage)
            kwargs['_model_limits']=model_limits(endpoint.get('provider',''),endpoint.get('base_url',''),
                endpoint.get('api_key',''),endpoint.get('model',''))
            from .provider_input_budget import prepare_input,InputBudgetError,project_transport_messages
            messages = project_transport_messages(messages, schema or kwargs.get('json_schema'), transport_for_stage(settings,stage))
            try:
                prepare_input(messages,schema=schema or kwargs.get('json_schema'),max_tokens=kwargs.get('max_tokens',3500),
                    operation=kwargs['operation_kind'],scope=kwargs.get('input_scope'),
                    crops=kwargs.get('image_crops'),comparison=bool(kwargs.get('image_comparison')),
                    model_limits=kwargs.get('_model_limits'),user_limits=kwargs.get('_user_limits'))
            except InputBudgetError as exc:
                error=AIProviderError(str(exc),category='request_too_large');error.report=exc.report
                raise error from exc
        runtime = self._runtime_for(settings, stage, sender)
        request_id = uuid.uuid4().hex
        policy = kwargs.get("_timeout_policy")
        handle = ProviderRequestHandle(
            request_id=request_id,
            provider_id=str(getattr(runtime.adapter, "provider_id", "unavailable")),
            deadline_monotonic=time.monotonic() + (policy.queue if policy is not None else max(0.1, float(timeout))),
            request_timeout_seconds=policy.total if policy is not None else None,
            timeout_category="queue_timeout" if policy is not None else "timeout",
        )
        from ..diagnostics.event_bridge import runtime_context_fields
        handle._diagnostic_context = runtime_context_fields()
        for absolute_deadline in (getattr(policy, 'deadline_monotonic', None), kwargs.get('_total_deadline')):
            if absolute_deadline is not None:
                handle.absolute_deadline = (absolute_deadline if handle.absolute_deadline is None
                                            else min(handle.absolute_deadline, absolute_deadline))
                handle.deadline_monotonic = min(handle.deadline_monotonic, absolute_deadline)
        callbacks = {
            name: callback
            for name in ("on_start", "on_delta", "on_usage", "on_complete", "on_error")
            if callable(callback := kwargs.pop(name, None))
        }
        with self._lock:
            self._assert_not_updating(runtime)
            self._sequence += 1
            sequence = self._sequence
            self._handles[request_id] = handle
        lane=str(kwargs.pop('_scheduler_stage',stage))
        try:
            self._queue.put(_QueuedProviderRequest(
                -int(priority), sequence, handle, runtime, tuple(copy.deepcopy(messages)),
                copy.deepcopy(dict(schema)) if isinstance(schema, Mapping) else None,
                dict(kwargs), cancel_check, callbacks,lane=lane,call_context=contextvars.copy_context(),
                keep=ai_journal.asked(),
            ))
        except queue.Full:
            handle._error=AIProviderError('AI 本地队列已满，请稍后重试。',category='provider_busy')
            handle._event.set()
            with self._lock:self._handles.pop(handle.request_id,None)
            return handle
        self._ensure_workers()
        return handle

    def _worker(self) -> None:
        while True:
            request = self._queue.get()
            handle = request.handle
            from ..diagnostics.event_log import context, emit, exception_info
            diagnostic_context = context(**getattr(handle,"_diagnostic_context",{}))
            diagnostic_context.__enter__()
            def external_cancelled():
                if request.external_cancel is None:return False
                return bool(request.call_context.run(request.external_cancel)
                    if request.call_context is not None else request.external_cancel())
            try:
                if handle.cancelled or external_cancelled():
                    raise AIProviderError("AI 请求已取消。", category="cancelled")
                with self._governor.lease(
                    ResourceKind.AI,
                    foreground=False,
                    cancelled=lambda: (
                        handle.cancelled
                        or external_cancelled()
                        or time.monotonic() >= handle.deadline_monotonic
                    ),
                ) as allowed:
                    if not allowed:
                        category = "cancelled" if handle.cancelled or external_cancelled() else handle.timeout_category
                        raise AIProviderError("AI 请求已取消。" if handle.cancelled else "AI 请求超时。", category=category)
                    handle._value = (request.call_context.run(self._execute,request)
                        if request.call_context is not None else self._execute(request))
            except BaseException as exc:
                handle._error = exc
                emit("provider.failure",level="ERROR",result="failed",request_id=handle.request_id,
                     provider=handle.provider_id,exception=exception_info(exc),error_code=getattr(exc,"category",type(exc).__name__))
            finally:
                diagnostics = request.kwargs.get('request_diagnostics')
                if diagnostics is not None:
                    diagnostics.update(provider_submitted_monotonic=handle.submitted_monotonic,
                                       provider_finished_monotonic=time.monotonic())
                handle._event.set()
                with self._lock:
                    self._handles.pop(handle.request_id, None)
                self._queue.task_done(error=handle._error)
                diagnostic_context.__exit__(None,None,None)
                # Idle worker stacks must not retain a completed shard's
                # context, immutable project snapshot or request callbacks.
                request.call_context=None
                request.external_cancel=None
                request.callbacks.clear()
                request.messages=()
                request.kwargs.clear()

    def cancel_all(self) -> int:
        """Broadcast cancellation without waiting for adapters or child processes."""
        with self._lock:
            handles = tuple(self._handles.values())
        for handle in handles:
            handle.cancel()
        return len(handles)

    def wait_for_idle(self, timeout: float = 2.0) -> bool:
        """Wait a bounded interval for all submitted requests to leave the broker."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            with self._lock:
                handles = tuple(self._handles.values())
            if not handles:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                return False
            handles[0]._event.wait(min(0.05, remaining))

    def shutdown(self, *, timeout: float = 2.0) -> bool:
        """Cancel active work and wait a bounded interval for adapter teardown."""

        self._closed += 1                                   # requests seen to their end stop now
        self.cancel_all()
        end = time.monotonic() + max(0., float(timeout))
        idle = self.wait_for_idle(timeout=timeout)
        while idle and self._alone and time.monotonic() < end:
            time.sleep(.02)
        return idle and not self._alone

    def _execute(self, request: _QueuedProviderRequest) -> Any:
        """One request, or the answer an earlier run paid for. A kept request that was sent is seen to its end also when
        nobody waits any more: it is billed either way."""
        runtime, handle = request.runtime, request.handle

        def stopped():
            return handle.cancelled or _says_stop(request.external_cancel)
        ticket = ai_journal.take(request.keep, request.messages, request.schema, request.kwargs, runtime.adapter, runtime.transport,
                                 seconds=self._time_left(request), stopped=stopped, waited=handle.waited)
        if ticket is not None and ticket.reused:
            expired = time.monotonic() >= handle.deadline_monotonic
            if stopped() or expired:
                ai_journal.settle(lambda: ticket.give_back(request.keep.run))
                if expired:
                    raise AIProviderError("AI 请求超时。", category=handle.timeout_category)
                raise AIProviderError('AI 请求已取消。', category='cancelled')
            return ticket.answer
        if ticket is None:
            return self._send(request, None)
        return self._send_kept(request, ticket, stopped)

    def _send_kept(self, request: _QueuedProviderRequest, ticket, stopped) -> Any:
        """In a thread of its own, so that a stop gives this worker back to the others at once while the request goes on."""
        # The worker forgets the request when it leaves; this one is needed to the end.
        own = replace(request, kwargs=dict(request.kwargs), callbacks=dict(request.callbacks))
        done, came = threading.Event(), {}
        account = getattr(self._queue.local, 'account', None)

        def run():
            try:
                came['value'] = self._send(own, ticket)
            except BaseException as error:  # noqa: BLE001 - told to the worker, or to nobody
                ai_journal.settle(lambda: ticket.failed(ai_journal._said(error)))
                came['error'] = error
            finally:
                done.set()
                with self._lock:
                    self._alone.pop(request.handle.request_id, None)
                self._queue.goes_on(account, came.pop('alone', 0) and -1)
        threading.Thread(target=contextvars.copy_context().run, args=(run,), name='ai-request-kept', daemon=True).start()
        while not done.wait(.05):
            if ticket.sent and stopped():
                with self._lock:
                    room = len(self._alone) < ALONE_AT_ONCE and not done.is_set()
                    if room:
                        self._alone[request.handle.request_id] = request.handle
                        came['alone'] = 1
                        # Register before run() can remove the handle and release this account.
                        self._queue.goes_on(account, 1)
                if room:
                    raise AIProviderError('AI 请求已取消，答案来了会留下。', category='cancelled')
        if 'error' in came:
            raise came['error']
        return came['value']

    def _asked_again_after_refusal(self, request, adapter, category: str) -> bool:
        """The feature repeats this question itself: a second try here would double every one of its tries."""
        if category not in {'rate_limit', 'rate_limited'}:
            return False
        asked = ai_journal.question(request.messages, request.schema, request.kwargs, adapter, request.runtime.transport)
        now = time.monotonic()
        with self._lock:
            self._refused = {key: at for key, at in self._refused.items() if now - at < 120.}
            again = asked is not None and asked[0] in self._refused
            if asked is not None:
                self._refused[asked[0]] = now
        return again

    @staticmethod
    def _wait_before_repeat(error, handle, stopped) -> bool:
        """The time the service asks for, or a growing one; False when the request has no such time left."""
        from .provider_input_budget import retry_delay
        end = time.monotonic() + (retry_delay(error, 1) or 0.)
        if end + 1. >= handle.deadline_monotonic:
            return False
        while time.monotonic() < end:
            if stopped():
                raise AIProviderError('AI 请求已取消。', category='cancelled') from error
            time.sleep(.05)
        return True

    @staticmethod
    def _time_left(request: _QueuedProviderRequest) -> float:
        policy = request.kwargs.get('_timeout_policy')
        return policy.total if policy is not None else max(0., request.handle.deadline_monotonic-time.monotonic())

    def _send(self, request: _QueuedProviderRequest, ticket) -> Any:
        runtime, handle = request.runtime, request.handle
        from ..recognition.run_context import get_runtime_context
        current=get_runtime_context();quota_owner=current.root_context or current
        quota_key=None
        if quota_owner.cancellation_token is not None:
            quota_key=getattr(self._queue.local,'account',None) or self._queue._identity(request)[0]
            with quota_owner.media_identity_lock:
                if quota_key in quota_owner.provider_quota_rejections:
                    raise AIProviderError('本识别任务的AI账号额度不足，已停止新请求；已完成结果保留。',category='quota_exhausted')
        failure_scope = request.kwargs.get('_task_failure_scope')
        if failure_scope is not None:
            failure_scope[0].raise_if_rejected(*failure_scope[1:])
        started = time.monotonic()
        self._settle_circuit(runtime)
        health = runtime.health
        policy = request.kwargs.get("_timeout_policy")
        design_operation = request.kwargs.get('operation_kind') is not None
        if policy is not None:
            # ASR snapshots were resolved before the task. Do not issue an
            # uncounted readiness request or inherit another batch's circuit.
            if runtime.configuration_error or runtime.adapter is None:
                raise AIProviderError("ASR Provider配置无效。", category="configuration_error")
            if runtime.transport is AITransport.OPENAI_COMPATIBLE:
                from .llm_config import validate_endpoint
                validate_endpoint(runtime.adapter.endpoint, "ASR Provider")
            health = ProviderHealth(ProviderHealthState.READY, "ASR配置已验证", time.monotonic())
        elif design_operation and health.state is ProviderHealthState.UNKNOWN and runtime.transport is AITransport.OPENAI_COMPATIBLE:
            # A design button owns one budgeted request. A hidden 1.5s text
            # probe can reject an otherwise working slow endpoint and is not
            # the requested generation. Validate configuration here; report
            # actual authentication/availability from that one real request.
            if runtime.configuration_error or runtime.adapter is None:
                raise AIProviderError('AI Provider配置无效。', category='configuration_error')
            from .llm_config import validate_endpoint
            validate_endpoint(runtime.adapter.endpoint, 'AI 设计')
        elif health.state is ProviderHealthState.UNKNOWN and runtime.transport is AITransport.OPENAI_COMPATIBLE:
            # The runtime already owns the configured adapter; keep the initial
            # auth probe bounded so a missing login never becomes a 150s call.
            assert runtime.adapter is not None or runtime.configuration_error
            if runtime.configuration_error:
                health = ProviderHealth(ProviderHealthState.UNAVAILABLE, runtime.configuration_error, time.monotonic())
                runtime.health = health
            else:
                import inspect
                # Check the signature before calling a legacy probe. A TypeError inside
                # a live probe cannot tell us that it is safe to issue a second POST.
                stopped = lambda: handle.cancelled or _says_stop(request.external_cancel)
                options = dict(timeout=min(1.5, handle.deadline_monotonic - time.monotonic()),
                               cancel_check=stopped, use_cache=True)
                if stopped():
                    raise AIProviderError("AI 请求已取消。", category="cancelled")
                if options['timeout'] <= 0:
                    raise AIProviderError("AI 请求超时。", category=handle.timeout_category)
                try:
                    inspect.signature(runtime.adapter.validate).bind(**options)
                except TypeError:
                    options = dict(timeout=options['timeout'])
                status = runtime.adapter.validate(**options)
                state = self._health_from_status(status)
                if state is ProviderHealthState.UNKNOWN:
                    invalidate = getattr(runtime.adapter, "invalidate_status_cache", None)
                    if callable(invalidate):
                        invalidate()
                health = ProviderHealth(state, status.message, time.monotonic(), tuple(status.models))
                runtime.health = health
        if health.state is ProviderHealthState.AUTH_REQUIRED:
            raise AIProviderError("需要登录当前 AI Provider。", category="authentication_required")
        if health.state is ProviderHealthState.UPGRADE_REQUIRED:
            raise AIProviderError(health.message, category='upgrade_required')
        if health.state in {
            ProviderHealthState.UNAVAILABLE,
            ProviderHealthState.DEGRADED,
        }:
            raise AIProviderError(health.message or "AI Provider 不可用。", category=health.state.value.casefold())
        if time.monotonic() >= handle.deadline_monotonic:
            raise AIProviderError("AI 请求等待超时。", category=handle.timeout_category)
        policy = request.kwargs.get("_timeout_policy")
        if policy is not None:
            handle.deadline_monotonic = time.monotonic() + policy.total
            if handle.absolute_deadline is not None:
                handle.deadline_monotonic = min(handle.deadline_monotonic, handle.absolute_deadline)
            handle.timeout_category = "total_timeout"
            diagnostics = request.kwargs.get("request_diagnostics")
            if diagnostics is not None:
                diagnostics["provider_queue_wait_ms"] = round((time.monotonic()-handle.submitted_monotonic)*1000, 3)
                diagnostics["queue_wait_ms"] = diagnostics["provider_queue_wait_ms"]
                diagnostics["transport_started_monotonic"] = time.monotonic()
                diagnostics['provider_submitted_monotonic'] = handle.submitted_monotonic
        callback = request.callbacks.get("on_start")
        if callback:
            callback(handle.request_id)
        assert runtime.adapter is not None
        fork = getattr(runtime.adapter, 'fork_request', None)
        adapter = fork() if callable(fork) else runtime.adapter
        retry_count, closed = 0, self._closed
        last_error: BaseException | None = None
        while retry_count <= 1:
            remaining = handle.deadline_monotonic - time.monotonic()
            if remaining <= 0:
                raise AIProviderError("AI 请求超时。", category="timeout")
            stopped = lambda: handle.cancelled or _says_stop(request.external_cancel)
            cancel_check = stopped if ticket is None else _KeptCancellation(stopped, lambda: self._closed != closed)
            kwargs = dict(request.kwargs)
            kwargs.pop("_timeout_policy", None)
            kwargs.pop('_task_failure_scope', None)
            review_ids = kwargs.pop('_review_ids', None)
            kwargs["timeout"] = (min(policy.connect, remaining), min(policy.read_idle, remaining)) if policy is not None and runtime.transport is AITransport.OPENAI_COMPATIBLE else remaining
            if policy is not None or runtime.transport is AITransport.OPENAI_COMPATIBLE:
                kwargs["_total_deadline"] = handle.deadline_monotonic
            if policy is not None:
                cleanup_deadline = getattr(policy, 'cleanup_deadline_monotonic', None)
                if cleanup_deadline is not None and kwargs.get('request_diagnostics') is not None:
                    kwargs['request_diagnostics']['cleanup_deadline_monotonic'] = cleanup_deadline
            kwargs["cancel_check"] = cancel_check
            kwargs["stage"] = kwargs.pop("_adapter_stage", "")
            diagnostics = kwargs.get('request_diagnostics')
            if diagnostics is not None:
                diagnostics['request_id'] = handle.request_id
            native_reply = kwargs.get('native_reply')
            if isinstance(native_reply, dict):
                kwargs['native_reply'] = {}
            stream_callback=kwargs.get('on_stream_event')
            if stream_callback:
                def deliver(*args):
                    if not stopped() and time.monotonic() < handle.deadline_monotonic:
                        stream_callback(*args)
                kwargs['on_stream_event'] = deliver
                deliver('request_identity', json.dumps({'provider_request_id':handle.request_id,
                    'attempt':retry_count+1,'transport':runtime.transport.value}))
            try:
                if failure_scope is not None:
                    failure_scope[0].raise_if_rejected(*failure_scope[1:])
                if stopped():
                    raise AIProviderError('AI 请求已取消。', category='cancelled')
                if ticket is not None:
                    ticket.leaves()
                if request.schema is not None:
                    value = adapter.structured_complete(
                        request.messages, request.schema, **kwargs,
                    )
                else:
                    value = adapter.complete(request.messages, **kwargs)
                # Every AI reply passes here: half an emoji would end up in the project and in every file made from it.
                value = whole_reply(value)
                if review_ids is not None:
                    from .response_json import check_review_ids
                    check_review_ids(value, review_ids)
                if ticket is not None:
                    ai_journal.settle(lambda: ticket.received(value, ai_journal.usage(diagnostics),
                        handed=not stopped() and time.monotonic() < handle.deadline_monotonic))
                if time.monotonic() >= handle.deadline_monotonic:
                    raise AIProviderError("AI 请求超时。", category=handle.timeout_category)
                if stopped():
                    raise AIProviderError('AI 请求已取消，丢弃迟到结果。' if ticket is None else 'AI 请求已取消，答案已留下。',
                                          category='cancelled')
                runtime.failure_count = 0
                runtime.circuit_open_until = 0.0
                runtime.circuit_reason = ""
                runtime.health = ProviderHealth(
                    ProviderHealthState.READY,
                    "Provider 请求成功",
                    time.monotonic(),
                    runtime.health.models,
                )
                total_ms = (time.monotonic() - started) * 1000.0
                queue_ms = max(0.0, (started - handle.submitted_monotonic) * 1000.0)
                self._record(runtime, "request", {
                    "request_id": handle.request_id,
                    "model": str(getattr(runtime.adapter, "model", "")),
                    "queue_ms": round(queue_ms, 3),
                    "first_response_ms": (float(adapter.last_timings["first_stdout_seconds"])*1000 if getattr(adapter,"last_timings",{}).get("first_stdout_seconds") is not None else None),
                    "total_ms": round(total_ms, 3),
                    "retry_count": retry_count,
                    "status": "OK",
                    "fallback": False,
                })
                if stopped():
                    raise AIProviderError("AI 请求已取消。", category="cancelled")
                if time.monotonic() >= handle.deadline_monotonic:
                    raise AIProviderError("AI 请求超时。", category=handle.timeout_category)
                if isinstance(native_reply, dict):
                    native_reply.update(kwargs['native_reply'])
                if callback := request.callbacks.get("on_complete"):
                    callback(value)
                return value
            except BaseException as exc:
                last_error = exc
                if ticket is not None and not ai_journal._unsure(ai_journal._said(exc)):
                    ticket.sent = False                     # it came back: nothing is on its way any more
                if failure_scope is not None:
                    failure_scope[0].reject_snapshot(*failure_scope[1:], exc)
                category = str(getattr(exc, "category", "provider_error"))
                if category == 'upgrade_required':
                    runtime.health = ProviderHealth(ProviderHealthState.UPGRADE_REQUIRED, str(exc), time.monotonic(),
                        category=category, request_succeeded=False,
                        diagnostics=getattr(adapter, 'cli_diagnostics', lambda: {})())
                    runtime.adapter.invalidate_status_cache()
                if category == "authentication_required":
                    runtime.health = ProviderHealth(
                        ProviderHealthState.AUTH_REQUIRED, str(exc), time.monotonic(),
                    )
                if category in {"rate_limit", "rate_limited"}:
                    runtime.health = ProviderHealth(
                        ProviderHealthState.RATE_LIMITED, str(exc), time.monotonic(),
                    )
                retryable = category in {
                    "connection", "server_error", "transient", "rate_limit", "rate_limited",
                }
                if (policy is not None or design_operation or not retryable or retry_count >= 1 or stopped()
                        or self._asked_again_after_refusal(request, adapter, category)
                        or not self._wait_before_repeat(exc, handle, stopped)):
                    break
                retry_count += 1
            finally:
                if diagnostics is not None:
                    diagnostics['transport_finished_monotonic'] = time.monotonic()
                handle.trace = copy.deepcopy(getattr(adapter, 'last_invocation_trace', {}))
                handle.trace['timings'] = copy.deepcopy(getattr(adapter, 'last_timings', {}))
                handle.trace['timings']['queue_seconds'] = max(0.0, started-handle.submitted_monotonic)
                handle.trace['timings']['execute_seconds'] = time.monotonic()-started
                handle.trace['provider_request_id'] = handle.trace.get('request_id')
                handle.trace['request_id'] = handle.request_id
                if adapter is not runtime.adapter:
                    # Last-completed UI diagnostics only. Never transfer process
                    # ownership or mutable dictionaries from a live request.
                    runtime.adapter.last_invocation_trace = copy.deepcopy(handle.trace)
                    runtime.adapter.last_timings = copy.deepcopy(handle.trace['timings'])
                    for attribute in ('cli_version', 'auth_evidence', 'request_succeeded', 'failure_category',
                                      'last_cli_failure', 'last_tested_at'):
                        if hasattr(adapter, attribute):
                            setattr(runtime.adapter, attribute, copy.deepcopy(getattr(adapter, attribute)))
        assert last_error is not None
        category = str(getattr(last_error, "category", "provider_error"))
        if quota_key is not None and category=='quota_exhausted':
            with quota_owner.media_identity_lock:
                first=quota_key not in quota_owner.provider_quota_rejections
                quota_owner.provider_quota_rejections[quota_key]='quota_exhausted'
            if first:
                from ..recognition.cache import record_run_event
                record_run_event('provider_account_quota_blocked',provider=handle.provider_id,
                    stage=runtime.stage,new_recognition_task_can_retry=True)
        if category not in {
            "cancelled", "authentication_required", "structured_output", "structured_output_schema",
            "structured_json_parse_error", "schema", "quality_validator",
            # A length-limited/empty structured answer is a batch quality
            # failure. Let the caller retry with its output reserve; do not
            # poison every later translation batch by opening the circuit.
            "structured_output_truncated", "structured_output_truncated_before_answer",
            "structured_empty_response",
            # The caller owns bounded Retry-After/backoff. A 429 is temporary
            # capacity feedback, not an unavailable provider; keep retries and
            # later independent batches able to reach the endpoint.
            "rate_limit", "rate_limited",
            # timeout 是延迟信号（CLI 账号会话常见长尾），不是供应商死亡。
            # 计入熔断会让并行批次的正常慢批连锁击穿（2026-09-03 断句 9/13
            # 回退取证）；调用方已有自己的重试与本地回退。
            "timeout",
            "provider_total_timeout", "provider_inactivity_timeout",
            "queue_timeout", "connect_timeout", "read_idle_timeout", "total_timeout",
            "first_response_timeout", "idle_timeout",
            "empty_response", "format_mismatch", "parse_failure", "text_mutation_rejected",
            "request_too_large", "payload_too_large", "transport_length", "permission_denied",
            # HTTP 400/404/422: the service answered, this one request is wrong (2026-12-20).
            "request_rejected", "reasoning_parameter_incompatible", "unsupported_parameters",
            "unsupported_search",
            "upgrade_required",
            "unknown_model", "model_unavailable", "configuration_error",
        }:
            runtime.failure_count += 1
            if runtime.failure_count >= self._circuit_failures:
                runtime.circuit_open_until = time.monotonic() + self._circuit_seconds
                runtime.circuit_reason = str(redact_diagnostics(str(last_error)))[:300]
                runtime.health = ProviderHealth(
                    ProviderHealthState.DEGRADED,
                    self._paused_message(runtime),
                    time.monotonic(),
                )
        total_ms = (time.monotonic() - started) * 1000.0
        queue_ms = max(0.0, (started - handle.submitted_monotonic) * 1000.0)
        self._record(runtime, "request", {
            "request_id": handle.request_id,
            "model": str(getattr(runtime.adapter, "model", "")),
            "queue_ms": round(queue_ms, 3),
            "first_response_ms": None,
            "total_ms": round(total_ms, 3),
            "cancel_ms": round(total_ms, 3) if category == "cancelled" else None,
            "retry_count": retry_count,
            "status": category,
            "fallback": False,
        })
        if callback := request.callbacks.get("on_error"):
            callback(last_error)
        raise last_error

    def _record(self, runtime: _ProviderRuntime, event: str, values: Mapping[str, Any]) -> None:
        payload = {
            "event": event,
            "timestamp": time.time(),
            "provider": str(getattr(runtime.adapter, "provider_id", "unavailable")),
            "adapter": runtime.transport.value,
            **dict(values),
        }
        from ..diagnostics.event_bridge import legacy_event
        legacy_event("provider."+event, payload, module="providers")
        # Prompts, credentials and response bodies are deliberately absent.
        with self._lock:
            self._telemetry.append(payload)
            if len(self._telemetry) > 1000:
                del self._telemetry[:-1000]

    def telemetry(self) -> tuple[Mapping[str, Any], ...]:
        with self._lock:
            return tuple(self._telemetry)


GLOBAL_PROVIDER_SERVICE = ProviderService()


__all__ = [
    "AIClient",
    "GLOBAL_PROVIDER_SERVICE",
    "ProviderCapabilityManifest",
    "ProviderHealth",
    "ProviderHealthState",
    "ProviderRequestHandle",
    "ProviderService",
]
