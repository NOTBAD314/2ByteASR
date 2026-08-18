"""Non-secret endpoint settings and local-only LLM credential storage."""

from __future__ import annotations

import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit


PROVIDER_PRESETS = {
    "bailian": {
        "label": "阿里云百炼",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    },
    "openai_compatible": {
        "label": "OpenAI 兼容",
        "base_url": "https://api.openai.com/v1",
    },
    "custom": {
        "label": "自定义服务",
        "base_url": "",
    },
}

STAGE_SECRET_NAMES = {
    "polish": ("POLISH_LLM_API_KEY", "DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY"),
    "group": ("GROUP_LLM_API_KEY", "DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY"),
    "qwen_asr": ("QWEN_ASR_API_KEY", "DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY"),
}


def secrets_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "2ByteASR" / "secrets.dat"


def legacy_secrets_path() -> Path:
    return secrets_path().with_name("secrets.json")


def old_project_secrets_path() -> Path:
    """项目改名前（QwenASR 目录）保存的 DPAPI 密钥文件，用于一次性迁移。"""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "QwenASR" / "secrets.dat"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data)
    return (
        _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))),
        buffer,
    )


def _dpapi(operation: str, data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("本机密钥存储只支持 Windows DPAPI。")
    source, source_buffer = _blob(data)
    destination = _DataBlob()
    # use_last_error=True 让 ctypes.get_last_error() 返回真实错误码；
    # 默认 windll 不带错误追踪，失败时错误码恒为 0，排障信息失真。
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    flags = 0x1  # CRYPTPROTECT_UI_FORBIDDEN
    if operation == "protect":
        ok = crypt32.CryptProtectData(
            ctypes.byref(source),
            "2ByteASR local secrets",
            None,
            None,
            None,
            flags,
            ctypes.byref(destination),
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(source),
            None,
            None,
            None,
            None,
            flags,
            ctypes.byref(destination),
        )
    del source_buffer
    if not ok:
        raise OSError(ctypes.get_last_error(), "Windows DPAPI operation failed")
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        kernel32.LocalFree(destination.pbData)


def _decode_payload(data: bytes) -> dict:
    payload = json.loads(data.decode("utf-8"))
    return payload if isinstance(payload, dict) else {"schema": 2}


def _write_encrypted_secrets(payload: dict) -> Path:
    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        protected = _dpapi("protect", plaintext)
        with os.fdopen(handle, "wb") as stream:
            stream.write(protected)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        try:
            legacy_secrets_path().unlink()
        except OSError:
            pass
    except BaseException:
        try:
            os.close(handle)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return path


def _read_secrets() -> dict:
    try:
        path = secrets_path()
        if path.is_file():
            return _decode_payload(_dpapi("unprotect", path.read_bytes()))
        old_path = old_project_secrets_path()
        if old_path.is_file():
            # 项目改名（QwenASR -> 2ByteASR）后的密钥迁移；DPAPI 为当前用户级加密，可直接复制。
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(old_path.read_bytes())
            payload = _decode_payload(_dpapi("unprotect", path.read_bytes()))
            try:
                old_path.unlink()
            except OSError:
                pass
            return payload
        payload = json.loads(legacy_secrets_path().read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            payload["schema"] = 2
            _write_encrypted_secrets(payload)
    except (OSError, ValueError, TypeError):
        return {"schema": 2}
    return payload if isinstance(payload, dict) else {"schema": 2}


def read_secret_value(*names: str) -> tuple[str, str]:
    for name in names:
        value = str(os.environ.get(name, "") or "").strip()
        if value:
            return value, f"环境变量 {name}"
    payload = _read_secrets()
    for name in names:
        value = str(payload.get(name, "") or "").strip()
        if value:
            return value, f"Windows DPAPI / {name}"
    return "", "未配置"


def resolve_api_key(stage: str) -> tuple[str, str]:
    return read_secret_value(*STAGE_SECRET_NAMES[stage])


def save_api_keys(
    *,
    polish_key: str = "",
    group_key: str = "",
    qwen_asr_key: str = "",
    share_key: bool = False,
) -> Path:
    """Save only values explicitly entered by the user; blank fields preserve current keys."""
    payload = _read_secrets()
    payload["schema"] = 2
    polish_key = str(polish_key or "").strip()
    group_key = str(group_key or "").strip()
    qwen_asr_key = str(qwen_asr_key or "").strip()
    if polish_key:
        payload["POLISH_LLM_API_KEY"] = polish_key
    if share_key and polish_key:
        payload["GROUP_LLM_API_KEY"] = polish_key
    elif group_key:
        payload["GROUP_LLM_API_KEY"] = group_key
    if qwen_asr_key:
        payload["QWEN_ASR_API_KEY"] = qwen_asr_key

    return _write_encrypted_secrets(payload)


def qwen_asr_endpoint_from_settings(settings: dict) -> dict:
    models = settings.get("models", {})
    api_key, key_source = resolve_api_key("qwen_asr")
    return {
        "provider": str(models.get("qwen_asr_api_provider", "dashscope") or "dashscope").strip(),
        "protocol": str(models.get("qwen_asr_api_protocol", "dashscope_multimodal") or "dashscope_multimodal").strip(),
        "model": str(models.get("qwen_asr_api_model", "qwen3-asr-flash") or "").strip(),
        "url": str(models.get("qwen_asr_api_url", "") or "").strip().rstrip("/"),
        "api_key": api_key,
        "key_source": key_source,
    }


def validate_qwen_asr_endpoint(endpoint: dict, *, require_key: bool = True) -> None:
    if endpoint.get("protocol", "dashscope_multimodal") not in {"dashscope_multimodal", "openai_transcription"}:
        raise RuntimeError("ASR API 协议无效。")
    if not str(endpoint.get("model", "")).strip():
        raise RuntimeError("Qwen ASR API 缺少模型名称。")
    validate_transport_url(str(endpoint.get("url", "")), "Qwen ASR API")
    if require_key and not str(endpoint.get("api_key", "")).strip():
        raise RuntimeError("Qwen ASR API 缺少密钥。请填写 DashScope API Key。")


def normalize_base_url(value: str) -> str:
    """Normalize the user-facing Base URL, never a concrete chat endpoint.

    Older settings occasionally contained the endpoint itself (including the
    singular ``chat/completion`` typo).  Accept those values for migration,
    while preserving a provider path such as ``/v1``.
    """
    base = str(value or "").strip().rstrip("/")
    lowered = base.lower()
    for suffix in ("/chat/completions", "/chat/completion"):
        if lowered.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            lowered = base.lower()
            break
    # A repeated version segment is never useful for the OpenAI-compatible
    # routes this application supports and otherwise produces /v1/v1/... URLs.
    while lowered.endswith("/v1/v1"):
        base = base[:-3].rstrip("/")
        lowered = base.lower()
    return base


def chat_completion_url(base_url: str) -> str:
    """Build the one canonical chat-completion URL from a Base URL."""
    base = normalize_base_url(base_url)
    return f"{base}/chat/completions" if base else ""


def models_url(base_url: str) -> str:
    """Build the OpenAI-compatible model-list URL without duplicating /v1."""
    base = normalize_base_url(base_url)
    if not base:
        return ""
    return f"{base}/models" if urlsplit(base).path.rstrip("/").lower().endswith("/v1") else f"{base}/v1/models"


def endpoint_from_settings(settings: dict, stage: str) -> dict:
    models = settings.get("models", {})
    unified_model = bool(
        settings.get("switches", {}).get("unified_glm_processing", False)
    )
    # 统一模式下，字幕校对与全文断句都使用统一模型栏的模型、地址和密钥。
    # 关闭开关后仍保留原先两套端点的自由配置能力。
    prefix = "group" if stage == "polish" and unified_model else (
        "polish" if stage == "polish" else "group"
    )
    credential_stage = "group" if stage == "polish" and unified_model else stage
    provider = str(models.get(f"{prefix}_provider", "bailian") or "bailian")
    base_url = normalize_base_url(models.get(f"{prefix}_base_url", ""))
    model = str(models.get(f"{prefix}_model", "") or "").strip()
    api_key, key_source = read_scoped_api_key(provider, base_url)
    # Preserve old installations whose Bailian key was saved before scoped
    # provider credentials existed. A custom/OpenAI-compatible endpoint must
    # not fall through to that legacy bucket.
    if not api_key and provider in {"bailian", "dashscope"}:
        api_key, key_source = resolve_api_key(credential_stage)
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "url": chat_completion_url(base_url),
        "api_key": api_key,
        "key_source": key_source,
    }


def validate_endpoint(endpoint: dict, label: str = "大模型") -> None:
    if not str(endpoint.get("model", "")).strip():
        raise RuntimeError(f"{label}缺少模型名称。请在 AI 模型与密钥中完成配置。")
    base_url = str(endpoint.get("base_url", ""))
    validate_transport_url(base_url, label)
    if not str(endpoint.get("api_key", "")).strip():
        raise RuntimeError(f"{label}缺少 API 密钥。请展开 AI 模型与密钥后填写。")


def validate_transport_url(value: str, label: str = "服务") -> None:
    """Require encrypted transport except for an explicit local loopback service."""
    base_url = str(value or "").strip()
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise RuntimeError(f"{label}的 API 地址无效。请填写 OpenAI 兼容的 HTTPS 地址。")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RuntimeError(f"{label}的 API 地址不能包含账号、密码、查询参数或片段。")
    if parsed.scheme == "http" and not _is_loopback_host(parsed.hostname):
        raise RuntimeError(f"{label}只允许 HTTPS；HTTP 仅可用于本机回环地址。")


# ------------------------------------------------------------------
# Provider-scoped API Key storage (P0-3)
# Keys belong to Provider/Endpoint (base URL), not to a concrete model.
# We store under DPAPI secrets using composite ids so that switching
# models inside the same provider keeps the key.
# ------------------------------------------------------------------

def _provider_key_id(provider: str, base_url: str) -> str:
    p = str(provider or "custom").strip().lower().replace(" ", "_")
    b = normalize_base_url(base_url or "")
    host = ""
    try:
        host = (urlsplit(b).netloc or "").lower()
    except Exception:
        host = ""
    if host:
        return f"API__{p}__{host}"
    return f"API__{p}"


def read_scoped_api_key(provider: str, base_url: str = "") -> tuple[str, str]:
    """Return only an exact provider/endpoint or same-host credential."""
    kid = _provider_key_id(provider, base_url)
    val, src = read_secret_value(kid)
    if val:
        return val, src
    base = normalize_base_url(base_url or "")
    try:
        host = (urlsplit(base).netloc or "").lower()
    except Exception:
        host = ""
    if host:
        val, src = read_secret_value(f"API__{host}")
        if val:
            return val, src
    return "", "未配置"


def read_api_key(provider: str, base_url: str = "") -> tuple[str, str]:
    """Return (key, source) preferring a provider/endpoint-specific secret.

    Ownership rule (per P0 spec):
    - Keys belong to (Provider, BaseURL/Endpoint), not to a model.
    - When a concrete provider+base is requested and a scoped secret exists
      for that exact scope (or its host), return it and DO NOT fall back to
      any legacy stage buckets. This guarantees a key saved for one provider
      is invisible when the UI asks for another provider.
    - Legacy fallback (QWEN_ASR_API_KEY etc.) is only used for the historical
      "unspecified / dashscope default" case when no scoped key is present.
    """
    # 1/2) Exact provider+endpoint or host-scoped key.
    val, src = read_scoped_api_key(provider, base_url)
    if val:
        return val, src

    # 3) Legacy fallback ONLY for the historical default case.
    # If the caller asked for a specific non-empty provider (other than the
    # historical default "dashscope"), we must NOT return a legacy key that
    # was saved for a different provider. This enforces ownership.
    p = str(provider or "").strip().lower()
    # Treat DashScope's preset alias as the historical default path. Other
    # providers must never receive a legacy global key (for example a DeepSeek
    # Base URL accidentally using DASHSCOPE_API_KEY).
    if not p or p in {"dashscope", "bailian"}:
        for legacy in (
            "QWEN_ASR_API_KEY",
            "DASHSCOPE_API_KEY",
            "2BYTEASR_DASHSCOPE_API_KEY",
            "POLISH_LLM_API_KEY",
            "GROUP_LLM_API_KEY",
        ):
            val, src = read_secret_value(legacy)
            if val:
                return val, src

    # No scoped key for the requested (provider, base), and legacy fallback
    # was not applicable or not present.
    return "", "未配置"


def save_api_key_for(provider: str, base_url: str, key: str) -> Path:
    """Persist a non-empty key under a provider/endpoint id. Blank leaves prior value."""
    payload = _read_secrets()
    payload["schema"] = 2
    k = str(key or "").strip()
    if k:
        kid = _provider_key_id(provider, base_url)
        payload[kid] = k
        # Also store by host so different preset labels for same host share the key
        b = normalize_base_url(base_url or "")
        host = ""
        try:
            host = (urlsplit(b).netloc or "").lower()
        except Exception:
            host = ""
        if host:
            payload[f"API__{host}"] = k
    return _write_encrypted_secrets(payload)


def _is_loopback_host(hostname: str | None) -> bool:
    host = str(hostname or "").strip().strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


# ------------------------------------------------------------------
# OpenAI-compatible /v1/models fetch + small process cache (P0-4)
# ------------------------------------------------------------------

# In-memory cache: key -> (list[str], timestamp)
_models_cache: dict[tuple[str, str], tuple[list[str], float]] = {}


def _cache_key(provider: str, base_url: str) -> tuple[str, str]:
    p = str(provider or "custom").strip().lower()
    b = normalize_base_url(base_url or "")
    return (p, b)


def fetch_openai_compatible_models(base_url: str, api_key: str, *, timeout: float = 12.0) -> list[str]:
    """Fetch model ids from an OpenAI-compatible endpoint.

    Tries GET {base}/v1/models with Authorization: Bearer.
    Returns a sorted unique list of ids. Raises on hard failure so caller can fallback.
    """
    import time as _time
    import requests as _requests

    base = normalize_base_url(base_url or "")
    if not base:
        raise RuntimeError("请先填写 API 地址")
    url = models_url(base)
    headers = {}
    k = str(api_key or "").strip()
    if k:
        headers["Authorization"] = f"Bearer {k}"
    # Some vendors accept without key for public listing; still send if we have one.
    resp = _requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json() if resp.content else {}
    ids: list[str] = []
    # OpenAI style: {"object":"list","data":[{"id":"..."}, ...]}
    for item in (data.get("data") or []):
        mid = None
        if isinstance(item, dict):
            mid = item.get("id") or item.get("model") or item.get("name")
        elif isinstance(item, str):
            mid = item
        if mid:
            ids.append(str(mid).strip())
    ids = sorted(set(i for i in ids if i))
    if not ids:
        # Some vendors return {"models":[{"id":...}]} or a bare list
        for item in (data.get("models") or data.get("result") or []):
            mid = None
            if isinstance(item, dict):
                mid = item.get("id") or item.get("model") or item.get("name")
            elif isinstance(item, str):
                mid = item
            if mid:
                ids.append(str(mid).strip())
        ids = sorted(set(i for i in ids if i))
    if not ids:
        raise RuntimeError("服务端未返回可用模型列表")
    # update cache
    ck = _cache_key("", base)
    _models_cache[ck] = (ids, _time.time())
    return ids


def get_cached_models(provider: str, base_url: str, *, max_age: float = 300.0) -> list[str] | None:
    """Return cached list if fresh, else None."""
    import time as _time
    ck = _cache_key(provider, base_url)
    hit = _models_cache.get(ck)
    if not hit:
        return None
    lst, ts = hit
    if (_time.time() - ts) <= max_age and lst:
        return list(lst)
    return None


def set_cached_models(provider: str, base_url: str, models: list[str]) -> None:
    import time as _time
    ck = _cache_key(provider, base_url)
    _models_cache[ck] = (list(models or []), _time.time())
