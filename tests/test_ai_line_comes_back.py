"""The first use of AI falls into a dead line. When the line is back, the next request is sent (QA F71)."""
import pytest

from twobyteasr.providers import provider_service as service

SOON = getattr(service, 'LINE_AGAIN_SECONDS', 10.) + 1


class Line:
    def __init__(self):
        self.sent, self.error = [], None

    def __call__(self, *_args, **_kwargs):
        self.sent.append(str(self.error or 'answered'))
        if self.error is not None:
            raise self.error
        return '2ByteASR_OK'


def refused(message, category):
    error = RuntimeError(message)
    error.category = category
    return error


@pytest.fixture
def desk(monkeypatch):
    ahead, real = [0.], service.time.monotonic
    monkeypatch.setattr(service.time, 'monotonic', lambda: real() + ahead[0])
    where = dict(base_url='http://127.0.0.1:9/v1', model='qa', protocol='chat_completions')
    models = dict(ai_service='custom', provider_profiles={'custom': where}, group_provider='custom',
                  **{f'group_{key}': value for key, value in where.items()})
    line = Line()
    client = service.ProviderService().client_for_stage({'models': models}, 'group', sender=line)

    def ask():
        before = len(line.sent)
        try:
            client.complete([{'role': 'user', 'content': 'hello'}])
        except Exception as error:                              # noqa: BLE001
            return line.sent[before:], str(error)
        return line.sent[before:], ''
    return line, ask, lambda seconds: ahead.__setitem__(0, ahead[0] + seconds)


@pytest.mark.parametrize('words', ['HTTP 503: server_error', 'HTTP 429: rate limited', 'getaddrinfo failed'])
def test_a_dead_line_is_asked_again(desk, words):
    line, ask, later = desk
    line.error = RuntimeError(words)
    sent, said = ask()
    assert len(sent) == 1 and words in said
    assert ask()[0] == [], 'a batch does not knock at a dead door with every line of it'
    line.error = None
    later(SOON)
    sent, said = ask()
    assert said == '' and sent and set(sent) == {'answered'}


def test_still_dead_stays_refused(desk):
    line, ask, later = desk
    line.error = RuntimeError('HTTP 503: server_error')
    ask()
    later(SOON)
    sent, said = ask()
    assert len(sent) == 1 and '503' in said


def test_a_wrong_key_is_not_tried_again(desk):
    line, ask, later = desk
    line.error = refused('HTTP 401', 'auth_error')
    assert ask()[1]
    line.error = None
    later(3600)
    sent, said = ask()
    assert sent == [] and said


def test_a_slow_service_is_checked_once(desk):
    line, ask, later = desk
    line.error = RuntimeError('timed out')
    ask()
    line.error = None
    later(60)
    assert len(ask()[0]) == 1, 'only the request itself, no second check before it'
