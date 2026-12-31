"""Limit paired caption retries to positively identified local chat services."""
from .adaptive_chunks import SubtitleFormatIsolation


def local_caption_endpoint(snapshot):
    """Require both configured and effective URLs to be the same keyless loopback service."""
    from .llm_config import chat_completion_url, endpoint_requires_key
    from urllib.parse import urlsplit

    if getattr(snapshot, "kind", "") != "http" or getattr(snapshot, "transport", "") != "openai_compatible":
        return False
    endpoint = snapshot.endpoint()
    url, base = endpoint.get("url"), endpoint.get("base_url")
    if not url or not base or endpoint.get("api_key"):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
        if (parts.scheme not in {"http", "https"} or parts.username or parts.password
                or parts.query or parts.fragment or chat_completion_url(base) != url
                or endpoint_requires_key(endpoint) or endpoint_requires_key(dict(endpoint, base_url=""))):
            return False
    except (TypeError, ValueError):
        return False
    # Runtime profiles annotate *every* off-catalog address with relay_stream,
    # including LM Studio and Ollama. Only their direct local chat routes (no
    # remote model prefix or proxy subpath) get an extra pair of local calls.
    name = str(endpoint.get("model") or "").strip().casefold()
    if not name or any(marker in name for marker in ("cloud", "remote", "://", "openrouter", "proxy")):
        return False
    if any(s in parts.path.lower() for s in ("proxy", "relay", "gateway", "redirect", "%", "..")):
        return False
    if "relay_stream" in endpoint or endpoint.get("provider") not in {"lmstudio", "ollama"}:
        return (parts.path == "/v1/chat/completions" and port in {1234, 11434}
                and (name.startswith(("qwen/", "qwen3", "qwen-"))
                     or endpoint.get("provider") in {"lmstudio", "ollama"}))
    return parts.path.endswith("/v1/chat/completions") and port is not None


class LocalGroupingIsolation(SubtitleFormatIsolation):
    """Reserve a pair together only on an explicitly keyless, local chat endpoint."""

    categories = SubtitleFormatIsolation.categories | {"request_too_large", "payload_too_large", "transport_length"}

    @classmethod
    def for_batch(cls, snapshot, count):
        if count <= 1 or not local_caption_endpoint(snapshot):
            return None
        return cls(count)
