import hashlib
import json
from pathlib import PureWindowsPath

import numpy as np
import pytest

import subtitle_core
from twobyteasr.recognition import asr, paid_asr_cache as cache
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context


def endpoint(root):
    return dict(provider='openrouter_word', protocol='openrouter_verbose_json', model='microsoft/mai-transcribe-2.5',
                url='https://example.invalid/v1/audio/transcriptions', api_key='fake', audit_root=str(root))


def addresses(tmp_path, ep=None):
    ep = ep or endpoint(tmp_path)
    pcm = np.full(1600, .25, dtype=np.float32)
    paid = cache.PaidChunks(tmp_path, ep, '', 'zh')
    return paid, paid.path(pcm, 0, 0., .1, 0, len(pcm)), pcm


def test_atomic_filename_and_full_keys(tmp_path):
    paid, address, pcm = addresses(tmp_path)
    paid.save(address, response='saved')
    receipt, = tmp_path.rglob('*.json')
    prefix = PureWindowsPath('C:/Users') / ('u'*20) / 'AppData/Local/2ByteASR/cache' / ('a'*24) / 'speaker-evidence'
    temporary = prefix / receipt.relative_to(tmp_path).parent / (receipt.name + '.' + 'a'*32 + '.tmp')
    print('Temporary MAI cache path length', len(str(temporary)))
    assert len(str(temporary)) <= 240
    assert len(receipt.parent.name) <= 24 and len(receipt.name) <= 24
    saved = json.loads(receipt.read_text('utf8'))
    assert len(saved['key']) == len(saved['scope']) == 64 and 'fake' not in str(saved)
    for field in ('key','scope'):
        wrong = dict(saved)
        wrong[field] = saved[field][:24] + ('0' if saved[field][24] != '0' else '1') + saved[field][25:]
        receipt.write_text(json.dumps(wrong),'utf8')
        assert not paid.read(address)
    receipt.write_text(json.dumps(saved),'utf8')
    assert paid.read(address)['response'] == 'saved'


def test_previous_full_length_receipt_is_reused(tmp_path):
    ep=endpoint(tmp_path)
    paid, address, pcm=addresses(tmp_path, ep)
    scope = cache._digest([{k:v for k,v in ep.items() if k!='audit_root'}, '', 'zh'])
    key = cache._digest([hashlib.sha256(pcm.tobytes()).hexdigest(), pcm.dtype.str, len(pcm), 0, 0., .1, 0, len(pcm)])
    old=tmp_path/'mai-paid-v1'/scope/(key+'.json')
    old.parent.mkdir(parents=True)
    value=dict(response='old')
    old.write_text(json.dumps(dict(key=key, digest=cache._digest(value), value=value)),'utf8')
    assert paid.read(address) == value


@pytest.mark.parametrize('failure', ['paid_receipt', 'audit_after_post'])
def test_paid_receipt_oserror_does_not_discard_response_or_repost(tmp_path, monkeypatch, caplog, failure):
    import requests
    calls=[]
    def blocked(*args, **kwargs):
        raise OSError('simulated Windows path limit')
    def post(*args, **kwargs):
        calls.append(1)
        return type('Response', (), dict(status_code=200, reason='OK', json=lambda self: {
            'text':'已收到','segments':[dict(start=0.,end=.1,text='已收到')]}))()
    if failure == 'paid_receipt':
        monkeypatch.setattr(cache.PaidChunks, 'save', blocked)
    else:
        from twobyteasr.recognition import speaker_evidence
        write = speaker_evidence.save_speaker_evidence
        def fails_after_post(*args):
            if calls:
                blocked()
            return write(*args)
        monkeypatch.setattr(speaker_evidence, 'save_speaker_evidence', fails_after_post)
    monkeypatch.setattr(requests,'post',post)
    monkeypatch.setattr(asr, 'CLOUD_BATCH_WORKERS', 1)
    with activate_runtime_context(RuntimeContext(requested_language='zh')):
        rows = asr._transcribe_qwen_api('none.wav',[dict(start=0.,end=.1,audio=(np.zeros(1600),16000))],
                                        _endpoint=endpoint(tmp_path),_context='')
    assert [r['text'] for r in rows]==['已收到'] and calls == [1]
    assert '缓存' in caplog.text
