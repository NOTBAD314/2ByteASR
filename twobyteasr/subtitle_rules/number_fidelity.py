"""Conservative number spelling with ordered events and source provenance."""
import re
from dataclasses import dataclass, asdict, replace
from difflib import SequenceMatcher

from . import number_names
from .quantity_display import SCALED, STAT_LETTERS, display_quantity, unscale

RULE_VERSION = 'numeric-events-conservative-v8'
OLDER_RULE_VERSIONS = ('numeric-events-conservative-v7', 'numeric-events-conservative-v6', 'numeric-events-conservative-v5',
                       'numeric-events-conservative-v4', 'numeric-events-conservative-v3')
NUMBER_POLICY_PROMPT = (
    '数字策略：保留原话数字事件的顺序和每次重复，不求和、不拼接、不去重。'
    '明确数量用阿拉伯数字，达到一万用数字加万、亿；'
    '例如一百五十五→155、一万五千→1.5万、十亿→10亿，编号、专名和版本号保留。'
    '小数、百分比、负数和明确比例可转换，例如零点五秒→0.5秒、百分之二→2%、负三十→-30、二比三→2比3、三到四人→3～4人。'
    '保留十有八九、一心一意等固定词语和十几个、二三十个、一百来个等约数，'
    '已确认规范词内部的数字写法受词库保护。校对时保留primary_text的数字写法，交给本地格式化；'
    '不得把一个改为1个，不得将原本的阿拉伯数字盲目反向改成汉字，编号/版本号不推测原写法。'
)
DIGITS = dict(zip('零〇一二两三四五六七八九', (0,0,1,2,2,3,4,5,6,7,8,9)))
UNITS = {'十':10,'百':100,'千':1000,'万':10000,'亿':100000000}
CN = '零〇一二两三四五六七八九十百千万亿'
# Source text can still be 繁體 here. Every rule reads this view, one character for one, so
# offsets stay those of the text itself. Japanese (kana) is left alone.
_TRADITIONAL = str.maketrans('萬億兩點負個張顆層號級輪種條塊歲時樣會亂說龍國統還剩傷體傷東風護無貳條擊禦複復減強長隻題課頁間攝總過領輸贏題節發觸試顏費關幾來餘數週禮臘閏鐘給買賣達滿約夠場盤連鍵斷臺話剛錢銀黃裡慢遠輕變應該歲離東',
                             '万亿两点负个张颗层号级轮种条块岁时样会乱说龙国统还剩伤体伤东风护无贰条击御复复减强长只题课页间摄总过领输赢题节发触试颜费关几来余数周礼腊闰钟给买卖达满约够场盘连键断台话刚钱银黄里慢远轻变应该岁离东')
_TRADITIONAL.update(str.maketrans('師學長門頭階宮葉節魚龍蛇線繩鏈褲圍領帶訊論評規則議見務廣視頻記錄鏡牆豬貓書畫說誌戶島廟樓車廂電課題氣飯鍋湯媽爺緊對歡贏殺罵請軌黃銀殘條餐飲廠醫網業構館機飛長徵爐論聯關係極寶燈鋰會標準隱顯處單傳礦雕鯨驢獅騾錦鯉魔築圖範齊擊戰終決內裡後選測換開連復結錶',
                                 '师学长门头阶宫叶节鱼龙蛇线绳链裤围领带讯论评规则议见务广视频记录镜墙猪猫书画说志户岛庙楼车厢电课题气饭锅汤妈爷紧对欢赢杀骂请轨黄银残条餐饮厂医网业构馆机飞长征炉论联关系极宝灯锂会标准隐显处单传矿雕鲸驴狮骡锦鲤魔筑图范齐击战终决内里后选测换开连复结表'))
_TRADITIONAL.update(str.maketrans('現經細練組續綠綴編縫羅藍獲蟲覺計講詞讀調謝敗貨賽轉載輩邊運進釣鑽鐵鋪閃隊險難韌順飽馬驗鮮鱷齡腳聲壞墳彈慶擇撿撈據擔斬術槓檢橋溝漲煙爛環盜確碼穩筆紅腸藝礙積劍動協參雙團夾專將屬屆幣態歷厲刪勝從偵價僅儀產親兒冊軍寫嗎嚴絲為麼雜疊縣誰們嚇',
                                 '现经细练组续绿缀编缝罗蓝获虫觉计讲词读调谢败货赛转载辈边运进钓钻铁铺闪队险难韧顺饱马验鲜鳄龄脚声坏坟弹庆择捡捞据担斩术杠检桥沟涨烟烂环盗确码稳笔红肠艺碍积剑动协参双团夹专将属届币态历厉删胜从侦价仅仪产亲儿册军写吗严丝为么杂叠县谁们吓'))
_TRADITIONAL_MARKS = frozenset(chr(code) for code in _TRADITIONAL)
_KANA = re.compile('[\u3041-\u3096\u30a1-\u30fa]')


def _chinese():
    from .language_rules import active_task_language
    return active_task_language() in ('zh', '', 'auto')


def _view(text):
    if _TRADITIONAL_MARKS.isdisjoint(text) or _KANA.search(text) or not _chinese():
        return text
    return text.translate(_TRADITIONAL)


TOKEN = re.compile(rf'(?:百分之)?(?:\d+(?:\.\d+)*(?:[万亿億]|\s+(?:thousand|million|billion|trillion)\b)?|[{CN}]+(?:点[零〇一二两三四五六七八九]+)*)(?:[%％])?')
# 十亿之镜, 万里之外 name something; 一亿之多 counts.
LEXICAL_NUMERALS = re.compile(rf'[{CN}]*[百千万亿]之(?![多前后内外间上下久{CN}])|二游|二次(?!方)|[三四]次元|一边|一般|一定|一下|一直')
FIXED = re.compile(rf'一会儿?|一点(?:也|都|不)|死路一条|一丝不苟|一心一意|三心二意|七上八下|乱七八糟|说一不二|(?<![{CN}])万一|万物|统一|一起|一切|一试|一样|两位数|三国|七日杀|最终幻想十四|十有八九|十全十美|十拿九稳|十恶不赦|十年树木|十面埋伏|三十六计|三十年河东|三十年河西|七十二变|十二生肖|十二星座|二十四节气|十八般武艺|百发百中|百战百胜|千方百计|千奇百怪|千军万马|千言万语'
    # 2026-12-24: sayings and names whose second half looks like the unit of the first (三连, 五台, 一分).
    r'|一键三连|一刀两断|[一二三]刀流|四分五裂|五台山|七星(?!级)|五星红旗|三星(?=堆|手机|电[子视]|平板|屏|公司|显示|折叠)|三番[五两]次|三年五载|一年(?:四季|一度|到头|半载)|一日(?:三餐|千里|不见)|一分(?:为二|耕耘|收获|钱一分货|价钱一分货)|入木三分|三分天注定|七分靠打拼|三分钟热度|[七八九]分[裤饱]|三位一体|一成不变|八成(?=是|会|得|要|就|没|不|又)|一发(?:不可|入魂)|三轮(?:车|摩托)|三级[跳片]|一级棒|一米阳光|二话不说|零[件食售碎散钱]|十年(?:磨一剑|如一日|寒窗)'
    # The same for ten and more, which counts something in most places.
    r'|双十[一二]|十一(?:假期|长假|黄金周|国庆)|(?:大?年)三十|三十而立|四十不惑|五十知天命|五十步笑百步|(?<!一共)二百五(?!十)'
    r'|一模一样|一五一十|十万火急|十万八千里|十万个为什么|十二分(?!钟)|十八线|十八层地狱|十八罗汉|十八相送|十三香|十三点(?!五)'
    r'|四十大盗|三百六十行|七十二行|一千零一夜|一百零八将|八十一难|八百里加急|一万个为什么|百分之百|三天(?:两头|打鱼)|两天晒网')
THIRTEEN_POINT = re.compile(r'十三点[零一二三四五六七八九]')
# A date is one reading, with or without 号: 十二月三号, 十二月二十五, 正月十五, 初一到十五. So is a weekday,
# whose numeral must not run into the hour after it: 周五十点 is ten o'clock on Friday, 一周五次 five times a week.
DATE = re.compile(rf'(?:[{CN}]+年)?[{CN}正腊冬]+月[{CN}]+[日号]?(?:[到至][{CN}]+[日号])?|[{CN}]+年[{CN}]+月|大年[{CN}]+'
                  r'|(?<![最当起年月])初[一二三四五六七八九十](?:[到至][一二三四五六七八九十]+)?'
                  rf'|(?<![{CN}0-9])(?:周|星期|礼拜)[一二三四五六](?![次天个遍回场])')
FRACTION = re.compile(rf'(?:(?!百分之)[{CN}])+分之[{CN}]+')
# 十一点 is a time of day; 十一点伤害 is an amount.
HOUR = re.compile(rf'(?<![{CN}0-9])(?:[零一二两三四五六七八九十]|十[一二三四五六七八九]|二十[一二三四]?)点(?![{CN}0-9])'
                  r'(?!的?(?:伤|血|攻|防|护|甲|能|经验|魔|法|生命|体|耐|怒|费|命|灵|积分|属性|力|敏|智|暴|速|数|钱|金|战|士气|好感|热度))')
STATS = '伤血攻防护甲能魔法命怒灵暴伤'
GROUPED_AMOUNT = re.compile(r'(?<![\d.点百千万亿])(?<!百分之)(?<!\d[,，])\d{1,3}(?:[,，]\d{3}){1,3}(?:\.\d+)?(?!\d|[,，]\d{3}(?!\d))')
COUNTERS = '个张卡局颗刀抽层次只套发星年月日号分秒块元岁级把轮种位件台条枚份瓶杯米段小时倍'
# 三点二十, 八点二十五: the digits of a decimal are read one by one, so 十 after
# the first one is a time of day said without 分 (it became 3.2十).
# A minute without 分 must end there. Matching the first 二十一 of a
# longer run would join two separate spans across 点 and force a cut inside one.
CLOCK = re.compile(rf'[{CN}0-9]+点(?:半|[一两三]刻|差[{CN}0-9]+分|[{CN}0-9]+分(?:[{CN}0-9]+秒)?|[一二三四五六七八九]十[一二三四五六七八九]?(?![{CN}0-9])'
                   rf'|十[一二三四五六七八九]?(?![{CN}{COUNTERS}]))|差[{CN}]+分[{CN}]+点'
                   # 八到十点: both ends are hours.
                   rf'|(?<![{CN}0-9])[{CN}]{{1,3}}[到至](?:[一二三四五六七八九]|二?十[一二三四五六七八九]?)点(?![{CN}0-9]|的?[{STATS}])')
# 一点 is "a bit" here and its 点 no decimal point: 吃一点零食, 快一点三二一.
A_BIT = re.compile(r'一点(?:零(?=[食钱花头散碎件星售嘴])|三二一)|(?<=[快早晚慢远近轻重])一点[一二三四五六七八九]+(?![倍秒米万亿])')
PIECES = '个张次只条件枚份瓶杯位台发把人套局种颗'
# 三到四人, 十到二十个 is one range; 从一到十级 names both ends and keeps 到.
RANGE_LINK = re.compile(r'[到至]')
RANGE_UNIT = re.compile(rf'(?:[{COUNTERS}人天名集页周斤克度血费关]|厘米|公里|分钟|公斤|百|千|万)')
APPROXIMATE = re.compile(rf'[{CN}]+(?:好?几|多|来|余)|(?<![人次总个分点页级倒计基系参指倍件票回读位层岁字号])数[十百千万亿]+|(?:两三|二三|三四|四五|五六|六七|七八|八九)[十百千万亿]?')
RATIO = re.compile(rf'(?:\d+(?:\.\d+)?|[{CN}]+(?:点[零〇一二两三四五六七八九]+)?)\s*(?:比|[:：])\s*(?:\d+(?:\.\d+)?|[{CN}]+(?:点[零〇一二两三四五六七八九]+)?)')
IDENTIFIER_PREFIX = re.compile(r'(?:编号|号码|版本|序号|型号|ID|id)\s*$')
NUMBER_PREFIX = re.compile(r'(?:第|只有|一共|还剩|仅有|编号|号码|版本|序号|概率|伤害|威力|生命值|能量|攻击|防御|回复|恢复|加|减|乘|除|等于|等级|暴击|[暴爆]伤|血量|护甲|精通|[攻速]速|[率价]|[人总分次点个级]数|数量)\s*$')
# No name follows these; one may follow the others (只有七海, 加三笠, 攻击五条).
FIRM_PREFIX = re.compile(r'(?:第|等级|概率|伤害|威力|生命值|血量|精通|[率价]|[人总分次点个级]数|数量)\s*$')
NUMBER_SUFFIX = re.compile(rf'(?:[{COUNTERS}]|伤害|威力|生命值|血量|能量|攻击|防御|金币|连|届|成|%|％)')
# Below, for numerals of ten and more only (十五, 三百, 两千三).
AMOUNT_SUFFIX = re.compile(rf'[{COUNTERS}人天名集周页斤克度费关场盘点血滴届折码帧]|厘米|公里|公斤|千克|毫升|平米|平方|两[银黄白]|以[上下内外]|上下|的?[{STATS}]')
AMOUNT_PREFIX = re.compile(r'[负我你他她了有要才就给花差达满约近剩扣掉回吃卖买抽打还得共多少按超用占涨跌降升都拿到至砍值够]\s*$')
HITS = re.compile(r'[下回趟声](?!合)')
AFTERTHOUGHT = re.compile(r'[的吧吗呢啊呀嘛哦呗了啦咯]*(?:$|[\s，,、。.！!？?；;])')
# A digit said right after 百/千/万/亿 counts in the next unit down: 三千五 is 3500, 一万二 is
# 12000, 3万5 is 35000. Before a measure word it starts an amount of its own instead (三百一个 is
# 300 for each one, 三百两次 300 for two), except before money and game values (三千五块).
SHORT_FORM = re.compile(r'[百千万亿][一二两三四五六七八九1-9]$')
SHORT_FORM_VALUE_SUFFIX = re.compile(r'[块元级]|金币|伤害|威力|生命值|血量|能量|攻击|防御')
KANA = re.compile('[ぁ-ヿ]')  # Japanese 三千五 is 3005
MEASURE = re.compile(rf'[{COUNTERS}天晚集题课章节页场盘盒箱袋包遍回趟名人家头匹辆连届成]')
# 2026-10-16 (found with a Japanese user's log; Chinese since 0.7.1): a lone
# 十 before 分 was always ten points, so 十分感谢 became 10分感谢. Usually it is
# the adverb (十分重要, 感到十分高兴, 打得十分精彩). It is a number only after a
# scoring word, before 钟/制/以上/以下/左右, or alone between clause edges.
SHIFEN = re.compile(rf'(?<![{CN}0-9])十分')
SHIFEN_SCORE_PREFIX = re.compile(
    r'(?:打了?|得了|考了?|拿了?|扣了?|加了?|减了?|差了?|满分?|领先|落后|赢了?|输了?'
    r'|超过|一共|只有|还剩|还差|总共)\s*$')
SHIFEN_NUMBER_SUFFIX = re.compile(r'钟|制|以上|以下|左右')
CLAUSE_EDGE = '，,、。.！!？?；;'


# After a scoring word 十分 is still the adverb when an adjective follows: 得了十分严重的病, 只有十分努力.
SHIFEN_ADVERB_AFTER = re.compile(r'(?![我你他她它这那还就都但很太真所才也又而然因以拿再结进赢输伤左右])[\u4e00-\u9fff]')


def _adverb_shifen_spans(text):
    spans = []
    for match in SHIFEN.finditer(text):
        start, end = match.span()
        before, after = text[start-1:start], text[end:end+1]
        number = (bool(SHIFEN_SCORE_PREFIX.search(text[:start]))
                  and not (_chinese() and not AFTERTHOUGHT.match(text, end) and SHIFEN_ADVERB_AFTER.match(text, end))
                  or bool(SHIFEN_NUMBER_SUFFIX.match(text, end))
                  or ((not before or before in CLAUSE_EDGE) and (not after or after in CLAUSE_EDGE)))
        if not number:
            spans.append((start, end))
    return spans


def _protected_spans(text, terms=()):
    # Adverb 十分 is protected like a fixed phrase, so formatting, the AI-edit
    # restore, safe cuts and the final check all read it the same way.
    spans = [m.span() for pattern in (FIXED, LEXICAL_NUMERALS, CLOCK, DATE, HOUR, FRACTION, A_BIT) for m in pattern.finditer(text)]
    if _chinese():
        spans = [span for span in spans if not THIRTEEN_POINT.match(text, span[0])]         # 十三点八秒 is 13.8
        spans.extend(m.span() for m in number_names.NAMED_EXPRESSIONS.finditer(text))
        spans.extend(m.span() for m in number_names.WORDS.finditer(text))
    spans.extend(_adverb_shifen_spans(text))
    for match in APPROXIMATE.finditer(text):
        # Digits following 点 or an explicit code are not approximate speech.
        numeric = next((m for m in TOKEN.finditer(text)
                        if m.start() <= match.start() and match.end() <= m.end()), None)
        if numeric and ('点' in numeric.group() or IDENTIFIER_PREFIX.search(text[:numeric.start()])):
            continue
        spans.append(match.span())
    spans.extend(m.span() for term in terms if term
                 for m in re.finditer(re.escape(_view(str(term))), text))
    return spans


def _overlaps(start, end, spans):
    return any(a < end and start < b for a, b in spans)


def integer_value(token):
    if token.isdigit(): return token
    if not token or any(c not in DIGITS and c not in UNITS and c not in '0123456789' for c in token): return None
    if token[0] in '百千万亿':return None
    if not any(c in UNITS for c in token): return ''.join(str(DIGITS.get(c, c)) for c in token)
    total=section=number=0; previous_unit=10000; had_digit=False; large_units=set(); last_unit=0
    pieces=re.findall(r'[0-9]+|.',token)
    for piece in pieces:
        if piece not in UNITS:
            if had_digit and number != 0: return None  # ambiguous adjacent events
            number=DIGITS[piece] if piece in DIGITS else int(piece); had_digit=True
            if last_unit and number>=min(last_unit,10000): return None  # 三万50000 is two amounts
        else:
            unit=last_unit=UNITS[piece]
            if unit<10000:
                if unit>=previous_unit: return None  # 二十二十 is not forty
                section+=(number if had_digit else 1)*unit
                previous_unit=unit; number=0; had_digit=False
            else:
                if unit in large_units:return None
                large_units.add(unit)
                section+=number
                if unit==100000000: total=(total+section)*unit
                else: total+=section*unit
                section=number=0; had_digit=False; previous_unit=10000
    # 三千零五 names the gap with 零 and stays 3005.
    if SHORT_FORM.search(token): number*=last_unit//10
    return str(total+section+number)


def _number_runs(text):
    """``(start, end)`` of every TOKEN; the pieces of one amount written half in digits are one run.

    3万5, 1亿2000万 and 三万5千 were read piece by piece: 300005, 10000000020000000.
    """
    tokens = [m.span() for m in TOKEN.finditer(text)]
    index = 0
    while index < len(tokens):
        start, end = tokens[index]
        while text[end-1] in '百千万亿' or end - start > tokens[index][1] - tokens[index][0]:
            if index + 1 == len(tokens) or tokens[index+1][0] != end:
                break
            following = text[end:tokens[index+1][1]]
            if len(following) == 1 and following in DIGITS and (following == '两' or MEASURE.match(text, end+1)):
                break  # 3万一个, 3万两个: the next amount
            index += 1
            end = tokens[index][1]
        yield start, end
        index += 1


@dataclass(frozen=True)
class NumericEvent:
    start: int
    end: int
    source: str
    value: str
    kind: str = 'integer'


# 一米七五, 八十八块八, 三十八度五: the digits behind the unit belong to the amount.
COMPOUND = re.compile(rf'(?P<head>\d+|[{CN}]+)[块米度](?P<tail>[零一二三四五六七八九][一二三四五六七八九]?)(?:(?![{CN}\d.]|点[{CN}\d]|[{COUNTERS}天人名月周斤厘公手本家楼])|(?P<one>(?<=一)(?=[斤个件只张瓶盒份次位])))')
COMPOUND_AFTER = re.compile(r'[的了就吧呢啊呗吗呀还也都多左右身体以到毛,，、。.！!？?；;\s]|$')


def _compounds(text):
    """``{tail start: (head start, open)}``; an open one (一米七身材) is not certain enough to split."""
    return {m.start('tail'): (m.start('head'), m['one'] is not None or len(m['tail']) == 1 and not COMPOUND_AFTER.match(text, m.end()))
            for m in COMPOUND.finditer(text)}


_HAS_NUMBER = re.compile(rf'[{CN}\d]')


def _in_grouped_amount(text, start, end):
    """Whether this run is a piece of one amount with separators and a unit: 1,234万, 2,000万5千, 1亿2,000万.

    Read by itself the piece has another value: 2,000万 was written 2,0 and 1,234万 1,2340000.
    """
    raw = text[start:end].removeprefix('百分之')
    return bool(re.search('[百千万亿]', raw)) and bool(
        re.match(r'\d{3}(?!\d)', raw) and re.search(r'\d[,，]$', text[:start])
        or re.search(r'\d$', raw) and re.match(r'[,，]\d{3}(?:\.\d+)?[百千万亿]', text[end:]))


def numeric_events(text, *, protected_terms=(), names=()):
    """The amounts of ``text`` in order. ``names``: stems the film uses as a name (``film_names``), optional."""
    written=str(text); text=_view(written); chinese=_chinese()
    if not _HAS_NUMBER.search(text):
        return []
    protected = _protected_spans(text, protected_terms)
    tails = _compounds(text) if chinese else {}
    ratios = [m.span() for m in RATIO.finditer(text)]
    result=[]
    for start,end in _number_runs(text):
        raw=text[start:end]
        if len(raw)>2 and raw[-1]=='两' and raw[-2] in UNITS and text[end:].startswith(('银','黄','白')):
            raw=raw[:-1]; end-=1
        if _overlaps(start, end, protected): continue
        before=text[start-1:start]; after=text[end:end+1]
        if before=='几' or after in ('几', '多', '来', '余'): continue
        if _in_grouped_amount(text, start, end): continue  # it stays as recognized
        percent=raw.startswith('百分之') or raw.endswith(('%','％'))
        body=raw.removeprefix('百分之').rstrip('%％')
        pieces=body.split('点')
        if SHORT_FORM.search(pieces[0]) and (
                len(pieces)>1 or body[-1]=='两' or re.search(r'第\s*$', text[:start]) or IDENTIFIER_PREFIX.search(text[:start])
                or MEASURE.match(text, end) and not SHORT_FORM_VALUE_SUFFIX.match(text, end)
                or KANA.search(text)):
            continue  # not surely the short form: the spoken characters stay
        # Clock readings retain 点, e.g. 五点三十分. They are not decimals.
        if len(pieces)>1 and after in ('分','时','点'):
            continue
        if len(pieces)>1:
            first=integer_value(pieces[0]); tail=[''.join(str(DIGITS[c]) for c in x) for x in pieces[1:]]
            value='.'.join([first,*tail]) if first is not None else None
        elif scaled := SCALED.fullmatch(body):
            value = unscale(scaled)
        else: value=body if re.fullmatch(r'\d+(?:\.\d+)*',body) else integer_value(body)
        if value is None: continue
        ratio = _overlaps(start, end, ratios)
        decimal = len(pieces) > 1 or '.' in body
        identifier = bool(IDENTIFIER_PREFIX.search(text[:start]))
        # Adjacent Chinese digits without units are ambiguous speech unless
        # explicitly a code. 二三十/两三个 are protected approximate quantities.
        if (len(body) > 1 and all(c in DIGITS for c in body)
                and not identifier and not ratio and not percent and not (start in tails and not tails[start][1])): continue
        boundary_before = not before or before.isspace() or before in '，,、'
        boundary_after = not after or after.isspace() or after in '，,、!?？!'
        # 2026-12-23 (user, MOSS PRO: 一百五十五的攻 stayed Chinese). 十 alone still needs context.
        amount = chinese and len(body) > 1 and _amount(text, start, end, body)
        # 一百一个 can be 一百 a piece and 三百一晚 a night's price, so they stay as they are.
        if _short_tail(body) and after and (after in PIECES or body[-1] == '一' and not boundary_after
                                            and not re.match(rf'[的了吧吗呢啊呀嘛左多块元以出点{STATS}]', text[end:])):
            continue
        clear = (bool(re.search(r'\d', body)) or percent or decimal or ratio or amount
                 or (len(value) >= 5 and body.endswith(('万', '亿')))
                 # 第一 counts both in 第一历史第四 and at the end of a line.
                 # Other prefixes still need a boundary after 一 (数量一致).
                 or bool(NUMBER_PREFIX.search(text[:start])) and (body != '一' or boundary_after or before == '第')
                    # 只有七海, 加五十岚: nothing that can stand behind an amount.
                    and (not chinese or identifier or FIRM_PREFIX.search(text[:start]) or number_names.follows(text, end))
                 or start in tails and not tails[start][1]
                 or chinese and len(body) > 1 and bool(_STAT_BEFORE.search(text[:start])) and number_names.follows(text, end)
                 or bool(re.search(rf'[{CN}0-9]\s*[到至]负?\s*$', text[:start]))
                 or bool(re.search(r'(?:增[加长]?|降低|升高|减[少低]?|降|升|调)[到至]\s*$', text[:start]))
                    and (boundary_after or bool(NUMBER_SUFFIX.match(text[end:])))
                 or before in ('到', '至') and text[end:end+1] in {'题', '课', '章', '节', '页', '集'}
                 or bool(NUMBER_SUFFIX.match(text[end:]))
                 or (boundary_before and boundary_after)
                 or bool(re.match(rf'(?:[到至比]负?|[加减乘除][上去以]?)\s*[{CN}0-9]|等于', text[end:])))
        if (clear and chinese and len(body) == 1 and not ratio and not identifier
                and not number_names.counts(text, start, end, names=names)):
            continue
        kind = 'percent' if percent else 'decimal' if decimal else 'ratio' if ratio else 'identifier' if identifier else 'integer'
        if clear: result.append(NumericEvent(start,end,written[start:end],value+('%' if percent else ''),kind))
    return result


# 力量六十五敏捷四十, 护甲现在是六百, 法抗降低四十, AD一百二十.
_STAT_BEFORE = re.compile(rf'(?:攻击力?|防御力?|生命值?|血量|蓝量|法力值?|魔攻|魔抗|物攻|法抗|双抗|护甲|护盾|力量|敏捷|智力|体力|耐力|精神|精通|幸运|速度|攻速|移速|[暴爆][击伤]率?|穿透|韧性|能量|怒气|理智|好感度|士气|战力|威力|射程|充能'
                          rf'|(?<![A-Za-z])(?:{STAT_LETTERS}))(?:现在|已经|大概|只有|只剩|还剩|还有|就是|直接|[是有到剩加减]|降低|提[升高]|增加|减少|掉到|降到|升到|了)*\s*$', re.I)


def _amount(text, start, end, body):
    """Whether a numeral of ten and more counts something here.

    Dates, names and sayings are made of the same characters (十二指肠, 十一去哪玩, 山本五十六, 弱水三千),
    so a plain one needs a unit after it, or a verb before it and nothing behind. 一百五十五 and
    两千三 are amounts wherever they stand."""
    if sum(c in UNITS for c in body) > 1 or '零' in body or _short_tail(body):
        return True
    if AMOUNT_SUFFIX.match(text, end) or HITS.match(text, end) and not text[start-1:start] == '上':
        return True
    return bool(AMOUNT_PREFIX.search(text[:start]) and AFTERTHOUGHT.match(text, end))


def _short_tail(body):
    return len(body) > 2 and body[-1] in '一二三四五六七八九' and body[-2] in '百千万亿'


def restore_source_number_style(source_text, target_text, *, protected_terms=(), names=()):
    """Restore only aligned new numeric spelling; never reverse existing digits."""
    source, target = str(source_text or ''), str(target_text or '')
    protected = _protected_spans(_view(source), protected_terms)
    ratios = [m.span() for m in RATIO.finditer(source)]
    from .language_rules import active_task_language
    language = active_task_language()
    original_events = {(e.start, e.end): e for e in numeric_events(source, protected_terms=protected_terms, names=names)}
    plans = []
    for op, a, b, c, d in SequenceMatcher(None, source, target, autojunk=False).get_opcodes():
        old, new = source[a:b], target[c:d]
        if (op != 'replace' or not old or not new
                or not re.fullmatch(rf'[{CN}]+', _view(old))
                or not re.fullmatch(r'\d+', new)):
            continue
        protected_hit = _overlaps(a, b, protected)
        value = integer_value(_view(old))
        same_value = value is not None and (value.lstrip("0") or "0") == (new.lstrip("0") or "0")
        # Avoid overlapping restore/format receipts for one input token.
        event = original_events.get((a, b))
        small = same_value and len(value) == 1 and (
            not event or display_quantity(event, _view(source), language) == old)
        if not protected_hit and (IDENTIFIER_PREFIX.search(source[:a]) or _overlaps(a, b, ratios)):
            continue
        if not protected_hit and not small:
            continue
        # Decimal/percentage parts below ten are intentional exceptions.
        if not protected_hit and (source[a-1:a] == '点' or source[:a].endswith('百分之')
                                  or source[b:b+1] in ('%', '％')):
            continue
        if protected_hit or same_value:
            plans.append((a, b, c, d, old, new))
    result = []; events = []; cursor = output_cursor = 0
    for a, b, c, d, old, new in plans:
        prefix = target[cursor:c]; result.extend((prefix, old)); output_cursor += len(prefix)
        events.append(dict(start=c, end=d, source=old, input=new, value=old,
            source_start=a, source_end=b, output_start=output_cursor, output_end=output_cursor+len(old),
            kind='source_style_restore', reason='protected_source_spelling' if _overlaps(a,b,protected) else 'spoken_small_integer'))
        output_cursor += len(old); cursor = d
    result.append(target[cursor:])
    return ''.join(result), events


def _sign(text, start, end):
    """负 right before a number is its sign (负三十), unless it ends a word (胜负, 减负) or counts lost games (胜五场负三场)."""
    return (text[start-1:start] == '负' and text[max(0, start-2):start-1] not in tuple('胜正欠背担抱肩辜自减' + CN + '0123456789')
            and text[end:end+1] not in tuple('场局盘把轮') and not re.search(r'[胜赢平][^。！？!?]{0,8}$', text[:start-1]))


def _range_links(text, events):
    """Index of each event whose 到/至 before the next one means a range of amounts."""
    links = set()
    for index, (left, right) in enumerate(zip(events, events[1:])):
        if (right.start - left.end != 1 or not RANGE_LINK.match(text, left.end) or index - 1 in links
                or left.kind != right.kind or left.kind not in ('integer', 'percent', 'decimal')
                or text[max(0, left.start-1):left.start] in tuple('从由自第到至')
                or left.kind != 'percent' and not RANGE_UNIT.match(text, right.end)):
            continue
        try:
            if float(left.value.rstrip('%')) < float(right.value.rstrip('%')):
                links.add(index)
        except ValueError:
            continue
    return links


def _held(view, events, displays):
    """Events that stay as heard because the other half of the amount does: 两米二, 一米七身材, 四五十到六十人."""
    held = set()
    at = {event.start: index for index, event in enumerate(events)}
    for tail, (head, uncertain) in _compounds(view).items():
        pair = {index for index in (at.get(head), at.get(tail)) if index is not None}
        if uncertain or len(pair) < 2 or any(displays[index] == events[index].source and not events[index].source.isdigit() for index in pair):
            held |= pair
    approximate = [match.span() for match in APPROXIMATE.finditer(view)]
    for index, event in enumerate(events):
        if (any(b + 1 == event.start and RANGE_LINK.match(view, b) for a, b in approximate)
                or RANGE_LINK.match(view, event.end) and any(a == event.end + 1 for a, b in approximate)):
            held.add(index)
    return held


def film_names(texts, terms=()):
    """The ``names`` of one film: 五条 when a line says 五条老师 or a confirmed term is 五条悟."""
    return number_names.names_in_lines(texts, terms, view=_view) if _chinese() else frozenset()


def format_numbers(text, *, enabled=True, protected_terms=(), source_text=None, names=()):
    text=str(text); result=[]; events=[]; cursor=output_cursor=0
    if not enabled: return text, events
    restorations = []
    if source_text is not None:
        text, restorations = restore_source_number_style(source_text, text, protected_terms=protected_terms, names=names)
    from .language_rules import active_task_language
    language = active_task_language()
    formatting = []
    source_events = numeric_events(text, protected_terms=protected_terms, names=names)
    view = _view(text)
    chinese = _chinese()
    links = _range_links(view, source_events) if chinese else ()
    displays = [display_quantity(event, view, language) for event in source_events]
    for index in range(len(displays) - 1 if chinese else 0):
        # 两到三天 is 2～3天: a lone 两 is only kept where the whole amount is.
        left, right = source_events[index:index+2]
        if right.start - left.end == 1 and RANGE_LINK.match(view, left.end) and view[left.start-1:left.start] != '第':
            for one, other in ((index, index + 1), (index + 1, index)):
                if source_events[one].source in ('两', '兩', '一') and displays[other] != source_events[other].source:
                    displays[one] = source_events[one].value
    held = _held(view, source_events, displays) if chinese else ()
    for index, original in enumerate(source_events):
        if index in held:
            continue
        event = original
        display = displays[index]
        if display != event.value:
            event = replace(event, value=display)
        if (chinese and event.kind in ('integer', 'percent', 'decimal') and event.value[:1].isdigit() and _sign(view, event.start, event.end)
                and not (len(event.source) == 1 and view[event.end:event.end+1] in ('楼', '层'))):
            event = replace(event, start=event.start-1, source=text[event.start-1:event.end], value='-' + event.value)
        changes = [] if event.source == event.value else [event]
        if index in links and event.value[-1:] in '0123456789%万亿萬億' and not re.search(
                rf'[{CN}]$', displays[index+1]) and index + 1 not in held:
            changes.append(NumericEvent(original.end, original.end+1, text[original.end], '～', 'range'))
        for event in changes:
            prefix=text[cursor:event.start]
            if event.value[:1].isdigit() and (prefix or ''.join(result[-1:]))[-1:].isdigit():
                prefix+=' '             # 三十三十 said twice, one of them already 30: 30 30, never 3030
            result.extend((prefix,event.value))
            output_cursor+=len(prefix)
            formatting.append({**asdict(event),'output_start':output_cursor,'output_end':output_cursor+len(event.value)})
            output_cursor+=len(event.value);cursor=event.end
    rest = text[cursor:]
    if formatting and formatting[-1]['value'][-1:].isdigit() and rest[:1].isdigit():
        rest = ' ' + rest
    result.append(rest)
    formatted = ''.join(result)
    if formatting:
        # A neighbouring numeral may absorb the compact output (10万亿).
        # Keep the original spelling when the ordered events no longer match.
        output_events = numeric_events(formatted, protected_terms=protected_terms, names=names)
        if [e.value for e in source_events] != [e.value for e in output_events]:
            return text, restorations
    # Both stages return spans against their actual input and the same final
    # output. Restore records must not retain stale offsets after a prior >=10
    # conversion shortens the string; formatting records map back to input too.
    for event in restorations:
        record = dict(event)
        for field in ('output_start', 'output_end'):
            position = event[field]
            record[field] += sum(len(f['value'])-(f['end']-f['start'])
                                 for f in formatting if f['end'] <= position)
        events.append(record)
    for event in formatting:
        record = dict(event)
        for field in ('start', 'end'):
            position = event[field]
            record[field] -= sum((r['output_end']-r['output_start'])-(r['end']-r['start'])
                                 for r in restorations if r['output_end'] <= position)
        events.append(record)
    events.sort(key=lambda event: (event['start'], event['end']))
    return formatted, events


def numeric_event_values(text):
    return tuple(event.value for event in numeric_events(text))


NUMERIC_CUT_WINDOW = 8
RANGE_EXPRESSION = re.compile(rf'(?:\d+(?:\.\d+)?|[{CN}]+)\s*[~～—]\s*(?:\d+(?:\.\d+)?|[{CN}]+)')


def numeric_unsafe_cut_offsets(text, window=NUMERIC_CUT_WINDOW):
    """Content offsets where cutting the text changes its numeric events.

    2026-10-16 (users: "字幕保真检查未通过" with AI line breaking off): the
    final check compares ``numeric_event_values`` per cue, and a Chinese
    numeral only counts with its context (第/还剩 before it, 个/把/金币 after
    it, or standing alone). Cuts that read fine - 一万｜金币, 一百多｜把,
    还剩｜一条命 - change what each side counts, so splitters avoid them.

    Offset ``b`` is the cut before the b-th content character, the index the
    line breakers use (``content_exact``). Each cut is judged inside a window
    of ``window`` content characters on both sides: the window edges affect
    "cut" and "not cut" alike, so only the cut itself can make a difference.
    """
    from .text_rules import content_exact
    text = str(text)
    positions = [index for index, char in enumerate(text) if content_exact(char)]
    if len(positions) < 2 or len(positions) != len(content_exact(text)):
        return set()
    unsafe = set()
    # Losing the ordinal prefix or the counter can leave the numeric value
    # unchanged, so the value comparison below cannot detect these cuts. Neither
    # can it for 2，000块: its two groups are read as 2 and 000, cut or not.
    ordinal = re.compile(rf'第\s*(?:\d+(?:\.\d+)?|[{CN}]+)')
    counter = re.compile(rf'(?:\d+(?:\.\d+)?|[{CN}]+)\s*(?:[{COUNTERS}]|厘米|公里|分钟|公斤|金币|伤害|威力|生命值)')
    adverbs = _adverb_shifen_spans(text)
    for pattern in (ordinal, counter, RANGE_EXPRESSION, LEXICAL_NUMERALS, GROUPED_AMOUNT):
        for match in pattern.finditer(text):
            if pattern is counter and _overlaps(*match.span(), adverbs):
                continue
            unsafe.update(offset for offset, raw in enumerate(positions)
                          if match.start() < raw < match.end())
    if _chinese():
        # Inside a name or a word nothing is counted, so no value tells: 五条｜悟, 接二｜连三, 差十｜分八点, 三米｜二.
        view = _view(text)
        interiors = number_names.name_interiors(view)
        for pattern in (number_names.WORDS, CLOCK, COMPOUND):
            interiors.update(raw for match in pattern.finditer(view) for raw in range(match.start() + 1, match.end()))
        unsafe.update(offset for offset, raw in enumerate(positions) if offset and raw in interiors)
    for offset in range(1, len(positions)):
        cut = positions[offset]
        low = positions[max(0, offset - window)]
        high = positions[min(len(positions), offset + window) - 1] + 1
        if numeric_event_values(text[low:cut]) + numeric_event_values(text[cut:high]) != numeric_event_values(text[low:high]):
            unsafe.add(offset)
    return unsafe


def numeric_spans(text):
    """``(start, end)`` raw spans of every number-like run in ``text``, two characters or more.

    Digit and numeral runs (百分之, 点 decimals and % included), ratios, clock
    readings and approximate amounts, whether or not the context makes them
    count as a number. A cut inside one shows the reader a different number
    (20 -> 2｜0, 二十｜五, 百分之｜二十, 二比｜三, 五点｜三十分, 十｜几个).
    """
    text = str(text)
    spans = {m.span() for pattern in (RATIO, CLOCK, APPROXIMATE, RANGE_EXPRESSION) for m in pattern.finditer(text)}
    spans.update(_number_runs(text))
    return sorted((a, b) for a, b in spans if b - a > 1)


def cuts_inside_numbers(segments, cues):
    """The ``(start, end, cut)`` content offsets where a cue edge falls inside a number of the segments.

    Spans are found per segment: a segment edge is where the source itself
    already reads two numbers. The caller makes sure the cue text equals the
    segment text, both in (start, end) order.
    """
    from .text_rules import content_exact
    spans, base = [], 0
    for segment in sorted(segments, key=lambda s: (s.start, s.end)):
        text = str(segment.text)
        for a, b in numeric_spans(text):
            start, end = base + len(content_exact(text[:a])), base + len(content_exact(text[:b]))
            if end - start > 1:
                spans.append((start, end))
        base += len(content_exact(text))
    cuts, offset = [], 0
    for cue in sorted(cues, key=lambda c: (c.start, c.end))[:-1]:
        offset += len(content_exact(cue.text))
        cuts.append(offset)
    return [(start, end, cut) for cut in cuts for start, end in spans if start < cut < end]


def _placed_events(text, base=0):
    from .text_rules import content_exact
    return {(base + len(content_exact(text[:e.start])), base + len(content_exact(text[:e.end])), e.value)
            for e in numeric_events(text)}


def cues_read_source_numbers(segments, cues):
    """True when the cues show the segments' numbers, read with or without the neighbouring segment.

    2026-10-28 (Mac user, a 98.5-minute lecture full of numbers): the final
    check compared the numbers each line reads with the numbers each segment
    reads, and context decides what counts (到/第 before a numeral, 个/分 after
    it). A line across two segments - 看到 | 十九题 - read 19 where the
    segments read nothing, and the whole file failed with no character changed
    and no number cut. Here every number a line reads must be one the source
    reads at the same characters, segment by segment or with the segments
    joined as the lines join them; a number both readings agree on must still
    be read by its line (第｜十九题, 一万｜金币, a lone 两 still fail); and no
    line edge may fall inside a number. A joined reading that runs across a
    segment edge does not count: it glues two numbers into one (the packaged
    check of the same day: 1112134 | 50% read as 111213450%). The caller
    makes sure the cue text equals the segment text.
    """
    from .text_rules import clean_subtitle_text, content_exact
    ordered = sorted(segments, key=lambda s: (s.start, s.end))
    alone, edges, base = set(), [], 0
    for segment in ordered:
        alone |= _placed_events(str(segment.text), base)
        base += len(content_exact(segment.text))
        edges.append(base)
    joined_text = ''.join(clean_subtitle_text(segment.text) for segment in ordered)
    joined = {event for event in _placed_events(joined_text) if not any(event[0] < edge < event[1] for edge in edges)} \
        if len(content_exact(joined_text)) == base else set()
    shown, lines, base = set(), [], 0
    for cue in sorted(cues, key=lambda c: (c.start, c.end)):
        shown |= _placed_events(str(cue.text), base)
        lines.append((base, base + len(content_exact(cue.text))))
        base += len(content_exact(cue.text))
    kept = all(event in shown for event in alone & joined
               if any(low <= event[0] and event[1] <= high for low, high in lines))
    return kept and shown <= alone | joined and not cuts_inside_numbers(segments, cues)


def preference():
    from ..recognition.run_context import get_runtime_context
    context=get_runtime_context()
    settings=context.asr_settings_snapshot
    if not settings:
        import subtitle_core
        settings=subtitle_core.RUNTIME_SETTINGS
    return bool(settings.get('switches',{}).get('prefer_arabic_numbers',True))


def _number_words(original, formatted, words, events, start, end, confidence):
    """Keep separate numeric event spans even when Chinese digits share no letters."""
    compact = lambda s: re.sub(r'\s', '', s)
    source = compact(original)
    from ..glossary.terminology import remap_words, word_text_spans
    spans = word_text_spans(source, words) if words else None
    if not spans or any(e.get('kind') == 'source_style_restore' for e in events):
        return remap_words(original, formatted, words, start, end, confidence)
    from ..recognition.transcript_data import WordUnit
    anchors = [None] * len(source)                      # None: a mark the words do not carry
    for low, high, word in spans:
        anchors[low:high] = [word] * (high - low)
    mapped = []; source_cursor = output_cursor = 0
    for event in events:
        for char in compact(formatted[output_cursor:event['output_start']]):
            if anchors[source_cursor] is not None:
                mapped.append((char, anchors[source_cursor]))
            source_cursor += 1
        source_cursor += len(compact(event['source']))
        span = WordUnit(event['audio_start'], event['audio_end'], '', confidence)
        mapped.extend((char, span) for char in compact(event['value']))
        output_cursor = event['output_end']
    for char in compact(formatted[output_cursor:]):
        if anchors[source_cursor] is not None:
            mapped.append((char, anchors[source_cursor]))
        source_cursor += 1
    result = []
    for char, anchor in mapped:
        if (result and (result[-1].start,result[-1].end,result[-1].probability)
                == (anchor.start,anchor.end,anchor.probability)):
            result[-1].text += char
        else:
            result.append(WordUnit(anchor.start,anchor.end,char,anchor.probability))
    return result


def format_segment(segment, *, source_text=None, protected_terms=None, names=None):
    """Map each replacement back to whole existing word spans, never fake chars.

    ``names``: the film's names from ``film_names``; without it only the glossary's own are known."""
    original=segment.text
    if protected_terms is None:
        from ..glossary.terminology import runtime_snapshot
        protected_terms = runtime_snapshot().numeral_names[0]
    if names is None:
        names = film_names((), protected_terms)
    formatted,events=format_numbers(original,enabled=preference(),protected_terms=protected_terms,source_text=source_text,names=names)
    apply_number_format(segment, formatted, events)


def apply_number_format(segment, formatted, events):
    """Apply formatter events to the segment's own word timeline."""
    original = segment.text
    segment.final_text = formatted
    if formatted == original:
        return
    words=getattr(segment,'words',())
    compact=lambda s: re.sub(r'\s','',s)
    from ..glossary.terminology import word_text_spans
    word_spans = word_text_spans(compact(original), words) or []
    for event in events:
        a=len(compact(original[:event['start']]));b=len(compact(original[:event['end']]))
        hits=[w for x,y,w in word_spans if x<b and a<y]
        event.update(audio_start=min(w.start for w in hits) if hits else segment.start,
                     audio_end=max(w.end for w in hits) if hits else segment.end,
                     timing='existing-word-span' if hits else 'segment-only-no-word-alignment')
    segment.words = _number_words(original,formatted,words,events,segment.start,segment.end,segment.confidence)
    segment.caption_arbitration.setdefault('numeric_formatting',[]).append(
        {'version':RULE_VERSION,'source':original,'result':formatted,'events':events,
         'alignment_provenance':'numeric_local_mapping','requires_acoustic_alignment':True})
    segment.text=formatted


def mapped_content_timeline(segment):
    receipts=getattr(segment,'caption_arbitration',{}).get('numeric_formatting',())
    if not receipts:return None
    receipt=receipts[-1]
    if receipt['result'] != segment.text:return None
    words=getattr(segment,'words',())
    source=receipt['source']; output=receipt['result']
    # 2026-10-16 (user: Japanese task failed with "本地修复的文字与时间单元不一致"):
    # count the same characters as every other text comparison, kana included.
    # Kanji and ASCII alone left a formatted Japanese line with 22 times for 47
    # characters, and the final local re-cut of that line failed the file.
    from .language_rules import CONTENT_CHAR_CLASS
    content=lambda s: ''.join(re.findall(f'[{CONTENT_CHAR_CLASS}]',s))
    # 2026-10-16 (users: "字幕保真检查未通过" with AI line breaking off): a
    # number formatted while the segment's words were still one span
    # ("segment-only-no-word-alignment") has no character timing to map.
    # Mapping it gave every character the whole segment (6 s+), so the line
    # breaker made 5-second single-character cues and the final check failed;
    # None lets the caller use the FireRed character tokens instead.
    if len(words) <= 1 and len(content(output)) > 1:
        return None
    if content(''.join(w.text for w in words)) == content(output):
        from ..recognition.transcript_data import WordUnit
        return [WordUnit(w.start,w.end,ch,w.probability) for w in words for ch in content(w.text)]
    # Conservative receipts (v2 on) all rewrite words with the text; only
    # older receipts fall through to the source mapping below.
    if str(receipt.get('version', '')).startswith('numeric-events-conservative-'):
        return None
    if content(''.join(w.text for w in words))!=content(source):return None
    anchors=[]
    for word in words:
        anchors.extend([word]*len(content(word.text)))
    from ..recognition.transcript_data import WordUnit
    result=[];source_cursor=output_cursor=0
    for event in receipt['events']:
        for ch in output[output_cursor:event['output_start']]:
            if content(ch):
                w=anchors[source_cursor];result.append(WordUnit(w.start,w.end,ch,w.probability));source_cursor+=1
        source_cursor+=len(content(event['source']))
        for ch in event['value']:
            if content(ch):result.append(WordUnit(event['audio_start'],event['audio_end'],ch,segment.confidence))
        output_cursor=event['output_end']
    for ch in output[output_cursor:]:
        if content(ch):
            w=anchors[source_cursor];result.append(WordUnit(w.start,w.end,ch,w.probability));source_cursor+=1
    return result
