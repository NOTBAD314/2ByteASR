import json
import sys
from types import SimpleNamespace as NS

import pytest


@pytest.mark.parametrize('values', [[{'text':'first'}, {'text':''}], [{'text':'first'}]])
def test_worker_keeps_empty_window_but_rejects_missing_response(tmp_path, monkeypatch, values):
    import firered_llm_worker as w
    from twobyteasr import model_integrity
    manifest, output = tmp_path/'manifest.json', tmp_path/'out.json'
    manifest.write_text(json.dumps({'jobs':[{'segment_id':i,'path':'fake.wav'} for i in (0,1)]}))
    monkeypatch.setattr(w, 'parse_args', lambda: NS(manifest=manifest, output=output, model_dir=tmp_path))
    monkeypatch.setattr(model_integrity, 'verify_model_files', lambda *a, **k: None)
    monkeypatch.setattr(w, '_cuda_snapshot', lambda *_: {})
    monkeypatch.setitem(sys.modules, 'torch', NS(cuda=NS(is_available=lambda:True,empty_cache=lambda:None,ipc_collect=lambda:None)))
    fake_model = NS(transcribe=lambda *args: values)
    monkeypatch.setitem(sys.modules, 'fireredasr2s.fireredasr2', NS(
        FireRedAsr2=NS(from_pretrained=lambda *args:fake_model), FireRedAsr2Config=lambda **kwargs:kwargs))
    monkeypatch.setattr(sys, 'path', list(sys.path))
    if len(values)==1:
        with pytest.raises(RuntimeError):
            w.main()
        assert not output.exists()
    else:
        w.main()
        assert json.loads(output.read_text())['results'] == [
            {'segment_id':0, 'text':'first'}, {'segment_id':1, 'text':''}]
