"""Fetch small art references only from verified publications and their own media CDNs."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import hashlib
from html.parser import HTMLParser
import http.client
import io
import ipaddress
import os
import re
import socket
import ssl
import tempfile
import time
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageOps

from .official_sources import URLS

_HOSTS = {urlsplit(url).hostname for url in URLS}
_CDNS = {'live.staticflickr.com'}
_TYPES = {'image/png':'PNG','image/jpeg':'JPEG','image/webp':'WEBP'}
_BAD = re.compile(r'logo|avatar|placeholder|banner|header|footer|/nav/|icon|sprite|thumbnail|search-panel|real-grass|tracking|pixel\.gif|share.feedback|report.bugs',re.I)
# Transparent DNS proxies on Windows use this network (same policy as smart_glossary).
_PROXY = ipaddress.ip_network('198.18.0.0/15')
# An explicitly reviewed exception, not inherited by a new directory entry.
# The Flickr media host is used by the official PS Blog's own article images.
_PROXY_HOSTS = frozenset({'www.minecraft.net', 'blog.playstation.com', 'live.staticflickr.com',
                           'blog.ja.playstation.com', 'blog.ko.playstation.com',
                           'www.noitagame.com', 'noitagame.com'})


def _parts(url, page):
    if not isinstance(url,str) or len(url)>1250 or not re.fullmatch(r'[!-~]+',url) or '\\' in url:
        raise ValueError('unsafe URL')
    u=urlsplit(url)
    if (u.scheme!='https' or u.netloc!=u.hostname or u.fragment or
            u.hostname not in (_HOSTS if page else _HOSTS|_CDNS)):
        raise ValueError('unapproved HTTPS host')
    if not page and not re.search(r'\.(png|jpe?g|webp)$',u.path,re.I):
        raise ValueError('not raster art')
    if not page and (('%' in u.path and re.search(r'%(?:2e|2f|5c)',u.path,re.I)) or
                     '/..' in u.path or u.path.startswith('//')):
        raise ValueError('unsafe media path')
    if not page and u.hostname in _CDNS and not re.fullmatch(r'/[0-9]+/[a-zA-Z0-9_]+\.(?:png|jpg|jpeg)',u.path):
        raise ValueError('unapproved CDN path')
    if not page and u.hostname=='www.minecraft.net' and not u.path.startswith('/content/dam/minecraftnet/'):
        raise ValueError('unapproved publisher asset')
    if not page and u.hostname.endswith('playstation.com') and not u.path.startswith('/tachyon/'):
        raise ValueError('unapproved publisher asset')
    if page and url not in URLS:
        raise ValueError('unverified publication')
    return u


def _addresses(host):
    result=[]
    for family,_,_,_,addr in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM):
        ip=ipaddress.ip_address(addr[0])
        if ip.version==6 and ip.ipv4_mapped:
            raise ValueError('mapped IPv4 address')
        fake=ip.version==4 and ip in _PROXY and host in _PROXY_HOSTS
        if not fake and (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_private):
            raise ValueError('private DNS address')
        result.append((family,addr))
    if not result:raise ValueError('no DNS records')
    return sorted(result,key=lambda x:x[0]!=socket.AF_INET)


def _left(deadline, abort):
    if abort():raise InterruptedError()
    t=deadline-time.monotonic()
    if t<=0:raise TimeoutError()
    return min(6.,t)


def _get(url, page, deadline, abort):
    from ..providers.network_policy import ca_bundle
    cap=900000 if page else 6500000
    ca=ca_bundle()[0]
    ctx=ssl.create_default_context(**({'capath':ca} if os.path.isdir(ca) else {'cafile':ca}))
    for _ in range(3):
        _left(deadline,abort)
        u=_parts(url,page)
        family,addr=_addresses(u.hostname)[0]
        conn=http.client.HTTPSConnection(u.hostname,443,context=ctx)
        try:
            # No second name lookup, ambient credentials, cookies, or proxy headers.
            with socket.socket(family,socket.SOCK_STREAM) as sock:
                sock.settimeout(_left(deadline,abort))
                sock.connect(addr)
                if sock.getpeername()[:2]!=addr[:2]:raise ValueError('unexpected peer')
                conn.sock=ctx.wrap_socket(sock,server_hostname=u.hostname)
                conn.request('GET',(u.path or '/')+('?' + u.query if u.query else ''),
                             headers={'User-Agent':'2ByteASR-Reference/1','Connection':'close'})
                with conn.getresponse() as r:
                    if r.status in (301,302,303,307,308):
                        url=urljoin(url,r.getheader('Location',''))
                        if _parts(url,page).hostname!=u.hostname:
                            raise ValueError('cross-host redirect')
                        continue
                    if r.status!=200:raise ValueError('HTTP '+str(r.status))
                    mime=r.headers.get_content_type()
                    if mime not in (('text/html','application/xhtml+xml') if page else _TYPES):
                        raise ValueError('unexpected MIME')
                    if int(r.getheader('Content-Length','0'))>cap:raise ValueError('oversized')
                    data=bytearray()
                    while True:
                        conn_sock=getattr(getattr(r.fp,'raw',None),'_sock',None)
                        if conn_sock:conn_sock.settimeout(_left(deadline,abort))
                        _left(deadline,abort)
                        block=r.read1(65536)
                        if not block:break
                        data.extend(block)
                        if len(data)>cap:raise ValueError('oversized')
                    return bytes(data),mime,url
        finally:
            conn.close()
    raise ValueError('redirect limit')


class _Art(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page=page
        self.items={}
        self.filtered=0
        self.context=''

    def handle_data(self,data):
        self.context=(self.context+' '+data.strip())[-190:]

    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='meta' and (a.get('property') or a.get('name')) in ('og:image','twitter:image'):
            src=a.get('content')
            kind='cover'
        elif tag=='img':
            src=a.get('src') or a.get('data-src')
            kind='scene'
        else:return
        if not src or len(self.items)>=36:return
        try:
            url=urljoin(self.page,src)
            u=_parts(url,False)
            origin=urlsplit(self.page).hostname
            if u.hostname!=origin and not (origin.endswith('playstation.com') and u.hostname in _CDNS):
                raise ValueError('external asset')
            if _BAD.search(u.path) or _BAD.search(a.get('alt') or ''):
                raise ValueError()
            if 'minecraft.net' in u.hostname:
                if '/archive/' in u.path:kind='detail'
                elif '/screenshots/' not in u.path and kind!='cover':raise ValueError()
            elif 'playstation.com' in u.hostname and kind!='cover':
                raise ValueError()
            if u.hostname in _CDNS:
                if re.search(r'cityscape|street|urban district',self.context,re.I):kind='city'
                elif re.search(r'combat|battle(?:s|field)?\b|gameplay',self.context,re.I):kind='action'
            self.items.setdefault(url,(self.page,url,kind))
        except ValueError:self.filtered+=1


def _decode(data,mime):
    with Image.open(io.BytesIO(data),formats=[_TYPES[mime]]) as src:
        w,h=src.size
        if min(w,h)<215 or max(w,h)<400 or max(w,h)>5000 or w*h>12500000 or max(w,h)>2.65*min(w,h):
            raise ValueError('size/aspect')
        if getattr(src,'is_animated',False):raise ValueError('animated')
        src.thumbnail((800,800),Image.Resampling.LANCZOS)
        src=ImageOps.exif_transpose(src).convert('RGBA')
        im=Image.new('RGB',src.size,(242,242,242))
        im.paste(src,mask=src.getchannel('A'))
    grey=im.resize((64,48)).convert('L')
    hist=grey.histogram()
    if sum(hist[235:])>2000 or max(hist)>2270 or grey.entropy()<3.0:
        raise ValueError('flat or white text image')
    return im


def _cache_path(url):
    from ..runtime_paths import get_runtime_paths
    from ..storage.storage_service import safe_path
    root=get_runtime_paths().cache_root
    path=root/'public-art-v1'/(hashlib.sha256(url.encode()).hexdigest()+'.png')
    if not safe_path(path,[root]):raise ValueError('unsafe cache path')
    return path


def _read_art(item,deadline,abort):
    from ..storage.storage_service import register_cache
    from PIL.PngImagePlugin import PngInfo
    page,url,kind=item
    _left(deadline,abort)
    path=_cache_path(url)
    def record():
        return register_cache(path,'download',producer='public-art-v1')
    try:
        st=path.stat()
        if 0<=time.time()-st.st_mtime<86400 and st.st_size<2500000:
            data=path.read_bytes()
            with Image.open(io.BytesIO(data),formats=['PNG']) as cached:
                final=cached.info['origin']
                if _parts(final,False).hostname!=_parts(url,False).hostname:raise ValueError('cache origin')
            im=_decode(data,'image/png')
            if record():return im,final,True
    except (OSError,ValueError,KeyError,Image.DecompressionBombError):
        pass
    data,mime,final=_get(url,False,deadline,abort)
    im=_decode(data,mime)
    _left(deadline,abort)
    path.parent.mkdir(exist_ok=True,parents=True)
    info=PngInfo()
    info.add_text('origin',final)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
            temp=type(path)(out.name)
            im.save(out,format='PNG',pnginfo=info,compress_level=1)
        _left(deadline,abort)
        temp.replace(path)
        if not record():
            path.unlink(missing_ok=True)
            raise ValueError('registration failed')
    finally:
        if temp:temp.unlink(missing_ok=True)
    return im,final,False


def collect(research, *, cancel_check=lambda:False, seconds=12):
    """Retrieve published image candidates without sending the user's input."""
    start=time.monotonic()
    deadline=start+max(0,min(20,seconds))
    diagnostics=research['image_diagnostics']=dict(pages=[],candidates=[],selected=[])
    output=[]
    hashes=set()
    if cancel_check():raise InterruptedError('已取消搜图')
    pages=list(dict.fromkeys(r['url'] for r in research.get('sources',[])
                if r.get('verified') is True and r.get('url') in URLS))[:3]
    stopped=False
    def abort():return stopped or cancel_check()
    def read_page(url):
        data,_,real=_get(url,True,deadline,abort)
        parser=_Art(real)
        parser.feed(data.decode('utf8','replace'))
        rows=sorted(parser.items.values(),key=lambda r:{'action':0,'city':0,'scene':1,'detail':1,'cover':2}[r[2]])
        return rows,parser.filtered
    pool=ThreadPoolExecutor(max_workers=6,thread_name_prefix='art-reference')
    pending={}
    try:
        for page in pages:pending[pool.submit(read_page,page)]=page
        while pending and time.monotonic()<deadline:
            if cancel_check():raise InterruptedError('已取消搜图')
            done,_=wait(pending,timeout=.07,return_when=FIRST_COMPLETED)
            for task in done:
                item=pending.pop(task)
                if isinstance(item,str):
                    note=dict(page_url=item)
                    diagnostics['pages'].append(note)
                else:
                    page,url,kind=item
                    note=dict(page_url=page,source_url=url,kind=kind)
                    diagnostics['candidates'].append(note)
                try:
                    if isinstance(item,str):
                        rows,filtered=task.result()
                        note.update(found=len(rows),filtered=filtered)
                        chosen=rows[:3]
                        if rows and rows[-1][2]=='cover' and rows[-1] not in chosen:
                            chosen.append(rows[-1])
                        for row in chosen:pending[pool.submit(_read_art,row,deadline,abort)]=row
                        continue
                    im,final,hit=task.result()
                    digest=hashlib.sha256(im.resize((18,18)).tobytes()).hexdigest()
                    if digest in hashes:raise ValueError('duplicate')
                    hashes.add(digest)
                    note.update(source_url=final,cache_hit=hit,width=im.width,height=im.height)
                    im.info=dict(page_url=page,source_url=final)
                    output.append((im,note))
                except Exception as exc:
                    note['rejected']=str(exc)[:80] if type(exc)==ValueError else type(exc).__name__
            if len(output)>=4 and {'city','action','cover'} <= {n['kind'] for _,n in output}:break
    finally:
        stopped=True
        for future in pending:future.cancel()
        pool.shutdown(wait=False,cancel_futures=True)
        for item in pending.values():
            if isinstance(item,str):
                diagnostics['pages'].append(dict(page_url=item,rejected='unfinished'))
            else:
                diagnostics['candidates'].append(dict(page_url=item[0],source_url=item[1],rejected='unfinished'))
        diagnostics.update(elapsed_seconds=round(time.monotonic()-start,3),unfinished=len(pending))
    if cancel_check():raise InterruptedError('已取消搜图')
    selected=[]
    while output and len(selected)<3:
        seen={r['kind'] for r in diagnostics['selected']}
        used={r['page_url'] for r in diagnostics['selected']}
        output.sort(key=lambda t:(t[1]['kind'] in seen,{'action':0,'city':1,'cover':2}.get(t[1]['kind'],1),
                                  pages.index(t[1]['page_url']),t[1]['page_url'] in used,t[1]['source_url']))
        image,note=output.pop(0)
        selected.append(image)
        diagnostics['selected'].append(note)
    return selected
