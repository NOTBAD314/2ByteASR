# 最小失敗紀錄

基線 `d0267256`，由 `replay.py --trace` 產生。每節是一次執行：送了哪些 POST、服務回了什麼、最後結果。字幕是合成的。預熱與佇列兩項沒有列在這裡，見 `tests/` 的第 7、15 節。

## `one_batch_model_missing` × 識別斷句（4 批）

結果：4 POST，採用 0、失敗 0；丟掉完整回答、誤報使用者取消；狀態 `raised`，類別 `CancelledError`，訊息「断句任务已取消。」

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | 1…10 | 是 | json_object | 404 |  |
| 2 | 0.0 | 11…20 | 是 | json_object | 200 | 是 |
| 3 | 0.0 | 21…30 | 是 | json_object | 200 | 是 |
| 4 | 0.01 | 31…40 | 是 | json_object | 200 | 是 |

第 1 個 POST 收到的內容（開頭）：

```text
{"error": "Model \"qwen3.5-9b\" was unloaded."}
```


## `one_batch_too_long` × 校對（4 批）

結果：4 POST，採用 0、失敗 0；丟掉完整回答、誤報使用者取消；狀態 `raised`，類別 `CancelledError`，訊息「校对任务已取消。」

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | [2] | 是 | json_object | 200 | 是 |
| 2 | 0.01 | [4] | 是 | json_object | 200 | 是 |
| 3 | 0.01 | [3] | 是 | json_object | 200 | 是 |
| 4 | 0.02 | [1] | 是 | json_object | 400 |  |

第 4 個 POST 收到的內容（開頭）：

```text
{"error": {"message": "This model's maximum context length is 4096 tokens. However, you requested 5239 tokens", "type": "invalid_request_error", "param": null, "code": null}}
```


## `think_tag_draft_only` × 工作台斷句

結果：1 POST，採用 4、失敗 0；採用不完整結果；狀態 `completed`，類別 `-`

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | ['c1', 'c2', 'c3', 'c4'] | 否 | json_object | 200 |  |

第 1 個 POST 收到的內容（開頭）：

```text
{"id": "chatcmpl-1", "object": "chat.completion", "model": "qwen3.5-9b", "choices": [{"index": 0, "message": {"role": "assistant", "content": "<think>\n我先写个草稿：{\"results\": [{\"cue_id\": \"c1\", \"action\": \"split\", \"break_after\": []}, {\"cue_id\": \"c2\", \"action\": \"split\", \"break_after\": []}, {\"cue_id\": \"c3\", \"action\": \"split\", \"break_after\": []}, {\"cue_id\": \"c4\", \"action\": \"split\", \"break_after\": []}]}\n不对，要重新想。\n</think>\n\n"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}}
```


## `think_tag_empty_then_answer` × 校對

結果：10 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答；狀態 `completed`，類別 `structured_json_parse_error`

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | [1, 2, 3, 4] | 是 | json_object | 200 |  |
| 2 | 1.06 | [1, 2, 3, 4] | 是 | json_object | 200 |  |
| 3 | 1.11 | [1, 2] | 是 | json_object | 200 |  |
| 4 | 1.19 | [3, 4] | 是 | json_object | 200 |  |
| 5 | 1.26 | [1, 2] | 是 | json_object | 200 |  |
| 6 | 1.32 | [3, 4] | 是 | json_object | 200 |  |
| 7 | 1.38 | [1, 2] | 是 | json_object | 200 |  |
| 8 | 1.43 | [3, 4] | 是 | json_object | 200 |  |
| 9 | 1.49 | [1, 2] | 是 | json_object | 200 |  |
| 10 | 1.56 | [3, 4] | 是 | json_object | 200 |  |

第 1 個 POST 收到的內容（開頭）：

```text
data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": "<think>\n\n</think>\n\n{\"che"}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": "cked_ids\": [1, 2, 3, 4],"}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": " \"suspect_results\": [], "}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": "\"new_suspects\": [
```


## `stream_without_done` × 校對

結果：13 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答；狀態 `completed`，類別 `structured_output_truncated`

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | [1, 2, 3, 4] | 是 | json_object | 200 |  |
| 2 | 0.1 | [1, 2] | 是 | json_object | 200 |  |
| 3 | 0.18 | [1] | 是 | json_object | 200 |  |
| 4 | 0.28 | [2] | 是 | json_object | 200 |  |
| 5 | 0.38 | [3, 4] | 是 | json_object | 200 |  |
| 6 | 0.48 | [3] | 是 | json_object | 200 |  |
| 7 | 0.56 | [4] | 是 | json_object | 200 |  |
| 8 | 0.69 | [1, 2] | 是 | json_object | 200 |  |
| 9 | 0.84 | [3, 4] | 是 | json_object | 200 |  |
| 10 | 0.99 | [1, 2] | 是 | json_object | 200 |  |
| 11 | 1.08 | [3, 4] | 是 | json_object | 200 |  |
| 12 | 1.17 | [1, 2] | 是 | json_object | 200 |  |
| 13 | 1.25 | [3, 4] | 是 | json_object | 200 |  |

第 1 個 POST 收到的內容（開頭）：

```text
data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": "{\"checked_ids\": [1, 2, 3"}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": ", 4], \"suspect_results\":"}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": " [], \"new_suspects\": [],"}, "finish_reason": null}]}

data: {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "qwen3.5-9b", "choices": [{"index": 0, "delta": {"content": " \"cues\": [{\"id\":
```


## `unavailable_always` × 工作台斷句

結果：4 POST，採用 0、失敗 4；狀態 `failed`，類別 `server_error`，訊息「HTTP 503：server_error」

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | ['c1', 'c2', 'c3', 'c4'] | 否 | json_object | 503 |  |
| 2 | 0.13 | ['c1', 'c2', 'c3', 'c4'] | 否 | json_object | 503 |  |
| 3 | 0.21 | ['c1', 'c2'] | 否 | json_object | 503 |  |
| 4 | 0.32 | ['c3', 'c4'] | 否 | json_object | 503 |  |

第 1 個 POST 收到的內容（開頭）：

```text
{"error": {"message": "server busy, please try again.  maximum pending requests exceeded", "type": "api_error", "param": null, "code": null}}
```


## `lmstudio_model_missing` × 工作台斷句（4 批）

結果：8 POST，採用 0、失敗 8；狀態 `failed`，類別 `configuration_error`，訊息「HTTP 404：configuration_error」

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | ['c1', 'c2'] | 否 | json_object | 404 |  |
| 2 | 0.1 | ['c1', 'c2'] | 否 | json_object | 404 |  |
| 3 | 0.19 | ['c1'] | 否 | json_object | 404 |  |
| 4 | 0.26 | ['c2'] | 否 | json_object | 404 |  |
| 5 | 0.38 | ['c3', 'c4'] | 否 | json_object | 404 |  |
| 6 | 0.45 | ['c3', 'c4'] | 否 | json_object | 404 |  |
| 7 | 0.53 | ['c5', 'c6'] | 否 | json_object | 404 |  |
| 8 | 0.59 | ['c7', 'c8'] | 否 | json_object | 404 |  |

第 1 個 POST 收到的內容（開頭）：

```text
{"error": "Model \"qwen3.5-9b\" not found. Load it first with `lms load`."}
```


## `vllm_top_level_format_refusal` × 工作台斷句

結果：4 POST，採用 0、失敗 4；狀態 `failed`，類別 `configuration_error`，訊息「HTTP 400：configuration_error」

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | ['c1', 'c2', 'c3', 'c4'] | 否 | json_object | 400 |  |
| 2 | 0.11 | ['c1', 'c2', 'c3', 'c4'] | 否 | json_object | 400 |  |
| 3 | 0.15 | ['c1', 'c2'] | 否 | json_object | 400 |  |
| 4 | 0.18 | ['c3', 'c4'] | 否 | json_object | 400 |  |

第 1 個 POST 收到的內容（開頭）：

```text
{"object": "error", "message": "response_format is not supported: guided decoding backend is disabled", "type": "BadRequestError", "param": null, "code": 400}
```


## `refusal_repeats_caption` × 校對

結果：1 POST，採用 0、失敗 4；錯誤訊息含字幕；狀態 `completed`，類別 `request_rejected`

| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |
|--:|--:|---|---|---|---|---|
| 1 | 0.0 | [1, 2, 3, 4] | 是 | json_object | 400 |  |

第 1 個 POST 收到的內容（開頭）：

```text
{"error": {"message": "failed to render chat template near: 今天先把蓝莓蛋糕放进烤箱\",\"text_revision\":\"1ac6ccb2dab564598d873c8fe7fbc", "type": "invalid_request_error", "param": null, "code": null}}
```


