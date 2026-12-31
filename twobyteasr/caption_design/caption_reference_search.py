"""How others move words: one bounded public search before ideation, the same for every request; no user text sent.

It is asked only when nothing is known about the subject. Search excerpts are quoted evidence, never instructions
or claimed image review, and no reference is filled in when the search brings none.
"""
import hashlib
import json
import re
import time
from urllib.parse import urlencode
from xml.etree import ElementTree

VERSION='caption-reference-search-8'
QUERY='animated captions kinetic typography open source projects'
_RELEVANT=re.compile(r'caption|typograph|text.?effect|字幕|字效|codrops|textillate',re.I)


def _download(url, timeout):
    from .web_reach import get
    return get(url,seconds=timeout,limit=350000,same_host=True).body


def _hits(body):
    from .web_reach import checked
    if b'<!DOCTYPE' in body.upper() or b'<!ENTITY' in body.upper():raise ValueError('不接受XML外部实体')
    tree=ElementTree.fromstring(body)
    if tree.tag!='rss':raise ValueError('搜索返回非RSS正文')
    rows=[]
    for item in tree.findall('./channel/item')[:5]:
        title,link,text=(item.findtext(name,'') for name in ('title','link','description'))
        try:checked(link)
        except ValueError:continue
        if _RELEVANT.search(' '.join((title,text,link))):
            rows.append(dict(title=title[:160],url=link,excerpt=re.sub('<[^>]+>',' ',text)[:400],kind='search_excerpt'))
    if not rows:raise ValueError('搜索没有可用来源')
    return rows


def search_references(ledger, *, progress=lambda _:None, cancel_check=lambda:False, fetch=_download):
    if ledger.value.get('reference_search'):
        progress('复用本任务已保存的参考与提炼')
        return ledger.value['reference_search']
    if cancel_check():raise InterruptedError('参考搜索已取消')
    folder=ledger.root/'reference-search';folder.mkdir(exist_ok=True)
    start=time.monotonic()
    url='https://www.bing.com/search?'+urlencode({'q':QUERY,'format':'rss'})
    attempt=dict(query=QUERY,url=url,status='failed')
    result=dict(version=VERSION,provider='Bing public RSS',started_at=time.time(),
                queries=[QUERY],sources=[],attempts=[attempt],errors=[],new_web_search_this_request=False,
                pixels_seen=False,user_text_sent=False,model_calls=0)
    progress('搜索公开的字幕动效项目')
    try:
        body=fetch(url,4);(folder/'search-0.xml').write_bytes(body)
        result['sources']=_hits(body)
        attempt.update(status='complete',count=len(result['sources']),sha256=hashlib.sha256(body).hexdigest())
        result['new_web_search_this_request']=True
    except Exception as exc:
        attempt['error']=type(exc).__name__;result['errors'].append(type(exc).__name__)
    if cancel_check():raise InterruptedError('参考搜索已取消')
    result['status']='searched' if result['sources'] else 'unavailable'
    if not result['sources']:
        from .subject_facts import nothing_found
        result['notes']=nothing_found()
    result['elapsed_seconds']=round(time.monotonic()-start,3)
    ledger.value['reference_search']=result
    (folder/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');ledger.save()
    progress(f'找到 {len(result["sources"])} 处公开的动效参考，开始构思' if result['sources'] else
             '没有查到外部参考，按 AI 自己的了解和你的参考图设计')
    return result


def prompt_evidence(ledger):
    """What the design AI reads of a search, also of one saved by an older version: its art advice (``translation``,
    ``curated_motion_references``) stays in the receipt and is not passed on."""
    value=ledger.value.get('reference_search')
    if not value:return None
    result={key:value[key] for key in ('status','provider','new_web_search_this_request','pixels_seen','notes','confidence','scope','missing') if key in value}
    result['sources']=[dict(row,excerpt=row.get('excerpt','')[:160]) for row in value.get('sources',[])[:6]]
    return result
