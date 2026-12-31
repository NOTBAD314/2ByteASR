"""Classify committed edits. A label alone never authorizes a correction."""
import hashlib
import json
import re
import unicodedata
from difflib import SequenceMatcher

VERSION = "adaptive-asr-1"
MODES = {"off":"关闭", "observe":"仅观察", "suggest":"智能建议", "auto":"自动应用高可信记忆"}
KINDS = {
    "correction":"识别纠错", "name":"专有名词", "homophone":"同音纠错", "tail":"疑似多字",
    "omission":"疑似漏字", "stutter":"口吃精简", "filler":"语气词精简", "rewrite":"创意改写",
    "shorten":"字幕压缩", "sensitive":"敏感词替换", "effect":"节目效果", "format":"标点格式",
    "number":"数字格式", "boundary":"断句偏好", "lyrics":"背景歌词", "speech":"主播对白",
    "game_voice":"游戏对白", "singalong":"主播跟唱", "exclude":"不要再恢复", "cut":"视频内容删除",
    "translation":"翻译修改", "unknown":"暂不确定", "ignored":"剪辑改写，不学习",
}
TEXT = frozenset(("correction", "homophone", "name", "number"))
SOUND = frozenset(("lyrics","speech","game_voice","singalong","exclude"))
SCOPES = {"streamer":"主播","game":"游戏","series":"系列","project":"工程","language":"语言","model":"识别模型"}
DEFAULTS = dict(mode="observe",learn=True,shadow=False,adapt=True,hotwords=True,cloud=False,
                strength="normal",streamer="",game="",series="",project_only=False,model_only=False)
SECRET = re.compile(r"(?i)https?://|[a-z]:[\\/]|sk-[\w-]{8}|bearer\s|(?:密码|密钥|api.?key|token)\s*[:=]|[\w.+-]+@[\w.-]+|\d{12,}")
LOCAL_ID = re.compile(r"(?i)^(?:S|speaker[_ -]?|spk[_ -]?|说话人\s*)\d+$")
PUNCT = re.compile(r"[\s，。！？、；：,.!?;:…‘’“”\"「」『』\[\]（）()～~—-]+")
PARTICLE = re.compile(r"(?:啊|呀|呃|嘛|呢|吧|哈|噢|哦|哎|诶|唉|嗯|啦|呀|喔|えっと|あの|uh|um|erm)+$",re.I)
NUMERIC = re.compile(r"^[零〇一二两三四五六七八九十百千万亿億兆\d.％%~～—+-]+$")
_LARGE_NUMBER = re.compile(r"[零〇一二两兩三四五六七八九十百千萬万亿億兆]*[百千萬万亿億兆]")
_QUANTITY_LEAD = re.compile(
    r"(?:[\d零〇一二两兩三四五六七八九十百千萬万亿億兆]|超过|超過|达到|達到|突破|约有|約有|"
    r"总计|總計|高达|高達|至少|流水|营收|營收|人口|数量|數量|金额|金額)\s*$"
)
SENSITIVE = re.compile(r"卧槽|我操|[我卧窝沃握]草|我靠|艹|尼玛|他妈|妈的|傻逼|傻比|草泥|fuck|shit|[＊*]{2,}",re.I)
REPEAT = re.compile(r"(.{1,5})\1+")
# Spellings people use to get past a platform's word filter. Writing one is a choice about publishing, not a
# recognition mistake; the way back (米 → 钱) stays an ordinary correction.
STAND_INS = {"杀":("鲨",), "自杀":("紫砂","自鲨"), "死":("四","亖","噶","嘎","寄"), "钱":("米",), "血":("皿",)}
_MASK = re.compile(r"[*＊×○●■□#@&^_]+")
_HAN = re.compile(r"[\u3400-\u9fff]")
WORD_SLACK_MS = 1500  # a line's end is laid out around its last word, seldom exactly on it
SAFE_ORIGINS = frozenset(("user_edit","explicit","history","search_replace","user_term"))
# Choices about the film, not corrections of what was recognised. A command that names one of these (as its
# origin or as ``memory_origin``) teaches the memory nothing, whatever its text change looks like. A decision
# of 智能听校 is learned in one place only, its own sample store (listen_learning.record).
EDITING_ORIGINS = frozenset(("bulk_replace","listen_check","editing_choice","ripple_edit","content_removal","ai_cut",
                             "filler_removal","translation_edit","style_edit","timing_move"))


def digest(*parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()).hexdigest()


def clean(value, limit=96):
    text = unicodedata.normalize("NFC", str(value or "")).strip()
    if len(text)>limit or SECRET.search(text) or any(unicodedata.category(c) in ("Cc","Cs") for c in text):
        return ""
    return text


def normalized_scope(values):
    result = {}
    for key, value in values.items():
        if not value:
            continue
        text = clean(value, 128) if key not in ("project","model") else str(value).strip()[:128]
        if key not in SCOPES or not text or (key=="streamer" and LOCAL_ID.fullmatch(text)):
            raise ValueError("作用域无效。主播须用已确认的名字，不能用临时编号。")
        result[key] = text
    return result


def settings_patch(raw):
    values = {}
    for name, default in DEFAULTS.items():
        if name not in raw:
            continue
        v = raw[name]
        if name=="mode" and v not in MODES:
            raise ValueError("无效学习模式")
        if name=="strength" and v not in ("strict","normal","flexible"):
            raise ValueError("无效应用强度")
        if type(default) is bool and type(v) is not bool:
            raise ValueError("无效开关")
        if name in SCOPES:
            v = normalized_scope({name:v}).get(name,"")
        values[name] = v
    return values


def learning_scope(config, context):
    values = {k:context.get(k) for k in ("streamer","game","series","language")}
    if config.get("project_only") or not any(values[k] for k in ("streamer","game","series")):
        values["project"] = context.get("project")
    if config.get("model_only"):
        values["model"] = context.get("model")
    return normalized_scope(values)


def applies(scope, context):
    return all(context.get(key)==value for key,value in scope.items())


def homophones(a, b):
    if len(a)!=len(b) or not re.fullmatch(r"[\u3400-\u9fff]+",a+b):
        return False
    try:
        from pypinyin import lazy_pinyin
        return lazy_pinyin(a)==lazy_pinyin(b)
    except ImportError:
        return False


def diff_parts(a,b):
    left=0
    while left<min(len(a),len(b)) and a[left]==b[left]:
        left+=1
    right=0
    while right<min(len(a),len(b))-left and a[-right-1]==b[-right-1]:
        right+=1
    return left,a[left:len(a)-right],b[left:len(b)-right],a[len(a)-right:]


def written_around(said,typed):
    """A spoken word replaced by a mask, by its letters or by a known stand-in."""
    if not _HAN.search(said):
        return False
    if typed in STAND_INS.get(said,()) or _MASK.fullmatch(typed):
        return True
    # Letters for any other word are usually a real correction (批图 → P图, 欧克 → OK).
    if not re.fullmatch("[A-Za-z]+",typed) or not any(ch in STAND_INS for ch in said):
        return False
    try:
        from pypinyin import lazy_pinyin
        sound=lazy_pinyin(said)
    except ImportError:
        return False
    return typed.casefold() in ("".join(sound),"".join(x[:1] for x in sound))


def last_word(before,after):
    """(word, "cut" or "back") when an edit changed exactly the final spoken character of a line."""
    a,b=PUNCT.sub("",before),PUNCT.sub("",after)
    for longer,shorter,edit in ((a,b,"cut"),(b,a,"back")):
        if shorter and longer[:-1]==shorter and _HAN.match(longer[-1]):
            return longer[-1],edit
    return None


def listed_word(rows,word,line,start,end):
    """The program's own entry about this last word (speech_coverage["final_words"]). ``line``: the text before it."""
    found=None
    for row in rows or ():
        if row.get("suffix")!=word or row["end"]*1000<start-WORD_SLACK_MS or row["start"]*1000>end+WORD_SLACK_MS:
            continue
        said=PUNCT.sub("",str(row.get("text") or ""))[:-1]
        near=min(2,len(said),len(line))
        if near and said[-near:]==line[-near:]:
            found=row
    return found


def independent_match(evidence,before,after,start,end):
    """No derived alignments, merged readings, partial phrases or model self-votes."""
    try:
        if (not isinstance(evidence,dict) or evidence.get("start_ms")!=start or evidence.get("end_ms")!=end
                or evidence.get("overlapping_speaker_conflict") or evidence.get("cue_alignment")):
            return ""
        from ..recognition.model_execution import primary_model_id
        from ..recognition.caption_arbitration import content
        from ..recognition.asr_source_evidence import _observations
        primary=primary_model_id(evidence.get("primary_source"))
        if not primary or content(evidence.get("text",""))!=content(before):
            return ""
        for model,text,role,_ in _observations(evidence):
            if role in ("firered","qwen") and model!=primary and content(text)==content(after):
                return model
    except (TypeError,ValueError,AttributeError,KeyError):
        pass
    return ""


def classify(before,after,action="text",forced=""):
    if forced in KINDS:
        return forced
    if action in ("split","merge","timing"):
        return "boundary"
    if action in ("ripple","video_delete"):
        return "cut"
    if action=="translation":
        return "translation"
    if action not in ("text","replace","candidate","term") or not before or not after or before==after:
        return "unknown"
    a,b=PUNCT.sub("",before),PUNCT.sub("",after)
    if a.casefold()==b.casefold():
        return "format"
    if SENSITIVE.search(before+after):
        return "sensitive"
    if len(b)<len(a) and (len(set(a+b))==1 or REPEAT.sub(r"\1",a)==REPEAT.sub(r"\1",b)):
        return "stutter"
    if any(unicodedata.category(ch)=="So" for ch in before+after) or re.search(r"[【】（）]",after):
        return "effect"
    left,x,y,right=diff_parts(a,b)
    if not y:
        if PARTICLE.fullmatch(x):
            return "filler"
        if not right and len(x)==1 and len(b)>=4:
            return "tail"
        return "shorten"
    if not x:
        return "omission" if len(y)<=3 and len(a)>=3 else "rewrite"
    if NUMERIC.fullmatch(x) and NUMERIC.fullmatch(y):
        return "number"
    if written_around(x,y):
        return "sensitive"
    if len(b)<len(a)*.55:
        return "shorten" if b in a else "rewrite"
    if action=="term" or (NUMERIC.fullmatch(x) and len(right)>=2 and not NUMERIC.fullmatch(y)):
        return "name"
    if homophones(x,y):
        return "homophone"
    if len(x)+len(y)<=6 and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.62:
        return "correction"
    if len(x)+len(y)>=6 and max(len(x)/len(a),len(y)/len(b))>.57:
        return "rewrite"
    return "unknown"


def phrase(before,after,kind):
    """Retain some context around changed characters, especially in names."""
    if kind not in TEXT or max(len(before),len(after))<=16:
        return before,after
    left,x,y,right=diff_parts(before,after)
    if not x or not y:
        return before,after
    lead,trail=before[max(0,left-3):left],right[:4]
    return lead+x+trail,lead+y+trail


def matches(source,text):
    if len(source)<2 or text.count(source)!=1:
        return False
    pos=text.index(source)
    # Some names begin with the sound of a large number. A quantitative
    # prefix vetoes both the edit and the matching cloud spelling pair.
    number = _LARGE_NUMBER.search(source)
    if number and _QUANTITY_LEAD.search(text[:pos+number.start()]):
        return False
    if re.search("[A-Za-z0-9]",source[:1]) and pos and re.match("[A-Za-z0-9_]",text[pos-1]):
        return False
    end=pos+len(source)
    return not (re.search("[A-Za-z0-9]",source[-1:]) and re.match("[A-Za-z0-9_]",text[end:end+1]))


def safe_text(source,target,kind):
    if (kind not in TEXT or not source or not target or source==target
            or len(source)>32 or len(target)>32 or len(source)<2 or len(target)<2
            or not clean(source) or not clean(target) or SENSITIVE.search(source+target)
            or any(c in source+target for c in ("\n","<",">","{","}","\\",chr(96)))):
        return False
    if kind=="number":
        from ..subtitle_rules.number_fidelity import numeric_event_values
        return bool(NUMERIC.fullmatch(source) and NUMERIC.fullmatch(target) and
                    numeric_event_values(source)==numeric_event_values(target) and numeric_event_values(source))
    if NUMERIC.fullmatch(source) or NUMERIC.fullmatch(target) or re.search(r"\d",source+target):
        return False
    if len(source)>len(target) and not diff_parts(source,target)[2]:
        # A mislabeled deletion must not bypass tail or stutter protection.
        return False
    return abs(len(source)-len(target))<=max(1,len(source)//3)
