"""One language policy for prompts, local boundaries, validation and caches.

Recognition-model capabilities remain in language_rules. A processing policy
does not claim that a local recognizer supports the language.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict, replace
import functools
import hashlib
import json
import re
import unicodedata

VERSION = 'subtitle-language-policy-v1'
SPAN_VERSION = 'source-codepoint-spans-v1'


@dataclass(frozen=True)
class LanguageProfile:
    code: str
    name: str
    script: str
    strategy: str
    unit: str
    preferred: float
    soft_max: float
    hard_max: float
    max_seconds: float
    lines: int
    line_max: float
    comfortable_cps: float
    warning_cps: float
    critical_cps: float
    guidance: str
    dedicated: bool = True
    long_pause_seconds: float = 3.
    min_seconds: float = .8
    line_preferred: float = 32.
    minimum_units: float = 8.
    source_contiguity_max_gap: float = 2.
    # A line that no cut leaves intact may be this long instead of hard_max; 0 = no such room.
    intact_max: float = 0.

    @property
    def fingerprint(self):
        data = dict(asdict(self), version=VERSION, spans=SPAN_VERSION)
        if not self.intact_max:
            del data['intact_max']
        return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:16]

    @property
    def index_unit(self):
        return 'content_exact_unicode_codepoint' if self.strategy == 'cjk' else 'zero_based_word_index'


_SPECIFIC = {
    'en': ('English', 'Latin', "Keep complete words, contractions, abbreviations (Dr., U.S.), phrasal verbs, names, decimal numbers and units. Prefer sentences, clauses and measured pauses; avoid stranded articles, auxiliaries and prepositions."),
    'it': ('Italian', 'Latin', "Keep Italian words, accents and apostrophe forms intact: l'auto, dell'America, perché, è. Keep person names together when feasible. Prefer complete phrases/clauses and real pauses; do not strand articles, prepositions or non before its verb."),
    'es': ('Spanish', 'Latin', "Preserve accents, ñ, complete words, contractions al/del, abbreviations and decimal punctuation. Keep ¿/¡ with the following question/exclamation and closing punctuation with the preceding phrase. Do not strand articles, prepositions or tightly connected phrases."),
    'fr': ('French', 'Latin', "Keep apostrophe contractions and connected hyphen forms intact: l'équipe, qu'il, aujourd'hui, est-ce. Do not isolate clitics or leave determiners/prepositions at a subtitle edge. Prefer complete clauses and measured pauses."),
    'de': ('German', 'Latin', "Never split a German compound word by character count. Capitalization of nouns alone does not establish a name. Prefer clauses and real pauses; keep articles/prepositions with their phrase and clause-final auxiliaries with the verb where feasible."),
    'pt': ('Portuguese', 'Latin', "Preserve accents, nasal signs, contractions and connected forms: não, ação, do/da, pelo. Keep the selected pt-BR/pt-PT locale; do not change spelling or vocabulary. Prefer phrases and clauses, preserving names, numbers and units."),
    'ru': ('Russian', 'Cyrillic', "Use actual whitespace word boundaries in Cyrillic; preserve abbreviations, punctuation, names, quantities and units. Avoid isolated short prepositions/particles and keep не with its verb when feasible. Prefer complete clauses and measured pauses."),
}
PROFILES = {
    'zh': LanguageProfile('zh','Chinese','Han','cjk','content_exact_characters',14,14,14,5.,1,14,8,9,12,
        '同一说话人连续完整表达在14个可计数字符以内、时长可读且没有必须保留的边界时优先一条。14是上限，不是目标或中位数。普通ASR分块、模型断点、逗号、连接词、第二个动作和180–350ms短气口均不单独触发切分。可安全重组的自动碎片应恢复完整表达。超过14字后才在完整语义成分之间选切点，优先可靠气口。独立短回应、换人、真实长静音、来源不连续和受保护手动切点保留。词语、姓名、术语、英文完整单词、数字单位与Unicode字形不可拆，所有文字及重复保持。', intact_max=17),
    'ja': LanguageProfile('ja','Japanese','Japanese','cjk','content_graphemes',18,22,26,7.,2,13,8,10,13,
        '日本語は文節・節と実際の間を優先し、漢字と送り仮名、助詞、助動詞、連体詞と名詞を不自然に切り離さない。固有名詞・数字・単位・混在する単語を保護し、本文は一字も変えない。'),
    'ko': LanguageProfile('ko','Korean','Hangul','eojeol','hangul_display_units',24,28,32,7.,2,16,12,14,18,
        '한국어는 어절·구·절과 실제 쉼을 기준으로 나눈다. 음절이나 어미 내부를 자르지 않는다. 보조 용언, 의존 명사, 관형사, 수와 단위, 안/못과 서술어를 보호한다. 한글 음절은1, 공백·라틴문자·숫자·문장부호는0.5 단위로 센다.'),
}
for _code, (_name,_script,_guidance) in _SPECIFIC.items():
    # Existing two-line policy shared by these spaced languages, measured in
    # display graphemes including spaces, never a fixed number of words.
    PROFILES[_code] = LanguageProfile(_code,_name,_script,'space','graphemes_with_spaces',60,72,84,7.,2,42,17,20,25,_guidance)
PROFILES['ru']=replace(PROFILES['ru'],preferred=56,soft_max=68,hard_max=78,line_max=39)
PROFILES['en']=replace(PROFILES['en'],preferred=40,soft_max=40,hard_max=40,line_max=40)
PROFILES['ru']=replace(PROFILES['ru'],line_preferred=30)
PROFILES['ko']=replace(PROFILES['ko'],line_preferred=12,minimum_units=4)
for _code,_name,_script,_strategy,_guidance in (
    ('ar','Arabic','Arabic','space','Generic Unicode word-boundary policy: preserve logical RTL order and diacritics. Never reverse text. This is not a specialized Arabic syntactic segmenter.'),
    ('hi','Hindi','Devanagari','space','Generic whitespace/Unicode-grapheme policy: preserve conjuncts, matras, names, quantities and units. This is not a specialized Hindi syntactic segmenter.'),
    ('vi','Vietnamese','Latin','space','Generic whitespace and grapheme policy: preserve all tone marks and mixed-language names. Whitespace syllables are not claimed to be complete lexical words; prefer sentence/phrase pauses conservatively.'),
    ('th','Thai','Thai','conservative','No reliable Thai lexical tokenizer is configured. Retain the source utterance unless trusted source boundaries/speaker changes require a split; never claim character cuts are word segmentation.'),
    ('und','Unspecified Unicode','Unicode','conservative','Unknown language: retain original utterance and grapheme integrity; use only reliable source/speaker/pause boundaries. Never silently use Chinese short-character limits.')):
    PROFILES[_code] = LanguageProfile(_code,_name,_script,_strategy,'graphemes_with_spaces',60,72,84,7.,2,42,17,20,25,_guidance,False)

_ALIASES = {'chinese':'zh','cn':'zh','jp':'ja','japanese':'ja','english':'en','eng':'en',
    'italian':'it','ita':'it','spanish':'es','spa':'es','german':'de','deu':'de','ger':'de',
    'french':'fr','fra':'fr','fre':'fr','portuguese':'pt','por':'pt','russian':'ru','rus':'ru',
    'korean':'ko','kor':'ko','kr':'ko','arabic':'ar','hindi':'hi','vietnamese':'vi','thai':'th'}


def language_tag(value):
    text = str(value or '').strip().replace('_','-')
    parts = text.split('-')
    base = _ALIASES.get(parts[0].lower(),parts[0].lower())
    if base in ('','auto','und'):return 'und'
    if base not in PROFILES:return 'und'
    suffix = [p.title() if len(p)==4 else p.upper() if len(p)==2 else p for p in parts[1:]]
    return '-'.join([base,*suffix])


def profile_for(language):
    return PROFILES[language_tag(language).split('-')[0]]


def task_language_tag(default=None):
    from .language_rules import active_task_language, _SCOPE
    scoped=getattr(_SCOPE,'language_tag',None)
    current=active_task_language() or default
    base=language_tag(current) if current else 'zh'  # legacy unlabelled Chinese projects
    if scoped:return scoped
    try:
        from ..recognition.run_context import get_runtime_context
        context=get_runtime_context()
        evidence=getattr(context,'language_evidence',{}) or {}
        requested=(context.asr_settings_snapshot.get('subtitle_language') or {}).get('recognition_language')
        for raw in (context.requested_language,evidence.get('locale'),evidence.get('requested_locale'),requested):
            tag=language_tag(raw)
            if tag!='und' and tag.split('-')[0]==base.split('-')[0]:return tag
    except (AttributeError,TypeError):
        pass
    return base


def current_profile():
    return effective_profile(task_language_tag())


# The part of the stored guidance that holds the user's own wishes (app/bunny_subtitle_tools.py).
USER_RULES_MARK = '【小兔纸的断句偏好（兔白照小兔纸的话写的，优先照这个）】'
_COUNT = r'(\d{1,2}|[一二两三四五六七八九]?十[一二三四五六七八九]?|[六七八九])'
_UNIT = r'\s*个?\s*(?:汉字|中文字|字符|字)'
_MAXIMUM = (re.compile(r'(?:最多|最长|上限(?:是|为)?|不(?:能|要|得|可|可以)?(?:超过|多于)|别超过|控制在|限制在|保持在)'
                       r'\s*(?:大约|约)?\s*(?:%s\s*[-~～—到至]\s*)?%s%s' % (_COUNT, _COUNT, _UNIT)),
            re.compile(r'(?:%s\s*[-~～—到至]\s*)?%s%s\s*(?:以内|之内|以下|封顶)' % (_COUNT, _COUNT, _UNIT)),
            re.compile(r'每[行条句]\D{0,6}%s\s*[-~～—到至]\s*%s%s' % (_COUNT, _COUNT, _UNIT)),
            re.compile(r'每[行条句][^\d一二两三四五六七八九十]{0,3}%s%s(?!\s*(?:左右|上下|以上))' % (_COUNT, _UNIT)))
_OTHER_SCRIPT = re.compile(r'(?:英文|英语|字母|单词|日文|日语|韩文|韩语)[^，。；,;\n]*$')
BUILT_IN_LIMIT = re.compile(r'一般5到14个字，最多14个字、5(?:\.0)?秒')
MIN_USER_LINE = 6            # shorter than this no sentence can be cut into lines


@functools.lru_cache(maxsize=16)
def _line_limit_in(language, prompts):
    """The number of characters a line may have by the user's own words; None when they name none."""
    from .grouping_request import custom_grouping_guidance, default_grouping_guidance
    from .number_fidelity import integer_value
    text = custom_grouping_guidance(language, {'grouping_prompts': dict(prompts)})
    if USER_RULES_MARK in text:
        text = text.split(USER_RULES_MARK, 1)[1]
    else:                                        # the built-in text with changes: its own number is not the user's
        built_in = set(default_grouping_guidance('zh').splitlines())
        text = BUILT_IN_LIMIT.sub('', '\n'.join(line for line in text.splitlines() if line not in built_in))
    numbers = [integer_value(match.groups()[-1]) for pattern in _MAXIMUM for match in pattern.finditer(text)
               if not _OTHER_SCRIPT.search(text[:match.start()])]
    numbers = [int(number) for number in numbers if str(number).isdigit() and int(number) >= MIN_USER_LINE]
    return max(numbers) if numbers else None


def effective_profile(language):
    """The language's profile with the line length the user asked for (Chinese; it may only be shorter).

    The number used to reach nothing but the prompt: every check, repair and
    join still worked with 14 and put lines of 13 back together.
    """
    profile = profile_for(language)
    if profile.code != 'zh':
        return profile
    from .grouping_request import _task_settings
    settings = _task_settings()
    prompts = settings.get('grouping_prompts') if isinstance(settings, dict) else None
    written = tuple(sorted((str(key), str(text)) for key, text in prompts.items() if text)) if isinstance(prompts, dict) else ()
    number = _line_limit_in(language, written) if written else None
    if number is None:
        return profile
    limit = min(number, int(profile.hard_max))
    return replace(profile, preferred=limit, soft_max=limit, hard_max=limit,
                   intact_max=min(number, profile.intact_max) if number > profile.hard_max else 0.,
                   guidance=profile.guidance.replace(f'{profile.hard_max:g}', str(limit)))


def prompt_languages():
    codes = ('zh','ja','en','it','es','fr','de','pt','pt-BR','pt-PT','ru','ko','ar','hi','vi','th','und')
    labels = {'zh':'中文字幕','ja':'日语字幕','en':'英语字幕','it':'意大利语字幕','es':'西班牙语字幕',
        'fr':'法语字幕','de':'德语字幕','pt':'葡萄牙语字幕','pt-BR':'葡萄牙语（巴西）字幕','pt-PT':'葡萄牙语（葡萄牙）字幕',
        'ru':'俄语字幕','ko':'韩语字幕','ar':'阿拉伯语（通用策略）','hi':'印地语（通用策略）',
        'vi':'越南语（通用策略）','th':'泰语（保守策略）','und':'其他语言（保守策略）'}
    return tuple((c,labels[c]) for c in codes)


def canonical_prompt_values(values):
    """Known aliases migrate without losing raw/unknown custom entries."""
    if not isinstance(values,dict):return {}
    result=dict(values)
    for key,value in values.items():
        tag=language_tag(key)
        if tag!='und' or str(key).lower() in ('und','auto'):
            if tag not in values:result[tag]=value
    return result


def graphemes(text):
    try:
        import regex
        return [(m.start(),m.end(),m.group()) for m in regex.finditer(r'\X',str(text))]
    except ImportError:
        # Conservative fallback: combine marks, ZWJ sequences and virama
        # conjuncts; no reliable lexical boundaries are invented.
        result=[];start=0;previous=''
        for i,ch in enumerate(str(text)):
            regional=0x1f1e6<=ord(ch)<=0x1f1ff
            previous_regional=bool(previous and 0x1f1e6<=ord(previous)<=0x1f1ff)
            joins=bool(i and (unicodedata.category(ch).startswith('M') or ch in '\u200d\ufe0f\ufe0e\uff9e\uff9f'
                or 0x1f3fb<=ord(ch)<=0x1f3ff or regional and previous_regional and i-start==1
                or previous=='\u200d' or 'VIRAMA' in unicodedata.name(previous,'')))
            if i and not joins:
                result.append((start,i,str(text)[start:i]));start=i
            previous=ch
        if text:result.append((start,len(text),str(text)[start:]))
        return result


def measure(text, language):
    profile=profile_for(language)
    if profile.code == 'en':
        from .english_refine_constraints import visible_text
        return len(graphemes(visible_text(text)))
    if profile.unit == 'content_exact_characters':
        from .text_rules import content_exact
        return len(content_exact(text))
    clusters=[g for _,_,g in graphemes(str(text).strip())]
    if profile.unit=='content_graphemes':
        return sum(any(ch.isalnum() or ch in '々ー' for ch in g) for g in clusters)
    if profile.unit=='hangul_display_units':
        return sum(1. if any(unicodedata.east_asian_width(ch) in ('F','W') and not ch.isascii()
            and not unicodedata.category(ch).startswith(('P','S','Z')) for ch in g) else .5 for g in clusters)
    return len(clusters)


def word_spans(text):
    # A separator with attached combining marks is one indivisible cluster.
    # It belongs to a boundary, not to the next word's character index.
    result=[];start=None;end=0
    for a,b,cluster in graphemes(text):
        if cluster[0].isspace():
            if start is not None:result.append((start,end,str(text)[start:end]));start=None
        else:
            if start is None:start=a
            end=b
    if start is not None:result.append((start,end,str(text)[start:end]))
    return result


def slice_word_pieces(text, pieces):
    """Exact, contiguous source spans. Boundary whitespace belongs to the left."""
    spans=word_spans(text)
    result=[];cursor=0
    for first,last in pieces:
        end=spans[last][0] if last<len(spans) else len(text)
        result.append((cursor,end,text[cursor:end]));cursor=end
    if cursor!=len(text) or ''.join(p[2] for p in result)!=text:
        raise ValueError('Word boundaries did not conserve the exact source text')
    return result


def fixed_constraints(language,*,index_unit=None):
    p=effective_profile(language)
    length_policy = (f'Complete continuous expressions up to {p.hard_max:g} counting characters stay together; '
        'this maximum is not a target length. Reassemble compatible automatic fragments before splitting overlong expressions. '
        'Commas, connectives and short breaths alone do not require timed cuts. '
        if p.code == 'zh' else f'Length unit: {p.unit}; preferred {p.preferred:g}, soft {p.soft_max:g}, ')
    return (f'Effective language: {language_tag(language)}; policy {VERSION}/{p.fingerprint}. '
        + length_policy +
        f'cue maximum {p.hard_max:g}, at most {p.lines} display lines of {p.line_max:g} units; '
        f'duration maximum {p.max_seconds:g}s, reading comfort/warning/critical {p.comfortable_cps:g}/{p.warning_cps:g}/{p.critical_cps:g} units/s. '
        f'Index unit: {index_unit or p.index_unit}; source spans use Python Unicode code points, never UTF-16 positions. '
        'Only choose supplied legal boundaries. Do not rewrite, translate, correct spelling, add punctuation or remove repetitions. '
        f'Speaker changes and confirmed pauses >= {p.long_pause_seconds:g}s are mandatory. '
        f'Distinct source records separated by more than {p.source_contiguity_max_gap:g}s cannot be merged as contiguous evidence. '
        'Never split a grapheme or a whole word. An indivisible atom over a limit is retained with a local warning; '
        'do not loop requests or reject other valid utterances. Timed-cue boundaries and display line wrapping are different operations.')


def indivisible(text,language):
    p=profile_for(language)
    if p.strategy=='conservative':return True
    tokens=[w[2] for w in word_spans(text)]
    if len(tokens)<2:return True
    if p.code=='ko':
        from .korean_segmentation import break_scores,FORBIDDEN_BREAK
        scores=break_scores(tokens)
    else:
        from .english_segmentation import break_scores,FORBIDDEN_BREAK
        from .european_text import lexicon
        scores=break_scores(tokens,lexicon=lexicon(p.code) if p.code!='en' else None)
    return not any(score>FORBIDDEN_BREAK for score in scores)


def legal_raw_boundaries(text,language):
    """End-exclusive source positions; never token IDs or Qt UTF-16 offsets."""
    p=profile_for(language)
    clusters={b for a,b,g in graphemes(text) if b<len(text)}
    if p.strategy=='conservative':return set()
    if p.strategy=='cjk':return clusters
    spans=word_spans(text)
    tokens=[w[2] for w in spans]
    if p.code=='ko':
        from .korean_segmentation import break_scores,FORBIDDEN_BREAK
        scores=break_scores(tokens)
    else:
        from .english_segmentation import break_scores,FORBIDDEN_BREAK
        from .european_text import lexicon
        scores=break_scores(tokens,lexicon=lexicon(p.code) if p.code!='en' else None)
    allowed=set()
    for i,score in enumerate(scores):
        if score>FORBIDDEN_BREAK:
            allowed.update((spans[i][1],spans[i+1][0]))
    return allowed&clusters


def project_language_tag(project):
    metadata = getattr(project, 'generation_metadata', {}) or {}
    if 'language' not in metadata:
        from .language_rules import detect_language
        detected, _ = detect_language([cue.text for cue in getattr(project, 'cues', ())])
        if detected:
            return language_tag(detected)
    value=metadata.get('language') or {}
    if isinstance(value,dict):
        evidence=value.get('evidence') or {}
        requested=value.get('requested')
        if requested and str(requested).lower()!='auto':return language_tag(requested)
        code=language_tag(value.get('code'))
        raw=value.get('locale') or evidence.get('locale') or value.get('code')
        if language_tag(raw).split('-')[0]!=code.split('-')[0]:raw=code
    else:raw=value
    return language_tag(raw)


def unit_label(language):
    unit=profile_for(language).unit
    return {'content_exact_characters':'可计数字符（content_exact源位置，字形不可拆）',
        'content_graphemes':'可计数字符（组合字符算一个）',
        'graphemes_with_spaces':'可见字符（含内部空格，组合字符算一个）',
        'hangul_display_units':'韩语显示单位（韩字1、空格/拉丁字母/数字0.5）'}[unit]
