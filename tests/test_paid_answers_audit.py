"""The packaged self-check of recognition may only run on a test profile and only with services on this computer."""
import json

import pytest

from twobyteasr.acceptance import paid_answers_audit as audit


def spec(folder, url):
    path = folder / 'run.json'
    path.write_text(json.dumps(dict(film=str(folder / 'film.mp4'), language='zh', switches={}, models=dict(
        qwen_asr_api_url=url, provider_profiles=dict(custom=dict(base_url=url))))), 'utf-8')
    return path


def test_not_on_the_users_own_data(tmp_path, monkeypatch):
    path = spec(tmp_path, 'http://127.0.0.1:9/v1')
    monkeypatch.delenv('TWOBYTEASR_TEST_ROOT', raising=False)
    with pytest.raises(SystemExit):
        audit.main(str(path))
    (tmp_path / 'other').mkdir()
    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(tmp_path / 'other'))
    with pytest.raises(SystemExit):
        audit.main(str(path))
    assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ['run.json']


@pytest.mark.parametrize('url', ['https://api.example.com/v1', 'http://127.0.0.1.example.com/v1', 'http://localhost.example/v1'])
def test_no_service_outside_this_computer(tmp_path, monkeypatch, url):
    import subtitle_core as legacy
    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(tmp_path))
    before = json.dumps(legacy.RUNTIME_SETTINGS, sort_keys=True, default=str)
    assert audit.main(str(spec(tmp_path, url))) == 1
    assert '127.0.0.1' in json.loads((tmp_path / 'run.result.json').read_text('utf-8'))['error']
    assert json.dumps(legacy.RUNTIME_SETTINGS, sort_keys=True, default=str) == before
