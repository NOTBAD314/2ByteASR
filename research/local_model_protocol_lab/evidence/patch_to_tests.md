# 每份補丁修好的例子

依序累加補丁，每加一份就重跑基線失敗的 44 例。沒有任何例子在後面的補丁退回失敗。

## `01-one-refusal-is-not-a-cancel.patch`

- `test_grouping_gives_up_soon_when_even_half_a_batch_does_not_fit[context_holds_nothing]`
- `test_grouping_gives_up_soon_when_even_half_a_batch_does_not_fit[lmstudio_context_overflow]`
- `test_grouping_one_refused_batch_is_not_reported_as_a_cancelled_task[one_batch_model_missing]`
- `test_grouping_one_refused_batch_is_not_reported_as_a_cancelled_task[one_batch_too_long]`
- `test_grouping_refused_everywhere_keeps_the_local_lines`
- `test_one_refused_batch_is_not_reported_as_a_cancelled_task[one_batch_model_missing]`
- `test_one_refused_batch_is_not_reported_as_a_cancelled_task[one_batch_too_long]`
- `test_trouble_with_line_breaking_does_not_cancel_the_queue[one_batch_model_missing]`
- `test_trouble_with_line_breaking_does_not_cancel_the_queue[one_batch_too_long]`

## `02-context-too-long-halves-the-batch.patch`

- `test_grouping_halves_every_batch_that_does_not_fit_the_context`

## `03-answer-after-think-tag.patch`

- `test_an_unfinished_answer_changes_nothing[refine-think_tag_draft_only]`
- `test_an_unfinished_answer_changes_nothing[refine-think_tag_never_closed]`
- `test_grouping_uses_a_complete_answer_without_asking_again[think_tag_empty_then_answer]`
- `test_the_answer_after_the_thinking_is_used[proofread-think_tag_draft_then_answer]`
- `test_the_answer_after_the_thinking_is_used[proofread-think_tag_empty_then_answer]`
- `test_the_answer_after_the_thinking_is_used[proofread-think_tag_end_only]`
- `test_the_answer_after_the_thinking_is_used[proofread-think_tag_words_then_answer]`
- `test_the_answer_after_the_thinking_is_used[refine-think_tag_draft_then_answer]`
- `test_the_answer_after_the_thinking_is_used[refine-think_tag_end_only]`

## `04-stop-without-done-is-complete.patch`

- `test_a_stream_that_said_stop_is_complete[stream_without_done]`
- `test_a_stream_that_said_stop_is_complete[stream_without_final_blank]`
- `test_grouping_uses_a_complete_answer_without_asking_again[stream_without_done]`

## `05-local-error-shapes-and-missing-model.patch`

- `test_a_service_without_json_mode_still_answers[proofread-vllm_top_level_format_refusal]`
- `test_a_service_without_json_mode_still_answers[refine-lmstudio_plain_text_refusal]`
- `test_a_service_without_json_mode_still_answers[refine-vllm_top_level_format_refusal]`
- `test_refining_does_not_repeat_a_request_the_service_cannot_serve[lmstudio_model_missing]`
- `test_refining_does_not_repeat_a_request_the_service_cannot_serve[lmstudio_nothing_loaded]`
- `test_refining_does_not_repeat_a_request_the_service_cannot_serve[ollama_model_missing]`
- `test_usage_option_refused_in_the_vllm_error_shape_is_left_out`

## `06-refine-waits-as-told.patch`

- `test_a_service_that_is_still_loading_is_not_asked_again_at_once[refine]`
- `test_no_request_comes_before_the_time_the_service_named[refine]`

## `07-reasoning-only-is-not-an-outage.patch`

- `test_line_breaking_with_only_reasoning_does_not_pause_proofreading`
- `test_max_tokens_counts_as_cut_off_when_streaming_was_ignored`

## `08-no-captions-in-error-text.patch`

- `test_errors_do_not_repeat_the_caption[proofread-crash_repeats_caption]`
- `test_errors_do_not_repeat_the_caption[proofread-refusal_repeats_caption]`
- `test_errors_do_not_repeat_the_caption[refine-crash_repeats_caption]`
- `test_errors_do_not_repeat_the_caption[refine-refusal_repeats_caption]`
- `test_errors_do_not_repeat_the_caption[refine-stream_error_event]`
- `test_grouping_errors_do_not_repeat_the_caption`
- `test_the_reason_given_for_a_pause_does_not_repeat_the_caption`

## `09-warm-up-does-not-lock.patch`

- `test_a_failed_warm_up_request_does_not_lock_the_service_out[busy_once]`
- `test_a_failed_warm_up_request_does_not_lock_the_service_out[dropped_once]`
- `test_a_failed_warm_up_request_does_not_lock_the_service_out[thinking_too_long_for_a_probe]`

## `10-usage-option-per-model.patch`

- `test_one_model_refusing_the_usage_option_does_not_take_it_from_another`
