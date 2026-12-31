import numpy as np
import pytest

from twobyteasr.providers.recording_catalog import SERVICES
from twobyteasr.providers.recording_pipeline import recognize, split_overlap, rows_for, windows
from twobyteasr.providers.llm_config import validate_qwen_asr_endpoint
from twobyteasr.recognition.asr import api_uploads_whole_file
from twobyteasr.recognition.asr_capabilities import cloud_capability
from twobyteasr.recognition.speaker_strategy import speakers_turned_off


@pytest.mark.parametrize('provider', SERVICES)
def test_selection(provider):
    from twobyteasr.app.ui import ASR_API_PRESETS
    from twobyteasr.local_models.model_workshop import model_for_backend
    from twobyteasr.providers.api_setup_catalog import guide_for
    e = dict(ASR_API_PRESETS[provider], provider=provider)
    assert model_for_backend('primary','api',provider).api_preset == provider
    assert guide_for(provider).models[0].model == e['model']
    assert api_uploads_whole_file(e)
    assert cloud_capability(e).native_speakers == (provider!='fun_flash')
    assert speakers_turned_off({'models':dict(primary_asr_backend='api',qwen_asr_api_provider=provider)}) == (provider=='fun_flash')
    validate_qwen_asr_endpoint(e, require_key=False)
    for k,value in [('url','https://example.org'),('model','scribe_v2'),('protocol','openai_transcription')]:
        with pytest.raises(RuntimeError):
            validate_qwen_asr_endpoint(dict(e,**{k:value}),require_key=False)


@pytest.mark.parametrize('left,right', [((9.94,10.10),(.60,.80)),((9.85,10.05),(.70,.90))])
def test_both_views_of_same_exclamation(left,right):
    a,b=(0,172000,0,160000),(148000,320000,160000,320000)
    x,y=[dict(text='喂！',words=[dict(text='喂！',start=l,end=h)]) for l,h in (left,right)]
    i,j=split_overlap(x,y,a,b)
    rows=rows_for(x,a,0,2,(None,i))+rows_for(y,b,1,2,(j,None))
    assert [row['text'] for row in rows]==['喂！']


def test_unresolved_overlap_is_not_a_silent_completion():
    x=dict(text='喂',words=[dict(text='喂',start=9.9,end=10.1)])
    with pytest.raises(ValueError):
        split_overlap(x,dict(words=[]),(0,172000,0,160000),(148000,320000,160000,320000))


def test_long_virtual_timeline():
    audio=np.broadcast_to(np.float32(0),(6*3600*16000,))
    parts=windows(audio,True,lambda:None)
    assert parts[0][2]==0 and parts[-1][3]==len(audio)
    assert all(b-a<=300*16000 and a<=lo<hi<=b for a,b,lo,hi in parts)
    assert all(x[3]==y[2] and x[1]-y[0]==24000 for x,y in zip(parts,parts[1:]))


def test_native_worker_cancel_and_partial(tmp_path,monkeypatch):
    from twobyteasr.providers import fun_flash
    e=dict(SERVICES['fun_flash'].preset('fun_flash'),provider='fun_flash',api_key='dummy')
    audio=np.zeros(260*16000,dtype=np.float32)
    events=[]
    calls=[]
    def fake(**kw):
        calls.append(kw['checkpoint'])
        if len(calls)==2:
            raise TimeoutError()
        return dict(text='甲', words=[dict(text='甲',start=1,end=1.3)])
    monkeypatch.setattr(fun_flash,'transcribe',fake)
    def invoke(check):
        return recognize(audio,e,tmp_path,{'workers':1},lambda *a:events.append(a),check,lambda *a:None,lambda *a:None)
    with pytest.raises(InterruptedError):
        invoke(lambda: (_ for _ in ()).throw(InterruptedError()))
    assert not calls
    with pytest.raises(TimeoutError):
        invoke(lambda:None)
    assert len(calls)==2 and not any(e[0]=='completed' for e in events)


def test_numbers():
    from twobyteasr.subtitle_rules.number_fidelity import format_numbers
    for a,b in [('十亿','10亿'),('一千二百三十四','1234'),('150000','15万')]:
        assert format_numbers(a)[0]==b


def test_mai_point_punctuation_retains_transcript():
    from twobyteasr.recognition.asr import _extract_transcription_words
    payload=dict(text='啊？',words=[dict(word='啊',start=.1,end=.3),dict(word='？',start=.3,end=.3)])
    assert [w['text'] for w in _extract_transcription_words(payload)]==['啊']
    assert payload['text']=='啊？' and len(payload['words'])==2
    for word in ('啊','0','A'):
        payload['words'][1]['word']=word
        with pytest.raises(ValueError):
            _extract_transcription_words(payload)

def test_sentence_cannot_disappear_at_seam():
    x=dict(text='喂',words=[],segments=[dict(text='喂',start=9.9,end=10.1)])
    with pytest.raises(ValueError):
        split_overlap(x,dict(words=[]),(0,172000,0,160000),(148000,320000,160000,320000))


def test_untimed_percent_is_not_punctuation():
    from twobyteasr.recognition.asr import _extract_transcription_words
    with pytest.raises(ValueError):
        _extract_transcription_words(dict(text='15',words=[dict(word='%',start=.3,end=.3)]))
