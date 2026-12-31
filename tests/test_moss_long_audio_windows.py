"""MOSS long audio (2026-10-13): plan the context and GPU memory, split into windows when needed.

Fixture models only: these tests prove planning, transport, splitting and
stitching contracts, not recognition or speaker accuracy.
"""
import copy
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import moss_firered_pipeline as pipeline
import moss_worker as worker

ROOT = Path(__file__).resolve().parents[1]
GIB = 2**30
KV = 28 * 2 * 8 * 128 * 2          # MOSS text model: 112 KiB per token in bf16


def text_config():
    return SimpleNamespace(num_hidden_layers=28, num_attention_heads=16, num_key_value_heads=8, head_dim=128,
                           hidden_size=1024, max_position_embeddings=131072)


def test_kv_bytes_match_the_moss_config():
    assert worker.kv_bytes_per_token(text_config(), 2) == KV == 114688


def test_report_case_needs_windows_and_every_window_fits():
    # 2 h 23 min stream: 114,384 prompt tokens; ~13.3 GiB free after loading on a 16 GB card.
    plan = worker.plan_windows(8610.261, 114384, 131072, int(13.3 * GIB), KV)
    assert plan["mode"] == "context_windows" and plan["count"] >= 3
    policy = worker.WINDOW_POLICY
    longest = plan["nominal_window_seconds"] + policy["overlap_seconds"] + 2 * policy["cut_search_seconds"]
    assert longest <= plan["max_window_seconds"] + 1
    estimate = plan["estimate"]
    assert estimate["context_ok"] and estimate["bytes"] <= int(13.3 * GIB) - policy["safety_bytes"]
    # The failed single pass would have needed far more than the card.
    whole = worker.window_estimate(8610.261, plan["prompt_tokens_per_second"], 131072, KV)
    assert not whole["context_ok"] and whole["bytes"] > 16 * GIB


def test_short_audio_and_big_gpu_keep_one_context():
    assert worker.plan_windows(223.296, 2990, 131072, int(13 * GIB), KV)["mode"] == "single_context"
    # One hour fits the context; a 24 GB card has the memory for it.
    assert worker.plan_windows(3600, 47747, 131072, int(21 * GIB), KV)["count"] == 1
    assert worker.plan_windows(3600, 47747, 131072, int(13.3 * GIB), KV)["count"] == 2


def test_too_little_memory_fails_with_the_needed_amount():
    plan = worker.plan_windows(8610.261, 114384, 131072, int(2 * GIB), KV)
    assert plan["mode"] == "insufficient" and plan["count"] == 0
    assert plan["needed_bytes"] > 2 * GIB


def test_short_audio_asks_only_for_its_own_length():
    # A 30 s clip that does not fit reports what 30 s needs, not a 3-minute window (2026-10-14).
    plan = worker.plan_windows(30.0, 600, 131072, int(0.6 * GIB), KV)
    assert plan["mode"] == "insufficient" and plan["minimum_window_seconds"] == 30.0
    rate = plan["prompt_tokens_per_second"]   # rounded in the plan, so compare to within 1 KiB
    expected = worker.window_estimate(30.0, rate, 131072, KV)["bytes"] + worker.WINDOW_POLICY["safety_bytes"]
    assert abs(plan["needed_bytes"] - expected) < 1024
    three_minutes = worker.window_estimate(180.0, rate, 131072, KV)["bytes"] + worker.WINDOW_POLICY["safety_bytes"]
    assert plan["needed_bytes"] < three_minutes


def noisy(seconds, quiet=()):
    audio = (np.random.default_rng(1).standard_normal(int(seconds * 16000)) * 0.2).astype(np.float32)
    for start, end in quiet:
        audio[int(start * 16000):int(end * 16000)] = 0.0
    return audio


def test_cuts_land_in_silence_and_windows_overlap_exactly():
    audio = noisy(1000, quiet=[(480, 482.5)])
    bounds = worker.window_bounds(audio, 1000.0, 2)
    cut = bounds[0][1] - 10
    assert 480 <= cut <= 482.5
    assert bounds[0][0] == 0 and bounds[1][1] == 1000
    assert round(bounds[0][1] - bounds[1][0], 3) == 20
    # Without silence the cut stays inside the search span around the target.
    plain = worker.quiet_cut(noisy(200), 100, 45)
    assert 55 <= plain <= 145


class Inputs(dict):
    def to(self, device):
        return self


def load_official(name, relative):
    path = ROOT / 'third_party/MOSS-Transcribe-Diarize/moss_transcribe_diarize' / relative
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fake_gpu(monkeypatch):
    import torch
    utility = load_official('moss_transcribe_diarize.inference_utils', 'inference_utils.py')
    monkeypatch.setitem(sys.modules, 'moss_transcribe_diarize.inference_utils', utility)
    for name in ('set_per_process_memory_fraction', 'reset_peak_memory_stats', 'empty_cache'):
        monkeypatch.setattr(torch.cuda, name, lambda *a, **k: None)
    monkeypatch.setattr(torch.cuda, 'max_memory_allocated', lambda *a, **k: 3 * GIB)
    monkeypatch.setattr(worker, 'install_encoder_batching', lambda *a: {'batch_size': 2})
    return torch


class Processor:
    """MOSS-like sample/token counts and the real processor's context rejection."""
    feature_extractor = SimpleNamespace(sampling_rate=16000, n_samples=480000, hop_length=160)
    audio_merge_size = 4
    audio_token = '<audio>'

    def __init__(self):
        self.lengths = []
        self.tokenizer = SimpleNamespace(decode=self.decode, encode=lambda *a, **kw: [1] * 50)
        self._last = 0

    def apply_chat_template(self, *a, **k):
        return 'before<audio>after'

    def _audio_span_ids(self, tokens):
        return [1] * tokens

    def __call__(self, **kw):
        samples = len(kw['audio'][0])
        self.lengths.append(samples)
        import torch
        tokens = worker.planning_prompt_length(self, samples, [])
        if tokens > kw['max_length']:
            raise ValueError(f"Prompt/audio sequence exceeds max_length={kw['max_length']}")
        self._last = samples / 16000
        return Inputs(input_ids=torch.ones((1, tokens), dtype=torch.long),
                      attention_mask=torch.ones((1, tokens), dtype=torch.long),
                      input_features=torch.zeros((max(1, int(samples / 16000 / 30) + 1), 2, 2)))

    def decode(self, *a, **k):
        # Two native speakers per window, times relative to the window.
        end = self._last
        return f'[0.50][S01]第一句[{end / 2:.2f}][{end / 2 + 1:.2f}][S02]第二句[{end - 1:.2f}]'


def model_with(generate):
    config = SimpleNamespace(text_config=text_config())
    return SimpleNamespace(config=config, generation_config=SimpleNamespace(eos_token_id=151645), generate=generate)


def parse_transcript(raw):
    rows = []
    for start, speaker, text, end in re.findall(r'\[([0-9.]+)\]\[(S\d+)\]([^\[]+)\[([0-9.]+)\]', raw):
        rows.append(SimpleNamespace(start=float(start), end=float(end), speaker=speaker, text=text))
    return rows


def run(audio, processor, generate, usable, tmp_path, checkpoint_dir=None):
    import torch
    receipt = {'generation_attempts': 0, 'retries': [], 'complete': False}
    if checkpoint_dir is not None:
        receipt.update(window_checkpoint_dir=str(checkpoint_dir),
                       task_audio_fingerprint=worker.audio_fingerprint(audio, 16000))
    payload = {'chunks': []}
    original = worker.usable_device_bytes
    worker.usable_device_bytes = lambda torch_module: (int(usable), 16 * GIB, 0.9)
    try:
        worker.run_windows(model_with(generate), processor, audio, [], torch.device('cpu'), torch.bfloat16,
                           worker.ExecutionProgress(), receipt, payload, parse_transcript, str(tmp_path / 'moss.json'))
    finally:
        worker.usable_device_bytes = original
    return receipt, payload


def test_repetition_thresholds_and_optional_guard(monkeypatch):
    assert not worker.repetition_loop([9] * 47)
    assert worker.repetition_loop([9] * 48)
    for period in range(2, 9):
        pattern = list(range(period))
        assert not worker.repetition_loop(pattern * 11)
        assert worker.repetition_loop(pattern * 12)
    assert not worker.repetition_loop(list(range(120)), '[2.34][S01]どーーー[3.20]' * 4)
    assert worker.repetition_loop(list(range(96)), 'ど' + 'ー' * 100)
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace())
    assert worker.repetition_guard(5, None) is None


def test_generate_stops_loop_without_counting_prompt(fake_gpu):
    processor = Processor()
    processor.tokenizer.decode = lambda *args, **kwargs: '[2.34][S01]どーーー'
    def generate(**kwargs):
        guard = kwargs['stopping_criteria'][0]
        prompt = kwargs['input_ids']
        for count in range(1, 50):
            output = fake_gpu.cat([prompt, prompt[:, :count]], dim=1)
            if guard(output, None):
                assert count == 48
                return output
        pytest.fail('loop was not stopped')
    window = {'generation_attempts': 0, 'retries': [], 'complete': False}
    worker.generate_full_context(model_with(generate), processor, np.zeros(16000 * 5, np.float32), [],
                                 fake_gpu.device('cpu'), fake_gpu.bfloat16, worker.ExecutionProgress(), window)
    assert window['end_reason'] == 'repetition_loop' and not window['complete']
    assert 'repetition_loop' in window['truncation_reasons']
    assert window['generated_tokens'] == 48 < window['max_new_tokens']


def test_recovery_skips_stuck_intro_and_reaches_457566ms(monkeypatch):
    duration = 457.566
    def generate(model, processor, audio, messages, device, dtype, progress, receipt):
        stuck = receipt['start'] < 10
        receipt.update(complete=not stuck, end_reason='repetition_loop' if stuck else 'eos',
                       generated_tokens=48 if stuck else 160, generation_attempts=1,
                       truncation_reasons=['repetition_loop'] if stuck else [])
        return '[2.34][S01]ど' + 'ー'*100 if stuck else f'[0][S01]正常[{len(audio)/16000}]'
    monkeypatch.setattr(worker, 'generate_full_context', generate)
    chunk = dict(duration=duration, chunk_id=0, segments=[])
    record = dict(complete=False, end_reason='repetition_loop', generated_tokens=10982,
                  truncation_reasons=['repetition_loop'])
    assert worker.recovery_limit(duration) == 32 and worker.recovery_limit(duration, 2) == 2
    budget = dict(requests=0, audio_seconds=0, request_limit=worker.recovery_limit(duration))
    worker.recover_moss_window(chunk, record, None, None, np.zeros(round(duration*16000), np.float32),
                               [], None, None, worker.ExecutionProgress(), parse_transcript, budget)
    attempts = chunk['recovery']['attempts']
    assert attempts[0]['end'] >= 45 and any(item.get('skipped_range') == [0, 10] for item in attempts)
    assert chunk['segments'][-1]['end'] == pytest.approx(duration)
    assert chunk['recovery']['remaining_ranges'] == [(0, 9.75)] and not record['complete']
    assert len({row['speaker'] for row in chunk['segments']}) == len(chunk['segments'])


@pytest.mark.parametrize('partial', [True, False])
def test_incomplete_checkpoint_resumes_or_regenerates(fake_gpu, tmp_path, monkeypatch, partial):
    calls = []
    def generate(model, processor, audio, messages, device, dtype, progress, receipt, inputs=None):
        calls.append(len(audio)/16000)
        receipt.update(complete=True, generation_attempts=1, end_reason='eos', generated_tokens=80,
                       truncation_reasons=[], input_tokens=100, max_new_tokens=2048)
        return f'[0][S01]补齐[{calls[-1]}]'
    monkeypatch.setattr(worker, 'generate_full_context', generate)
    audio = np.zeros(120*16000, np.float32)
    receipt, payload = run(audio, Processor(), None, 12*GIB, tmp_path, tmp_path)
    path = next(tmp_path.glob('window-*.json'))
    saved = json.loads(path.read_text('utf8'))
    saved['record'].update(complete=False, end_reason='token_limit', truncation_reasons=['token_limit'])
    saved['chunk'].update(complete=False, segments=[dict(start=0, end=95.51, text='保留', speaker='S01')] if partial else [],
                          recovery=dict(attempts=[{}]*12, remaining_ranges=[[95.51,120]], budget_exhausted=True))
    path.write_text(json.dumps(saved), encoding='utf8')
    calls.clear()
    receipt, payload = run(audio, Processor(), None, 12*GIB, tmp_path, tmp_path)
    assert receipt['generation_attempts'] == 1 and receipt['window_cache_hits'] == int(partial)
    assert calls == pytest.approx([26.24 if partial else 120])
    chunk = payload['chunks'][0]
    assert chunk['complete'] and chunk['segments'][-1]['end'] == 120
    if partial:
        assert chunk['segments'][0]['text'] == '保留'
        assert chunk['recovery']['previous_attempts'] == 12 and not chunk['recovery']['remaining_ranges']


def test_checkpoint_signature_is_v2(tmp_path):
    import hashlib
    path = worker.window_checkpoint_path({'model':'moss'}, {'task_audio_fingerprint':'pcm', 'window_checkpoint_dir':tmp_path}, 0, 100)
    for version in (1, 2):
        signature = ['pcm', 'moss', worker.GENERATION_POLICY, f'bounded-recovery-v{version}', 0, 100]
        key = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
        assert (path.name == f'window-{key}.json') == (version == 2)


def test_corrupt_complete_checkpoint_cannot_suppress_regeneration(tmp_path, monkeypatch):
    # Cache validation has no model dependency. Avoid loading CUDA here.
    noop = lambda *a: None
    cuda = SimpleNamespace(set_per_process_memory_fraction=noop, reset_peak_memory_stats=noop,
                           empty_cache=noop, max_memory_allocated=lambda: 0)
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(cuda=cuda, bfloat16=None, device=str,
                         finfo=lambda _: SimpleNamespace(bits=16)))
    calls = []
    def generate(model, processor, audio, messages, device, dtype, progress, receipt, inputs=None):
        calls.append(len(audio))
        receipt.update(complete=True, generation_attempts=1, end_reason='eos', generated_tokens=80,
                       truncation_reasons=[], input_tokens=100, max_new_tokens=2048)
        return '[0][S01]保留[15]'
    monkeypatch.setattr(worker, 'generate_full_context', generate)
    audio = np.zeros(15*16000, np.float32)
    run(audio, Processor(), None, 12*GIB, tmp_path, tmp_path)
    path = next(tmp_path.glob('window-*.json'))
    saved = json.loads(path.read_text('utf8'))
    saved['chunk']['segments'][0]['end'] = 9000
    path.write_text(json.dumps(saved), encoding='utf8')
    receipt, payload = run(audio, Processor(), None, 12*GIB, tmp_path, tmp_path)
    assert len(calls) == 2 and not receipt['window_cache_hits']
    assert payload['chunks'][0]['segments'][0]['end'] == 15


def test_checkpoint_schedule_owns_every_sample_and_never_repeats_a_window():
    assert worker._valid_window_schedule([(0, 60), (40, 100)], 1600000, 16000)
    assert not worker._valid_window_schedule([(0, 60), (40, 99.99)], 1600000, 16000)
    assert not worker._valid_window_schedule([(0, 60), (40, 60), (40, 100)], 1600000, 16000)


def test_repeated_speech_on_advancing_clock_is_retained():
    text = ''.join(f'[{i}][S01]对对对[{i+1}]' for i in range(25))
    record = dict(complete=True)
    rows = worker.parse_window_segments(text, 25, 1, record, parse_transcript)
    assert record['complete'] and len(rows) == 25 and rows[-1]['end'] == 25


def test_short_lexical_repeat_may_finish_but_a_stuck_loop_still_stops(monkeypatch):
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(StoppingCriteria=object,
                        StoppingCriteriaList=list))
    guard = worker.repetition_guard(0, SimpleNamespace(decode=lambda *a, **kw: '快走' * 12))[0]
    assert not guard(np.array([[2, 3] * 12]), None)
    assert not guard(np.array([[7] * 50 + [2, 3] * 12]), None)
    assert not guard(np.array([[2, 3] * 12 + [4]]), None)
    assert guard(np.array([[2, 3] * 24]), None)


def test_partial_checkpoint_discards_only_bad_rows_and_obsolete_targets():
    good = dict(start=0, end=5, speaker='S01', text='保留')
    state = dict(record=dict(complete=True), chunk=dict(segments=[good, dict(good, end=22)],
                 recovery=dict(target_ranges=[[8, 10]], remaining_ranges=[])))
    assert worker._validated_checkpoint(state, 10) is state
    assert state['chunk']['segments'] == [good] and not state['record']['complete']
    assert 'target_ranges' not in state['chunk']['recovery']
    state['chunk']['recovery']['remaining_ranges'] = [[-40, 10]]
    assert worker._validated_checkpoint(state, 10) is None


def test_long_task_runs_windows_in_one_process(fake_gpu, tmp_path):
    torch = fake_gpu
    audio = noisy(3 * 3600, quiet=[(3600, 3602), (7200, 7202)])
    processor = Processor()
    calls = []

    def generate(**kw):
        calls.append(kw['input_ids'].shape[1])
        return torch.cat([kw['input_ids'], torch.tensor([[7, 8, 151645]])], dim=1)

    receipt, payload = run(audio, processor, generate, 13.3 * GIB, tmp_path)
    chunks = payload['chunks']
    assert receipt['window_mode'] == 'context_windows' and receipt['window_plan']['count'] == len(chunks) >= 3
    assert len(calls) == len(chunks)                    # one generate per window, model loaded once
    assert len(processor.lengths) == len(chunks)        # only actual windows extract features
    assert max(processor.lengths) < len(audio)
    assert chunks[0]['offset'] == 0 and abs(chunks[-1]['offset'] + chunks[-1]['duration'] - 3 * 3600) < 1e-3
    for left, right in zip(chunks, chunks[1:]):
        assert abs(left['offset'] + left['duration'] - right['offset'] - 20) < 0.01
    assert all(len(chunk['segments']) == 2 for chunk in chunks)
    assert receipt['complete'] and receipt['end_reason'] == 'eos'
    assert receipt['generated_tokens'] == 3 * len(chunks)
    assert json.loads((tmp_path / 'moss.json').read_text('utf8'))['chunks'][-1]['segments']


def test_short_task_keeps_one_context_and_reuses_the_planning_input(fake_gpu, tmp_path):
    torch = fake_gpu
    processor = Processor()
    generate = lambda **kw: torch.cat([kw['input_ids'], torch.tensor([[7, 151645]])], dim=1)
    receipt, payload = run(noisy(300), processor, generate, 13.3 * GIB, tmp_path)
    assert receipt['window_mode'] == 'single_context' and len(payload['chunks']) == 1
    assert processor.lengths == [300 * 16000]           # no second processor pass
    assert payload['raw_text'] and receipt['input_tokens'] == worker.planning_prompt_length(processor, 300 * 16000, [])


def test_completed_windows_resume_without_new_generation(fake_gpu, tmp_path, monkeypatch):
    torch = fake_gpu
    audio = noisy(300)
    processor = Processor()
    monkeypatch.setattr(worker, 'window_checkpoint_path', lambda *args: tmp_path/'window-unit.json')
    calls = []
    def generate(**kwargs):
        calls.append(1)
        return torch.cat([kwargs['input_ids'], torch.tensor([[7, 151645]])], dim=1)
    first, original = run(audio, processor, generate, 13.3 * GIB, tmp_path)
    second, resumed = run(audio, processor, generate, 13.3 * GIB, tmp_path)
    assert len(calls) == 1 and second['generation_attempts'] == 0
    assert second['window_cache_hits'] == 1 and second['generated_tokens'] == 0
    assert resumed['chunks'][0]['segments'] == original['chunks'][0]['segments']


def test_saved_schedule_survives_a_changed_free_memory_plan(fake_gpu, tmp_path, monkeypatch):
    torch = fake_gpu
    original_plan = worker.plan_windows
    planned = []
    def capacity_plan(*args, **kwargs):
        value = original_plan(*args, **kwargs)
        planned.append(1)
        value.update(mode='context_windows', count=3 if len(planned) == 1 else 2)
        return value
    monkeypatch.setattr(worker, 'plan_windows', capacity_plan)
    calls = []
    def generate(**kwargs):
        calls.append(1)
        return torch.cat([kwargs['input_ids'], torch.tensor([[7, 151645]])], dim=1)
    audio = noisy(900)
    first, _ = run(audio, Processor(), generate, 13.3 * GIB, tmp_path, tmp_path/'checkpoints')
    second, _ = run(audio, Processor(), generate, 12.5 * GIB, tmp_path, tmp_path/'checkpoints')
    assert len(calls) == first['application_chunk_count'] == second['application_chunk_count'] == 3
    assert second['window_plan']['checkpoint_schedule_reused'] and second['window_cache_hits'] == 3
    assert second['generation_attempts'] == 0


@pytest.mark.parametrize('samples, tokens', [(1, 101), (1279, 101), (1280, 101), (1281, 102),
                                           (480000, 475), (480001, 476), (960000, 850)])
def test_planning_counts_partial_blocks_without_processing_audio(samples, tokens):
    processor = Processor()
    assert worker.planning_prompt_length(processor, samples, []) == tokens
    assert processor.lengths == []


def test_report_5060_input_exceeds_limit_but_windows_cover_every_sample(fake_gpu, tmp_path):
    torch = fake_gpu
    # The report's exact sample count. A zero-stride view avoids a giant test fixture.
    samples = 207029589
    audio = np.broadcast_to(np.array([0.1], np.float32), (samples,))
    processor = Processor()
    assert worker.planning_prompt_length(processor, samples, []) > 131072
    with pytest.raises(ValueError, match='exceeds max_length=131072'):
        worker.prompt_inputs(processor, audio, [], 131072)
    processor.lengths.clear()
    calls = []
    def generate(**kw):
        calls.append(kw['input_ids'].shape[1])
        assert calls[-1] + kw['generation_config'].max_new_tokens < 131072
        return torch.cat([kw['input_ids'], torch.tensor([[7, 151645]])], dim=1)
    receipt, payload = run(audio, processor, generate, 5.146 * GIB, tmp_path)
    chunks = payload['chunks']
    assert receipt['complete'] and receipt['window_mode'] == 'context_windows'
    assert len(processor.lengths) == len(calls) == len(chunks) > 1
    assert max(processor.lengths) < samples
    assert chunks[0]['offset'] == 0
    assert round((chunks[-1]['offset'] + chunks[-1]['duration']) * 16000) == samples
    for left, right in zip(chunks, chunks[1:]):
        assert round((left['offset'] + left['duration'] - right['offset']) * 16000) == 20 * 16000


def test_decoder_oom_splits_the_window_instead_of_retrying_it(fake_gpu, tmp_path, monkeypatch):
    torch = fake_gpu
    processor = Processor()
    hook = {}

    def encoder_batching(model, batch_size, progress):
        hook['progress'] = progress            # the real hook marks "generation" after encoding
        return {'batch_size': batch_size}

    monkeypatch.setattr(worker, 'install_encoder_batching', encoder_batching)
    calls = []

    def generate(**kw):
        calls.append(kw['input_ids'].shape[1])
        hook['progress'].set_phase('generation')
        if len(calls) == 1:
            raise torch.cuda.OutOfMemoryError('fixture OOM in prefill')
        return torch.cat([kw['input_ids'], torch.tensor([[7, 151645]])], dim=1)

    receipt, payload = run(noisy(1200), processor, generate, 13.3 * GIB, tmp_path)
    assert [retry['reason'] for retry in receipt['retries']] == ['cuda_oom_window_split']
    assert receipt['retries'][0]['phase'] == 'generation'
    assert len(payload['chunks']) == 2 and receipt['window_mode'] == 'context_windows'
    left, right = payload['chunks']
    assert abs(left['offset'] + left['duration'] - right['offset'] - 20) < 0.01
    assert len(calls) == 3 and calls[1] < calls[0] and calls[2] < calls[0]


def test_decoder_oom_is_not_retried_with_the_same_input(fake_gpu):
    torch = fake_gpu
    calls = []

    def generate(**kw):
        calls.append(1)
        raise torch.cuda.OutOfMemoryError('decoder')

    progress = worker.ExecutionProgress()
    original_set_phase = progress.set_phase
    progress.set_phase = lambda phase: original_set_phase('generation' if phase == 'audio_encoding' and calls else phase)
    processor = Processor()
    inputs, _ = worker.prompt_inputs(processor, noisy(10), [], 131072)
    receipt = {'generation_attempts': 0, 'retries': []}
    calls.append(0)   # the encoder already finished: OOM belongs to the decoder
    with pytest.raises(torch.cuda.OutOfMemoryError):
        worker.generate_full_context(model_with(generate), processor, noisy(10), [], torch.device('cpu'),
                                     torch.bfloat16, progress, receipt, inputs=inputs)
    assert receipt['generation_attempts'] == 1 and receipt['retries'] == []


def test_insufficient_memory_stops_before_any_generate(fake_gpu, tmp_path):
    torch = fake_gpu
    generate = lambda **kw: pytest.fail('generate must not run')
    with pytest.raises(worker.WindowCapacityError, match='显存不足'):
        run(noisy(600), Processor(), generate, 1 * GIB, tmp_path)


def legacy(events, reviews):
    import subtitle_core
    return SimpleNamespace(AUDIO_SAMPLE_RATE=16000, clean_subtitle_text=subtitle_core.clean_subtitle_text,
                           content_only=subtitle_core.content_only,
                           asr_consensus_similarity=subtitle_core.asr_consensus_similarity,
                           record_run_event=lambda kind, **kw: events.append((kind, kw)),
                           add_review_item=lambda *a, **kw: reviews.append(a))


def windowed_payload(audio):
    bounds = [(0.0, 45.0), (25.0, 75.0), (55.0, 100.0)]
    chunks = []
    for index, (start, end) in enumerate(bounds, 1):
        # Window-local native labels: the host is S01, S02, S01 in the three windows.
        host = 'S02' if index == 2 else 'S01'
        guest = 'S01' if index == 2 else 'S02'
        chunks.append({'chunk_id': index, 'offset': start, 'duration': end - start, 'segments': [
            {'start': 12.0, 'end': 16.0, 'speaker': host, 'text': f'主播第{index}段开场'},
            {'start': 22.0, 'end': 26.0, 'speaker': guest, 'text': f'嘉宾第{index}段回应'}]})
    execution = {'sample_count': len(audio), 'sample_rate': 16000, 'complete': True,
                 'task_audio_fingerprint': worker.audio_fingerprint(audio, 16000),
                 'window_mode': 'context_windows', 'windows': [{'index': 1}, {'index': 2}, {'index': 3}]}
    return {'inference_mode': worker.INFERENCE_MODE, 'cache_version': worker.CACHE_VERSION,
            'chunks': chunks, 'execution': execution}


def voiceprints(chunks, *args, **kwargs):
    host, guest = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    vectors = {}
    for index, chunk in enumerate(chunks):
        for row in chunk['segments']:
            vectors[(index, row['speaker'])] = host if '主播' in row['text'] else guest
    return vectors


def test_windows_are_stitched_by_voiceprint_and_flagged_for_review(monkeypatch):
    audio = np.zeros(100 * 16000, np.float32)
    events, reviews = [], []
    monkeypatch.setattr(pipeline, '_compute_chunk_speaker_embeddings', voiceprints)
    payload = windowed_payload(audio)
    result = pipeline._normalize_moss_full_context(copy.deepcopy(payload), audio, legacy(events, reviews))
    hosts = {row['speaker'] for row in result['segments'] if '主播' in row['text']}
    guests = {row['speaker'] for row in result['segments'] if '嘉宾' in row['text']}
    assert len(hosts) == 1 and len(guests) == 1 and hosts != guests
    starts = [row['start'] for row in result['segments'] if '主播' in row['text']]
    assert starts == [12.0, 37.0, 67.0]                 # window offsets applied once
    assert result['provenance']['normalization'] == 'context_windows_voiceprint_stitched'
    assert any(item[1] == '长音频分段识别' for item in reviews)
    assert [kind for kind, _ in events].count('moss_windows_merged') == 1
    assert result['chunks'] == payload['chunks']        # a cached result is stitched again the same way
    again = pipeline._decode_moss_full_context_cache(copy.deepcopy(result), audio, legacy([], []))
    assert again['segments'] == result['segments']


@pytest.mark.parametrize('mutate', [
    lambda p: p['execution'].pop('window_mode'),
    lambda p: p['chunks'][1].update(offset=30.0),
    lambda p: p['chunks'][0].update(offset=1.0),
    lambda p: p['chunks'][2].update(duration=30.0),
    lambda p: p['chunks'].insert(1, copy.deepcopy(p['chunks'][0])),
])
def test_untrusted_windows_are_rejected(monkeypatch, mutate):
    audio = np.zeros(100 * 16000, np.float32)
    monkeypatch.setattr(pipeline, '_compute_chunk_speaker_embeddings', voiceprints)
    payload = windowed_payload(audio)
    mutate(payload)
    with pytest.raises(RuntimeError):
        pipeline._normalize_moss_full_context(payload, audio, legacy([], []))


def test_report_shows_duration_on_failure_and_window_plan(monkeypatch):
    from twobyteasr.recognition import reporting
    report = {'job_id': 'job', 'events': [], 'media': {'name': 'x.mp4'}}
    monkeypatch.setattr(reporting, '_active_report', report)
    reporting.record_media_event('task_audio_ready', job_id='job', seconds=8610.261)
    assert report['media']['audio_seconds'] == 8610.261
    lines = reporting._moss_window_lines({'window_plan': {'mode': 'context_windows', 'count': 4,
                                                          'usable_bytes': int(13.3 * GIB)},
                                          'windows': [{'start': 0, 'end': 2180, 'peak_allocated_gb': 11.9}]})
    assert '计划 4 段' in lines[0] and '11.9 GiB' in lines[0]
    lines = reporting._moss_window_lines({'window_plan': {'mode': 'insufficient', 'usable_bytes': GIB,
                                                          'needed_bytes': 3 * GIB}})
    assert '显存不足' in lines[0]


def test_max_window_override_only_shortens():
    plan = worker.plan_windows(1600, 21300, 131072, int(13.3 * GIB), KV, max_window_seconds='600')
    assert plan['mode'] == 'context_windows' and plan['count'] >= 3 and plan['max_window_override'] == 600
    assert worker.plan_windows(1600, 21300, 131072, int(13.3 * GIB), KV, max_window_seconds='100000')['count'] == 1
    assert worker.plan_windows(1600, 21300, 131072, int(13.3 * GIB), KV, max_window_seconds='junk')['count'] == 1
    # Never below the minimum window.
    assert worker.plan_windows(1600, 21300, 131072, int(13.3 * GIB), KV, max_window_seconds='10')['max_window_override'] == 180
