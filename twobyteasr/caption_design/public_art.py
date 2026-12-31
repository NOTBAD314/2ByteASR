"""Small pictures from the articles the look-up read and found to be about the subject, whatever the subject is.

Nothing of the person's input is sent. An article's own pictures count; menus, icons, boxes of other articles do not.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import hashlib
import io
import re
import tempfile
import time
from urllib.parse import unquote, urljoin

from PIL import Image, ImageChops, ImageOps, ImageStat

from .subject_facts import MOEGIRL, _Article, _IS_WORK, plain_name
from .web_reach import checked, get

_TYPES = {'image/png':'PNG','image/jpeg':'JPEG','image/webp':'WEBP'}
_BAD = re.compile(r'cosplay|avatar|placeholder|banner|header|footer|/nav/|icon|sprite|thumbnail|tracking|pixel\.gif|\.svg\b|\.gif\b',re.I)


def _get(url, page, deadline, abort):
    rest=deadline-time.monotonic()
    got=get(url,seconds=max(0.,rest),limit=1600000 if page else 6500000,cut=page,abort=abort,same_host=True,
            types=('text/html','application/xhtml+xml') if page else tuple(_TYPES))
    return got.body,got.mime,got.url


def _largest(attrs):
    """The biggest version an ``img`` offers: articles show thumbnails and name the original beside them."""
    offered=[(float(size),url) for url,size in re.findall(r'(\S+)\s+([\d.]+)[xw]\s*(?:,|$)',attrs.get('srcset') or '')]
    return max(offered)[1] if offered else attrs.get('src') or attrs.get('data-src')


class _Art(_Article):
    """The pictures of the article itself, the one it is shown by first. ``names``: a further one has to bear one of
    them, because the article of a work also shows its author, a shop and a fair."""

    def __init__(self, page, names=()):
        super().__init__()
        self.page=page
        self.names=names
        self.items={}
        self.filtered=0

    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='meta' and (a.get('property') or a.get('name')) in ('og:image','twitter:image'):
            self._add(a.get('content'),'cover',a)
        elif tag=='img' and not self.hidden:
            self._add(_largest(a),'scene',a)
        super().handle_starttag(tag,attrs)

    def _add(self,src,kind,a):
        if not src or len(self.items)>=36:return
        try:
            url=urljoin(self.page,src)
            small=any(re.fullmatch(r'\d{1,2}',a.get(side) or '') for side in ('width','height'))
            said=unquote(checked(url).path)+' '+(a.get('alt') or '')
            other=kind!='cover' and self.names and not any(name in re.sub(r'[\W_]','',said).casefold() for name in self.names)
            if small or other or _BAD.search(said):
                raise ValueError()
            self.items.setdefault(url,(self.page,url,kind))
        except ValueError:self.filtered+=1


def _decode(data,mime):
    with Image.open(io.BytesIO(data),formats=[_TYPES[mime]]) as src:
        w,h=src.size
        if min(w,h)<200 or max(w,h)<300 or max(w,h)>5000 or w*h>12500000 or max(w,h)>2.65*min(w,h):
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
    path=_cache_path(url)
    def record():
        return register_cache(path,'download',producer='public-art-v1')
    try:
        st=path.stat()
        if 0<=time.time()-st.st_mtime<86400 and st.st_size<2500000:
            data=path.read_bytes()
            with Image.open(io.BytesIO(data),formats=['PNG']) as cached:
                final=cached.info['origin']
                if checked(final).hostname!=checked(url).hostname:raise ValueError('cache origin')
            im=_decode(data,'image/png')
            if record():return im,final,True
    except (OSError,ValueError,KeyError,Image.DecompressionBombError):
        pass
    data,mime,final=_get(url,False,deadline,abort)
    im=_decode(data,mime)
    if abort():raise InterruptedError()
    path.parent.mkdir(exist_ok=True,parents=True)
    info=PngInfo()
    info.add_text('origin',final)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
            temp=type(path)(out.name)
            im.save(out,format='PNG',pnginfo=info,compress_level=1)
        if abort():raise InterruptedError()
        temp.replace(path)
        if not record():
            path.unlink(missing_ok=True)
            raise ValueError('registration failed')
    finally:
        if temp:temp.unlink(missing_ok=True)
    return im,final,False


def collect(research, *, cancel_check=lambda:False, seconds=12):
    """Up to three pictures of the articles about the subject, one of each article before a second."""
    start=time.monotonic()
    deadline=start+max(0,min(20,seconds))
    diagnostics=research['image_diagnostics']=dict(pages=[],candidates=[],selected=[])
    output=[]
    seen=[]
    if cancel_check():raise InterruptedError('已取消搜图')
    articles=[r for r in sorted(research.get('sources',[]),key=lambda r:r.get('scope')!='subject') if r.get('verified') is True and r.get('url')]
    names=[re.sub(r'\W','',plain_name(text)) for text in (research.get('subject') or '',*(r.get('title') or '' for r in articles))]
    works={r['url'] for r in articles if _IS_WORK.search(r.get('fact') or '')}
    # 萌娘百科 is about works: its article 海洋 is illustrated with an animated series that plays by the sea.
    pages=list(dict.fromkeys(r['url'] for r in articles if r['url'] in works or not r['url'].startswith(MOEGIRL)))[:3]
    stopped=False
    def abort():return stopped or cancel_check()
    def read_page(url):
        data,_,real=_get(url,True,deadline,abort)
        parser=_Art(real,[name for name in names if len(name)>1] if url in works else ())
        parser.feed(data.decode('utf8','replace'))
        return sorted(parser.items.values(),key=lambda r:r[2]!='cover'),parser.filtered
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
                        for row in rows[:3]:pending[pool.submit(_read_art,row,deadline,abort)]=row
                        continue
                    im,final,hit=task.result()
                    small=im.resize((18,18))
                    if any(max(ImageStat.Stat(ImageChops.difference(small,other)).mean)<6 for other in seen):
                        raise ValueError('duplicate')       # One picture in two sizes, or in two articles.
                    seen.append(small)
                    note.update(source_url=final,cache_hit=hit,width=im.width,height=im.height)
                    im.info=dict(page_url=page,source_url=final)
                    output.append((im,note))
                except Exception as exc:
                    note['rejected']=str(exc)[:80] if type(exc)==ValueError else type(exc).__name__
            if len(output)>=6:break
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
        used={r['page_url'] for r in diagnostics['selected']}
        output.sort(key=lambda t:(t[1]['page_url'] in used,t[1]['kind']!='cover',pages.index(t[1]['page_url']),t[1]['source_url']))
        image,note=output.pop(0)
        selected.append(image)
        diagnostics['selected'].append(note)
    return selected
