"""What each misbehaving local service answers. Shared by the tests, the replay and the CLI.

A scenario is a function ``respond(call, service) -> Reply``. ``CATALOGUE`` maps its name to the
function and one line about it. Nothing here knows how the application should react; that is in
the cases.
"""
from __future__ import annotations

import json
import math
import time
from collections.abc import Callable

try:
    from .loopback_service import (LMSTUDIO_FORMAT, Call, Reply, answer, completion, correct_answer, dumps, events,
                                   good, lmstudio_error, ollama_error, refusal, vllm_error)
except ImportError:                                             # run as a plain script
    from loopback_service import (LMSTUDIO_FORMAT, Call, Reply, answer, completion, correct_answer, dumps, events,
                                  good, lmstudio_error, ollama_error, refusal, vllm_error)

CATALOGUE: dict[str, tuple[Callable, str]] = {}


def scenario(note: str):
    def add(function):
        CATALOGUE[function.__name__] = (function, note)
        return function
    return add


@scenario('A well-behaved service.')
def healthy(call, service):
    return good(call)


# ---- response_format ----

@scenario('LM Studio: json_object refused, and the error is a plain string.')
def lmstudio_plain_text_refusal(call, service):
    return lmstudio_error(LMSTUDIO_FORMAT) if call.response_format == 'json_object' else good(call)


@scenario('The same refusal inside an error object, without the word "unsupported".')
def format_refusal_in_object(call, service):
    return ollama_error(LMSTUDIO_FORMAT) if call.response_format == 'json_object' else good(call)


@scenario('vLLM: response_format refused, error fields at the top level.')
def vllm_top_level_format_refusal(call, service):
    if call.response_format:
        return vllm_error('response_format is not supported: guided decoding backend is disabled')
    return good(call)


@scenario('Only the first model refuses json_object; the other one on the same address accepts it.')
def one_model_refuses_json(call, service):
    if call.response_format == 'json_object' and call.model == 'qwen3.5-9b':
        return lmstudio_error(LMSTUDIO_FORMAT)
    return good(call)


@scenario('Only the first model refuses stream_options; the other one on the same address accepts it.')
def one_model_refuses_stream_options(call, service):
    if 'stream_options' in call.body and call.model == 'qwen3.5-9b':
        return vllm_error('stream_options is not supported by this model')
    return good(call)


# ---- reasoning ----

@scenario('Qwen3.5 / vLLM: all of the output is in reasoning_content, the answer is empty, finish=stop.')
def reasoning_content_only(call, service):
    return answer(call, '', reasoning='先看第一句，再看第二句，没有问题。')


@scenario('Ollama: all of the output is in "reasoning", the answer is empty, finish=stop.')
def reasoning_field_only(call, service):
    return answer(call, '', reasoning='先看第一句，再看第二句，没有问题。', reasoning_field='reasoning')


@scenario('Thinking used up the budget: reasoning only and finish=length.')
def reasoning_until_the_limit(call, service):
    return answer(call, '', reasoning='先看第一句，' * 20, finish='length')


def _draft(call):
    """A draft inside the thinking that differs from the final answer: it covers every id but edits nothing."""
    draft = correct_answer(call)
    if call.kind == 'refine':
        draft = {'results': [{'cue_id': cue_id, 'action': 'split', 'break_after': []} for cue_id in call.ids]}
    elif call.kind == 'polish':
        draft['cues'] = []
    elif call.kind == 'group':
        draft['boundaries'] = draft['boundaries'][1::2]
    return dumps(draft)


@scenario('No reasoning parser: a JSON draft inside <think>, and no answer after it.')
def think_tag_draft_only(call, service):
    return answer(call, '<think>\n我先写个草稿：' + _draft(call) + '\n不对，要重新想。\n</think>\n\n')


@scenario('No reasoning parser: <think> never closes, but the draft in it is complete JSON; finish=stop.')
def think_tag_never_closed(call, service):
    return answer(call, '<think>\n我先写个草稿：' + _draft(call) + '\n不对，要重新想')


@scenario('No reasoning parser: a JSON draft inside <think>, then the real answer.')
def think_tag_draft_then_answer(call, service):
    return answer(call, '<think>\n草稿：' + _draft(call) + '\n再检查一遍。\n</think>\n\n' + dumps(correct_answer(call)))


@scenario('No reasoning parser: plain words inside <think>, then the real answer.')
def think_tag_words_then_answer(call, service):
    return answer(call, '<think>\n每句都看过了。\n</think>\n\n' + dumps(correct_answer(call)))


@scenario('An empty <think></think> pair, as Qwen writes with thinking off, then the real answer.')
def think_tag_empty_then_answer(call, service):
    return answer(call, '<think>\n\n</think>\n\n' + dumps(correct_answer(call)))


@scenario('The chat template already opened <think>, so only its end is in the text; then the real answer.')
def think_tag_end_only(call, service):
    return answer(call, '草稿：' + _draft(call) + '\n再检查一遍。\n</think>\n\n' + dumps(correct_answer(call)))


@scenario('A thinking model: a request with room for 16 tokens gets reasoning only, a real one is answered.')
def thinking_too_long_for_a_probe(call, service):
    if int(call.body.get('max_tokens') or 0) < 200:
        return answer(call, '', reasoning='用户要我回复一句话。', finish='length')
    return good(call)


@scenario('The lines c1/1 and c2/2 only ever get reasoning; every other line is answered.')
def first_lines_only_reasoning(call, service):
    if {'c1', 'c2', 1, 2} & set(call.ids):
        return reasoning_content_only(call, service)
    return good(call)


# ---- streaming ----

@scenario('stream=true is ignored: one ordinary JSON body.')
def stream_ignored(call, service):
    return completion(call, dumps(correct_answer(call)))


@scenario('stream=true is ignored and only reasoning_content comes back.')
def stream_ignored_reasoning_only(call, service):
    return completion(call, '', reasoning_content='先看第一句，再看第二句。')


@scenario('stream=true is ignored and the output was cut off, reported as finish_reason=max_tokens.')
def stream_ignored_max_tokens(call, service):
    return completion(call, dumps(correct_answer(call))[:-20], finish='max_tokens')


@scenario('stream=true is ignored and the output was cut off, reported as finish_reason=length.')
def stream_ignored_length(call, service):
    return completion(call, dumps(correct_answer(call))[:-20], finish='length')


@scenario('stream=true is ignored and finish_reason is null.')
def stream_ignored_null_finish(call, service):
    return completion(call, dumps(correct_answer(call)), finish=None)


@scenario('Every byte is its own write, so all UTF-8 characters are split.')
def split_inside_characters(call, service):
    return good(call, cut=1) if call.stream else good(call)


@scenario('A stream arrives although none was requested.')
def unrequested_stream(call, service):
    return events(call, dumps(correct_answer(call)))


@scenario('An unrequested stream that never says it is finished.')
def unrequested_stream_unfinished(call, service):
    return events(call, dumps(correct_answer(call)), finish=None, done=False)


@scenario('The stream ends with finish_reason=stop but without [DONE].')
def stream_without_done(call, service):
    return good(call, done=False)


@scenario('The stream ends with [DONE] but without the last blank line.')
def stream_without_final_blank(call, service):
    return good(call, final_blank=False)


@scenario('The stream breaks off half way through the JSON.')
def stream_breaks_off(call, service):
    text = dumps(correct_answer(call))
    return answer(call, text[:len(text) // 2], finish=None, done=False)


@scenario('finish_reason=stop although the JSON is only half there.')
def stop_with_half_json(call, service):
    text = dumps(correct_answer(call))
    return answer(call, text[:len(text) // 2])


@scenario('An error event in the middle of the stream, repeating the caption it failed on.')
def stream_error_event(call, service):
    if not call.stream:
        return ollama_error('model runner has unexpectedly stopped: ' + _echo(call), 500, 'api_error')
    text = dumps(correct_answer(call))
    head = events(call, text[:20], finish=None, done=False)
    head.parts.append(('data: ' + dumps({'error': {'message': 'model runner has unexpectedly stopped: ' + _echo(call),
                                                   'type': 'api_error'}}) + '\n\n').encode())
    return head


# ---- truncation and missing rows ----

@scenario('finish_reason=length with half of the JSON when more than one line is asked for.')
def length_unless_single(call, service):
    text = dumps(correct_answer(call))
    return answer(call, text[:len(text) // 2], finish='length') if len(call.ids) > 1 else good(call)


@scenario('Always finish_reason=length with half of the JSON.')
def length_always(call, service):
    text = dumps(correct_answer(call))
    return answer(call, text[:len(text) // 2], finish='length')


@scenario('No finish_reason at all, the JSON is complete.')
def finish_reason_missing(call, service):
    return completion(call, dumps(correct_answer(call)), drop_finish=True)


@scenario('The first reply covers only half of the lines; later replies are complete.')
def half_the_lines_first(call, service):
    if call.index == 1:
        return answer(call, dumps(correct_answer(call, call.ids[:max(1, len(call.ids) // 2)])))
    return good(call)


# ---- ids ----

def _rows(call, change):
    value = correct_answer(call)
    key = 'results' if call.kind == 'refine' else 'cues'
    value[key] = change(value[key])
    return value


@scenario('Rows come back in reverse order, every id present once.')
def reversed_rows(call, service):
    return answer(call, dumps(_rows(call, lambda rows: rows[::-1])))


@scenario('One id is returned twice in the first reply.')
def duplicate_id_first(call, service):
    return answer(call, dumps(_rows(call, lambda rows: rows + rows[:1]))) if call.index == 1 else good(call)


@scenario('One id is always returned twice.')
def duplicate_id_always(call, service):
    return answer(call, dumps(_rows(call, lambda rows: rows + rows[:1])))


@scenario('An extra row with an id that was not asked for.')
def unknown_id(call, service):
    extra = {'cue_id': 'c999', 'action': 'keep'} if call.kind == 'refine' else {'id': 999, 'edits': []}
    return answer(call, dumps(_rows(call, lambda rows: rows + [extra])))


@scenario('Integer ids come back as strings, as models without schema enforcement often write them.')
def ids_as_strings(call, service):
    value = correct_answer(call)
    if call.kind == 'polish':
        value['checked_ids'] = [str(cue_id) for cue_id in value['checked_ids']]
        value['cues'] = [{**row, 'id': str(row['id'])} for row in value['cues']]
    return answer(call, dumps(value))


# ---- refusals ----

def _echo(call):
    from_request = json.loads(json.dumps(call.body['messages'][-1]['content']))
    start = max(0, from_request.find('今天'))
    return from_request[start:start + 60]


@scenario('429 with Retry-After: 2 once, then healthy.')
def busy_once(call, service):
    return refusal(429, {'error': {'message': 'too many requests', 'type': 'rate_limit'}}, Retry_After='2') \
        if call.index == 1 else good(call)


@scenario('429 for six seconds, and each refusal says how many seconds are left.')
def busy_for_six_seconds(call, service):
    left = 6 - (call.started - service.calls[0].started)
    if left > 0:
        return refusal(429, {'error': {'message': 'too many requests'}}, Retry_After=str(math.ceil(left)))
    return good(call)


@scenario('Always 429, without Retry-After.')
def busy_always(call, service):
    return refusal(429, {'error': {'message': 'too many requests', 'type': 'rate_limit'}})


@scenario('Ollama: 503 while the queue is full or the model is loading; healthy from the fourth second on.')
def loading_for_a_while(call, service):
    if call.started - service.calls[0].started < 4:
        return ollama_error('server busy, please try again.  maximum pending requests exceeded', 503, 'api_error')
    return good(call)


@scenario('Always 503.')
def unavailable_always(call, service):
    return ollama_error('server busy, please try again.  maximum pending requests exceeded', 503, 'api_error')


@scenario('LM Studio: no such model, 404 with a plain string.')
def lmstudio_model_missing(call, service):
    return lmstudio_error('Model "qwen3.5-9b" not found. Load it first with `lms load`.', 404)


@scenario('Ollama: no such model, 404 with an error object.')
def ollama_model_missing(call, service):
    return ollama_error('model "qwen3.5-9b" not found, try pulling it first', 404, 'not_found_error')


@scenario('LM Studio: "No models loaded", 400 with a plain string.')
def lmstudio_nothing_loaded(call, service):
    return lmstudio_error("No models loaded. Please load a model in the developer page or use the `lms load` command.")


@scenario('LM Studio: the prompt does not fit the context when more than one line is asked for.')
def lmstudio_context_overflow(call, service):
    if len(call.ids) > 1:
        return lmstudio_error('The number of tokens to keep from the initial prompt is greater than the context length '
                              '(n_keep: 5239 >= n_ctx: 4096). Try to load the model with a larger context length')
    return good(call)


@scenario('The context holds five lines; anything longer is refused the way llama.cpp words it.')
def context_holds_five_lines(call, service):
    if len(call.ids) > 5:
        return ollama_error('the request exceeds the available context size, try increasing it', 400, 'exceed_context_size_error')
    return good(call)


@scenario('The context is too small for even one line, so every request is refused.')
def context_holds_nothing(call, service):
    return ollama_error('the request exceeds the available context size, try increasing it', 400, 'exceed_context_size_error')


@scenario('HTTP 200 whose body is only {"error": ...}.')
def error_with_status_200(call, service):
    return Reply([dumps({'error': 'Unexpected endpoint or method.'}).encode()])


@scenario('400 whose message repeats the caption text.')
def refusal_repeats_caption(call, service):
    return ollama_error('failed to render chat template near: ' + _echo(call), 400)


@scenario('500 whose message repeats the caption text.')
def crash_repeats_caption(call, service):
    return ollama_error('llama runner process has terminated while evaluating: ' + _echo(call), 500, 'api_error')


@scenario('The connection is dropped without an answer, once.')
def dropped_once(call, service):
    return Reply(reset=True) if call.index == 1 else good(call)


def _first_line_refused(refuse):
    """The first line is refused after a moment; the other batches are already being answered then."""
    def respond(call, service):
        if 1 in call.ids or 'c1' in call.ids:
            time.sleep(0.6)
            return refuse()
        reply = good(call)
        reply.parts = [*([b': working\n\n'] if call.stream else []), 1.2, *reply.parts]
        return reply
    return respond


@scenario('One batch gets 404 while the other batches are still being answered.')
def one_batch_model_missing(call, service):
    return _first_line_refused(lambda: lmstudio_error('Model "qwen3.5-9b" was unloaded.', 404))(call, service)


@scenario('One batch does not fit the context while the other batches are still being answered.')
def one_batch_too_long(call, service):
    return _first_line_refused(lambda: ollama_error(
        "This model's maximum context length is 4096 tokens. However, you requested 5239 tokens"))(call, service)


# ---- time ----

@scenario('The answer comes after 30 seconds unless the caller leaves.')
def very_slow(call, service):
    reply = good(call)
    if call.stream:
        reply.parts = [b': waiting\n\n', 30.0, *reply.parts]
    else:
        reply.parts = [30.0, *reply.parts]
    return reply


@scenario('Slow for the first request only.')
def slow_once(call, service):
    return very_slow(call, service) if call.index == 1 else good(call)


# ---- names ----

@scenario('The reply names another model than the request (an alias or a file path).')
def answers_as_another_name(call, service):
    return good(call, model='/models/Qwen3.5-9B-Instruct-Q4_K_M.gguf')


# ---- mixed batches ----

@scenario('The batch that holds the third line is refused once with 429; every other batch succeeds.')
def third_line_busy_once(call, service):
    mine = [other for other in service.calls if {'c3', 3} & set(other.ids)]
    if {'c3', 3} & set(call.ids) and mine[0] is call:
        return refusal(429, {'error': {'message': 'too many requests'}}, Retry_After='1')
    return good(call)


@scenario('The batch that holds the third line always fails with 500; every other batch succeeds.')
def third_line_always_crashes(call, service):
    return ollama_error('runner crashed', 500, 'api_error') if {'c3', 3} & set(call.ids) else good(call)


@scenario('The third line is always missing from the reply; every other line is answered.')
def third_line_always_missing(call, service):
    return answer(call, dumps(correct_answer(call, [cue_id for cue_id in call.ids if cue_id not in ('c3', 3)])))
