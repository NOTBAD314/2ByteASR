"""Read a web AI's free-form glossary answer into import records (2026-11-30).

Users ask ChatGPT / Gemini (web chat) for a game's terms and paste or drop the answer. Those
answers rarely follow one format: Markdown headings with bullet lists, Markdown tables,
``角色：甲、乙`` lines, Tab tables, plus an intro and closing remarks. ``parse_ai_term_text``
reads all of these into the same records the import sheet already validates
(``{from, to, category, line, raw}``), so nothing is written before the user's preview.

Categories are the fixed eleven of ``FIXED_CATEGORIES``. An AI's own label (``NPC``, ``区域``,
``首领``…) is mapped to the nearest one; a label that maps to nothing keeps ``其他`` and marks the
record ``category_pending`` so the sheet can ask the user. Terms with no label at all are guessed
from their own words and fall back to ``其他`` without asking.
"""
from __future__ import annotations

import re

FIXED_CATEGORIES = ('角色', '技能', '物品', '武器/装备', '地点', '怪物/Boss', '阵营', '机制', '任务', '常用词', '其他')

# Earliest keyword hit in a label wins; a longer keyword wins a tie at the same position.
_CATEGORY_KEYWORDS = {
    '角色': ('角色', '人物', '人名', 'npc', '主角', '伙伴', '同伴', '干员', '英雄', '机师', '队员', '成员',
           '宠物', '精灵', '生物', '召唤', '主播', '选手', 'character', 'person', 'cast', 'hero', 'pet'),
    '技能': ('技能', '招式', '能力', '天赋', '必杀', '大招', '奥义', '战技', '秘技', '法术', '魔法', '连招',
           'skill', 'ability', 'talent', 'spell'),
    '物品': ('物品', '道具', '材料', '素材', '消耗品', '货币', '食物', '料理', '收集品', 'item', 'material',
           'currency', 'consumable'),
    '武器/装备': ('武器', '装备', '防具', '饰品', '专武', '圣遗物', '护甲', 'weapon', 'equipment', 'gear', 'armor'),
    '地点': ('地点', '地名', '地图', '区域', '城市', '城镇', '场景', '地区', '国家', '关卡', '副本', '秘境',
           'location', 'map', 'area', 'region', 'place', 'zone', 'stage', 'dungeon'),
    '怪物/Boss': ('boss', '首领', '怪物', '敌人', '魔物', '精英', '头目', '敌方', 'enemy', 'monster', 'mob'),
    '阵营': ('阵营', '势力', '组织', '公会', '派系', '团体', '家族', 'faction', 'organization', 'guild'),
    '机制': ('机制', '系统', '玩法', '模式', '属性', '元素', '状态', '词条', '数值', 'mechanic', 'system',
           'mode', 'element', 'status'),
    '任务': ('任务', '剧情', '章节', '活动', '主线', '支线', '委托', '事件', 'quest', 'story', 'chapter', 'event',
           'mission'),
    '常用词': ('常用', '黑话', '玩家用语', '俚语', '梗', '简称', '缩写', 'slang', 'common', 'abbreviation'),
    '其他': ('其他', '其它', 'other', 'misc'),
}

_SMART_KEY_TO_LABEL = {
    'character': '角色', 'skill': '技能', 'item': '物品', 'weapon': '武器/装备', 'location': '地点',
    'enemy': '怪物/Boss', 'faction': '阵营', 'mechanic': '机制', 'quest': '任务', 'common': '常用词',
    'other': '其他',
}

_ALIAS_MARKERS = ('常见误听', '误听', '常见错写', '错写', '错词', '易错', '误识别', '别名', '又名', '亦称',
                  '也叫', '简称', '俗称', '昵称')
_PROSE_PREFIXES = ('以下', '下面', '注意', '说明', '来源', '参考', '备注', '提示', '希望', '如果', '如需',
                   '需要', '这些', '这份', '本表', '本列表', '我', '整理', '以上', '总结', '补充', '声明',
                   'note', 'source', 'reference', 'here', 'below', 'above', 'hope', 'if ', 'tip')
_SPLIT_ALIASES = re.compile(r'\s*[|｜、,，;；]\s*')
_SPLIT_LIST = re.compile(r'\s*[、,，;；|｜]\s*')
_BULLET = re.compile(r'^(?:[-*•·+●○▪◦]|\d{1,3}[.)、．]|[（(]\d{1,3}[)）])\s*(.+)$')
_HEADING_MD = re.compile(r'^#{1,6}\s*(.+?)\s*#*$')
_HEADING_BRACKET = re.compile(r'^[【\[]([^】\]]{1,24})[】\]]\s*[:：]?$')
_HEADING_BOLD = re.compile(r'^\*\*([^*]{1,24})\*\*\s*[:：]?$')
_HEADING_NUMBERED = re.compile(r'^(?:[一二三四五六七八九十]+|\d{1,2})[、.．]\s*([^\s].{0,20})$')
_HEADING_COLON = re.compile(r'^([^:：]{1,16})[:：]$')
_INLINE_LIST = re.compile(r'^([^:：]{1,12})[:：]\s*(.+)$')
_URL = re.compile(r'https?://|www\.', re.I)
_TABLE_SEPARATOR = re.compile(r'^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$')
_MD_MARKS = re.compile(r'\*\*|__|`|~~')
_SENTENCE_END = re.compile(r'[。！？!?]$|[。！？][^。！？]')
_NAME_MAX = 40
# A line written the way term lists are pasted (``term_batch.parse_term_paste_line``): an arrow, an
# equals sign or a list separator. A colon, brackets or a dash note keep the AI reading (name, then notes).
_PASTE_FORM = re.compile(r'→|->|=>|[=＝]|[,，;；|｜、]')
_NOTE_FORM = re.compile(r'[:：（()）]| [-–—] |——|[。！？]')


def _category_hits(label: str):
    text = str(label or '').casefold()
    best = None
    for category, words in _CATEGORY_KEYWORDS.items():
        for word in words:
            at = text.find(word)
            if at < 0:
                continue
            key = (at, -len(word))
            if best is None or key < best[0]:
                best = (key, category)
    return best[1] if best else None


def map_category(label: str) -> str | None:
    """The fixed category nearest to an AI's label, or None when nothing matches."""
    text = str(label or '').strip()
    if not text:
        return None
    if text in FIXED_CATEGORIES:
        return text
    if text.casefold() in _SMART_KEY_TO_LABEL:
        return _SMART_KEY_TO_LABEL[text.casefold()]
    return _category_hits(text)


def guess_category(term: str) -> str:
    """A label-free term's category from its own words (``…城`` → 地点); ``其他`` otherwise."""
    from .smart_glossary import infer_category
    return _SMART_KEY_TO_LABEL.get(infer_category(term), '其他')


_LABEL_WORDS = frozenset(word.casefold() for words in _CATEGORY_KEYWORDS.values() for word in words)


def _is_pure_label(text: str) -> bool:
    """``角色`` / ``主要角色`` / ``Boss 一览`` yes; ``火焰技能`` (a name containing a keyword) no."""
    text = _clean(text).casefold().replace(' ', '')
    if not text:
        return False
    if text in _LABEL_WORDS or text in {c.casefold() for c in FIXED_CATEGORIES}:
        return True
    core = re.sub(r'^(主要|常见|重要|相关|核心|可玩|可操作|游戏|全部|部分)', '', text)
    core = re.sub(r'(列表|一览|图鉴|名称|名单|名|类|们|篇|表)$', '', core)
    return bool(core) and (core in _LABEL_WORDS or core in {c.casefold() for c in FIXED_CATEGORIES})


def looks_like_ai_answer(text: str) -> bool:
    """True when the text uses headings, bullets, Markdown tables or ``分类：甲、乙`` lines."""
    for raw in str(text or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        if _HEADING_MD.match(line) and not line.startswith('#!'):
            return True
        if line.startswith('|') and line.count('|') >= 2:
            return True
        if _HEADING_BRACKET.match(line) or _HEADING_BOLD.match(line):
            return True
        if re.match(r'^[-*•·●]\s+\S', line):
            return True
        match = _INLINE_LIST.match(line)
        if match and _is_pure_label(match.group(1)):
            return True
        if _HEADING_COLON.match(line) and _is_pure_label(line[:-1]):
            return True
    return False


def _clean(text: str) -> str:
    return _MD_MARKS.sub('', str(text or '')).strip().strip('"“”「」『』').strip()


def _is_prose(text: str) -> bool:
    low = text.casefold()
    if _URL.search(text):
        return True
    if any(low.startswith(prefix) for prefix in _PROSE_PREFIXES):
        return True
    if len(text) > _NAME_MAX:
        return True
    if _SENTENCE_END.search(text):
        return True
    return False


def _valid_name(name: str) -> bool:
    if not name or len(name) > _NAME_MAX:
        return False
    if _URL.search(name) or re.fullmatch(r'[-—_=*#.·•\s]+', name):
        return False
    if re.search(r'[。！？]', name):
        return False
    # A name rarely has more than four space-separated words; more is a sentence.
    return len(name.split()) <= 4


def _aliases_from(text: str) -> list[str]:
    text = re.sub(r'^(?:' + '|'.join(_ALIAS_MARKERS) + r')(?:或常见错写|或错写|或误听)?\s*[:：]?\s*', '', text.strip())
    return [_clean(part) for part in _SPLIT_ALIASES.split(text) if _clean(part)]


def _split_item(item: str) -> tuple[str, list[str]]:
    """``甲（又名乙；cv 某某）：主角`` → ("甲", ["乙"]). Notes after the name are dropped."""
    item = _clean(item)
    aliases: list[str] = []
    # Marked alias segments anywhere: 误听：乙、丙 / （别名：乙）
    for marker in _ALIAS_MARKERS:
        for match in re.finditer(re.escape(marker) + r'[^:：]{0,6}[:：]\s*([^（）()\[\]【】；;。]+)', item):
            aliases.extend(_aliases_from(match.group(1)))
    name = item
    bracket = re.search(r'[（(]([^）)]*)[）)]', name)
    if bracket:
        inner = bracket.group(1).strip()
        if any(inner.startswith(marker) for marker in _ALIAS_MARKERS):
            aliases.extend(_aliases_from(inner))
        name = name[:bracket.start()]
    for separator in ('：', ':', ' - ', ' – ', ' — ', '——', '｜', ' | ', '\t'):
        if separator in name:
            name = name.split(separator, 1)[0]
    name = _clean(name)
    if ' / ' in name or '／' in name:
        parts = [_clean(part) for part in re.split(r'\s*[/／]\s*', name) if _clean(part)]
        if parts:
            name, aliases = parts[0], aliases + parts[1:]
    seen = set()
    unique = []
    for alias in aliases:
        if alias and alias != name and alias.casefold() not in seen and _valid_name(alias):
            seen.add(alias.casefold())
            unique.append(alias)
    return name, unique


def _records(name, aliases, category, pending, label, line_number, raw):
    base = {'category': category, 'line': line_number, 'raw': raw}
    if pending:
        base.update(category_pending=True, category_label=label)
    rows = [dict(base, **{'from': name, 'to': name})]
    rows.extend(dict(base, **{'from': alias, 'to': name}) for alias in aliases)
    return rows


def _table_cells(line: str) -> list[str]:
    body = line.strip()
    if body.startswith('|'):
        body = body[1:]
    if body.endswith('|'):
        body = body[:-1]
    return [_clean(cell) for cell in body.split('|')]


def _column_roles(cells: list[str]) -> list[str] | None:
    from .term_import_files import header_roles
    return header_roles(cells)


def _guess_roles(cells: list[str]) -> list[str]:
    if len(cells) >= 3:
        return ['term', 'category', 'aliases'] + ['ignore'] * (len(cells) - 3)
    if len(cells) == 2:
        return ['term', 'category' if map_category(cells[1]) and len(cells[1]) <= 8 else 'aliases']
    return ['term']


def parse_ai_term_text(text: str) -> list[dict]:
    """Records for the import preview; never writes anything."""
    records: list[dict] = []
    section_label = ''          # the AI's own heading text
    section_category = None     # mapped fixed category, or None
    table_roles: list[str] | None = None
    tab_roles: list[str] | None = None
    in_fence = False

    def emit(name, aliases, line_number, raw, label=None):
        if not _valid_name(name):
            return
        own_label = label if label is not None else section_label
        own_mapped = map_category(label) if label is not None else section_category
        if own_label and own_mapped:
            category, pending = own_mapped, False
        elif own_label:
            category, pending = '其他', True
        else:
            category, pending = guess_category(name), False
        records.extend(_records(name, aliases, category, pending, own_label, line_number, raw))

    def emit_pasted(body, line_number, raw):
        """``古龙 → 骨龙`` / ``米亚=蜜雅`` / ``星海, 星孩`` / ``甲、乙``: read as the batch paste reads them."""
        from .term_batch import parse_term_paste_line
        for row in parse_term_paste_line(body):
            if row.get('parse_error') or not (_valid_name(row['to']) and _valid_name(row['from'])):
                continue
            row.update(line=line_number, raw=raw)
            # A category cell on the line itself (``银翼, 角色, 银一``) wins; otherwise ``emit``'s rules.
            if row.get('category', '其他') == '其他':
                if section_label and section_category:
                    row['category'] = section_category
                elif section_label:
                    row.update(category_pending=True, category_label=section_label)
                else:
                    row['category'] = guess_category(row['to'])
            records.append(row)

    for line_number, raw_line in enumerate(str(text or '').splitlines(), 1):
        line = raw_line.strip()
        if line.startswith('```') or line.startswith('~~~'):
            in_fence = not in_fence
            continue
        if not line or line.casefold() in {'tsv', 'csv', 'markdown'}:
            continue
        if re.fullmatch(r'[-—_=*·•]{3,}', line):
            continue

        # Markdown table
        if line.startswith('|') and line.count('|') >= 2:
            if _TABLE_SEPARATOR.match(line):
                continue
            cells = _table_cells(line)
            if table_roles is None:
                roles = _column_roles(cells)
                if roles is not None:
                    table_roles = roles
                    continue
                table_roles = _guess_roles(cells)
            _emit_row(cells, table_roles, line_number, raw_line, emit)
            continue
        table_roles = None

        # Tab table
        if '\t' in raw_line.strip(' \r'):
            cells = [_clean(cell) for cell in raw_line.strip(' \r').split('\t')]
            roles = _column_roles(cells)
            if roles is not None:
                tab_roles = roles
                continue
            _emit_row(cells, tab_roles or _guess_roles(cells), line_number, raw_line, emit)
            continue

        # Arrow mapping: 错写 → 标准词
        if re.search(r'→|->|=>', line) and not _BULLET.match(line):
            from .glossary_input import parse_term_line
            parsed = parse_term_line(line, mapping_mode=True)
            if not parsed.get('parse_error') and _valid_name(parsed['to']):
                category = section_category or ('其他' if section_label else guess_category(parsed['to']))
                row = {'from': parsed['from'], 'to': parsed['to'], 'category': category,
                       'line': line_number, 'raw': raw_line}
                if section_label and not section_category:
                    row.update(category_pending=True, category_label=section_label)
                records.append(row)
            continue

        # Headings set the category for what follows
        heading = None
        for pattern in (_HEADING_MD, _HEADING_BRACKET, _HEADING_BOLD):
            match = pattern.match(line)
            if match:
                heading = _clean(match.group(1))
                break
        if heading is None:
            match = _HEADING_COLON.match(line)
            if match:
                heading = _clean(match.group(1))
        if heading is None:
            match = _HEADING_NUMBERED.match(line)
            if match and _is_pure_label(match.group(1)):
                heading = _clean(match.group(1))
        if heading is not None:
            heading = re.sub(r'^[\d一二三四五六七八九十]+[、.．]\s*', '', heading)
            heading = re.sub(r'[（(]\s*\d+\s*[)）]$', '', heading).strip()
            mapped = map_category(heading)
            title_like = (len(heading) > 8 or '《' in heading
                          or re.search(r'术语|词表|名词|列表|清单|glossary|terms', heading, re.I))
            if mapped and not (title_like and not _is_pure_label(heading) and len(heading) > 12):
                section_label, section_category = heading, mapped
            elif title_like:
                # The answer's title (《某游戏》术语表): no category for what follows.
                section_label, section_category = '', None
            else:
                section_label, section_category = heading, None
            continue

        bullet = _BULLET.match(line)
        body = _clean(bullet.group(1)) if bullet else _clean(line)

        # 角色：甲、乙、丙  (a category label followed by a list)
        match = _INLINE_LIST.match(body)
        if match and _is_pure_label(match.group(1)):
            label = _clean(match.group(1))
            for part in _SPLIT_LIST.split(match.group(2)):
                name, aliases = _split_item(part)
                emit(name, aliases, line_number, raw_line, label=label)
            continue

        if not bullet and _is_prose(body):
            continue
        name, aliases = _split_item(body)
        if not bullet and (len(name) > 20 or _is_prose(name)):
            continue
        # 2026-12-10: ``- 古龙 → 骨龙`` / ``- 星海, 星孩`` were one term named after the whole line.
        if _PASTE_FORM.search(body) and not _NOTE_FORM.search(body) and not _URL.search(body):
            emit_pasted(body, line_number, raw_line)
            continue
        emit(name, aliases, line_number, raw_line)
    return records


def _emit_row(cells, roles, line_number, raw, emit):
    term_at = roles.index('term') if 'term' in roles else 0
    name = cells[term_at] if term_at < len(cells) else ''
    if not name:
        return
    label = next((cells[i] for i, role in enumerate(roles) if role == 'category' and i < len(cells) and cells[i]), None)
    aliases: list[str] = []
    for index, role in enumerate(roles):
        if role == 'aliases' and index < len(cells):
            aliases.extend(_aliases_from(cells[index]))
    name, extra = _split_item(name)
    aliases = [alias for alias in dict.fromkeys(extra + aliases) if alias != name and _valid_name(alias)]
    emit(name, aliases, line_number, raw, label=label)


def category_summary(records: list[dict]) -> dict[str, int]:
    """Counts per category of the canonical rows (aliases excluded)."""
    counts: dict[str, int] = {}
    for row in records:
        if row.get('from') == row.get('to'):
            counts[row.get('category', '其他')] = counts.get(row.get('category', '其他'), 0) + 1
    return counts


def build_web_ai_prompt(game_name: str) -> str:
    """The prompt users paste into ChatGPT / Gemini web chat for a new game's glossary."""
    name = str(game_name or '').strip() or '这款游戏'
    categories = '、'.join(FIXED_CATEGORIES)
    return (
        f'请为游戏《{name}》整理一份「中文语音识别（ASR）字幕纠错用」的专有名词表。\n\n'
        '要求：\n'
        '1. 先联网搜索或用深度研究查官方网站、官方公告、Wiki 与玩家社区，按当前最新版本整理；'
        '不确定的名称不要写，也不要编造。\n'
        f'2. 每个词只能归入这 11 类之一：{categories}。\n'
        '3. 优先收录：角色、Boss、地点、阵营、技能、道具、玩家常说的简称和黑话。\n'
        '4. 最重要的一列：每个专名在中文语音识别里**常被听错或写错的样子**——同音字、近音字、'
        '简繁混写、英文名的中文音译、玩家口语简称。想不到就留空，不要凑数。\n'
        '5. 只输出一个 Tab 分隔的表格（TSV），不要 Markdown、不要代码块、不要开头结尾的说明。'
        '第一行固定为：\n'
        '标准词\t分类\t常见误听或错写\n'
        '6. 同一格有多个误听写法时用 | 分隔；没有就留空。\n\n'
        '格式示意（不是真实词条）：\n'
        '某角色名\t角色\t误听写法一|误听写法二\n'
    )
