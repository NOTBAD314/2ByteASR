"""Local event grammar. Predicates, their objects and reactions bind independently."""
from __future__ import annotations

from dataclasses import dataclass
import re

# Each row is one predicate, not a mapping from a query to an answer.
ACTIONS = (
    ("關", "關閉", "關上", "關掉", "關起來", "合上", "闔上", "掩上", "扣上", "蓋上", "拉上", "閉上"),
    ("開", "打開", "開啟", "推開", "拉開", "掀開", "敞開", "開了"),
    ("拿", "拿起", "撿起", "拾起", "取出", "拿走", "抓起", "拿到", "取走"),
    ("放下", "擱下", "丟下", "扔掉", "放回", "丟掉"),
    ("撞", "撞到", "撞上", "碰到", "碰上"),
    ("打破", "摔碎", "打碎", "砸碎", "砸破"),
    ("按", "按下", "觸發", "啟動"),
    ("看見", "看到", "發現", "瞧見", "遇見"),
    ("聽見", "聽到", "聽著"),
)
# Resultative complements that are ambiguous before their object.
POST_ONLY = {"關": ("帶上", "帶好", "帶起來", "關緊", "關好", "合起來")}
REACTIONS = (
    ("受驚", "驚嚇", "嚇", "驚到", "嚇到", "嚇壞", "驚慌", "受到驚嚇", "被嚇", "害怕", "嚇一跳", "嚇了一跳", "被嚇到", "嚇得半死", "嚇死", "嚇死了", "受了驚", "心臟都要跳出來"),
    ("笑", "大笑", "笑聲", "笑了", "爆笑", "哈哈", "笑出聲", "笑瘋"),
    ("尖叫", "喊叫", "大叫", "慘叫", "驚叫", "尖叫聲", "叫出聲"),
    ("逃跑", "跑掉", "跑了", "逃走", "逃命", "拔腿就跑", "溜了", "轉身就跑"),
    ("哭", "大哭", "哭泣", "掉眼淚", "流淚", "哭了"),
    ("生氣", "發火", "暴怒", "氣炸", "惱火"),
    ("愣住", "呆住", "發愣", "傻眼", "看傻", "愣了"),
    ("摔倒", "跌倒", "摔跤", "摔了一跤", "跌了一跤"),
)
SCRIPT = str.maketrans("带盖闭紧来启捡丢扔摔键钥灯坏觉气发疯见动转听触碰吓关门惊声",
                       "帶蓋閉緊來啟撿丟扔摔鍵鑰燈壞覺氣發瘋見動轉聽觸碰嚇關門驚聲")
NEGATIVE = re.compile(r"(?:沒(?:有|能|被)?|未曾?|不(?:要|敢|是|會|能|想)?|別|禁止|並非|假裝|如果|要是|差點)(?:再|真|真的|被|把|將|讓|給|我|他|你|她|人|太|會|有|去|能|敢|想|所|又|要|很){0,6}$")
BRIDGE = r"(?:怎麼|怎么|為何|为何|居然|竟然|莫名其妙|不小心|剛剛|刚刚|已經|已经|忽然|一下|突然|一下子|直接|猛地|一下|就|才|又|給|被|讓|把|將|我|他|她|你|地|了|一|這|那|個|扇|大|小|電|的|去|緊緊|用力|順手){0,6}"


def alternatives(words):
    return "(?:" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + ")"


@dataclass(frozen=True)
class Intent:
    noun: str
    predicate: re.Pattern
    reaction: re.Pattern

    def explain(self, text):
        text = text.translate(SCRIPT)
        for action in self.predicate.finditer(text):
            if NEGATIVE.search(text[:action.start()]) or text[action.end():].startswith(("不上", "不開", "不了")):
                continue
            for reaction in self.reaction.finditer(text, action.end(), action.end()+36):
                gap = text[action.end():reaction.start()]
                if re.search(r"[。！？!?].*[。！？!?]|但是|卻沒|並沒", gap):
                    break
                if NEGATIVE.search(gap) or text[reaction.end():].startswith(("不到", "不著")):
                    continue
                return (f"動作「{action[0]}」與反應「{reaction[0]}」", max(1, 36-len(gap)))
        return None


def parse_intent(word):
    text = word.translate(SCRIPT).strip("，,。！？!?")
    text = re.sub(r"^(?:那段|有人在|有人把|有人|誰把|誰|把|將)", "", text)
    text = re.sub(r"(?:了|的片段|我了|我|他|她|大家)$", "", text)
    text = re.sub(r"被(?=" + alternatives(tuple(w for g in ACTIONS for w in g)) + ")", "", text)
    if not 3 <= len(text) <= 48:
        return None
    for group in REACTIONS:
        ending = next((w for w in sorted(group, key=len, reverse=True) if text.endswith(w)), None)
        if not ending:
            continue
        prefix = re.sub(r"(?:，|,|然後|讓|使|被|把|我|他|她|人|突然|就|很|嚇得|引起|導致)+$", "", text[:-len(ending)])
        for verbs in ACTIONS:
            post = verbs + POST_ONLY.get(verbs[0], ())
            front = re.fullmatch(alternatives(verbs) + r"(?:了)?([\u3400-\u9fffA-Za-z0-9]{1,12})", prefix)
            back = re.fullmatch(r"(?:把|將)?([\u3400-\u9fffA-Za-z0-9]{1,12}?)" + alternatives(post), prefix)
            if not (front or back):
                continue
            noun = (front or back)[1]
            if len(noun) > 10 or NEGATIVE.search(noun) or re.search(r"沒有|不要|沒被|並未", noun):
                continue
            n = re.escape(noun)
            pattern = alternatives(verbs) + BRIDGE + n + "|" + n + BRIDGE + alternatives(post)
            return Intent(noun, re.compile(pattern), re.compile(alternatives(group)))
    return None
