"""One source index and quality gate for Chinese grouping and local repairs.

Offsets are content_exact Unicode code points. Raw characters are never
normalized or discarded. Request windows, retry windows and subtitles slice
this same map, including punctuation, combining marks and emoji.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import copy
import math
import re

from .grouping_syntax import (
    INDEPENDENT_RESPONSES, PERSONAL_PRONOUNS, repeated_units, syntax_boundary_evidence,
)
from .text_rules import content_exact, content_only, display_length
from .word_tags import pos_tags


def _dictionary_identity():
    import hashlib
    import jieba
    with jieba.get_dict_file() as dictionary:
        digest = hashlib.sha256(dictionary.read()).hexdigest()
    return dict(name='jieba', version=jieba.__version__, dictionary_sha256=digest)


from functools import lru_cache
_dictionary_identity = lru_cache(maxsize=1)(_dictionary_identity)

# Also the cache identity of sentence_heads.py and boundary_refine.py: raise it when their rules change.
QUALITY_VERSION = "grouping-quality-v19-whole-lines"
CLOCK_RULE = "owned-edges-v1"
MAI_GROUPING_VERSION = "mai-chinese-acoustic-seams-v2"

_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-'’.][A-Za-z0-9]+)*")
_FIXED_PHRASE = re.compile(r"二[选選]一")


def latin_article_edges(index):
    """Keep English articles with their words inside a CJK transcript.

    A standalone capital A often names a controller button or map position.
    A terminal mark or line break also ends the dependency.
    """
    from bisect import bisect_left

    edges = set()
    for match in re.finditer(r"(?<![A-Za-z0-9_'’.-])(?:a|[Aa]n|[Tt]he)[ \t　]+(?=[A-Za-z])", index.text):
        at = bisect_left(index.raw_edges, match.end())
        if at < len(index.raw_edges) and index.raw_edges[at] == match.end():
            edges.add(at)
    return edges


def immutable_lexical_edges(index):
    """Map raw word interiors onto the same offsets the model returns."""
    from bisect import bisect_right, bisect_left

    unsafe = latin_article_edges(index)
    for pattern in (_LATIN_WORD, _FIXED_PHRASE):
        for match in pattern.finditer(index.text):
            unsafe.update(range(bisect_right(index.raw_edges, match.start()),
                                bisect_left(index.raw_edges, match.end())))
    return unsafe
MODAL_WORDS = frozenset({'可以', '能', '能够', '会', '要', '应该', '应当', '得'})
MEASURE_CHARS = frozenset('个条位张块枚轮只次本部件项份台名届种套款把支首段句集期页步回')
AGENT_SUFFIXES = frozenset({'人', '者', '员', '们', '家'})
SUBJECT_MARKERS = frozenset({'是', '就是', '也是', '会', '能', '可以', '要'})
LOCALIZERS = frozenset({'上', '下', '上的', '下的', '后', '里', '中', '内', '时', '之后', '以后', '里面', '之前', '以前'})
DEMONSTRATIVE_OBJECTS = frozenset({'这个', '那个', '这里', '那里', '这边', '那边'})
CLAUSE_TAKING_VERBS = frozenset({'记得', '记住', '别忘了', '别忘', '忘了', '注意', '建议', '试着', '打算'})
STANDALONE_RESPONSES = frozenset({'对撞', '不急', '等一下', '没错', '明白', '知道了', '好的', '对的', '是的', '好吧', '可以的'})


@dataclass(frozen=True)
class SourceIndex:
    text: str
    content: str
    raw_edges: tuple[int, ...]

    @classmethod
    def build(cls, text):
        positions = [i for i, char in enumerate(text) if content_exact(char)]
        content = content_exact(text)
        # The Chinese quality rules also index lowercased lexical evidence.
        # Keep the local fallback if that evidence expands a source code point.
        if len(positions) != len(content) or (enabled() and len(content_only(text)) != len(content)):
            from .grouping_contract import GroupingContractError
            raise GroupingContractError("来源字符索引与长度口径不一致。", category="index_unit_mismatch")
        # Non-counting characters belong to the preceding content character.
        # A leading prefix belongs to the first piece.
        edges = (0, *positions[1:], len(text)) if positions else (0,)
        return cls(text, content, tuple(edges))

    def slice(self, start, end):
        return self.text[self.raw_edges[start]:self.raw_edges[end]]

    def pieces(self, boundaries):
        start = 0
        pieces = []
        for end in boundaries:
            pieces.append(self.slice(start, end))
            start = end
        return pieces


def enabled():
    from .language_rules import active_task_language
    return (active_task_language() or "zh").split("-")[0] in {"zh", "Chinese"}


def limits():
    try:
        from .segmentation_profiles import current_profile
    except ImportError:
        from ..recognition.pipeline_defaults import MAX_SUBTITLE_CHARS, MAX_SUBTITLE_SECONDS, MIN_SUBTITLE_SECONDS
        return MAX_SUBTITLE_CHARS, MAX_SUBTITLE_SECONDS, MIN_SUBTITLE_SECONDS
    profile = current_profile()
    return int(profile.hard_max), profile.max_seconds, profile.min_seconds


def mixed_chinese_length_cost(text, max_chars=None, english_max_chars=None):
    """Weighted Chinese length counting English words and spaces proportionally."""
    raw = str(text or "")
    content = content_exact(raw)
    if not re.search(r"[A-Za-z]", content):
        return len(content)
    if max_chars is None:
        max_chars = limits()[0]
    if english_max_chars is None:
        from .segmentation_profiles import profile_for
        english_max_chars = profile_for("en").hard_max
    stripped = raw.strip()
    words = [match.group() for match in _LATIN_WORD.finditer(stripped)]
    latin = sum(map(len, words))
    cjk = len(content) - sum(len(content_exact(word)) for word in words)
    spaces = sum(char.isspace() for char in stripped)
    return cjk + (latin + spaces) * float(max_chars) / float(english_max_chars)


# A marked breath may occur between a preposition and its object. Evaluate
# the neighbouring words even when pause_edges cleared a POS warning.
def long_relative_clause(quality, left, edge, right):
    """An over-limit passive relative with a short, self-contained nominal head."""
    text = quality.index.content
    return (quality.length_cost(left, right) > quality.max_chars and edge-left >= 9
            and re.search(r"被.{2,6}所.{1,4}的$", text[left:edge]) is not None
            and re.fullmatch(r".{2,4}之.", text[edge:right]) is not None)


def mai_seam_damage(left, right, raw_left):
    """Recognize whole local phrases even when MAI supplies a pause on the seam."""
    if not left or not right or raw_left.rstrip().endswith(tuple("。！？；：.!?;:")):
        return ""
    if (left.endswith(("一", "异", "異")) and right.startswith(("环", "環")) and
            (re.search(r"(?:当做|当作|遊戲|游戏|玩|说|說)[一异異]$", left)
             or re.match(r"[环環](?:的|抽卡|新版本)", right))):
        return "game_title_split"
    if left.endswith(("当做", "当作")) and re.match(r"[一异異][环環]", right):
        return "verb_object_split"
    if left.endswith("相当于") and right.startswith("是"):
        return "comparison_copula_split"
    if (re.search(r"(?:我|你|他|她|它)(?:们)?(?:这|那)个$", left)
            and re.match(r"[零一二两三四五六七八九十0-9０-９]+共鸣", right)):
        return "demonstrative_without_head"
    if (re.search(r"(?:我|你|他|她|它)(?:们)?(?:抽了|抽到|抽出|出了|拿到|拿了)$", left)
            and re.match(r"[零〇一二两三四五六七八九十百0-9０-９]+[个张只把份次]", right)):
        return "verb_quantity_split"
    if re.search(r".{3,}(?:首先呢|(?:啊|呀|吧|啦)来)$", left):
        return "next_clause_opener_attached_left"
    return ""


def correction_seam(quality, left, edge, right):
    """Return (damage, strong alternative) for one proposed Chinese line break."""
    if edge in quality.required:
        return "", False
    text = quality.index.content
    before, after = text[left:edge], text[edge:right]
    if not before or not after:
        return "", False
    raw = quality.index.slice(left, edge).rstrip()
    if getattr(quality, "mai_pause_aware", False):
        damage = mai_seam_damage(text[max(0, edge-24):edge], text[edge:edge+16], raw)
        if damage:
            return damage, False
    if raw.endswith(tuple("，。！？；：,!?;:")):
        return "", True
    if before.endswith("的") and not after.startswith(("是", "都", "话")) and not long_relative_clause(quality, left, edge, right):
        from .ai_boundary_policy import _token_maps
        if (_token_maps(quality)[1].get(edge, {}).get("pos", "").startswith(("n", "a"))
                or _token_maps(quality)[1].get(edge, {}).get("pos") == "d" and not after.startswith(("也", "就", "还"))):
            return "modifier_without_head", False
    if edge not in quality.pause_edges:
        from .ai_boundary_policy import _token_maps
        ends, starts = _token_maps(quality)
        head = starts.get(edge, {})
        if after.startswith(("上的", "下的")) or (head.get("text") in ("上", "下") and head["pos"] == "f"):
            return "localizer_opener", False
        if (before.endswith(("一定", "肯定", "必定", "必然")) and after.startswith(tuple(MODAL_WORDS))
                or before.endswith(("足够", "十分", "非常")) and head.get("pos", "").startswith(("v", "a"))):
            return "stranded_adverb", False
        if (ends.get(edge, {}).get("text") in CLAUSE_TAKING_VERBS
                and head.get("pos", "").startswith(("p", "v", "d", "r"))):
            return "clause_taking_verb", False
        if ends.get(edge, {}).get("text") == "来" and (
                head.get("pos", "").startswith("v") or re.search(r"(?:靠|用|借助|通过).{1,8}来$", before)):
            return "purpose_verb_split", False
    if before.endswith(("也", "就", "还", "都")) and after.startswith(("是", "不是", "只是", "会", "要")):
        return "stranded_adverb", False
    if before.endswith(("整个", "每个", "那种", "这种", "那些", "这些", "这个", "那个")):
        if after.startswith(("是", "就", "这", "那", "一套", "一个")) or edge-2 in quality.pause_edges:
            return "stranded_determiner", False
    if (before.endswith(("只是", "不是", "就是")) and not before.endswith("是不是")
            and not after.startswith(("吗", "吧", "呢"))
            or before.endswith(("因为", "所以", "但是", "如果", "以及", "虽然", "而且"))):
        return "stranded_connective", False
    if (before.endswith(("在", "向", "把", "被", "从", "对于", "关于"))
            and not before.endswith(("现在", "存在", "所在", "实在", "自在", "方向", "一把"))
            and after.startswith(("这个", "那个", "这些", "那些", "自己", "一", "他", "她", "我", "你"))):
        return "stranded_preposition", False
    if (before.endswith(("可以", "必须", "应该", "能够"))
            and not after.startswith(("你", "我", "他", "她", "这", "那", "不过", "但", "然后", "所以"))
            and edge not in quality.pause_edges or
            before.endswith("会") and not before.endswith(("社会", "机会", "会议", "学会", "大会", "误会"))
            and after.startswith(("为", "去", "在", "对", "把", "被", "让", "有", "给", "感到", "继续"))):
        return "stranded_modal", False
    if re.search(r"被.{1,8}$", before) and re.match(r"所.{1,4}的", after):
        return "passive_predicate_split", False
    # Purpose compounds (…用 + noun) stay intact. An explicit breath
    # followed by 用 + a new action introduces a different clause.
    if (edge not in quality.pause_edges and re.search(r"的.{2,8}$", before)
            and (purpose := re.match(r".{0,2}用(?=.{2,6}$)", after))):
        from .ai_boundary_policy import _token_maps
        following = _token_maps(quality)[1].get(edge + purpose.end(), {})
        if following.get("pos", "").startswith("n"):
            return "compound_purpose_split", False
    # A reporting verb introduces a subordinate clause. In particular an
    # unknown subject and 会 can be tokenized as a single proper noun.
    clause = (before.endswith(("保证", "在乎", "知道", "认为", "相信", "发现", "觉得", "确定"))
              and re.match(r".{1,5}(?:会|能|是|应该|可以|已经|不会)", after))
    topic = (before.endswith(("轮到", "的话")) or after.startswith(("现在", "目前", "就只是", "也不是", "却是", "已经"))
             or before.endswith("的是") and after.startswith(("我的", "你的", "他的", "她的", "我们的")))
    return "", bool(clause or topic or edge in quality.pause_edges
                    or long_relative_clause(quality, left, edge, right))


class BoundaryQuality:
    """Full-context lexical candidates, protected edges and local acceptance.

    Severe semantic violations are constraints. Length/timing preferences
    cannot buy a cut inside a word. An infeasible range remains readable and
    is returned with explicit review issues.
    """

    def __init__(self, text, *, units=(), required=(), pauses=None, max_chars=None,
                 max_seconds=None, min_seconds=None):
        from .segmentation import (boundary_word_spans, lexical_forbidden_boundary_offsets,
                                   semantically_awkward_boundary, lexical_boundary_terms)
        from .number_fidelity import numeric_unsafe_cut_offsets, numeric_spans
        self.index = SourceIndex.build(text)
        self.total = len(self.index.content)
        defaults = limits()
        self.max_chars = int(max_chars if max_chars is not None else defaults[0])
        from .segmentation_profiles import effective_profile, profile_for
        self.english_max_chars = profile_for("en").hard_max
        self.max_seconds = max_seconds if max_seconds is not None else defaults[1]
        profile = effective_profile("zh")
        self.intact_max = int(profile.intact_max) if self.max_chars == profile.hard_max else 0
        self.comfortable_cps = profile.comfortable_cps
        self._intact = {}
        self.name_interiors = set()          # seams inside names of this film (see names_in_film)
        self.min_seconds = min_seconds if min_seconds is not None else defaults[2]
        from ..recognition.pipeline_defaults import MIN_SUBTITLE_SECONDS
        self.display_floor = min(self.min_seconds, MIN_SUBTITLE_SECONDS)
        self.units = list(units)
        if self.units and len(self.units) != self.total:
            raise ValueError("时间单元和正文索引不一致。")
        self.required = {int(x) for x in required if 0 < x < self.total}
        self.pauses = dict(pauses or {})
        self.forbidden = set()
        self.restarts = set()
        self.awkward = set()
        self.protected_conflicts = set()
        self.stable_boundaries = set()
        self.confirmed_expressions = []
        self.soft_dependencies = set()
        self.subject_predicate_edges = set()
        self.semantic_required = set()
        self.independent_edges = set()
        self.source_ranges = set()
        self.source_edges = set()
        self.boundary_reasons = {edge: 'explicit_protected_boundary' for edge in self.required}
        self.estimated_ranges = []
        self.estimated_split_offsets = set()
        self.candidate_edges = set(self.required) | {self.total}
        self.syntax_reasons = {}
        self.syntax_spans = []
        self.tagged_tokens = []
        self.clause_edges = set()
        self.known_word_interiors = set()
        self.named_entity_interiors = set()
        self.named_component_interiors = set()
        self.inferred_word_interiors = set()
        self.explicit_word_interiors = set()
        self.pos_dependency_edges = set()
        completed_conditions = set()
        # Tokenize each protected turn separately. Concatenating overlapping
        # speakers must not manufacture a cross-speaker name or lexical word.
        start = 0
        for end in sorted(self.required | {self.total}):
            piece = self.index.slice(start, end)
            content = content_exact(piece)
            spans = boundary_word_spans(content)
            repeat_edges = set()
            self.candidate_edges.update(start+x for a,b,_ in spans for x in (a,b))
            local = set(lexical_forbidden_boundary_offsets(piece))
            self.explicit_word_interiors.update(start+x for x in local)
            has_numbers = bool(re.search(r"[0-9零〇一二两三四五六七八九十百千万亿]",piece))
            numeric_unsafe = numeric_unsafe_cut_offsets(piece) if has_numbers else set()
            local.update(numeric_unsafe)
            self.explicit_word_interiors.update(start+x for x in numeric_unsafe)
            import jieba
            for left, right, word in spans:
                local.update(range(left + 1, right))
                if jieba.dt.FREQ.get(word, 0):
                    self.known_word_interiors.update(start+x for x in range(left+1, right))
                else:
                    self.inferred_word_interiors.update(start+x for x in range(left+1, right))
            for repeat_start, repeat_end, unit in repeated_units(content):
                repeat_edges.update(range(repeat_start+len(unit), repeat_end, len(unit)))
                for unit_start in range(repeat_start, repeat_end, len(unit)):
                    local.update(range(unit_start+1, unit_start+len(unit)))
            removable_repeat_edges = {edge for edge in repeat_edges
                if start+edge not in self.known_word_interiors | self.explicit_word_interiors}
            local.difference_update(removable_repeat_edges)
            self.candidate_edges.update(start+edge for edge in repeat_edges)
            # Generic grammar units absent from a general-purpose word lexicon.
            patterns = (
                r"[这那哪每本此该](?:一|两|几|\d+)?[场个种次位条件项份台名届]",
                # 上一条/下一个/前两次: a direction-number-measure phrase.
                r"[上下前后](?:一|两|几|\d+)[次条个位张页集期步回段句行项轮]",
                r"[一二三四五六七八九十\d]+代[团队机车]",
                r"(?:总体|整体|总的|综合|一般|相对)(?:来说|来讲|而言)",
                r"[男女][团队]",
                r"[\u3400-\u9fff]得(?=[\u3400-\u9fff])",
                r"等于是",
                r"(?:足够|充分|非常|更加)(?:信任|相信|了解|理解|支持|尊重)",
                r"\d+(?:[.,]\d+)*(?:毫米|厘米|公里|千米|毫秒|分钟|小时|公斤|千克|千瓦|兆瓦|MB|GB|MHz|GHz|km|kg|ms|%|℃)",
            )
            strong_edges = set()
            for pattern in patterns:
                for match in re.finditer(pattern, content):
                    local.update(range(match.start() + 1, match.end()))
                    if pattern.startswith(("[上下前后]", "[这那哪每本此该]", "(?:总体")):
                        strong_edges.update(match.span())
                        self.restarts.add(start+match.start())
            from .language_rules import is_japanese
            if not is_japanese():
                # The Chinese tokenizer knows no kana: ありがとう and ラーメン are one word each. A longer run may be a sentence.
                for match in re.finditer(r"[ぁ-ゖー]+|[ァ-ヺー]+", content):
                    if len(match[0]) <= 8:
                        local.update(range(match.start() + 1, match.end()))
            # A lecture can concatenate several complete values (十八十九二十).
            # The generic noun regex sees one long numeral string. The numeric
            # fidelity parser knows which edges preserve the actual values.
            explicit_terms = set()
            for term in lexical_boundary_terms():
                for match in re.finditer(re.escape(term),content):
                    explicit_terms.update(range(match.start()+1,match.end()))
            for a,b in numeric_spans(piece):
                numeric_unsafe.update(range(len(content_exact(piece[:a]))+1,len(content_exact(piece[:b]))))
            local.update(numeric_unsafe)
            for match in re.finditer(r"[零〇一二两三四五六七八九十百千万亿点\d]+",content):
                for cut in range(match.start()+1,match.end()):
                    if cut not in numeric_unsafe and cut not in explicit_terms:
                        local.discard(cut)
            # A tokenizer can invent 下上 across 情况下 | 上一次. Productive
            # complete phrases outrank that overlapping generic token, while
            # explicit names and numeric evidence keep their protections.
            for cut in strong_edges-explicit_terms-numeric_unsafe:
                local.discard(cut)
            self.forbidden.update(start + x for x in local if 0 < x < end-start)
            local_index = SourceIndex.build(piece)
            self.awkward.update(start + x for x in range(1, end-start)
                if semantically_awkward_boundary(
                    local_index.slice(max(0,x-30), min(len(content),x+30)), min(x,30)))
            self.awkward.difference_update(start+x for x in strong_edges-explicit_terms-numeric_unsafe)
            # Connectives are protected as words by the tokenizer. Their
            # ownership is additionally evaluated in the entire clause.
            for match in re.finditer(r"虽然|但是|然而|不过|所以|因此|而且|结果", content):
                left, right = match.span()
                word = match.group()
                before, after = content[max(0, left-40):left], content[right:right+18]
                nominal_result = word == "结果" and bool(re.match(
                    r"显示|表明|是|为|如何|不错|很好|出来|公布|揭晓", after))
                result_clause = (word != "结果" or not nominal_result and (
                    re.search(r"本来|原本|以为|预计|没想到", before)
                    or re.match(r"[\u3400-\u9fff]{1,6}(?:这个|这家|却|又|反而|竟然|先|就)", after)))
                # Punctuation or a true turn/pause can complete an isolated
                # spoken connective. It is not automatically sent right.
                raw_word = local_index.slice(left, right)
                terminal = bool(re.search(r"[。！？!?]", raw_word))
                if result_clause and before and after and not terminal:
                    self.forbidden.add(start + right)
                    self.restarts.add(start + left)
                    paired = list(re.finditer(r"本来|原本|以为|预计|没想到",before))
                    independent_subject = re.match(r"[\u3400-\u9fff]{1,6}(?:这个|这家|却|又|反而|竟然|先|就)",after)
                    if word=="结果" and paired and independent_subject and len(before)-paired[-1].start() >= self.max_chars:
                        self.semantic_required.add(start+left)
            # POS supplies productive dependencies and person names, including
            # words absent from the task's glossary. A stranded 又/已经/都 is
            # still bad when it happens to be a legal character/word index.
            tagged = list(pos_tags(content))
            token_cursor = start
            for token in tagged:
                self.tagged_tokens.append(dict(start=token_cursor, end=token_cursor+len(token.word),
                                               text=token.word, pos=token.flag))
                token_cursor += len(token.word)
            position = 0
            for i, token in enumerate(tagged):
                word_start, word_end = position, position+len(token.word)
                position = word_end
                if token.flag.startswith("nr"):
                    name_interiors = set(range(start+word_start+1,start+word_end))
                    name_interiors.difference_update(start+edge for edge in removable_repeat_edges)
                    self.forbidden.update(name_interiors)
                    self.named_entity_interiors.update(name_interiors)
                if i+1 >= len(tagged):
                    continue
                following = tagged[i+1]
                terminal = bool(re.search(r"[。！？!?]",local_index.slice(word_start,word_end)))
                if (following.word in PERSONAL_PRONOUNS and token.flag.startswith('a')
                        and i+2 < len(tagged) and tagged[i+2].flag[0] in 'vdap'):
                    self.independent_edges.add(start+word_end)
                if (token.flag.startswith('a') and following.flag.startswith('n')
                        and i and tagged[i-1].flag == 'd'
                        and any(t.word in PERSONAL_PRONOUNS for t in tagged[max(0, i-4):i])):
                    self.independent_edges.add(start+word_end)
                if (token.flag.startswith('nr') and following.flag.startswith('nr')
                        and word_end not in removable_repeat_edges
                        and not re.search(r'[\s，,、。！？!?]',local_index.slice(word_start,word_end))):
                    self.forbidden.add(start+word_end)
                    self.named_entity_interiors.add(start+word_end)
                    self.named_component_interiors.update(range(start+word_start+1,
                        start+word_end+len(following.word)))
                dependent = (token.flag in {"d","p","c","ad"} and following.flag[0] in "vanrdmpb")
                # 2026-11-18 (兔白字幕教学 regressions). jieba tags a modal
                # after an adverb as a conjunction (也/d 可以/c).
                dependent = dependent or (token.flag == "d" and following.word in MODAL_WORDS)
                # Numeral/measure and its head noun (两个|快捷键, 换个|颜色).
                dependent = dependent or (token.flag in {"m","q"} and token.word[-1:] in MEASURE_CHARS
                                          and (following.flag.startswith("n") or following.flag in {"vn","an"}))
                # A one-character agent/person suffix (说话|人, 主持|人).
                dependent = dependent or (len(following.word) == 1 and following.word in AGENT_SUFFIXES
                                          and token.flag[:1] in "vn" and len(token.word) >= 2
                                          and self.pauses.get(start+word_end, 0.) < .18)
                # A verb that takes the following clause (记得|在主页检查更新).
                dependent = dependent or (token.word in CLAUSE_TAKING_VERBS and following.flag[:1] in "pvdr")
                # A one-character modifier never ends a cue (大|肥鱼).
                dependent = dependent or (len(token.word) == 1 and token.flag in {"a","b","ag"}
                                          and following.flag.startswith("n"))
                if token.word in {'其实','本来','原本'} and following.flag == 'p':
                    dependent = False
                    self.soft_dependencies.add(start+word_end)
                # Modal predicates and verb objects are not complete clauses.
                dependent = dependent or (token.word in {"可以","能够","必须","应该","需要"}
                    and following.flag.startswith("v"))
                dependent = dependent or (token.flag.startswith('v') and following.flag=='m'
                    and (i+2 < len(tagged) and tagged[i+2].flag=='q'
                         or len(following.word)>1 and following.word[-1] in '把个次位张块枚轮只'))
                previous = i-1
                adjective = False
                while previous >= 0 and tagged[previous].flag in {"d","a","ad","an"}:
                    adjective = adjective or tagged[previous].flag.startswith("a")
                    previous -= 1
                complete_judgement = adjective and previous >= 0 and tagged[previous].word=="是"
                modifier = (token.flag == "uj" and (following.flag.startswith("n") or following.flag in {"vn","an"})
                            and not complete_judgement and start+word_end not in self.restarts)
                if not terminal and (dependent or modifier):
                    self.forbidden.add(start+word_end)
                    self.pos_dependency_edges.add(start+word_end)
                    if token.flag=="c":
                        self.restarts.add(start+word_start)
                # 2026-11-18: a following pronoun usually opens the next
                # clause (说话人|每人), so it is no longer a soft dependency.
                if (not terminal and (token.flag.startswith("n") or token.flag=="r")
                        and (following.flag[0] in "dvt" or following.word in {"还是","就是","也是","应该","可能","需要","能够"})
                        and self.pauses.get(start+word_end,0.) < .18):
                    self.soft_dependencies.add(start+word_end)
                    # A long subject before its predicate is a natural
                    # subtitle cut (大肥鱼|只会收到…): a small cost only.
                    self.subject_predicate_edges.add(start+word_end)
                # Soft costs, never bans: a noun compound (安全|审核, 字幕|工作台),
                # 的 before a predicate (大肥鱼的|设置了), and a verb's
                # demonstrative object (点击|这个 创建).
                if not terminal and self.pauses.get(start+word_end,0.) < .18:
                    if token.flag.startswith("n") and (following.flag.startswith("n") or following.flag == "vn"):
                        self.soft_dependencies.add(start+word_end)
                    if token.word == "的" and following.flag[:1] in "vad":
                        self.soft_dependencies.add(start+word_end)
                    if token.flag.startswith("v") and (following.flag.startswith("n") or following.flag == "eng"):
                        after = tagged[i+2] if i+2 < len(tagged) else None
                        if after is not None and after.word in SUBJECT_MARKERS:
                            # 合并 | 快捷键是…: the noun opens the next clause.
                            self.clause_edges.add(start+word_end)
                        else:
                            self.soft_dependencies.add(start+word_end)   # verb | object
                    if (token.flag[:1] in "vf" and following.word in DEMONSTRATIVE_OBJECTS
                            and i+2 < len(tagged) and tagged[i+2].flag.startswith("v")
                            and tagged[i+2].word not in MODAL_WORDS
                            and not tagged[i+2].word.startswith(("不","没","是","就","都","也","还","会"))):
                        self.soft_dependencies.add(start+word_end)
                        self.restarts.discard(start+word_end)
                        self.clause_edges.add(start+word_end+len(following.word))
                    # A localizer belongs to its noun (设置AI|后, 游戏|里的).
                    if (following.flag == "f" and following.word in LOCALIZERS
                            and (token.flag[:1] in "nv" or token.flag == "eng")):
                        self.soft_dependencies.add(start+word_end)
            phrase_spans, clauses, conditions = syntax_boundary_evidence(local_index, self.max_chars)
            for left, right, reason in phrase_spans:
                self.syntax_spans.append((start+left, start+right, reason))
                for cut in range(start+left+1, start+right):
                    self.forbidden.add(cut)
                    self.syntax_reasons[cut] = reason
            self.clause_edges.update(start+edge for edge in clauses)
            completed_conditions.update(start+edge for edge in conditions)
            start = end
        self.forbidden.difference_update(completed_conditions-self.known_word_interiors-self.explicit_word_interiors)
        self.soft_dependencies.difference_update(self.clause_edges)
        self.forbidden.difference_update(self.required)
        from .segmentation_profiles import legal_raw_boundaries
        raw_allowed = legal_raw_boundaries(text, 'zh') | {len(text)}
        self.forbidden.update(edge for edge in range(1, self.total)
                              if self.index.raw_edges[edge] not in raw_allowed)
        unsafe = set()
        start = 0
        for end in sorted(self.required | {self.total}):
            unsafe.update(start + edge for edge in immutable_lexical_edges(
                SourceIndex.build(self.index.slice(start, end))))
            start = end
        self.hard_lexical_interiors = unsafe
        self.forbidden.update(unsafe)
        latin_word_edges = {
            edge for edge in range(1, self.total) if edge not in unsafe
            and self.index.content[edge - 1:edge + 1].isascii()
            and self.index.content[edge - 1:edge + 1].isalpha()
        }
        self.known_word_interiors.difference_update(latin_word_edges)
        self.inferred_word_interiors.difference_update(latin_word_edges)
        self.forbidden.difference_update(latin_word_edges - self.explicit_word_interiors - set(self.syntax_reasons))
        from .grouping_quality_request import pause_space
        lexical_interiors = unsafe | self.explicit_word_interiors | self.known_word_interiors
        self.pause_edges = {edge for edge in range(1, self.total)
                            if pause_space(text, self.index.raw_edges[edge])
                            and edge not in lexical_interiors
                            and self.syntax_reasons.get(edge) != 'governed_pronoun'}
        for edge in self.pause_edges:
            self.syntax_reasons.pop(edge, None)
        self.forbidden.difference_update(self.pause_edges)
        self.pos_dependency_edges.difference_update(self.pause_edges)
        self.soft_dependencies.difference_update(self.pause_edges)
        self.awkward.difference_update(self.pause_edges)
        self.candidate_edges.update(self.pause_edges)
        self.candidate_edges.update(latin_word_edges)
        self.candidate_edges.update(self.restarts | self.semantic_required | set(self.pauses))
        self.candidate_edges.update(self.clause_edges)
        self.allowed = sorted(set(range(1, self.total+1)) - self.forbidden)

    def likely_line_ends(self):
        """Offsets where a line may end, the likeliest group first."""
        return [group-self.forbidden for group in (
            set(self.source_edges) | self.required, set(self.pause_edges), {t['end'] for t in self.tagged_tokens})] + [set(self.source_edges)]

    def length_cost(self, start, end):
        content = self.index.content[start:end]
        if not re.search(r"[A-Za-z]", content):
            return end - start
        return mixed_chinese_length_cost(
            self.index.slice(start, end), self.max_chars, self.english_max_chars
        )

    def duration(self, start, end):
        if not self.units:
            return 0.
        return max(0., self.units[end-1].end-self.units[start].start)

    def independent_expression(self, start, end):
        text = self.index.content[start:end]
        return (text in STANDALONE_RESPONSES
                or bool(re.fullmatch(r'[对嗯哎诶哦啊呀唉好是行]+', text or ' ')))

    def use_names(self, names):
        """Read the words of a name of this film as one noun."""
        merged = []
        for token in self.tagged_tokens:
            last = merged[-1] if merged else None
            edge = token['start']
            if (last is not None and last['end'] == edge and (last['last'], token['text']) in names
                    and edge not in self.source_edges and edge not in self.required and self.pauses.get(edge, 0.) < .3):
                self.name_interiors.add(edge)
                last.update(end=token['end'], text=last['text']+token['text'], pos='nz', last=token['text'])
            else:
                merged.append(dict(token, last=token['text']))
        if self.name_interiors:
            self.tagged_tokens = [{key: value for key, value in token.items() if key != 'last'} for token in merged]
            self._dangling_token_maps = None
            self._intact.clear()

    def intact_overhang(self, start, end):
        """A line of up to three characters over the limit that every cut would break.

        The one place that knows about this room (第二封警方作为证物收起来的预告信):
        the gate, the retries, the path search and the final check all ask here.
        There is none when the user named a length of his own.
        """
        if not self.intact_max or not self.max_chars < end-start <= 2*self.intact_max:
            return False
        key = start, end
        if key not in self._intact:
            self._intact[key] = self._unbreakable(start, end)
        return self._intact[key]

    def _unbreakable(self, start, end):
        from .boundary_refine import DEFECT, _between_words, dependency, evidence, parts_statements, restarts
        size = self.length_cost(start, end)
        if not self.max_chars < size <= self.intact_max:
            return False
        seconds = self.duration(start, end)
        if self.units and (seconds > self.max_seconds or size > self.comfortable_cps*seconds):
            return False
        fixed = self.required | self.semantic_required | self.independent_edges
        fixed |= self.pause_edges
        for edge in range(start+1, end):
            if edge in fixed or self.pauses.get(edge, 0.) >= .3 or restarts(self, edge):
                return False
            if edge in self.forbidden and edge not in self.source_edges or edge in self.hard_lexical_interiors:
                continue
            damage = 0. if parts_statements(self, edge, start) else dependency(self, edge)
            clear = evidence(self, edge) >= (.5 if min(edge-start, end-edge) > 2 else .8)     # not 啊 | 他觉得…
            if damage < DEFECT and (clear or _between_words(self, edge) and min(edge-start, end-edge) > 3
                                    and max(self.length_cost(start, edge), self.length_cost(edge, end)) <= self.max_chars):
                return False                      # a sentence end inside, or a place to cut that breaks nothing
        return True

    def can_join(self, start, cut, end):
        """Only optional cuts in one readable continuous expression can go."""
        if cut in self.required | self.semantic_required | self.independent_edges or self.length_cost(start, end) > self.max_chars:
            return False
        if self.units and self.duration(start, end) > self.max_seconds+.05:
            return False
        if (self.independent_expression(start, cut) or self.independent_expression(cut, end)
                or re.search(r'[。！？!?]', self.index.slice(start, cut))):
            return False
        # A new explicit subject in an already complete clause is evidence of
        # an independent sentence. A connective alone is not such evidence.
        following = self.index.content[cut:end]
        tagged = list(pos_tags(following))
        if (tagged and tagged[0].flag.startswith('n')
                and any(token.flag[0] in 'va' for token in tagged[1:4])
                and cut not in self.forbidden | self.awkward):
            return False
        if re.match(r'(?:我|你|他|她|我们|你们|他们)', following) and cut not in self.forbidden | self.awkward:
            return False
        # A new deictic/causative clause belongs to its right-hand predicate.
        # The next cue may currently contain only its opening words.
        right_context = self.index.content[cut:min(self.total, end+16)]
        if re.match(r'(?:这里|这边|那里|那边)(?:就|是)|并且|让(?:我|你|他|她|我们|你们|他们)', right_context):
            return False
        if cut in self.forbidden | self.awkward | self.soft_dependencies:
            return True
        left_text = self.index.content[start:cut]
        left_tokens = list(pos_tags(left_text))
        if not left_tokens or not tagged:
            return False
        tail, head = left_tokens[-1], tagged[0]
        # Positive attachment evidence: modifier/head, predicate/object, or
        # successive actions sharing an implicit subject. Adjacency and spare
        # character capacity alone never justify joining two expressions.
        if tail.word in {'的', '得', '地', '把', '被'}:
            return True
        if tail.flag.startswith('v') and head.flag.startswith(('n', 'r')):
            return True
        if tail.word == '没有' and any(t.flag.startswith('n') for t in tagged):
            return True
        if tail.flag.startswith('v') and re.match(r'(?:到|往|向|回)(?:前|后|上|下|左|右|家|里|外|这|那)', following):
            return True
        if tail.flag in {'d', 'p', 'c'} and head.flag.startswith(('v', 'a', 'n', 'r')):
            return True
        if tail.word in {'来说','而言','来讲'} and head.flag.startswith(('a','d')):
            return True
        return bool(re.match(r'然后(?=.{1,12})', following)
                    and (any(t.flag.startswith('v') for t in left_tokens)
                         or tail.word in {'过去','回来','回去','上来','下来','上去','下去'}))

    def explain_boundary(self, edge):
        """Observable evidence, with soft guesses kept separate from locks."""
        reasons = []
        for name, offsets in (
                ('dictionary_word', self.known_word_interiors),
                ('explicit_term_or_number', self.explicit_word_interiors),
                ('inferred_token', self.inferred_word_interiors),
                ('pos_dependency', self.pos_dependency_edges),
                ('clause_start', self.clause_edges), ('pause_space', self.pause_edges), ('source_edge', self.source_edges)):
            if edge in offsets:
                reasons.append(name)
        return dict(offset=edge, left=self.index.slice(max(0,edge-16),edge),
            right=self.index.slice(edge,min(self.total,edge+16)),
            hard=edge in self.required, allowed=edge not in self.forbidden,
            reasons=reasons, syntax=[dict(start=a,end=b,reason=r) for a,b,r in self.syntax_spans if a < edge < b and edge not in self.pause_edges],
            pause_seconds=self.pauses.get(edge), boundary_origin=self.boundary_reasons.get(edge))

    def tokenizer_identity(self):
        import hashlib
        import json
        from .segmentation import lexical_boundary_terms
        return dict(_dictionary_identity(), protected_terms_sha256=hashlib.sha256(
            json.dumps(sorted(lexical_boundary_terms()),ensure_ascii=False).encode('utf-8')).hexdigest())

    def dependent_fragment(self, start, end):
        # This is a contextual span check, not a minimum cue length or a list
        # of banned answers. A separate 去吗？ has no crossing dependency.
        return (0 < end-start <= 4 and any(
            a < edge < b for a,b,_ in self.syntax_spans for edge in (start,end)
            if edge not in self.required and edge not in self.pause_edges))

    def inspect(self, boundaries, around=None):
        """Every issue of these cuts; of ``around`` only the cues that touch this range and the next ones."""
        from .grouping_contract import validate_boundary_offsets
        validate_boundary_offsets(list(boundaries), self.total)
        issues = []
        for cut in sorted(self.required-set(boundaries)):
            issues.append(dict(kind="protected_boundary_missing", start=cut, end=cut))
        for cut in sorted(self.semantic_required-set(boundaries)):
            issues.append(dict(kind="connective_ownership",start=cut,end=cut))
        for cut in sorted(self.protected_conflicts):
            issues.append(dict(kind="pause_or_source_word_conflict",start=cut,end=cut))
        edges = [0, *boundaries]
        if around is not None:
            from bisect import bisect_left, bisect_right
            edges = edges[max(0, bisect_left(edges, around[0])-1):bisect_right(edges, around[1])+1]
        for start, cut, end in zip(edges, edges[1:], edges[2:]):
            if self.can_join(start, cut, end):
                issues.append(dict(kind='unnecessary_boundary', start=cut, end=cut,
                                   reason='complete_expression_within_limit'))
        for start, end in zip(edges, edges[1:]):
            if end in self.forbidden:
                issue = dict(kind="semantic_boundary", start=end, end=end)
                if end in self.syntax_reasons:
                    issue['reason'] = self.syntax_reasons[end]
                issues.append(issue)
            elif end in self.awkward and end not in self.required:
                issues.append(dict(kind="semantic_cohesion", start=end, end=end))
            if self.length_cost(start, end) > self.max_chars and not self.intact_overhang(start, end):
                issues.append(dict(kind="length", start=start, end=end, length=end-start))
            duration = self.duration(start, end)
            if self.units and duration > self.max_seconds+.05:
                issues.append(dict(kind="duration", start=start, end=end, seconds=duration))
            if (self.units and duration < self.display_floor-1e-6
                    and not self.independent_short(start, end)
                    and (start not in self.required or end not in self.required)
                    and len(boundaries) > 1):
                issues.append(dict(kind="short_tail", start=start, end=end))
            if (end-start == 1 and not self.independent_short(start,end)
                    and (start not in self.required or end not in self.required)):
                issues.append(dict(kind='dependent_fragment',start=start,end=end))
            if self.dependent_quantity(start,end):
                issues.append(dict(kind='dependent_fragment',start=start,end=end))
            elif self.dependent_fragment(start,end):
                issues.append(dict(kind='dependent_fragment',start=start,end=end))
            if end in self.estimated_split_offsets:
                issues.append(dict(kind="estimated_source_split", start=end, end=end))
        return issues

    def independent_short(self, start, end):
        """A complete short source or reaction is evidence, not a length target."""
        if (start,end) in self.source_ranges:
            return True
        text = self.index.content[start:end]
        if text in INDEPENDENT_RESPONSES:
            return True
        if re.fullmatch(r"[对嗯哎诶哦啊呀唉好是行]+", text or " "):
            return True
        return bool(re.search(r"[。！？!?]",self.index.slice(start,end)))

    def dependent_quantity(self,start,end):
        return bool(start and start not in self.required and not self.independent_short(start,end)
            and self.pauses.get(start,0.) < .35 and re.fullmatch(
                r'[零〇一二两三四五六七八九十百千万亿\d]+(?:个|把|次|位|张|块|枚)',self.index.content[start:end]))

    def new_single_character_has_evidence(self, start, end, original):
        if end-start != 1 or (start, end) in self.source_ranges:
            return True
        if start in original | {0} and end in original:
            return True
        return self.pauses.get(start, 0.) >= .18 or self.pauses.get(end, 0.) >= .18

    def windows(self, boundaries, issues=None):
        """A bad boundary sees both neighbours and a third cue for short tails."""
        edges = [0, *boundaries]
        intervals = []
        for issue in self.inspect(boundaries) if issues is None else issues:
            first = max(0, next((i for i, x in enumerate(edges) if x >= issue["start"]), len(edges)-1)-1)
            last = next((i for i, x in enumerate(edges) if x >= issue["end"]), len(edges)-1)
            first, last = max(0, first-1), min(len(edges)-1, last+1)
            left, right = edges[first], edges[last]
            intervals.append((left, right))
        # Issues are not necessarily ordered (missing protected cuts come first).
        merged = []
        for left, right in sorted(intervals):
            if merged and left <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
            else:
                merged.append((left, right))
        return merged

    def _solve(self, left, right, original, *, fixed=(), relax_time=False, relax_length=False):
        from bisect import bisect_right
        internal = sorted(x for x in original if left < x < right)
        if (self.length_cost(left, right) <= self.max_chars and self.duration(left, right) <= self.max_seconds+.05
                and not any(left < x < right for x in self.required | self.semantic_required | self.independent_edges | set(fixed))
                and all(self.can_join(left, cut, right) for cut in internal)):
            return [right]
        points = [left, *(x for x in self.allowed if left < x < right
                         and (x in original or x in self.candidate_edges)
                         and not any(a < x < b for a,b in self.confirmed_expressions)), right]
        from ..glossary.adaptive_delivery import legal_preferences
        preferences = legal_preferences() if not (relax_length or relax_time or fixed) else None
        scores, previous = {left: 0.}, {}
        required = sorted(x for x in self.required | self.semantic_required | set(fixed) if left < x < right)
        required = sorted(set(required) | {x for x in self.independent_edges if left < x < right})
        for end_index, end in enumerate(points[1:], 1):
            for start in reversed(points[:end_index]):
                length = end-start
                if self.length_cost(start, end) > self.max_chars and not relax_length:
                    break
                if start not in scores:
                    continue
                if end < right and end in self.awkward and end not in original and end not in self.required:
                    continue
                if bisect_right(required, start) < bisect_right(required, end-1):
                    continue
                duration = self.duration(start, end)
                if self.dependent_quantity(start,end):
                    continue
                if self.dependent_fragment(start,end):
                    continue
                if not self.new_single_character_has_evidence(start, end, original):
                    continue
                if self.units and duration > self.max_seconds+.05 and not relax_time:
                    continue
                if (self.units and duration < self.display_floor-1e-6
                        and not self.independent_short(start, end)
                        and (start not in original | {left} or end not in original)
                        and not relax_time):
                    continue
                cost = 20.  # Optional breaths never pay for extra short cues.
                # A one/two-character piece that only completes a neighbour
                # (做成｜字幕) reads as a stranded tail.
                if (length <= 2 and (start, end) not in self.source_ranges
                        and not self.independent_short(start, end)):
                    cost += 18.
                # A mild preference for balanced pieces breaks ties between
                # otherwise equal semantic candidates.
                cost += .04*min(length, self.max_chars)**2
                if (self.units and duration < self.display_floor
                        and not self.independent_short(start,end)):
                    cost += 30. + 20.*(self.min_seconds-duration)**2
                cost += 500.*max(0, length-self.max_chars)**2
                cost += 25.*max(0., duration-self.max_seconds)**2
                if end < right:
                    cost += 25. if end in self.awkward else 0.
                    if end in self.soft_dependencies:
                        cost += 6. if end in self.subject_predicate_edges else 14.
                    cost += -2. if end in original else 2.
                    cost -= 1. if end in self.source_edges else 0.
                    cost -= min(3.5, self.pauses.get(end, 0.)*10.)
                    cost -= 2. if end in self.restarts else 0.
                    cost -= 6. if end in self.clause_edges else 0.
                if preferences is not None:
                    cost += preferences.boundary_cost(self.index.content, start, end, duration, self.pauses.get(end, 0.))
                total = scores[start]+cost
                if total < scores.get(end, math.inf):
                    scores[end], previous[end] = total, start
        if right not in previous:
            return None
        result, cursor = [], right
        while cursor != left:
            result.append(cursor)
            cursor = previous[cursor]
        return list(reversed(result))

    def repair(self, boundaries, *, record=None, rule="quality_local_window"):
        result = list(boundaries)
        if getattr(self, 'offered_pauses', None):
            # Nobody read the sentence: every heard pause stays a cut, as it always was here.
            self.required |= self.offered_pauses
            result = sorted(set(result) | self.offered_pauses)
            self.offered_pauses = set()
        if getattr(self, 'undecided_heads', None):
            from .sentence_heads import settle_heads
            result = settle_heads(self, result)[0]
        while True:
            # Newly adjacent expressions can change attachment evidence. A
            # fixed point must survive a fresh quality object as well as a
            # second pass on this instance.
            self.confirmed_expressions = self.complete_expressions(result)
            final, issues = self._repair_pass(result, record=record, rule=rule)
            if final == result:
                return final, issues
            # Every accepted pass strictly improves inspect's quality tuple.
            # Reevaluate newly adjacent cues within this call for idempotency.
            result = final

    def complete_expressions(self, boundaries):
        """Protect a baseline only when its context supports completeness."""
        confirmed = []
        edges = [0, *boundaries]
        for number, (start,end) in enumerate(zip(edges,edges[1:])):
            if self.length_cost(start, end) > self.max_chars or self.duration(start,end) > self.max_seconds+.05:
                continue
            if any(start < edge < end for edge in self.required | self.semantic_required):
                continue
            if (start in self.forbidden or end in self.forbidden
                    or self.dependent_fragment(start,end)):
                continue
            if number and self.can_join(edges[number-1],start,end):
                continue
            if number+2 < len(edges) and self.can_join(start,end,edges[number+2]):
                continue
            text = self.index.content[start:end]
            if re.search(r'(?:的|得|地|把|被|能够|可以|必须|应该|需要|就是|也是|是|会|要)$',text):
                continue
            if (self.independent_expression(start,end)
                    or any(t.flag.startswith(('v','a')) for t in pos_tags(text))):
                confirmed.append((start,end))
        return confirmed

    def _repair_pass(self, boundaries, *, record=None, rule="quality_local_window"):
        original = list(boundaries)
        issues = self.inspect(original)
        unstable = self.forbidden | self.awkward | self.soft_dependencies
        unstable = unstable | {edge for issue in issues if issue['kind'] in {'short_tail','dependent_fragment'}
                               for edge in (issue['start'],issue['end'])
                               if edge not in self.source_edges}
        unstable.update(issue['start'] for issue in issues if issue['kind']=='estimated_source_split')
        unstable.update(issue['start'] for issue in issues if issue['kind']=='unnecessary_boundary')
        unstable.difference_update(edge for span in self.confirmed_expressions for edge in span)
        self.stable_boundaries = set(original)-unstable
        result = set(original)

        def judged(candidate):
            # Only the cues of this window and its two neighbours can differ.
            now, proposed = sorted(result), sorted((result-set(before)) | set(candidate))
            accepted, rejection = self.accept_change(now, proposed, around=(left, right))
            if accepted and proposed != now and not self.improves(now, proposed, (left, right)):
                accepted, rejection = False, "no_quality_improvement_retained"
            return accepted, rejection, proposed

        # Neighbouring long lines form one window, up to a whole recording. One line without a
        # good cut must not take the line breaks of the others with it: a window that is refused
        # is tried again in halves, parted at a boundary that every answer keeps.
        kept = self.stable_boundaries | self.required | self.semantic_required | self.independent_edges
        windows = self.windows(original, issues)[::-1]
        while windows:
            left, right = windows.pop()
            before = sorted(x for x in result if left < x <= right)
            candidate = self._solve(left, right, set(before),fixed=self.stable_boundaries)
            reason = "length_semantics_time_passed"
            if candidate is None:
                candidate = self._solve(left, right, set(before), fixed=self.stable_boundaries,relax_time=True)
                reason = "timing_constraint_conflict_review"
            if candidate is None:
                candidate = self._solve(left, right, set(before),fixed=self.stable_boundaries,relax_time=True,relax_length=True)
                reason = "indivisible_term_length_conflict_review"
            if candidate is None:
                candidate = before
                reason = "no_safe_path_retained_review"
            accepted, rejection, proposed = judged(candidate)
            inside = sorted(edge for edge in kept if left < edge < right)
            if inside and (not accepted or reason == "no_safe_path_retained_review"):
                middle = inside[len(inside) // 2]
                windows += [(middle, right), (left, middle)]
                continue
            if not accepted:
                # One line with a long number, refused for a stranded short piece: a caption
                # that runs over is better than the whole line in one.
                longer = self._solve(left, right, set(before), fixed=self.stable_boundaries, relax_length=True)
                if longer and longer != before and judged(longer)[0]:
                    candidate, reason = longer, "indivisible_term_length_conflict_review"
                    accepted, rejection, proposed = judged(longer)
            if record and candidate != before:
                old_edges, new_edges = set(before), set(candidate)
                record("grouping_boundary_move", rule=rule, accepted=accepted,
                    reason=reason if accepted else rejection, content_start=left, content_end=right,
                    old_positions=before, new_positions=candidate,
                    removed_positions=sorted(old_edges-new_edges), added_positions=sorted(new_edges-old_edges),
                    removed_reasons={str(edge): 'complete_expression_within_limit' for edge in old_edges-new_edges
                                     if any(i['kind']=='unnecessary_boundary' and i['start']==edge for i in issues)},
                    protected_reasons={edge: why for edge, why in self.boundary_reasons.items() if left <= edge <= right},
                    removed_evidence=[self.explain_boundary(edge) for edge in sorted(old_edges-new_edges)],
                    added_evidence=[self.explain_boundary(edge) for edge in sorted(new_edges-old_edges)],
                    quality_before=self.inspect(sorted(result), (left, right)),
                    quality_after=self.inspect(proposed, (left, right)),
                    before=self.index.pieces([left, *before])[1:] if left else self.index.pieces(before),
                    after=[self.index.slice(a,b) for a,b in zip([left,*candidate],candidate)])
            if accepted:
                result.difference_update(before)
                result.update(candidate)
        final = sorted(result)
        return final, self.inspect(final)

    def improves(self, before, after, around=None):
        old, new = self.inspect(before, around), self.inspect(after, around)
        # Semantic damage is never compensated by fewer/longer subtitles.
        severe = {"semantic_boundary","semantic_cohesion","protected_boundary_missing",
                  "connective_ownership","estimated_source_split","dependent_fragment"}
        def score(issues):
            # A line of 900 characters is not one problem like a line of 19:
            # count how many lines it should have been (2026-12-12).
            return (sum(i['kind'] in severe for i in issues),
                    sum(max(1, math.ceil(i['length'] / self.max_chars) - 1) if i['kind'] == 'length' else
                        max(1, math.ceil(i['seconds'] / self.max_seconds) - 1)
                        for i in issues if i['kind'] in {'length','duration'}), len(issues))
        return score(new) < score(old)

    def accept_change(self, before, after, *, preserve_stable=True, around=None):
        if (self.required-set(after)) - set(self.required-set(before)):
            return False, "protected_boundary_missing"
        if preserve_stable and not self.stable_boundaries.issubset(after):
            return False, "valid_model_boundary_changed"
        if (self.semantic_required-set(after)) - set(self.semantic_required-set(before)):
            return False, "connective_ownership_changed"
        old_bad = set(before) & self.forbidden
        new_bad = set(after) & self.forbidden
        if new_bad-old_bad:
            return False, "new_word_or_connective_damage"
        if (set(after) & self.awkward) - set(before):
            return False, "new_syntactic_damage"
        if any(a < edge < b for edge in set(after)-set(before) for a,b in self.confirmed_expressions):
            return False, 'complete_expression_regression'
        # A lone POS-based subject/predicate preference is a cost in the
        # solver, not an absolute ban on otherwise understandable clauses.
        old_issues, new_issues = self.inspect(before, around), self.inspect(after, around)
        for kind in ("length","duration","short_tail","estimated_source_split","dependent_fragment"):
            if sum(i['kind']==kind for i in new_issues)>sum(i['kind']==kind for i in old_issues):
                return False, "new_"+kind+"_conflict"
        # Both arrays reconstruct exactly the same immutable raw source. New
        # positions cannot silently delete punctuation or change a number.
        if "".join(self.index.pieces(after)) != self.index.text:
            return False, "raw_text_conservation_failed"
        return True, "passed"


def kept_whole(cue):
    """A finished line over the limit that line breaking accepted because every cut would break it."""
    from .segmentation_profiles import current_profile
    profile = current_profile()
    if (profile.code != 'zh' or not profile.intact_max
            or not profile.hard_max < mixed_chinese_length_cost(cue.text, profile.hard_max) <= profile.intact_max):
        return False
    receipt = getattr(cue, 'grouping_boundary_receipt', None)
    if isinstance(receipt, dict) and receipt.get('kept_whole'):
        return True                                 # judged with its pauses, its time and the film's names
    quality = BoundaryQuality(cue.text)
    return quality.intact_overhang(0, quality.total)


_FILM_NAMES = ContextVar('grouping_film_names', default=frozenset())


def names_in_film(texts):
    """(left, right) word pairs that are one name in this film: 预告 + 信, 皇家 + 银行, 厄什 + 栗.

    The tokenizer does not know them. A pair counts when at least one of its words hardly
    occurs without the other; a verb belongs to a name only when the film uses the pair as a noun.
    """
    from .word_tags import pos_tags
    texts = [content_exact(text) for text in texts]
    film, pairs, nouns = '\n'.join(texts), {}, set()
    for text in texts:
        before = None
        tagged = pos_tags(text)
        for left, right in zip(tagged, tagged[1:]):
            pairs[left.word, right.word] = left.flag[:1], right.flag[:1]
            if before is not None and (before.word == '的' or before.flag[:1] in ('q', 'm', 'r')):
                nouns.add((left.word, right.word))
            before = left
    found = set()
    for (left, right), (first, second) in pairs.items():
        short = len(left) == 1 or len(right) == 1
        if second != 'n' or not (first in ('n', 'a', 'b', 'j', 'z') and (short or first == 'n')
                                 or first == 'v' and len(left) > 1 == len(right) and (left, right) in nouns):
            continue
        together = film.count(left+right)
        if together >= 3 and 2*together >= min(film.count(left), film.count(right)):
            found.add((left, right))
    return frozenset(found)


@contextmanager
def film_names(segments):
    """Every batch of this film sees the names that occur whole anywhere in it."""
    from .segmentation_profiles import current_profile
    chinese = current_profile().code == 'zh'
    token = _FILM_NAMES.set(names_in_film([segment.text for segment in segments]) if chinese else frozenset())
    try:
        yield
    finally:
        _FILM_NAMES.reset(token)


def is_reply(text):
    """A row that answers by itself: 对, 嗯, 好的."""
    content = content_exact(text)
    return content in STANDALONE_RESPONSES or bool(re.fullmatch(r'[对嗯哎诶哦啊呀唉好是行]+', content or ' '))


def quality_for_segments(segments, tokens=(), *, protected=(), acoustic_evidence=None, promised=()):
    """``promised``: cuts the caller answers for to somebody else; no later step gives one up."""
    from .segmentation_alignment import (segment_content_timeline,
        hard_break_character_offsets, protected_source_boundary_offsets,
        firered_pause_character_gaps, tokens_near_segments)
    # Every use below looks only at tokens near these segments (same answer, 2026-11-27).
    tokens = tokens_near_segments(segments, tokens)
    required = (set(protected) | hard_break_character_offsets(segments, tokens, undecided_heads=True)
                | protected_source_boundary_offsets(segments, undecided_heads=True))
    cursor = 0
    # Between two rows: the silence, and where more than a breath parts them (another voice,
    # a reply, a long silence, a promise). Only a breath may be given up later (boundary_refine).
    row_gaps, turns = {}, set(promised)
    for left, right in zip(segments, segments[1:]):
        cursor += display_length(left.text)
        row_gaps[cursor] = right.start-left.end
        independent_response = any(is_reply(item.text) for item in (left, right))
        latin_join_without_separator = bool(re.search(r"[A-Za-z]$", left.text)
                                             and re.match(r"[A-Za-z]", right.text))
        if (left.speaker != right.speaker or right.start-left.end > 2.
                or right.start < left.end-.001
                or left.caption_arbitration.get('protected_end')
                or right.caption_arbitration.get('protected_start') or independent_response
                or latin_join_without_separator):
            required.add(cursor)
            turns.add(cursor)
        elif content_exact(left.text) and content_exact(left.text) == content_exact(right.text):
            turns.add(cursor)                       # 对对 | 对对: said twice, shown twice
    units, cursor = [], 0
    pauses = firered_pause_character_gaps(segments, tokens)
    if acoustic_evidence is None:
        from .language_rules import active_task_language
        if active_task_language() == "zh" and any(
                t.get("timing_basis") == "firered_ctc_measured" for t in tokens):
            from .grouping_acoustics import grouping_acoustic_evidence
            acoustic_evidence = grouping_acoustic_evidence(segments, tokens)
    source_words, measured_edges = acoustic_evidence or ((), {})
    if any(words for _, words in source_words):
        pauses = {offset: row["gap_ms"]/1000 for offset, row in measured_edges.items()
                  if not row["speaker_change"] and not row["speaker_conflict"]}
    native_long_pauses = set()
    from ..recognition.word_timing_provenance import suspicious_numeric_word
    for segment in segments:
        private = copy.copy(segment)
        private.caption_arbitration = copy.deepcopy(segment.caption_arbitration)
        private.words = [w for w in segment.words if
            math.isfinite(w.start) and math.isfinite(w.end)
            and segment.start <= w.start < w.end <= segment.end+.001
            and not suspicious_numeric_word(w.text, w.start, w.end)]
        units.extend(segment_content_timeline(private,tokens))
        evidence = segment.caption_arbitration.get('word_timing', {})
        if (evidence.get('basis') in {'aligner_words', 'provider_words'}
                or segment.caption_arbitration.get('timing_evidence', {}).get('independent_acoustic')):
            measured = private.words
            if ''.join(content_exact(w.text) for w in measured) == content_exact(segment.text):
                offset = cursor
                for left_word, right_word in zip(measured, measured[1:]):
                    offset += display_length(left_word.text)
                    gap = right_word.start-left_word.end
                    if gap >= .18:
                        pauses[offset] = max(pauses.get(offset, 0.), gap)
                        if gap >= 3.:
                            required.add(offset)
                            native_long_pauses.add(offset)
        cursor += display_length(segment.text)
    quality = BoundaryQuality("".join(s.text for s in segments), units=units,
                              required=required, pauses=pauses)
    quality.measured_edges = measured_edges
    quality.row_gaps, quality.turn_cuts = row_gaps, turns
    quality.provider_marks = _provider_marks(segments)
    quality.offered_pauses = set()
    quality.recovery_seams = set()
    quality.commercial_rules = acoustic_evidence is not None
    quality.acoustic_starts, quality.acoustic_ends = {}, {}
    quality.acoustic_words = {}
    offset = 0
    for segment, words in source_words:
        for word in words:
            quality.acoustic_starts[offset+word["start"]] = (word["start_ms"]/1000, word["basis"])
            quality.acoustic_ends[offset+word["end"]] = (word["end_ms"]/1000, word.get("end_basis", word["basis"]))
            quality.acoustic_words[offset+word["start"]] = (offset+word["end"], word)
        offset += display_length(segment.text)
    quality.boundary_reasons.update({edge: 'measured_long_silence' for edge in native_long_pauses})
    cursor = 0
    for left, right in zip(segments, segments[1:]):
        cursor += display_length(left.text)
        # An independently inserted gap result may belong to a different voice.
        # Its timestamp gap is source evidence, not a measured acoustic pause.
        if (right.start-left.end >= .30
                and getattr(right, "primary_source", "") == "firered-gap-fill"
                and getattr(left, "primary_source", "") != "firered-gap-fill"
                and right.caption_arbitration.get("background_music_evidence")
                and not getattr(right, "overlapping_speaker_conflict", False)):
            quality.recovery_seams.add(cursor)
        if cursor in quality.required:
            quality.boundary_reasons[cursor] = (
                'speaker_change' if left.speaker != right.speaker else
                'overlapping_source' if right.start < left.end-.001 else
                'manual_protected_cut' if left.caption_arbitration.get('protected_end') or right.caption_arbitration.get('protected_start') else
                'source_gap_or_independent_turn')
        else:
            quality.boundary_reasons[cursor] = 'optional_source_chunk'
        # Separate complete source expressions plus a fresh causative actor
        # can disambiguate a cross-source /d + /v guess (并肩 | 让我们…).
        # This does not lock arbitrary short ASR chunks or remove real words.
        if (cursor not in quality.required and 4 <= display_length(left.text) <= quality.max_chars
                and display_length(right.text) <= quality.max_chars
                and re.match(r'(?:让|请)(?:我|你|他|她|我们|你们|他们)', content_exact(right.text))
                and not re.search(r'(?:想|要|能|会|继续|开始)$', content_exact(left.text))
                and cursor in quality.pos_dependency_edges
                and cursor not in quality.known_word_interiors | quality.explicit_word_interiors | set(quality.syntax_reasons)):
            quality.forbidden.discard(cursor)
            quality.pos_dependency_edges.discard(cursor)
            quality.independent_edges.add(cursor)
            quality.clause_edges.add(cursor)
            quality.boundary_reasons[cursor] = 'source_expression_with_new_actor'
    cursor = 0
    for segment in segments:
        end = cursor+len(content_exact(segment.text))
        quality.source_ranges.add((cursor,end))
        quality.source_edges.update((cursor,end))
        # Inspect verb/object attachment within the actual source utterance.
        # Concatenating two utterances can otherwise mistake 信任 | 我跟你说
        # for a verb followed by its object.
        tagged=list(pos_tags(content_exact(segment.text)))
        position=cursor
        for token,following in zip(tagged,tagged[1:]):
            position+=len(token.word)
            if (token.flag.startswith('v') and token.word not in {'说','讲','问','可以','能够','必须','应该','需要','能','会','要'}
                    and following.word in PERSONAL_PRONOUNS
                    and position not in quality.clause_edges | quality.pause_edges
                    and quality.pauses.get(position,0.)<.35):
                quality.forbidden.add(position)
        evidence = segment.caption_arbitration.get("word_timing", {})
        if (evidence.get("basis") == "uniform_display_estimate"
                and not any(cursor < edge < end for edge in measured_edges)):
            quality.estimated_ranges.append((cursor,end))
            if end-cursor<=quality.max_chars and quality.duration(cursor,end)<2*quality.display_floor:
                quality.estimated_split_offsets.update(range(cursor+1,end))
        words = evidence.get("measured_words", ())
        if evidence.get("basis") != "uniform_display_estimate":
            content = content_exact(segment.text)
            position = 0
            for word in words:
                value = content_exact(word.get("text", ""))
                found = content.find(value,position) if value else -1
                if found >= 0:
                    # Provider/alignment blocks can contain several lexical
                    # words. They constrain timing; the lexical analyser owns
                    # indivisibility. An interior cue endpoint is estimated
                    # unless its own word observation can substantiate it.
                    position = found+len(value)
        cursor += display_length(segment.text)
    # A pronoun at the end of a real utterance may be an object (相信他),
    # and 把 in 一把 is a measure word. The generic suffix heuristic cannot
    # overrule an intact source edge; actual lexical violations still apply.
    quality.awkward.difference_update(quality.source_edges-quality.forbidden)
    quality.candidate_edges.update(quality.source_edges)
    # Dictionary words and explicit grammatical dependencies remain stronger
    # than source edges. An unknown HMM word alone cannot overrule them.
    reliable_interiors = (quality.known_word_interiors | quality.named_component_interiors
                          | quality.explicit_word_interiors | quality.pos_dependency_edges
                          | set(quality.syntax_reasons))
    quality.forbidden.difference_update((quality.source_edges & quality.inferred_word_interiors)-reliable_interiors)
    quality.awkward.difference_update(quality.source_edges-quality.forbidden)
    quality.forbidden.difference_update(quality.required)
    # True turn changes have independent lexical context. A measured pause
    # inside an otherwise indivisible name/number in the same turn is an
    # explicit conflict, not proof that the token became two valid words.
    from .segmentation import lexical_forbidden_boundary_offsets
    from .number_fidelity import numeric_unsafe_cut_offsets
    global_unsafe = set(lexical_forbidden_boundary_offsets(quality.index.text))
    global_unsafe.update(numeric_unsafe_cut_offsets(quality.index.text))
    for start, end in quality.source_ranges:
        index = SourceIndex.build(quality.index.slice(start, end))
        global_unsafe.update(start + edge for edge in immutable_lexical_edges(index))
    quality.forbidden.update(quality.hard_lexical_interiors)
    handoffs, cursor = set(), 0
    for left,right in zip(segments,segments[1:]):
        cursor += display_length(left.text)
        if left.speaker != right.speaker:
            handoffs.add(cursor)
    from .sentence_heads import waits_for_more
    # Preserve a source pause unless timing is contradicted by measured words
    # or a split would break an immutable name/number.
    cursor = 0
    for left, right in zip(segments, segments[1:]):
        cursor += display_length(left.text)
        gap = measured_edges.get(cursor, {}).get("gap_ms", (right.start-left.end)*1000)
        if (gap >= 499.999 and re.search(r"[\u3400-\u9fff]", left.text + right.text)
                and cursor not in global_unsafe and cursor not in quality.required
                and cursor not in quality.hard_lexical_interiors | quality.explicit_word_interiors):
            if gap < 750 and left.speaker == right.speaker and waits_for_more(left.text, right.text):
                # 根据 (0.56 s) 预告信的信息: a breath inside a phrase is offered, not forced.
                quality.forbidden.discard(cursor)
                quality.offered_pauses.add(cursor)
                quality.boundary_reasons[cursor] = 'source_pause_inside_phrase'
                continue
            quality.required.add(cursor)
            quality.forbidden.discard(cursor)
            quality.boundary_reasons[cursor] = 'source_silence'
    _keep_doubtful_ends(quality, segments, global_unsafe)
    _apply_sentence_heads(quality, segments, global_unsafe, protected=set(protected))
    quality.protected_conflicts = (quality.required & global_unsafe) - handoffs
    quality.allowed = sorted(set(range(1,quality.total+1))-quality.forbidden)
    quality.use_names(_FILM_NAMES.get())
    return quality


def _provider_marks(segments):
    """Punctuation the recognizer itself wrote, by content offset; the subtitle text drops it."""
    marks, base = {}, 0
    for segment in segments:
        content = content_exact(segment.text)
        raw = str(((segment.caption_arbitration or {}).get('provider_source') or {}).get('raw_sentence_text') or '')
        if raw and content_exact(raw) == content:
            count = 0
            for char in raw:
                if content_exact(char):
                    count += 1
                elif char in '，、；：。！？,;:!?…' and 0 < count < len(content):
                    marks[base+count] = char
        base += len(content)
    return marks


def _keep_doubtful_ends(quality, segments, unsafe):
    """A last word that is listed for listening stays at the end of its row (sentence_heads.words_to_hear)."""
    from .sentence_heads import LONG_WORD, last_word_seconds, words_to_hear
    rows, cursor = {id(row) for row, _item in words_to_hear(segments)}, 0
    quality.doubtful_ends, quality.held_ends = set(), set()
    for segment in segments:
        cursor += display_length(segment.text)
        if last_word_seconds(segment) > LONG_WORD:
            quality.held_ends.add(cursor)
        if id(segment) not in rows or cursor in unsafe:
            continue
        quality.doubtful_ends.add(cursor)
        if cursor < quality.total:
            quality.required.add(cursor)
            quality.forbidden.discard(cursor)
            quality.offered_pauses.discard(cursor)
            quality.boundary_reasons[cursor] = 'doubtful_last_word'
        if display_length(segment.text) > 1 and cursor-1 not in quality.required:
            quality.forbidden.add(cursor-1)


def _apply_sentence_heads(quality, segments, unsafe, *, protected=()):
    """Give a sentence's first word back to its sentence (sentence_heads.py).

    ``protected``: cuts the caller has promised to keep (another speaker's line
    between the two); moving one made the whole batch fail its final check.
    """
    from .sentence_heads import head_front, sentence_heads
    quality.sentence_heads, quality.undecided_heads, quality.loose_heads = {}, {}, {}
    quality.object_heads = set()                  # the pause itself is the likelier cut
    every = sentence_heads(segments)
    heads = {edge: role for edge, role in every.items() if edge in quality.required}
    quality.loose_heads = {edge: head_front(edge, role) for edge, role in every.items()
                           if edge not in heads and role in ('next', 'pair') and head_front(edge, role) > 0
                           and head_front(edge, role) not in unsafe}
    for edge, role in heads.items():
        front = head_front(edge, role)
        if front in unsafe or edge in protected or role != 'alone' and quality.boundary_reasons.get(edge) in {
                'speaker_change', 'overlapping_source', 'manual_protected_cut'}:
            continue
        if role in ('either', 'tight'):
            if front <= 0 or front in protected:
                continue
            quality.undecided_heads[edge] = front
            if role == 'either':
                quality.object_heads.add(edge)
            for cut in (edge, front):
                quality.required.discard(cut)
                quality.forbidden.discard(cut)
                quality.awkward.discard(cut)
                quality.boundary_reasons[cut] = 'sentence_head_undecided'
            continue
        quality.sentence_heads[edge] = role
        if role != 'alone':
            quality.required.discard(edge)
            quality.forbidden.add(edge)
            quality.boundary_reasons[edge] = 'sentence_head_joins_next'
        else:
            quality.required.add(edge)
            quality.forbidden.discard(edge)
        if front > 0 and heads.get(front, 'alone') == 'alone':
            quality.required.add(front)
            quality.forbidden.discard(front)
            quality.awkward.discard(front)
            quality.boundary_reasons[front] = 'sentence_head'


def boundary_timing_basis(segments, tokens, seconds, edge, char):
    """A timestamp coincidence alone is insufficient evidence of a word edge."""
    from .segmentation_alignment import alignment_key
    from ..recognition.word_timing_provenance import suspicious_numeric_word
    from ..recognition.word_ownership import inferred_edge, owns_token
    for segment in segments:
        evidence = segment.caption_arbitration.get("word_timing", {})
        if evidence.get("basis") in {"uniform_display_estimate", "unavailable"}:
            continue
        native = segment.caption_arbitration.get("provider_source", {}).get("valid_word_times")
        measured = evidence.get("measured_words")
        if measured and (not native or evidence.get("basis") == "aligner_words"):
            observations = [(float(w["start_ms"])/1000, float(w["end_ms"])/1000, w.get("text", ""), w.get(edge + "_basis"))
                            for w in measured if not inferred_edge(w, edge)]
            basis = {"provider_words": "provider_word", "aligner_words": "forced_aligner_word"}.get(
                evidence.get("basis"), "source_word")
        elif native:
            observations = [(float(w["start"]), float(w["end"]), w.get("text", ""), None) for w in native]
            basis = "provider_word"
        else:
            observations = [(w.start, w.end, w.text, None) for w in segment.words]
            basis = {"provider_words": "provider_word", "aligner_words": "forced_aligner_word"}.get(
                evidence.get("basis"), "source_word")
        for lower, upper, text, grade in observations:
            if suspicious_numeric_word(text, lower, upper):
                continue
            stamp = lower if edge == "start" else upper
            content = content_exact(text)
            if (content and math.isfinite(stamp) and segment.start <= stamp <= segment.end and abs(stamp-seconds)<.001
                    and alignment_key(content[0 if edge=="start" else -1])==alignment_key(char)):
                return grade if grade == "acoustic_refinement" else basis
    for token in tokens:
        text = content_exact(token.get("text", ""))
        stamp = float(token.get(edge,-99))
        if (text and not inferred_edge(token, edge) and abs(stamp-seconds)<.001
                and any(s.start <= stamp <= s.end and owns_token(s, token) for s in segments)
                and alignment_key(text[0 if edge=="start" else -1])==alignment_key(char)):
            if token.get(edge + "_basis") == "acoustic_refinement":
                return "acoustic_refinement"
            return "forced_aligner_word" if token.get("alignment_key") else "firered_word"
    if any(abs(getattr(segment,edge)-seconds)<.001 for segment in segments):
        return "source_segment"
    return "estimate"


def set_quality_timing_basis(cue):
    cue.timing_basis = (f"quality={QUALITY_VERSION};domain=acoustic_before_display;clock={CLOCK_RULE};"
                        f"start={cue.start_timing_basis};end={cue.end_timing_basis}")


def clamp_source_cut(left, right, low, high, *, preferred=None, ordered=True):
    """Resolve an overlapping cut without extending either source envelope."""
    if left.end <= right.start:
        return True
    if ordered and (right.start <= left.start or right.end <= left.end
                    or left.end - right.start > .250):
        return False
    lower, upper = max(low, left.start), min(high, right.end)
    if lower >= upper:
        return False
    inset = min(.001, (upper - lower) / 3)
    stamp = preferred if preferred is not None else (left.end + right.start) / 2
    stamp = max(lower + inset, min(stamp, upper - inset))
    left.end = right.start = stamp
    left.end_timing_basis = right.start_timing_basis = "estimate"
    for cue in (left, right):
        if hasattr(cue, "start_timing_basis") and hasattr(cue, "end_timing_basis"):
            set_quality_timing_basis(cue)
    return True


def cues_from_quality(segments, boundaries, tokens=(), *, protected=(), record=None, repair=True,
                      review_filter=None, quality=None):
    from ..recognition.transcript_data import SubtitleCue
    from .grouping_contract import validate_boundary_offsets, validate_grouping_result
    if quality is None:
        quality = quality_for_segments(segments, tokens, protected=protected)
    if repair:
        final, issues = quality.repair(boundaries, record=record)
    else:
        from .ai_boundary_policy import inspect
        final, issues = list(boundaries), inspect(quality,boundaries)
    validate_boundary_offsets(final, quality.total)
    cues, start, cursor = [], 0, 0
    from .grouping_acoustics import _measured_source_words
    sources, native_edges, shared_sources = [], {}, {}
    from bisect import bisect_right
    for segment in segments:
        index = SourceIndex.build(segment.text)
        end = cursor + len(index.content)
        sources.append((cursor, end, segment, index))
        for word in _measured_source_words(segment):
            if word["basis"] != "provider_words":
                continue
            count = word["end"] - word["start"]
            a, b = word["start_ms"] / 1000, word["end_ms"] / 1000
            if not segment.start <= a < b <= segment.end + .001:
                continue
            native_edges[cursor + word["start"], "start"] = a, word["basis"]
            native_edges[cursor + word["end"], "end"] = b, word.get("end_basis", word["basis"])
            for step in range(1, count):
                stamp = a + (b - a) * step / count
                for edge in ("start", "end"):
                    native_edges[cursor + word["start"] + step, edge] = stamp, "estimate"
        for offset in final[bisect_right(final, cursor):bisect_right(final, end - 1)]:
            shared_sources[offset] = (segment, cursor, end)
        cursor = end
    for end in final:
        owners, pieces = [], []
        for left, right, segment, index in sources:
            if left == right:
                if start < left <= end or start == left == 0:
                    owners.append(segment)
                    pieces.append(index.text)
                continue
            lo, hi = max(left, start), min(right, end)
            if lo < hi:
                owners.append(segment)
                # Any unnumbered prefix or suffix belongs to its own source.
                pieces.append(index.slice(lo - left, hi - left))
        text = "".join(pieces).strip()
        unit_start, start_basis = getattr(quality, "acoustic_starts", {}).get(
            start, (quality.units[start].start, None))
        unit_end, end_basis = getattr(quality, "acoustic_ends", {}).get(
            end, (quality.units[end-1].end, None))
        # Both sides of a source-internal cut use the same provider clock
        # when the provider covers this cut. Independent acoustic observations
        # still participate in pause selection and are kept as word evidence.
        if start in shared_sources:
            unit_start, start_basis = native_edges.get((start, "start"), (unit_start, start_basis))
        if end in shared_sources:
            unit_end, end_basis = native_edges.get((end, "end"), (unit_end, end_basis))
        # Preserve the measured/estimated acoustic envelope. A display minimum
        # never moves a cue into a different source or across a turn.
        low, high = min(s.start for s in owners), max(s.end for s in owners)
        # A locked utterance keeps its outside boundaries even when an
        # interior word clock covers a shorter interval. An internal cut can
        # still use the two measured sides of a real pause.
        if start not in shared_sources and owners[0].timing_locked:
            unit_start, start_basis = owners[0].start, "source_segment"
        if end not in shared_sources and owners[-1].timing_locked:
            unit_end, end_basis = owners[-1].end, "source_segment"
        if not (low <= unit_start < unit_end <= high):
            if not low <= unit_start < high:
                unit_start, start_basis = quality.units[start].start, None
            if not low < unit_end <= high or unit_end <= unit_start:
                unit_end, end_basis = quality.units[end-1].end, None
        if unit_end <= unit_start:
            unit_start, start_basis = quality.units[start].start, None
        minimum = min(.001, (high - low) / 2)
        cue_start = max(low, min(unit_start, high - minimum))
        cue_end = min(high, max(cue_start + minimum, unit_end))
        if cue_start != unit_start:
            start_basis = "estimate"
        if cue_end != unit_end:
            end_basis = "estimate"
        cues.append(SubtitleCue(0, cue_start, cue_end, text,
            speaker=owners[0].speaker,
            timing_locked=all(s.timing_locked for s in owners)))
        cues[-1].start_timing_basis = start_basis or boundary_timing_basis(owners,tokens,cue_start,"start",quality.index.content[start])
        cues[-1].end_timing_basis = end_basis or boundary_timing_basis(owners,tokens,cue_end,"end",quality.index.content[end-1])
        from .grouping_acoustics import cue_acoustic_word_spans
        word_spans = cue_acoustic_word_spans(text, start, end, getattr(quality, "acoustic_words", {}))
        if word_spans:
            cues[-1].acoustic_word_spans = {"text": text, "pieces": word_spans}
        start = end
    source_cuts = {}
    for index, cut in enumerate(final[:-1]):
        if cut in shared_sources:
            segment, low_offset, high_offset = shared_sources[cut]
            key = (low_offset, high_offset)
            source_cuts.setdefault(key, (segment, []))[1].append((index, cut))
    for (low_offset, high_offset), (segment, cuts) in source_cuts.items():
        for index, cut in cuts:
            left, right = cues[index:index+2]
            baseline = (quality.units[cut-1].end + quality.units[cut].start) / 2
            if not clamp_source_cut(left, right, segment.start, segment.end,
                                    preferred=baseline, ordered=False):
                # If the evidence leaves no positive shared interval, use the
                # character proportions for this source's cuts together.
                for position, offset in cuts:
                    fraction = (offset - low_offset) / (high_offset - low_offset)
                    stamp = segment.start + (segment.end - segment.start) * fraction
                    cues[position].end = cues[position+1].start = stamp
                    cues[position].end_timing_basis = cues[position+1].start_timing_basis = "estimate"
                first, last = cues[cuts[0][0]], cues[cuts[-1][0]+1]
                if first.start >= first.end:
                    first.start, first.start_timing_basis = segment.start, "estimate"
                if last.end <= last.start:
                    last.end, last.end_timing_basis = segment.end, "estimate"
                break
    for cue in cues:
        set_quality_timing_basis(cue)
    validate_grouping_result(segments, cues)
    if record:
        from collections import Counter
        record("grouping_timing_evidence", source_segment_ids=[s.segment_id for s in segments],
            boundary_basis_counts=dict(Counter(basis for cue in cues for basis in
                (cue.start_timing_basis,cue.end_timing_basis))),
            domain="acoustic_before_display", word_evidence_tokens=len(tokens))
        unresolved = [s.segment_id for i,s in enumerate(segments) if
            "UNCONFIRMED" in s.speaker and any(other.speaker==s.speaker and
                max(other.start,s.start)<min(other.end,s.end) for other in segments[:i])]
        if unresolved:
            from ..recognition.review_items import add_review_item
            source_ids=[s.segment_id for s in segments]
            record("grouping_overlap_source_retained",source_segment_ids=source_ids,
                   reason="unresolved_speaker_overlap_preserved")
            add_review_item(segments[0].start,"重叠来源断句待审",
                "保留未确认身份来源的完整文字和真实重叠时间，需要核对说话人。",quality.index.text,
                priority=3,severity="warning",source_segment_ids=source_ids)
    # review_filter (2026-11-22): the AI path reviews only what still blocks
    # its final answer; the issues themselves are returned unchanged.
    reviewed = issues if review_filter is None else review_filter(issues)
    if reviewed:
        from ..recognition.review_items import add_review_item
        for issue in reviewed:
            position = min(issue["start"], max(0, quality.total-1))
            add_review_item(quality.units[position].start, "断句约束待复核",
                "语义、长度或显示时间约束无法同时满足，保留完整原文和来源时间。",
                quality.index.slice(issue["start"], issue["end"]), priority=3, severity="warning",
                grouping_quality=issue, grouping_origin="local_review")
        if record:
            record("grouping_quality_review", issues=issues, final_boundaries=final)
    return cues, final, issues
