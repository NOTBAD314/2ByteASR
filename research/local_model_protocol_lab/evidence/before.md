| 情境 | 入口 | POST | 採用 | 失敗 | 失敗類別 | 熔斷 | 秒 | 問題 |
|---|---|--:|--:|--:|---|---|--:|---|
| `healthy` | 工作台斷句 | 1 | 4 | 0 |  |  | 4.7 |  |
| `healthy` | 校對 | 1 | 4 | 0 |  |  | 1.6 |  |
| `healthy` | 識別斷句（4 批） | 4 | 40 | 0 |  |  | 5.8 |  |
| `lmstudio_plain_text_refusal` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 4.9 |  |
| `lmstudio_plain_text_refusal` | 校對 | 2 | 4 | 0 |  |  | 1.7 |  |
| `lmstudio_plain_text_refusal` | 識別斷句（4 批） | 8 | 40 | 0 |  |  | 6.2 |  |
| `format_refusal_in_object` | 工作台斷句 | 2 | 4 | 0 |  |  | 4.8 |  |
| `format_refusal_in_object` | 校對 | 2 | 4 | 0 |  |  | 1.8 |  |
| `format_refusal_in_object` | 識別斷句（4 批） | 5 | 40 | 0 |  |  | 2.0 |  |
| `vllm_top_level_format_refusal` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 4.2 |  |
| `vllm_top_level_format_refusal` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.7 |  |
| `vllm_top_level_format_refusal` | 識別斷句（4 批） | 4 | 0 | 40 |  |  | 2.0 |  |
| `one_model_refuses_json` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 4.2 |  |
| `one_model_refuses_json` | 校對 | 2 | 4 | 0 |  |  | 0.7 |  |
| `one_model_refuses_json` | 識別斷句（4 批） | 8 | 40 | 0 |  |  | 1.9 |  |
| `one_model_refuses_stream_options` | 工作台斷句 | 1 | 4 | 0 |  |  | 3.9 |  |
| `one_model_refuses_stream_options` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.7 |  |
| `one_model_refuses_stream_options` | 識別斷句（4 批） | 2 | 0 | 0 | CancelledError |  | 0.8 | 誤報使用者取消 |
| `reasoning_content_only` | 工作台斷句 | 4 | 0 | 4 | reasoning_only | 4 counted, paused | 0.4 |  |
| `reasoning_content_only` | 校對 | 2 | 0 | 4 | reasoning_only | 2 counted | 1.6 |  |
| `reasoning_content_only` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.0 |  |
| `reasoning_field_only` | 工作台斷句 | 4 | 0 | 4 | reasoning_only | 4 counted, paused | 0.2 |  |
| `reasoning_field_only` | 校對 | 2 | 0 | 4 | reasoning_only | 2 counted | 1.5 |  |
| `reasoning_field_only` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 1.8 |  |
| `reasoning_until_the_limit` | 工作台斷句 | 5 | 0 | 4 | incomplete_response |  | 0.2 |  |
| `reasoning_until_the_limit` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.6 |  |
| `reasoning_until_the_limit` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.5 |  |
| `think_tag_draft_only` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.2 | 採用不完整結果 |
| `think_tag_draft_only` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.6 |  |
| `think_tag_draft_only` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.8 |  |
| `think_tag_never_closed` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 | 採用不完整結果 |
| `think_tag_never_closed` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.6 |  |
| `think_tag_never_closed` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.9 |  |
| `think_tag_draft_then_answer` | 工作台斷句 | 4 | 0 | 4 | ambiguous_response |  | 0.2 | 重送已完整回答的 4 句、丟掉完整回答 |
| `think_tag_draft_then_answer` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.6 | 重送已完整回答的 4 句、丟掉完整回答 |
| `think_tag_draft_then_answer` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.9 | 重送已完整回答的 10 句、丟掉完整回答 |
| `think_tag_words_then_answer` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `think_tag_words_then_answer` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.6 | 重送已完整回答的 4 句、丟掉完整回答 |
| `think_tag_words_then_answer` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.8 | 重送已完整回答的 10 句、丟掉完整回答 |
| `think_tag_empty_then_answer` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `think_tag_empty_then_answer` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.6 | 重送已完整回答的 4 句、丟掉完整回答 |
| `think_tag_empty_then_answer` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.9 | 重送已完整回答的 10 句、丟掉完整回答 |
| `think_tag_end_only` | 工作台斷句 | 4 | 0 | 4 | ambiguous_response |  | 0.3 | 重送已完整回答的 4 句、丟掉完整回答 |
| `think_tag_end_only` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.6 | 重送已完整回答的 4 句、丟掉完整回答 |
| `think_tag_end_only` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.8 | 重送已完整回答的 10 句、丟掉完整回答 |
| `thinking_too_long_for_a_probe` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `thinking_too_long_for_a_probe` | 校對 | 1 | 4 | 0 |  |  | 0.1 |  |
| `thinking_too_long_for_a_probe` | 識別斷句（4 批） | 4 | 40 | 0 |  |  | 1.1 |  |
| `first_lines_only_reasoning` | 工作台斷句 | 4 | 2 | 2 | reasoning_only |  | 0.3 |  |
| `first_lines_only_reasoning` | 校對 | 2 | 0 | 4 | reasoning_only | 2 counted | 1.2 |  |
| `first_lines_only_reasoning` | 識別斷句（4 批） | 5 | 30 | 10 |  | 2 counted | 2.4 |  |
| `stream_ignored` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `stream_ignored` | 校對 | 1 | 4 | 0 |  |  | 0.2 |  |
| `stream_ignored` | 識別斷句（4 批） | 4 | 40 | 0 |  |  | 1.3 |  |
| `stream_ignored_reasoning_only` | 工作台斷句 | 4 | 0 | 4 | reasoning_only | 4 counted, paused | 0.2 |  |
| `stream_ignored_reasoning_only` | 校對 | 2 | 0 | 4 | provider_no_body | 2 counted | 1.2 |  |
| `stream_ignored_reasoning_only` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.2 |  |
| `stream_ignored_max_tokens` | 工作台斷句 | 5 | 0 | 4 | incomplete_response |  | 0.2 |  |
| `stream_ignored_max_tokens` | 校對 | 2 | 0 | 4 | provider_terminal_error | 2 counted | 1.2 |  |
| `stream_ignored_max_tokens` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.2 |  |
| `stream_ignored_length` | 工作台斷句 | 5 | 0 | 4 | incomplete_response |  | 0.4 |  |
| `stream_ignored_length` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.9 |  |
| `stream_ignored_length` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 2.2 |  |
| `stream_ignored_null_finish` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `stream_ignored_null_finish` | 校對 | 2 | 0 | 4 | provider_terminal_error | 2 counted | 1.2 |  |
| `stream_ignored_null_finish` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.0 |  |
| `split_inside_characters` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `split_inside_characters` | 校對 | 1 | 4 | 0 |  |  | 0.1 |  |
| `split_inside_characters` | 識別斷句（4 批） | 4 | 40 | 0 |  |  | 1.2 |  |
| `unrequested_stream` | 工作台斷句 | 4 | 0 | 4 | parse_failure |  | 0.2 |  |
| `unrequested_stream` | 校對 | 1 | 4 | 0 |  |  | 0.1 |  |
| `unrequested_stream` | 識別斷句（4 批） | 4 | 40 | 0 |  |  | 1.2 |  |
| `unrequested_stream_unfinished` | 工作台斷句 | 4 | 0 | 4 | parse_failure |  | 0.3 |  |
| `unrequested_stream_unfinished` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.7 |  |
| `unrequested_stream_unfinished` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 2.1 |  |
| `stream_without_done` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `stream_without_done` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.9 | 重送已完整回答的 4 句、丟掉完整回答 |
| `stream_without_done` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.8 | 重送已完整回答的 5 句、丟掉完整回答 |
| `stream_without_final_blank` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `stream_without_final_blank` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.7 | 重送已完整回答的 4 句、丟掉完整回答 |
| `stream_without_final_blank` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 2.0 | 重送已完整回答的 5 句、丟掉完整回答 |
| `stream_breaks_off` | 工作台斷句 | 5 | 0 | 4 | incomplete_response |  | 0.3 |  |
| `stream_breaks_off` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.9 |  |
| `stream_breaks_off` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 2.1 |  |
| `stop_with_half_json` | 工作台斷句 | 5 | 0 | 4 | incomplete_response |  | 0.3 |  |
| `stop_with_half_json` | 校對 | 10 | 0 | 4 | structured_json_parse_error |  | 1.8 |  |
| `stop_with_half_json` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 2.3 |  |
| `stream_error_event` | 工作台斷句 | 4 | 0 | 4 | server_error | 4 counted, paused | 0.2 | 錯誤訊息含字幕 |
| `stream_error_event` | 校對 | 2 | 0 | 4 | provider_terminal_error | 2 counted | 1.1 |  |
| `stream_error_event` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.2 |  |
| `length_unless_single` | 工作台斷句 | 5 | 2 | 2 | incomplete_response |  | 0.2 |  |
| `length_unless_single` | 校對 | 7 | 4 | 0 |  |  | 0.6 |  |
| `length_always` | 工作台斷句 | 5 | 0 | 4 | incomplete_response |  | 0.3 |  |
| `length_always` | 校對 | 13 | 0 | 4 | structured_output_truncated |  | 0.7 |  |
| `length_always` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 1.6 |  |
| `finish_reason_missing` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.2 |  |
| `finish_reason_missing` | 校對 | 2 | 0 | 4 | provider_protocol_error | 2 counted | 1.2 |  |
| `finish_reason_missing` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 1.9 |  |
| `half_the_lines_first` | 工作台斷句 | 2 | 4 | 0 |  |  | 0.2 |  |
| `half_the_lines_first` | 校對 | 1 | 0 | 4 | coverage_mismatch |  | 0.1 |  |
| `reversed_rows` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `reversed_rows` | 校對 | 1 | 4 | 0 |  |  | 0.2 |  |
| `duplicate_id_first` | 工作台斷句 | 2 | 4 | 0 |  |  | 0.2 |  |
| `duplicate_id_first` | 校對 | 3 | 4 | 0 |  |  | 0.5 |  |
| `duplicate_id_always` | 工作台斷句 | 3 | 3 | 1 | range_identity_error |  | 0.1 |  |
| `duplicate_id_always` | 校對 | 7 | 0 | 4 | semantic_validation |  | 0.7 |  |
| `unknown_id` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `unknown_id` | 校對 | 7 | 0 | 4 | semantic_validation |  | 0.7 |  |
| `ids_as_strings` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `ids_as_strings` | 校對 | 10 | 0 | 4 | structured_schema_error |  | 2.0 |  |
| `busy_once` | 工作台斷句 | 2 | 4 | 0 |  |  | 3.1 |  |
| `busy_once` | 校對 | 2 | 4 | 0 |  |  | 3.2 |  |
| `busy_once` | 識別斷句（4 批） | 5 | 40 | 0 |  |  | 4.1 |  |
| `busy_for_six_seconds` | 工作台斷句 | 4 | 4 | 0 |  |  | 6.2 |  |
| `busy_for_six_seconds` | 校對 | 2 | 4 | 0 |  |  | 6.2 |  |
| `busy_for_six_seconds` | 識別斷句（4 批） | 5 | 20 | 20 |  |  | 7.1 |  |
| `busy_always` | 工作台斷句 | 4 | 0 | 4 | rate_limited |  | 9.2 |  |
| `busy_always` | 校對 | 2 | 0 | 4 | rate_limited |  | 5.6 |  |
| `busy_always` | 識別斷句（4 批） | 5 | 0 | 40 |  |  | 10.2 |  |
| `loading_for_a_while` | 工作台斷句 | 4 | 0 | 4 | server_error | 4 counted, paused | 0.2 |  |
| `loading_for_a_while` | 校對 | 2 | 0 | 4 | transport_error | 2 counted | 1.1 |  |
| `loading_for_a_while` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.4 |  |
| `unavailable_always` | 工作台斷句 | 4 | 0 | 4 | server_error | 4 counted, paused | 0.2 |  |
| `unavailable_always` | 校對 | 2 | 0 | 4 | transport_error | 2 counted | 1.2 |  |
| `unavailable_always` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 1.9 |  |
| `lmstudio_model_missing` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 0.2 |  |
| `lmstudio_model_missing` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.1 |  |
| `lmstudio_model_missing` | 識別斷句（4 批） | 1 | 0 | 0 | CancelledError |  | 0.8 | 誤報使用者取消 |
| `ollama_model_missing` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 0.2 |  |
| `ollama_model_missing` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.1 |  |
| `ollama_model_missing` | 識別斷句（4 批） | 2 | 0 | 0 | CancelledError |  | 1.1 | 誤報使用者取消 |
| `lmstudio_nothing_loaded` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 0.2 |  |
| `lmstudio_nothing_loaded` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.1 |  |
| `lmstudio_nothing_loaded` | 識別斷句（4 批） | 2 | 0 | 0 | CancelledError |  | 0.9 | 誤報使用者取消 |
| `lmstudio_context_overflow` | 工作台斷句 | 4 | 0 | 4 | request_too_large |  | 0.2 |  |
| `lmstudio_context_overflow` | 校對 | 1 | 0 | 4 | request_too_large |  | 0.1 |  |
| `lmstudio_context_overflow` | 識別斷句（4 批） | 1 | 0 | 0 | CancelledError |  | 0.9 | 誤報使用者取消 |
| `context_holds_five_lines` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `context_holds_five_lines` | 校對 | 1 | 4 | 0 |  |  | 0.1 |  |
| `context_holds_five_lines` | 識別斷句（4 批） | 1 | 0 | 0 | CancelledError |  | 0.7 | 誤報使用者取消 |
| `context_holds_nothing` | 工作台斷句 | 4 | 0 | 4 | request_too_large |  | 0.2 |  |
| `context_holds_nothing` | 校對 | 1 | 0 | 4 | request_too_large |  | 0.2 |  |
| `context_holds_nothing` | 識別斷句（4 批） | 2 | 0 | 0 | CancelledError |  | 1.2 | 誤報使用者取消 |
| `error_with_status_200` | 工作台斷句 | 4 | 0 | 4 | format_mismatch |  | 0.2 |  |
| `error_with_status_200` | 校對 | 2 | 0 | 4 | provider_protocol_error | 2 counted | 1.1 |  |
| `error_with_status_200` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.0 |  |
| `refusal_repeats_caption` | 工作台斷句 | 4 | 0 | 4 | configuration_error |  | 0.2 | 錯誤訊息含字幕 |
| `refusal_repeats_caption` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.1 | 錯誤訊息含字幕 |
| `refusal_repeats_caption` | 識別斷句（4 批） | 1 | 0 | 0 | CancelledError |  | 0.8 | 誤報使用者取消、錯誤訊息含字幕 |
| `crash_repeats_caption` | 工作台斷句 | 4 | 0 | 4 | server_error | 4 counted, paused | 0.2 | 錯誤訊息含字幕 |
| `crash_repeats_caption` | 校對 | 2 | 0 | 4 | transport_error | 2 counted | 1.2 | 錯誤訊息含字幕 |
| `crash_repeats_caption` | 識別斷句（4 批） | 5 | 0 | 40 |  | 5 counted, paused | 2.1 | 錯誤訊息含字幕 |
| `dropped_once` | 工作台斷句 | 2 | 4 | 0 |  |  | 0.1 |  |
| `dropped_once` | 校對 | 2 | 4 | 0 |  |  | 1.3 |  |
| `dropped_once` | 識別斷句（4 批） | 5 | 40 | 0 |  |  | 2.0 |  |
| `one_batch_model_missing` | 工作台斷句 | 4 | 2 | 2 | configuration_error |  | 3.3 |  |
| `one_batch_model_missing` | 校對 | 1 | 0 | 4 | request_rejected |  | 0.8 |  |
| `one_batch_model_missing` | 識別斷句（4 批） | 4 | 0 | 0 | CancelledError |  | 1.3 | 丟掉完整回答、誤報使用者取消 |
| `one_batch_too_long` | 工作台斷句 | 4 | 2 | 2 | request_too_large |  | 3.3 |  |
| `one_batch_too_long` | 校對 | 1 | 0 | 4 | request_too_large |  | 0.7 |  |
| `one_batch_too_long` | 識別斷句（4 批） | 4 | 0 | 0 | CancelledError |  | 1.4 | 丟掉完整回答、誤報使用者取消 |
| `answers_as_another_name` | 工作台斷句 | 1 | 4 | 0 |  |  | 0.1 |  |
| `answers_as_another_name` | 校對 | 1 | 4 | 0 |  |  | 0.2 |  |
| `answers_as_another_name` | 識別斷句（4 批） | 4 | 40 | 0 |  |  | 1.6 |  |
| `third_line_busy_once` | 工作台斷句 | 2 | 4 | 0 |  |  | 3.2 |  |
| `third_line_busy_once` | 校對 | 2 | 4 | 0 |  |  | 3.2 |  |
| `third_line_busy_once` | 識別斷句（4 批） | 5 | 40 | 0 |  |  | 4.2 |  |
| `third_line_always_crashes` | 工作台斷句 | 4 | 2 | 2 | server_error | 1 counted | 0.2 |  |
| `third_line_always_crashes` | 校對 | 2 | 0 | 4 | transport_error | 2 counted | 1.2 |  |
| `third_line_always_crashes` | 識別斷句（4 批） | 5 | 30 | 10 |  | 1 counted | 2.5 |  |
| `third_line_always_missing` | 工作台斷句 | 3 | 3 | 1 | range_identity_error |  | 0.2 |  |
| `third_line_always_missing` | 校對 | 1 | 0 | 4 | coverage_mismatch |  | 0.2 |  |
| `healthy` | 工作台斷句（4 批） | 4 | 8 | 0 |  |  | 0.3 |  |
| `healthy` | 校對（4 批） | 4 | 4 | 0 |  |  | 0.6 |  |
| `third_line_busy_once` | 工作台斷句（4 批） | 5 | 8 | 0 |  |  | 3.3 |  |
| `third_line_busy_once` | 校對（4 批） | 5 | 4 | 0 |  |  | 3.4 |  |
| `third_line_always_crashes` | 工作台斷句（4 批） | 7 | 7 | 1 | server_error |  | 0.4 |  |
| `third_line_always_crashes` | 校對（4 批） | 5 | 3 | 1 | transport_error | 1 counted | 1.4 |  |
| `one_batch_model_missing` | 工作台斷句（4 批） | 7 | 7 | 1 | configuration_error |  | 7.1 |  |
| `one_batch_model_missing` | 校對（4 批） | 4 | 0 | 0 | CancelledError |  | 0.9 | 丟掉完整回答、誤報使用者取消 |
| `one_batch_too_long` | 工作台斷句（4 批） | 7 | 7 | 1 | request_too_large |  | 7.1 |  |
| `one_batch_too_long` | 校對（4 批） | 4 | 0 | 0 | CancelledError |  | 0.9 | 丟掉完整回答、誤報使用者取消 |
| `first_lines_only_reasoning` | 工作台斷句（4 批） | 7 | 6 | 2 | reasoning_only |  | 0.3 |  |
| `first_lines_only_reasoning` | 校對（4 批） | 5 | 2 | 2 | reasoning_only | 1 counted | 1.5 |  |
| `lmstudio_model_missing` | 工作台斷句（4 批） | 8 | 0 | 8 | configuration_error |  | 0.4 |  |
| `lmstudio_model_missing` | 校對（4 批） | 4 | 0 | 4 | request_rejected |  | 0.4 |  |
| `reasoning_content_only` | 工作台斷句（4 批） | 8 | 0 | 8 | reasoning_only | 8 counted, paused | 0.3 |  |
| `reasoning_content_only` | 校對（4 批） | 5 | 0 | 4 | reasoning_only | 5 counted, paused | 1.4 |  |
| `unavailable_always` | 工作台斷句（4 批） | 8 | 0 | 8 | server_error | 8 counted, paused | 0.3 |  |
| `unavailable_always` | 校對（4 批） | 5 | 0 | 4 | transport_error | 5 counted, paused | 1.4 |  |
| `stream_without_done` | 工作台斷句（4 批） | 4 | 8 | 0 |  |  | 0.2 |  |
| `stream_without_done` | 校對（4 批） | 16 | 0 | 4 | structured_output_truncated |  | 1.1 | 重送已完整回答的 4 句、丟掉完整回答 |
