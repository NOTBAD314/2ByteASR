"""Bounded HTTP execution for snapshot-bound ASR requests only.

"ASR" here means the text-AI steps inside a recognition task (cloud
proofreading and line breaking), not a speech-recognition engine; cloud
speech engines are in cloud_api_worker.py and its engine modules.

No API retries here. The HTTPS trust policy may retry a rejected handshake.
Requests combines connect/response-header timing, so connect_ms remains unknown.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from .usage_ledger import tracked_diagnostics, dispatch


@tracked_diagnostics('request_diagnostics')
def complete(messages, *, model, api_key, url, max_tokens, temperature=0,
             timeout=(10, 120), provider="custom", base_url="", enable_thinking=False,
             response_format=None, request_diagnostics=None, cancel_check=None,
             _total_deadline=None, protocol="chat", json_schema=None, extra_body=None, thinking_protocol="auto", reasoning_profile="", **ignored):
    from .llm_adapter import LLMRequestError, extract_chat_message_text, llm_provider_capabilities
    from .asr_provider_snapshot import classify_request_error

    diag = request_diagnostics if request_diagnostics is not None else {}
    from .llm_adapter import _DIAGNOSTIC_LOCAL
    from .public_api_response import observe, message_evidence, summary
    _DIAGNOSTIC_LOCAL.value = diag
    diag.update(provider=provider, model=model, endpoint=url, stream=False)
    started = time.monotonic()
    activity_started = time.perf_counter()
    from .llm_adapter import check_send, request_deadline
    deadline = request_deadline(timeout, _total_deadline)
    check_send(cancel_check, deadline)
    from .llm_config import endpoint_requires_key, auth_headers
    if not api_key and endpoint_requires_key(dict(provider=provider, base_url=base_url or url)):
        raise LLMRequestError("HTTP Provider缺少凭据。", category="auth_config")
    if protocol == "gemini":
        from urllib.parse import urlsplit
        if urlsplit(url).hostname != "generativelanguage.googleapis.com":
            raise LLMRequestError("Gemini 原生协议需要 Google 官方端点。", category="configuration_error")
        contents, system = [], []
        for message in messages:
            text = message.get("content")
            if not isinstance(text, str):
                raise LLMRequestError("Gemini 原生字幕请求需要文本消息。", category="configuration_error")
            if message.get("role") in {"system", "developer"}:
                system.append({"text": text})
            else:
                contents.append({"role": "model" if message.get("role") == "assistant" else "user",
                                 "parts": [{"text": text}]})
        body = {"model": model, "max_tokens": max_tokens, "contents": contents}
        if system:
            body["systemInstruction"] = {"parts": system}
    elif protocol == "responses":
        body = {"model": model, "input": list(messages), "max_output_tokens": max_tokens}
        if json_schema:
            body["text"] = {"format": {"type": "json_schema", "name": "asr", "schema": json_schema, "strict": True}}
        elif response_format == {"type": "json_object"}:
            body["text"] = {"format": response_format}
    else:
        body = {"model": model, "messages": list(messages), "max_tokens": max_tokens, "temperature": temperature}
        if response_format is not None:
            body["response_format"] = response_format
    from .subtitle_request_policy import apply_thinking
    try:
        diag.update(apply_thinking(body, provider=provider, base_url=base_url or url,
            enabled=enable_thinking, protocol=thinking_protocol, extra_body=extra_body, api=protocol,
            reasoning_profile=reasoning_profile))
    except LLMRequestError as exc:
        diag.update(exc.diagnostics)
        raise
    headers = {**auth_headers(api_key), "Content-Type": "application/json"}
    if protocol == "gemini":
        del body["model"], body["max_tokens"]
        generation = body.setdefault("generationConfig", {})
        generation.update(maxOutputTokens=max_tokens, temperature=temperature)
        if response_format is not None or json_schema is not None:
            generation["responseMimeType"] = "application/json"
        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    diag["parse_status"] = "not_run"
    dashscope_search=bool(provider=='bailian' and (extra_body or {}).get('enable_search'))
    if dashscope_search:
        from urllib.parse import urlsplit,urlunsplit
        endpoint=urlsplit(url)
        suffix='/compatible-mode/v1/chat/completions'
        if (endpoint.scheme!='https' or not (endpoint.hostname or '').endswith('.aliyuncs.com')
                or not endpoint.path.endswith(suffix) or protocol=='responses'):
            raise LLMRequestError('该端点未验证可返回检索来源的百炼协议。',category='unsupported_search')
        # Source metadata is only supported by the official DashScope API,
        # not its Chat Completions compatibility endpoint. Same host/account,
        # same model and the same bounded HTTP transport own this request.
        url=urlunsplit(endpoint._replace(path=endpoint.path[:-len(suffix)]+
            '/api/v1/services/aigc/text-generation/generation'))
        parameters={k:v for k,v in body.items() if k not in {'model','messages'}}
        parameters.update(enable_search=True,result_format='message',search_options={
            'forced_search':True,'search_strategy':'turbo','enable_source':True})
        body={'model':model,'input':{'messages':list(messages)},'parameters':parameters}
        diag['search_protocol']='dashscope_with_sources'
    done = threading.Event()
    stop = threading.Event()
    state = {}

    def read_response():
        response = None
        try:
            if stop.is_set():
                return
            observe(diag, 'request_started', {})
            dispatch(diag)
            from .network_policy import post
            from .http_pools import check_admission
            def active():
                if stop.is_set():
                    raise LLMRequestError("HTTP 请求已取消。", category="cancelled")
                check_send(cancel_check, deadline)
            with check_admission(active):
                active()
                response = post(url, headers=headers, json=body, timeout=timeout, stream=True,
                                allow_redirects=False)
            state["response"] = response
            diag["http_status"] = response.status_code
            response_headers = response.headers
            # Request IDs are metadata; do not accept arbitrary server content.
            request_id = response_headers.get("x-request-id") or response_headers.get("request-id")
            if request_id:
                import re
                diag["http_request_id"] = request_id[:160] if re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", request_id) else "[redacted]"
            diag["headers_received_ms"] = round((time.perf_counter()-activity_started)*1000, 3)
            chunks=[]
            length=0
            for chunk in response.iter_content(chunk_size=8192):
                if stop.is_set():
                    return
                if not chunk:
                    continue
                now=round((time.perf_counter()-activity_started)*1000, 3)
                if diag.get("first_activity_ms") is None:
                    diag["first_activity_ms"] = now
                if chunk.strip() and diag.get("first_body_byte_ms") is None:
                    diag["first_body_byte_ms"] = now
                diag["last_activity_ms"] = now
                observe(diag, 'transport', {'bytes':len(chunk)})
                chunks.append(chunk)
                length += len(chunk)
                if length > 4*1024*1024:
                    raise LLMRequestError("HTTP响应超过ASR响应上限。", category="format_mismatch")
            state["body"] = b"".join(chunks)
        except BaseException as exc:
            state["error"] = exc
        finally:
            try:
                if response is not None:response.close()
            except Exception as exc:
                # Cleanup must never suppress completion or replace the
                # original transport error/complete response body.
                diag['transport_cleanup_error']=type(exc).__name__
            finally:
                done.set()

    from contextvars import copy_context
    worker=threading.Thread(target=copy_context().run, args=(read_response,), name="asr-http-request", daemon=True)
    worker.start()
    while not done.wait(.02):
        cancelled=bool(cancel_check and cancel_check())
        if cancelled or time.monotonic() >= deadline:
            stop.set()
            response=state.get("response")
            if response is not None:
                # Interrupt a blocking socket read before Response.close can wait
                # on its buffered reader. No unrelated process/session is touched.
                try:
                    sock=response.raw._fp.fp.raw._sock
                    sock.shutdown(socket.SHUT_RDWR)
                except (AttributeError, OSError):
                    pass
            worker.join(.2)
            diag["transport_cleanup_pending"] = worker.is_alive()
            raise LLMRequestError("HTTP请求已取消。" if cancelled else "HTTP请求总时限已到。",
                                  category="cancelled" if cancelled else "total_timeout")
    if "error" in state:
        exc=state["error"]
        if isinstance(exc, LLMRequestError):
            raise exc
        category=classify_request_error(exc)
        if category == "tls_error":
            trust = getattr(exc, "diagnostics", {}) or {}
            diag.update(tls_reason=getattr(exc, "category", "tls_certificate"),
                        tls_diagnostic_id=trust.get("request_id"),
                        tls_action="检查系统时间、代理根证书及 CA 文件配置，修复后仅重试失败批次。")
            raise LLMRequestError("HTTPS 证书校验失败。"+diag["tls_action"], category=category,
                                  diagnostics=diag) from exc
        # urllib3 can wrap its socket read timeout in requests.ConnectionError.
        if category=="connection_error" and "read timed out" in str(exc).lower():
            category="read_idle_timeout"
        raise LLMRequestError("HTTP传输失败："+category, category=category) from exc
    raw=state.get("body",b"")
    diag["http_body_bytes"] = len(raw)
    status=diag.get("http_status")
    if status is not None and status >= 400:
        category="rate_limited" if status==429 else "quota_exhausted" if status==402 else "server_error" if status>=500 else "auth_error" if status in (401,403) else "configuration_error"
        try:
            packet = json.loads(raw)
            if isinstance(packet, dict) and isinstance(packet.get('usage'), dict):
                diag['raw_usage'] = packet['usage']
            error = packet.get('error', {})
            if isinstance(error, dict):
                from .provider_diagnostics import redact_diagnostics
                diag['provider_error'] = redact_diagnostics({key: error.get(key) for key in ('code', 'type', 'param', 'message')})
            code = str(error.get('code') or error.get('type') or '').casefold() if isinstance(error, dict) else ''
        except (ValueError, UnicodeError, AttributeError):
            error = {}
            code = ''
        if code in {'model_not_found','model_not_supported','unsupported_model'}:
            category = 'model_not_supported'
        elif code in {'unsupported_parameter','unsupported_parameters'}:
            category = 'unsupported_parameters'
        elif code in {'content_policy_violation','content_filter','provider_refusal'}:
            category = 'provider_refusal'
        elif code in {'insufficient_quota','billing_hard_limit_reached','quota_exceeded'}:
            category = 'quota_exhausted'
        if isinstance(error, dict):
            parameter = str(error.get('param') or error.get('parameter') or '')
            if parameter in {'thinking','enable_thinking','reasoning','reasoning_effort','max_tokens','max_output_tokens','max_completion_tokens'}:
                diag['rejected_parameter'] = parameter
                if parameter.startswith('max_'):diag['output_budget_compatibility'] = 'request_rejected'
        from .reasoning_adapter import rejected_reasoning
        from .endpoint_limits import context_overflow
        if context_overflow(status, error):
            category = 'request_too_large'
        elif rejected_reasoning(status, error, diag):
            diag["thinking_compatibility"] = "request_rejected"
            category = "reasoning_parameter_incompatible"
        diag["parse_status"] = "http_rejected"
        raise LLMRequestError(f"HTTP {status}：{category}", category=category, response=state.get("response"), diagnostics=diag)

    if not raw.strip():
        raise LLMRequestError("HTTP响应为空。", category="empty_response")
    from . import response_json
    try:
        payload = response_json.loads(raw)
    except response_json.AmbiguousResponse as exc:
        raise LLMRequestError(str(exc), category='ambiguous_response') from exc
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise LLMRequestError("HTTP响应不是合法JSON。", category="parse_failure") from exc
    if protocol == "gemini":
        from .api_usage import normalize_usage
        from .reasoning_adapter import observe_reasoning
        usage = payload.get("usageMetadata")
        diag["raw_usage"] = usage
        reported = normalize_usage(usage) or {}
        candidates = payload.get("candidates") or [{}]
        candidate = candidates[0]
        parts = candidate.get("content", {}).get("parts", [])
        finish = candidate.get("finishReason")
        diag.update(usage=reported, reasoning_tokens=reported.get("reasoning_tokens"),
                    prompt_tokens=reported.get("input_tokens"), completion_tokens=reported.get("output_tokens"),
                    reasoning_content_present=any(part.get("thought") is True for part in parts),
                    finish_reason=finish)
        observe_reasoning(diag)
        if finish == "MAX_TOKENS":
            raise LLMRequestError("Gemini 正文达到输出上限。", category="structured_output_truncated", diagnostics=diag)
        answer = "".join(part.get("text", "") for part in parts if part.get("thought") is not True)
        if not answer.strip():
            raise LLMRequestError("Gemini 没有返回可用正文。", category="empty_content", diagnostics=diag)
        return answer
    if isinstance(payload.get('model'), str):
        diag['response_model'] = payload['model'][:160]
    if isinstance(payload.get('usage'),dict):
        diag['raw_usage'] = payload['usage']
        for key in ('prompt_tokens','completion_tokens','total_tokens'):diag[key]=payload['usage'].get(key)
        details=payload['usage'].get('completion_tokens_details') or {}
        if isinstance(details,dict):diag['reasoning_tokens']=details.get('reasoning_tokens')
        diag['reported_usage']=[{k:v for k,v in payload['usage'].items()
            if isinstance(v,(int,float)) and not isinstance(v,bool)}]
        from .api_usage import normalize_usage
        diag['usage']=normalize_usage(payload['usage'])
        diag['reasoning_tokens']=(diag['usage'] or {}).get('reasoning_tokens')
    if dashscope_search:
        output=payload.get('output',{})
        urls=[row['url'] for row in output.get('search_info',{}).get('search_results',[])
              if isinstance(row,dict) and str(row.get('url','')).startswith('https://')]
        diag['search_evidence']=([{'tool':'dashscope_web_search','urls':list(dict.fromkeys(urls))}] if urls else [])
        payload=output
    try:
        if protocol=="responses":
            from .provider_stream import responses_final, StreamProtocolError
            try:content = responses_final(payload, diag)
            except StreamProtocolError as exc:
                raise LLMRequestError(str(exc), category=exc.category, diagnostics=diag) from exc
            finally:
                from .reasoning_adapter import observe_reasoning
                observe_reasoning(diag)
        else:
            choice=payload["choices"][0]
            if ignored.get('native_reply') is None and diag.get('stage') not in ('bunny_chat', 'huazi'):
                message_evidence(payload, diag, api_key=api_key)
            else:
                diag['response_model'] = payload.get('model')
            message = choice.get("message") or {}
            from .reasoning_adapter import has_reasoning
            diag.update(finish_reason=choice.get("finish_reason"),
                body_empty=not bool(str(message.get("content") or "").strip()),
                reasoning_content_present=has_reasoning(message),
                reasoning_tokens_status="provided" if diag.get("reasoning_tokens") is not None else "unknown")
            from .subtitle_request_policy import observe_response_policy
            observe_response_policy(diag)
            if choice.get('finish_reason') == 'content_filter'  or choice.get('message', {}).get('refusal'):
                raise LLMRequestError("服务商明确拒绝此请求。", category="provider_refusal")
            if choice.get("finish_reason") in {"length", "max_tokens"}:
                diag['parse_status']='truncated'
                before_answer=not str(choice.get('message',{}).get('content') or '').strip()
                category='structured_output_truncated_before_answer' if before_answer else 'structured_output_truncated'
                # Preserve the actionable error so the caller's bounded
                # batch splitter can run; the transport itself never retries.
                raise LLMRequestError("HTTP正文因长度限制被截断。",category=category, diagnostics=diag)
            native = ignored.get("native_reply")
            if native is not None and message.get("reasoning_content"):
                native['reasoning_content'] = message['reasoning_content']
            if native is not None and message.get("tool_calls"):
                # Ephemeral per-question state, never put reasoning in receipts or the saved chat.
                native.update({key: message[key] for key in ("content", "tool_calls", "reasoning_content")
                               if key in message})
                content = "[tool_calls]"
            elif ignored.get("strict_answer"):
                from .strict_tool_output import arguments
                content = arguments(message)
            else:
                content=extract_chat_message_text(choice["message"], prefer_structured=native is None)
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMRequestError("HTTP响应缺少正文结构。", category="format_mismatch") from exc
    diag["raw_response_length"]=len(content)
    if protocol=="responses":diag.update(summary(diag))
    diag["timing_observation"] = "first_activity_is_http_body_byte; connect_and_model_ttft_unavailable_nonstreaming"
    if not content.strip():
        category = "reasoning_only" if diag.get("reasoning_content_present") else "empty_response"
        diag["parse_status"] = category
        raise LLMRequestError("HTTP最终正文为空。", category=category, diagnostics=diag)
    diag["parse_status"] = "body_received"
    return content
