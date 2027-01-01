"""Text boundaries shared by segmentation, timeline alignment and cue cleanup.

These predicates need no grouping transport or timing implementation.
"""
import re
import warnings

from ..recognition.run_context import get_runtime_context
from .segmentation_profiles import current_profile as _current_language_profile
from .text_rules import BOUNDARY_COHESION_TERMS, clean_subtitle_text, content_exact


SEMANTIC_RESTART_MARKERS = ("但是", "不过", "所以", "然后", "结果")

NOW_RESTART_LEFT_SUFFIXES = (
    "不要紧", "没关系", "结束了", "够了", "可以", "没事", "完了", "算了",
    "的话",
)


def semantic_restart_boundary_offsets(text):
    """识别口语中第二个独立重点的开头，避免两个判断挤在同一条。"""
    from twobyteasr.subtitle_rules.language_rules import is_japanese, japanese_strong_breaks
    if is_japanese():
        # 日语：句末助词后、感叹词/连词前、MOSS 停顿处（文节分析给出）。
        return japanese_strong_breaks(text)
    source = content_exact(text)
    if len(source) < 10:
        return set()
    offsets = set()
    forbidden = lexical_forbidden_boundary_offsets(source)

    # 完整问句尾应作为新的口语节拍，不能切成“……有｜感觉吗”。
    # 仅处理左侧已有完整陈述的“有感觉吗”，短句“哎有感觉吗”保持整条。
    start = source.find("有感觉吗", 1)
    while start >= 0:
        if start >= 6 and start not in forbidden:
            offsets.add(start)
        start = source.find("有感觉吗", start + 1)

    # 直播倒计时承诺是一个不可拆的操作：“十秒内不上舰”。前后若还有
    # 独立成分，就在整段短语外侧换句，而不是从“十秒｜内不上舰”中间劈开。
    for phrase in ("十秒内不上舰", "十秒内不上剑", "十秒内不上线"):
        start = source.find(phrase)
        while start >= 0:
            end = start + len(phrase)
            if start >= 5 and start not in forbidden:
                offsets.add(start)
            if len(source) - end >= 4 and end not in forbidden:
                offsets.add(end)
            start = source.find(phrase, start + 1)
    # 开场口语“好，来”本身就是一个独立节拍，不能和后面的完整判断挤成一条。
    if source.startswith("好来") and len(source) >= 10 and 2 not in forbidden:
        offsets.add(2)

    # “能不能……，给我们……”是两个清晰重点：前半是判断，后半是期望结果。
    # 只在左侧已有完整谓语证据时使用，避免把普通“给我们”机械切开。
    start = source.find("给我们", 1)
    while start >= 0:
        left = source[:start]
        if (
            start >= 8
            and len(source) - start >= 6
            and any(marker in left for marker in ("能不能", "发点力", "希望", "争取"))
            and start not in forbidden
        ):
            offsets.add(start)
        start = source.find("给我们", start + 1)
    for marker in SEMANTIC_RESTART_MARKERS:
        start = source.find(marker, 1)
        while start >= 0:
            if (
                start >= 6
                and len(source) - start >= 5
                and start not in forbidden
            ):
                offsets.add(start)
            start = source.find(marker, start + 1)
    start = source.find("现在", 1)
    while start >= 0:
        left = source[:start]
        if (
            start >= 6
            and len(source) - start >= 5
            and left.endswith(NOW_RESTART_LEFT_SUFFIXES)
            and start not in forbidden
        ):
            offsets.add(start)
        start = source.find("现在", start + 1)
    start = source.find("的话", 1)
    while start >= 0:
        boundary = start + len("的话")
        if (
            boundary >= 4
            and len(source) - boundary >= 4
            and boundary not in forbidden
        ):
            offsets.add(boundary)
        start = source.find("的话", start + 1)
    # “还没到保底，我就……”前后是两个完整重点。比起停在“抽到｜了”，
    # 应优先在主语“我就”前换句。
    start = source.find("我就", 1)
    while start >= 0:
        left_window = source[max(0, start - 12) : start]
        if (
            start >= 6
            and len(source) - start >= 4
            and any(
                marker in left_window
                for marker in ("还没", "终于", "结果", "居然", "没想到")
            )
            and start not in forbidden
        ):
            offsets.add(start)
        start = source.find("我就", start + 1)
    return offsets


def lexical_boundary_terms():
    from subtitle_core import active_canonical_replacements, active_profile_terms
    runtime_context = get_runtime_context()
    terms = {
        content_exact(term)
        for term in BOUNDARY_COHESION_TERMS
        if content_exact(term)
    }
    terms.update(
        content_exact(value)
        for pair in active_canonical_replacements()
        for value in pair
        if content_exact(value)
    )
    terms.update(
        content_exact(term)
        for term in runtime_context.discovered_terms
        if content_exact(term)
    )
    if runtime_context.enable_domain_terms:
        terms.update(content_exact(term) for term in active_profile_terms())
        from ..glossary.terminology import runtime_snapshot
        for library in runtime_snapshot().libraries:
            for entry in library.terms:
                terms.update(content_exact(x) for x in (entry.canonical, *entry.aliases) if content_exact(x))
    # Terms of one length by their text: a set has another order at each start, and these terms are
    # part of the request, so a batch that was sent again was another question.
    return sorted((term for term in terms if len(term) >= 2), key=lambda term: (-len(term), term))


def lexical_forbidden_boundary_offsets(text):
    source = content_exact(text)
    forbidden = set()
    for start,end,_ in structural_cohesion_spans(text):
        forbidden.update(range(start+1,end))
    for term in lexical_boundary_terms():
        start = source.find(term)
        while start >= 0:
            forbidden.update(range(start + 1, start + len(term)))
            start = source.find(term, start + 1)
    return forbidden


def chinese_word_spans(source_text):
    """用通用中文分词得到词级跨度；失败则退回单字跨度。

    日语任务改用文节近似（内容词连同其后的平假名），jieba 会把去掉假名后的
    日文汉字误分成中文词（「天才」被切成「…当天|才」）。
    """
    source = str(source_text or "")
    if not source:
        return []
    from twobyteasr.subtitle_rules.language_rules import is_japanese, japanese_phrase_spans
    if is_japanese():
        return japanese_phrase_spans(source)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message=r"pkg_resources is deprecated as an API.*",
                category=UserWarning,
            )
            import jieba

        words = [word for word in jieba.lcut(source) if word]
    except Exception:
        words = list(source)
    spans = []
    cursor = 0
    for word in words:
        if not word:
            continue
        if source.startswith(word, cursor):
            start = cursor
            end = cursor + len(word)
        else:
            found = source.find(word, cursor)
            if found < 0:
                if cursor >= len(source):
                    break
                start = cursor
                end = cursor + 1
                word = source[start:end]
            else:
                while cursor < found:
                    spans.append((cursor, cursor + 1, source[cursor]))
                    cursor += 1
                start = found
                end = found + len(word)
        spans.append((start, end, word))
        cursor = end
    while cursor < len(source):
        spans.append((cursor, cursor + 1, source[cursor]))
        cursor += 1
    # 通用数量结构：300万 / 67万 / 5000万 不能从数字和量级中间切断。
    number_units = set("万亿千百元块倍")
    merged = []
    index = 0
    while index < len(spans):
        start, end, word = spans[index]
        if word and all(char.isdigit() for char in word):
            cursor = index + 1
            while cursor < len(spans) and spans[cursor][2] in number_units:
                end = spans[cursor][1]
                word = source[start:end]
                cursor += 1
            merged.append((start, end, word))
            index = cursor
            continue
        merged.append((start, end, word))
        index += 1
    return merged


def structural_cohesion_spans(source_text):
    """Deterministic spans that generic tokenizers commonly split badly."""
    source = content_exact(source_text)
    spans = []
    patterns = (
        re.compile(r"(?:今天是|日期是|时间是)?\d{4}年\d{1,2}月\d{1,2}日"),
        re.compile(r"[\u3400-\u9fff]{2}嘉年华"),
        re.compile(r"剧情线"),
        re.compile(r"的时候|能不能|可不可以|会不会|是不是|有没有"),
        re.compile(r"(?:百分之)?[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二两三四五六七八九]+)?(?:张|卡|局|秒|分|元|颗)?"),
        re.compile(r"\d+(?:\.\d+)*(?:%|张|卡|局|秒|分|元|颗)?"),
        re.compile(r"为主题"),
        # 常见趋向/尝试补语是一个完整口语动作，禁止切成“看｜一下”。
        re.compile(r"[\u3400-\u9fff]一下"),
        re.compile(r"有感觉吗"),
        re.compile(r"十秒内不上[舰剑线]"),
        re.compile(r"10\s*9\s*8"),
    )
    # 2026-11-22 (user, 1 h stream): 87249，8724987249 read as one number
    # once the comma was dropped, so the 15-character line had no legal cut.
    # Chinese sentence marks always separate; 1,000 and 3.14 (ASCII) do not.
    separators = set()
    count = 0
    for char in str(source_text):
        if content_exact(char):
            count += 1
        elif char in '，。、；：！？' and count:
            separators.add(count)
    for pattern in patterns:
        for match in pattern.finditer(source):
            edges = [match.start(), *sorted(x for x in separators if match.start() < x < match.end()), match.end()]
            for low, high in zip(edges, edges[1:]):
                if high - low > 1 or len(edges) == 2:
                    spans.append((low, high, source[low:high]))
    return spans


def boundary_word_spans(source_text):
    return chinese_word_spans(source_text) + structural_cohesion_spans(source_text)

AWKWARD_BOUNDARY_LEFT_SUFFIXES = (
    "这", "那", "他", "我们", "你们", "他们", "而", "且",
    "因为", "所以", "然后", "但是", "如果", "或者", "可能",
    "要", "再", "把", "给", "让", "跟", "和", "与", "从", "向",
    "得", "能", "想", "觉得", "感觉", "准备", "上我们的",
    "应该", "还是", "估计",
    "还",
    # 未完成的指量/修饰尾巴：后接中心语时应并到同一条或改切点。
    "一个", "这个", "那个", "哪个", "什么", "哪种", "这种", "那种",
    "有点", "有些",
)


AWKWARD_BOUNDARY_RIGHT_PREFIXES = ("的话", "了吗", "呢", "吧", "嘛", "的")


# 短“我的/他的”必算坏切；更长的“…的｜短中心语”由 hanging-attribute 合并处理。
AWKWARD_SHORT_DE_LEFT_MAX_CHARS = 3


HANGING_ATTRIBUTE_LEFT_ENDINGS = (
    "的", "地", "得",
    "一个", "这个", "那个", "哪个", "什么", "哪种", "这种", "那种",
    "有点", "有些",
)


# 右句若像新分句主语/连接，不强行并回。
HANGING_ATTRIBUTE_RIGHT_BLOCK_PREFIXES = (
    "我", "你", "他", "她", "它", "咱", "您",
    "但是", "因为", "所以", "然后", "如果", "其实", "就是", "不是",
    "怎么", "为什么", "那我", "那你", "他可能", "我们再",
)


SHORT_COMPLETION_RIGHT_MAX_CHARS = 6


LEXICAL_LE_PREFIXES = ("了解", "了不起", "了断", "了得", "了结", "了然")


def left_has_hanging_attribute(left_text):
    left = content_exact(left_text)
    if not left:
        return False
    return any(left.endswith(ending) for ending in HANGING_ATTRIBUTE_LEFT_ENDINGS)


def right_is_short_completion(right_text):
    right = content_exact(right_text)
    if not right or len(right) > SHORT_COMPLETION_RIGHT_MAX_CHARS:
        return False
    if right.startswith(HANGING_ATTRIBUTE_RIGHT_BLOCK_PREFIXES):
        # “我”开头的短反应（我靠/我去）可并；真正新分句通常更长。
        if len(right) >= 4:
            return False
    # 新动作/谓语开头通常是下一句，不是“的/一个”后的中心语。
    verbish_starts = (
        "买", "看", "去", "来", "说", "讲", "问", "是", "有", "要", "选",
        "打", "开", "用", "给", "把", "让", "做", "搞", "弄", "走", "跑",
        "进", "出", "开始", "准备", "直接", "先", "再", "又", "也", "都",
        "别", "不", "没", "请", "帮", "试", "玩", "抽", "拍", "卖", "花",
    )
    if right.startswith(verbish_starts) and not right.startswith(("一个", "这个", "那个")):
        return False
    return True


def should_merge_hanging_attribute(left_text, right_text, soft_max=None):
    """未完成定语/指量 + 短中心语：优先合成一句，允许略超常规 12 字。"""
    if soft_max is None:
        soft_max = _current_language_profile().hard_max
    left = content_exact(left_text)
    right = content_exact(right_text)
    if not left_has_hanging_attribute(left) or not right_is_short_completion(right):
        return False
    return len(left) + len(right) <= int(soft_max)


def starts_with_dependent_le(text):
    """识别不能独立挂在下一条开头的完成助词“了”，排除“了解”等实词。"""
    right = content_exact(text)
    return right.startswith("了") and not right.startswith(LEXICAL_LE_PREFIXES)


def inside_repeat_run(text, offset):
    """``offset`` separates two identical adjacent Chinese units (1-4 chars)."""
    source = content_exact(text)
    for size in (1, 2, 3, 4):
        left, right = source[max(0, offset - size):offset], source[offset:offset + size]
        if len(left) == size and left == right and all("一" <= char <= "鿿" for char in left):
            return True
    return False


# Characters a Japanese line never starts with (long vowel mark, small kana).
_NO_LINE_START = set("ーぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶ")


def bad_line_start(text, offset):
    """True when the content character at ``offset`` may not begin a line."""
    source = content_exact(text)
    return 0 <= offset < len(source) and source[offset] in _NO_LINE_START


def _kana_script(char):
    if "ァ" <= char <= "ヺ" or char == "ー":
        return "katakana"
    if "ぁ" <= char <= "ゖ":
        return "hiragana"
    return "kanji" if "一" <= char <= "鿿" else ""


def script_change_boundary(text, offset):
    """Katakana / hiragana / kanji change at ``offset`` (クサミ|これ): a likely word edge."""
    source = content_exact(text)
    if not 0 < offset < len(source):
        return False
    left, right = _kana_script(source[offset - 1]), _kana_script(source[offset])
    return bool(left and right and left != right)


def semantically_awkward_boundary(text, offset):
    source = content_exact(text)
    left = source[:offset]
    right = source[offset:]
    short_de_left = left.endswith("的") and len(left) <= AWKWARD_SHORT_DE_LEFT_MAX_CHARS
    return (
        left.endswith(AWKWARD_BOUNDARY_LEFT_SUFFIXES)
        or short_de_left
        or right.startswith(AWKWARD_BOUNDARY_RIGHT_PREFIXES)
        or starts_with_dependent_le(right)
    )


def snap_boundaries_away_from_word_interiors(text, boundaries, blocked=None):
    """把落在通用词内部的断点挪到词前/词后；真实硬边界可进 blocked 保留。"""
    blocked = {int(value) for value in (blocked or ())}
    source = content_exact(clean_subtitle_text(text))
    if not source:
        return sorted({int(value) for value in boundaries if int(value) > 0})
    try:
        offsets = sorted({int(value) for value in boundaries if int(value) > 0})
    except (TypeError, ValueError):
        return list(boundaries)
    spans = [
        (start, end, word)
        for start, end, word in chinese_word_spans(source)
        if end - start >= 2
    ]
    if not spans:
        return offsets

    def covering(boundary):
        for start, end, word in spans:
            if start < boundary < end:
                return start, end, word
        return None

    snapped = set()
    for boundary in offsets:
        if boundary >= len(source):
            snapped.add(len(source))
            continue
        if boundary in blocked:
            snapped.add(boundary)
            continue
        hit = covering(boundary)
        if hit is None:
            snapped.add(boundary)
            continue
        start, end, _word = hit
        candidates = []
        for target in (start, end):
            if target <= 0 or target >= len(source):
                continue
            # 优先完整落到词尾，避免再次造出词首残片。
            score = abs(target - boundary) + (0 if target == end else 0.75)
            candidates.append((score, target))
        if not candidates:
            continue
        candidates.sort()
        snapped.add(candidates[0][1])
    if offsets and offsets[-1] >= len(source):
        snapped.add(len(source))
    return sorted(snapped)


def segmenter_forbidden_boundary_offsets(text):
    """返回落在通用分词词内部的偏移（词中禁切）。"""
    source = content_exact(clean_subtitle_text(text))
    forbidden = set()
    for start, end, word in chinese_word_spans(source):
        if end - start < 2:
            continue
        forbidden.update(range(start + 1, end))
    return forbidden
