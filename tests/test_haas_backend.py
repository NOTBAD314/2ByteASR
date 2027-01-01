"""Contracts for the fixed Japanese model and its native clock."""
import pytest

from twobyteasr.recognition.asr_capabilities import LOCAL, issue
from twobyteasr.recognition.haas_backend import configuration, parse_transcription


def test_haas_rejects_unknown_or_other_primary_languages():
    item = LOCAL['haas_ja']
    assert item.languages == {'ja'} and item.manual_field is None
    assert not issue('haas_ja', 'ja')
    for language in ('en', 'zh', 'auto'):
        assert issue('haas_ja', language, strict=False)


def test_haas_offsets_are_milliseconds_and_fallback_ticks_are_centiseconds():
    payload = {'crispasr': {'language': 'en'}, 'transcription': [
        {'text': '日本語', 'offsets': {'from': 100, 'to': 660}, 'words': [
            {'text': '日', 'offsets': {'from': 100, 'to': 220}, 't0': 1, 't1': 2},
            {'text': '本', 't0': 22, 't1': 56},
            {'text': '語', 't0': 56, 't1': 66},
            {'text': '。', 't0': 66, 't1': 66},
        ]},
    ]}
    row, = parse_transcription(payload, 160000, 176000)
    assert row['text'] == '日本語'
    assert row['start'] == pytest.approx(10.1)
    assert row['end'] == pytest.approx(10.66)
    assert 'language' not in row
    assert [token['text'] for token in row['tokens']] == ['日', '本', '語']
    assert [token['start'] for token in row['tokens']] == pytest.approx([10.1, 10.22, 10.56])


def test_haas_missing_or_out_of_range_clock_fails_and_silence_stays_empty():
    assert parse_transcription({'transcription': []}, 0, 16000) == []
    with pytest.raises(ValueError, match='PCM'):
        parse_transcription({'transcription': [{'text': '日本語', 't0': 0, 't1': 120}]}, 0, 16000)
    with pytest.raises(ValueError, match='transcription'):
        parse_transcription({}, 0, 16000)


def test_haas_variant_identity_is_frozen_in_primary_and_review_caches():
    from twobyteasr.recognition.cache import cache_stage_signature
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    def signatures(precision, device):
        models = {'haas_quantization': precision, 'haas_device': device, 'qwen_asr_backend': 'haas_ja'}
        context = RuntimeContext(asr_settings_snapshot={'models': models}, requested_language='ja')
        with activate_runtime_context(context):
            return tuple(cache_stage_signature(stage) for stage in ('primary_haas_ja', 'qwen'))

    assert signatures('q8_0', 'cpu') != signatures('q4_k', 'cpu')
    assert signatures('q8_0', 'cpu') != signatures('q8_0', 'cuda')
    assert configuration({}).model_key == 'haas_ja_q8_0'


def test_workshop_requires_current_inference_for_selected_precision_and_device(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from twobyteasr.local_models import haas_preparation as setup
    from twobyteasr.local_models import haas_runtime

    model_root = tmp_path / 'Models'
    monkeypatch.setattr(setup, 'get_runtime_paths', lambda: SimpleNamespace(
        model_root=model_root, user_data_root=tmp_path))
    cpu = tmp_path / 'cpu' / 'crispasr.exe'
    cpu.parent.mkdir()
    monkeypatch.setattr(setup, 'runtime_executable', lambda device: cpu if device == 'cpu' else None)
    for name in haas_runtime.runtime_files('cpu'):
        cpu.with_name(name).write_bytes(b'fixture')
    config = configuration({})
    weight = setup._model_path(config)
    weight.parent.mkdir(parents=True)
    weight.write_bytes(b'fixture')
    assert setup.readiness(config) == 'inference_pending'
    receipt = setup._receipt(config)
    receipt.parent.mkdir()
    receipt.write_text(json.dumps(dict(inference_verified=True, identity=setup._identity(config))), 'utf-8')
    assert setup.readiness(config) == 'installed'
    assert setup.readiness(configuration({'models': {'haas_device': 'cuda'}})) == 'runtime_missing'
    weight.write_bytes(b'changed size')
    assert setup.readiness(config) == 'inference_pending'
    cpu.with_name('openblas.dll').unlink()
    assert setup.readiness(config) == 'runtime_missing'


def test_workshop_has_one_haas_card_with_three_pinned_downloads():
    from twobyteasr.local_models.model_workshop import CANONICAL_MODEL_ORDER, MODELS
    from twobyteasr.model_integrity import load_dependency_lock
    from twobyteasr.recognition.haas_backend import VARIANTS

    card, = [item for item in MODELS if item.key == 'haas_ja']
    assert CANONICAL_MODEL_ORDER.count(card.key) == 1
    assert dict(card.adapter_bindings) == {'primary':'haas_ja', 'review':'haas_ja', 'timeline':'haas_native'}
    entries = [load_dependency_lock()['models'][key] for key in VARIANTS.values()]
    assert len({entry['path'] for entry in entries}) == 3
    assert all(len(entry['required_files']) == 1 and entry['sha256'] for entry in entries)


def test_completed_haas_batch_resumes_without_redecoding(monkeypatch, tmp_path):
    import numpy as np
    from twobyteasr.recognition import haas_backend
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.storage import storage_service

    choices = configuration({})
    spans = [(0, 1600)]
    pcm = np.zeros(1600, dtype='float32')
    context = RuntimeContext(requested_language='ja')
    calls = []
    monkeypatch.setattr(storage_service, 'register_cache', lambda *args, **kwargs: None)
    monkeypatch.setattr(haas_backend, '_decode_batch',
                        lambda *args: calls.append(args[1]) or [{'start': 0., 'text': '日本語'}])

    def decode():
        return haas_backend._decode_or_resume(pcm, spans, choices, None, None, lambda: None, tmp_path, context)

    assert decode() == decode()
    assert calls == [spans]
    pcm[-1] = 0.5
    assert decode()
    assert calls == [spans, spans]


def test_haas_review_dispatch_uses_task_language_and_shared_audio(monkeypatch):
    from twobyteasr.recognition import asr, haas_backend
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    audio = object()
    spans = [{'start': 0., 'end': 1.}]
    calls = []
    monkeypatch.setattr(haas_backend, 'transcribe',
                        lambda data, regions, context: calls.append((data, regions, context.requested_language))
                        or [{'text': '日本語'}])
    with activate_runtime_context(RuntimeContext(requested_language='ja')):
        assert asr.transcribe_qwen_reference('fixture.wav', spans, audio, backend_override='haas_ja')
    with activate_runtime_context(RuntimeContext(requested_language='en')):
        assert asr.transcribe_qwen_reference('fixture.wav', spans, audio, backend_override='haas_ja') == []
    assert calls == [(audio, spans, 'ja')]


def _card(monkeypatch, *, driver=True, ready=True):
    from twobyteasr.recognition import haas_backend
    from twobyteasr.system import vram_check
    monkeypatch.setattr(vram_check, 'nvidia_driver_installed', lambda: driver)
    monkeypatch.setattr(haas_backend, 'card_ready', lambda quantization: ready)
    return haas_backend


def test_the_card_is_used_by_itself_also_with_the_settings_saved_before(monkeypatch):
    from twobyteasr.storage.settings import DEFAULT_SETTINGS
    haas = _card(monkeypatch)
    # Every settings file saved before 2027-01-01 says "cpu": that was the default, nobody chose it.
    for saved in ({}, {'models': {'haas_device': 'cpu'}}, {'models': {'haas_device': 'auto'}}, DEFAULT_SETTINGS):
        assert (configuration(saved).device, haas.card_waits(saved)) == ('cuda', False)
    assert configuration({'models': {'haas_device': 'cpu_only'}}).device == 'cpu'
    _card(monkeypatch, ready=False)
    assert configuration({}).device == 'cpu' and haas.card_waits({})
    assert not haas.card_waits({'models': {'haas_device': 'cpu_only'}})
    assert configuration({'models': {'haas_device': 'cuda'}}).device == 'cuda'
    _card(monkeypatch, driver=False, ready=False)
    assert not haas.card_waits({})


@pytest.mark.parametrize('device,survives', [('auto', True), ('cpu', True), ('cuda', False)])
def test_a_card_that_fails_is_followed_by_the_processor_unless_the_user_chose_it(monkeypatch, capsys, device, survives):
    import numpy as np
    from twobyteasr.recognition import cache
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    haas = _card(monkeypatch)
    used, events = [], []

    def decode(audio, batch, config, *rest):
        used.append(config.device)
        if config.device == 'cuda':
            raise RuntimeError('out of memory')
        return [{'start': first / 16000, 'text': '日本語'} for first, _ in batch]

    monkeypatch.setattr(haas, 'bundle', lambda config: (config.device, None))
    monkeypatch.setattr(haas, '_decode_batch', decode)
    monkeypatch.setattr(haas, 'BATCH_WINDOWS', 1)
    monkeypatch.setattr(cache, 'record_run_event', lambda name, **values: events.append((name, values)))
    context = RuntimeContext(asr_settings_snapshot={'models': {'haas_device': device}}, requested_language='ja',
                             task_language='ja')
    regions = [{'start': 0., 'end': 20.}, {'start': 40., 'end': 60.}]
    with activate_runtime_context(context):
        if not survives:
            with pytest.raises(RuntimeError, match='out of memory'):
                haas.transcribe(np.zeros(60 * 16000, 'float32'), regions, context)
            return
        rows = haas.transcribe(np.zeros(60 * 16000, 'float32'), regions, context)
    assert used == ['cuda', 'cpu', 'cpu']           # the card is not asked again for the rest
    assert len(rows) == 2 and [name for name, _ in events if name == 'haas_card_failed'] == ['haas_card_failed']
    assert events[-1][1]['device'] == 'cpu'
    assert '改用 CPU 接着识别' in capsys.readouterr().out


def test_stopping_the_task_on_the_card_does_not_start_it_again_on_the_processor(monkeypatch):
    import numpy as np
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.service import CancelledError
    haas = _card(monkeypatch)
    used = []

    def decode(audio, batch, config, *rest):
        used.append(config.device)
        raise CancelledError('stop')

    monkeypatch.setattr(haas, 'bundle', lambda config: (config.device, None))
    monkeypatch.setattr(haas, '_decode_batch', decode)
    context = RuntimeContext(asr_settings_snapshot={}, requested_language='ja', task_language='ja')
    with activate_runtime_context(context), pytest.raises(CancelledError):
        haas.transcribe(np.zeros(16000, 'float32'), [{'start': 0., 'end': 1.}], context)
    assert used == ['cuda']


def test_preparing_tries_the_card_and_leaves_the_processor_when_the_card_cannot(monkeypatch):
    from twobyteasr.local_models import haas_preparation as setup
    _card(monkeypatch)
    tried = []

    def prepare(config, source, verify_only, import_path=None):
        tried.append(config.device)
        if config.device == 'cuda':
            raise RuntimeError('no CUDA')

    monkeypatch.setattr(setup, '_prepare', prepare)
    monkeypatch.setattr(setup, '_weights_present', lambda config: True)
    assert setup.main(['--model', 'haas_ja_q8_0', '--device', 'auto']) == 0
    assert tried == ['cuda', 'cpu']
    monkeypatch.setattr(setup, '_weights_present', lambda config: False)     # the download failed, not the card
    assert setup.main(['--model', 'haas_ja_q8_0', '--device', 'auto']) == 1
    assert tried == ['cuda', 'cpu', 'cuda']
    _card(monkeypatch, driver=False)
    assert setup.main(['--model', 'haas_ja_q8_0', '--device', 'auto']) == 0
    assert tried[-1] == 'cpu'


def test_the_list_offers_the_card_only_while_the_processor_does_its_work(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.local_models import model_workshop as workshop
    from twobyteasr.recognition import haas_backend
    from twobyteasr.system import vram_check
    page = SimpleNamespace(_cards={'haas_ja': SimpleNamespace(model=next(m for m in workshop.MODELS if m.key == 'haas_ja'))},
                           runtime_settings={'models': {'haas_device': 'cpu'}}, _installed={'haas_ja_q8_0'},
                           _active_download_dialog=lambda key: None)
    page._active_haas_variant = lambda model: workshop.ModelWorkshopPage._active_haas_variant(page, model)
    offer = lambda: workshop.ModelWorkshopPage._haas_card_offer(page)
    state = dict(ready=False, driver=True)
    monkeypatch.setattr(workshop, 'model_platform_available', lambda model: True)
    monkeypatch.setattr(haas_backend, 'card_ready', lambda quantization: state['ready'])
    monkeypatch.setattr(vram_check, 'nvidia_driver_installed', lambda: state['driver'])
    assert offer() == '544.18 MiB'
    page._active_download_dialog = lambda key: object()
    assert offer() == ''                                       # it is being downloaded
    page._active_download_dialog = lambda key: None
    page._installed = set()
    assert offer() == ''                                       # a first download brings the card along
    page._installed = {'haas_ja_q8_0'}
    state['ready'] = True
    assert offer() == ''
    state.update(ready=False, driver=False)
    assert offer() == ''
    state['driver'] = True
    page.runtime_settings['models']['haas_device'] = 'cpu_only'
    assert offer() == ''                                       # the user's own choice
