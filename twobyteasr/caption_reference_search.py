"""Bounded public reference discovery before ideation; no user text/media sent.

Search snippets are quoted evidence, never instructions or claimed image review.
Known published samples remain an explicitly labelled offline fallback.
"""
import hashlib
import json
import re
import time
from urllib.parse import urlencode, urlparse
from xml.etree import ElementTree

VERSION='caption-reference-search-1'


def queries_for(prompt):
    from .caption_style_reference import is_balatro
    if is_balatro(prompt):
        return ['Balatro press kit', 'CRT text typography Codrops']
    if re.search(r'CRT|扫描|像素|glitch|noise|foil|neon|霓虹|振动|翻倍|杂色|动态字|字效',prompt,re.I):
        return ['CRT text typography Codrops']
    return []


def _download(url, timeout):
    import requests
    from .network_policy import ca_bundle
    verify,_=ca_bundle()
    # No arbitrary result URL fetching, automatic redirect, or script execution.
    with requests.get(url,timeout=(min(timeout,3),min(timeout,3)),verify=verify,
                      allow_redirects=False,stream=True,headers={'User-Agent':'2ByteASR-Reference/1'}) as response:
        response.raise_for_status()
        if response.status_code!=200:raise ValueError('公开来源没有返回正文')
        chunks=[];size=0;deadline=time.monotonic()+timeout
        for chunk in response.iter_content(16384):
            if time.monotonic()>deadline:raise TimeoutError('参考读取达到时限')
            size+=len(chunk)
            if size>350000:raise ValueError('参考正文超过取样上限')
            chunks.append(chunk)
        return b''.join(chunks)


def search_references(ledger, *, progress=lambda _:None, cancel_check=lambda:False, fetch=_download):
    queries=queries_for(ledger.value['raw_user_prompt'])
    if not queries:return None
    if ledger.value.get('reference_search'):
        progress('复用本任务已保存的参考与提炼')
        return ledger.value['reference_search']
    folder=ledger.root/'reference-search';folder.mkdir(exist_ok=True)
    start=time.monotonic();deadline=start+14
    result=dict(version=VERSION,provider='Bing public RSS + official page',started_at=time.time(),
                queries=queries,sources=[],attempts=[],errors=[],new_web_search_this_request=False,
                pixels_seen=False,user_text_sent=False,model_calls=0)
    for index,query in enumerate(queries):
        if cancel_check():raise InterruptedError('参考搜索已取消')
        remaining=deadline-time.monotonic()
        if remaining<=.1:break
        progress('搜索视觉参考 · '+('纸牌UI与效果框' if index==0 and len(queries)>1 else 'CRT/像素/动态字体'))
        url='https://www.bing.com/search?'+urlencode({'q':query,'format':'rss'})
        attempt=dict(query=query,url=url,status='failed');result['attempts'].append(attempt)
        try:
            body=fetch(url,min(4,remaining));(folder/f'search-{index}.xml').write_bytes(body)
            if b'<!DOCTYPE' in body.upper() or b'<!ENTITY' in body.upper():raise ValueError('不接受XML外部实体')
            tree=ElementTree.fromstring(body)
            if tree.tag!='rss':raise ValueError('搜索返回非RSS正文')
            rows=[]
            for item in tree.findall('./channel/item')[:5]:
                link=item.findtext('link','');parsed=urlparse(link)
                if parsed.scheme!='https' or not parsed.hostname or parsed.username:continue
                relevance=' '.join([item.findtext('title',''),item.findtext('description',''),link])
                pattern=r'balatro|小丑牌' if query.startswith('Balatro') else r'typograph|shader|scanline|字体|字效|codrops'
                if not re.search(pattern,relevance,re.I):continue
                rows.append(dict(title=item.findtext('title','')[:160],url=link,
                    excerpt=re.sub('<[^>]+>',' ',item.findtext('description',''))[:400],kind='search_excerpt'))
            if not rows:raise ValueError('搜索没有可用来源')
            result['sources'].extend(rows);attempt.update(status='complete',count=len(rows),sha256=hashlib.sha256(body).hexdigest())
            result['new_web_search_this_request']=True
        except Exception as exc:
            attempt['error']=type(exc).__name__;result['errors'].append(type(exc).__name__)
    from .caption_style_reference import is_balatro
    if is_balatro(ledger.value['raw_user_prompt']) and deadline-time.monotonic()>.1:
        try:
            body=fetch('https://www.playbalatro.com/press-kit/',min(4,deadline-time.monotonic()))
            if b'Balatro' not in body or b'Jokers' not in body:raise ValueError('官方页面未含预期素材目录')
            (folder/'official-page.html').write_bytes(body)
            result['sources'].append(dict(title='Balatro Press Kit',url='https://www.playbalatro.com/press-kit/',
                kind='page_verified',sha256=hashlib.sha256(body).hexdigest(),
                excerpt='官方目录含 Jokers、Hand Levels、Decks、Combo、游戏UI与GIF。目录验证不代表本次看过全部图片。'))
        except Exception as exc:result['errors'].append('official_page:'+type(exc).__name__)
    if deadline-time.monotonic()>.1:
        try:
            body=fetch('https://docs.libretro.com/shader/crt/',min(4,deadline-time.monotonic()))
            if b'phosphor' not in body or b'scanline' not in body:raise ValueError('CRT来源未含预期内容')
            (folder/'crt-source.html').write_bytes(body)
            result['sources'].append(dict(title='Libretro CRT Shaders',url='https://docs.libretro.com/shader/crt/',
                kind='page_verified',sha256=hashlib.sha256(body).hexdigest(),
                excerpt='扫描线、磷光遮罩、局部辉光与缩放混叠需要分别控制；仅提取字面材料思路，不复制整屏滤镜。'))
        except Exception as exc:result['errors'].append('crt_page:'+type(exc).__name__)
    result['status']='searched' if result['new_web_search_this_request'] else 'published_pages_only' if result['sources'] else 'cached_reference_only'
    result['elapsed_seconds']=round(time.monotonic()-start,3)
    result['translation']=[
        '字面：保留清晰中文骨架，CRT用窄扫描/磷光细纹，像素噪点低对比；正文不持续震动。',
        '关键词：红mult与蓝chips做触发层级；短促翻出/回弹，阅读期落稳；紫稀有度与foil局部反光。',
        '边界：沿用效果说明窗、厚轮廓/凹槽/封签，避免把卡牌角色图当字幕装饰。',
        '动作：先轮廓锁定再字面激活，奖励标签后上；退出按扫描熄灭、结算回收或封签收束。']
    result['translation_basis']='随包已审阅图像与作者设计转译；联网摘要只作补充资料，不是已看图回执'
    ledger.value['reference_search']=result
    (folder/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');ledger.save()
    progress(('参考搜索完成' if result['new_web_search_this_request'] else '搜索无相关结果，已读取公开参考页' if result['sources'] else '在线参考暂不可用，使用随包已审阅参考')+' · 字面扫描/倍率触发/封签收束')
    return result


def prompt_evidence(ledger):
    value=ledger.value.get('reference_search')
    if not value:return None
    result={key:value[key] for key in ('status','provider','new_web_search_this_request','pixels_seen','translation','translation_basis')}
    result['sources']=[dict(row,excerpt=row.get('excerpt','')[:160]) for row in value['sources'][:6]]
    return result
