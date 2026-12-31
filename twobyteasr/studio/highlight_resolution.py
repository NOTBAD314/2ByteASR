"""Consequence and cancellation checks on a small, source-ordered exchange.

An entity is a retrieval cue, not a verdict. A distant event may return with
one mention, a completed action, a speaker reacting to the change, and an
answer from the original participants. All offsets refer to actual cues.
"""
from __future__ import annotations

from dataclasses import dataclass
import re


DENIES = re.compile(
    r"(?:没有|沒有|不曾|从(?:来)?没|從(?:來)?沒|并未|並未|没|沒|未曾)"
    r"(?:有)?(?:说|說|约|約|答应|答應|保证|保證|承诺|承諾|许诺|許諾|同意)"
    r"|(?:撤回|取消|收回|作废|作廢).{0,20}(?:承诺|承諾|赌约|賭約|规定|規定|约定|約定|决定|決定|这句话|這句話)"
    r"|(?:承诺|承諾|赌约|賭約|约定|約定).{0,8}(?:作废|作廢|取消|不算数|不算數)")
OPEN = re.compile(r"答[应應]|承[诺諾]|[许許][诺諾]|[发發]过誓|[发發]過誓|倘若|若是")
QUESTION = re.compile(r"[?？]|[吗嗎呢]$|[谁誰]|哪[个個]|怎[么麼]|[为為]什[么麼]")
HYPOTHESIS = re.compile(
    r"可能|也[许許]|好像|猜|[应應][该該]|打算|假[如设設]|要是|如果|一旦|准[备備]|希望|明天|下(?:次|周|星期)|"
    r"[还還]没|[还還]沒|会不会|會不會|能不能|要不要|[没沒]有[发發]生|[没沒]准|想不想")
FINISHED = re.compile(r"[了啦喽囉](?:[嘛吧呀啊呢哦哇噢]*)(?:[，。！？,!?]|$)|已[经經]|剛剛|刚刚|刚才|剛才"
                      r"|[变變]成|[开開]始|[总總]算|[终終]於|终于|不[见見]了|再也不|[装裝]不下")
EMPHASIS = re.compile(
    r"[为為]什[么麼]|怎[么麼]|[谁誰]|哪[里裡兒儿]|[难難]道|[连連].{1,18}[都也]|(?:[整全]|每).{1,14}[都也]|"
    r"(?:[这這]下|只能|只好|干脆|乾脆|[还還]得)|[竟居]然|[这這]也|[！!]|也太|[难難]怪|怪不得|[比更].{1,15}[重高大多少快慢]")
DIRECTIVE = re.compile(r"^(?:[请請]|快|那就|只好|先|得|要不|[赶趕][紧緊]|[这這]下)|吧[。！!]?$")
COLOR = re.compile(r"[银銀金黑紅红蓝藍白黄黃绿綠紫灰橙]色")
FREQUENT = re.compile(
    r"大家|今天|[现現]在|[这這那]个|[这這那]個|[这這那]里|[这這那]裡|[记記]得|以前|之前|[发發]生|[应應][该該]|"
    r"可以|已[经經]|[说說][过過]|[约約]好|[说說]好|[为為]什[么麼]|怎[么麼]|[还還]有|[没沒]有|什么|什麼|"
    r"[结結]果|[负負][责責]|[这這]次|[他她我你]们|[他她我你]們|一起|[东東]西|保[证證]|[确確][认認]")
GRAMMATICAL = frozenset("我你她他它地个個把拿那这這再又就的着著了啊呀是吗嗎哪谁誰来來去也有和与與让讓被在要会會不好到还還給给将將")


def topic_terms(f):
    """Content postings for denials and for a tagger that split a rare CJK name."""
    return {w for w in f.words | f.pairs if 2<=len(w)<=16 and not w.isnumeric()
            and not COLOR.fullmatch(w) and not FREQUENT.search(w)
            and (w in f.actors or not any(c in GRAMMATICAL for c in w))}


def shared_subject(a, turns, df, maximum):
    """Look for corroboration without enumerating every string pair.

    Restore the full surface word when raw character pairs are the only
    available tags. A two-character overlap at a verb boundary is too weak.
    """
    overlap = topic_terms(a) & set().union(*(topic_terms(b) for b in turns))
    options = set()
    nouns = set(a.actors) & {word for b in turns for word in b.actors}
    for part in overlap:
        if df[part]>maximum:
            continue
        # A noun in one phrase may occur inside a compound verb in
        # the other. Two independent turns repeating the same rare subject
        # can also corroborate an unsegmented name.
        embedded = (part in a.actors and any(part in w for t in turns for w in t.words))
        repeated = sum(part in t.text for t in turns)>=2
        if part in nouns or embedded or repeated:
            options.add(part)
        start = a.text.find(part)
        if start<0:
            continue
        b = start + len(part)
        while b<len(a.text) and b-start<14 and a.text[b-1:b+1] in overlap:
            b+=1
        word = a.text[start:b]
        if len(word)>=3 and any(word in x.text for x in turns):
            options.add(word)
    return min(options,key=lambda w:(-len(w),w)) if options else ""


@dataclass(frozen=True)
class Resolution:
    key: int
    topic: str
    reason: str


def response_shape(cues, feats, i):
    """A completed action with an expressive response and a separate reply.

    Evaluate only a bounded triad. The topic and original speaker still
    need verification against an earlier proposition before accepting it.
    """
    left, mid, tail = cues[i:i+3]
    if (not mid.speaker_id or not left.speaker_id or not tail.speaker_id
            or left.speaker_id==mid.speaker_id or mid.speaker_id==tail.speaker_id
            or any(f.empty or len(f.text)<4 for f in feats[i:i+3])
            or len({f.text for f in feats[i:i+3]})<3):
        return False
    x,y,z = (row.text.strip()[:300] for row in (left,mid,tail))
    if HYPOTHESIS.search(x+y) or DENIES.search(x+y+z):
        return False
    changed = FINISHED.search(x) and not QUESTION.search(x)
    asked = QUESTION.search(x) and FINISHED.search(y) and not QUESTION.search(y)
    if not changed and not asked:
        return False
    # A present-tense marker by itself just timestamps an ordinary update.
    expressive = EMPHASIS.search(y) and not (QUESTION.search(y) and QUESTION.search(z))
    callback = (feats[i+2].reply and DIRECTIVE.search(z)) or feats[i+1].explicit_return
    return bool(expressive or callback)


def realized_return(cues, feats, j, first, end, df, maximum):
    """Recognize one-topic follow-ups without an explicit 'it turned out'.

    Only the cited turn can introduce the changed state. The next speaker
    must respond, and a separate, substantive answer must follow it.
    """
    if end-first<3:
        return None
    owner = cues[j].speaker_id
    if not owner or all(owner != cues[k].speaker_id for k in range(first,end)):
        return None
    for i in range(first,min(end-2,first+2)):
        if not response_shape(cues,feats,i):
            continue
        subject=shared_subject(feats[j],feats[i:i+1],df,maximum)
        if not subject:
            continue
        return Resolution(i+1,subject,"提到「"+subject+"」后出现了变化和追问或回应，请核对前因")
    return None

class Commitments:
    """Forget an older agreement when its speaker explicitly cancels it.

    Only repeated content words participate. A refusal from one speaker
    never cancels a different speaker's commitment to the same object.
    """
    def __init__(self):
        self.cancelled = {}
        self.denied_terms = set()
        self.active = {}

    def record(self, index, speaker, feature, *, denied):
        for term in topic_terms(feature):
            if denied:
                self.cancelled[speaker,term] = index
                self.denied_terms.add(term)
                self.active.get(term,set()).discard(speaker)
            else:
                self.active.setdefault(term,set()).add(speaker)

    def revoked(self, index, speaker, feature, later):
        if not self.cancelled:
            return False
        shared = topic_terms(feature) & set().union(*(topic_terms(f) for f in later))
        return any(self.cancelled.get((speaker,t),-1)>index for t in shared)

    def denied_reminder(self, feature):
        if not self.cancelled or not feature.explicit_return:
            return False
        terms=topic_terms(feature)
        if any(self.active.get(t) for t in terms):
            return False
        return bool(terms & self.denied_terms)
