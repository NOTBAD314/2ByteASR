"""Synthetic long recordings, made the same way every time from a fixed seed.

Every line, name and game below is invented for this repository. The two sets
share no phrase, name or random seed, so a rule tuned on ``dev`` cannot have
seen ``held_out``. ``SHA256`` is what the numbers in the tests were measured on.
"""
from __future__ import annotations

import json
import random
import re

SCHEMA = "long-seam-corpus-v1"
SHA256 = {"dev": "2e391390a82b27c2963b7c1f9ebf6f1ddd83ba656f185ecc220b993f60702aae",
          "held_out": "84d593e427c55c40281df81ceb380f8c84d3d7217ef9e18e183ae6b12d2c691c"}
UNIT = re.compile(r"[A-Za-z0-9]+(?:[.,'’%][A-Za-z0-9]+)*|[\u3400-\u9fff\u3005\u3041-\u3096\u30a1-\u30fa\u30fc]")
SILENCES = {"silence": (30, 110), "pause": (1.2, 6.0), "breath": (.35, 1.1), "tight": (.04, .22)}

# ``a/b`` in a line marks two spellings that sound the same: a recognizer may
# write either one, and a later window need not agree with an earlier one.
POOLS = {
    "dev": {
        "names": {"zh": ["阿洛卡", "白梟", "琉璃", "鐵錘老張", "小滿"], "ja": ["アロカ", "白フクロウ", "ルリ", "ミナト"],
                  "en": ["Aloka", "Snowowl", "Hammer Joe", "Ruri"]},
        "zh": ["{n}快去左邊那個塔", "這個boss還有{d}萬血", "等一下先不要開大招", "我的盾只剩{d}秒了", "你看他又在/再那裡跳舞",
               "剛剛那波其實打得很漂亮啊", "地圖右下角有三個寶箱沒開", "我覺得可以直接推進到第二階段", "他的/得傷害怎麼那麼高",
               "補血補血誰有藥水", "這把武器要{d}顆紅寶石才能升級", "如果他等下往回走我們就從後面繞過去", "哇這個音樂也太好聽了吧",
               "剩下{d}%的血量他會狂暴", "{n}你那邊有沒有看到隊長", "先把小怪清掉再處理那個拿旗子的",
               "昨天直播的時候有人問我這關怎麼過", "其實訣竅就是不要貪那一刀", "這條路走到底會遇到一個賣地圖的老人"],
        "ja": ["{n}ちょっと待ってそっちは危ない", "このボスの体力あと{d}パーセント", "今の避けられたの奇跡じゃない", "右の扉を開けたら絶対何か出てくるよ",
               "回復薬があと{d}個しかない", "さっきの宝箱戻って取りに行こうか", "え今の音なに", "この曲めっちゃ好きなんだよね",
               "{n}が後ろから来てるって言ってたのに", "ここでセーブしておいたほうがいいと思う", "攻撃力より防御力を上げるべきだった"],
        "en": ["{n} watch the left side please", "we only have {d} seconds before the gate closes", "that was the cleanest dodge I have seen all night",
               "don't open that chest it's obviously a trap", "I need like {d} more gems for the upgrade", "okay regroup behind the statue",
               "their/there healer is still alive somehow", "someone in chat said this door leads back to the village",
               "let me finish this fight and then we can read the letters", "the second phase starts when he drops the shield"],
        "mix": ["這個combo要先按skill再接普攻", "{n}說 let's go 我們就衝", "剛剛那個クリティカル太誇張了", "他的HP只剩{d}點我可以 solo",
                "next round 換我當坦克好不好", "這就是所謂的ゲームオーバー嗎"],
        "short": {"zh": ["嗯", "好", "快跑", "來了", "天啊", "可以", "GG"], "ja": ["うん", "やばい", "え", "よし"], "en": ["nice", "wait", "go", "oh no"]},
        "same_sound": {"zh": ["是事實是事實", "有又有右有友", "他他他他他", "哈哈哈哈哈哈哈", "試試試試看", "救救救救我"],
                       "ja": ["ははははは", "きききき気をつけて", "いいいいいや"], "en": ["no no no no no", "go go go go", "two to two to two"]},
        "again": {"zh": ["不要停不要停", "我真的會被你氣死", "往左往左往左", "這關我打了三個小時"], "ja": ["もう一回もう一回", "絶対に許さない"],
                  "en": ["one more time one more time", "I told you so"]},
        "emoji": {"zh": ["贏了😂😂", "好可愛🐰", "謝謝乾爹❤️"], "ja": ["勝った🎉", "かわいい🐰"], "en": ["we did it 🎉", "so cute 🐰"]},
    },
    "held_out": {
        "names": {"zh": ["沈星河", "米可", "黑羽隊長", "豆花", "凌波"], "ja": ["ホシカワ", "ミコ", "クロバネ", "サクヤ"],
                  "en": ["Starriver", "Miko", "Captain Crow", "Tofu"]},
        "zh": ["{n}你先把橋上的守衛引開", "現在距離終點只剩{d}公里", "我賭{d}塊他等等一定會摔下去", "欸這裡居然有隱藏房間", "剛才誰把我的車開走了",
               "這題答案應該是第三個吧", "釣了半天只釣到一隻靴子", "他說完那句話之後整個村子都安靜了", "油門踩到底不要煞車", "倒數{d}分鐘比賽就結束了",
               "上次輸給他是因為我手把沒電", "慢慢來不用急反正時間還很多", "那座山後面就是我們要找的遺跡", "廚房那邊的火快要燒起來了",
               "我先去把{d}個零件撿回來", "聽說打敗他之後會掉一把釣竿", "你再/在按一次看看有沒有反應", "這個角色的/得配音我好像在哪裡聽過"],
        "ja": ["{n}その橋渡っちゃだめだって", "ゴールまであと{d}キロ", "魚が全然釣れないんだけど", "この村の人みんな同じこと言ってる",
               "さっきの答えは三番だったと思う", "ブレーキ踏んだら負けだよ", "鍵は多分台所の引き出しにある", "あと{d}分で試合が終わっちゃう",
               "この場面は何度見ても泣ける", "手紙の続きが気になって仕方ない"],
        "en": ["{n} you take the bridge and I'll take the boat", "the finish line is {d} kilometers away", "I have been fishing for an hour and got one boot",
               "whoever left the oven on just burned the whole kitchen", "press it again and see if anything happens",
               "wait you're/your telling me the mayor was the thief", "we need {d} more parts to fix the engine",
               "he said that and the entire village went quiet", "this is exactly where I crashed last time"],
        "mix": ["把throttle推到底然後別碰brake", "{n}剛剛喊 checkpoint 你沒聽到嗎", "這個エンディング我不能接受", "只差{d}分就能拿到 gold medal",
                "他一直在旁邊唱オープニング"],
        "short": {"zh": ["對", "喔", "糟了", "等等", "真的假的", "漂亮", "OK"], "ja": ["ああ", "すごい", "ん", "だめ"], "en": ["yes", "hmm", "stop", "no way"]},
        "same_sound": {"zh": ["對對對對對", "一一一一起按", "嘻嘻嘻嘻嘻", "是十是四是十", "跑跑跑跑起來"],
                       "ja": ["わわわわわ", "ふふふふふ", "ままま待って"], "en": ["ha ha ha ha ha", "ready ready ready", "four for four for"]},
        "again": {"zh": ["我不是故意的", "左轉左轉左轉", "再給我一次機會", "這跟說好的不一樣"], "ja": ["ちょっと待ってよ", "聞いてない聞いてない"],
                  "en": ["it was not me", "turn around turn around"]},
        "emoji": {"zh": ["第一名🏆", "笑死🤣🤣", "晚安🌙"], "ja": ["優勝🏆", "おやすみ🌙"], "en": ["first place 🏆", "good night 🌙"]},
    },
}

# Free combinations of three parts keep two lines of one recording from being
# the same words by accident; the repeats that matter are said on purpose.
PARTS = {
    "dev": {
        "zh": (["我现在", "你们几个", "{n}等下", "刚刚那只怪", "前面的弓箭手", "队长说他", "这边的机关", "左路的敌人", "我的坐骑", "那个传送门"],
               ["应该会", "好像已经", "千万不要", "突然就", "大概还要{d}秒才", "其实可以", "一直都在", "差一点就", "根本没有"],
               ["绕到城墙后面", "把火把点亮", "掉进陷阱里", "冲过来打我", "换成冰属性", "召唤{d}只骷髅", "挡住这一击", "被毒圈刷到", "打开第二道铁门"]),
        "ja": (["{n}は", "あの敵", "左の兵士", "私の剣", "この橋", "隊長が"], ["たぶん", "もう少しで", "また", "全然", "いきなり"],
               ["壊れそうだよ", "動かなくなった", "倒せると思う", "後ろに下がって", "光り始めたんだけど", "炎を吐いてくるから"]),
        "en": (["the archer", "my shield", "{n}", "that golem", "our whole squad", "the bridge"], ["is about to", "will never", "just tried to", "has to", "can probably"],
               ["fall into the lava", "block the main road", "summon {d} skeletons", "drop a rare sword", "run out of mana", "push the second gate"])},
    "held_out": {
        "zh": (["那辆蓝色的车", "对面的厨师", "{n}刚才", "村口的老婆婆", "我这一竿", "裁判好像", "天上那只鸟", "地下室的灯", "你的赛车", "下一题"],
               ["居然", "可能快要", "怎么又", "根本来不及", "已经连续{d}次", "说不定会", "从来没有", "刚好可以", "只好先"],
               ["撞上护栏", "把鱼放回水里", "超过第一名", "算错了分数", "停在弯道外面", "煮好一锅热汤", "写进日记本", "换上新的轮胎", "找到那把旧钥匙"]),
        "ja": (["青い車", "{n}が", "村のおばあさん", "審判", "地下室の明かり", "次の問題"], ["やっぱり", "そろそろ", "急に", "まだ", "ずっと"],
               ["消えかけてるよ", "追い抜いていった", "スープを作ってる", "間違えたみたい", "鍵を探してるんだって", "曲がれなかったね"]),
        "en": (["the blue car", "{n}", "the old cook", "my fishing rod", "the referee", "the next question"], ["almost", "suddenly", "clearly", "never really", "somehow"],
               ["missed the last corner", "counted {d} extra points", "burned the soup again", "found the rusty key", "broke in two pieces", "passed the leader"])},
}

# recording: (id, languages by weight, speakers, seconds, chance of crosstalk, pause mix)
CALM = dict(silence=.012, pause=.38, breath=.45, tight=.158)
DENSE = dict(silence=0., pause=.04, breath=.33, tight=.63)
PLANS = {
    "dev": [("dev-zh-raid", dict(zh=.8, mix=.2), 3, 1500, .22, CALM), ("dev-ja-horror", dict(ja=1), 2, 1200, .15, CALM),
            ("dev-en-shooter", dict(en=1), 3, 1200, .2, CALM), ("dev-mix-party", dict(zh=.4, mix=.25, ja=.15, en=.2), 4, 1300, .45, DENSE),
            ("dev-zh-nopause", dict(zh=.9, mix=.1), 1, 1300, 0, DENSE), ("dev-zh-marathon", dict(zh=.85, mix=.15), 2, 4200, .12, CALM)],
    "held_out": [("held-zh-race", dict(zh=.8, mix=.2), 3, 1500, .22, CALM), ("held-ja-village", dict(ja=1), 2, 1200, .15, CALM),
                 ("held-en-fishing", dict(en=1), 3, 1200, .2, CALM), ("held-mix-quiz", dict(zh=.4, mix=.25, ja=.15, en=.2), 4, 1300, .45, DENSE),
                 ("held-zh-monologue", dict(zh=.9, mix=.1), 1, 1300, 0, DENSE), ("held-zh-overnight", dict(zh=.85, mix=.15), 2, 4200, .12, CALM)],
}
SEEDS = {"dev": 20261228, "held_out": 90417763}


def spoken_units(line):
    """[(text with its trailing marks, other spellings)] of one line."""
    slots = []
    plain = ""
    cursor = 0
    for found in re.finditer(r"([A-Za-z’']+|[\u3400-\u9fff\u3041-\u30ff])/([A-Za-z’']+|[\u3400-\u9fff\u3041-\u30ff])", line):
        plain += line[cursor:found.start()]
        slots.append((len(plain), found[2]))
        plain += found[1]
        cursor = found.end()
    plain += line[cursor:]
    marks = list(UNIT.finditer(plain))
    other = dict(slots)
    result = []
    for index, found in enumerate(marks):
        stop = marks[index + 1].start() if index + 1 < len(marks) else len(plain)
        begin = found.start() if index else 0
        result.append([plain[begin:stop], other.get(found.start())])
    return result


def recording(rng, pool, parts, script, name, languages, speakers, seconds, crosstalk, pauses):
    voices = [f"P{number + 1}" for number in range(speakers)]
    free = dict.fromkeys(voices, 0)
    rows = []
    clock, talker = 800, voices[0]

    def text_of(kind, language):
        base = language if language != "mix" else rng.choice(("zh", "ja", "en"))
        if kind == "normal":
            line = ("".join if base in ("zh", "ja") else " ".join)(map(rng.choice, parts[language])) \
                if language in parts and rng.random() < .72 else rng.choice(pool[language])
        else:
            line = rng.choice(pool[kind][base])
        name_language = base if language != "mix" else "zh"
        number = rng.choice(("3", "7", "12", "30", "99", "250", "1.5", "3.5", "2,000"))
        line = line.replace("{n}", rng.choice(pool["names"][name_language])).replace("{d}", number)
        return script(line) if base in ("zh", "mix") else line, base

    def say(voice, start, line, kind, base):
        units = spoken_units(line)
        rate = rng.uniform(.9, 1.2)
        moment, marks = 0., [0]
        for text, _other in units:
            core = UNIT.search(text)[0]
            length = (.17 + .035 * len(core)) if re.match(r"[A-Za-z0-9]", core) else .165
            moment += length * rate * rng.uniform(.8, 1.25)
            marks.append(round(moment * 100))
        start = max(start, free[voice] + 40)
        rows.append(dict(speaker=voice, kind=kind, language=base, start_ms=int(start), marks_cs=marks,
                         units=[text for text, _ in units], spellings={str(i): other for i, (_, other) in enumerate(units) if other}))
        free[voice] = start + marks[-1] * 10
        return free[voice]

    while clock < seconds * 1000 - 9000:
        language = rng.choices(list(languages), list(languages.values()))[0]
        kind = rng.choices(("normal", "short", "same_sound", "again", "emoji"), (62, 14, 8, 11, 5))[0]
        line, base = text_of(kind, language)
        stop = say(talker, clock, line, kind, base)
        if kind == "again":
            # The same words, really spoken again: by the same person or by another one.
            for _ in range(rng.choice((1, 1, 2))):
                voice = talker if rng.random() < .6 or speakers == 1 else rng.choice([v for v in voices if v != talker])
                stop = say(voice, stop + rng.randint(60, 520), line, "again", base)
        elif speakers > 1 and rng.random() < crosstalk:
            # Someone talks over the end of the line.
            voice = rng.choice([v for v in voices if v != talker])
            length = stop - rows[-1]["start_ms"]
            line, base = text_of(rng.choice(("normal", "short")), language)
            stop = max(stop, say(voice, stop - round(length * rng.uniform(.2, .9)), line, "crosstalk", base))
        gap = rng.choices(list(pauses), list(pauses.values()))[0]
        clock = stop + round(rng.uniform(*SILENCES[gap]) * 1000)
        if rng.random() < .42:
            talker = rng.choice(voices)
    rows.sort(key=lambda row: (row["start_ms"], row["speaker"]))
    for number, row in enumerate(rows, 1):
        row["id"] = f"u{number:04}"
    rows = [dict(id=row.pop("id"), **row) for row in rows]
    return dict(id=name, language="zh" if "zh" in languages else next(iter(languages)), seconds=float(seconds), utterances=rows)


def corpus(part):
    from twobyteasr.subtitle_rules.chinese_script import to_simplified, to_traditional
    rng = random.Random(SEEDS[part])
    return dict(schema=SCHEMA, set=part, seed=SEEDS[part],
                recordings=[recording(random.Random(rng.random()), POOLS[part], PARTS[part],
                                      # Most recognizers write simplified Chinese; the longest recording is traditional.
                                      to_traditional if plan[3] > 4000 else to_simplified, *plan) for plan in PLANS[part]])


def corpus_bytes(value):
    """The corpus as one JSON text, one recording per line."""
    lines = [json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in value["recordings"]]
    head = json.dumps({key: value[key] for key in ("schema", "set", "seed")}, separators=(",", ":"))
    return (head[:-1] + ',"recordings":[\n' + ",\n".join(lines) + "\n]}\n").encode("utf-8")
