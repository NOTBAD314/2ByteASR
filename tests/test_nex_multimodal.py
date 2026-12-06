import base64
import io
import json

import pytest
from PIL import Image

from twobyteasr.providers import nex_multimodal as nex, usage_ledger


def parts(request):
    return json.loads(request.body)['messages'][0]['content']


def test_wire_limit_includes_utf8_json_and_escapes():
    prefix = '画面"\\\n'
    base = len(nex.prepare_request(prefix).body)
    prompt = prefix + 'x' * (nex.MAX_BODY_BYTES-base)
    assert len(nex.prepare_request(prompt).body) == 10 * 1024**2
    with pytest.raises(nex.RequestBudgetError):
        nex.prepare_request(prompt+'x', limit=99*1024**2)


def test_sheet_and_encoded_budget():
    tiles = [nex.FrameImage(index*1750, Image.new('RGB', (256, 144), color))
             for index, color in enumerate(('red', 'blue'))]
    fitted = nex.prepare_request('看图', frames=tiles, limit=30_000)
    assert len(fitted.body) <= 30_000 and fitted.frame_times == (0, 1750)
    url = parts(fitted)[1]['image_url']['url']
    with Image.open(io.BytesIO(base64.b64decode(url.split(',')[1]))) as sheet:
        assert sheet.width > sheet.height and sheet.getpixel((sheet.width//4, sheet.height//2))[0] > 200
        assert sheet.crop((0, sheet.height-34, sheet.width, sheet.height)).convert('L').getextrema()[1] > 180
    with pytest.raises(nex.RequestBudgetError):
        nex.prepare_request('看图', frames=tiles, limit=400)


def test_local_large_data_image_recompresses():
    buffer = io.BytesIO()
    Image.effect_noise((1024, 768), 85).save(buffer, 'PNG')
    uri = 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()
    result = nex.prepare_request('read', image=uri, limit=75_000)
    assert len(result.body) <= 75_000 and 'data:image/jpeg' in parts(result)[1]['image_url']['url']


def test_video_slices_fall_back_to_stamped_sheet(tmp_path, monkeypatch):
    def versions(clip, scratch):
        assert (clip.start_ms, clip.end_ms) == (4200, 9400)
        yield 'video', b'v'*100_000
        yield 'sheet', [nex.FrameImage(4200, Image.new('RGB', (80, 80)))]
    monkeypatch.setattr(nex, '_video_versions', versions)
    result = nex.prepare_request('range', video=nex.Clip(tmp_path/'movie.webm', 4200, 9400), limit=25_000)
    assert result.mode == 'sheet' and result.frame_times == (4200,)


@pytest.mark.parametrize('kind,url', [('video', 'https://example.com/录制.webm'), ('image', 'https://example.com/p.png'),
                                      ('video', 'data:video/mp4;base64,AAAA'), ('video','data:video/webm;base64,AAAA')])
def test_media_forms(kind, url):
    assert parts(nex.prepare_request('问', **{kind:url}))[1][kind+'_url']['url'] == url
    with pytest.raises(ValueError):
        nex.prepare_request('问', image='https://127.0.0.1/test')


def test_attempt_uses_sent_bytes_real_usage_and_one_dispatch(tmp_path, monkeypatch):
    path = tmp_path/'usage.db'
    monkeypatch.setenv('TWOBYTEASR_USAGE_DB', str(path))
    class Reply:
        status_code = 200
        def json(self):
            return {'choices':[{'message':{'content':'OK'}}], 'usage':{'prompt_tokens':1000, 'completion_tokens':100,
                    'prompt_tokens_details':{'cached_tokens':200}}}
    calls = []
    def post(endpoint, **args):
        calls.append((endpoint, args))
        return Reply()
    client = nex.NexMultimodalClient('testing-key', post=post)
    request = nex.prepare_request('勿记录此正文')
    assert client.complete(request) == 'OK'
    assert calls[0][0] == 'https://api.mosi.cn/v1/chat/completions'
    assert calls[0][1]['data'] is request.body and not calls[0][1]['allow_redirects']
    with pytest.raises(nex.RequestBudgetError):
        client.complete(nex.PreparedRequest(b'x'*(nex.MAX_BODY_BYTES+1), 'text'))
    Reply.status_code = 413
    with pytest.raises(RuntimeError, match='413'):
        client.complete(request)
    assert len(calls) == 2 and usage_ledger.flush()
    rows = usage_ledger.read_rows(path)
    assert len(rows) == 2
    success = next(row for row in rows if row['status']=='received')
    assert float(success['cost']['low']) == pytest.approx(.0005796) and success['cost']['currency']=='CNY'
    assert '勿记录此正文' not in str(rows) and 'testing-key' not in str(rows)


def test_catalog_and_provider_scoping(monkeypatch):
    from twobyteasr.providers import ai_providers, api_setup_catalog, llm_config
    guide = next(guide for guide in api_setup_catalog.ASR_GUIDES if guide.key=='mosi_moss_pro')
    assert nex.MODEL in guide.visual_models and all(nex.MODEL not in str(choice) for choice in guide.models)
    captured = []
    monkeypatch.setattr(llm_config, 'read_asr_api_key', lambda provider, base: (captured.append((provider, base)) or ('fake','test')))
    assert ai_providers.nex_visual_client({'models':{'qwen_asr_api_provider':'other', 'qwen_asr_api_url':'https://other.example'}}).endpoint.startswith(nex.API_BASE)
    assert captured == [('mosi_moss_pro', nex.API_BASE)]
