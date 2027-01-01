"""Optional CPU re-extraction of the frozen ECAPA scores on Windows.

Run with -m tests.w16_ecapa_control and TWOBYTEASR_W11_MODEL_ROOT set.
No enrollment. Only the documented synthetic voices can be reference voices.
The single FLEURS example in assets/diagnostics/README.txt is a negative probe.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic


def main():
    import numpy as np
    import soundfile as sf
    from twobyteasr.test_isolation import install_pytest_network_guard
    from twobyteasr.recognition.speaker_vault_audio import EcapaEmbedder
    from tests.w16_evidence_headed import speech
    from tests.w16_offline_evaluation import FIXTURES, ROOT, verify_inputs

    install_pytest_network_guard()
    verify_inputs()
    data = json.loads((FIXTURES / 'ecapa-replay.json').read_text(encoding='utf8'))
    worker = ROOT / 'speaker_embed_worker.py'
    model = Path(os.environ['TWOBYTEASR_W11_MODEL_ROOT']) / 'spkrec-ecapa-voxceleb'
    if hashlib.sha256(worker.read_bytes()).hexdigest() != data['worker_sha256']:
        raise ValueError('different speaker worker')
    signals = {}
    for lang in ('zh', 'en', 'ja'):
        samples, rate = sf.read(ROOT / 'assets' / 'diagnostics' / f'speech_{lang}.wav', dtype='float32')
        assert rate == 16000
        signals[lang] = samples[:48000] / samples[:48000].std() * .05
    with TemporaryDirectory(prefix='w16-control-') as directory:
        signals['Huihui'] = speech(Path(directory), 'Huihui', '终于拿到月影剑了！')
        signals['Zira'] = speech(Path(directory), 'Zira', 'Where did you find it?')
    audio = np.load(FIXTURES / 'overlap-w11' / 'audio.npy', allow_pickle=False)
    signals.update(zip(('mix', 'stemB', 'stemA'), audio, strict=True))
    for key, samples in signals.items():
        if hashlib.sha256(samples.astype('<f4').tobytes()).hexdigest() != data['signals'][key]:
            raise ValueError(f'different input or Windows voice: {key}')
    started = monotonic()
    embed = EcapaEmbedder(sys.executable, str(worker), str(model),
                          cancel_check=lambda: monotonic() - started > 120)
    vectors = dict(zip(signals, embed.batch(list(signals.values()), 16000), strict=True))
    errors = []
    for row in data['trials']:
        assert 'ja' not in row['gallery']
        scores = sorted(((float(vectors[row['query']] @ vectors[person]), person)
                         for person in row['gallery']), reverse=True)
        assert scores[0][1] == row['top1']
        errors.append(abs(scores[0][0] - row['score']))
        if row['top2'] is not None:
            assert scores[1][1] == row['top2']
            errors.append(abs(scores[1][0] - row['runner_up']))
    print(json.dumps(dict(clips=len(signals), trials=len(data['trials']), seconds=monotonic()-started,
                          max_absolute_error=max(errors))))
    assert max(errors) < 1e-4


if __name__ == '__main__':
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_DATASETS_OFFLINE='1',
                      HF_HUB_DISABLE_TELEMETRY='1', CUDA_VISIBLE_DEVICES='')
    main()
