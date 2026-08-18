"""Runtime environment preflight (Phase B).

Checks Main / MOSS venvs against the deployment contract in
dependencies.lock.json (the single version source of truth — no version is
hard-coded here; PowerShell uses scripts/environment-lock.ps1, Python uses
this module, both read the same JSON).

Two levels:
- fast preflight: interpreter exists + cached deep result whose lock hash
  matches the current lock.
- deep preflight: run a minimal probe inside each environment's own
  interpreter (subprocess, bounded timeout, process tree terminated on
  timeout) and compare installed versions against the exact contract.

Fingerprint semantics (Phase B: in-memory only — persistent location is a
Phase C concern together with install/portable detection): a cached result
means "this environment passed deep preflight under this lock", never
"this environment can never change".  It is invalidated when the interpreter
path disappears or the environments section hash changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field

from twobyteasr.processes import hidden_subprocess_kwargs, stop_process_tree

PROBE_TIMEOUT_SECONDS = 60.0

_ENVIRONMENTS_LOCK_KEY = "environments"


class EnvironmentContractError(RuntimeError):
    """The deployment lock is missing or malformed for a required role."""


class EnvironmentPreflightError(RuntimeError):
    """A required environment failed preflight with a structured summary."""

    def __init__(self, message, problems):
        super().__init__(message)
        self.problems = list(problems)


@dataclass
class PreflightResult:
    role: str
    ok: bool
    interpreter: str = ""
    problems: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


_LOCK = threading.RLock()
_CACHE = {}  # role -> (environments_hash, PreflightResult)


def project_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lock_path():
    return os.path.join(project_root(), "dependencies.lock.json")


def environments_contract(role, *, lock_file=None):
    """Read the deployment contract for one role from dependencies.lock.json."""
    path = lock_file or lock_path()
    try:
        with open(path, "r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, ValueError) as exc:
        raise EnvironmentContractError(f"依赖清单不可读：{path}（{exc}）") from exc
    environments = payload.get(_ENVIRONMENTS_LOCK_KEY)
    if not isinstance(environments, dict) or role not in environments:
        raise EnvironmentContractError(
            f"依赖清单缺少 {role} 环境契约（environments.{role}）。"
        )
    contract = environments[role]
    for field_name in ("python", "torch", "torchaudio"):
        if not contract.get(field_name):
            raise EnvironmentContractError(
                f"environments.{role} 缺少 {field_name} 版本。"
            )
    packages = contract.get("packages")
    if not isinstance(packages, dict) or not packages.get("transformers") or not packages.get(
        "huggingface_hub"
    ):
        raise EnvironmentContractError(
            f"environments.{role}.packages 缺少 transformers / huggingface_hub 精确版本。"
        )
    # Role-aware hub range:
    # - "moss" (and stacks that need transformers>=5) require huggingface_hub >=1.5,<2.
    # - "main" legitimately uses transformers==4.57.6 which declares huggingface-hub<1.0
    #   (historically 0.36.2). Do NOT force modern hub on main.
    if role == "moss":
        _enforce_hf_hub_range(role, packages.get("huggingface_hub"))
    return contract


def _enforce_hf_hub_range(role, version):
    """Fail fast if the lock contains a huggingface_hub outside [1.5, 2)."""
    if not version:
        raise EnvironmentContractError(
            f"environments.{role}.packages.huggingface_hub 为空。"
        )
    try:
        parts = str(version).split(".")
        major = int(parts[0]) if parts else 0
        minor = int(parts[1]) if len(parts) > 1 else 0
    except Exception:
        major, minor = 0, 0
    if major < 1 or (major == 1 and minor < 5) or major >= 2:
        raise EnvironmentContractError(
            f"environments.{role}.packages.huggingface_hub={version} 违反约束 >=1.5.0,<2.0。"
            " 仅允许部署契约中的 1.x 版本；严禁回退到 0.36.2 等旧版。"
        )


def environments_hash():
    """Deterministic hash of the environments section (fingerprint validity key)."""
    with open(lock_path(), "r", encoding="utf-8") as stream:
        payload = json.load(stream)
    section = payload.get(_ENVIRONMENTS_LOCK_KEY) or {}
    encoded = json.dumps(section, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def environment_interpreter(role):
    """Explicit interpreter path for a role (never PATH lookup)."""
    venv = {
        "main": ".venv-main",
        "moss": ".venv-moss",
        "firered_llm": ".venv-firered-llm",
    }.get(role, f".venv-{role.replace('_', '-')}")
    return os.path.join(project_root(), venv, "Scripts", "python.exe")


def required_environment_roles(runtime_settings):
    """Roles the current pipeline configuration actually needs.

    Main is always required.  MOSS only when the primary backend uses the
    separate .venv-moss environment (a broken MOSS venv must not block e.g.
    a FireRed-only configuration).
    """
    roles = ["main"]
    if runtime_settings:
        primary = str(
            runtime_settings.get("models", {}).get("primary_asr_backend", "moss")
        )
        if primary == "moss":
            roles.append("moss")
        if primary == "firered_llm" or str(
            runtime_settings.get("models", {}).get("qwen_asr_backend", "off")
        ) == "firered_llm":
            roles.append("firered_llm")
    return roles


def _run_probe_process(role, contract, *, interpreter=None):
    """Run the deep probe with a bounded timeout; kill the tree on timeout."""
    python_executable = interpreter or environment_interpreter(role)
    if not os.path.isfile(python_executable):
        return PreflightResult(
            role=role,
            ok=False,
            interpreter=python_executable,
            problems=[f"解释器缺失：{python_executable}"],
        )
    payload = {
        "role": role,
        "expected": contract,
        "firered_source_dir": (
            os.path.join(project_root(), "third_party", "FireRedASR2S")
            if role == "main"
            else ""
        ),
    }
    # Pass the payload via a temp-free stdin pipe; the probe reads one JSON
    # document.  Use Popen + communicate(timeout) so a hung import cannot
    # block the queue forever.
    command = [
        python_executable,
        "-c",
        (
            "import json,sys;"
            "sys.path.insert(0, sys.argv[1]);"
            "from twobyteasr.environment_probe import run;"
            "payload=json.load(sys.stdin);"
            "print(json.dumps(run(payload['role'], payload['expected'],"
            " firered_source_dir=payload.get('firered_source_dir')),"
            " ensure_ascii=False))"
        ),
        project_root(),
    ]
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **hidden_subprocess_kwargs(),
        )
        stdout, stderr = process.communicate(
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
        if process.returncode != 0:
            return PreflightResult(
                role=role,
                ok=False,
                interpreter=python_executable,
                problems=[
                    f"{role} 环境探测进程失败（退出码 {process.returncode}）："
                    + (stderr.decode("utf-8", errors="replace") or "")[-400:]
                ],
            )
        try:
            payload_result = json.loads(stdout.decode("utf-8", errors="replace"))
        except ValueError:
            return PreflightResult(
                role=role,
                ok=False,
                interpreter=python_executable,
                problems=[f"{role} 环境探测输出无法解析。"],
            )
        problems = list(payload_result.get("errors") or [])
        return PreflightResult(
            role=role,
            ok=bool(payload_result.get("ok")),
            interpreter=python_executable,
            problems=problems,
            detail=payload_result,
        )
    except subprocess.TimeoutExpired:
        stop_process_tree(process)
        return PreflightResult(
            role=role,
            ok=False,
            interpreter=python_executable,
            problems=[f"{role} 运行环境检查超时（>{PROBE_TIMEOUT_SECONDS:.0f} 秒），已终止。"],
        )
    finally:
        if "process" in locals() and process.poll() is None:
            stop_process_tree(process)


def _cache_valid(role, current_hash):
    entry = _CACHE.get(role)
    if not entry:
        return False
    cached_hash, _result = entry
    return cached_hash == current_hash


def fast_preflight(role):
    """Cheap check: interpreter exists + cached deep result matches lock hash."""
    current_hash = environments_hash()
    if not os.path.isfile(environment_interpreter(role)):
        return PreflightResult(
            role=role,
            ok=False,
            interpreter=environment_interpreter(role),
            problems=[f"{role} 解释器缺失：{environment_interpreter(role)}"],
        )
    if _cache_valid(role, current_hash):
        return _CACHE[role][1]
    return None  # fast check inconclusive -> deep needed


def deep_preflight(role, *, interpreter=None, use_cache=True):
    """Full probe; caches a successful live result keyed by the lock hash.

    ``interpreter`` overrides the live role path (used to verify a staging
    venv).  Staging / override probes are never written into the live cache.
    """
    current_hash = environments_hash()
    if use_cache and interpreter is None and _cache_valid(role, current_hash):
        return _CACHE[role][1]
    contract = environments_contract(role)
    result = _run_probe_process(role, contract, interpreter=interpreter)
    if interpreter is None and use_cache:
        if result.ok:
            with _LOCK:
                _CACHE[role] = (current_hash, result)
        else:
            with _LOCK:
                _CACHE.pop(role, None)
    return result


def preflight(role):
    """Fast first; deep only when the fast path is inconclusive."""
    result = fast_preflight(role)
    if result is not None:
        return result
    return deep_preflight(role)


def preflight_roles(roles):
    """Run preflight for several roles and aggregate the first failure."""
    failures = []
    for role in roles:
        result = preflight(role)
        if not result.ok:
            failures.append(result)
    return failures


def human_message(result):
    """Structured user-facing message (no raw traceback)."""
    label = {"main": "主运行环境", "moss": "MOSS 运行环境"}.get(
        result.role, result.role
    )
    problems = "；".join(result.problems[:4]) or "未知问题"
    return (
        f"{label}不完整或版本不匹配：{problems}。"
        "可点击“立即修复”自动重建该运行环境，无需手动删除环境或设置变量。"
    )


def ensure_environment_ready(runtime_settings, *, roles=None):
    """Correctness gate for queue entry points.

    Raises EnvironmentPreflightError listing all failing roles.  ``roles``
    defaults to ``required_environment_roles(runtime_settings)``.
    """
    roles = list(roles) if roles is not None else required_environment_roles(
        runtime_settings
    )
    failures = preflight_roles(roles)
    if not failures:
        return
    messages = [human_message(item) for item in failures]
    raise EnvironmentPreflightError("；".join(messages), failures)


def reset_preflight_cache():
    with _LOCK:
        _CACHE.clear()
