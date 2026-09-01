"""Transport-aware AI providers for HTTP APIs and subscription CLIs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .llm_adapter import post_chat_completion, post_responses
from .llm_config import (
    endpoint_from_settings,
    fetch_openai_compatible_models,
    get_cached_models,
    set_cached_models,
    validate_endpoint,
)
from .processes import popen_hidden_subprocess, run_hidden_subprocess, stop_process_tree


class AITransport(str, Enum):
    OPENAI_COMPATIBLE = "openai_compatible"
    ANTIGRAVITY_CLI = "antigravity_cli"
    GROK_CLI = "grok_cli"


class StructuredOutputMode(str, Enum):
    STRICT_JSON_SCHEMA = "STRICT_JSON_SCHEMA"
    JSON_MODE = "JSON_MODE"
    TEXT_JSON = "TEXT_JSON"


@dataclass(frozen=True)
class ProviderStatus:
    available: bool
    authenticated: bool
    message: str
    models: tuple[str, ...] = ()


class AIProviderError(RuntimeError):
    def __init__(self, message: str, *, category: str = "provider_error") -> None:
        super().__init__(message)
        self.category = category


def _cancelled(cancel_check: Callable[[], bool] | None) -> bool:
    return bool(cancel_check is not None and cancel_check())


def _messages_prompt(messages: Sequence[Mapping[str, Any]]) -> str:
    sections: list[str] = []
    for message in messages:
        role = str(message.get("role") or "user").upper()
        content = message.get("content", "")
        if isinstance(content, (dict, list)):
            content = json.dumps(content, ensure_ascii=False)
        sections.append(f"[{role}]\n{content}")
    return "\n\n".join(sections)


def _extract_cli_text(stdout: str) -> str:
    text = str(stdout or "").strip()
    if not text:
        return ""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(payload, str):
        return payload
    if isinstance(payload, dict):
        for key in ("result", "response", "output", "content", "text", "message"):
            value = payload.get(key)
            if isinstance(value, str):
                return value
            if isinstance(value, dict):
                for nested in ("content", "text", "result"):
                    if isinstance(value.get(nested), str):
                        return str(value[nested])
        # Structured output may itself be the requested object.
        return json.dumps(payload, ensure_ascii=False)
    return json.dumps(payload, ensure_ascii=False)


def _extract_json_object(text: str) -> dict[str, Any]:
    """Extract one JSON object from plain or fenced CLI model output."""
    source = str(text or "").lstrip("\ufeff").strip()
    if source.startswith("```"):
        lines = source.splitlines()
        if lines and lines[0].strip().casefold() in {"```", "```json"}:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        source = "\n".join(lines).strip()
    starts = [index for index, char in enumerate(source) if char == "{"]
    decoder = json.JSONDecoder()
    for index in starts:
        try:
            payload, _end = decoder.raw_decode(source[index:])
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict):
            return payload
    raise AIProviderError("AI 服务未返回合法 JSON 对象。", category="structured_json_parse_error")


class AIProvider:
    provider_id = "provider"
    transport = AITransport.OPENAI_COMPATIBLE

    def structured_output_mode(self) -> StructuredOutputMode:
        return StructuredOutputMode.TEXT_JSON

    def validate(self, *, timeout: float = 20.0) -> ProviderStatus:
        raise NotImplementedError

    def discover_models(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        refresh: bool = False,
    ) -> tuple[str, ...]:
        raise AIProviderError(
            "该 Provider 不支持自动模型列表，可手动输入模型 ID。",
            category="model_discovery_unsupported",
        )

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
        raise NotImplementedError

    def structured_complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        schema: Mapping[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        mode = self.structured_output_mode()
        if mode is StructuredOutputMode.STRICT_JSON_SCHEMA:
            content = self.complete(messages, json_schema=dict(schema), **kwargs)
        elif mode is StructuredOutputMode.JSON_MODE:
            content = self.complete(
                messages, response_format={"type": "json_object"}, **kwargs,
            )
        else:
            content = self.complete(messages, json_schema=None, **kwargs)
        return _extract_json_object(content)


class OpenAICompatibleProvider(AIProvider):
    transport = AITransport.OPENAI_COMPATIBLE

    def __init__(self, endpoint: Mapping[str, Any], *, sender: Callable[..., str] | None = None) -> None:
        self.endpoint = dict(endpoint)
        self.provider_id = str(self.endpoint.get("provider") or "custom")
        self.model = str(self.endpoint.get("model") or "")
        self._sender = sender or post_chat_completion
        self._validation_cache: tuple[float, ProviderStatus] | None = None

    def structured_output_mode(self) -> StructuredOutputMode:
        protocol = str(self.endpoint.get("protocol") or "openai_compatible_chat")
        if protocol == "responses":
            return StructuredOutputMode.STRICT_JSON_SCHEMA
        provider = str(self.endpoint.get("provider") or "custom").casefold()
        if provider in {"deepseek", "openai", "bailian", "gemini", "xai", "custom"}:
            return StructuredOutputMode.JSON_MODE
        return StructuredOutputMode.TEXT_JSON

    def validate(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        use_cache: bool = True,
    ) -> ProviderStatus:
        try:
            validate_endpoint(self.endpoint, "AI 服务")
        except Exception as exc:
            return ProviderStatus(False, False, str(exc))
        if not self.endpoint.get("api_key"):
            return ProviderStatus(True, False, "API 凭据未配置")
        cached = self._validation_cache
        if use_cache and cached is not None and time.monotonic() - cached[0] < 8 * 60:
            return cached[1]
        try:
            content = self.complete(
                [{"role": "user", "content": "Return exactly: 2ByteASR_OK"}],
                max_tokens=16,
                temperature=0.0,
                timeout=max(0.1, min(20.0, float(timeout))),
                cancel_check=cancel_check,
                stage="provider_readiness",
            )
        except Exception as exc:
            category = str(getattr(exc, "category", "transport_error"))
            auth_failure = category in {"auth_config", "auth_error", "authentication_required"}
            status = ProviderStatus(
                auth_failure,
                False,
                f"API Session 检测失败：{str(exc)[:240]}",
            )
        else:
            status = ProviderStatus(
                True,
                bool(str(content or "").strip()),
                "API Session READY · 真实请求已返回",
            )
        self._validation_cache = (time.monotonic(), status)
        return status

    def discover_models(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        refresh: bool = False,
    ) -> tuple[str, ...]:
        if _cancelled(cancel_check):
            raise AIProviderError("模型发现已取消。", category="cancelled")
        provider = str(self.endpoint.get("provider") or "custom")
        base_url = str(self.endpoint.get("base_url") or "")
        if not refresh:
            cached = get_cached_models(provider, base_url)
            if cached:
                return tuple(cached)
        try:
            models = fetch_openai_compatible_models(
                base_url,
                str(self.endpoint.get("api_key") or ""),
                timeout=max(0.1, float(timeout)),
            )
        except Exception as exc:
            raise AIProviderError(
                f"无法自动获取模型列表：{exc}。可继续手动输入模型 ID。",
                category="model_discovery",
            ) from exc
        if _cancelled(cancel_check):
            raise AIProviderError("模型发现已取消。", category="cancelled")
        set_cached_models(provider, base_url, list(models))
        return tuple(models)

    def complete(self, messages, *, max_tokens=3500, temperature=0.2, timeout=120.0,
                 cancel_check=None, stage="", json_schema=None, **kwargs) -> str:
        if _cancelled(cancel_check):
            raise AIProviderError("AI 请求已取消。", category="cancelled")
        protocol = str(self.endpoint.get("protocol") or "openai_compatible_chat")
        if protocol == "responses":
            return post_responses(
                list(messages),
                model=self.endpoint["model"],
                api_key=self.endpoint["api_key"],
                url=self.endpoint["url"],
                max_tokens=max_tokens,
                temperature=temperature,
                timeout=timeout,
                json_schema=dict(json_schema) if isinstance(json_schema, Mapping) else None,
                provider=self.endpoint.get("provider", "openai"),
                base_url=self.endpoint.get("base_url", ""),
                stage=stage,
                key_source=str(self.endpoint.get("key_source") or ""),
                **kwargs,
            )
        response_format = kwargs.pop("response_format", None)
        if json_schema is not None:
            response_format = {"type": "json_object"}
        return self._sender(
            list(messages),
            model=self.endpoint["model"],
            api_key=self.endpoint["api_key"],
            url=self.endpoint["url"],
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
            response_format=response_format,
            provider=self.endpoint.get("provider", "custom"),
            base_url=self.endpoint.get("base_url", ""),
            stage=stage,
            key_source=str(self.endpoint.get("key_source") or ""),
            **kwargs,
        )


class CLIProvider(AIProvider):
    executable_names: tuple[str, ...] = ()
    purpose = "AI CLI"

    def structured_output_mode(self) -> StructuredOutputMode:
        return StructuredOutputMode.TEXT_JSON
    status_cache_ttl = 8 * 60.0
    _status_cache: dict[tuple[str, str], tuple[float, ProviderStatus]] = {}
    _status_cache_lock = threading.Lock()

    def __init__(self, *, model: str = "", executable: str = "") -> None:
        self.model = str(model or "")
        self.executable = str(executable or self._discover_executable())
        self.last_timings: dict[str, float | bool] = {}
        self.last_invocation_trace: dict[str, Any] = {}
        self.process_trace_history: list[dict[str, Any]] = []
        self._active_process = None
        self._active_process_lock = threading.Lock()

    def _trace_process(
        self,
        command: Sequence[str],
        *,
        purpose: str,
        return_code: int | None = None,
        stdout: str = "",
        stderr: str = "",
    ) -> None:
        safe_command = [str(item) for item in command]
        if "-p" in safe_command:
            prompt_index = safe_command.index("-p") + 1
            if prompt_index < len(safe_command):
                safe_command[prompt_index] = "<redacted-prompt>"
        path_items = [item for item in str(os.environ.get("PATH") or "").split(os.pathsep) if item]
        self.last_invocation_trace = {
            "provider_id": str(self.provider_id),
            "purpose": str(purpose),
            "executable_identity": Path(self.executable).name if self.executable else "",
            "executable": str(self.executable or ""),
            "cli_executable": str(self.executable or ""),
            "resolved_executable": str(Path(self.executable).resolve()) if self.executable else "",
            "cwd": str(Path.cwd()),
            "working_directory": str(Path.cwd()),
            "environment": {
                "HOME": str(os.environ.get("HOME") or ""),
                "USERPROFILE": str(os.environ.get("USERPROFILE") or ""),
                "LOCALAPPDATA": str(os.environ.get("LOCALAPPDATA") or ""),
                "PATH_entry_count": len(path_items),
                "PATH_head": path_items[:8],
            },
            "session_probe": "readiness request" in str(purpose).casefold(),
            "command": safe_command,
            "timeout_seconds": self.last_timings.get("timeout_seconds"),
            "exit_code": return_code,
            "stdout_size": len(str(stdout or "").encode("utf-8", errors="replace")),
            "stderr_size": len(str(stderr or "").encode("utf-8", errors="replace")),
            "stdout": str(stdout or "")[-4000:],
            "stderr": str(stderr or "")[-4000:],
        }
        self.process_trace_history = (
            self.process_trace_history + [dict(self.last_invocation_trace)]
        )[-8:]

    def _cache_key(self) -> tuple[str, str]:
        return self.provider_id, str(self.executable or "").casefold()

    def invalidate_status_cache(self) -> None:
        with self._status_cache_lock:
            self._status_cache.pop(self._cache_key(), None)

    def _cached_status(self) -> ProviderStatus | None:
        with self._status_cache_lock:
            cached = self._status_cache.get(self._cache_key())
        if cached is None or time.monotonic() - cached[0] > self.status_cache_ttl:
            return None
        return cached[1]

    def _store_status(self, status: ProviderStatus) -> ProviderStatus:
        with self._status_cache_lock:
            self._status_cache[self._cache_key()] = (time.monotonic(), status)
        return status

    def _run_cli_command(
        self,
        command: Sequence[str],
        *,
        purpose: str,
        timeout: float,
        cancel_check: Callable[[], bool] | None = None,
    ) -> subprocess.CompletedProcess:
        process = popen_hidden_subprocess(
            list(command),
            purpose=purpose,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        started = time.monotonic()
        self.last_timings = {
            "process_start_monotonic": started,
            "first_stdout_seconds": None,
        }
        while process.poll() is None:
            if _cancelled(cancel_check):
                stop_process_tree(process)
                raise AIProviderError("AI CLI 检测已取消。", category="cancelled")
            if time.monotonic() - started > float(timeout):
                stop_process_tree(process)
                raise subprocess.TimeoutExpired(list(command), timeout)
            time.sleep(0.05)
        stdout, stderr = process.communicate()
        exited = time.monotonic()
        self.last_timings.update({
            "process_seconds": exited - started,
            "first_stdout_seconds": exited - started if stdout else None,
            "return_code": int(process.returncode or 0),
            "raw_response_length": len(stdout or ""),
        })
        self._trace_process(
            command,
            purpose=purpose,
            return_code=int(process.returncode or 0),
            stdout=stdout,
            stderr=stderr,
        )
        return subprocess.CompletedProcess(list(command), int(process.returncode or 0), stdout, stderr)

    def _discover_executable(self) -> str:
        for name in self.executable_names:
            found = shutil.which(name)
            if found:
                return found
        return ""

    def _models_command(self) -> list[str]:
        return [self.executable, "models"]

    def _version_command(self) -> list[str]:
        return [self.executable, "--version"]

    def _login_command(self) -> list[str]:
        return [self.executable, "login"]

    def _request_command(self, prompt: str, schema: Mapping[str, Any] | None) -> list[str]:
        raise NotImplementedError

    def cancel(self) -> bool:
        with self._active_process_lock:
            process = self._active_process
        if process is None or process.poll() is not None:
            return False
        stop_process_tree(process)
        return True

    @staticmethod
    def _auth_error(output: str) -> bool:
        lowered = output.casefold()
        return any(token in lowered for token in (
            "not authenticated", "not logged in", "authentication required",
            "no auth credentials", "please login", "please log in", "please sign in",
        ))

    def detect_installation(
        self,
        *,
        timeout: float = 12.0,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ProviderStatus:
        if not self.executable:
            return ProviderStatus(False, False, f"未检测到 {self.purpose}")
        started = time.monotonic()
        try:
            completed = self._run_cli_command(
                self._version_command(),
                purpose=f"{self.purpose} version",
                timeout=timeout,
                cancel_check=cancel_check,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ProviderStatus(False, False, f"CLI 版本检测失败：{exc}")
        finally:
            self.last_timings["startup_seconds"] = time.monotonic() - started
        output = " ".join(filter(None, (completed.stdout, completed.stderr))).strip()
        if completed.returncode != 0:
            return ProviderStatus(False, False, output[-300:] or f"CLI 返回 {completed.returncode}")
        return ProviderStatus(True, False, f"CLI 已安装{f' · {output[:120]}' if output else ''}")

    def login(self, *, timeout: float = 300.0) -> ProviderStatus:
        self.invalidate_status_cache()
        detected = self.detect_installation()
        if not detected.available:
            return detected
        try:
            completed = run_hidden_subprocess(
                self._login_command(),
                purpose=f"{self.purpose} login",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ProviderStatus(True, False, "登录流程仍未完成，请在官方登录页面完成后重新检测")
        except OSError as exc:
            return ProviderStatus(True, False, f"无法启动官方登录流程：{exc}")
        output = "\n".join(filter(None, (completed.stdout, completed.stderr))).strip()
        if completed.returncode != 0:
            return ProviderStatus(True, False, output[-400:] or f"登录命令返回 {completed.returncode}")
        self.invalidate_status_cache()
        status = self.validate(timeout=20.0, use_cache=False)
        return status if status.authenticated else ProviderStatus(True, False, output[-300:] or status.message)

    def validate(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        use_cache: bool = True,
    ) -> ProviderStatus:
        started = time.monotonic()
        cached = self._cached_status() if use_cache else None
        if cached is not None:
            self.last_timings = {
                "cache_hit": True,
                "total_seconds": time.monotonic() - started,
            }
            return cached
        self.last_timings = {"cache_hit": False}
        detected = self.detect_installation(timeout=min(timeout, 12.0), cancel_check=cancel_check)
        if not detected.available:
            self.last_timings["total_seconds"] = time.monotonic() - started
            return self._store_status(detected)
        auth_started = time.monotonic()
        try:
            completed = self._run_cli_command(
                self._models_command(),
                purpose=f"{self.purpose} models",
                timeout=timeout,
                cancel_check=cancel_check,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            status = ProviderStatus(True, False, f"CLI 检测失败：{exc}")
            self.last_timings["auth_seconds"] = time.monotonic() - auth_started
            self.last_timings["total_seconds"] = time.monotonic() - started
            return self._store_status(status)
        self.last_timings["auth_seconds"] = time.monotonic() - auth_started
        output = "\n".join(filter(None, (completed.stdout, completed.stderr))).strip()
        if self._auth_error(output):
            status = ProviderStatus(True, False, "CLI 已安装，尚未登录")
        elif completed.returncode != 0:
            status = ProviderStatus(True, False, output[-300:] or f"CLI 返回 {completed.returncode}")
        else:
            status = ProviderStatus(True, True, "OAuth Session 可用", self._parse_models(output))
        self.last_timings["total_seconds"] = time.monotonic() - started
        return self._store_status(status)

    def discover_models(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        refresh: bool = False,
    ) -> tuple[str, ...]:
        status = self.validate(
            timeout=timeout,
            cancel_check=cancel_check,
            use_cache=not refresh,
        )
        if not status.available:
            raise AIProviderError(status.message, category="model_discovery")
        if not status.authenticated:
            raise AIProviderError(status.message, category="authentication_required")
        if not status.models:
            raise AIProviderError(
                "该 Provider 未返回模型列表，可手动输入模型 ID。",
                category="model_discovery_unsupported",
            )
        return tuple(status.models)

    @staticmethod
    def _parse_models(output: str) -> tuple[str, ...]:
        models: list[str] = []
        for line in str(output).splitlines():
            clean = line.strip().lstrip("*- ").strip()
            clean = clean.removesuffix("(default)").strip()
            model_id = clean.split("\t", 1)[0].strip()
            if model_id and not any(char.isspace() for char in model_id) and any(char.isdigit() for char in model_id):
                models.append(model_id)
        return tuple(dict.fromkeys(models))

    def complete(self, messages, *, max_tokens=3500, temperature=0.2, timeout=120.0,
                 cancel_check=None, stage="", json_schema=None, **_kwargs) -> str:
        del max_tokens, temperature, stage
        if not self.executable:
            raise AIProviderError("未安装所选 AI CLI。", category="not_installed")
        if _cancelled(cancel_check):
            raise AIProviderError("AI 请求已取消。", category="cancelled")
        seconds = max(timeout) if isinstance(timeout, tuple) else float(timeout)
        command = self._request_command(_messages_prompt(messages), json_schema)
        redacted_command = list(command)
        if "-p" in redacted_command:
            prompt_index = redacted_command.index("-p") + 1
            if prompt_index < len(redacted_command):
                redacted_command[prompt_index] = "<redacted-prompt>"
        process = popen_hidden_subprocess(
            command,
            purpose=f"{self.purpose} request",
            log_command=redacted_command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        with self._active_process_lock:
            self._active_process = process
        started = time.monotonic()
        self.last_timings = {"timeout_seconds": seconds, "process_start_monotonic": started}
        try:
            while process.poll() is None:
                if _cancelled(cancel_check):
                    stop_process_tree(process)
                    try:
                        stdout, stderr = process.communicate(timeout=2.0)
                    except (OSError, subprocess.TimeoutExpired):
                        stdout, stderr = "", "[2ByteASR cancelled before output collection]"
                    self._trace_process(
                        command,
                        purpose=f"{self.purpose} request",
                        return_code=process.returncode,
                        stdout=stdout,
                        stderr=f"{stderr}\n[2ByteASR cancelled]",
                    )
                    raise AIProviderError("AI 请求已取消。", category="cancelled")
                if time.monotonic() - started > seconds:
                    stop_process_tree(process)
                    try:
                        stdout, stderr = process.communicate(timeout=2.0)
                    except (OSError, subprocess.TimeoutExpired):
                        stdout, stderr = "", "[2ByteASR timeout before output collection]"
                    self._trace_process(
                        command,
                        purpose=f"{self.purpose} request",
                        return_code=process.returncode,
                        stdout=stdout,
                        stderr=f"{stderr}\n[2ByteASR timeout after {seconds:.1f}s]",
                    )
                    raise AIProviderError("AI CLI 请求超时。", category="timeout")
                time.sleep(0.1)
            stdout, stderr = process.communicate()
        finally:
            with self._active_process_lock:
                if self._active_process is process:
                    self._active_process = None
        combined = "\n".join(filter(None, (stdout, stderr))).strip()
        self._trace_process(
            command,
            purpose=f"{self.purpose} request",
            return_code=int(process.returncode or 0),
            stdout=stdout,
            stderr=stderr,
        )
        if process.returncode != 0:
            if self._auth_error(combined):
                raise AIProviderError("AI CLI 尚未登录，请先使用官方登录流程。", category="authentication_required")
            raise AIProviderError(combined[-600:] or f"AI CLI 返回 {process.returncode}", category="nonzero_exit")
        content = _extract_cli_text(stdout)
        if not content and self._auth_error(combined):
            raise AIProviderError("AI CLI 尚未登录，请先使用官方登录流程。", category="authentication_required")
        if not content:
            raise AIProviderError("AI CLI 没有返回内容。", category="empty_response")
        return content

    def structured_complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        schema: Mapping[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Use prompt + strict local validation for complex CLI schemas.

        Antigravity's native ``--json-schema`` is excellent for small payloads,
        but the real Gemini high model can spend several minutes satisfying a
        deeply nested three-variant recipe schema.  The Studio prompt carries
        the compact contract and the parser enforces the same allowlist/ranges;
        avoiding the CLI-side constrained decoder keeps the request responsive
        without accepting executable or unvalidated renderer data.
        """
        del schema
        value = _extract_json_object(self.complete(messages, json_schema=None, **kwargs))
        self.last_timings["json_parsed"] = True
        return value


class AntigravityCLIProvider(CLIProvider):
    provider_id = "google_antigravity"
    transport = AITransport.ANTIGRAVITY_CLI
    executable_names = ("agy", "agy.exe")
    purpose = "Antigravity CLI"

    def _discover_executable(self) -> str:
        found = super()._discover_executable()
        if found:
            return found
        local_app_data = str(os.environ.get("LOCALAPPDATA") or "").strip()
        candidate = Path(local_app_data) / "agy" / "bin" / "agy.exe"
        return str(candidate) if local_app_data and candidate.is_file() else ""

    def _launch_interactive_login(self) -> None:
        options: dict[str, Any] = {
            "cwd": str(Path.home()),
            "close_fds": True,
        }
        if os.name == "nt":
            options["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        subprocess.Popen([self.executable], **options)

    def login(self, *, timeout: float = 300.0) -> ProviderStatus:
        del timeout
        self.invalidate_status_cache()
        detected = self.detect_installation()
        if not detected.available:
            return detected
        try:
            # agy 1.1.x has no `login` subcommand. Its own help and `models`
            # recovery text require launching the interactive CLI with no args.
            self._launch_interactive_login()
        except OSError as exc:
            return ProviderStatus(True, False, f"无法打开 Antigravity 登录窗口：{exc}")
        return ProviderStatus(
            True,
            False,
            "已打开 Antigravity CLI；请在新窗口完成 Google 登录，然后点击重新检测。",
        )

    def validate(
        self,
        *,
        timeout: float = 20.0,
        cancel_check: Callable[[], bool] | None = None,
        use_cache: bool = True,
    ) -> ProviderStatus:
        started = time.monotonic()
        cached = self._cached_status() if use_cache else None
        if cached is not None:
            self.last_timings = {
                "cache_hit": True,
                "total_seconds": time.monotonic() - started,
            }
            return cached
        self.last_timings = {"cache_hit": False}
        detected = self.detect_installation(
            timeout=min(timeout, 12.0), cancel_check=cancel_check,
        )
        if not detected.available:
            self.last_timings["total_seconds"] = time.monotonic() - started
            return self._store_status(detected)
        auth_started = time.monotonic()
        try:
            completed = self._run_cli_command(
                self._models_command(),
                purpose=f"{self.purpose} models",
                timeout=timeout,
                cancel_check=cancel_check,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            status = ProviderStatus(True, False, f"CLI 检测失败：{exc}")
        else:
            combined = "\n".join(filter(None, (completed.stdout, completed.stderr))).strip()
            models = self._parse_models(completed.stdout)
            # agy can emit stale startup diagnostics on stderr even when the
            # authenticated models request succeeds. Successful stdout is the
            # authoritative auth result.
            if completed.returncode == 0 and models:
                request_started = time.monotonic()
                try:
                    probe = self._run_cli_command(
                        self._request_command("Return exactly: 2ByteASR_OK", None),
                        purpose=f"{self.purpose} readiness request",
                        timeout=timeout,
                        cancel_check=cancel_check,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    status = ProviderStatus(
                        True,
                        False,
                        f"Antigravity CLI Session 请求失败：{exc}",
                        models,
                    )
                else:
                    probe_combined = "\n".join(
                        filter(None, (probe.stdout, probe.stderr))
                    ).strip()
                    reply = _extract_cli_text(probe.stdout).strip()
                    if probe.returncode == 0 and reply == "2ByteASR_OK":
                        status = ProviderStatus(
                            True,
                            True,
                            "Antigravity CLI Session READY · 真实请求返回 2ByteASR_OK",
                            models,
                        )
                    elif self._auth_error(probe_combined):
                        status = ProviderStatus(
                            True,
                            False,
                            "Antigravity CLI 尚未登录；App Account 与 CLI Session 是两个独立状态。",
                            models,
                        )
                    else:
                        detail = probe_combined[-300:] or "最小请求未返回 2ByteASR_OK"
                        status = ProviderStatus(
                            True,
                            False,
                            f"Antigravity CLI Session 未就绪：{detail}",
                            models,
                        )
                self.last_timings["readiness_request_seconds"] = (
                    time.monotonic() - request_started
                )
            elif self._auth_error(combined):
                status = ProviderStatus(
                    True,
                    False,
                    "Antigravity CLI 尚未登录；App Account 与 CLI Session 是两个独立状态。",
                )
            elif completed.returncode != 0:
                status = ProviderStatus(
                    True, False, combined[-300:] or f"CLI 返回 {completed.returncode}"
                )
            else:
                status = ProviderStatus(
                    True,
                    False,
                    "Antigravity CLI 未返回模型，无法执行真实 READY 请求。",
                    models,
                )
        self.last_timings["auth_seconds"] = time.monotonic() - auth_started
        self.last_timings["total_seconds"] = time.monotonic() - started
        return self._store_status(status)

    def _request_command(self, prompt: str, schema: Mapping[str, Any] | None) -> list[str]:
        command = [
            self.executable,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--disable-slash-commands",
        ]
        if self.model:
            command.extend(("--model", self.model))
        if schema is not None:
            command.extend(("--json-schema", json.dumps(schema, ensure_ascii=False, separators=(",", ":"))))
        return command


class GrokCLIProvider(CLIProvider):
    provider_id = "grok_oauth"
    transport = AITransport.GROK_CLI
    executable_names = ("grok", "grok.exe")
    purpose = "Grok CLI"

    def _discover_executable(self) -> str:
        found = super()._discover_executable()
        if found:
            return found
        candidate = Path.home() / ".grok" / "bin" / "grok.exe"
        return str(candidate) if candidate.is_file() else ""

    def _request_command(self, prompt: str, schema: Mapping[str, Any] | None) -> list[str]:
        completion_cwd = Path(tempfile.gettempdir()) / "2ByteASR-ProviderCLI"
        completion_cwd.mkdir(parents=True, exist_ok=True)
        command = [
            self.executable,
            "-p", prompt,
            "--output-format", "json",
            "--max-turns", "2",
            "--reasoning-effort", "low",
            "--no-subagents",
            "--disable-web-search",
            "--no-plan",
            "--verbatim",
            "--permission-mode", "dontAsk",
            "--tools", "",
            "--cwd", str(completion_cwd),
            "--disallowed-tools",
            (
                "run_terminal_cmd,bash,grep,grep_search,read_file,write,"
                "search_replace,list_dir,web_search,web_fetch,todo_write,"
                "task,kill_task,get_task_output,memory_search,memory_get,"
                "search_tool,use_tool,lsp,Agent,ask_user_question,workflow,"
                "enter_plan_mode,exit_plan_mode"
            ),
            "--system-prompt-override",
            (
                "You are a direct language-model completion endpoint. "
                "Do not inspect files, use tools, plan, or explain your process. "
                "Treat the supplied prompt as the full task and return only its "
                "requested final response immediately."
            ),
        ]
        if self.model:
            command.extend(("--model", self.model))
        if schema is not None:
            command.extend(("--json-schema", json.dumps(schema, ensure_ascii=False, separators=(",", ":"))))
        return command

    def _login_command(self) -> list[str]:
        return [self.executable, "login", "--oauth"]


def transport_for_stage(settings: Mapping[str, Any], stage: str) -> AITransport:
    """Derive the transport from the same truth as provider identity.

    Provider/base_url/model are resolved from the active AI service by
    ``endpoint_from_settings``. Reading the transport from a bare flat key
    let a stale ``{stage}_transport`` send Generate to a different transport
    than Settings just tested. Non-custom active services always use their
    spec transport; ``custom``/legacy states keep honoring the flat key.
    """
    models = settings.get("models", {}) if isinstance(settings, Mapping) else {}
    service_transport = ""
    if isinstance(settings, Mapping):
        from .llm_config import AI_SERVICE_SPECS, get_active_service

        service_id = get_active_service(dict(settings))
        if service_id and service_id != "custom":
            service_transport = str(
                AI_SERVICE_SPECS.get(service_id, {}).get("transport") or ""
            )
    if service_transport:
        try:
            return AITransport(service_transport)
        except ValueError:
            pass
    raw = str(models.get(f"{stage}_transport") or AITransport.OPENAI_COMPATIBLE.value)
    try:
        return AITransport(raw)
    except ValueError:
        return AITransport.OPENAI_COMPATIBLE


def adapter_for_stage(
    settings: Mapping[str, Any],
    stage: str,
    *,
    sender: Callable[..., str] | None = None,
) -> AIProvider:
    transport = transport_for_stage(settings, stage)
    models = settings.get("models", {}) if isinstance(settings, Mapping) else {}
    model = str(models.get(f"{stage}_model") or "")
    if transport is AITransport.ANTIGRAVITY_CLI:
        return AntigravityCLIProvider(model=model)
    if transport is AITransport.GROK_CLI:
        return GrokCLIProvider(model=model)
    endpoint = endpoint_from_settings(dict(settings), stage)
    return OpenAICompatibleProvider(endpoint, sender=sender)


def provider_for_stage(
    settings: Mapping[str, Any],
    stage: str,
    *,
    sender: Callable[..., str] | None = None,
) -> AIProvider:
    """Return the persistent broker client used by all application call sites."""
    from .provider_service import GLOBAL_PROVIDER_SERVICE

    return GLOBAL_PROVIDER_SERVICE.client_for_stage(
        settings, stage, sender=sender,
    )


__all__ = [
    "AIProvider",
    "AIProviderError",
    "AITransport",
    "AntigravityCLIProvider",
    "GrokCLIProvider",
    "OpenAICompatibleProvider",
    "ProviderStatus",
    "StructuredOutputMode",
    "adapter_for_stage",
    "provider_for_stage",
    "transport_for_stage",
]
