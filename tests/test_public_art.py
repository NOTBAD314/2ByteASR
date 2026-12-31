"""Pictures come from the articles that were read about the subject, whoever runs the site. Pages here are made up."""
from io import BytesIO
import json
import time

import pytest
from PIL import Image
from twobyteasr.caption_design import public_art as art
from twobyteasr.caption_design.web_reach import Page

PAGE='https://wiki.example.org/%E6%B5%B7%E6%B4%8B'


def picture(seed,size=(640,400)):
    im=Image.effect_noise((40,25),90).resize(size).convert('RGB')
    im.paste((seed*60%256,seed*110%256,seed*170%256),(0,0,size[0]//2,size[1]))
    out=BytesIO()
    im.save(out,'PNG')
    return out.getvalue()


@pytest.fixture
def site(monkeypatch,tmp_path):
    """``pages`` and ``pictures`` by address; what was asked, with its limits."""
    asked=[]
    def serve(answers):
        def get(url,**limits):
            asked.append((url,limits))
            answer=answers.get(url)
            if answer is None:raise ValueError('not a public page')
            if callable(answer):answer=answer()
            return Page(answer.encode(),'text/html',url,'utf8') if isinstance(answer,str) else Page(answer,'image/png',url,'utf8')
        monkeypatch.setattr(art,'get',get)
        return asked
    monkeypatch.setattr(art,'_cache_path',lambda url:tmp_path/(str(abs(hash(url)))+'.png'))
    monkeypatch.setattr('twobyteasr.storage.storage_service.register_cache',lambda *a,**k:True)
    return serve


def test_the_articles_own_pictures_are_taken_and_its_furniture_is_not():
    parser=art._Art(PAGE)
    parser.feed('<meta property="og:image" content="https://pics.example.net/cover.png">'
                '<table class="infobox"><img src="//pics.example.net/thumb/250.jpg" srcset="//pics.example.net/500.jpg 1.5x, //pics.example.net/full.jpg 2x" width="250" height="140"></table>'
                '<img src="/local.jpg"><img src="//pics.example.net/tiny.png" width="22" height="22"><img src="https://pics.example.net/Tide.svg/500px-Tide.svg.png">'
                '<img src="https://pics.example.net/site-icon.png"><img src="http://pics.example.net/plain.jpg"><img src="https://10.0.0.1/a.jpg"><img src="https://nas.local/a.jpg">'
                '<div class="navbox"><img src="https://pics.example.net/other-article.jpg"></div>')
    assert [(url,kind) for _page,url,kind in parser.items.values()]==[('https://pics.example.net/cover.png','cover'),
        ('https://pics.example.net/full.jpg','scene'),('https://wiki.example.org/local.jpg','scene')]
    assert parser.filtered==6
    for size in ((50,50),(190,300),(3000,200)):
        buf=BytesIO()
        Image.effect_noise(size,90).save(buf,'PNG')
        with pytest.raises(ValueError):art._decode(buf.getvalue(),'image/png')
    flat=BytesIO()
    Image.new('RGB',(640,400),'white').save(flat,'PNG')
    with pytest.raises(ValueError):art._decode(flat.getvalue(),'image/png')


def test_the_article_of_a_work_shows_the_work_and_not_the_people_around_it(site):
    page='<meta property="og:image" content="https://pics.example.net/abc.png">'+''.join(
        f'<img src="https://pics.example.net/{name}.png" alt="{alt}">' for name,alt in (('Author_at_a_fair_2016',''),('Mountain%20Traveler_screenshot',''),
                                                                                       ('x1','《山海旅人》里的渡口'),('Mountain_Traveler_cosplay','')))
    site({PAGE:page,**{f'https://pics.example.net/{name}.png':picture(n) for n,name in enumerate(('abc','Mountain%20Traveler_screenshot','x1'),1)}})
    row=dict(url=PAGE,verified=True,scope='subject',title='Mountain Traveler',fact='《山海旅人》是一款像素画风的冒险游戏。')
    research=dict(subject='山海旅人',sources=[row])
    assert {im.info['source_url'].rsplit('/',1)[-1] for im in art.collect(research)}=={'abc.png','Mountain%20Traveler_screenshot.png','x1.png'}
    assert research['image_diagnostics']['pages'][0]['filtered']==2


def test_an_encyclopedia_of_works_gives_no_pictures_of_other_things(site):
    from twobyteasr.caption_design.subject_facts import MOEGIRL
    page='<img src="https://pics.example.net/a.png">'
    site({MOEGIRL+'sea':page,MOEGIRL+'game':page,'https://pics.example.net/a.png':picture(1)})
    for name,fact,count in (('sea','海洋是地球上最广阔的水体。',0),('game','《海洋》是一款冒险游戏。',1)):
        row=dict(url=MOEGIRL+name,verified=True,scope='subject',title='a',fact=fact)
        assert len(art.collect(dict(subject='png',sources=[row])))==count,name


def test_only_pages_the_look_up_verified_give_pictures(monkeypatch):
    monkeypatch.setattr(art,'get',lambda *a,**k:pytest.fail('forbidden'))
    research={'sources':[dict(url=PAGE,verified=False),dict(url=PAGE+'2',verified='yes'),dict(url=PAGE+'3')]}
    assert not art.collect(research) and research['image_diagnostics']['pages']==[]
    with pytest.raises(InterruptedError):art.collect({},cancel_check=lambda:True)


def test_any_verified_article_may_give_pictures_the_subjects_own_first(site):
    own,work='https://wiki.example.org/own','https://other.example.net/work'
    first,second=picture(1),picture(2)
    img='<img src="https://pics.example.net/%s.png">'
    asked=site({own:img%'a'+img%'b'+img%'copy',work:img%'c','https://pics.example.net/a.png':first,'https://pics.example.net/copy.png':first,
                'https://pics.example.net/b.png':second,'https://pics.example.net/c.png':picture(3)})
    research={'sources':[dict(url=work,verified=True,scope='work'),dict(url=own,verified=True,scope='subject')]}
    chosen=art.collect(research)
    notes=research['image_diagnostics']
    assert [im.info['page_url'] for im in chosen]==[own,work,own], 'one of each article before a second'
    assert len({im.info['source_url'] for im in chosen})==3 and [row.get('rejected') for row in notes['candidates']].count('duplicate')==1
    pages,pictures=[limits for url,limits in asked if url in (own,work)],[limits for url,limits in asked if '/pics.' in url]
    assert all(row['same_host'] and row['limit']<=1600000 and 'text/html' in row['types'] for row in pages)
    assert all(row['same_host'] and row['limit']<=6500000 and not row['cut'] and set(row['types'])==set(art._TYPES) for row in pictures)
    assert all(0<row['seconds']<=20 for row in pages+pictures)
    json.dumps(notes)


def test_time_and_cancel_stop_the_pictures(site):
    slow=lambda:time.sleep(1.2) or picture(1)
    site({PAGE:'<img src="https://pics.example.net/a.png">','https://pics.example.net/a.png':slow})
    research={'sources':[dict(url=PAGE,verified=True,scope='subject')]}
    start=time.monotonic()
    assert art.collect(research,seconds=.4)==[] and time.monotonic()-start<1
    assert research['image_diagnostics']['unfinished']==1
    calls=[]
    with pytest.raises(InterruptedError):art.collect(research,cancel_check=lambda:calls.append(1) or len(calls)>3)
