"""Fresh provider delivery must describe the gates used by the real adapter."""
import copy
import json
from types import SimpleNamespace

import jsonschema
import pytest

from twobyteasr import caption_creative_pipeline as pipeline
from twobyteasr.web_theme import WebThemeDocument


def valid_source():
    return dict(name='明确的字幕', palette=dict(primary='#334455', text='#FFFFFF'),
        stageHtml='', stageCss='', cueHtml='<div class="caption">{{text}}</div>',
        cueCss='.caption{font-family:var(--wt-font);font-size:var(--wt-size)}',
        motionSpec=dict(version=1, runtime='gsap', tracks=[dict(selector='.caption',
            phase='build', **{'from': {'opacity': 0}, 'to': {'opacity': 1}})]))


@pytest.mark.parametrize('field,value', [
    ('stageHtml', '<div class="wt-stage"></div>'),
    ('palette', {'primary': '#334455'}),
    ('palette', {'primary': '#fff', 'text': '#FFFFFF'}),
    ('cueHtml', ''),
    ('cueHtml', '<div>fixed text without cue placeholder</div>'),
    ('cueHtml', '<div>{{text}}' + 'x'*8192 + '</div>'),
    ('cueCss', ''),
    ('cueCss', '.caption{font-family:sans-serif}'),
    ('cueCss', '.caption{font-family:var(--wt-font);transition:opacity 1s}'),
    ('cueCss', '.caption{font-family:var(--wt-font);background:url(https://example.invalid/a.png)}'),
    ('cueCss', '.caption{font-family:var(--wt-font)}' + ' '*32769 + '.x{}'),
    ('stageCss', '.x{ANIMATION:spin 1s}'),
    ('appearance', {'fontFamily': 'url(font.woff)'}),
    ('appearance', {'color': '#fff'}),
    ('schema', 'another-theme-format'),
    ('version', 2),
], ids=lambda value: repr(value)[:60])
def test_provider_schema_rejects_known_local_format_failures(field, value):
    source = valid_source()
    source[field] = value
    with pytest.raises(ValueError):
        WebThemeDocument.from_dict(source)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(source, pipeline.WEB_THEME_OUTPUT_SCHEMA)


def test_valid_source_and_authored_examples_remain_accepted():
    from scripts.author_balatro_candidates import candidates
    jsonschema.validate(valid_source(), pipeline.WEB_THEME_OUTPUT_SCHEMA)
    rows = candidates()
    before = copy.deepcopy(rows)
    jsonschema.validate({'candidates': rows}, pipeline.AUTHORED_OUTPUT_SCHEMA)
    assert rows == before


@pytest.mark.parametrize('missing', ['base', 'primary', 'contrast', 'support', 'highlight', 'shadow'])
def test_schema_requires_every_role_already_required_by_adapter(missing):
    from scripts.author_balatro_candidates import candidates
    rows = candidates()
    rows[0]['ColorRole'] = [r for r in rows[0]['ColorRole'] if r['role'] != missing]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({'candidates': rows}, pipeline.AUTHORED_OUTPUT_SCHEMA)


@pytest.mark.parametrize('phase', ['entrance', 'hold', 'exit'])
def test_schema_rejects_empty_semantic_motion(phase):
    from scripts.author_balatro_candidates import candidates
    rows = candidates()
    rows[0]['MotionContract'][phase] = ''
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({'candidates': rows}, pipeline.AUTHORED_OUTPUT_SCHEMA)


def test_actual_provider_prompt_includes_complete_authored_constraints(tmp_path, monkeypatch):
    from twobyteasr.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.provider_service import GLOBAL_PROVIDER_SERVICE
    from twobyteasr.caption_design_trials import CaptionPreferences
    from twobyteasr import font_system
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY, 'selection',
        lambda *a, **k: SimpleNamespace(provider='test', model='test'))
    monkeypatch.setattr(CaptionPreferences, 'read', lambda *a: {})
    monkeypatch.setattr(font_system, 'windows_font_family_names', lambda: [])
    calls = []
    class Client:
        def capabilities(self): return SimpleNamespace(vision=False)
        def complete(self, messages, **kwargs):
            calls.append((messages, kwargs))
            return '{invalid response retained for test'
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE, 'client_for_stage', lambda *a, **k: Client())
    with pytest.raises(Exception):
        pipeline.request_creative_options(SimpleNamespace(cues=[SimpleNamespace(id='x', text='合成字幕')]),
            'x', '三个独立视觉方向', {}, ledger_root=tmp_path)
    assert len(calls) == 1
    prompt = calls[0][0][0]['content']
    for required in ('stageHtml 必须为空字符串', '不得自行创建宿主', '8192', '32768', '400',
                     'HTML 白名单', 'style 属性', 'HTML 注释', '{{words}}', '.wt-w',
                     '主字幕必须绑定 build 和 resolve', '相同DOM标签树合法',
                     'aria-hidden', 'data-semantic-text', '0.03', '0.97', '0.98',
                     'ColorRole', 'data-emphasis'):
        assert required in prompt
    from twobyteasr.authored_generation import direction_schema
    assert calls[0][1]['json_schema'] == direction_schema()
    for required in ('文字从一开始参与','人物不是必需','data-block','4096字节','全画幅','定向重做'):
        assert required in prompt
    assert 'example-carrier' not in prompt
    ledger=json.loads((tmp_path/'ledger.json').read_text('utf8'))
    from twobyteasr.design_guidance import VERSION
    assert ledger['design_skills']['version']==VERSION
