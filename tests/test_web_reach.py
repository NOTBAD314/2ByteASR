"""The one way out for a design's look-ups: a real proxy and a real TLS page on 127.0.0.1, a real netrc, no other address."""
import base64
from datetime import datetime, timedelta, timezone
import json
import socket
import socketserver
import ssl
import threading
import time
from urllib.request import getproxies_environment

import pytest
import requests

from twobyteasr.caption_design import subject_references, visual_research, web_reach

HOST = 'pages.example.org'
SECRET = 'S3cretProxyWord'
NETRC = 'hunter2netrc'


@pytest.fixture(scope='module')
def keys(tmp_path_factory):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    folder, key = tmp_path_factory.mktemp('keys'), ec.generate_private_key(ec.SECP256R1())
    name, now = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'local fixture')]), datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False).sign(key, hashes.SHA256()))
    (folder/'ca.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder/'key.pem').write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return folder


class Listener(socketserver.ThreadingTCPServer):
    """An HTTP proxy that answers for every page itself; ``direct`` leaves the proxy step out."""
    allow_reuse_address = daemon_threads = True

    def __init__(self, keys, pages, direct=False):
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(keys/'ca.pem', keys/'key.pem')
        self.pages, self.direct, self.outer, self.inner = pages, direct, [], []
        super().__init__(('127.0.0.1', 0), Answer)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, *_args):
        pass


class Answer(socketserver.BaseRequestHandler):
    def head(self, link):
        data = b''
        while b'\r\n\r\n' not in data and (more := link.recv(4096)):
            data += more
        return data.decode('latin1')

    def handle(self):
        link, server = self.request, self.server
        if not server.direct:
            server.outer.append(self.head(link))
            link.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
        with server.tls.wrap_socket(link, server_side=True) as link:
            server.inner.append(self.head(link))
            page = server.pages.get(server.inner[-1].split(' ')[1], b'')
            if callable(page):
                return page(link)
            status, kind, body = page if isinstance(page, tuple) else ('200 OK' if page else '404 Not Found', 'Content-Type: text/html; charset=utf-8', page)
            link.sendall(f'HTTP/1.1 {status}\r\n{kind}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode()+body)


@pytest.fixture
def world(keys, monkeypatch, tmp_path):
    """No proxy set, a netrc with a password for every host, and every name known to this computer unusable."""
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'CURL_CA_BUNDLE', 'SSL_CERT_FILE', 'SSL_CERT_DIR'):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setattr(requests.utils, 'getproxies', getproxies_environment)
    monkeypatch.setenv('REQUESTS_CA_BUNDLE', str(keys/'ca.pem'))
    (tmp_path/'netrc').write_text(f'machine {HOST} login bob password {NETRC}\nmachine 127.0.0.1 login bob password {NETRC}\n'
                                  f'default login bob password {NETRC}\n', 'utf8')
    monkeypatch.setenv('NETRC', str(tmp_path/'netrc'))
    real, started = socket.getaddrinfo, []

    def names(host, *args, **kwargs):
        assert host == '127.0.0.1', f'{host} was looked up on this computer'
        return real(host, *args, **kwargs)
    monkeypatch.setattr(socket, 'getaddrinfo', names)

    def start(pages, **kwargs):
        started.append(Listener(keys, pages, **kwargs))
        return started[-1]
    yield start
    for server in started:
        server.shutdown()
        server.server_close()


def ask(path='/', **changes):
    return web_reach.get(f'https://{HOST}{path}', **{**dict(seconds=5, limit=1000), **changes})


def told(exc):
    """Everything an error could show: itself, what caused it, its arguments."""
    seen = []
    while exc:
        seen += [str(exc), repr(exc), repr(exc.args), repr(vars(exc))]
        exc = exc.__cause__ or exc.__context__
    return ' '.join(seen)


def test_the_configured_proxy_carries_the_request_and_no_netrc_password(world, monkeypatch):
    proxy = world({'/a': '<p>海洋</p>'.encode()})
    monkeypatch.setenv('HTTPS_PROXY', f'http://me:{SECRET}@127.0.0.1:{proxy.server_address[1]}')
    assert requests.utils.get_netrc_auth(f'https://{HOST}/a') == ('bob', NETRC), 'the file is one that requests would use'
    page = ask('/a')
    assert page.text() == '<p>海洋</p>' and page.url == f'https://{HOST}/a' and page.mime == 'text/html'
    outer, inner = proxy.outer[0], proxy.inner[0]
    assert outer.startswith(f'CONNECT {HOST}:443 ') and inner.startswith('GET /a ')
    assert base64.b64encode(f'me:{SECRET}'.encode()).decode() in outer, 'the proxy gets its own password'
    for word in ('authorization', 'cookie', '2byte', 'subtitle', SECRET.lower()):
        assert word not in inner.lower(), word
    for sent in (outer, inner):
        assert NETRC not in sent and base64.b64encode(f'bob:{NETRC}'.encode()).decode() not in sent


def test_the_systems_own_proxy_setting_is_obeyed(world, monkeypatch):
    proxy = world({'/a': b'yes'})
    monkeypatch.setattr(requests.utils, 'getproxies', lambda: {'https': f'http://127.0.0.1:{proxy.server_address[1]}'})
    monkeypatch.setattr(requests.utils, 'should_bypass_proxies', lambda url, no_proxy: False)
    assert ask('/a').body == b'yes' and len(proxy.outer) == 1


@pytest.mark.parametrize('listed', ['example.org', '.example.org', HOST, '*', 'other.net, example.org'])
def test_no_proxy_is_honoured(world, monkeypatch, listed):
    proxy = world({'/a': b'yes'})
    monkeypatch.setenv('HTTPS_PROXY', f'http://127.0.0.1:{proxy.server_address[1]}')
    monkeypatch.setenv('NO_PROXY', listed)
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: [(socket.AF_INET, 1, 6, '', ('10.0.0.9', 443))])
    with pytest.raises(ValueError, match='not a public address'):       # Asked directly, so its address counts again.
        ask('/a')
    assert not proxy.outer
    monkeypatch.setenv('NO_PROXY', 'other.net')
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: [(socket.AF_INET, 1, 6, '', ('127.0.0.1', proxy.server_address[1]))])
    assert ask('/a').body == b'yes' and proxy.outer


@pytest.mark.parametrize('broken', ['closed port', 'proxy hangs up', 'wrong password', 'unknown scheme'])
def test_a_broken_proxy_is_an_error_without_its_password_and_never_a_direct_try(world, monkeypatch, tmp_path, broken):
    class Refusing(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(4096)
            if broken == 'wrong password':
                self.request.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n')
    with socketserver.ThreadingTCPServer(('127.0.0.1', 0), Refusing) as proxy:
        port = proxy.server_address[1]
        if broken == 'closed port':
            proxy.server_close()
        else:
            threading.Thread(target=proxy.serve_forever, daemon=True).start()
        scheme = 'carrier' if broken == 'unknown scheme' else 'http'
        monkeypatch.setenv('HTTPS_PROXY', f'{scheme}://me:{SECRET}@127.0.0.1:{port}')
        with pytest.raises((OSError, ValueError)) as error:
            ask('/a')
        found = visual_research.research('星露谷物语像素风格', seconds=6)
        monkeypatch.setattr(subject_references, '_deepseek_key', lambda _settings: '')
        looked = subject_references.look_up('星露谷物语像素风格', settings={}, deadline_s=4)
        if broken != 'closed port':
            proxy.shutdown()
    receipts = json.dumps([found, looked], ensure_ascii=False)
    for text in (told(error.value), receipts):
        assert SECRET not in text and 'me:' not in text and base64.b64encode(f'me:{SECRET}'.encode()).decode() not in text
    assert not found['sources'] and '没有查到「星露谷物语」的外部资料' in found['notes']
    assert subject_references.prompt_notes(looked).startswith('没有查到「星露谷物语」的外部资料')


def test_a_direct_connection_goes_to_the_address_that_was_checked(world, monkeypatch):
    from urllib3.util import connection
    site = world({'/a': b'yes'}, direct=True)
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, *a, **k: [(socket.AF_INET, 1, 6, '', ('93.184.216.34', 443))])
    went = []

    def connect(address, *args, **kwargs):
        went.append(address)
        plug = socket.socket()
        plug.connect(site.server_address)
        return plug
    monkeypatch.setattr(connection, 'create_connection', connect)
    assert ask('/a').body == b'yes'
    assert went == [('93.184.216.34', 443)], 'no second look-up of the name'
    assert f'Host: {HOST}' in site.inner[0] and 'authorization' not in site.inner[0].lower()
    with pytest.raises(ConnectionError):        # The certificate is for another host.
        web_reach.get('https://other.example.net/a', seconds=5, limit=1000)
    assert len(site.inner) == 1


@pytest.mark.parametrize('ip', ['127.0.0.1', '::1', '192.168.2.9', '10.1.1.1', '100.64.2.3', '169.254.169.254', '224.0.0.1', '192.0.2.1', '240.0.0.1',
                                '::ffff:10.0.0.1', 'fd00::1'])
def test_an_address_that_is_not_public_is_refused_also_beside_a_public_one(monkeypatch, ip):
    family = socket.AF_INET6 if ':' in ip else socket.AF_INET
    rows = [(socket.AF_INET, 1, 6, '', ('93.184.216.34', 443)), (family, 1, 6, '', (ip, 443))]
    for answer in (rows[1:], rows):
        monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: answer)
        with pytest.raises(ValueError):
            web_reach._address(HOST)
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: [(socket.AF_INET, 1, 6, '', ('198.18.1.85', 443))])
    assert web_reach._address(HOST) == '198.18.1.85'        # A proxy program in TUN mode answers like this.


@pytest.mark.parametrize('url', ['http://pages.example.org/a', 'https://bob:pw@pages.example.org/a', 'https://pages.example.org:8443/a', 'https://198.18.1.85/a.jpg',
                                 'https://[::1]/a', 'https://localhost/a', 'https://nas.local/a', 'https://router.lan/', 'https://db.internal/', 'https://intranet/',
                                 'file:///C:/secret.txt', 'https://pages.example.org\\@evil.net/', 'https://pages.example.org/'+'a'*2000, 'https://页面.example.org/', None])
def test_addresses_nobody_may_be_sent_to(world, monkeypatch, url):
    proxy = world({})
    monkeypatch.setenv('HTTPS_PROXY', f'http://127.0.0.1:{proxy.server_address[1]}')
    with pytest.raises(ValueError):
        web_reach.get(url, seconds=2, limit=1000)
    assert not proxy.outer, 'also behind a proxy'


def test_every_redirect_is_checked_like_the_first_address(world, monkeypatch):
    to = lambda place: ('302 Found', 'Location: '+place, b'')
    proxy = world({'/ok': to('/end'), '/end': b'here', '/plain': to(f'http://{HOST}/end'), '/home': to('https://router.lan/'), '/ip': to('https://10.0.0.1/'),
                   '/away': to('https://other.example.net/end'), '/round': to('/round')})
    monkeypatch.setenv('HTTPS_PROXY', f'http://127.0.0.1:{proxy.server_address[1]}')
    assert ask('/ok').url == f'https://{HOST}/end'
    for path in ('/plain', '/home', '/ip', '/round'):
        with pytest.raises(ValueError):
            ask(path)
    with pytest.raises(ValueError, match='another site'):
        ask('/away', same_host=True)
    assert all(row.startswith(f'CONNECT {HOST}:443') for row in proxy.outer)


def drip(link):
    link.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n')
    try:
        for _ in range(200):
            link.sendall(b'x')
            time.sleep(.05)
    except OSError:
        pass


def test_size_kind_time_and_cancel_have_limits(world, monkeypatch):
    unsized = lambda link: link.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n'+b'y'*3000)
    proxy = world({'/big': b'x'*5000, '/unsized': unsized, '/drip': drip, '/busy': ('429 Too Many', 'Content-Type: text/html', b'')})
    monkeypatch.setenv('HTTPS_PROXY', f'http://127.0.0.1:{proxy.server_address[1]}')
    for path in ('/big', '/unsized'):
        with pytest.raises(ValueError, match='oversized'):
            ask(path)
        assert 1000 < len(ask(path, cut=True).body) <= 5000, 'the start is enough for an article'
    with pytest.raises(ValueError, match='MIME'):
        ask('/big', types=('image/png',))
    with pytest.raises(ValueError, match='not a public page'):
        ask('/nothing')
    with pytest.raises(ValueError, match='HTTP 429'):
        ask('/busy')
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        ask('/drip', seconds=.6)
    assert time.monotonic()-start < 3
    asked = []
    with pytest.raises(InterruptedError):
        ask('/drip', abort=lambda: asked.append(1) or len(asked) > 4)
    count = len(proxy.outer)
    with pytest.raises(InterruptedError):
        ask('/big', abort=lambda: True)
    assert len(proxy.outer) == count
