"""What is known about the subject a request names, read from encyclopedias (2026-12-31).

User: a Minecraft design came back with a staff and a "grass ridge", things Minecraft does not have. The brief
said only that Minecraft is a world of blocks, so the AI filled the rest from other games. Here the article of
the named work is read and the things it links to are handed on, by name and with the page they came from. They
are the only subject-specific things such a design may contain; ``problems`` finds the others. Without an article
the AI may use what it knows and the person's own picture, and the design says that its details are assumptions.

Every subject goes the same way: its name, then the name an encyclopedia's own search offers for it, then the work
it belongs to. No work has pages, words or rules of its own here.

Only the name of the work leaves the computer. 百度百科 and the 中文 Minecraft Wiki refuse programs (robots rule,
bot check), so they are not asked. 萌娘百科 answers in mainland China, Wikipedia elsewhere; either is enough.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from html.parser import HTMLParser
import json
import re
import time
from urllib.parse import quote, unquote, urlencode

MOEGIRL = 'https://zh.moegirl.org.cn/'
ZH_WIKI, EN_WIKI = 'https://zh.wikipedia.org/zh-cn/', 'https://en.wikipedia.org/wiki/'
SITES = {MOEGIRL: '萌娘百科', ZH_WIKI: '维基百科', EN_WIKI: 'Wikipedia'}
SEARCH = 'https://zh.wikipedia.org/w/api.php?', 'https://en.wikipedia.org/w/api.php?'
MOST = 36                       # names handed to the design AI
_CJK = re.compile(r'[一-鿿]')
# An article about a work, a figure or a feast: its things are facts. One about a style or a mood is not.
_KINDS = (r'(?:游戏|遊戲|手游|网游|动画|動畫|漫画|漫畫|电影|電影|小说|小說|电视剧|電視劇|剧集|角色|节日|節日|乐队|乐团|企划|专辑|歌曲|虚拟歌手|虚拟主播|'
          r'\b(?:game|film|movie|novel|anime|manga|series|character|band|album|festival|franchise)\b)')
_WORK = re.compile(_KINDS, re.I)
_RECORD = re.compile(r'[(（][^)）]*(?:专辑|歌曲|音乐|乐队|单曲|\b(?:album|song|band|single|EP)\b)', re.I)
_IS_WORK = re.compile(r'(?:是|为|為|\bis\b|\bwas\b)[^。；]{0,90}?'+_KINDS, re.I)
_TECHNIQUE = re.compile(r'^(?:[的感系风風与和\s、+·]|像素|体素|點陣|点阵|水墨|书法|書法|国潮|國潮|古风|古風|科技|未来|未來|复古|復古|极简|極簡|简约|簡約|可爱|可愛|卡通|手绘|手繪|'
                        r'涂鸦|塗鴉|赛博朋克|賽博朋克|蒸汽朋克|蒸汽波|霓虹|波普|哥特|洛可可|巴洛克|包豪斯|浮世绘|浮世繪|新粗野主义|孟菲斯|金属|金屬|'
                        r'玻璃|冰雪|火焰|故障|综艺|綜藝|日系|韩系|欧美|商务|高级|温馨|搞笑|恐怖|pixel(?: art)?|voxel|cyberpunk|steampunk|vaporwave|'
                        r'minimal\w*|retro|vintage|neon|graffiti|art deco|bauhaus)+$', re.I)
# What the person's own film is, not what it is about: 海洋纪录片 is about 海洋.
FORM = re.compile(r'\s*(?:的|之)?(?:纪录片|紀錄片|科普|vlog|视频|影片|短片|直播|解说|教程|开箱|评测|测评|访谈|日常|攻略|documentary|video)+$', re.I)
# Things AIs like to add to any fantasy or game. Each row is one thing under its usual names.
THINGS = (
    ('法杖', '魔杖', '权杖', '魔法杖', 'wand', 'magic staff', 'scepter', 'sceptre'),
    ('药水', '魔药', '药瓶', '药剂', '药液', '烧瓶', '炼金瓶', '魔瓶', 'potion', 'flask'),
    ('坩埚', '炼金炉', 'cauldron'), ('符文', '符咒', '咒文', 'rune'), ('法阵', '魔法阵', '法印', '魔法圆', 'magic circle'),
    ('魔法书', '咒语书', '魔导书', '附魔书', 'spellbook', 'enchanted book'), ('卷轴', 'scroll'), ('水晶球', 'crystal ball'),
    ('水晶', '晶簇', '晶石', '晶体', 'crystal'), ('宝石', '钻石', '翡翠', 'gem', 'diamond', 'emerald'), ('矿石', '矿脉', '矿物', 'ore'),
    ('长剑', '宝剑', '巨剑', '圣剑', '大剑', '短剑', '剑', 'sword'), ('匕首', 'dagger'), ('弓箭', '长弓', '弩'),
    ('战斧', '斧头', '斧', 'axe'), ('战锤', '锤子', '重锤', 'hammer', 'mace'), ('长矛', '长枪', '三叉戟', 'spear', 'trident'),
    ('镐', 'pickaxe'), ('锄头', '锄', 'hoe'), ('铲子', '铁铲', '铲', 'shovel'), ('镰刀', 'scythe'), ('盾牌', '盾', 'shield'),
    ('盔甲', '铠甲', '护甲', 'armor', 'armour'), ('头盔', 'helmet'), ('王冠', '皇冠', '冠冕', 'crown'), ('礼帽', '高帽', 'top hat'),
    ('斗篷', '披风', 'cloak'), ('面具',), ('羽翼', '翅膀', '天使翼', '鞘翅', 'wings'),
    ('巨龙', '飞龙', '末影龙', '龙', 'dragon'), ('凤凰', 'phoenix'), ('独角兽', 'unicorn'), ('骷髅', '骷髏', 'skeleton', 'skull'),
    ('僵尸', '丧尸', 'zombie'), ('幽灵', '鬼魂', '恶魂', 'ghost'), ('史莱姆', 'slime'), ('精灵', 'elf', 'fairy'), ('哥布林', 'goblin'),
    ('巫师', '法师', '女巫', '魔女', 'wizard', 'witch', 'mage'), ('骑士', 'knight'), ('城堡', 'castle'), ('高塔', '塔楼', '魔塔'),
    ('神殿', '神庙', '寺庙', 'temple'), ('祭坛', '石坛', 'altar'), ('石碑', '方尖碑', 'obelisk'), ('传送门', 'portal'), ('宝箱', '箱子', 'treasure chest'),
    ('火把', '火炬', 'torch'), ('灯笼', 'lantern'), ('蜡烛', 'candle'), ('钥匙',), ('金币', '硬币', 'coin'), ('齿轮', 'gear'),
    ('飞船', '宇宙飞船', '战舰', 'spaceship'), ('机甲', '机器人', 'mecha', 'robot'), ('手枪', '步枪', '枪械', 'gun', 'rifle'), ('炸弹', 'TNT', 'bomb'),
    ('海盗船', '帆船', 'pirate ship'), ('船锚', 'anchor'), ('蘑菇', 'mushroom'), ('音符', 'musical note'),
    ('磁带', 'cassette'), ('墓碑', 'tombstone'), ('南瓜', '南瓜灯', 'pumpkin'), ('魔方', 'rubik'), ('沙漏', 'hourglass'), ('羽毛笔', 'quill'),
)
_NOISE = re.compile(r'\d|^[a-z]|[:：·/（(]|'
                    # Makers, shops, platforms and reviewers.
                    r'IGN|PC Gamer|Destructoid|Metacritic|Eurogamer|Kickstarter|OpenCritic|Oricon|Microsoft|Mojang|iOS|Android|Windows|Linux|Steam|Xbox|Nintendo|'
                    r'PlayStation|Wii|Switch|Unity|Java|YouTube|Studio|公司|工作室|网易|腾讯|米哈游|微软|索尼|任天堂|平台|手机|主机|引擎|市场|网站|论坛|社区|'
                    # Words about an article or a product, not things in the work.
                    r'Search$|English$|Play$|MOBA|RPG|手游|电视动画|第.季|娱乐|游戏$|版$|版本|语$|语言|年|搜索|存档|档案|页面|类型|百科|条目|模板|分类|列表|奖$|'
                    r'销量|销售|代码|编程|软件|程序|服务器|电脑|计算机|文化|教育|音乐$|玩家|作者|编剧|导演|监督|声优|配音|系统|模式|制作|'
                    r'这里|国际|审查|自定义|命令|成就|进度|皮肤|模组|品种|合成|'
                    r'全球|亚洲|南亚|欧洲|美洲|北京|东京|澳门|新加坡|马来西亚|'
                    r'^(?:中国|美国|日本|英国|法国|德国|瑞典|韩国|俄罗斯|台湾|香港|英语|日语|中文|汉语|英文|维基|编辑|来源|参考|作品|游戏|角色|人物|动画|漫画|小说|电影|'
                    r'剧情|故事|世界|官方|简介|开发|发行|评价|注释|外部|消歧义|萌点|现实|历史|音乐|科技|视频|网络|文件|创造|生存|冒险|沙盒|独立|开放|多人|单人)')
_CONCRETE = re.compile(r'(?:方块|石|矿|木|树|草|花|叶|果|菜|瓜|菇|剑|镐|斧|弓|箭|枪|锹|铲|锄|刀|杖|盾|甲|盔|帽|冠|衣|袍|裙|靴|翼|角|尾|耳|怪|兽|龙|狼|猫|狗|兔|狐|'
                       r'熊|鸟|鸡|牛|羊|猪|马|鱼|虫|蛛|蜂|怕|尸|骨|灵|人|王|神|魔|妖|船|车|桥|塔|城|堡|屋|村|岛|洞|井|门|箱|台|炉|灯|炬|旗|钟|镜|瓶|书|画|'
                       r'锭|珠|晶|钻|金|铁|铜|沙|土|泥|水|火|冰|雪|雷|星|月|日|云|晴|发|瞳|链|环|符|印|徽|饼|酒|茶)$')
_SKIP = re.compile(r'navbox|reference|reflist|\btoc\b|mw-editsection|metadata|catlinks|noprint|sistersite|infobox-below|mw-hidden|navigation|sidebar', re.I)
_VOID = {'br', 'img', 'hr', 'input', 'meta', 'link', 'source', 'wbr', 'area', 'col', 'embed', 'track'}


class _Article(HTMLParser):
    """The article's own words and the things it links to; menus, notes and series boxes are left out."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.hidden, self.words, self.links, self.link = [], 0, [], [], None
        self.doubtful = False
        self.credits = 0        # Inside the box that names the maker and the platforms.

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            if tag == 'br' and not self.hidden:
                self.words.append('\n')
            return
        attrs = dict(attrs)
        marked = ' '.join(filter(None, (attrs.get('class'), attrs.get('id'))))
        hide = tag not in ('html', 'body', 'main') and (tag in ('script', 'style', 'noscript', 'nav', 'footer', 'sup', 'title')
                                                        or bool(_SKIP.search(marked)))
        self.doubtful |= bool(re.search(r'disambigbox|dmbox-disambig', marked, re.I))
        credits = tag == 'table' and bool(re.search(r'\binfobox\b', marked))
        self.stack.append((tag, hide, credits))
        self.hidden += hide
        self.credits += credits
        if tag == 'a' and not self.hidden:
            self.link = [attrs.get('href') or '', '', bool(self.credits)]

    def handle_endtag(self, tag):
        if not any(row[0] == tag for row in self.stack):
            return
        while self.stack:
            name, hide, credits = self.stack.pop()
            self.hidden -= hide
            self.credits -= credits
            if name == tag:
                break
        if tag == 'a' and self.link:
            self.links.append((self.link[0], ' '.join(self.link[1].split()), self.link[2]))
            self.link = None
        if tag in ('p', 'li', 'div', 'td', 'th', 'dd', 'dt', 'h1', 'h2', 'h3', 'h4', 'tr') and not self.hidden:
            self.words.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.words.append(data)
            if self.link:
                self.link[1] += data


def read_article(page):
    """``(text, [(href, words, in the credits box)], names several things)`` of one encyclopedia page."""
    parser = _Article()
    parser.feed(page)
    text = re.sub(r'[ \t\xa0]+', ' ', ''.join(parser.words))
    return text, parser.links, parser.doubtful or '消歧义页' in text[:600] or 'may refer to' in text[:400]


def _meant(name, links, asked):
    """Of the pages behind one name, the one the request speaks about; otherwise the work itself."""
    found = [unquote(href.split('/')[-1]).replace('_', ' ') for href, *_rest in links]
    found = [title for title in found if title.startswith(name) and re.search(r'[(（]', title[len(name):len(name)+2])]
    found.sort(key=lambda title: bool(_RECORD.search(title)))       # A look is asked for: a record comes last.
    for kind in (r'游戏|game', r'动画|anime', r'漫画|manga|comic', r'电影|film|movie', r'小说|novel', r'角色|character'):
        if re.search(kind, asked, re.I):
            found.sort(key=lambda title: not re.search(kind, title, re.I))
    works = [title for title in found if _WORK.search(title[len(name):])]
    return next(iter(works or found), '')


def _elements(text, links, names, site, url):
    """Things the article speaks about more than once, the tangible ones first."""
    counted = {}
    makers = {words for _href, words, credits in links if credits}
    for _href, words, _credits in links:
        words = words.strip('「」『』《》“”" ')
        chinese = bool(_CJK.search(words))
        if (not (2 <= len(words) <= 8 if chinese else 3 <= len(words) <= 22) or _NOISE.search(words)
                or not chinese and not re.fullmatch(r"[A-Za-z][A-Za-z' -]+", words)
                or words in makers or f'《{words}》' in text or any(words.casefold() in name.casefold() for name in names if name)):
            continue
        counted[words] = counted.get(words) or text.count(words)
    if sum(count >= 2 and bool(_CJK.search(word)) for word, count in counted.items()) >= 8:
        # In a Chinese article a name left in Latin letters is nearly always a person, a company or an event.
        counted = {word: count for word, count in counted.items() if _CJK.search(word)}
    ranked = sorted(((count*(4 if _CONCRETE.search(word) else 1), word) for word, count in counted.items() if count >= 2),
                    key=lambda row: (-row[0], row[1]))
    rows = []
    for weight, word in ranked[:MOST*2]:
        at = text.find(word)
        rows.append(dict(name=word, weight=weight, source=site, url=url,
                         quote=' '.join(text[max(0, at-14):at+len(word)+22].split())))
    return rows


def _lead(text, names):
    says = re.compile(r'^[《「『“"]?(?:'+'|'.join(re.escape(name) for name in names if name)+r')[》」』”"!！]*\s*(?:[（(][^）)]*[）)]\s*)?'
                      r'[^，。]{0,16}?(?:是|(?<!作)[为為]|\b(?:is|was|are)\b)', re.I)
    named = []
    for line in text.split('\n'):
        line = ' '.join(line.split())
        if (len(line) >= 30 and any(name and name.casefold() in line.casefold() for name in names)
                and not re.search(r'^(?:欢迎|歡迎|关于|關於|本条目|本页|本文|提示|For )|协助编辑|消歧义|萌娘百科', line)):
            named.append(line[:260])
    named.sort(key=lambda line: (not (says.search(line) and _IS_WORK.search(line)), not says.search(line)))
    return next(iter(named), '')


def _offered(fetch, name, deadline):
    """The article an encyclopedia's own search has for a name: ``[(title, English title, what it must mention)]``.

    原神芙宁娜 has no page of its own; 芙宁娜 has, and it speaks of 原神. A title unrelated to the name is left out."""
    asked = SEARCH[not _CJK.search(name)]+urlencode(dict(
        action='query', format='json', generator='search', gsrsearch=name, gsrlimit=5, prop='langlinks', lllang='en', lllimit=10))
    rows = json.loads(fetch(asked, max(.4, min(4., deadline-time.monotonic()))))['query']['pages'].values()
    wanted, found = plain_name(name), []
    for row in sorted(rows, key=lambda row: (plain_name(row['title']) != wanted, row.get('index', 9))):
        if near_name(row['title'], name):
            english = next((link['*'] for link in row.get('langlinks', ()) if link.get('lang') == 'en'), '')
            found.append((_simple(row['title']), english, wanted.replace(plain_name(row['title']), '', 1)))
    return found[:1]


def _page(fetch, prefix, wanted, names, asked, deadline, offered=tuple):
    """One encyclopedia's article of the first name it knows. ``wanted``: ``[(name, what the article must mention)]``."""
    refused = ''

    def candidates():
        yield from wanted
        if not refused:
            yield from offered()

    for name, must in candidates():
        for step in range(3):       # A name page leads on to one article; a late answer is asked for once more.
            left = deadline-time.monotonic()
            if left < .4:
                raise TimeoutError('out of time')
            url = prefix+quote(name.replace(' ', '_'))
            try:
                text, links, several = read_article(fetch(url, min(7., left)).decode('utf8', 'replace'))
            except Exception as exc:  # noqa: BLE001 - a missing article is told from a closed door below
                refused = type(exc).__name__+' '+str(exc)[:60]
                if 'not a public page' in str(exc):
                    refused = ''
                elif isinstance(exc, (TimeoutError, ConnectionError)) and step < 2 and deadline-time.monotonic() > 1:
                    continue
                break
            refused = ''
            if several:
                name = _meant(name, links, asked)
                if name:
                    continue
                break
            known = [*names, re.sub(r'\s*[(（].*', '', name)]
            lead = _lead(text, known)
            if not lead or must and plain_name(must) not in re.sub(r'[\s·:：]', '', _simple(text)).casefold():
                break
            return dict(text=text, lead=lead, url=url, title=name, site=SITES[prefix], rows=_elements(text, links, known, SITES[prefix], url))
    if refused:
        raise ConnectionError(refused)
    return None


def _simple(text):
    from ..subtitle_rules.chinese_script import to_simplified
    return to_simplified(str(text or ''))


def plain_name(name):
    """A name without what follows in brackets, spaces and dots: 塞尔达传说：王国之泪 and 塞尔达传说 王国之泪 are one."""
    return re.sub(r'[\s·:：]', '', re.sub(r'(?<=\S)\s*[(（].*', '', _simple(name))).casefold()


def near_name(title, name):
    """Is this title the name, its beginning or end, or the name with a subtitle (巫师3：狂猎)?
    Any longer one is something else: 诺伊塔尔 for 诺伊塔, 海洋公园 for 海洋."""
    title, name, main = plain_name(title), plain_name(name), plain_name(re.split('[:：]', _simple(title))[0])
    return len(title) > 1 and (name.startswith(title) or name.endswith(title) or main == name)


def is_technique(name):
    """A way of drawing or a mood, not a work: 像素, 赛博朋克."""
    return bool(_TECHNIQUE.match(name))


def work_named(raw, term):
    """The work a request names. 「像素风，参考我的世界」 names a way of drawing first; the work comes after it."""
    from .subject_references import subject_of
    if term and not is_technique(term):
        return term
    for part in re.split(r'[，。；、,;:：！!？?（）()「」\n]+', str(raw or '')):
        part = re.sub(r'^(?:请|再|要|就|并)?(?:参考|參考|模仿|仿照|类似|照着|按照?|来自|出自)', '', part.strip())
        name = subject_of(part)
        if 1 < len(name) <= 20 and not is_technique(name) and not re.search(r'不要|字幕|文字|颜色|背景', name):
            return name
    return term


def look_up(subject, *, asked='', work='', fetch, seconds=8., cancelled=lambda: False, search=None):
    """What is written about ``subject``, someone or something of ``work`` when that is given. Raises only for a cancel.

    ``status``: found, not_found (they answered and know no such name), unreachable or not_a_work. ``strict`` says
    a work is meant, so a design may use nothing else than what was found. ``pages`` are about it; ``read`` tells an
    article that was opened from a summary of the search. ``search`` is the program's own keyed search, asked only
    when no encyclopedia helped."""
    facts = dict(subject=f'{work} {subject}'.strip(), english='', status='not_found', strict=False, lead='', elements=[],
                 present=[], sources=[], pages=[], tried=[], text='')
    if not subject or is_technique(subject):
        facts['status'] = 'not_a_work'
        return facts
    deadline = time.monotonic()+max(.5, seconds)
    about = FORM.sub('', subject)
    names = [subject, *([about] if about != subject and len(about) > 1 and not is_technique(about) else [])]
    chinese = bool(_CJK.search(subject))
    jobs = [(prefix, group, must, scope) for group, must, scope in ((names, work, 'subject'), ([work], '', 'work')) if group[0]
            for prefix in (MOEGIRL, ZH_WIKI, *(() if _CJK.search(group[0]) else (EN_WIKI,)))]
    pages, failures = [], 0
    pool = ThreadPoolExecutor(max_workers=len(jobs)+2, thread_name_prefix='subject-facts')
    try:
        titles = pool.submit(_offered, fetch, names[-1], deadline)

        def offered(at=0):
            try:
                found = titles.result(max(.1, deadline-time.monotonic()-1))
            except Exception:  # noqa: BLE001 - the search is a help
                return []
            return [(row[at], work or row[2] if not at else '') for row in found if row[at]]

        tasks = {pool.submit(_page, fetch, prefix, [(name, must) for name in group], group, asked, deadline,
                             offered if scope == 'subject' else tuple): (prefix, scope) for prefix, group, must, scope in jobs}
        # A Chinese name's English article adds pictures and words about the look; its things are named in the others.
        abroad = pool.submit(_page, fetch, EN_WIKI, (), names, asked, deadline, lambda: offered(1)) if chinese else None
        pending = {*tasks, *([abroad] if abroad else ())}
        while pending and time.monotonic() < deadline:
            if cancelled():
                raise InterruptedError('主题查证已取消')
            _done, pending = wait(pending, timeout=.08)
        for task, (prefix, scope) in tasks.items():
            if SITES[prefix] not in facts['tried']:
                facts['tried'].append(SITES[prefix])
            page = None
            try:
                if task in pending:
                    raise TimeoutError(SITES[prefix])
                page = task.result()
            except Exception:  # noqa: BLE001 - one closed door leaves the others
                failures += 1
            if page:
                pages.append(dict(page, scope=scope, read=True))
        if abroad and abroad not in pending and not abroad.exception() and abroad.result():
            page = abroad.result()
            pages.append(dict(page, rows=[] if any(other['rows'] for other in pages) else page['rows'], scope='subject', read=True))
        if titles.done() and not titles.exception():
            facts['english'] = next((plain for row in titles.result() for plain in [re.sub(r'\s*\(.*', '', row[1])] if plain), '')
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if not pages and search:
        facts['tried'].append('DeepSeek 搜索')
        try:
            pages = _searched(search(f'{facts["subject"]} 百科 介绍 角色 道具 场景'), names)
        except Exception:  # noqa: BLE001 - a help, never a reason to fail
            pass
    if cancelled():
        raise InterruptedError('主题查证已取消')
    # Without an article only the request itself can say that a work is meant.
    named = bool(work) or '《' in asked or bool(_WORK.search(asked))
    if not pages:
        facts['status'] = 'unreachable' if failures == len(jobs) else 'not_found'
        facts['strict'] = named or failures == len(jobs)
        return facts
    from .subject_references import look_passages
    merged = {}
    for page in pages:
        for row in page['rows']:
            kept = merged.setdefault(row['name'], dict(row, weight=0))
            kept['weight'] += row['weight']
    ranked = sorted(merged.values(), key=lambda row: (-row['weight'], row['name']))[:MOST]
    text = _simple('\n'.join(page['text'] for page in pages))
    facts.update(status='found', lead=min((page['lead'] for page in pages), key=lambda lead: not _IS_WORK.search(lead)), text=text[:160000],
                 elements=[{k: row[k] for k in ('name', 'source', 'url', 'quote')} for row in ranked],
                 present=[row[0] for row in THINGS if _names_in(row, text)],
                 sources=[dict(site=page['site'], url=page['url']) for page in pages],
                 pages=[dict(title=page['title'], url=page['url'], scope=page['scope'], read=page['read'], lead=page['lead'],
                             look=look_passages(page['text'], 700)) for page in pages])
    facts['strict'] = named or any(_IS_WORK.search(page['lead']) for page in pages)
    return facts


def _searched(rows, names):
    """The program's own search, its summaries read like short articles."""
    pages = []
    for row in rows or ():
        text = str(row.get('summary') or row.get('snippet') or '')
        site, url = str(row.get('title') or '')[:60], str(row.get('url') or '')[:300]
        if any(name.casefold() in (site+text).casefold() for name in names):
            links = [('', word, False) for word in re.findall(r'[「“《]([^「”」》]{2,8})[」”》]', text)]
            pages.append(dict(text=text, lead=_lead(text, names), url=url, title=site, site=site, scope='subject', read=False,
                              rows=_elements(text*2, links, names, site, url)))
    return pages[:4]


def _names_in(row, text):
    """The names of one thing that ``text`` uses. Latin names count only as whole words."""
    lower = text.casefold()
    return [name for name in row if (name in text if _CJK.search(name) else re.search(r'\b'+re.escape(name.casefold())+r's?\b', lower))]


# ---------------------------------------------------------------- using them
FILE = 'subject-facts.json'


def keep(folder, facts):
    """The whole evidence beside the request; the design AI gets ``for_brief`` only."""
    from pathlib import Path
    if facts and facts.get('strict'):
        (Path(folder)/FILE).write_text(json.dumps(facts, ensure_ascii=False, indent=1), 'utf8')


def kept(folder):
    from pathlib import Path
    try:
        facts = json.loads((Path(folder)/FILE).read_bytes())
    except (OSError, ValueError):
        return {}
    return facts if isinstance(facts, dict) and facts.get('strict') else {}


def nothing_found(subject=''):
    """What the design AI is told when no outside material exists. Nothing is filled in for it."""
    return (f'没有查到{f"「{subject}」的" if subject else ""}外部资料。可以用你自己的通用知识和用户给的参考图；'
            '拿不准的具体细节写明是你自己的设定，不当成事实，也不搬别的作品的。')


def for_brief(facts):
    """The part the design AI reads; ``{}`` when no particular work is meant."""
    if not facts or not facts.get('strict'):
        return {}
    found = facts['status'] == 'found'
    return dict(subject=facts['subject'], status=facts['status'], about=facts['lead'][:200],
                elements=[row['name'] for row in facts['elements']], present=facts['present'],
                sources=[dict(row) for row in facts['sources']],
                rule=('elements 和 present 是从百科条目里抄下的、这部作品里真实存在的东西。专属的物件、生物、场景只能从里面选，'
                      '不能新造，也不能搬别的作品的。' if found else nothing_found(facts['subject'])))


def _tried(facts):
    return '、'.join(facts['tried'])+('都没打开' if facts['status'] == 'unreachable' else '里都没有')


def report(facts):
    """What the person is told about the lookup."""
    if not facts or not facts.get('strict'):
        return ''
    if facts['elements']:
        return (f"{facts['subject']}里真实有的：{'、'.join(row['name'] for row in facts['elements'][:8])}"
                f"（{'、'.join(dict.fromkeys(row['site'] for row in facts['sources']))}）")
    if facts['status'] == 'found':
        return f"查到了「{facts['subject']}」的条目，没有可列的专属元素"
    return f"没有查到「{facts['subject']}」的外部资料（{_tried(facts)}），这次按 AI 自己的了解和你的参考图设计"


def spoken(subject, brief):
    """The other true sources of a design: the request, the pictures it came with, the pages that were read."""
    seen = (brief.get('reference') or {}).get('must_keep') or []
    said = [str(row.get(key) or '') for row in brief.get('sources') or () if isinstance(row, dict) for key in ('excerpt', 'fact')]
    return ' '.join([str(subject), *map(str, seen), *said])


CONTRACT = ('创作数据 visual_brief.facts 是查证结果，照其中的 rule 做。每案另填 "elements"，逐一列出你用到的专属物件、生物、场景：status 是 found 时'
            '原样抄自 facts.elements、facts.present 或用户原话，没有就填空数组；不是 found 时照实列出你自己设定的。'
            'name 用其中一个元素、作品名或用户原话里的词，不造新名词。')
_PLAIN = re.compile(r'像素|点阵|方格|方块|网格|阶梯|台阶|字幕|标题|字形|字阶|画面|轮廓|剪影|留白|中心|对角|空间|世界|时刻|瞬间|节奏|几何|线条|色块|斜切|错位|堆叠|拼合|落定|展开|'
                    r'[格子阶梯层叠块字幕题标线框边光影色切落拼推升碎震跳动闪静大小双三单斜横竖直正反黑白红橙黄绿青蓝紫金银灰与和的之上下左右内外中高低快慢明暗轻重厚薄'
                    r'浮崩刻印雕砌垒筑墙面角圆环带条片束流起合开关入出转折一二四五六七八九十新旧风格版式版案·\s\-—_/、，]')


def _comparable(name, facts):
    """An English article says nothing about a Chinese name, and the other way round."""
    if _CJK.search(name):
        return len(_CJK.findall(facts.get('text', '')[:20000])) > 300
    return len(re.findall(r'[A-Za-z]{3,}', facts.get('text', '')[:60000])) > 80


def _real(name, facts, spoken):
    """The articles, the person or the work's own name use this word."""
    if not name.strip():
        return True
    lower = _simple(name).casefold().strip()
    if (lower in _simple(' '.join((spoken, facts['subject'], *facts['present']))).casefold()
            or any(_names_in(row, lower) and row[0] in facts['present'] for row in THINGS)):
        return True
    if not _comparable(lower, facts):
        return True
    return lower in facts['text'].casefold()


def _parts(name):
    """What is left of a name without words for shape, colour and movement: 草脊字阶 -> 草脊."""
    return [part for part in _PLAIN.split(_simple(name)) if part and len(part) > 1]


def _unknown_name(name, facts, spoken):
    """The invented part of a name: nothing when one real thing is in it, or only words for shape and movement."""
    name, parts = _simple(name), _parts(name)
    known = [facts['subject'], *(row['name'] for row in facts['elements']), *facts['present']]
    if any(_simple(word).casefold() in name.casefold() for word in known) or any(_real(part, facts, spoken) for part in parts):
        return []
    if any(name[at:at+3] in facts.get('text', '') for at in range(len(name)-2) if len(_CJK.findall(name[at:at+3])) == 3):
        return []
    return parts


def unfounded(text, facts, spoken):
    """Things of ``THINGS`` named here that neither the articles nor the person mention."""
    text = re.sub(r'矛盾|(?:不要|不用|不画|不写|没有|避免|禁止|禁用|拒绝|而非|不是|不含)[^，。；、\n]{1,20}', '', _simple(text))
    spoken = _simple(spoken)
    return [max(used, key=len) for row in THINGS for used in [_names_in(row, text)]
            if used and row[0] not in facts['present'] and not _names_in(row, spoken)
            and not any(name in facts.get('text', '') for name in used if len(name) > 1 and _CJK.search(name))]


def _strangers(idea, facts, spoken):
    listed = [str(name)[:24] for name in idea.get('elements') or () if isinstance(name, str)]
    said = [name for name in listed if not _real(name, facts, spoken) and _PLAIN.sub('', name).strip()]
    named = _unknown_name(idea['name'], facts, spoken)
    return list(dict.fromkeys(unfounded(idea['name']+'，'+idea['design'], facts, spoken)+said+named))


def problems(ideas, facts, spoken):
    """Why the plan goes back, in words the AI can act on; '' when everything in it is real or nothing is known."""
    if not facts or facts['status'] != 'found':
        return ''
    found = dict.fromkeys(name for idea in ideas for name in _strangers(idea, facts, spoken))
    if not found:
        return ''
    real = '、'.join([*(row['name'] for row in facts['elements'][:24]), *facts['present'][:16]])
    return ('、'.join(found)+f' 在「{facts["subject"]}」的资料和用户原话里都没有，删掉或换成真实元素，名字也要改。'
            +('可用的真实元素：'+real if real else '资料里没有可列的专属元素，用作品名、用户原话和你有把握的形状、颜色、动作。'))


def corrected(idea, facts, spoken):
    """The idea without what the articles do not have, when the AI was already asked once. Without an article it
    stays as it is and says whose idea its details are."""
    idea = dict(idea)
    if not facts:
        return idea
    if facts['status'] != 'found':
        idea['design'] = idea['design'][:1100]+f'（没有查到「{facts["subject"]}」的外部资料，画面里的具体细节是设计时自己的设定。）'
        return idea
    strangers = _strangers(idea, facts, spoken)
    if strangers:
        pieces = re.findall(r'[^，。；！!;,\n]+[，。；！!;,\n]?', idea['design'])
        rest = ''.join(piece for piece in pieces if not any(word in _simple(piece) for word in strangers)).strip('，；, ')
        real = [row['name'] for row in facts['elements'] if row['name'] in idea['design']] or [row['name'] for row in facts['elements'][:1]]
        if len(rest) < 16:
            rest = f'以{real[0] if real else facts["subject"]}的真实样子点题，字形、构图和动作都围绕它重新安排。'+rest
        idea['design'] = rest if rest[-1] in '。！!' else rest+'。'
        if any(word in _simple(idea['name']) for word in strangers):
            idea['name'] = (real[0] if real else facts['subject'])[:40]
        idea['elements'] = [name for name in idea.get('elements') or () if isinstance(name, str) and name not in strangers]
    return idea
