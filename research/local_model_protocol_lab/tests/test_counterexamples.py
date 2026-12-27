"""Counterexamples for local OpenAI-compatible services, through the application's own entries.

Each test says what must hold, whatever the implementation: how many POSTs, for which captions, to
which service, what was adopted, and what the error text contains. A test that fails here is a
finding (see REPORT.md); none is skipped or marked as an expected failure.
"""
import threading
import time

import pytest

import harness
import scenarios
from harness import CAPTIONS, MODEL, OTHER_MODEL, RIGHT, WRONG, CancelToken, run_client, run_grouping, run_proofread, run_queue, run_refine
from loopback_service import LoopbackService, good

REFINE_IDS = ['c1', 'c2', 'c3', 'c4']
PROOF_IDS = [1, 2, 3, 4]
ENTRIES = {'refine': (run_refine, REFINE_IDS), 'proofread': (run_proofread, PROOF_IDS)}


@pytest.fixture
def serve():
    running = []

    def start(respond):
        if isinstance(respond, str):
            respond = scenarios.CATALOGUE[respond][0]
        running.append(LoopbackService(respond))
        return running[-1]
    yield start
    for service in running:
        service.close()


@pytest.fixture
def run(serve):
    """Run one entry against a scenario. No run may ever reach the service of the other text role."""
    def start(entry, respond, **options):
        service, decoy = serve(respond), serve('healthy')
        seen = ENTRIES[entry][0](service, decoy=decoy, **options)
        assert seen.decoy_posts == 0, 'a request went to the other configured service'
        assert set(seen.models) <= {MODEL}
        return seen
    return start


def both(*names):
    return [pytest.param(entry, name, id=f'{entry}-{name}') for name in names for entry in ENTRIES]


def adopted_everything(entry, seen):
    if entry == 'refine':
        return seen.adopted == {cue_id: 'keep' for cue_id in REFINE_IDS} and seen.status == 'completed'
    return seen.adopted == {i + 1: CAPTIONS[i].replace(WRONG, RIGHT) for i in range(4)} and not seen.failed


# ---- 1. a complete answer is used, once ----

@pytest.mark.parametrize('entry,name', both(
    'healthy', 'answers_as_another_name', 'split_inside_characters', 'stream_ignored', 'reversed_rows'))
def test_a_complete_answer_is_used_without_asking_again(run, entry, name):
    seen = run(entry, name)
    assert adopted_everything(entry, seen)
    assert seen.posts == 1


@pytest.mark.parametrize('entry,name', both(
    'think_tag_empty_then_answer', 'think_tag_words_then_answer', 'think_tag_draft_then_answer', 'think_tag_end_only'))
def test_the_answer_after_the_thinking_is_used(run, entry, name):
    seen = run(entry, name)
    assert adopted_everything(entry, seen)
    assert seen.posts == 1


@pytest.mark.parametrize('name', ['stream_without_done', 'stream_without_final_blank'])
def test_a_stream_that_said_stop_is_complete(run, name):
    seen = run('proofread', name)
    assert adopted_everything('proofread', seen)
    assert seen.posts == 1


# ---- 2. an unfinished answer is never used ----

@pytest.mark.parametrize('entry,name', both(
    'think_tag_draft_only', 'think_tag_never_closed', 'reasoning_content_only', 'reasoning_field_only',
    'reasoning_until_the_limit', 'stream_ignored_reasoning_only', 'stream_breaks_off', 'stop_with_half_json',
    'length_always', 'stream_ignored_length', 'stream_ignored_max_tokens', 'error_with_status_200'))
def test_an_unfinished_answer_changes_nothing(run, entry, name):
    seen = run(entry, name)
    assert seen.adopted == {}
    assert sorted(seen.failed) == ENTRIES[entry][1]


def test_max_tokens_counts_as_cut_off_when_streaming_was_ignored(run):
    seen = run('proofread', 'stream_ignored_max_tokens')
    assert set(seen.failed.values()) == {'structured_output_truncated'}


# ---- 3. only what is missing is asked for again ----

@pytest.mark.parametrize('name,again', [
    ('half_the_lines_first', ['c3', 'c4']), ('duplicate_id_first', ['c1']), ('unknown_id', []),
    ('third_line_always_missing', ['c3'])])
def test_refining_asks_again_for_the_missing_lines_only(run, name, again):
    seen = run('refine', name)
    assert seen.resent_after_success(REFINE_IDS) == again
    assert set(REFINE_IDS) - set(seen.adopted) == ({'c3'} if name == 'third_line_always_missing' else set())


@pytest.mark.parametrize('name,failed', [('third_line_busy_once', []), ('third_line_always_crashes', [3])])
def test_mixed_proofreading_batches_do_not_repeat_the_finished_ones(run, name, failed):
    seen = run('proofread', name, rows=harness.segments(6, spacing=100.0))
    assert seen.resent_after_success([1, 2, 4, 5, 6]) == []
    assert sorted(seen.failed) == failed and len(seen.adopted) == 6 - len(failed)


@pytest.mark.parametrize('name,failed', [('third_line_busy_once', []), ('third_line_always_crashes', ['c3'])])
def test_mixed_refining_batches_do_not_repeat_the_finished_ones(run, name, failed):
    seen = run('refine', name, count=8, batch_size=2)
    assert seen.resent_after_success(['c1', 'c2', 'c5', 'c6', 'c7', 'c8']) == []
    assert sorted(seen.failed) == failed and len(seen.adopted) == 8 - len(failed)


def test_a_second_proofreading_run_asks_for_the_failed_lines_only(serve, tmp_path):
    service = serve('third_line_always_crashes')
    first = run_proofread(service, rows=harness.segments(4, spacing=100.0), cache=tmp_path)
    assert sorted(first.failed) == [3]
    asked = service.posts
    service.respond = scenarios.healthy
    second = run_proofread(service, rows=harness.segments(4, spacing=100.0), cache=tmp_path)
    assert [call.ids for call in service.calls[asked:]] == [(3,)]
    assert not second.failed


# ---- 4. a refusal that will not change is not asked again ----

@pytest.mark.parametrize('name', ['lmstudio_model_missing', 'ollama_model_missing', 'lmstudio_nothing_loaded'])
def test_refining_does_not_repeat_a_request_the_service_cannot_serve(run, name):
    seen = run('refine', name, count=8, batch_size=2)
    assert seen.adopted == {} and len(seen.failed) == 8
    assert seen.resent_after_success([f'c{i}' for i in range(1, 9)]) == []
    if name != 'lmstudio_nothing_loaded':
        assert seen.posts == 1                                  # 404: no other batch can fare better


@pytest.mark.parametrize('entry,name', both('lmstudio_plain_text_refusal', 'format_refusal_in_object',
                                           'vllm_top_level_format_refusal'))
def test_a_service_without_json_mode_still_answers(run, entry, name):
    seen = run(entry, name)
    assert adopted_everything(entry, seen)
    assert seen.posts <= 2


def test_usage_option_refused_in_the_vllm_error_shape_is_left_out(run):
    seen = run('proofread', 'one_model_refuses_stream_options')
    assert adopted_everything('proofread', seen)
    assert seen.posts == 2


# ---- 5. waiting ----

@pytest.mark.parametrize('entry', ENTRIES)
def test_no_request_comes_before_the_time_the_service_named(serve, entry):
    service = serve('busy_for_six_seconds')
    seen = ENTRIES[entry][0](service)
    first, *later = service.calls
    assert adopted_everything(entry, seen)
    assert later and later[0].started - first.finished >= 5.9
    assert seen.posts == 2


@pytest.mark.parametrize('entry', ENTRIES)
def test_a_service_that_is_still_loading_is_not_asked_again_at_once(serve, entry):
    service = serve('unavailable_always')
    ENTRIES[entry][0](service)
    for ids in set(service.asked()):
        times = [call.started for call in service.calls if call.ids == ids]
        assert all(later - earlier >= 0.5 for earlier, later in zip(times, times[1:]))


# ---- 6. one batch's trouble stays its own ----

@pytest.mark.parametrize('name', ['one_batch_model_missing', 'one_batch_too_long'])
def test_one_refused_batch_is_not_reported_as_a_cancelled_task(run, name):
    seen = run('proofread', name, rows=harness.segments(4, spacing=100.0))
    assert seen.status == 'completed', seen.error               # nobody cancelled anything
    assert 1 in seen.failed
    assert sorted(seen.adopted) == [2, 3, 4]                    # already being answered when batch 1 was refused


def test_lines_that_only_get_reasoning_do_not_pause_the_service_for_the_rest(run):
    seen = run('refine', 'first_lines_only_reasoning', count=8, batch_size=2)
    assert sorted(seen.failed) == ['c1', 'c2']
    assert sorted(seen.adopted) == ['c3', 'c4', 'c5', 'c6', 'c7', 'c8']


# ---- 7. calls without their own time budget (review triage, term checks and others) ----

@pytest.mark.parametrize('name', ['thinking_too_long_for_a_probe', 'busy_once', 'dropped_once'])
def test_a_failed_warm_up_request_does_not_lock_the_service_out(serve, name):
    service = serve(name)
    settings = harness.settings_for(service.base)
    with harness.fresh_application() as broker:
        run_client(service, settings=settings, broker=broker, structured={'type': 'object'})
        second = run_client(service, settings=settings, broker=broker, structured={'type': 'object'})
    assert second.status == 'completed', second.error


# ---- 8. cancelling ----

@pytest.mark.parametrize('entry', ENTRIES)
def test_an_answer_that_arrives_after_cancelling_is_dropped(run, entry):
    token = CancelToken()

    def cancel_then_answer(call, service):
        token.cancel()
        return good(call)
    options = {'cancel': lambda: token.is_cancelled} if entry == 'refine' else {'token': token}
    seen = run(entry, cancel_then_answer, **options)
    assert seen.adopted == {} and seen.posts == 1
    assert (seen.status, seen.category) in {('cancelled', 'cancelled'), ('raised', 'cancelled'), ('raised', 'CancelledError')}


@pytest.mark.parametrize('entry', ENTRIES)
def test_cancelling_hangs_up_on_a_slow_service_and_the_next_run_is_clean(serve, entry):
    token, slow = CancelToken(), serve(lambda call, service: started.set() or scenarios.very_slow(call, service))
    started = threading.Event()
    threading.Thread(target=lambda: started.wait(20) and (time.sleep(0.2), token.cancel()), daemon=True).start()
    options = {'cancel': lambda: token.is_cancelled} if entry == 'refine' else {'token': token}
    with harness.fresh_application() as broker:
        seen = ENTRIES[entry][0](slow, broker=broker, **options)
        assert seen.adopted == {} and seen.posts == 1
        until = time.monotonic() + 3
        while slow.calls[0].finished is None and time.monotonic() < until:
            time.sleep(0.05)
        assert slow.calls[0].hung_up                            # the service can stop generating
        slow.respond = scenarios.healthy
        again = ENTRIES[entry][0](slow, broker=broker)
    assert adopted_everything(entry, again) and slow.posts == 2


# ---- 9. several models on one address ----

def test_the_pause_of_one_model_does_not_stop_another_on_the_same_service(serve):
    service = serve(lambda call, service: scenarios.unavailable_always(call, service) if call.model == MODEL else good(call))
    with harness.fresh_application() as broker:
        for _ in range(2):
            run_proofread(service, broker=broker)
        other = run_proofread(service, broker=broker, settings=harness.settings_for(service.base, model=OTHER_MODEL))
    assert adopted_everything('proofread', other)
    assert other.models[-1] == OTHER_MODEL


def test_one_model_refusing_the_usage_option_does_not_take_it_from_another(serve):
    service = serve(lambda call, service: scenarios.ollama_error('stream_options is not supported by this model')
                    if 'stream_options' in call.body and call.model == MODEL else good(call))
    with harness.fresh_application() as broker:
        run_proofread(service, broker=broker)
        run_proofread(service, broker=broker, settings=harness.settings_for(service.base, model=OTHER_MODEL))
    assert [(call.model, 'stream_options' in call.body) for call in service.calls] == [
        (MODEL, True), (MODEL, False), (OTHER_MODEL, True)]


# ---- 10. private text ----

@pytest.mark.parametrize('entry,name', both('refusal_repeats_caption', 'crash_repeats_caption', 'stream_error_event'))
def test_errors_do_not_repeat_the_caption(run, entry, name):
    seen = run(entry, name)
    assert seen.failed
    assert seen.leaks() == []


def test_the_reason_given_for_a_pause_does_not_repeat_the_caption(serve):
    service = serve('crash_repeats_caption')
    messages = [{'role': 'user', 'content': '请校对：' + CAPTIONS[0]}]
    with harness.fresh_application() as broker:
        texts = [run_client(service, broker=broker, settings=harness.settings_for(service.base), messages=messages,
                            structured={'type': 'object'}, operation_kind='polish', on_stream_event=lambda *_: None).error
                 for _ in range(5)]
    assert not [text for text in texts if harness.SECRET in text]


# ---- 11. the line breaking inside a recognition task (group_subtitles), 40 lines in four batches ----

LINES = list(range(1, 41))


@pytest.fixture
def group(serve):
    def start(respond, **options):
        service, decoy = serve(respond), serve('healthy')
        seen = run_grouping(service, decoy=decoy, **options)
        assert seen.decoy_posts == 0, 'a request went to the other configured service'
        return seen
    return start


@pytest.mark.parametrize('name', ['healthy', 'stream_ignored', 'split_inside_characters',
                                  'think_tag_empty_then_answer', 'stream_without_done'])
def test_grouping_uses_a_complete_answer_without_asking_again(group, name):
    seen = group(name)
    assert seen.status == 'completed' and sorted(seen.adopted) == LINES
    assert seen.posts == 4 and seen.resent_after_success(LINES) == []


@pytest.mark.parametrize('name', ['one_batch_model_missing', 'one_batch_too_long'])
def test_grouping_one_refused_batch_is_not_reported_as_a_cancelled_task(group, name):
    seen = group(name)
    assert seen.status == 'completed', seen.error               # the queue would stop here as "cancelled"
    assert 1 in seen.failed
    assert set(range(11, 41)) <= set(seen.adopted)              # already being answered when batch 1 was refused


def test_grouping_halves_every_batch_that_does_not_fit_the_context(group):
    seen = group('context_holds_five_lines')
    assert seen.status == 'completed' and sorted(seen.adopted) == LINES
    assert seen.posts == 4 + 8                                  # four refusals, then eight halves, each once


@pytest.mark.parametrize('name', ['context_holds_nothing', 'lmstudio_context_overflow'])
def test_grouping_gives_up_soon_when_even_half_a_batch_does_not_fit(group, name):
    seen = group(name)
    assert seen.status == 'completed', seen.error
    assert seen.posts <= 4 + 8 + 1                              # four batches, their halves, the one retry of the task


@pytest.mark.parametrize('spacing,limit', [(8.0, 1 + 2 + 1), (100.0, 4)])
def test_proofreading_stops_once_a_single_line_does_not_fit(serve, spacing, limit):
    service = serve('context_holds_nothing')
    seen = run_proofread(service, rows=harness.segments(4, spacing=spacing))
    assert seen.status == 'completed', seen.error
    assert seen.adopted == {} and seen.posts <= limit


def test_grouping_refused_everywhere_keeps_the_local_lines(group):
    seen = group('ollama_model_missing')
    assert seen.status == 'completed', seen.error
    assert ''.join(line.text for line in seen.result) == ''.join(
        row.text for row in harness.segments(40, texts=[a + b for a, b in zip(CAPTIONS, CAPTIONS[1:] + CAPTIONS[:1])]))


@pytest.mark.parametrize('name', ['think_tag_draft_only', 'reasoning_content_only', 'stop_with_half_json', 'length_always'])
def test_grouping_never_uses_an_unfinished_answer(group, name):
    seen = group(name)
    assert seen.status == 'completed' and seen.adopted == {}


def test_grouping_errors_do_not_repeat_the_caption(group):
    seen = group('crash_repeats_caption')
    assert seen.failed and seen.leaks() == []


# ---- 12. what a run leaves behind for the other AI features ----

def test_replies_with_only_reasoning_do_not_pause_the_other_features(serve):
    service = serve('reasoning_content_only')
    settings = harness.settings_for(service.base)
    with harness.fresh_application() as broker:
        run_proofread(service, broker=broker, settings=settings, rows=harness.segments(4, spacing=100.0))
        service.respond = scenarios.healthy
        after = run_client(service, broker=broker, settings=settings, structured={'type': 'object'})
    assert after.status == 'completed', after.error


def test_line_breaking_with_only_reasoning_does_not_pause_proofreading(serve):
    service = serve('reasoning_content_only')
    settings = harness.settings_for(service.base)
    with harness.fresh_application() as broker:
        run_refine(service, broker=broker, settings=settings)
        service.respond = scenarios.healthy
        before = service.posts
        after = run_client(service, broker=broker, settings=settings, stage='polish', structured={'type': 'object'})
    assert after.status == 'completed', after.error
    assert service.posts > before                               # it was really sent, not refused here


# ---- 13. other names for the same local model ----

@pytest.mark.parametrize('entry', ENTRIES)
@pytest.mark.parametrize('alias', ['Qwen/Qwen3.5-9B', 'lmstudio-community/qwen3.5-9b@q4_k_m', 'qwen3.5:9b',
                                   'deepseek-r1:8b', 'gpt-5', '本机 模型'])
def test_the_name_of_a_local_model_changes_nothing_but_the_name(serve, entry, alias):
    service = serve('healthy')
    usual = ENTRIES[entry][0](service)
    renamed = ENTRIES[entry][0](service, settings=harness.settings_for(service.base, model=alias))
    first, second = [{key: value for key, value in call.body.items() if key != 'model'} for call in service.calls]
    assert adopted_everything(entry, usual) and adopted_everything(entry, renamed)
    assert service.calls[1].model == alias
    assert {key: first[key] for key in first if key != 'messages'} == {key: second[key] for key in second if key != 'messages'}


# ---- 14. time limits ----

@pytest.mark.parametrize('entry,options', [('refine', {'max_elapsed_seconds': 2.0}), ('proofread', {'total': 2.0})])
def test_a_reply_after_the_time_limit_is_dropped_and_the_service_is_released(run, serve, entry, options):
    service = serve('very_slow')
    seen = ENTRIES[entry][0](service, **options)
    assert seen.adopted == {} and sorted(seen.failed) == ENTRIES[entry][1]
    assert seen.seconds < 12
    until = time.monotonic() + 3
    while any(call.finished is None for call in service.calls) and time.monotonic() < until:
        time.sleep(0.05)
    assert all(call.hung_up for call in service.calls)
    assert seen.posts <= 2                                      # the same lines are not asked for over and over


# ---- 15. the recognition queue ----

@pytest.mark.parametrize('name', ['healthy', 'one_batch_model_missing', 'one_batch_too_long', 'busy_always'])
def test_trouble_with_line_breaking_does_not_cancel_the_queue(serve, name):
    service = serve(name)
    files, lines = run_queue(service, ['a.wav', 'b.wav', 'c.wav'])
    assert [(file, status) for file, status, _ in files] == [('a.wav', 'success'), ('b.wav', 'success'), ('c.wav', 'success')], files
    assert all(count > 0 for count in lines.values()) and len(lines) == 3
