"""How hard the AI thinks when it designs: one remembered choice per place (2026-12-15).

User: with thinking off a design request returned the nearest built-in template. The shared text-AI
endpoint keeps its own thinking setting (subtitles do not need it); designing asks for its own level,
high unless changed. The choice is kept in QSettings: it is neither project data nor a runtime setting.

``settle`` writes the level into one request's own settings copy together with what the chosen service
really takes; ``client`` is the text AI with that level on every request of the design, directions,
implementation and repairs alike.
"""
from __future__ import annotations

import copy
import functools

LEVELS = ('low', 'medium', 'high', 'max')
DEFAULT = 'high'
SCOPES = ('caption', 'chapter')
# Small repairs reserve little output; thinking gets its own share on top (provider_input_budget.THINKING_ROOM).
_REPAIRS = frozenset({'local_patch', 'numeric_patch', 'regenerate_candidate', 'visual_feedback'})
_ROOM = {'low': 8000, 'medium': 16000, 'high': 24000, 'max': 24000}
# What the ordinary request budget already allows a whole design to write.
_WHOLE_DESIGN = 48000


def _store():
    from PySide6.QtCore import QSettings
    return QSettings('2ByteASR', '2ByteASR')


def _key(scope: str) -> str:
    if scope not in SCOPES:
        raise ValueError(f'unknown design scope: {scope!r}')
    return f'ai_design/effort_{scope}'


def current(scope: str) -> str:
    value = str(_store().value(_key(scope), DEFAULT) or DEFAULT)
    return value if value in LEVELS else DEFAULT


def remember(scope: str, level: str) -> None:
    key = _key(scope)
    if level not in LEVELS:
        raise ValueError(f'unknown effort: {level!r}')
    _store().setValue(key, level)


# ---------------------------------------------------------------- what a service takes
def delivery(settings, level: str, *, stage: str = 'polish') -> dict:
    """{'sent': the level put on the request or None, 'note': what to tell the user ('' = it simply works)}.

    None means the service's own default thinking: the level is not pretended to have been applied.
    Reads no network and starts no program."""
    from ..providers.ai_providers import AITransport, transport_for_stage
    from ..providers.llm_config import endpoint_from_settings
    from ..providers.reasoning_adapter import encode_profile, resolve
    transport = str(getattr(transport_for_stage(settings, stage), 'value', ''))
    endpoint = endpoint_from_settings(dict(settings), stage)
    model = str(endpoint.get('model') or '')
    if transport.endswith('_cli'):
        if transport == AITransport.ANTIGRAVITY_CLI.value and model.rsplit('-', 1)[-1] in ('low', 'medium', 'high'):
            return dict(sent=level, note='这个模型名自带思考档位，以模型名为准')
        return dict(sent=level, note='用官方 CLI 设计：已安装的版本有思考强度参数才会生效，没有就按 CLI 自己的设置')
    protocol = str(endpoint.get('protocol') or '')
    api = {'anthropic_messages': 'anthropic', 'gemini_native': 'gemini', 'responses': 'responses'}.get(protocol, 'chat')
    profile = endpoint.get('reasoning_profile') or ''
    try:
        if profile:
            import json
            profile = encode_profile(level, json.loads(profile)['dialect'], {})
        controls, _mode, _dialect, state = resolve(
            provider=endpoint.get('provider'), base_url=endpoint.get('base_url') or endpoint.get('url', ''), model=model,
            enabled=level, protocol=endpoint.get('thinking_protocol', 'auto'), api=api, profile=profile, max_tokens=24000)
    except (KeyError, TypeError, ValueError):
        controls, state = {}, 'unsupported_or_unknown'
    if controls:
        return dict(sent=level, note='这个服务只能开关思考，不分强度' if state == 'ungraded_thinking' else '')
    if state == 'unsupported_or_unknown':
        return dict(sent=None, note='不知道这个接口怎么接收思考强度，没有发送；可以在 AI 设置里选思考协议')
    return dict(sent=None, note='这个模型没有可调的思考强度，按它自己的方式生成')


def settle(settings, level: str | None = None) -> dict:
    """A copy of ``settings`` for one design task with its level and what the service takes of it."""
    settings = copy.deepcopy(dict(settings))
    models = settings.setdefault('models', {})
    level = level or models.get('ai_design_effort') or DEFAULT
    models['ai_design_effort'] = level if level in LEVELS else DEFAULT
    try:
        found = delivery(settings, models['ai_design_effort'])
    except Exception:  # noqa: BLE001 - an endpoint that cannot be read fails later with its own message
        found = dict(sent=None, note='')
    models['ai_design_effort_sent'] = found['sent'] or ''
    return settings


def sent(settings) -> str:
    """The level that goes on this task's requests, '' when the service takes none."""
    return str(dict(settings or {}).get('models', {}).get('ai_design_effort_sent') or '')


def design_scope(scope, max_tokens) -> dict:
    """``scope`` with the output a thinking design reserves beyond the ordinary budget."""
    room = int(max_tokens or 0) - _WHOLE_DESIGN
    return dict(scope or {}, thinking_room=room) if room > 0 else dict(scope or {})


class _EffortClient:
    """The text AI with one thinking level on every request; everything else is the client's own."""

    def __init__(self, inner, level):
        self._inner, self._level = inner, level
        complete = inner.complete

        @functools.wraps(complete)
        def with_effort(messages, **kwargs):
            return self._complete(complete, messages, kwargs)
        self.complete = with_effort

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _complete(self, complete, messages, kwargs):
        if not self._level or 'enable_thinking' in kwargs:
            return complete(messages, **kwargs)
        asked = dict(kwargs, enable_thinking=self._level, reasoning_user_override=True)
        if asked.get('operation_kind') in _REPAIRS:
            room = _ROOM[self._level]
            asked['max_tokens'] = int(asked.get('max_tokens') or 3500) + room
            asked['input_scope'] = dict(asked.get('input_scope') or {}, thinking_room=room)
        else:
            asked['input_scope'] = design_scope(asked.get('input_scope'), asked.get('max_tokens'))
        try:
            return complete(messages, **asked)
        except Exception as exc:
            if getattr(exc, 'category', '') not in ('reasoning_parameter_incompatible', 'reasoning_not_supported'):
                raise
            # The service refused the field before working: its own default, for the rest of this task.
            self._level = ''
            return complete(messages, **kwargs, enable_thinking=None, reasoning_user_override=True)


def wrap(inner, settings):
    """``inner`` thinking as hard as ``settle`` recorded in ``settings``; itself when nothing is sent."""
    level = sent(settings)
    return _EffortClient(inner, level) if level else inner


def client(settings, stage: str = 'polish'):
    from ..providers.provider_service import GLOBAL_PROVIDER_SERVICE
    return wrap(GLOBAL_PROVIDER_SERVICE.client_for_stage(settings, stage), settings)
