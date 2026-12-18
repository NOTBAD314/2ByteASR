"""Official agent CLIs as plain text-AI providers (2026-12-09).

Claude Code CLI, Gemini CLI and CodeBuddy CLI run like the Codex provider:
one isolated, non-interactive request per call, prompt on standard input,
an empty temporary working folder, no tools when the installed CLI can turn
them off, and no MCP servers or extensions loaded. 2ByteASR never reads or
stores the CLIs' credentials: each CLI owns its own sign-in.

Flags differ between versions, so every optional flag is used only when the
installed CLI's ``--help`` lists it (cached per executable file).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Sequence

import jsonschema

from .ai_providers import (AIProviderError, AITransport, CLIProvider, EFFORT_PREFERENCE, ProviderStatus,
                           StructuredOutputMode, _extract_json_object, _messages_prompt, cli_effort_choices,
                           cli_effort_value)
from .provider_diagnostics import redact_diagnostics

PROMPT_PREAMBLE = ('Answer the request below directly. Do not use tools, run commands, read or write files, '
                   'or browse. Return only the requested response.\n\n')
SCHEMA_ARGV_LIMIT = 6000          # longer schemas go into the prompt instead of argv
_NPM_SCRIPT = re.compile(r'(?:%~dp0|%dp0%)\\?(node_modules\\[^"\r\n]+?\.[cm]?js)', re.IGNORECASE)
_AUTH_WORDS = ('not logged in', 'log in', 'login required', '/login', 'sign in', 'authenticate', 'authentication',
               'auth method', 'unauthorized', 'api key', 'credential', 'oauth', '401', '未登录', '请登录')
# Keys of the CLIs' own reply envelopes (Claude Code / CodeBuddy result, Gemini response).
_ENVELOPE_KEYS = {'type', 'subtype', 'is_error', 'result', 'session_id', 'response', 'stats', 'error',
                  'structured_output', 'structuredOutput', 'usage', 'total_cost_usd', 'duration_ms',
                  'duration_api_ms', 'num_turns', 'modelUsage', 'permission_denials', 'uuid'}


def _home(*parts: str) -> Path | None:
    root = os.environ.get('USERPROFILE') or os.environ.get('HOME') or ''
    return Path(root, *parts) if root else None


def _appdata(*parts: str) -> Path | None:
    root = os.environ.get('APPDATA') or ''
    return Path(root, *parts) if root else None


class AgentCLIProvider(CLIProvider):
    """Shared request, discovery and parsing for the agent CLIs."""

    provider_id = 'agent_cli'
    transport: AITransport
    purpose = 'Agent CLI'
    service_id = ''
    executable_names: tuple[str, ...] = ()
    env_override = ''
    default_models: tuple[str, ...] = ()
    login_hint = ''
    _help_cache: dict[tuple, str] = {}
    _help_lock = threading.Lock()

    # ------------------------------------------------------------ executable
    def _known_locations(self) -> list[Path]:
        return []

    def _discover_executable(self) -> str:
        explicit = os.environ.get(self.env_override, '') if self.env_override else ''
        if explicit and Path(explicit).is_file():
            return explicit
        for name in self.executable_names:
            found = shutil.which(name)
            if found:
                return found
        for candidate in self._known_locations():
            if candidate and candidate.is_file():
                return str(candidate)
        return ''

    def _launch_prefix(self) -> list[str]:
        """npm installs a ``.cmd`` shim; run its script with node instead of cmd.exe."""
        path = Path(self.executable)
        if path.suffix.lower() in {'.cmd', '.bat'} and path.is_file():
            try:
                match = _NPM_SCRIPT.search(path.read_text(encoding='utf-8', errors='replace'))
            except OSError:
                match = None
            node = shutil.which('node')
            if match and node:
                script = path.parent / match.group(1)
                if script.is_file():
                    return [node, str(script)]
        return [self.executable]

    def _version_command(self) -> list[str]:
        return [*self._launch_prefix(), '--version']

    def _identity(self) -> tuple:
        try:
            stat = Path(self.executable).stat()
            return (str(Path(self.executable).resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return (str(self.executable), 0, 0)

    def help_text(self, *, cancel_check=None) -> str:
        if not self.executable:
            raise AIProviderError(f'未检测到 {self.purpose}', category='not_installed')
        key = (self.provider_id, *self._identity())
        with self._help_lock:
            cached = self._help_cache.get(key)
        if cached is not None:
            return cached
        result = self._run_cli_command([*self._launch_prefix(), '--help'], purpose=f'{self.purpose} help',
                                       timeout=10, cancel_check=cancel_check)
        text = (result.stdout or '') + '\n' + (result.stderr or '')
        if result.returncode or not text.strip():
            raise AIProviderError(f'无法读取 {self.purpose} 的参数说明：' + redact_diagnostics(text.strip()[-300:]),
                                  category='capability_detection_failed')
        with self._help_lock:
            self._help_cache[key] = text
        return text

    def _has(self, help_text: str, flag: str) -> bool:
        return re.search(r'(?<![\w-])' + re.escape(flag) + r'(?![\w-])', help_text) is not None

    # ------------------------------------------------------------ capabilities
    def native_schema(self, help_text: str) -> bool:
        return False

    def structured_output_mode(self):
        try:
            return (StructuredOutputMode.STRICT_JSON_SCHEMA if self.native_schema(self.help_text())
                    else StructuredOutputMode.TEXT_JSON)
        except AIProviderError:
            return StructuredOutputMode.TEXT_JSON

    def json_capabilities(self, *, probe=False, cancel_check=None, deadline=None, request_diagnostics=None):
        evidence = dict(state='unverified', outer_json=None, native_schema=None, answer_json='local_validation',
                        request_verified=False, provider=self.provider_id, model=self.model,
                        executable=self.executable, version=getattr(self, 'cli_version', ''))
        key = (self.provider_id, *self._identity())
        with self._help_lock:
            text = self._help_cache.get(key)
        if text is None and probe:
            try:
                text = self.help_text(cancel_check=cancel_check)
            except AIProviderError as exc:
                if exc.category == 'cancelled':
                    raise
                return {**evidence, 'state': 'failed', 'category': exc.category}
        if text is None:
            return evidence
        native = self.native_schema(text)
        return {**evidence, 'state': 'supported_unverified' if native else 'unsupported',
                'outer_json': self._has(text, '--output-format'), 'native_schema': native,
                'reasoning_effort_argument': self.effort_flag(text) or None}

    def runtime_capabilities(self):
        return {'vision': False, 'structured_output': True, 'streaming': False,
                'structured_output_mode': self.structured_output_mode().value}

    # ------------------------------------------------------------ status / login
    def validate(self, *, timeout=20.0, cancel_check=None, use_cache=True) -> ProviderStatus:
        cached = self._cached_status() if use_cache else None
        if cached is not None:
            self.last_timings = {'cache_hit': True}
            return cached
        self.refresh_executable()
        if not self.executable or not Path(self.executable).is_file():
            return ProviderStatus(False, False, f'未检测到 {self.purpose}；请先安装官方 CLI。')
        try:
            detected = self.detect_installation(timeout=min(float(timeout), 12.0), cancel_check=cancel_check)
        except AIProviderError as exc:
            if exc.category == 'cancelled':
                raise
            return ProviderStatus(False, False, f'{self.purpose} 无法启动：{exc}')
        if not detected.available:
            return ProviderStatus(False, False, detected.message or f'未检测到 {self.purpose}；请先安装官方 CLI。')
        self.help_text(cancel_check=cancel_check)
        version = getattr(self, 'cli_version', '')
        message = (f'{self.purpose} 已安装{f"（{version}）" if version else ""}；登录状态由 CLI 自己管理，'
                   f'点「测试连接」用一次真实请求确认。')
        return self._store_status(ProviderStatus(True, True, message, self.default_models))

    def discover_models(self, *, timeout=20, cancel_check=None, refresh=False):
        return tuple(self.default_models)

    def _login_argv(self) -> list[str]:
        return [*self._launch_prefix()]

    def login(self, *, timeout=300, on_progress=None, cancel_check=None):
        if not self.executable:
            return ProviderStatus(False, False, f'未安装 {self.purpose}')
        from ..system.processes import popen_hidden_subprocess, stop_process_tree
        directory = tempfile.mkdtemp(prefix='2byte-agent-login-')
        try:
            process = popen_hidden_subprocess(self._login_argv(), purpose=f'{self.purpose} explicit login',
                                              visible_console=True, cwd=directory)
        except OSError as exc:
            raise AIProviderError(f'无法打开 {self.purpose} 登录窗口：{redact_diagnostics(str(exc))}',
                                  category='login_spawn') from exc
        if on_progress:
            on_progress(self.login_hint or f'已打开 {self.purpose} 窗口，按提示登录后关闭窗口。')
        deadline = time.monotonic() + float(timeout)
        try:
            while process.poll() is None:
                if cancel_check and cancel_check():
                    raise AIProviderError(f'{self.purpose} 登录已取消。', category='cancelled')
                if time.monotonic() > deadline:
                    raise AIProviderError(f'{self.purpose} 登录等待超时，可再次打开。', category='timeout')
                time.sleep(.2)
        finally:
            if process.poll() is None:
                stop_process_tree(process)
            shutil.rmtree(directory, ignore_errors=True)
        self.invalidate_status_cache()
        return self.validate(timeout=12, use_cache=False)

    # ------------------------------------------------------------ requests
    def effort_flag(self, help_text: str) -> str:
        """The installed CLI's own flag for how hard to think, or '' when it has none."""
        return next((flag for flag in ('--reasoning-effort', '--effort') if self._has(help_text, flag)), '')

    def _effort_arguments(self, help_text: str, level) -> list[str]:
        flag = self.effort_flag(help_text) if level in EFFORT_PREFERENCE else ''
        return [flag, cli_effort_value(cli_effort_choices(help_text, flag), level)] if flag else []

    def _argv_safe(self) -> bool:
        """A batch shim goes through cmd.exe, which re-parses quotes: keep its argv plain."""
        return Path(self._launch_prefix()[0]).suffix.lower() not in {'.cmd', '.bat'}

    def _request_command(self, help_text: str, schema_text: str, *, argv_safe: bool = True) -> list[str]:
        raise NotImplementedError

    def _schema_instruction(self, schema: Any) -> str:
        return ('\n\nReturn exactly one JSON object, with no Markdown fence or commentary, that validates '
                'against this JSON Schema:\n' + json.dumps(schema, ensure_ascii=False))

    @staticmethod
    def _plain_messages(messages: Sequence[dict]) -> list[dict]:
        plain = []
        for message in messages:
            content = message.get('content', '')
            if isinstance(content, list):
                texts = []
                for part in content:
                    if part.get('type') == 'text':
                        texts.append(str(part.get('text', '')))
                    elif part.get('type') in {'image_url', 'input_image', 'image'}:
                        raise AIProviderError('这个 CLI 供应商只接收文字；画面相关功能请换成支持图片的服务。',
                                              category='unsupported_image')
                content = '\n'.join(texts)
            plain.append({'role': message.get('role', 'user'), 'content': str(content)})
        return plain

    def _parse_output(self, stdout: str) -> tuple[str, Any]:
        """(text, structured object or None); raises on an error envelope."""
        text = str(stdout or '').strip()
        if not text:
            return '', None
        payload = None
        try:
            payload = json.loads(text)
        except ValueError:
            # Some versions print log lines before the JSON envelope.
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line.startswith('{') and line.endswith('}'):
                    try:
                        payload = json.loads(line)
                        break
                    except ValueError:
                        continue
        if not isinstance(payload, dict) or not (set(payload) <= _ENVELOPE_KEYS and (
                {'result', 'response', 'is_error', 'structured_output', 'structuredOutput'} & set(payload)
                or set(payload) == {'error'})):
            return text, None          # the model's own answer, not an envelope
        error = payload.get('error')
        if payload.get('is_error') or (error and not payload.get('response') and not payload.get('result')):
            detail = payload.get('result') or (error.get('message') if isinstance(error, dict) else error) or text
            raise AIProviderError(redact_diagnostics(str(detail))[-800:], category=self._error_category(str(detail)))
        structured = payload.get('structured_output') or payload.get('structuredOutput')
        for key in ('result', 'response', 'output', 'text', 'content'):
            value = payload.get(key)
            if isinstance(value, str):
                return value, structured if isinstance(structured, dict) else None
        if isinstance(structured, dict):
            return json.dumps(structured, ensure_ascii=False), structured
        return text, None

    @staticmethod
    def _error_category(detail: str) -> str:
        lowered = detail.casefold()
        if any(word in lowered for word in _AUTH_WORDS):
            return 'authentication_required'
        if 'model' in lowered and any(x in lowered for x in ('not found', 'not supported', 'unavailable', 'invalid')):
            return 'model_unavailable'
        if any(x in lowered for x in ('rate limit', 'quota', '429', 'resource_exhausted', 'usage limit')):
            return 'rate_limited'
        if any(x in lowered for x in ('network', 'connection', 'econn', 'dns', 'timed out', 'socket', 'tls')):
            return 'network'
        return 'provider_error'

    def complete(self, messages, *, timeout=120, cancel_check=None, json_schema=None, on_stream_event=None, **kwargs):
        if kwargs.get('enable_search'):
            raise AIProviderError(f'{self.purpose} 适配器不做联网检索。', category='unsupported_search')
        text, _structured = self._request(messages, timeout=timeout, cancel_check=cancel_check,
                                          json_schema=json_schema, on_stream_event=on_stream_event, **kwargs)
        return text

    def _request(self, messages, *, timeout=120, cancel_check=None, json_schema=None, on_stream_event=None, **kwargs):
        if not self.executable:
            raise AIProviderError(f'未检测到 {self.purpose}；请先安装官方 CLI。', category='not_installed')
        help_text = self.help_text(cancel_check=cancel_check)
        plain = self._plain_messages(messages)
        schema_text = ''
        prompt = PROMPT_PREAMBLE + _messages_prompt(plain)
        if json_schema is not None:
            encoded = json.dumps(json_schema, ensure_ascii=False, separators=(',', ':'))
            if self.native_schema(help_text) and len(encoded) <= SCHEMA_ARGV_LIMIT and self._argv_safe():
                schema_text = encoded
            else:
                prompt += self._schema_instruction(json_schema)
        seconds = max(timeout) if isinstance(timeout, tuple) else float(timeout)
        with tempfile.TemporaryDirectory(prefix='2byte-agent-cli-') as directory:
            command = self._request_command(help_text, schema_text, argv_safe=self._argv_safe())
            if kwargs.get('reasoning_user_override'):
                command += self._effort_arguments(help_text, kwargs.get('enable_thinking'))
            if on_stream_event:
                on_stream_event('stage', 'request')
            started = time.perf_counter()
            try:
                result = self._run_cli_command(command, purpose=f'{self.purpose} isolated completion request',
                                               timeout=seconds, cancel_check=cancel_check, cwd=directory,
                                               input_text=prompt,
                                               request_diagnostics=kwargs.get('request_diagnostics'))
            except subprocess.TimeoutExpired as exc:
                raise AIProviderError(f'{self.purpose} 请求超时。', category='timeout') from exc
            self.last_timings['request_seconds'] = time.perf_counter() - started
            self.last_timings['prompt_utf8_bytes'] = len(prompt.encode('utf-8'))
        if result.returncode:
            detail = redact_diagnostics((result.stderr or '').strip()[-800:] or (result.stdout or '').strip()[-800:])
            self._parse_output(result.stdout)      # an error envelope on stdout says more than the exit code
            raise AIProviderError(detail or f'{self.purpose} 退出码 {result.returncode}',
                                  category=self._error_category(detail))
        text, structured = self._parse_output(result.stdout)
        if not text and structured is None:
            raise AIProviderError(f'{self.purpose} 没有返回正文。', category='empty_response')
        if on_stream_event and text:
            on_stream_event('delta', text)
        return text, structured

    def structured_complete(self, messages, schema, **kwargs):
        text, structured = self._request(messages, json_schema=schema, **kwargs)
        began = time.perf_counter()
        try:
            value = structured if isinstance(structured, dict) else _extract_json_object(text)
            jsonschema.validate(value, schema)
            return value
        except (ValueError, jsonschema.ValidationError) as exc:
            self.last_invocation_trace['schema_error'] = redact_diagnostics(str(exc))
            raise AIProviderError(f'{self.purpose} 返回的 JSON 不符合要求：{exc}',
                                  category='schema_validation') from exc
        finally:
            self.last_timings['schema_parse_seconds'] = time.perf_counter() - began


class ClaudeCodeCLIProvider(AgentCLIProvider):
    provider_id = 'anthropic_claude_code_cli'
    transport = AITransport.CLAUDE_CODE_CLI
    purpose = 'Claude Code CLI'
    service_id = 'claude_code_cli'
    executable_names = ('claude',)
    env_override = 'TWOBYTEASR_CLAUDE_CODE_EXECUTABLE'
    default_models = ('sonnet', 'opus', 'haiku')
    login_hint = '已打开 Claude Code 窗口：输入 /login 按提示登录，完成后关闭窗口。'

    def _known_locations(self):
        return [p for p in (_home('.local', 'bin', 'claude.exe'), _home('.claude', 'local', 'claude.exe'),
                            _appdata('npm', 'claude.cmd')) if p]

    def native_schema(self, help_text):
        return self._has(help_text, '--json-schema')

    def _request_command(self, help_text, schema_text, *, argv_safe=True):
        command = [*self._launch_prefix(), '-p']
        if self._has(help_text, '--output-format'):
            command += ['--output-format', 'json']
        if self.model:
            command += ['--model', self.model]
        if schema_text:
            command += ['--json-schema', schema_text]
        if self._has(help_text, '--tools') and argv_safe:
            command += ['--tools', '']
        elif self._has(help_text, '--disallowedTools'):
            command += ['--disallowedTools', 'Bash,Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch,Task']
        if self._has(help_text, '--strict-mcp-config'):
            command.append('--strict-mcp-config')
        if self._has(help_text, '--no-session-persistence'):
            command.append('--no-session-persistence')
        return command


class GeminiCLIProvider(AgentCLIProvider):
    provider_id = 'google_gemini_cli'
    transport = AITransport.GEMINI_CLI
    purpose = 'Gemini CLI'
    service_id = 'gemini_cli'
    executable_names = ('gemini',)
    env_override = 'TWOBYTEASR_GEMINI_CLI_EXECUTABLE'
    default_models = ()
    login_hint = '已打开 Gemini CLI 窗口：选择「Login with Google」或填好 API Key，完成后关闭窗口。'

    def _known_locations(self):
        return [p for p in (_appdata('npm', 'gemini.cmd'),) if p]

    def _request_command(self, help_text, schema_text, *, argv_safe=True):
        command = [*self._launch_prefix()]
        if self._has(help_text, '--output-format'):
            command += ['--output-format', 'json']
        if self.model:
            command += ['--model', self.model]
        if self._has(help_text, '--approval-mode'):
            command += ['--approval-mode', 'default']
        if self._has(help_text, '--extensions'):
            command += ['--extensions', 'none']
        if self._has(help_text, '--prompt'):
            # The real prompt is on standard input; --prompt is appended to it
            # and makes the run non-interactive.
            command += ['--prompt', 'Follow the request given above.']
        return command


class CodeBuddyCLIProvider(AgentCLIProvider):
    provider_id = 'tencent_codebuddy_cli'
    transport = AITransport.CODEBUDDY_CLI
    purpose = 'CodeBuddy CLI'
    service_id = 'codebuddy_cli'
    executable_names = ('codebuddy', 'cbc')
    env_override = 'TWOBYTEASR_CODEBUDDY_EXECUTABLE'
    default_models = ()
    login_hint = '已打开 CodeBuddy 窗口：按提示登录（或输入 /login），完成后关闭窗口。'

    def _known_locations(self):
        return [p for p in (_appdata('npm', 'codebuddy.cmd'), _appdata('npm', 'cbc.cmd')) if p]

    def native_schema(self, help_text):
        return self._has(help_text, '--json-schema')

    def _request_command(self, help_text, schema_text, *, argv_safe=True):
        command = [*self._launch_prefix(), '-p']
        if self._has(help_text, '--output-format'):
            command += ['--output-format', 'json']
        if self.model:
            command += ['--model', self.model]
        if schema_text:
            command += ['--json-schema', schema_text]
        if self._has(help_text, '--tools') and argv_safe:
            command += ['--tools', '']
        elif self._has(help_text, '--disallowedTools'):
            command += ['--disallowedTools', 'Bash,Edit,Write,MultiEdit,WebFetch,WebSearch,Task']
        if self._has(help_text, '--strict-mcp-config'):
            command.append('--strict-mcp-config')
        return command


AGENT_CLI_PROVIDERS = {cls.transport: cls for cls in (ClaudeCodeCLIProvider, GeminiCLIProvider, CodeBuddyCLIProvider)}


def provider_class(transport) -> type[AgentCLIProvider] | None:
    try:
        return AGENT_CLI_PROVIDERS.get(AITransport(getattr(transport, 'value', transport)))
    except ValueError:
        return None
