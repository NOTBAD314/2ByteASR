"""Local discourse analysis, on source cues only. No model-generated text.

Each open commitment is indexed by rare subjects. Long-distance matches need
evidence of a return AND a consequence, not just a recurring speaker or noun.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from math import log1p
import re

from .highlight_links import Episode
from .highlight_quality import ROUTINE, SETUP, FILLER
from .highlight_semantics import Contrast, PROCEDURE, ROLES, STOP, _words
from .highlight_signals import EXPECT, CHANGE
from .highlight_resolution import (
    Commitments, DENIES, OPEN, QUESTION, realized_return, response_shape, shared_subject, topic_terms,
)

# Speech acts. These provide *direction*, not sufficient evidence to select a clip.
PROMISE = re.compile(
    r"约好|約好|約定|约定|打賭|打赌|发誓|發誓|保证|保證|绝对|絕對|说过|說過|说好|說好|"
    r"如果|一旦|万一|萬一|假如|要是|只要|只有|除非|谁.{1,24}(谁|就|得|请|负责)|誰.{1,24}(誰|就|得|請|負責)|"
    r"每.{1,20}(一|都|就)|只准|必须|必須|否则|否則|才会|才會|才不|要不然|千万|千萬|一定|负责|負責|"
    r"别.{0,3}(忘|弄|丢|丟|碰|动|動)|记住|記住|等.{1,12}再|就得|就要|不能再|不许|不許")
CHALLENGE = re.compile(
    r"比(?:一比|比看|比)?[^。！？；]{0,12}[谁誰哪]|[谁誰].{1,14}(?:更|最|最快|第一|先到)|"
    r"(?:[这這]次|本[轮回場场])?(?:比[赛賽]|挑[战戰]|[规規][则則])(?:是|[为為]|就|[说說]|[谁誰])")
FORECAST = re.compile(
    r"(?:如果|万一|萬一|要是|假如|只要|应该|應該|肯定|保证|保證|希望|也许|也許|说不定|說不定|"
    r"打算|可以|会|會|能|准备|準備).{0,12}(?:[赢贏]|[胜勝]|成功|失[败敗]|做到|[输輸])")
PIVOT = re.compile(r"没想到|沒想到|却|卻|反而|结果|結果|居然|竟然|原来|原來|其实|其實|才发现|才發現|已經|已经|终于|終於")
CHANGE_OF_STATE = re.compile(
    r"被|竟|变得|變得|成了|已经|已經|刚刚|剛剛|[起下上出回过過走]来|[起下上出回過走]來|"
    r"(?:了|過|过|着|著)(?:[，。？！、]|$)|[找抓看碰走]不[到见見着著]|再也不|[不没沒]得不")
RETURN = re.compile(
    r"刚才|剛才|方才|上次|上回|开场|開場|还记得|還記得|记不记得|記不記得|之前|说过|說過|"
    r"当初|當初|前面|早就|刚刚|剛剛|果然|又来|又來|说好的|說好的|兑现|兌現|应验|應驗|还真|還真")
RESOLVED = re.compile(
    r"没想到|沒想到|没料到|沒料到|竟|居然|却|卻|反倒|反而|结果|結果|原来|原來|其实|其實|"
    r"赢|贏|伏笔|伏筆|失败|失敗|成功|终于|終於|做到了|结局|結局|完了|第一名|才发现|才發現|"
    r"出了|成了|变成|變成|到手|发生|發生|不见了|不見了|搞定|到了[！!。]|turns out|instead\b", re.I)
REACTION = re.compile(
    r"哈哈|笑死|怪不得|难怪|難怪|所以|因为|因為|原来|原來|只好|只能|那就|那我|看来|看來|"
    r"还得|還得|连.{1,16}都|連.{1,16}都|居然|太.{1,10}了|[！!？?]|吧[。！]?$|没想到|沒想到")
CALIBRATION = re.compile(
    r"(?:测试|調試|测试中|測試|校准|校準|试音|試音|试一声|試一聲|音量|音箱|耳返|耳机|耳機|"
    r"话筒|話筒|麦克风|麥克風|收得到吗|收得到嗎|听得见吗|聽得見嗎|能听清|能聽清)")
LATER = re.compile(
    r"(?:下次|下期|一会|等会|待会|待會).{0,9}(?:再|继续|繼續|揭晓|揭曉|见|見)|"
    r"(?:马上|馬上|即将|即將|稍后|稍後).{0,6}(?:揭晓|揭曉|公布|开始|開始)|先休息|没想好|沒想好")
ROUTINE_DETAIL = re.compile(
    r"默认|默認|表格|选项|選項|[横竖橫豎]屏|目录|目錄|路径|路徑|文件夹|資料夾|"
    r"打印|列印|抄一遍|填[写寫好]|放在|存到|寄到|坐标|座標|(?:在|移到|放到)(?:上|下|左|右|东|西|南|北|東)(?:面|边|邊|方)")
QUANTITY = re.compile(r"[一二三四五六七八九十两兩\d]+(?:点半?|點半?|份|页|頁|个|個|次|站|米|项|項|瓶)")
CORRECTION = re.compile(ROUTINE_DETAIL.pattern+"|"+QUANTITY.pattern)
VERDICT = re.compile(r"名次|第[一二三四五六七八九十0-9]+名|冠军|冠軍|破纪录|破紀錄|胜出|勝出|获胜|獲勝|淘汰|判罚|判罰|得分")
WARNING = re.compile(r"^(?:都|大家|你们|你們|先|请|請)*别[动碰急]|^(?:都|大家|先|請)*別[動碰急]")
TEASER = re.compile(r"预告|預告|马上|馬上|下一[轮局集關关]|下期|即将|即將|快要|先休息")
GRAMMAR = re.compile(
    r"你们|你們|反而|不是|结果|結果|其实|其實|原来|原來|以为|以為|刚才|剛才|先生|小姐|"
    r"已经|已經|知道|看见|看見|有人|有什么|有什麼|不会|不會|想要|谁来|誰來|但是|怎么|怎麼|"
    r"肯定|一定|说好|說好|自己|第一[个位次個位]|开始|開始|负责|負責|应该|應該|那个|那個|现在|現在")
NON_CONTENT = frozenset("这這那的了呢吧还還我你他她它和在是有说說会會可不就也都没沒要得让讓一上下着著给給谁誰再去看到为為才个個真好做出能把来來对對又到去们們能里裡很先多么麼样樣")
NUMBER = re.compile(r"^[一二三四五六七八九十两兩\d]+$")


@dataclass(frozen=True)
class Features:
    text: str
    words: frozenset
    pairs: frozenset
    actors: tuple
    verbs: frozenset
    setup: bool
    promise: bool
    turn: bool
    reply: bool
    explicit_return: bool
    empty: bool


def _word_set(text, tagger):
    # The existing subtitle POS cache is shared with segmentation and glossary tools.
    if tagger is None:
        return (), ()
    try:
        result = tagger(text, HMM=False)
    except (ImportError, OSError, ValueError):
        return (), ()
    actors = []
    verbs = set()
    for i,part in enumerate(result):
        word, flag = part.word.casefold(), part.flag
        if not word or word in NON_CONTENT or NUMBER.fullmatch(word) or GRAMMAR.fullmatch(word) or STOP.fullmatch(word):
            continue
        # POS is not a hard gate on meaning. A potential object following
        # a transitive verb may have been tagged as a modifier by the lexicon.
        nominal = flag=="d" and i>0 and result[i-1].flag[0] in "vq" and len(word)>1
        if flag.startswith("n") or flag in ("eng", "vn", "s") or nominal:
            actors.append(word)
        if flag.startswith("v"):
            verbs.add(word)
    return tuple(actors), frozenset(verbs)


def _features(raw, tagger):
    text = raw.strip()[:300]
    sentence = _words(text)
    parts = [p for term in STOP.split(sentence) for p in GRAMMAR.split(term)]
    pairs = {p[i:i+2] for p in parts for i in range(len(p)-1)
             if not all(c in NON_CONTENT for c in p[i:i+2]) and not NUMBER.fullmatch(p[i:i+2])}
    actors, verbs = _word_set(text, tagger)
    words = set(actors) | set(verbs)
    challenge = bool(CHALLENGE.search(text))
    resolved = bool(RESOLVED.search(text) or CHANGE.search(text))
    if (challenge or FORECAST.search(text)) and not PIVOT.search(text):
        resolved = False
    return Features(sentence, frozenset(words), frozenset(pairs), actors, frozenset(verbs),
                    bool(challenge or SETUP.search(text) or EXPECT.search(text)),
                    bool(challenge or PROMISE.search(text) or OPEN.search(text)),resolved, bool(REACTION.search(text)),
                    bool(RETURN.search(text)), bool(not sentence or ROUTINE.search(text)
                    or FILLER.fullmatch(sentence)))


def _same_perspective(first, second):
    """If the speaker changes, I → you, you → I may still be agreement."""
    if not first.speaker_id or not second.speaker_id or first.speaker_id==second.speaker_id:
        return False
    a,b = ROLES.search(first.text[:300]), ROLES.search(second.text[:300])
    return bool(a and b and {a[1],a[3]}=={"我","你"} and a.groups()==b.groups()[::-1])


def _opposite(a, b):
    """Compare grammatical roles and shared predicates, including actors absent from ROLES."""
    if a.empty or b.empty or a.text == b.text or len(a.text) < 4 or len(b.text) < 4:
        return None
    if PROCEDURE.search(a.text + b.text) or CALIBRATION.search(a.text + b.text):
        return None
    # A participant name may be tagged as a verb. Check the structure
    # A–predicate–B / B–predicate–A without relying on a list of names.
    for size in range(2,min(13,len(a.text)-2,len(b.text)-2)):
        left = a.text[:size]
        if not b.text.endswith(left):
            continue
        for other in range(2,min(13,len(a.text)-size,len(b.text)-size)):
            right = b.text[:other]
            if right==left or not a.text.endswith(right):
                continue
            x,y = a.text[size:-other],b.text[other:-size]
            if (x==y and 1<=len(x)<=8 and not re.search(r"不是|并非|不|没|沒有|非|和|与|與|或|以及|还是|還是",x)
                    and (any(v in x for v in a.verbs & b.verbs)
                         or re.fullmatch(r"(?:正在|在|负责|負責|一直在).{1,4}",x))):
                return Contrast(.855,f"角色反差，{left}和{right}互换了「{x}」的主客位置")
    common = sorted(a.verbs & b.verbs, key=lambda w: (-len(w), w))
    shared = set(a.actors) & set(b.actors)
    for verb in common:
        if verb in ("成为", "作为", "不是", "表示", "需要"):
            continue
        actors = sorted((q for q in shared if q != verb),key=lambda q:(a.text.find(q),q))
        if len(actors) < 2:
            continue
        left, right = actors[0], actors[-1]
        if (a.text.find(left) < a.text.find(verb) < a.text.find(right)
                and b.text.find(right) < b.text.find(verb) < b.text.find(left)
                and not re.search(r"不|没|沒|没有|並非|并非",a.text+b.text)):
            return Contrast(.86, f"角色反差，{left}和{right}互换了「{verb}」的主客位置")
    # One actor allows or denies the *same* action, not two unrelated sentences.
    for allow, deny in (("允许|允許|同意|准许|准許|可以|只准", "禁止|拒绝|拒絕|不准|不许|不許|不可以"),
                        ("开放|開放|营业|營業", "关闭|關閉|停业|停業")):
        first, second = re.search(allow,a.text), re.search(deny,b.text)
        if not first or not second or re.search(r"不|没|沒",a.text[:first.start()]):
            continue
        l, r = a.text[first.end():], b.text[second.end():]
        if (len(a.text[:first.start()])>=2 and a.text[:first.start()]==b.text[:second.start()]
                and l==r and "不" not in l):
            return Contrast(.84, f"同一对象的规则反差，{first[0]}变成{second[0]}")
    return None


def _turns(cues, indices):
    labels = [cues[i].speaker_id for i in indices]
    return sum(bool(a and b and a != b) for a,b in zip(labels,labels[1:]))


def _window(feats, start, stop, *, contrast=False):
    chunk = feats[start:stop]
    text = "".join(f.text for f in chunk)
    # A number can describe the reaction without being the fact in
    # dispute. Keep factual corrections in the premise or answer and
    # procedural details anywhere, including the last line.
    claim = chunk[:-1] if len(chunk)>=3 and not chunk[-1].turn else chunk
    correction = (any(ROUTINE_DETAIL.search(f.text) for f in chunk)
                  or any(QUANTITY.search(f.text) for f in claim))
    testing = CALIBRATION.findall(text)
    # An ordinary factual correction with no consequence is not a resolved event.
    compact = len(chunk) <= 3
    # "Next time I will NOT do it again" is a commitment. The adverb
    # "again" alone does not announce a deferred result in a negative clause.
    negative_pledge = (len(chunk)==1 and chunk[0].promise and
               re.search(r"(?:不|不会|不會|不敢|不打算|不准|不许|不許)再",text))
    negative = (bool(ROUTINE.search(text)) or bool(PROCEDURE.search(text) and not any(f.reply for f in chunk))
                or len(testing) >= 2 or bool(testing and re.search("收到|清楚|够响|夠響|调低|調低|录音|錄音",text))
                or bool(LATER.search(text) and not negative_pledge and not any(f.turn for f in chunk))
                or bool(TEASER.search(text) and not contrast and not any(f.turn for f in chunk))
                or bool(compact and correction and not any(f.explicit_return for f in chunk)
                        and any(f.setup for f in chunk[:2])
                        and not chunk[-1].reply and not chunk[0].promise))
    return negative


def _chains(cues):
    """Keep complete short exchanges; long uninterrupted speech is examined in bounded neighbourhoods."""
    first = 0
    for i in range(1,len(cues)+1):
        if i == len(cues) or cues[i].start_ms-cues[i-1].end_ms >= 2000:
            yield first,i
            first = i


def _consequence(feats, match, first, stop):
    for j in range(first+1,stop):
        if j in match:
            return j, match[j].reason, min(.84,match[j].score)
        if feats[j].turn and any(f.setup or f.promise for f in feats[first:j]):
            return j, "前面的预期与后面的说法不同", .755
    return None


def _tokens(f):
    return f.pairs | f.words


def _topic(a, after, df, size):
    shared = _tokens(a) & set().union(*(_tokens(f) for f in after))
    rare = {t for t in shared if df[t] <= max(4, size*.016) and not NUMBER.fullmatch(t)}
    long = [s for s in rare if len(s)>=2 and not re.fullmatch(r"[银銀金黑红紅蓝藍白黄黃绿綠紫灰橙]色",s)]
    if long:
        match = min(long,key=lambda t:(df[t],-len(t),t))
        return .40 + .04*min(2,len(long)-1), match
    single = [t for t in rare if len(t)==1]
    if single:
        t = min(single,key=lambda t:(df[t],t))
        return .20, t
    return 0., ""


def _implicit_payoff(cues, feats, j, first, end, df):
    """An action can be reported without the literal words 'it turned out'.

    Look for two distinct parts of the original proposition referred to by
    different turns. Two overlapping pieces of one noun count only once.
    A change or rhetorical response must be followed by an actual reply.
    """
    if end-first<3 or not _turns(cues,range(first,end)):
        return None
    opening = feats[j]
    subjects = {w for w in topic_terms(opening) if df[w]<=max(4,len(cues)*.016)
                and not (GRAMMAR.search(w) or STOP.search(w) or NUMBER.fullmatch(w)
                         or all(c in NON_CONTENT for c in w))}
    if len(subjects)<2:
        return None
    positions = {}
    for word in sorted(subjects,key=lambda w:(-len(w),w)):
        start = opening.text.find(word)
        if start>=0:
            positions[word] = (start,start+len(word))
    references = []
    for i in range(first,end-1):
        f = feats[i]
        if f.empty:
            continue
        for word,span in positions.items():
            if word not in _tokens(f):
                continue
            previous = next((entry for entry in references if entry[0]!=i
                             and (entry[2][1]<=span[0] or entry[2][0]>=span[1])),None)
            if previous:
                a = previous[0]
                text = cues[a].text+" "+cues[i].text
                rhetorical = feats[a].reply and f.reply
                if (not (CHANGE_OF_STATE.search(text) or rhetorical)
                        or not (feats[a].reply or f.reply or feats[end-1].reply
                                or feats[a].explicit_return or f.explicit_return)
                        or FORECAST.search(cues[i].text) or PROCEDURE.search(text)):
                    continue
                return i,previous[1],word
            references.append((i,word,span))
    return None


@dataclass
class Discourse:
    matches: dict
    episodes: dict
    rejected: set
    review_order: list
    report: dict


def _retrieval(cues, feats, matches, vectors, df, max_seconds, checkpoint):
    """Bounded postings across the recording. No pairwise scan of the whole transcript."""
    postings = defaultdict(lambda:deque(maxlen=8))
    active = deque(maxlen=20)
    found = {}
    rejected = set()
    count = len(cues)
    distinguishable = len({c.speaker_id for c in cues if c.speaker_id})>1
    cursor = 0
    decisions = Commitments()
    rare_limit = max(4,count*.016)

    def remember_until(at):
        nonlocal cursor
        # Advance in source order, even during hours of uninterrupted speech.
        # Do not let future cues or a later answer create their own antecedent.
        while cursor < at:
            j = cursor
            cursor += 1
            if not j%512:
                checkpoint("正在查找前文", 43)
            f = feats[j]
            if DENIES.search(f.text):
                decisions.record(j,cues[j].speaker_id,f,denied=True)
                continue
            if not f.promise or j in rejected or f.empty or len(f.text)<6:
                continue
            conditional = re.search(r"如果|一旦|假如|要是|万一|萬一|只要|谁先|誰先",f.text)
            if f.turn and not conditional:
                continue
            decisions.record(j,cues[j].speaker_id,f,denied=False)
            active.append(j)
            for token in _tokens(f):
                if df[token] <= max(4,count*.016):
                    postings[token].append(j)

    for seq,(begin,stop) in enumerate(_chains(cues)):
        if not seq%128:
            checkpoint("正在对照前因、结果和回应", 43)
        if stop-begin <= 7:
            windows = [(begin,stop)]
        else:
            windows = []
            for i in range(begin,stop):
                f = feats[i]
                if i not in matches and not f.turn and not f.explicit_return:
                    # A rapid exchange can supply its own boundaries even
                    # with no pause or overt 'turn' in the entire recording.
                    if i+2<stop and response_shape(cues,feats,i):
                        windows.append((i,i+3))
                    continue
                first = max(begin,i-3)
                end = min(stop,i+3)
                if f.explicit_return and i+1<stop and feats[i+1].turn:
                    # The following turn will be evaluated with this reminder.
                    continue
                if i>begin and feats[i-1].explicit_return:
                    first = i-1
                elif f.explicit_return:
                    first = i
                if end>i+2 and not (feats[i+2].turn or feats[i+2].reply or feats[i+2].explicit_return):
                    end = i+2
                windows.append((first,end))
            # Retrieval commits and cancellations move strictly forward.
            windows = sorted(set(windows))
        for index,(first,end) in enumerate(windows):
            if not index%128 and index:
                checkpoint("正在检查连续对白",43)
            remember_until(first)
            if _window(feats,first,end,contrast=any(i in matches for i in range(first+1,end))):
                rejected.update(range(first,end))
                continue
            tail = feats[first:end]
            if len(tail)<2:
                continue
            # A transcribed laugh can close a linked story. It cannot create
            # one by itself or substitute for an acoustic observation.
            if len({f.text for f in tail if not f.empty})<2 and not (
                    active and tail[0].turn and any(f.empty and f.reply for f in tail[1:])):
                continue
            # A recall question is not an independent premise. Honour an
            # explicit retraction before inferring a local twist from it.
            if (decisions.denied_reminder(tail[0]) and QUESTION.search(cues[first].text)
                    and not any(k in matches for k in range(first+1,end))):
                rejected.update(range(first,end))
                continue
            direct = _consequence(feats,matches,first,end)
            if direct:
                key,why,strength = direct
                # A question, offer or challenge immediately before a reply belongs to the exchange.
                start = max(first,key-1)
                while start>first and (feats[start-1].setup or feats[start-1].promise or
                                       (key-start<2 and key-first<=2 and cues[start].speaker_id
                                        and cues[start-1].speaker_id != cues[start].speaker_id)):
                    start -= 1
                last = min(end-1,key+3)
                # Compare subject matter across the entire exchange. This is
                # supporting evidence only; a topic match alone is not a joke.
                sem, pair = vectors.related(feats[start].words,
                            set().union(*(f.words for f in feats[key:last+1])))
                if sem:
                    why += f"，词向量联系「{pair}」"
                if not (last==key and key not in matches and CORRECTION.search(cues[key].text)):
                    found.setdefault(key,Episode(start,key,last,why,strength,semantic=sem,turns=_turns(cues,range(start,last+1)),twist=True))
            if not active or not (any(f.turn or f.explicit_return or f.reply for f in tail)
                                  or (len(tail)>=3 and response_shape(cues,feats,first))):
                continue
            # Search earlier commitments that share unusual subject matter. A speaker's
            # identity or one common adjective is never enough to join distant scenes.
            candidates = set(list(active)[-4:])
            for f in tail:
                for t in _tokens(f):
                    candidates.update(postings.get(t,()))
                    for neighbour in vectors.aliases.get(t,()):
                        candidates.update(postings.get(neighbour,()))
            scored = []
            for j in sorted(candidates):
                setup = feats[j]
                if decisions.revoked(j,cues[j].speaker_id,setup,tail):
                    continue
                gap = cues[first].start_ms - cues[j].end_ms
                if gap<2000 or not 40 <= cues[j].end_ms-cues[j].start_ms <= 30000:
                    continue
                nearby = first-j<=4 and gap<=90000
                echo = any(f.explicit_return for f in tail)
                overlap, term = _topic(setup,tail,df,count)
                sem, match_words = vectors.related(setup.words, set().union(*(f.words for f in tail)))
                same = bool(distinguishable and cues[j].speaker_id and any(
                    cues[j].speaker_id==cues[k].speaker_id for k in range(first,end)))
                # A reminder followed only by another question is not a
                # resolution. Check the downstream action independently.
                completed = any(CHANGE_OF_STATE.search(cues[i].text) and not FORECAST.search(cues[i].text)
                                for i in range(first,end))
                outcome = any(f.turn for f in tail) or (echo and completed and any(f.reply for f in tail))
                implicit_result = None
                if overlap and not any(f.turn for f in tail):
                    implicit_result = _implicit_payoff(cues,feats,j,first,end,df)
                    outcome = outcome or bool(implicit_result)
                state = None
                if overlap>=.4 and not nearby and not implicit_result and not direct:
                    state = realized_return(cues,feats,j,first,end,df,rare_limit)
                    outcome = outcome or bool(state)
                if not outcome and not (nearby and (overlap or sem) and tail[-1].reply):
                    continue
                lexical = overlap>=.40
                subject = ""
                if not nearby:
                    # A crossing bigram ("need to f[ind]") is particularly
                    # unreliable after a topic change. Require a real shared
                    # noun/action, or a distinct semantic echo of a commitment.
                    nouns = set(setup.actors) & {q for f in tail for q in f.actors}
                    exact = any(len(q)>=2 and df[q]<=max(4,count*.016) for q in nouns)
                    action = any(len(q)>=2 and df[q]<=max(4,count*.016)
                                 for q in setup.verbs & set().union(*(f.verbs for f in tail)))
                    # With no POS tagger, two corroborating bigrams or one
                    # exact bigram repeated in *both* answer and response
                    # are stronger evidence than a function-word fragment.
                    repeated = (not setup.words and echo and
                                (overlap>=.44 or sum(term in f.text for f in tail)>=2))
                    subject = shared_subject(setup,tail,df,rare_limit) if overlap>=.4 else ""
                    if subject:
                        term = subject
                    # When the tagger splits an uncommon name, align the
                    # repeated multi-character surface in a supported return.
                    supported = bool(subject and (state or implicit_result or (echo and (
                            len(subject)>=3 or sum(subject in f.text for f in tail)>=2))))
                    lexical = overlap>=.40 and (exact or (action and echo) or repeated or supported)
                    if not lexical and not implicit_result and not (sem>=.41 and echo):
                        continue
                # A fresh expectation in the intervening exchange has priority
                # over a generic promise. An implicit result needs a second
                # contextual cue, such as a verdict followed by its consequence.
                verdict = any(VERDICT.search(f.text) for f in tail)
                implicit = (nearby and not direct and first-j<=2 and setup.promise and outcome
                            and (echo or verdict) and len(setup.text)>=8)
                if not (overlap or sem>=.41 or implicit):
                    continue
                if direct and not echo and overlap<.4 and sem<.55:
                    continue
                # One intervening cue can be the bridge to an implicit punchline.
                # Keep the association tentative unless shared content confirms it.
                # Never boost a semantic-only link for a partial match across
                # a word boundary. The gap breaks ties, not absolute admission.
                topic_weight = overlap if lexical or nearby else 0.
                strength = (.19*setup.promise + .11*same + .12*echo + .16*outcome +
                            .12*nearby + topic_weight + .19*sem)
                if strength < .58 and not implicit:
                    continue
                content = bool(term) and ((term in setup.words and any(term in f.words for f in tail))
                                          or (not nearby and term==subject))
                reason = (f"语义关联「{match_words}」" if match_words and not content else
                          f"呼应「{term}」" if term and (content or len(term)>2) else
                          "前面的条件可能在这里应验，请核对")
                distance = 0. if lexical or nearby else .115*log1p(gap/60000.)
                if implicit_result:
                    reason = f"分别接回「{implicit_result[1]}」和「{implicit_result[2]}」，请核对因果"
                if state:
                    reason = state.reason
                inferred_key = implicit_result[0] if implicit_result else state.key if state else None
                scored.append((strength-distance,j,reason,sem,strength-.19*sem-.11*same,inferred_key))
            if not scored:
                continue
            scored.sort(reverse=True)
            if len(scored)>1 and scored[0][0]-scored[1][0]<.045:
                continue
            _,j,relation,semantic,textual,inferred_key = scored[0]
            key = next((i for i in range(first,end-1) if feats[i].turn),first)
            if inferred_key is not None:
                key = inferred_key
            elif first<end-2 and not feats[key].turn:
                # A setting detail may precede the actual return. Attribute the
                # key line to the strongest echo, not the whole block's first cue.
                key = max(range(first,end-1),key=lambda i:(
                    _topic(feats[j],(feats[i],),df,count)[0],i>first and feats[first].explicit_return))
                if key==first and (feats[first].explicit_return or
                                   (feats[first].setup and feats[first+1].explicit_return)):
                    key += 1
            last = min(key+3,end-1)
            if last<=key:
                continue
            # One compact exchange may include an isolated bridge. Never join
            # unrelated intervening conversations or pad minutes of a recording.
            between = first-j-1
            # An explicit reminder reopens the scene. With no bridge and
            # more dead space than the retained exchange, do not include the
            # pause in a cut solely because there were no intervening cues.
            voiced = cues[j].end_ms-cues[j].start_ms + cues[last].end_ms-cues[first].start_ms
            reopened = between==0 and feats[first].explicit_return and cues[first].start_ms-cues[j].end_ms>voiced
            compact = (not reopened and between<=1 and cues[last].end_ms-cues[j].start_ms<=min(60000,max_seconds*1000)
                       and (not between or (not feats[j+1].turn and
                           (not feats[j+1].promise or WARNING.search(feats[j+1].text))
                           and not _window(feats,j+1,j+2))))
            # A reminder that starts a new topic can be spoken less than
            # two seconds after a different commitment. Do not include that
            # unrelated turn just because it belongs to the same speech run.
            start = j if compact else first
            if not compact:
                reminder = next((k for k in range(first,key+1) if feats[k].explicit_return),None)
                if (reminder is not None and reminder>first
                        and not _topic(feats[j],feats[first:reminder],df,count)[0]):
                    start = reminder
            prior = None if compact else j
            lead = None
            if (j and feats[j-1].setup and re.search(r"[?？]",cues[j-1].text)
                    and 0 <= cues[j].start_ms-cues[j-1].end_ms < 1800
                    and j-1 not in rejected and not feats[j-1].empty
                    and _topic(feats[j], (feats[j-1],), df, count)[0]>=.4):
                # The proposition may be an answer. Keep its own question
                # instead of publishing an orphaned "yes" as the explanation.
                if compact and cues[last].end_ms-cues[j-1].start_ms<=60000:
                    start = j-1
                else:
                    start,prior,lead = (first if compact else start),j,j-1
            intro = [] if prior is None else ([lead,j] if lead is not None else [j])
            prefix = cues[j].end_ms-cues[intro[0]].start_ms if intro else 0
            if prefix>30000 or cues[last].end_ms-cues[start].start_ms+prefix > max_seconds*1000:
                continue
            indices = intro + list(range(start,last+1))
            # The retrieval score chooses the link. Give speaker and vector
            # evidence their own auditable weights exactly once in the mix.
            event = Episode(start,key,last,"前因与后续回收",.82+min(.055,.05*textual),
                            j,relation,semantic,prior,_turns(cues,indices),True,lead)
            if key not in found or found[key].score < event.score:
                found[key] = event
    return found,rejected


def analyze(cues, matches, peaks, max_seconds, checkpoint):
    from .highlight_vectors import WordSpace
    from .highlight_acoustics import review_priorities
    try:
        from ..subtitle_rules.word_tags import pos_tags
        if cues:
            pos_tags("分析",HMM=False)
        tagger = pos_tags
    except (ImportError,OSError,ValueError):
        tagger = None
    @lru_cache(maxsize=8192)
    def features(text):
        return _features(text,tagger)
    feats = []
    df = Counter()
    for i,c in enumerate(cues):
        if not i%256:
            checkpoint("正在分辨对话中的人物与动作",41)
        f = features(c.text[:300])
        feats.append(f)
        df.update(_tokens(f))
        if i and _same_perspective(cues[i-1],c):
            matches.pop(i,None)
        elif i and i not in matches and 0<=c.start_ms-cues[i-1].end_ms<2000:
            hit = _opposite(feats[i-1], f)
            if hit:
                matches[i] = hit
    vectors = WordSpace.load(feats,df,checkpoint)
    episodes,rejected = _retrieval(cues,feats,matches,vectors,df,max_seconds,checkpoint)
    order = review_priorities(cues,peaks,episodes,matches,rejected)
    report = dict(tokenizer="词性分析" if tagger else "词性不可用，使用字词匹配",
                  semantics=vectors.status, vectors=len(vectors.rows), aliases=len(vectors.aliases), linked=sum(
                      e.setup is not None for e in episodes.values()), filtered=len(rejected))
    return Discourse(matches,episodes,rejected,order,report)
