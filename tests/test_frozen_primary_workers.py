import sys
from pathlib import Path

import numpy as np
import pytest
import subtitle_core
from twobyteasr.recognition import asr


@pytest.mark.parametrize('backend', ['paraformer','whisper_turbo'])
def test_frozen_primary_runs_in_managed_interpreter(monkeypatch, tmp_path, backend):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(asr, '_main_worker_python', lambda: sys.executable)
    monkeypatch.setattr(asr, 'SCRIPT_DIR', str(Path(asr.__file__).parents[2]))
    monkeypatch.setattr(asr, 'resolve_whisper_local_source', lambda: str(tmp_path))
    monkeypatch.setattr(asr, 'resolve_funasr_local_source', lambda key: str(tmp_path))
    def fake(cmd, output, **meta):
        assert cmd[0] == sys.executable and '-I' in cmd
        if backend == 'paraformer':
            return {'results':[{'text':'你好','timestamp':[[10,400],[410,850]]}]}
        return {'results':[{'start':.1,'end':.9,'text':'你好','source':'whisper-large-v3-turbo'}]}
    monkeypatch.setattr(asr,'_run_isolated_asr_worker',fake)
    audio=np.zeros(16000, dtype=np.float32)
    if backend=='paraformer':
        rows=asr.transcribe_paraformer_timeline(audio,force=True)
        assert [(r['text'],r['start']) for r in rows]==[('你',.01),('好',.41)]
    else:
        assert asr.transcribe_whisper_reference('x.wav',[dict(start=0,end=1)],audio)[0]['text']=='你好'


def test_primary_paraformer_surfaces_model_failure(monkeypatch):
    def broken(*a): raise RuntimeError('模型损坏')
    monkeypatch.setattr(asr,'_load_funasr_model',broken)
    with pytest.raises(RuntimeError,match='模型损坏'):
        asr.transcribe_paraformer_timeline(np.zeros(16000,dtype=np.float32),force=True)
