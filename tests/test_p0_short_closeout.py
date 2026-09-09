"""Short, provider-free regressions for the four September 9 P0 defects."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import wave
import numpy as np
import pytest

@pytest.fixture(autouse=True)
def isolated_cli_logs(tmp_path,monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'local'))
    monkeypatch.setenv('APPDATA',str(tmp_path/'roaming'))

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')


def test_separate_mix_retains_longer_lane_after_short_input_eof(tmp_path):
    from twobyteasr.audio_engine import build_audio_mix_command
    from twobyteasr.processes import run_hidden_subprocess
    layers=[]
    for index,seconds in enumerate((1,3)):
        path=tmp_path/f'lane{index}.wav'
        samples=(np.sin(np.arange(48000*seconds)*2*np.pi*(440+index*330)/48000)*4000).astype('<i2')
        with wave.open(str(path),'wb') as stream:
            stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(samples.tobytes())
        layers.append(dict(source_path=str(path),source_ms=0,source_out_ms=seconds*1000))
    command=build_audio_mix_command(Path(__file__).resolve().parents[1]/'tools/ffmpeg/bin/ffmpeg.exe',layers,pcm_format='f32le',separate=True)
    result=run_hidden_subprocess(command,purpose='unequal audio lane regression',timeout=10,capture_output=True,check=True)
    pcm=np.frombuffer(result.stdout,dtype='<f4').reshape(-1,4)
    assert len(pcm)==144000
    assert np.max(np.abs(pcm[-4800:,:2]))==0
    assert np.sqrt(np.mean(pcm[-4800:,2:]**2))>.03


def test_cli_drains_large_stderr_and_finishes_json_without_eof(tmp_path):
    from twobyteasr.ai_providers import GrokCLIProvider
    code=tmp_path/'stream.py'
    code.write_text("import json,sys,time\nsys.stderr.write('x'*200000);sys.stderr.flush()\n"
        "value=json.dumps({'brief':{'safe':True},'concepts':[1,2,3]})\n"
        "sys.stdout.write(json.dumps({'event':'step_update','step_update':{'text_delta':value}}));sys.stdout.flush()\n"
        "time.sleep(20)\n",encoding='utf8')
    provider=GrokCLIProvider(executable=sys.executable)
    started=time.monotonic()
    value=provider._run_cli_stream([sys.executable,str(code)],purpose='fixture streaming request',timeout=4,
        complete_json_early=True,on_stream_event=lambda *_:None)
    assert json.loads(value)['brief']['safe']
    assert time.monotonic()-started<4
    assert provider.last_timings['response_complete']


def test_cli_does_not_accept_truncated_json(tmp_path):
    from twobyteasr.ai_providers import GrokCLIProvider,AIProviderError
    code=tmp_path/'truncated.py'
    code.write_text("import json,sys,time\nprint(json.dumps({'event':'step_update','step_update':{'text_delta':'{\\\"brief\\\":'}}),flush=True)\ntime.sleep(20)\n",encoding='utf8')
    provider=GrokCLIProvider(executable=sys.executable)
    with pytest.raises(AIProviderError,match='超时'):
        provider._run_cli_stream([sys.executable,str(code)],purpose='fixture truncated request',timeout=.7,
            complete_json_early=True,on_stream_event=lambda *_:None)
    assert not provider.last_timings.get('response_complete')


def test_broker_requires_login_button_intent(monkeypatch):
    from twobyteasr.provider_service import ProviderService
    from twobyteasr.ai_providers import AIProviderError
    service=ProviderService()
    monkeypatch.setattr(service,'_runtime_for',lambda *a:pytest.fail('must not create login adapter'))
    with pytest.raises(AIProviderError) as error:service.login({},'polish')
    assert error.value.category=='explicit_login_required'


def test_missing_private_node_never_falls_back_to_path(tmp_path,monkeypatch):
    from twobyteasr.processes import renderer_node_command,renderer_child_environment
    import shutil
    monkeypatch.setattr(shutil,'which',lambda *_:pytest.fail('system Node fallback'))
    with pytest.raises(RuntimeError,match='Runtime 缺失或损坏'):renderer_node_command(tmp_path/'renderer','service.mjs')
    monkeypatch.setenv('NODE_OPTIONS','--inspect=0.0.0.0:9229')
    assert 'NODE_OPTIONS' not in renderer_child_environment()


def test_concepts_checkpoint_survives_second_request_failure(monkeypatch):
    from tests.test_web_theme_compiler import setup
    from twobyteasr import studio_ai
    from twobyteasr.ai_providers import AIProviderError
    raw=(Path(__file__).parent/'fixtures/polar_bear_c40072_concepts.json').read_text(encoding='utf8')
    project,settings,calls,traces=setup(monkeypatch,[raw,AIProviderError('second request timed out',category='timeout')])
    stages=[]
    with pytest.raises(AIProviderError) as error:
        studio_ai.request_web_theme_design(project,'cue','北极熊戴滑雪镜，底部透明字幕',settings,
            request_id='c40072-fixture',stage_event_callback=stages.append)
    checkpoint=error.value.design_checkpoint
    assert len(checkpoint['concepts'])==3 and '北极熊' in json.dumps(checkpoint,ensure_ascii=False)
    assert any(x.get('design')==checkpoint for x in stages)
    assert len({x['request_id'] for x in stages})==2
    assert calls[1][1]['timeout']==pytest.approx(900.,abs=.01)
    assert traces[0]['concepts']==checkpoint['concepts']
    assert error.value.category=='theme_code_timeout'


def test_retry_theme_code_does_not_request_concepts_again(monkeypatch):
    from tests.test_web_theme_compiler import setup,original
    from twobyteasr import studio_ai,web_theme_compiler
    design=json.loads((Path(__file__).parent/'fixtures/polar_bear_c40072_concepts.json').read_text(encoding='utf8'))
    design['selected_concept_id']='ski-bump-lockup'
    project,settings,calls,traces=setup(monkeypatch,[original()])
    # Fixture code gate isolates the transport/retry contract; it is not a
    # claim that a Death Stranding theme satisfies the polar-bear brief.
    monkeypatch.setattr(web_theme_compiler,'code_gate',lambda *a:({'name':'北极熊 fixture'},{}))
    monkeypatch.setattr(web_theme_compiler,'canonical_theme',lambda theme:json.dumps(theme))
    result=studio_ai.request_web_theme_design(project,'cue','北极熊',settings,resume_design=design)
    assert len(calls)==1 and result.selected_concept_id=='ski-bump-lockup'
    assert '滑雪轻撞' in calls[0][0][1]['content']
    assert result.concepts==traces[-1]['concepts']
