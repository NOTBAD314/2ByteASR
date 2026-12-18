from io import BytesIO
import socket
import ssl
import time
from unittest.mock import MagicMock
import pytest
from PIL import Image
from twobyteasr.caption_design import public_art as art


@pytest.mark.parametrize('ip',['127.0.0.1','::1','192.168.2.9','100.64.2.3','169.254.169.254','224.0.0.1','192.0.2.1','240.0.0.1'])
def test_reject_nonpublic(ip,monkeypatch):
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**kw:[(socket.AF_INET,1,0,'',(ip,443))])
    with pytest.raises(ValueError):art._addresses('www.minecraft.net')


def test_proxy_exception_and_pinned_tls(monkeypatch):
    address=('198.18.1.85',443)
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**kw:[(socket.AF_INET,1,0,'',address)])
    with pytest.raises(ValueError):art._addresses('user-site.org')
    with pytest.raises(ValueError):art._parts('https://198.18.1.85/a.jpg',False)
    fake=MagicMock()
    fake.getpeername.return_value=('127.0.0.1',443)
    monkeypatch.setattr(socket,'socket',lambda *a:fake)
    fake.__enter__.return_value=fake
    ctx=ssl.create_default_context()
    assert ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED
    mock=MagicMock(side_effect=ssl.SSLError())
    monkeypatch.setattr(ctx,'wrap_socket',mock)
    monkeypatch.setattr(ssl,'create_default_context',lambda **kw:ctx)
    def go():art._get('https://blog.playstation.com/?p=393593',True,time.monotonic()+3,lambda:False)
    with pytest.raises(ValueError):go()
    mock.assert_not_called()
    fake.getpeername.return_value=address
    with pytest.raises(ssl.SSLError):go()
    mock.assert_called_once_with(fake,server_hostname='blog.playstation.com')
    fake.connect.assert_called_with(address)


def test_scrape_filters():
    parser=art._Art('https://blog.playstation.com/?p=393593')
    parser.feed('<img src="https://bad.net/evil.png"><img src="/tachyon/header.png"><p>combat</p><img src="https://live.staticflickr.com/654/abc.jpg">')
    assert parser.filtered==2 and list(parser.items.values())[0][2]=='action'
    for size in ((50,50),(400,300),(3000,200)):
        buf=BytesIO()
        Image.new('RGB',size,'white').save(buf,'PNG')
        with pytest.raises(ValueError):art._decode(buf.getvalue(),'image/png')


def test_unverified_or_invented_pages_do_not_fetch(monkeypatch):
    monkeypatch.setattr(art,'_get',lambda *a:pytest.fail('forbidden'))
    assert not art.collect({'sources':[dict(url='https://blog.playstation.com/?p=393593',verified=False),
                                        dict(url='https://blog.playstation.com/not-real',verified=True)]})
    with pytest.raises(InterruptedError):art.collect({},cancel_check=lambda:True)
