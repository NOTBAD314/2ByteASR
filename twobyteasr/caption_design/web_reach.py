"""The one way out for the look-ups of a design: anonymous, bounded, public HTTPS pages only.

The proxy this computer is set to use carries the request: HTTPS_PROXY or ALL_PROXY, else the Windows or macOS
setting, minus NO_PROXY and the system's exceptions. ``.netrc``, cookies and passwords in page addresses are never
used. A proxy's own password goes to that proxy alone; no error raised here names the proxy.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import time
from typing import NamedTuple
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from requests.utils import get_environ_proxies, select_proxy
from urllib3.exceptions import HTTPError, TimeoutError as LateError

AGENT = {'User-Agent': 'Mozilla/5.0 (compatible; StyleReference/1.0)', 'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8'}
_NAME = re.compile(r'(?!.*\.(?:localhost|localdomain|local|internal|intranet|lan|home|corp|private|test|invalid|arpa)$)'
                   r'(?:[a-z0-9-]{1,63}\.)+[a-z][a-z0-9-]{1,62}')
# Proxy programs in TUN mode answer every name from this network and resolve it themselves (as in smart_glossary).
_TUN = ipaddress.ip_network('198.18.0.0/15')


class Page(NamedTuple):
    body: bytes
    mime: str
    url: str
    charset: str

    def text(self):
        try:
            return self.body.decode(self.charset, 'replace')
        except LookupError:
            return self.body.decode('utf8', 'replace')


def checked(url):
    """The parts of an address that may be asked at all, through a proxy or not; ValueError for any other."""
    if not isinstance(url, str) or len(url) > 2000 or not re.fullmatch(r'[!-~]+', url) or '\\' in url:
        raise ValueError('unsafe URL')
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.netloc.lower() != parts.hostname or not _NAME.fullmatch(parts.hostname):
        raise ValueError('not a public HTTPS address')
    return parts


def proxy_for(url):
    """The proxy this computer is set to use for ``url``; '' for a direct connection."""
    return select_proxy(url, get_environ_proxies(url)) or ''


def _address(host):
    """The address to connect to, IPv4 first. Every answer for ``host`` has to be public."""
    found = []
    for family, _kind, _protocol, _name, answer in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(answer[0])
        tunnelled = ip.version == 4 and ip in _TUN
        if not tunnelled and (not ip.is_global or ip.is_private or ip.is_multicast or ip.is_reserved
                              or getattr(ip, 'ipv4_mapped', None)):
            raise ValueError('not a public address')
        found.append((family != socket.AF_INET, str(ip)))
    if not found:
        raise ValueError('no address')
    return min(found, key=lambda row: row[0])[1]


class _Pinned(HTTPAdapter):
    """Connects to the address that was checked; the certificate still has to be the one of the page's host."""

    def __init__(self, host):
        self.host = host
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, server_hostname=self.host, **kwargs)


def _read(parts, left, limit, cut, types):
    from ..providers.network_policy import ca_bundle
    url, headers, proxies = parts.geturl(), dict(AGENT), {}
    with requests.Session() as client:
        client.trust_env = False
        proxy = proxy_for(url)
        if proxy:
            # The proxy resolves the name, so this computer's own answer proves nothing about where it connects.
            # What is left to hold on to: never a bare address or a local name, and a certificate for that name.
            proxies = {'https': proxy}
        else:
            address = _address(parts.hostname)
            client.mount('https://', _Pinned(parts.hostname))
            url = parts._replace(netloc=f'[{address}]' if ':' in address else address).geturl()
            headers['Host'] = parts.hostname
        rest = left()
        with client.get(url, headers=headers, proxies=proxies, verify=ca_bundle()[0], allow_redirects=False, stream=True,
                        timeout=(min(4., rest), min(6., rest))) as reply:
            if reply.status_code in (301, 302, 303, 307, 308):
                return reply.headers.get('Location', '')
            if reply.status_code in (404, 410):
                raise ValueError('not a public page')
            if reply.status_code != 200:
                raise ValueError(f'HTTP {reply.status_code}')
            kind = reply.headers.get('Content-Type', '')
            mime = kind.split(';')[0].strip().lower()
            if types and mime not in types:
                raise ValueError('unexpected MIME')
            size = reply.headers.get('Content-Length', '')
            if not cut and size.isdigit() and int(size) > limit:
                raise ValueError('oversized')
            body, late = bytearray(), False
            # read1 returns what has come: a page that drips a byte at a time cannot hold the time limit up.
            while not late and (block := reply.raw.read1(65536, decode_content=True)):
                body += block
                if len(body) > limit:
                    if not cut:
                        raise ValueError('oversized')
                    break
                try:
                    left()
                except TimeoutError:
                    if not cut:
                        raise
                    late = True
            charset = re.search(r'charset=["\']?([\w.:-]+)', kind, re.I)
            return Page(bytes(body), mime, parts.geturl(), charset[1] if charset else 'utf8')


def get(url, *, seconds, limit, cut=False, types=(), same_host=False, abort=lambda: False):
    """One public page or picture; every redirect is checked like the first address.

    More than ``limit`` bytes is an error; with ``cut`` the start is enough, also when the time is over.
    ValueError: refused here or by the site ('not a public page' when it knows no such page)."""
    end = time.monotonic()+seconds

    def left():
        if abort():
            raise InterruptedError('cancelled')
        rest = end-time.monotonic()
        if rest <= 0:
            raise TimeoutError('out of time')
        return rest

    host = checked(url).hostname
    for _hop in range(4):
        parts = checked(url)
        if same_host and parts.hostname != host:
            raise ValueError('redirected to another site')
        left()
        try:
            answer = _read(parts, left, limit, cut, types)
        except (requests.RequestException, HTTPError) as exc:
            answer, late, kind = None, isinstance(exc, (requests.Timeout, LateError)), type(exc).__name__
        if answer is None:      # Raised out here: the original error may quote the proxy with its password.
            raise (TimeoutError if late else ConnectionError)(kind)
        if isinstance(answer, Page):
            return answer
        url = urljoin(url, answer)
    raise ValueError('too many redirects')
