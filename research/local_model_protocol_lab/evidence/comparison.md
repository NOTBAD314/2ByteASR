| 情境 | 入口 | 修前 | 修後 |
|---|---|---|---|
| `lmstudio_plain_text_refusal` | 工作台斷句 | 4 POST，採用 0、失敗 4 | 2 POST，採用 4、失敗 0 |
| `lmstudio_plain_text_refusal` | 識別斷句（4 批） | 8 POST，採用 40、失敗 0 | 5 POST，採用 40、失敗 0 |
| `vllm_top_level_format_refusal` | 工作台斷句 | 4 POST，採用 0、失敗 4 | 2 POST，採用 4、失敗 0 |
| `vllm_top_level_format_refusal` | 校對 | 1 POST，採用 0、失敗 4 | 2 POST，採用 4、失敗 0 |
| `vllm_top_level_format_refusal` | 識別斷句（4 批） | 4 POST，採用 0、失敗 40 | 5 POST，採用 40、失敗 0 |
| `one_model_refuses_json` | 工作台斷句 | 4 POST，採用 0、失敗 4 | 2 POST，採用 4、失敗 0 |
| `one_model_refuses_stream_options` | 校對 | 1 POST，採用 0、失敗 4 | 2 POST，採用 4、失敗 0 |
| `one_model_refuses_stream_options` | 識別斷句（4 批） | 2 POST，採用 0、失敗 0；誤報使用者取消 | 6 POST，採用 40、失敗 0 |
| `think_tag_draft_only` | 工作台斷句 | 1 POST，採用 4、失敗 0；採用不完整結果 | 4 POST，採用 0、失敗 4 |
| `think_tag_draft_only` | 校對 | 10 POST，採用 0、失敗 4 | 2 POST，採用 0、失敗 4 |
| `think_tag_never_closed` | 工作台斷句 | 1 POST，採用 4、失敗 0；採用不完整結果 | 4 POST，採用 0、失敗 4 |
| `think_tag_never_closed` | 校對 | 10 POST，採用 0、失敗 4 | 2 POST，採用 0、失敗 4 |
| `think_tag_draft_then_answer` | 工作台斷句 | 4 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `think_tag_draft_then_answer` | 校對 | 10 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `think_tag_draft_then_answer` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；重送已完整回答的 10 句、丟掉完整回答 | 4 POST，採用 40、失敗 0 |
| `think_tag_words_then_answer` | 校對 | 10 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `think_tag_words_then_answer` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；重送已完整回答的 10 句、丟掉完整回答 | 4 POST，採用 40、失敗 0 |
| `think_tag_empty_then_answer` | 校對 | 10 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `think_tag_empty_then_answer` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；重送已完整回答的 10 句、丟掉完整回答 | 4 POST，採用 40、失敗 0 |
| `think_tag_end_only` | 工作台斷句 | 4 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `think_tag_end_only` | 校對 | 10 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `think_tag_end_only` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；重送已完整回答的 10 句、丟掉完整回答 | 4 POST，採用 40、失敗 0 |
| `stream_ignored_max_tokens` | 校對 | 2 POST，採用 0、失敗 4 | 13 POST，採用 0、失敗 4 |
| `stream_without_done` | 校對 | 13 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `stream_without_done` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；重送已完整回答的 5 句、丟掉完整回答 | 4 POST，採用 40、失敗 0 |
| `stream_without_final_blank` | 校對 | 13 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 1 POST，採用 4、失敗 0 |
| `stream_without_final_blank` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；重送已完整回答的 5 句、丟掉完整回答 | 4 POST，採用 40、失敗 0 |
| `stream_error_event` | 工作台斷句 | 4 POST，採用 0、失敗 4；錯誤訊息含字幕 | 4 POST，採用 0、失敗 4 |
| `busy_for_six_seconds` | 工作台斷句 | 4 POST，採用 4、失敗 0 | 2 POST，採用 4、失敗 0 |
| `lmstudio_model_missing` | 工作台斷句 | 4 POST，採用 0、失敗 4 | 1 POST，採用 0、失敗 4 |
| `lmstudio_model_missing` | 識別斷句（4 批） | 1 POST，採用 0、失敗 0；誤報使用者取消 | 1 POST，採用 0、失敗 40 |
| `ollama_model_missing` | 工作台斷句 | 4 POST，採用 0、失敗 4 | 1 POST，採用 0、失敗 4 |
| `ollama_model_missing` | 識別斷句（4 批） | 2 POST，採用 0、失敗 0；誤報使用者取消 | 1 POST，採用 0、失敗 40 |
| `lmstudio_nothing_loaded` | 工作台斷句 | 4 POST，採用 0、失敗 4 | 1 POST，採用 0、失敗 4 |
| `lmstudio_nothing_loaded` | 識別斷句（4 批） | 2 POST，採用 0、失敗 0；誤報使用者取消 | 1 POST，採用 0、失敗 40 |
| `lmstudio_context_overflow` | 校對 | 1 POST，採用 0、失敗 4 | 7 POST，採用 4、失敗 0 |
| `lmstudio_context_overflow` | 識別斷句（4 批） | 1 POST，採用 0、失敗 0；誤報使用者取消 | 13 POST，採用 0、失敗 40 |
| `context_holds_five_lines` | 識別斷句（4 批） | 1 POST，採用 0、失敗 0；誤報使用者取消 | 12 POST，採用 40、失敗 0 |
| `context_holds_nothing` | 校對 | 1 POST，採用 0、失敗 4 | 3 POST，採用 0、失敗 4 |
| `context_holds_nothing` | 識別斷句（4 批） | 2 POST，採用 0、失敗 0；誤報使用者取消 | 13 POST，採用 0、失敗 40 |
| `refusal_repeats_caption` | 工作台斷句 | 4 POST，採用 0、失敗 4；錯誤訊息含字幕 | 4 POST，採用 0、失敗 4 |
| `refusal_repeats_caption` | 校對 | 1 POST，採用 0、失敗 4；錯誤訊息含字幕 | 1 POST，採用 0、失敗 4 |
| `refusal_repeats_caption` | 識別斷句（4 批） | 1 POST，採用 0、失敗 0；誤報使用者取消、錯誤訊息含字幕 | 2 POST，採用 0、失敗 40 |
| `crash_repeats_caption` | 工作台斷句 | 4 POST，採用 0、失敗 4；錯誤訊息含字幕 | 4 POST，採用 0、失敗 4 |
| `crash_repeats_caption` | 校對 | 2 POST，採用 0、失敗 4；錯誤訊息含字幕 | 2 POST，採用 0、失敗 4 |
| `crash_repeats_caption` | 識別斷句（4 批） | 5 POST，採用 0、失敗 40；錯誤訊息含字幕 | 5 POST，採用 0、失敗 40 |
| `one_batch_model_missing` | 工作台斷句 | 4 POST，採用 2、失敗 2 | 1 POST，採用 0、失敗 4 |
| `one_batch_model_missing` | 識別斷句（4 批） | 4 POST，採用 0、失敗 0；丟掉完整回答、誤報使用者取消 | 4 POST，採用 30、失敗 10 |
| `one_batch_too_long` | 校對 | 1 POST，採用 0、失敗 4 | 3 POST，採用 0、失敗 4 |
| `one_batch_too_long` | 識別斷句（4 批） | 4 POST，採用 0、失敗 0；丟掉完整回答、誤報使用者取消 | 7 POST，採用 30、失敗 10 |
| `one_batch_model_missing` | 工作台斷句（4 批） | 7 POST，採用 7、失敗 1 | 1 POST，採用 0、失敗 8 |
| `one_batch_model_missing` | 校對（4 批） | 4 POST，採用 0、失敗 0；丟掉完整回答、誤報使用者取消 | 4 POST，採用 3、失敗 1 |
| `one_batch_too_long` | 校對（4 批） | 4 POST，採用 0、失敗 0；丟掉完整回答、誤報使用者取消 | 4 POST，採用 3、失敗 1 |
| `lmstudio_model_missing` | 工作台斷句（4 批） | 8 POST，採用 0、失敗 8 | 1 POST，採用 0、失敗 8 |
| `stream_without_done` | 校對（4 批） | 16 POST，採用 0、失敗 4；重送已完整回答的 4 句、丟掉完整回答 | 4 POST，採用 4、失敗 0 |

其餘 137 列修前修後相同。

