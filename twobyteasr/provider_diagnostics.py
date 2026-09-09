"""Credential-free CLI diagnostics shared by adapters and both UI surfaces."""
import re
from collections.abc import Mapping

_SECRET_KEYS={'token','cookie','password','secret','api_key','access_token','refresh_token','id_token','authorization'}
_PATTERNS=[
    re.compile(r'(?i)\bBearer\s+[^\s,"\']+'),
    re.compile(r'(?i)(?:access_token|refresh_token|id_token|api[_-]?key|authorization|cookie|password)\s*[=:]\s*["\']?[^\s,"\';}]+'),
    re.compile(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b'),
    re.compile(r'\b(?:sk-|xai-|ghp_|glpat-|ya29\.|AIza)[A-Za-z0-9._-]{10,}'),
    # An unanchored leading + retries at every character in a large CLI
    # stderr line, blocking both drain callbacks for minutes. Only begin at
    # the start of an address token; redaction semantics stay unchanged.
    re.compile(r'(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}'),
    re.compile(r'\x1b\[[0-9;?]*[A-Za-z]'),
]

def redact_diagnostics(value, *, key=''):
    if key.lower() in _SECRET_KEYS or any(k in key.lower() for k in ('access_token','refresh_token','api_key')):
        return '[REDACTED]'
    if isinstance(value,Mapping):return {str(k):redact_diagnostics(v,key=str(k)) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [redact_diagnostics(v) for v in value]
    if isinstance(value,str):
        for pattern in _PATTERNS:value=pattern.sub('[REDACTED]',value)
    return value

def command_phase(purpose):
    value=purpose.lower()
    if 'version' in value or 'installation' in value:return '可执行文件与版本'
    if 'models' in value:return '模型列表'
    if 'readiness' in value:return '会话真实请求'
    if 'status' in value:return '登录状态'
    return '模型请求'


def diagnostic_phases(trace):
    """Seven measured phases. Missing work is explicit, never reported as zero latency."""
    history = list(trace.get('process_history') or [])
    timings = trace.get('timings') or {}
    def process_phase(label, match):
        row = next((r for r in reversed(history) if match(str(r.get('purpose', '')).lower())), None)
        return {'phase': label, 'state': 'measured' if row else 'not_run',
                'seconds': (row.get('timings') or {}).get('process_seconds') if row else None,
                'exit_code': row.get('exit_code') if row else None,
                'stdout': row.get('stdout', '') if row else '', 'stderr': row.get('stderr', '') if row else ''}
    def timing_phase(label, name):
        value = timings.get(name)
        return {'phase': label, 'state': 'measured' if value is not None else 'not_run',
                'seconds': value, 'exit_code': trace.get('exit_code'),
                'stdout': trace.get('stdout', ''), 'stderr': trace.get('stderr', '')}
    return [process_phase('可执行文件发现与版本', lambda p:'version' in p or 'installation' in p),
            timing_phase('进程启动', 'spawn_seconds'),
            process_phase('登录/session 检查', lambda p:'readiness' in p or 'login status' in p),
            process_phase('模型列表', lambda p:'models' in p),
            timing_phase('首字节', 'first_stdout_seconds'),
            timing_phase('完整模型响应', 'process_seconds'),
            {**timing_phase('JSON/schema 校验', 'schema_parse_seconds'), 'schema_error': trace.get('schema_error', '')}]
