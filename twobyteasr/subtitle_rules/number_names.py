"""Numerals that belong to a name or a word (五条悟, 二元论, 接二连三) and count nothing.

2026-12-26 (user: 五条悟 became 5条悟). No list of characters: 条 counts fish, lives and messages, and it
also ends Japanese family names, so what stands around it decides. When that is not enough the numeral
stays as heard, because a Chinese numeral is never wrong and a digit in a name is.

Every pattern reads the simplified view of the text (``number_fidelity._view``), one character for one.
Nothing here loads a dictionary: the words come from jieba's tagged list, picked once by hand.
"""
import re

CN = '零〇一二两三四五六七八九十百千万亿'
SMALL = '一二三四五六七八九'

# Complete expressions take precedence over counters, including when a model
# used digits. Do not take the end of a larger number (e.g. 三十分严重失常).
NAMED_EXPRESSIONS = re.compile(
    rf"(?<![{CN}0-9])(?:"
    r"(?:十二|12)星[宫宮座]|(?:三十六|36)天罡|(?:七十二|72)地煞|(?:一百零八|108)星宿"
    r"|(?:五|5)[条條]悟|(?:十|10)分[严嚴]重|(?:三十六|36)[计計]|(?:七十二|72)[变變]"
    r"|(?:八|8)[门門]遁甲|(?:七|7)[圣聖]召[唤喚]|(?:三|3)[国國][杀殺])"
)


# Words with a numeral in front of a character that also counts (元, 段, 连, 星, 分, 把). Mostly jieba's
# entries tagged as a word or a name; the ones that are normally written with a digit (4号线, 4位数) are left out.
WORDS = re.compile(
    r'一连(?!胜|败|[杀跪抽])|一小(?!时)|接二连三|连中三元|五个一工程|一分高[下低]|一刀切|一元复始|[一二三]元(?:论|化(?!工)|酸|醇|方程|函数|关系|对立|一次|二次)'
    r'|三元(?:里|及第|催化|桥|锂|牛奶)|[两二三]段论|[二三]段式|二段跳|八段锦|[一二三]把手|[二三四]倍体|五倍子|六分仪|[二四八]分音符|十六分音符|[二三]分法'
    r'|[二三]次(?:方程|函数|曲[线面])|三分天下|三分(?=鼎[足立])|(?<=鼎足)三分|九连(?:环|山|宝灯)|二连浩特|三台[山县]|五台县|三日月|[二三四五八十]日[市町]'
    r'|石田三成|三下五除二|七大八小|七嘴八张|里三层外三层|[三四五]位一体|三个(?:臭皮匠|代表(?=重要)|和尚)|四个现代化|三把火|九把刀|大卸八块|一卡通|一分之差|退一万步|说一千道一万|空军一号|[红金]五星|三星(?=集团|队)|两面三刀|零号|[六九十]万大山|七台河|两弹一星|五星(?:旗|上将)|七星瓢虫'
    r'|零[星头花]|零零星星|一百零八好汉|(?:神舟|长征|风云|嫦娥|东方红)[' + CN + r']+号'
    # 一百个不愿意 is a manner of speaking; 一百个不同的 counts.
    r'|一[百千万]个(?:不(?![同到足止是能够少])|放心|小心|愿意)')

_TITLE = (r'(?:老师|同学|先生|小姐|女士|前辈|学[长姐妹弟]|哥|姐|弟|妹|妈|爸|叔|阿姨|大人|殿下|队长|部长|会长|社长|店长|教练|选手|医生|警官|侦探|少爷'
          r'|桑|酱|君|氏|家(?!店|公司|餐|饭|人|铺|厂|银行|酒|网|医院|门店))')
TITLE = re.compile(_TITLE)
EDGE = re.compile(r'[的吧吗呢啊呀嘛哦呗了啦咯]*(?:$|[\s，,、。.！!？?；;：:…"”])')
_FUNCTION = '的了吧吗呢啊呀嘛哦呗啦咯就都也还在怎是不没要能可会才又再我你他她它咱这那然后但所因而只够左右上下以到至比和跟或'
FUNCTION = re.compile(rf'[{_FUNCTION}]')
# What a person does right after the name. Verbs that also follow an amount (下来, 过去) are left out.
_PERSON_VERB = r'(?:说|来了|来啦|打[我你他她了]|笑|哭|喊|骂|救|杀|赢|输|死|走了|太|真|好[帅强可厉]|超|很|最|会|能|想|觉得|知道|喜欢|看[着见到]|把|被|给|对|跟|和|演|唱|是|也|又|却)'

# Classifiers that also end family names, place names and moves: 五条, 四宫, 七海, 六道, 八重, 九尾, 三本.
# Below ten they count only with something countable behind them, or at a clause edge after a counting word.
STRICT = '条家角节口手门面头尾阶宫叶海道本户座代重'
_NAME_UNITS = '条轮宫海道重尾叶'          # 五代各家, 三角力量: the other ones need a title behind them
_AT_EDGE = '条家角节口门面阶轮本'
_MODIFIER = r'(?:[大小长短新旧好坏红黑白黄蓝绿金银彩紫粉粗细破烂臭死活咸鲜野公母真假高低单双多全整差副支主隐神]{0,2}|[很特超非最比更这那][^，。！？,.!? ]{1,5}的)'
_THINGS = {
    '条': r'鱼|命|狗|蛇|龙|虫|路|街|河|线|船|腿|裤|裙|被|毯|绳|链|疤|伤口|缝|沟|烟|香烟|毛巾|围巾|领带|腰带|皮带|带子|尾巴|触手|胳膊|手臂|牛仔裤|黄瓜|茄子|香肠|肉|藤|腊肉|鳄|鲨|巨龙|好汉|人命|生命|性命'
         r'|消息|信息|讯息|短信|私信|微信|语音|留言|回复|回帖|评论|弹幕|微博|动态|朋友圈|推[文特]|帖子|新闻|公告|通知|广告|视频|字幕|记录|指令|命令|代码|数据|日志|链接|内存|弹[道幕]'
         r'|建议|意见|规[则矩定]|理由|原因|线索|任务|支线|主线|词[条缀]|属性|双暴|暴击|攻击|技能|条款|协议|要求|标准|隧道|通道|走廊|胡同|巷|铁路|公路|高速|地铁|轨道|航线|生产线|产业链|赛道|岔路|裂|边|杠|斜线|横线|竖线',
    '家': r'店|公司|餐|饭|人|铺|厂|银行|酒|网|医院|门店|超市|超商|便利|咖啡|奶茶|火锅|媒体|平台|机构|工厂|企业|商|书店|旅馆|宾馆|民宿',
    '角': r'钱|形|星|硬币|[一二两三四五六七八九]分',
    '节': r'课|电池|车厢|藕|竹|甘蔗|体育',
    '口': r'人|水|气|饭|锅|井|血|酒|肉|汤|菜|烟|棺材|钟|大锅|就',
    '手': r'牌|烟|准备',
    '门': r'课|炮|考试|学|语言|技术|手艺|功夫|亲事|外语|成绩|生意|大炮|火炮|艺术',
    '面': r'墙|旗|镜|鼓|盾|锦旗|镜子|包夹',
    '头': r'牛|猪|羊|驴|象|狮|熊|鹿|大象|奶牛|蒜|龙|怪|野猪|骡|鲸|鲨|狼|虎',
    '尾': r'鱼|金鱼|锦鲤',
    '阶': r'段|台阶|楼梯|装备|魔方|武器|的|技能|怪|以[上下]|开始|才|就|左右',
    '宫': r'格',
    '叶': r'扁舟',
    '海': r'里',
    '道': r'题|菜|门|关|伤|光|坎|工序|大题|选择|填空|算术|数学|防线|闪电|雷|彩虹|墙|杠|程序|手续|裂|疤|口子|圣旨|剑气|斩击|波浪|考题|面试|小菜|硬菜|甜品|汤|命令|激光',
    '本': r'书|漫画|小说|杂志|笔记|日记|字典|词典|教材|秘籍|技能书|册子|相册|轻小说|账|经验',
    '户': r'人|居民|家庭|住',
    '座': r'山|城|塔|桥|楼|岛|房|雕像|炮塔|宫|庙|坟|大[山桥楼厦]|桥|矿|火山|建筑|防御塔|工厂',
    '代': r'人|的|机|显卡|处理器|目|单传|同堂|酷睿',
    '重': r'天|保障|保险|奏|身份|意思|障碍|人格|标准|打击|影分身|门',
}
_THING = {unit: re.compile(rf'{_MODIFIER}(?:{things})') for unit, things in _THINGS.items()}
# 一共六条, 给我来三条, 我钓了五条. 看到五条 and 喜欢五条 are not here.
# 前五条 counts, 然后五条 and 最后五条 do not: there 前 and 后 belong to a word of their own.
_FIRST_LAST = '(?<![然以之最目此今先随从往])[前后]'
_COUNTING = re.compile(rf'(?:一共|总共|共|还剩|剩下?|仅剩|只剩|还有|只有|有|来|给[我你他她]|多|少|差|满|达到|超过|不到|大概|大约|差不多|至少|最多|最少|{_FIRST_LAST}|每|另外?|其他|这|已经|才|就|(?<![看轮遇见碰找等提])到|拿|买|卖|要|加|减|各'
                       r'|[钓买卖捡捞吃发删写改列刷读回加减扣掉丢换带开挖修抓养切剪画定提讲听交记收做抽拿有剩]了)\s*$')
_TOTAL = re.compile(rf'(?:一共|总共|还剩|剩下|只剩|至少|最多|大概|大约|超过|不到|{_FIRST_LAST}|每|这|另外|其他)\s*$')
_ROUND = re.compile(rf'[{_FUNCTION}下过打玩抽比赛投攻击爆发齐射之前内里完选淘测对循换开连复面结终决]')

# A name shape for a line that shows a digit: 5条悟来了, 五条老师. One or two characters nothing else explains.
_NAMED = re.compile(rf'(?:{_TITLE}|[^\W\d_a-zA-Z{_FUNCTION}{CN}]{{1,2}}(?:{EDGE.pattern}|{_PERSON_VERB}|{_TITLE}))')
_STEM = re.compile(rf'(?<![{CN}0-9第])([{SMALL}][{STRICT}轮月])')
_SMALL_PIECE = re.compile(r'[时段块节份包瓶杯截撮堆步碗片袋格队组半]')
_NUMERAL = re.compile(rf'[{CN}0-9]')


def _thing(text, at, unit):
    return unit in _THING and bool(_THING[unit].match(text, at))


def _is_named(text, end, unit):
    """The unit at ``end`` is followed by what follows a person's name, and by nothing it could count."""
    after = end + 1
    if unit == '月' or text[end-1:end] in ('一', '1'):          # 一条心, 一家亲 are words, 一条同学 is a name
        return bool(TITLE.match(text, after))
    if _thing(text, after, unit) or unit == '轮' and _ROUND.match(text, after):
        return False
    return bool(TITLE.match(text, after) or unit in _NAME_UNITS and _NAMED.match(text, after)) and not EDGE.match(text, after)


def counts(text, start, end, *, names=()):
    """Whether the lone numeral ``text[start:end]`` counts something, as far as its unit could also be a name.

    ``names`` are stems another line of the film uses as a name (``names_in_lines``). They settle the lines
    that are open (我来五条); 五条鱼 stays an amount."""
    unit, after = text[end:end+1], end + 1
    if unit == '小' and text[start-1:start] != '第':              # 三小时, 三小段; 三小姐 and 六小龄童 are people
        return bool(_SMALL_PIECE.match(text, after))
    if not unit or text[start-1:start] == '第' or unit not in STRICT + '轮月':
        return True
    if _thing(text, after, unit):
        return True
    known = text[start:after] in names
    if text[start:end] in ('一', '两', '1', '2') and unit in '条轮':            # 一条, 两轮: usually an article
        return not known and not TITLE.match(text, after)
    before = text[:start]
    if text[start:end].isdigit():                               # the recogniser wrote a digit: an amount unless it is a name
        return unit not in '条轮' or not known and (not _is_named(text, end, unit) or bool(_COUNTING.search(before)))
    if unit == '月':
        return not known and not TITLE.match(text, after)
    if known:
        return False
    if unit == '轮':                                                          # 三轮 is a family name too
        return bool(text[start:end] != '三' or EDGE.match(text, after) or _ROUND.match(text, after)
                    or _NUMERAL.match(text, after)) and not TITLE.match(text, after)
    if unit in _AT_EDGE and EDGE.match(text, after):            # 只有五条 is as often the man as the messages
        return bool(_COUNTING.search(before)) and not (unit == '条' and before.rstrip().endswith('只有'))
    return unit == '条' and bool(FUNCTION.match(text, after) and _TOTAL.search(before))


def names_in_lines(texts, terms=(), *, view=str):
    """Stems such as 五条 that these lines, or the confirmed ``terms``, use as a name.

    A pure function of its input: the caller owns the lines of one film and passes the result on."""
    found = set()
    for text in texts:
        text = view(str(text))
        for match in _STEM.finditer(text):
            if match.group() not in found and _is_named(text, match.end() - 1, match.group()[1]):
                found.add(match.group())
    for term in terms:
        term = view(str(term))
        match = _STEM.match(term)
        if match and (len(term) == 2 or not _thing(term, 2, term[1])):
            found.add(match.group())
    return frozenset(found)


_TOUCHES_NUMBERS = re.compile(rf'[{CN}0-9点萬億兩點%％]|thousand|million|billion|trillion')


def glossary_protection(canonical, aliases=()):
    """``(literals, stems)`` of the glossary's names that hold a numeral.

    A literal is never rewritten. An alias that by itself reads as an amount (五条, 三级) must not freeze
    五条鱼, so it only counts as a stem; one that is nothing but a number says nothing."""
    literals = [term for term in canonical if term and _TOUCHES_NUMBERS.search(term)]
    stems = list(literals)
    for alias in aliases:
        if not alias or len(alias) < 2 or not _TOUCHES_NUMBERS.search(alias) or re.fullmatch(rf'[{CN}萬億兩點0-9.点%％]+', alias):
            continue
        stems.append(alias)
        if not re.fullmatch(rf'[{CN}萬億兩0-9]+[^\W\d_]', alias):
            literals.append(alias)
    return tuple(dict.fromkeys(literals)), tuple(dict.fromkeys(stems))


def name_interiors(text):
    """Raw offsets between the family name and what follows it (五条｜悟, 五条｜老师), where no line may break."""
    return {match.end() for match in _STEM.finditer(text) if _is_named(text, match.end() - 1, match.group()[1])}


# What may follow a numeral after 只有 / 加 / 伤害 without a clause edge. 只有七海 and 加三笠 show none of it.
FOLLOWS = re.compile(
    rf'[{_FUNCTION}{CN}0-9]|[%％]|[个张卡局颗刀抽层次只套发星年月日号分秒块元岁级把轮种位件台枚份瓶杯米段倍小时连届成'
    r'人天名集周页斤克度血费关滴折码帧场盘点回趟声题章课项款句行首朵粒包袋箱队组排格步招拳脚枪根支棵桌间层处毛寸尺圈股堆排串对双袋兵票钻箭环楼班期费蓝攻防甲命魔伤法护怒灵]'
    r'|现在|好[的吧了]|厘米|公里|公斤|金币|伤害|威力|生命|能量|攻击|防御|护甲|护盾|回复|恢复|力量|敏捷|智力|体力|耐力|法抗|魔抗|魔攻|暴击|攻速|移速|速度|加|减|乘|除|等于|[升降涨跌掉][到至了]')


def follows(text, end):
    """Something that can stand behind an amount, or the end of the clause."""
    unit = text[end:end+1]
    return bool(EDGE.match(text, end) or FOLLOWS.match(text, end)
                or unit and unit in STRICT and (_thing(text, end + 1, unit) or unit in _AT_EDGE and EDGE.match(text, end + 1)))
