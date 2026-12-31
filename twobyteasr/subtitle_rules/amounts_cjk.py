"""Chinese and Japanese amounts (see ``amounts``). Text arrives in one written form: 時 is 时, 億 is 亿."""
from __future__ import annotations

from fractions import Fraction as F
import re

from .amounts import (DIGITS, SCALE_WORDS, Page, Amount, clock_values, decimal_value, han_values, piece,
                      shared_formats, span, version)

HOUR, DAY = 3600, 86400
PERIODS = {
    **dict.fromkeys(('午前', '上午', '早上', '早晨', '清晨', '清早', '一早', '今早', '明早', '早朝', '凌晨', '明け方', '朝',
                     '早'), 'am'),
    **dict.fromkeys(('午后', '下午', '傍晚', '夕方'), 'pm'), **dict.fromkeys(('中午', '昼', '正午'), 'noon'),
    **dict.fromkeys(('晚上', '夜里', '深夜', '半夜', '夜中', '午夜', '今晚', '昨晚', '明晚', '当晚', '晚', '夜'), 'night'),
}
PERIOD_BEFORE = re.compile('(?P<p>' + '|'.join(sorted(PERIODS, key=len, reverse=True))
                           + r')(?:的|の|は|に|大概|大约|差不多|约|到|都|,|、|\s){0,2}$')
CURRENCY = {
    'JPY': ('日元', '日币', '円', '日本円', 'JPY'), 'CNY': ('人民币', '人民元', '元', 'RMB', 'CNY'),
    'USD': ('美元', '美金', '美刀', '刀', 'ドル', '米ドル', 'USD', 'US$', '$'), 'EUR': ('欧元', '歐元', 'ユーロ', '€', 'EUR'),
    'GBP': ('英镑', '英鎊', 'ポンド', '£', 'GBP'), 'KRW': ('韩元', '韓元', '韩币', '韓币', 'ウォン', '₩', 'KRW'),
    'HKD': ('港元', '港币', '香港ドル', 'HK$', 'HKD'), 'TWD': ('新台币', '台币', '台湾ドル', 'NT$', 'TWD'),
    'CAD': ('加元', '加币', 'CA$', 'CAD'), 'AUD': ('澳元', '澳币', 'AU$', 'AUD'), 'RUB': ('卢布', 'ルーブル'),
    '?': ('块钱', '块', '¥'),
}
CODES = {surface: code for code, surfaces in CURRENCY.items() for surface in surfaces}
_CURRENCY = '|'.join(re.escape(surface) for surface in sorted(CODES, key=len, reverse=True))
MONEY_AFTER = re.compile(rf'\s*(?P<c>{_CURRENCY})(?![A-Za-z]|(?<=元)[气氣素化件旦老首帅帥祖凶]|(?<=刀)[子片具法叉剑刃流光锋口])(?:(?P<more>[0-9一二两三四五六七八九])(?![0-9十百千个]))?')
MONEY_BEFORE = re.compile(rf'(?P<s>-)?(?P<c>{_CURRENCY})\s*$')
NUMERAL = re.compile(r'(?:[几何数](?=[十百千万亿])|[零〇一二两三四五六七八九十百千万亿兆]|(?<=十)[几数])+')
DIGIT_RUN = re.compile(r'\d+(?:[.,\u2060]\d+)*')
SCALE = re.compile(r'\s?(?P<more>[多余几来数])?(?P<unit>万亿|[十百千]?[万亿兆]|[百千](?!年虫))')
LATIN_SCALE = re.compile(r'(?P<unit>[kKMBTwW])(?![A-Za-z0-9])')
AROUND = re.compile(r'[多余几来数](?!年前|日前|字)')
LINK = re.compile(r'\s*(?:~|\u2014{1,2}|\u2013|-|到|至|から|乃至)\s*(?=[0-9零一二两三四五六七八九十百千万])')

# What may follow a Han numeral so that it counts something. After digits any word may follow.
CLASSIFIERS = ('个つ人名位只条张件把辆台座栋间家本册部篇首支枝枚根颗粒滴块片朵棵株头匹羽尾群对双副套份包袋盒箱瓶缶杯碗盘皿串束玉口'
               '堆排列行圈轮局场盘顿届集季节课句字词声眼步拳刀枪箭炮门所层楼阶级等倍成折割岁才代号番回次度遍趟种类样项道题'
               '分秒刻点时天日泊周月年米斤两吨升度帧抽连发击杀战胜败杯曲通话章卷页幕期票席户室组段格格星阶关波人着位夜晚')
_COUNT = re.compile('[' + ''.join(sorted(set(CLASSIFIERS))) + ']|公斤|公里|厘米|世纪|星期|礼拜|サイ|キロ|メートル|パーセント|ドル|円|元|カ月|か月|ケ月')
# The same first character, another word: 四天王, 三日月, 二次元, 三明治.
_OTHER_WORD = re.compile(r'天[王下堂空才使]|日月|次元|分[野]|角形|月[零一二三四五六七八九十病雨兔人](?!日|号|\d)|度(?:と|假)|体|年生れ|人[称格形]|时代の|'
                         r'口气|节棍|级片|国|季(?!度)|字[架形]|声[优部]|门峡|条悟|条院|头身|点一|重')
MEASURE = {
    '英里': ('m~', F('1609.344')), '英尺': ('m~', F('0.3048')), '英寸': ('m~', F('0.0254')), '磅': ('kg~', F('0.4536')), 'マイル': ('m~', F('1609.344')),
    'フィート': ('m~', F('0.3048')), 'インチ': ('m~', F('0.0254')), 'キロ': ('', 1000), '海里': ('m', 1852),
    '公里': ('m', 1000), '千米': ('m', 1000), '厘米': ('m', F(1, 100)), '公分': ('m', F(1, 100)), '毫米': ('m', F(1, 1000)),
    '米': ('m', 1), 'メートル': ('m', 1), 'センチ': ('m', F(1, 100)), 'ミリ': ('m', F(1, 1000)), '公斤': ('kg', 1), '千克': ('kg', 1),
    '斤': ('kg', F(1, 2)), '吨': ('kg', 1000), 'トン': ('kg', 1000), 'グラム': ('kg', F(1, 1000)), '克': ('kg', F(1, 1000)),
    'km': ('m', 1000), 'cm': ('m', F(1, 100)), 'mm': ('m', F(1, 1000)), 'm': ('m', 1), 'kg': ('kg', 1), 'g': ('kg', F(1, 1000)),
}
_MEASURE = re.compile(r'\s?(' + '|'.join(sorted(MEASURE, key=len, reverse=True)) + r')(?![A-Za-z])')


def _table(*rows):
    return tuple((re.compile(pattern), frozenset((kind, F(value)) for kind, value in readings), cls)
                 for pattern, readings, cls in rows)


# Set words. An empty list of meanings: the numeral inside is no amount.
_BOTH = (
    (r'百分百|百パー(?!セント)', [('ratio', 1)], ''), (r'半分(?!钟)|一半|半数|半额|半价|对半|折半|过半', [('ratio', F(1, 2)), ('pay', F(1, 2))], ''),
    (r'(?<!\d)(?:五五开|五分五分|五五波)', [('ratio', F(1, 2))], ''),
    (r'元旦', [('month', 1), ('day', 1)], ''), (r'年底|年末|岁末', [('month', 12)], ''), (r'正午', [('clock', 720)], ''),
    (r'(?:一|1|单)(?:对|v|V|vs|VS)(?:一|1)|单挑|タイマン|サシ', [('n', 1)], ''),
    (r'百元(?:商)?店|百円(?:ショップ|店)|(?:100|百)均', [], ''), (r'朝三暮四|二次会|五十音|百合|双子座', [], ''),
    (r'世界一|日本一|天下一|三位一体|唯一|统一|万一|千万(?=别|不|要|记|小心|注意|当心|得)|百度|三角洲|三国|九州|四国|五十岚|五十岚|八百屋|第三方|四周(?![年岁])|四处|四边|四季', [], ''),
)
_BOTH += (
    (r'[每毎]一?[天日](?![次回])|日(?=[1-9一二三四五]回)', [('dur', DAY)], ''), (r'[每毎]一?(?:周|个?星期|个?礼拜)(?![一二三四五六日天](?![次个天回]))|周(?=に?[1-9一二三四五六][回日天次])', [('dur', 7 * DAY)], ''),
    (r'[每毎]一?个?月|月(?=に?[1-9一二三四五六]回)', [('months', 1)], ''), (r'[每毎]一?年', [('months', 12)], ''), (r'[每毎]一?个?小?时(?:间)?', [('dur', HOUR)], ''),
    (r'[每毎]一?分钟?', [('dur', 60)], ''), (r'[每毎]一?秒', [('dur', 1)], ''), (r'[每毎]个?人', [('n', 1)], 'person'), (r'[每毎][回次个]', [], ''),
)
ZH_WORDS = _table(*_BOTH,
    (r'全天候|全年无休|不分昼夜|昼夜不停|日夜不停', [('always', 1)], ''),
    (r'一整天|整整一天|整天|全天|终日|一天到晚', [('dur', DAY)], ''), (r'半天', [('dur', DAY // 2)], ''),
    (r'一整年|全年|整年', [('months', 12)], ''), (r'一整晚|整晚|一整夜', [('dur', DAY // 2)], ''),
    (r'圣诞节?', [('month', 12), ('day', 25)], ''), (r'平安夜', [('month', 12), ('day', 24)], ''),
    (r'万圣节?', [('month', 10), ('day', 31)], ''), (r'除夕|跨年夜?', [('month', 12), ('day', 31)], ''), (r'情人节', [('month', 2), ('day', 14)], ''),
    (r'(?:今晚|半夜|晚上|夜里)?零点(?![零一二三四五六七八九\d]|钟?[一二三四五]?十)|午夜|半夜|子夜', [('clock', 0)], ''), (r'中午', [('clock', 720)], ''),
    (r'翻倍|翻番|加倍|双倍|两倍', [('ratio', 2)], ''), (r'(?:100|一百)分满分|满分(?:100|一百)分?|满分', [('ratio', 1)], ''), (r'全部|完全|绝对|肯定|一定|彻底|全然|必定|必然|稳了|铁定|妥妥|满|十成十', [('ratio', 1)], ''),
    (r'冠军|榜首|头名|头奖|夺冠|第一', [('ord', 1), ('n', 1)], ''), (r'亚军', [('ord', 2)], ''), (r'季军', [('ord', 3)], ''),
    (r'独自(?:一人|一个人)?|(?<!第)(?:一个人|一人|自己|单独|孤身|单人|单刷)', [('n', 1)], 'person'),
    (r'[你我他她咱]们?俩|俩人?|两口子|两人|双人|二人', [('n', 2)], 'person'), (r'仨', [('n', 3)], 'person'),
    (r'两[头端侧]|俩|双方|双双|双手|双眼|双(?=[子重打排连杀眼])|两边|两者|两样|彼此|互相|一对|两下子', [('n', 2)], ''),
    (r'第二天|另外?一|另外', [('ord', 2)], ''), (r'胡说八道|一百个(?=[开放不愿])|三分钟热度|三天打鱼,?两天晒网|百折不挠|十有八九|八九不离十|三天两头|[三二四]七?[七八六]分(?!钟)|[三二四][七八六]开', [], ''),
    (r'(?<![最年])(?:初|国)一(?=$|[的了生就在读上,。.!！?？、\s])', [('n', 1), ('ord', 1), ('grade', 7)], ''),
    (r'(?<![最年])(?:初|国)二(?=$|[的了生就在读上,。.!！?？、\s])', [('n', 2), ('ord', 2), ('grade', 8)], ''),
    (r'(?<![最年])(?:初|国)三(?=$|[的了生就在读上,。.!！?？、\s])', [('n', 3), ('ord', 3), ('grade', 9)], ''),
    (r'(?<![最提升增])高一(?=$|[的了生就在读上,。.!！?？、\s])', [('n', 1), ('ord', 1), ('grade', 10)], ''),
    (r'(?<![最提升增])高二(?=$|[的了生就在读上,。.!！?？、\s])', [('n', 2), ('ord', 2), ('grade', 11)], ''),
    (r'(?<![最提升增])高三(?=$|[的了生就在读上,。.!！?？、\s])', [('n', 3), ('ord', 3), ('grade', 12)], ''),
    (r'一打', [('n', 12)], ''), (r'再来一次|再试一次|重来', [('n', 1)], 'times'),
    (r'[一1]个劲|一口气|一下子?|一次性|一会儿?|一点(?=[点也都不儿没])|第一时间|一五一十|三七二十一|四舍五入|十分(?!之|钟)|一番|再三|一二三四五六七|'
     r'乱七八糟|七七八八|五花八门|三三两两|四面八方|千层饼|三明治|三天两头|一心一意|三心二意|百分点(?!\d)', [], ''),
)
JA_WORDS = _table(*_BOTH,
    (r'24时间(?:365日|营业|体制)|年中无休|四六时中', [('always', 1)], ''),
    (r'1?一?日中(?!に|の)|[1一]日中|丸[1一]日|终日', [('dur', DAY)], ''), (r'半日', [('dur', DAY // 2)], ''),
    (r'一年中|1年中|年中', [('months', 12)], ''),
    (r'ハロウィン', [('month', 10), ('day', 31)], ''), (r'(?:100|百)点满点|满点', [('ratio', 1)], ''),
    (r'次(?=[のはに、。!！?？]|$)|别の|別の|もう一方', [('ord', 2)], ''), (r'三日坊主|二日酔|十五夜|七転び|八起き|九分九厘|十中八九|七三分け|3时のおやつ|三つ子|三日天下', [], ''),
    (r'クリスマスイブ', [('month', 12), ('day', 24)], ''), (r'クリスマス', [('month', 12), ('day', 25)], ''),
    (r'(?<!亿|万|千|百|\d)元日', [('month', 1), ('day', 1)], ''), (r'大晦日', [('month', 12), ('day', 31)], ''), (r'お?正月', [('month', 1)], ''), (r'バレンタイン', [('month', 2), ('day', 14)], ''),
    (r'真夜中|深夜0时', [('clock', 0)], ''), (r'お?昼(?=ご?飯|休み)', [('clock', 720)], ''),
    (r'倍增|ダブル|倍(?=に|の)', [('ratio', 2), ('n', 2)], ''), (r'绝对|完全|全部|必ず|间违いなく|全て', [('ratio', 1)], ''),
    (r'优胜|トップ', [('ord', 1), ('n', 1)], ''), (r'准优胜', [('ord', 2)], ''),
    (r'嘘八百', [], ''), (r'(?<!第)十八番(?!目)', [('ord', 18), ('n', 18)], ''),
    (r'もう(?:一|1)(?:回|度|つ|个|戦|战|本|发)|ワンモア', [('n', 1)], ''), (r'(?<!\d)二度と|2度と', [], ''),
    (r'(?<!\d)(?:一|1)人(?=で|だけ|ぼっち|きり|暮|旅|ずつ|占)|ひとり|独り|ソロ', [('n', 1)], 'person'),
    (r'ふたり|(?:二|2)人きり|コンビ|カップル', [('n', 2)], 'person'),
    (r'ひとつ', [('n', 1)], ''), (r'ふたつ|両方|两方|两手|两者|ペア|ツイン|双子', [('n', 2)], ''), (r'みっつ|トリプル|トリオ', [('n', 3)], ''),
    (r'よっつ', [('n', 4)], ''), (r'いつつ', [('n', 5)], ''), (r'むっつ', [('n', 6)], ''), (r'ななつ', [('n', 7)], ''),
    (r'やっつ(?!け)', [('n', 8)], ''), (r'ここのつ', [('n', 9)], ''), (r'はたち', [('n', 20)], 'age'),
    (r'(?<!\d)(?:1|一)?ダース', [('n', 12)], ''), (r'初めて|最初|初(?=の|回|日|戦|战)', [('ord', 1), ('n', 1)], ''),
    (r'(?<!\d)(?:一|1)番(?!目|线|街|台|乗|搾|手|星|勝|绞|の人)', [('ord', 1), ('n', 1)], ''),
    (r'シングル|ワン(?!ピ|ダ|チ)', [('n', 1)], ''),
    (r'(?<![0-9二三四五六七八九百])十分(?!间|後|后|前|ほど|くらい|ぐらい|で[^しすはも]|经|の1|の一)', [('dur', 600)], ''),
    (r'一绪|一緒|一応|一应|一体|一切|一般|一部|一旦|一瞬|一気|一方|一致|一生|一目|一杯|一段|一层|(?<![前后朝夜晚早])一时(?!间|半|\d)|一种|一味|万全|千早|百花|八重|'
     r'一人前|一人称|二人称|二次会|三味线|十字架|八つ当', [], ''),
)
WEEKDAYS = {**{mark: at for at, mark in enumerate('一二三四五六日', 1)}, '天': 7, **{str(at): at for at in range(1, 8)}}
JA_WEEKDAYS = {mark: at for at, mark in enumerate('月火水木金土日', 1)}


class Number:
    """One numeral with its scale, before the unit is known."""

    def __init__(self, start, end, values, *, han=False, raw='', approx=None, rhetorical=False, extra=()):
        self.start, self.end, self.values, self.han, self.raw = start, end, values, han, raw
        self.approx, self.rhetorical, self.extra = approx, rhetorical, extra

    @property
    def value(self):
        return self.values[0]


def _number(page: Page, at: int) -> Number | None:
    text = page.text
    if text[at].isdecimal():
        hit = DIGIT_RUN.match(text, at)
        raw, end = hit.group(), hit.end()
        if ',' in raw and not re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?', raw):
            raw = raw.split(',', 1)[0]                        # 2,3人 lists two numbers
            end = at + len(raw)
        value = decimal_value(raw, page.language)
        if value is None:
            return Number(at, end, ())
        extra, approx, unit = version(text, at, end, raw), None, 0
        while True:
            scale = SCALE.match(text, end)
            if scale is None:
                break
            unit = SCALE_WORDS.get(scale['unit']) or 10 ** ('十百千'.index(scale['unit'][0]) + 1) * SCALE_WORDS[scale['unit'][1]]
            value *= unit
            end = scale.end()
            approx = value if scale['more'] else approx
            more = DIGIT_RUN.match(text, end)
            rest = decimal_value(more.group(), page.language) if more else None
            if rest is None or unit < 100 or ',' in more.group():
                break
            following = SCALE.match(text, more.end())
            size = rest * (SCALE_WORDS.get(following['unit'], 10**20) if following else 1)
            if size >= unit:
                break
            if following:
                value, end = value + size, following.end()
                last = SCALE_WORDS[following['unit']]
                tail = DIGIT_RUN.match(text, end)
                if tail and last >= 100 and (low := decimal_value(tail.group(), page.language)) is not None and low < last:
                    value, end = value + low, tail.end()
            else:
                value, end = value + rest, more.end()
            break
        latin = LATIN_SCALE.match(text, end)
        if latin and not unit and (latin['unit'] not in 'wW' or page.language == 'zh'):
            extra = (('code', (raw + latin['unit']).casefold()),)
            value *= {'k': 1000, 'm': 10**6, 'b': 10**9, 't': 10**12, 'w': 10**4}[latin['unit'].casefold()]
            end = latin.end()
        if approx is None and AROUND.match(text, end):
            approx, end = value, end + 1
        return Number(at, end, (value,), raw=raw, approx=approx, extra=extra)
    hit = NUMERAL.match(text, at)
    if hit is None:
        return None
    run, end = hit.group(), hit.end()
    vague = re.fullmatch(r'(?:([一二两三四五六七八九十百千]*)([几何数]))([十百千万亿]*)', run)
    if vague:
        scale = F(1)
        for char in vague[3]:
            scale *= {'十': 10, '百': 100, '千': 1000, '万': 10**4, '亿': 10**8}[char]
        if not vague[1]:
            return Number(at, end, (), han=True, approx=('some', scale))
        base = han_values(vague[1])
        return Number(at, end, (base[0] * scale,), han=True, approx=base[0] * scale) if len(base) == 1 else Number(at, end, ())
    if re.search('[几何数]', run):
        return Number(at, end, ())
    if (whole := re.compile(r'个(亿|万)').match(text, end)) and len(plain := han_values(run)) == 1:
        return Number(at, whole.end(), (plain[0] * SCALE_WORDS[whole[1]],), han=True, raw='decimal')
    values = han_values(run, short=page.language == 'zh' and not _COUNT.match(text, end))
    if len(values) == 1 and re.match(r'点[零〇一二三四五六七八九]+(?![十百刻钟]|分(?!之(?![前后内])))', text[end:end + 12]) and not run.startswith('十点') and not (
            values[0] and re.match(r'点[零〇][一二三四五六七八九]分(?!钟|之(?![前后内]))', text[end:end + 12])):          # 八点零五分 is a time
        tail = re.match(r'点([零〇一二三四五六七八九]+)([万亿兆百千]*)', text[end:])
        value = values[0] + F('0.' + ''.join(str(DIGITS[char]) for char in tail[1]))
        for char in tail[2]:
            value *= SCALE_WORDS[char]
        return Number(at, end + tail.end(), (value,), han=True, raw='decimal')
    approx = None
    if values and AROUND.match(text, end) and run[-1] in '十百千万亿':
        approx, end = values[-1], end + 1
        scale = re.match(r'[万亿]', text[end:])
        if scale:
            values, end = tuple(value * SCALE_WORDS[scale.group()] for value in values), end + 1
            approx = values[-1]
    rhetorical = not any(char in DIGITS for char in run) and run != '十' and bool(values) and values[0] >= 100
    return Number(at, end, values, han=True, raw=run, approx=approx, rhetorical=rhetorical)


def _minute(text: str, at: int) -> tuple[int, int] | None:
    """``(minute, end)`` of 30分 / 十五分 at ``at``."""
    hit = re.compile(r'\s?(?:(\d{1,2})|([零〇一二三四五六七八九十]{1,4}))分(?!之(?![前后内])|の|钟|间)').match(text, at)
    if not hit:
        return None
    values = (F(int(hit[1])),) if hit[1] else han_values(hit[2])
    return (int(values[0]), hit.end()) if len(values) == 1 and values[0] < 60 else None


def _clock(page: Page, number: Number) -> bool:
    text, end, ja = page.text, number.end, page.language == 'ja'
    mark = re.compile(r'\s?时(?!间|代|点|期|刻|空|候|报|给|差|速)' if ja else r'\s?(?:点|时(?!间|代|候|期|常|而|不|刻|空|机|装|尚|速))').match(text, end)
    if not mark or not number.values or number.value.denominator != 1 or not 0 <= number.value <= 29 or number.approx:
        return False
    at, minute, sure = mark.end(), 0, False
    if text.startswith('半', at):
        at, minute, sure = at + 1, 30, True
    elif quarter := re.compile(r'([一三13])刻').match(text, at):
        at, minute, sure = quarter.end(), 45 if quarter[1] in '三3' else 15, True
    elif tail := _minute(text, at):
        minute, at, sure = *tail, True
    elif not ja and (tail := re.compile(r'(二十|三十|四十|五十|零|〇)([一二三四五六七八九]?)(?![十百千万个点])|(十)([一二三四五六七八九]?)(?![百千万个点])').match(text, at)) and tail.group():
        minute, at, sure = int(han_values(tail.group())[0]), tail.end(), True
    elif not ja and text.startswith(('钟', '整'), at):
        at, sure = at + 1, True
    elif ja and text.startswith(('ちょうど', 'ジャスト'), at):
        sure = True
    before = PERIOD_BEFORE.search(text, max(0, number.start - 24), number.start)
    period, start = (PERIODS[before['p']], before.start('p')) if before else ('', number.start)
    if len(number.values) == 2:                                     # 两三点
        page.groups += 1
        for value in number.values:
            page.add(start, at, clock_values(int(value), minute, period), face=(value,), group=page.groups)
        return True
    hour = int(number.value)
    readings = clock_values(hour, minute, period)
    if ja and minute and re.match('前(?![半後后])', text[at:]):              # 8時5分前: five to eight, or before 8:05
        readings |= clock_values(hour - 1 if hour > 1 else hour + 11, 60 - minute, period)
    face = (number.value, F(minute)) if minute else (number.value,)
    if not ja and not sure and not before:
        # 三点 may be a time or three points; 一点 is mostly "a little".
        readings |= {('n', number.value), ('point', number.value)}
        if following := re.compile(r'(\d)(?!\d)').match(text, at):       # 3点5
            readings, at = {('n', number.value + F(int(following[1]), 10)), *clock_values(hour, int(following[1]))}, following.end()
    weight = 0 if number.han and hour == 1 and not (sure or before and period not in ('早', '晚') and before['p'] not in '早晚') else 2
    page.add(start, at, readings, weight=weight, face=face,
             parts=(piece('n', hour), piece('n', minute)) if minute else ())
    return True


_SPAN_UNITS = (
    (re.compile(r'\s?(?:个半|个多|个)?(?:小时|钟头|钟(?!头))|\s?时间(?!线|差|轴|帯|带|点)'), HOUR),
    (re.compile(r'\s?(?:分钟|分间|min(?![A-Za-z]))'), 60), (re.compile(r'\s?(?:秒钟|秒间|秒|s(?![A-Za-z0-9]))'), 1), (re.compile(r'h(?![A-Za-z0-9])'), HOUR),
    (re.compile(r'\s?(?:周间|个?(?:星期|礼拜)(?![一二三四五六日天]))|\s?周(?![年目末刊一二三四五六日])'), 7 * DAY),
    (re.compile(r'\s?刻钟'), 900), (re.compile(r'\s?日间'), DAY), (re.compile(r'\s?(?:昼夜|天)(?!王|下|堂|空|才|使)'), DAY),
)
_MONTHS = re.compile(r'\s?(?:个半|个多)?(?:个|カ|か|ケ)月(?!目)')
_YEARS = re.compile(r'\s?(?:年间|年(?!目|生|级|代|度|组|轻|龄|纪|糕|货|夜|下|上|终|中行事))')


def _span_unit(page: Page, number: Number, at: int):
    """(kind, amount per unit, end, extra) of a length of time written after a number."""
    text = page.text
    for pattern, seconds in _SPAN_UNITS:
        if hit := pattern.match(text, at):
            return 'dur', seconds, hit.end(), F(1, 2) if '个半' in hit.group() else 0
    if hit := _MONTHS.match(text, at):
        return 'months', 1, hit.end(), F(1, 2) if '个半' in hit.group() else 0
    if (hit := re.compile(r'\s?个半(小时|钟头|月|星期)').match(text, at)):
        unit = {'小时': HOUR, '钟头': HOUR, '星期': 7 * DAY}.get(hit[1])
        return ('dur', unit, hit.end(), F(1, 2)) if unit else ('months', 1, hit.end(), F(1, 2))
    if hit := _YEARS.match(text, at):
        return 'months', 12, hit.end(), 0
    return None


def _duration(page: Page, number: Number) -> bool:
    text, ja = page.text, page.language == 'ja'
    if (decade := re.compile(r'\s?年代').match(text, number.end)) and len(number.values) == 1:
        page.add(number.start, decade.end(), {('decade', number.value % 100), ('n', number.value)}, weight=1, face=(number.value % 100, number.value))
        return True
    if (hit := re.compile(r'\s?连休').match(text, number.end)) and len(number.values) == 1:
        page.add(number.start, hit.end(), {span(number.value * DAY), ('n', number.value)}, face=(number.value,))
        return True
    unit = _span_unit(page, number, number.end)
    minutes_only = None
    if unit is None and (hit := re.compile(r'\s?分(?!之|の\s?[0-9一二三四五六七八九十]|野|割|け|か[るりれっん]|身|裂|解|别|析|布|数|手|享|开|红|成|公|区|组|店|镜|段|贝)').match(text, number.end)):
        unit, minutes_only = ('dur', 60, hit.end(), 0), not ja
    if unit is None:
        return False
    kind, size, at, extra = unit
    if size == 900 and len(number.values) == 1:                          # 一刻钟
        page.add(number.start, at, {(kind, number.value * size)}, face=(number.value * 15,))
        return True
    if kind == 'months' and size == 12 and re.search(r'(?:中学|高校|大学|小学校?|[中高小])\s?$', text[max(0, number.start - 24):number.start]):
        return False                                                     # 高校3年 is a grade
    if kind == 'months' and size == 12 and not number.approx:
        value = number.value
        between = '间' in text[number.end:at]
        if value.denominator == 1 and value >= 1000 and not between and number.raw and not number.rhetorical:
            page.add(number.start, at, {('year', value)}, face=(value,))
            return True
    readings = set()
    if len(number.values) == 2:
        page.groups += 1
        for value in number.values:
            page.add(number.start, at, {(kind, value * size)}, face=(value,), group=page.groups)
        return True
    total = (number.value + extra) * size
    parts = [piece(kind, total)]
    if text.startswith('半', at) and not text.startswith('半', at - 1) and not extra:
        total, at, extra = total + F(size, 2), at + 1, 1
    # 1時間30分, 两小时零五分, 1年6个月: one length of time.
    while kind == 'dur' and size > 1 or kind == 'months' and size == 12:
        link = re.compile(r'\s?(?:零|又|と|、)?\s?').match(text, at)
        start = link.end()
        if start >= len(text) or not page.free(start, start + 1):
            break
        following = _number(page, start) if (text[start].isdecimal() or text[start] in DIGITS or text[start] in '十百') else None
        if following is None or len(following.values) != 1:
            break
        nested = _span_unit(page, following, following.end)
        if nested is None and kind == 'dur' and (hit := re.compile(r'\s?分(?!之|の)').match(text, following.end)):
            nested = ('dur', 60, hit.end(), 0)
        if nested is None or nested[0] != kind or nested[1] >= size:
            break
        minutes_only = False
        size = nested[1]
        parts.append(piece(kind, (following.value + nested[3]) * size))
        total, at = total + parts[-1].readings.__iter__().__next__()[1], nested[2]
        if text.startswith('半', at):
            total, at = total + F(size, 2), at + 1
    readings = {(kind, total)}
    value = number.value
    if ja and size == 7 * DAY and len(parts) == 1 and '间' not in text[number.end:at]:
        readings.add(('n', value))                                     # 1周 is also one lap
    if minutes_only:
        readings |= {('n', value), ('point', value)}                 # 3分 in Chinese is also a score
    elif kind == 'months' and size == 12 and len(parts) == 1 and not number.han and len(number.raw) == 2 and '间' not in text[number.end:at]:
        readings.add(('year', value + (1900 if value >= 50 else 2000)))        # 98年
    if number.approx:
        readings.add((kind + '+', total))
    lone = number.han and value == 1 and total == size and not number.approx
    page.add(number.start, at, readings, weight=0 if lone or number.rhetorical else 2,
             face=(value,) if len(parts) == 1 else (), parts=tuple(parts) if len(parts) > 1 else ())
    return True


def _calendar(page: Page, number: Number) -> bool:
    """12月, 12月23日, 23号, 3日 (a date or three days)."""
    text, value, ja = page.text, number.value, page.language == 'ja'
    if len(number.values) != 1 or value.denominator != 1 or number.approx:
        return False
    if hit := re.compile(r'\s?月(?:份|(?=\s?(?:\d|[一二三十])))?').match(text, number.end):
        if not 1 <= value <= 12:
            return False
        at = hit.end()
        day = _number(page, at + (text[at:at + 1] == ' ')) if at < len(text) and (text[at:at + 2].strip()[:1] or ' ') in '0123456789一二三四五六七八九十' else None
        if day is not None and len(day.values) == 1 and (tail := re.compile(r'\s?[日号]').match(text, day.end)) and day.value <= 31:
            page.add(number.start, hit.end(), {('month', value)}, face=(value,))
            page.add(day.start, tail.end(), {('day', day.value)}, face=(day.value,))
            return True
        if number.han and day is not None and day.han:
            page.claim(number.start, day.end)                           # 三月七 is a name
            return True
        if number.han and re.match(r'[兔雨病天人]', text[at:]):
            page.claim(number.start, at)
            return True
        page.add(number.start, at, {('month', value)}, face=(value,))
        return True
    if hit := re.compile(r'\s?日(?!间|目|元|币|本|円|月|々|常|程|系|语|文|服|漫)' if ja else r'\s?[日号](?!元|币|本|月|程|常|语|文|服|漫|楼|线|机|位|馆)').match(text, number.end):
        if value > 31:
            readings = {span(value * DAY), ('n', value)}
        else:
            readings = {('day', value), ('n', value)} if '号' in hit.group() else {('day', value), span(value * DAY)}
        page.add(number.start, hit.end(), readings, weight=0 if number.han and value == 1 or number.rhetorical else 2, face=(value,))
        return True
    return False


def _share(page: Page, number: Number) -> bool:
    text, end, value, ja = page.text, number.end, number.value, page.language == 'ja'
    if hit := re.compile(r'\s?分(?:之|の)\s?').match(text, end):
        lower = _number(page, hit.end()) if hit.end() < len(text) and (text[hit.end()].isdecimal() or text[hit.end()] in DIGITS or text[hit.end()] in '十百千') else None
        if lower and len(lower.values) == 1 and value:
            page.add(number.start, lower.end, {('ratio', lower.value / value)},
                     face=(lower.value,) if value == 100 else (value, lower.value),
                     parts=() if value == 100 else (piece('n', value), piece('n', lower.value)))
            return True
    if hit := re.compile(r'\s?(?:%|パーセント|パー(?!テ|ツ|フ|ト|ク|ル)|percent|个百分点)\s?(?P<off>引き?|オフ|off)?', re.I).match(text, end):
        share = value / 100
        _shares(page, number, hit.end(), share, hit['off'], 'percent')
        return True
    if ja and (hit := re.compile(r'\s?割(?:\s?(?P<p>[0-9一二三四五六七八九])分)?\s?(?P<off>引き?|オフ|off)?', re.I).match(text, end)):
        tenth = hit['p']
        share = value / 10 + (F(int(tenth) if tenth.isdecimal() else DIGITS[tenth], 100) if tenth else 0)
        _shares(page, number, hit.end(), share, hit['off'], '')
        return True
    if not ja and (hit := re.compile(r'\s?成(?!了|[为功就绩立熟长本员交年千双品人都语])').match(text, end) or _share_with_le(text, number)) and value <= 10:
        _shares(page, number, hit.end(), value / 10, '', '')
        return True
    if not ja and (hit := re.compile(r'\s?折(?![磨腾叠断返现射损])').match(text, end)) and value < 100:
        pay = value / 100 if value > 10 else value / 10
        if number.han and len(number.values) == 2:                       # 八九折
            pay = (number.values[0] * 10 + number.values[1]) / 100
        page.add(number.start, hit.end(), {('pay', pay)}, face=(value,))
        return True
    if hit := re.compile(r'\s?(?:倍(?P<half>半)?|[xX×](?![A-Za-z0-9]))').match(text, end):
        # 快一倍 is twice as fast.
        more = not ja and re.search(r'[快多高大长贵增强升涨]了?(?:将近|接近|大约|约)?\s?$', text[max(0, number.start - 24):number.start])
        for at, item in enumerate(number.values):
            item += F(1, 2) if hit['half'] else 0
            page.add(number.start, hit.end(), {('ratio', item), *([('ratio', item + 1)] if more else [])}, face=(item,), claim=not at)
        return True
    return False


def _share_with_le(text: str, number: Number):
    """已经三成了, 低于三成了快跑; 老三成了冠军 is somebody becoming something."""
    hit = re.compile(r'\s?成(?=了)').match(text, number.end)
    ends = hit and re.compile(r'了(?:[\s,，、。.!！?？~…]|$|[吧呢啊吗呀哦耶嘛])').match(text, hit.end())
    said = hit and re.compile(r'(?:低于|不到|只剩|剩下?|还有|超过|已经|掉到|跌到|到|跌破|大概|大约|约|快)\s?$').search(text, max(0, number.start - 8), number.start)
    return hit if ends or said else None


def _shares(page, number, end, share, off, kind):
    readings = {('ratio', share)}
    if off:
        readings.add(('pay', 1 - share))
    page.add(number.start, end, readings, face=(number.value,))


def _money(page: Page, number: Number) -> bool:
    text, value = page.text, number.value
    before, after = MONEY_BEFORE.search(text, max(0, number.start - 24), number.start), MONEY_AFTER.match(text, number.end)
    if before and not page.free(*before.span()):                         # 1ドル150円: that ドル has its own number
        before = None
    if not before and not after:
        return False
    if len(number.values) == 2:
        page.groups += 1
        for item in number.values:
            page.add(number.start, after.end('c') if after else number.end, _currency(page, after['c'] if after else before['c'], item),
                     face=(item,), group=page.groups)
        return True
    start, end = number.start, number.end
    if before:
        start = before.start()
        value = -value if before['s'] else value
    readings = set()
    if after:
        end = after.end('c')
        if after['more'] and after['c'] in ('块', '元'):                 # 三块五
            digit = after['more']
            value += F(int(digit) if digit.isdecimal() else DIGITS[digit], 10)
            end = after.end()
        readings = _currency(page, after['c'], value)
    if before:
        left = _currency(page, before['c'], value)
        readings = left & readings or left | readings if after else left
        if after and not left & _currency(page, after['c'], value) and before['c'] != '¥':
            readings = {('money:conflict', value)}
    lone = page.language == 'ja' and _not_even_one(text, number)
    if after and after['c'] == '块' and not after['more'] and not before and value <= 10:
        readings, lone = readings | {('n', value)}, number.han and value == 1     # 一块 is also one piece
    if after and after['c'] == '刀' and not before:
        readings, lone = readings | {('money:?', value), ('n', value)}, number.han and value == 1        # 砍了三刀, 20刀
    page.add(start, end, readings, weight=0 if lone else 2, face=(value,))
    return True


def _currency(page, surface, value):
    if surface == '¥':
        return {('money:CNY' if page.language == 'zh' else 'money:JPY', value), ('money:?', value)}
    code = CODES[surface]
    return {('money:CNY', value), ('money:?', value)} if code == '?' else {('money:' + code, value)}


PERSON = re.compile(r'\s?(?:个人|口人|人|名(?![字词称前誉单场曲作])|位(?!置|于|数|面|元))')
JA_PERSON = re.compile(r'\s?(?:人(?!目|気|气|前|间|形|生|数|称|格|工)|名(?![前字称曲作]))')
TIMES = re.compile(r'\s?(?:回(?!合)|度(?!假)|次(?!元|郎|第)|遍|趟)')
AGE = re.compile(r'\s?(?:岁|才(?!能))')
ORDINAL = re.compile(r'\s?(?:[番回个人枚度本日年话匹章戦战曲件问周]|カ月|か月|つ|歳|ヶ所)?目(?!的|标|前|线|录|覚|指)')
CLASSES = ((AGE, 'age'), (re.compile(r'\s?(?:层|楼|阶(?!段|级))'), 'floor'))


OUTCOME = re.compile(r'\s?([胜负败])(?![者责伤担面重债数荷载率利局])')
JA_OUTCOME = re.compile(r'\s?([胜败])(?![负手利者率目越因北])')


def _star_before(text: str, number: Number) -> bool:
    """星5, ☆5 (a card's rarity); 星5つ counts stars."""
    return bool(re.compile(r'[星★☆]\s?$').search(text, max(0, number.start - 2), number.start) and not re.match(r'\s?[つ個个]', text[number.end:]))


def _not_even_one(text: str, number: Number) -> bool:
    """1円もない, 1ミリも動かない, 1文字ずつ: none at all or each, not an amount."""
    return number.value == 1 and bool(re.compile(r'\s?[^\s,、。\d]{1,4}?(?:も|たりとも|ずつ|ごと|に\s?1)').match(text, number.end))


def _count(page: Page, number: Number) -> bool:
    text, end, values, ja = page.text, number.end, number.values, page.language == 'ja'
    near = max(0, number.start - 24)
    place = re.compile(r'(?:第|No\.?|NO\.?|#|ナンバー|TOP|Top|top)\s?$').search(text, near, number.start)
    level = re.compile(r'(?:レベル|Lv\.?|LV\.?|lv\.?|等级)\s?$').search(text, near, number.start)
    start = place.start() if place else level.start() if level else number.start
    small = (number.han or ja and _not_even_one(text, number)) and len(values) == 1 and values[0] == 1
    after = ORDINAL.match(text, end) if ja else re.compile(r'\s?号(?=种|选手|机|楼|线|位)').match(text, end)
    rank = None
    if ja and not place and not after:
        rank = re.compile(r'\s?(?:位(?!置)|着(?!る|て|た)|等(?!し|々))').match(text, end)
    if place or after or rank:
        unit = after or rank
        until = unit.end() if unit else end
        tail = TIMES.match(text, end) if place or after else None
        if place and not unit and (tail or (tail := re.compile('[' + CLASSIFIERS + ']').match(text, end))):
            until = tail.end()
        cls = 'times' if TIMES.match(text, end) else ''
        for at, value in enumerate(values):
            page.add(start, until, {('ord', value)}, weight=0 if small and place and not cls else 2, face=(value,), cls=cls, claim=not at)
        return True
    if level:
        page.add(start, end, {('level', values[0]), ('n', values[0])}, face=(values[0],), cls='level')
        return True
    if hit := _MEASURE.match(text, end):
        kind, size = MEASURE[hit[1]]
        value = values[0] * size
        if not kind:                                                    # キロ is both
            page.add(start, hit.end(), {('m', value), ('kg', values[0])}, face=(values[0],), weight=0 if small else 2)
            return True
        if (tall := re.compile(r'[一二三四五六七八九1-9](?![十百千万个0-9])').match(text, hit.end())) and hit[1] == '米':
            value += F(DIGITS.get(tall.group()) or int(tall.group()), 10)                        # 一米八
            page.add(start, tall.end(), {(kind, value)}, face=(value,))
        else:
            page.add(start, hit.end(), {(kind, value)}, face=(values[0],), weight=1 if small else 2)
        return True
    if hit := re.compile(r'\s?(?:泊|晚(?![上饭餐会辈期])|夜(?![里间晚色景店宵空]))').match(text, end):
        for at, value in enumerate(values):
            page.add(start, hit.end(), {('n', value), span(value * DAY)}, weight=0 if small else 2, face=(value,), cls='night', claim=not at)
        return True
    cls, unit = '', None
    if hit := (JA_PERSON if ja else PERSON).match(text, end):
        cls, unit = 'person', hit
    elif hit := TIMES.match(text, end):
        cls, unit = 'times', hit
        if ja and not number.han and re.match(r'\s?度', text[end:]) and values[0] > 20 or not ja and re.match(r'\s?度', text[end:]):
            cls = ''                                                  # degrees
    else:
        for pattern, name in CLASSES:
            if hit := pattern.match(text, end):
                cls, unit = name, hit
                break
    if hit := (JA_OUTCOME if ja else OUTCOME).match(text, end):
        cls, unit = 'win' if hit[1] == '胜' else 'loss', hit
    elif (hit := re.compile(r'\s?星(?![期系座球人级期])').match(text, end)) or ja and _star_before(text, number):
        cls, unit = 'star', hit or re.compile('').match(text, end)
    if ja and (decade := re.compile(r'代(?!わ|表|理)').match(text, end)):
        cls, unit = 'age', decade
    elif ja and not number.han and re.match(r'\s?点(?!滅|数)', text[end:]):
        page.add(start, end + 1, {('point', values[0]), ('n', values[0])}, face=(values[0],), cls='')
        return True
    if number.han and unit is None:
        counted = _COUNT.match(text, end)
        other = _OTHER_WORD.match(text, end)
        if other:
            counted = None
        if counted is None:
            left, right = text[max(0, start - 24):start].rstrip(' "“「『(…'), text[end:].lstrip(' "”」』)')
            # Alone between marks, or in a list (三、二、一): the number itself was said.
            alone = ((not left or left[-1] in ',、。.!！?？;；:~と和跟,加减乘除+=×于は-') and (not right or right[0] in ',、。.!！?？;；~と和跟,…加减乘除+=×は')
                     or bool(LINK.match(text, end) or re.match('等于|たす|かける|ひく|足す', right)))
            if left.endswith(('负', 'マイナス')):
                alone = True
            long = len(number.raw) > 1 and any(char in '十百千万亿' for char in number.raw) or number.approx or number.raw == 'decimal'
            count = _spelled(number)
            if count and not alone and page.language == 'zh' and number.raw in '九八七六五四三二一二三四五六七八九':
                page.add(start, end, {('n', values[0])}, weight=1, face=values[:1], bare=True, parts=count)        # 三二一开始
                return True
            if ja and re.compile(r'[\u4e00-\u9fff]{1,2}(?:さん|くん|ちゃん|様|先生|氏)').match(text, end):
                long = False                                              # 五十嵐さん
            if not alone and not long:
                page.unread.update(values)
                return False
            weight = 0 if small or number.rhetorical and not alone else 2 if (alone or number.raw == 'decimal') and not count else 1
            page.add(start, end, {('n', value) for value in values[:1]}, weight=weight, face=values[:1], bare=True,
                     parts=_spelled(number))
            return True
        unit = counted
    until = unit.end() if unit else end
    if unit is None and (name := re.compile(r'[A-Za-z]+[A-Za-z0-9]*').match(text, end)):          # 60fps, 3D, 2ByteASR
        page.add(start, name.end(), {('n', values[0]), ('code', text[start:name.end()].casefold())}, weight=1, face=(values[0],), bare=True)
        return True
    half = 0
    if text.startswith(('半', ), until) and unit is not None and text[until - 1:until] in '个倍分块张天圈杯':
        half, until = F(1, 2), until + 1
    weight = 0 if small and not half or number.rhetorical else 2
    if len(values) == 2:
        page.groups += 1
    for at, value in enumerate(values):
        readings = {('n', value + half), *number.extra}
        if number.approx:
            readings.add(('n+', value))
        page.add(start, until, readings, weight=weight, face=(value,), cls=cls, bare=unit is None and not number.han,
                 group=page.groups if len(values) == 2 else 0, claim=not at, parts=_spelled(number) if len(values) == 1 else ())
    return True


def _spelled(number: Number) -> tuple:
    """三二一 may be the count "3, 2, 1"."""
    if number.han and len(number.raw) >= 2 and all(char in DIGITS for char in number.raw):
        return tuple(piece('n', DIGITS[char]) for char in number.raw)
    return ()


def _half(page: Page) -> None:
    text = page.text
    units = (('小时|钟头|时间', 'dur', HOUR), ('分钟', 'dur', 60), ('秒', 'dur', 1), ('月(?!的月)', 'dur', 15 * DAY), ('年', 'months', 12),
             ('世纪', 'months', 1200))
    for hit in re.finditer(r'半个?(?:(小时|钟头|时间)|(分钟)|(秒)|(月)|(年)|(世纪))', text):
        if page.free(*hit.span()) and not re.search(r'[一两二三四五六七八九十\d]个?$', text[max(0, hit.start() - 24):hit.start()]):
            at = next(index for index in range(1, 7) if hit[index])
            _, kind, size = units[at - 1]
            readings = {(kind, F(size, 2))}
            page.add(*hit.span(), readings, face=(F(1, 2),))


def _short_of(page: Page) -> None:
    """差十分五点 / 五点差十分 is 4:50."""
    number = r'(\d{1,2}|[一二两三四五六七八九十]+)'
    shapes = (rf'(?P<h>{number})时の(?P<m>{number})分前(?![半後后])' if page.language == 'ja' else
              rf'差(?P<m>{number}分钟?|[一三]刻)(?:到|就)?(?P<h>{number})点|(?P<h2>{number})点差(?P<m2>{number}分|[一三]刻)')
    for hit in re.finditer(shapes, page.text):
        found = hit.groupdict()
        short, hour = found['m'] or found['m2'], found['h'] or found['h2']
        run = re.match(number, short)[0]
        short = (F(int(run)) if run.isdecimal() else han_values(run)[0]) * (15 if short.endswith('刻') else 1)
        hour = F(int(hour)) if hour.isdecimal() else han_values(hour)[0]
        page.add(*hit.span(), clock_values(int(hour) - 1 if hour > 1 else 12, 60 - int(short) % 60), face=(hour, short), parts=(piece('n', hour), piece('n', short)))
    for hit in re.finditer(r'朝([一二三四五六七八九十])晚([一二三四五六七八九十]+)', page.text):
        for at, more in ((1, 0), (2, 720)):
            value = han_values(hit[at])[0]
            page.add(hit.start(at), hit.end(at), {('clock', value * 60 + more), ('n', value)}, face=(value,))


def _eras(page: Page) -> None:
    """平成12年, 令和元年: the year and the number that is said."""
    for hit in re.finditer(r'(明治|大正|昭和|平成|令和)\s*(元|\d{1,2}|[一二三四五六七八九十]{1,3})\s*年(?![代度间])', page.text):
        value = F(1) if hit[2] == '元' else F(int(hit[2])) if hit[2].isdecimal() else (han_values(hit[2]) or (None,))[0]
        if value is not None and page.free(*hit.span()):
            first = {'明治': 1867, '大正': 1911, '昭和': 1925, '平成': 1988, '令和': 2018}[hit[1]]
            page.add(*hit.span(), {('year', first + value), ('n', value)}, face=(value,))


def _idioms(page: Page) -> None:
    """一石二鸟, 四苦八苦, 三心二意: numerals crossed with words that count nothing."""
    number = '[一二两三四五六七八九十百千万]'
    for hit in re.finditer(rf'(?<!{number})(?<!\d){number}([\u4e00-\u9fff]){number}([\u4e00-\u9fff])', page.text):
        words = hit[1] + hit[2]
        if not re.search(number, words) and not re.search('[男女胜负败引分年月日时秒点元円块倍成折割]', words) and not all(_COUNT.match(word) for word in words):
            page.unread.update(F(DIGITS[char]) for char in hit.group() if char in DIGITS)
            page.claim(*hit.span())


def _matches(page: Page) -> None:
    """3本勝負, 2本先取 and 三局两胜 all describe a best of three."""
    number = r'(\d+|[一二两三四五六七八九十]+)'
    for hit in re.finditer(number + (r'局' + number + '胜' if page.language == 'zh' else r'(?:本|番|回)?(?:(胜负|勝負)|先取)'), page.text):
        first = F(int(hit[1])) if hit[1].isdecimal() else (han_values(hit[1]) or (F(0),))[0]
        games = first if hit[2] else first * 2 - 1
        parts = (piece('n', first), piece('n', F(int(hit[2])) if hit[2].isdecimal() else han_values(hit[2])[0])) if page.language == 'zh' else ()
        page.add(*hit.span(), {('best of', games), ('n', first)}, face=(first,), parts=parts)


def _partitive(page: Page) -> None:
    """10回中3回 / 十个里有三个 / 10人に1人 as one share with its two numbers."""
    text = page.text
    number = r'(\d+|[一二两三四五六七八九十百千]+)'
    shape = (re.compile(number + r'\s?[个次回人名本枚场局张]?(?:中|里面?|当中|之中|のうち)(?:,|、)?(?:就|只|才|大约|大概)?有?' + number + r'(?=[个次回人名本枚场局张割]|$|[。!！,、])')
             if page.language == 'zh' else re.compile(number + r'[个次回人名本枚戦战]?(?:中の?|のうちの?|に)' + number + r'(?=[个次回人名本枚割]|つ|$|[。!！,、])'))
    for hit in shape.finditer(text):
        whole, part = (F(int(run)) if run.isdecimal() else (han_values(run) or (F(0),))[0] for run in (hit[1], hit[2]))
        if not page.free(*hit.span()) or not whole or part >= whole or text.startswith('九', hit.end()):
            continue
        end = hit.end() + bool(re.match(r'[个次回人名本枚场局张つ]', text[hit.end():]))
        page.add(hit.start(), end, {('ratio', part / whole)}, face=(whole, part), parts=(piece('n', whole), piece('n', part)))


def _weekdays(page: Page) -> None:
    if page.language == 'zh':
        for hit in re.finditer(r'(?:星期|礼拜|周)([一二三四五六日天])(?![年期岁个天次]|周(?![一二三四五六日]))', page.text):
            if page.free(*hit.span()):
                page.add(*hit.span(), {('weekday', F(WEEKDAYS[hit[1]]))}, weight=1)
    else:
        for hit in re.finditer(r'土日', page.text):
            for value in (6, 7):
                page.add(*hit.span(), {('weekday', F(value))}, weight=0)
        for hit in re.finditer(r'([月火水木金土日])曜', page.text):
            page.add(*hit.span(), {('weekday', F(JA_WEEKDAYS[hit[1]]))}, weight=1)


def read_page(page: Page) -> None:
    text = page.text
    shared_formats(page)
    _partitive(page)
    _matches(page)
    _short_of(page)
    _eras(page)
    page.words(ZH_WORDS if page.language == 'zh' else JA_WORDS)
    _weekdays(page)
    _idioms(page)
    _half(page)
    at, pending, link_end = 0, None, -1
    while at < len(text):
        char = text[at]
        if page.taken[at] or not (char.isdecimal() and char.isascii() or char in DIGITS or char in '十百千万亿兆几何数'):
            at += 1
            continue
        if char.isdecimal() and at and re.match(r'[A-Za-z.]', text[at - 1]) and not re.search(
                r'(?:No\.?|NO\.?|Lv\.?|LV\.?|lv\.?|TOP|Top|top|\bx|\bX|RMB|USD|JPY|CNY|EUR|GBP|KRW|HKD|TWD|vol\.?|Vol\.?|ep\.?|EP\.?|Day|DAY|day|Part|part|[\u3040-\u9fff]\.)$', text[:at]):
            at = DIGIT_RUN.match(text, at).end()
            continue
        if char == '两' and page.language == 'ja' or text.startswith('零下', at):
            at += 1
            continue
        number = _number(page, at)
        if number is None:
            at += 1
            continue
        if not page.free(number.start, number.end):
            # The numeral runs into a set word: read only what is free.
            at += 1
            continue
        known = len(page.found)
        _classify(page, number)
        added = page.found[known:]
        _sign(page, number, known)
        added = page.found[known:]
        end = max([number.end, *(amount.end for amount in added)])
        if pending is not None and added and link_end == number.start:
            _join(page, pending, added[0], known)
        pending, link_end = None, -1
        if len(added) == 1:
            link = LINK.match(text, end) or re.compile(r'\s?[,、]\s?(?=[0-9二三四五六七八九])').match(text, end)
            if link:
                pending, link_end = (added[0], link.group().strip()), link.end()
        at = max(end, at + 1)


def _classify(page: Page, number: Number) -> None:
    if number.approx and not number.values:                               # 数十人, 几百万円
        scale = number.approx[1]
        money = MONEY_AFTER.match(page.text, number.end)
        unit = money or _COUNT.match(page.text, number.end) or None
        page.add(number.start, unit.end() if unit else number.end, {('some', scale)}, weight=1, face=())
        return
    if not number.values:
        return
    placed = re.search(r'第\s?$', page.text[max(0, number.start - 24):number.start]) and not re.match(r'\s?分(?:之|の)', page.text[number.end:])
    for reader in (_count,) if placed else (_share, _money, _clock, _calendar, _duration, _count):
        if reader(page, number):
            return


def _sign(page: Page, number: Number, known: int) -> None:
    hit = re.compile(r'(?:(?:(?<![0-9一二两三四五六七八九十])负|マイナス|零下)\s?|(?<![A-Za-z0-9)\]%])-)$').search(page.text, max(0, number.start - 24), number.start)
    if not hit or len(page.found) != known + 1:
        return
    old = page.found[-1]
    if old.group or not old.readings or any(kind in ('code', 'clock', 'day', 'month') for kind in old.kinds):
        return
    page.found.pop()
    page.add(hit.start(), old.end, {(kind, -value) for kind, value in old.readings}, weight=max(1, old.weight),
             face=tuple(-value for value in old.face), cls=old.cls, bare=old.bare)


def _join(page: Page, pending, second: Amount, known: int) -> None:
    """1~3人: the unit after the last number belongs to the first one too, and both ends stay together."""
    from dataclasses import replace
    first, link = pending
    if first not in page.found or not first.face or not second.face or 'code' in second.kinds:
        return
    listed = link in (',', '、')
    low, high = first.face[0], second.face[0]
    if listed and not (first.bare and (high == low + 1 or low < 10 and high == (low + 1) * 10)):
        return
    if first.kinds != second.kinds and not first.bare:
        return
    page.groups += 1
    at = page.found.index(first)
    if first.bare and not second.bare:
        if listed and high == (low + 1) * 10:
            low *= 10                                                    # 2、30分 is 20 to 30 minutes
        readings = {(kind, low * (value / high if high else 1)) for kind, value in second.numbers}
        first = replace(first, readings=frozenset(readings), face=(low,), cls=second.cls, bare=False)
    page.found[at] = replace(first, group=page.groups, weight=2)
    page.found[known] = replace(second, group=page.groups, weight=2)
