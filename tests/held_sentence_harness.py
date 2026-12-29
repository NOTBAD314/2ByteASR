"""Does a reader of speech recognition replies lose a sentence without saying so? Works for any reader.

This file uses nothing of the app and only Python's own library, so it can be
copied beside another implementation. It invents a recording in fourteen
languages, writes the reply of a recognition service for it, breaks one thing in
the reply and gives it to a reader. The reader answers with

    {"captions": [{"text", "start", "end", "estimated"}],
     "held":     [{"text", "reason", "start", "end", "request", "sent", "exact"}]}

(seconds of the whole recording; ``sent`` as the service sent it, from the start
of the request; ``estimated`` true when the caption's time is not the service's)
and ``problems`` names every rule that is broken:

* every sentence of the reply is a caption or is held, and is held with a reason;
* nothing is said that the reply does not say, and nothing twice;
* a caption lies inside the audio that was sent, and a time the service did not
  give is marked as estimated and lies between the neighbours;
* a held sentence keeps the words and times as they were sent, names the request
  and a range inside it, and calls that range measured only when the service
  measured these very words there.

A program that is not Python is checked through its standard input and output,
one JSON object per line ({"id", "start", "length", "reply"} in, the answer above out):

    python held_sentence_harness.py --command path/to/reader
    python held_sentence_harness.py --adapter package.module:function
    python held_sentence_harness.py --export cases.jsonl
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import unicodedata

START, LENGTH = 100.0, 20.0                       # the request lies inside a longer recording
TIMES = ((1.0, 2.6), (3.2, 4.0), (5.0, 6.2), (8.0, 8.8), (10.0, 11.2))
LANGUAGES = {
    "zh": ("今天天气真的很好", "谢谢大家", "𠮷野家在那边", "谢谢大家", "我们下次再见"),
    "ja": ("今日はとても暑いです", "そうですね", "駅前の店に行きました", "そうですね", "また明日会いましょう"),
    "ko": ("오늘 날씨가 정말 좋네요", "맞아요", "역 앞 가게에 갔어요", "맞아요", "내일 또 만나요"),
    "en": ("The weather is really nice today", "Thank you all", "I'd met José at the café", "Thank you all", "See you next time"),
    "es": ("Hoy hace muy buen tiempo", "Muchas gracias", "¿Fuiste a la tienda de Íñigo?", "Muchas gracias", "Nos vemos mañana"),
    "de": ("Das Wetter ist heute schön", "Vielen Dank", "Wir waren in der Straße", "Vielen Dank", "Bis zum nächsten Mal"),
    "fr": ("Il fait très beau aujourd'hui", "Merci à tous", "On est allés à l'épicerie", "Merci à tous", "À la prochaine fois"),
    "pt": ("Hoje o tempo está ótimo", "Muito obrigado", "Fomos à loja da estação", "Muito obrigado", "Até a próxima"),
    "it": ("Oggi il tempo è bellissimo", "Grazie a tutti", "Siamo andati al caffè", "Grazie a tutti", "Ci vediamo domani"),
    "ru": ("Сегодня очень хорошая погода", "Всем спасибо", "Мы ходили в магазин", "Всем спасибо", "Увидимся в следующий раз"),
    "zh+en": ("我们用 Python 写了一个工具", "OK 没问题", "版本是 3.10", "OK 没问题", "下次 meeting 再说"),
}
# Scripts the app makes no captions in: such a sentence may be held, but not vanish.
OTHER_SCRIPTS = {
    "th": "วันนี้อากาศดีมาก", "ar": "الطقس جميل اليوم", "hi": "आज मौसम बहुत अच्छा है", "he": "מזג האוויר יפה היום",
}
EXTRA = {"zh": "他唱了一首歌", "ja": "彼は歌を歌いました", "ko": "그는 노래를 불렀어요", "en": "He was singing a song",
         "es": "Él cantó una canción", "de": "Er hat ein Lied gesungen", "fr": "Il a chanté une chanson",
         "pt": "Ele cantou uma música", "it": "Ha cantato una canzone", "ru": "Он спел песню", "zh+en": "他打开了 terminal 窗口"}


def content(text) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", str(text or "")).casefold() if unicodedata.category(char)[0] in "LMN")


def spaced(language) -> bool:
    return language not in ("zh", "ja")


def words_of(text, start, end, language):
    parts = text.split() if spaced(language) else list(text)
    step = (end - start) / len(parts)
    return [dict(word=part, start=round(start + index * step, 3), end=round(start + (index + 1) * step, 3))
            for index, part in enumerate(parts)]


def spoken(language):
    """The whole reply: full text, sentences and the time of every word."""
    texts = LANGUAGES[language]
    segments = [dict(id=index, start=start, end=end, text=text, words=words_of(text, start, end, language))
                for index, (text, (start, end)) in enumerate(zip(texts, TIMES))]
    return dict(language=language, segments=segments, extra_words=[], text=(" " if spaced(language) else "").join(texts))


# --- one thing is wrong ------------------------------------------------------

def _set(index, start, end, words=False):
    def change(reply):
        row = reply["segments"][index]
        old = row["start"]
        row.update(start=start, end=end)
        row["words"] = [dict(word, start=round(word["start"] - old + start, 3), end=round(word["end"] - old + start, 3))
                        for word in row["words"]] if words else []
    return change


def _tight(reply):
    _set(2, None, None)(reply)
    for index, name in ((1, "end"), (3, "start")):
        reply["segments"][index].update({name: 5.0}, words=[])


def _extra_text(reply):
    texts = [row["text"] for row in reply["segments"]]
    reply["text"] = (" " if spaced(reply["language"]) else "").join([*texts[:3], EXTRA[reply["language"]], *texts[3:]])


def _other_text(reply):
    texts = [row["text"] for row in reply["segments"]]
    reply["text"] = (" " if spaced(reply["language"]) else "").join([*texts[:4], EXTRA[reply["language"]]])


def _loose_words(start):
    def change(reply):
        reply["extra_words"] = words_of(EXTRA[reply["language"]], start, start + 1.4, reply["language"])
    return change


def _everything_outside(reply):
    for index, (start, end) in enumerate(TIMES):
        _set(index, start + 30, end + 30)(reply)


# name: (change, {sentence that has no safe place: the reasons that say why}, needs word times)
DAMAGES = {
    "nothing": (lambda reply: None, {}, False),
    "end_rounded_up": (_set(4, 18.6, 20.1), {}, False),
    "after_the_audio": (_set(4, 25.0, 26.2), {4: ("outside_audio",)}, False),
    "after_the_audio_with_words": (_set(4, 25.0, 26.2, True), {4: ("outside_audio",)}, True),
    "only_a_sliver_inside": (_set(4, 19.95, 21.5), {4: ("outside_audio",)}, False),
    "all_after_the_audio": (_everything_outside, dict.fromkeys(range(5), ("outside_audio",)), False),
    "no_time_but_room": (_set(2, None, None), {}, False),
    "no_time_and_no_room": (_tight, {2: ("no_room", "no_time")}, False),
    "backwards": (_set(2, 6.2, 5.0), {}, False),
    "two_sentences_at_one_time": (_set(3, 5.0, 5.8, True), {}, False),
    "a_sentence_inside_another": (_set(2, 3.4, 3.8, True), {}, False),
    "a_sentence_before_the_earlier_one": (_set(3, 0.1, 0.9, True), {}, False),
    "a_sentence_more_in_the_full_text": (_extra_text, {"extra": ("only_in_full_text",)}, False),
    "another_sentence_in_the_full_text": (_other_text, {"extra": ("different_text",)}, False),
    "words_no_sentence_has": (_loose_words(13.0), {"extra": ("only_words",)}, True),
    "words_after_the_audio": (_loose_words(23.0), {"extra": ("outside_audio",)}, True),
}
# A reader may put a sentence without a time between its neighbours (marked as estimated) or hold it.
EITHER = {"no_time_but_room": {2: ("no_time",)}, "backwards": {2: ("no_time",)}}


def cases(languages=LANGUAGES, damages=DAMAGES):
    for language in languages:
        for name in damages:
            reply = spoken(language)
            damages[name][0](reply)
            yield dict(id=f"{language}/{name}", language=language, damage=name, start=START, length=LENGTH, reply=reply)
        if name and language in ("zh", "en"):
            for script, text in OTHER_SCRIPTS.items():
                reply = spoken(language)
                reply["segments"][2].update(text=text, words=[])
                reply["text"] = (" " if spaced(language) else "").join(row["text"] for row in reply["segments"])
                yield dict(id=f"{language}/a_sentence_in_{script}", language=language, damage="other_script", start=START,
                           length=LENGTH, reply=reply)
                yield dict(id=f"{language}/only_text_in_{script}", language=language, damage="only_text", start=START, length=LENGTH,
                           reply=dict(language=language, segments=[], extra_words=[], text=text), extra=text)


def openai_reply(reply) -> dict:
    """In the widespread form of the OpenAI transcription answer."""
    return dict(text=reply["text"], language=reply["language"][:2], duration=LENGTH,
                segments=[{key: row[key] for key in ("id", "start", "end", "text")} for row in reply["segments"]],
                words=[word for row in reply["segments"] for word in row["words"]] + reply["extra_words"])


# --- the rules ---------------------------------------------------------------

def expected_reasons(case) -> dict:
    """{sentence that has no safe place ("extra": the one outside the list): reasons that say why}."""
    if case["damage"] == "only_text":
        return {"extra": ("unsupported_script",)}
    return DAMAGES.get(case["damage"], (None, {2: ("unsupported_script",)}, False))[1]


def problems(case, answer) -> list[str]:
    reply, found = case["reply"], []
    captions, held = answer.get("captions") or [], answer.get("held") or []
    low, high = case["start"], case["start"] + case["length"]
    must = expected_reasons(case)
    expected = {**must, **EITHER.get(case["damage"], {})}
    sentences = {index: row["text"] for index, row in enumerate(reply["segments"])}
    if "extra" in expected:
        sentences["extra"] = case.get("extra") or EXTRA[case["language"]]
    captioned, kept = [content(row.get("text")) for row in captions], [content(row.get("text")) for row in held]
    everything = "".join(captioned)
    for key, text in sentences.items():
        wanted = content(text)
        times = sum(content(other) == wanted for other in sentences.values())
        shown, aside = everything.count(wanted), kept.count(wanted)
        if shown + aside < times:
            found.append(f"gone without a word: {text!r}")
        elif shown + aside > times:
            found.append(f"said {shown + aside} times instead of {times}: {text!r}")
        if key in must and not aside:
            found.append(f"not held although it has no safe place: {text!r}")
        if key not in expected and aside and wanted not in [content(sentences[other]) for other in expected]:
            found.append(f"held although it has a place: {text!r}")
    said = {content(text) for text in sentences.values()}
    for row, text in [*zip(captions, captioned), *zip(held, kept)]:
        if text and not any(text in other or other in text for other in said):
            found.append(f"nobody said {row.get('text')!r}")
    order = [content(text) for text in sentences.values()]
    for row, text in zip(captions, captioned):
        start, end = row.get("start"), row.get("end")
        if not all(isinstance(value, (int, float)) and value == value for value in (start, end)) or not low - .001 <= start < end <= high + .001:
            found.append(f"caption outside the audio: {row.get('text')!r} {start}-{end}")
            continue
        timed = [sentence for sentence in reply["segments"] if content(sentence["text"]) == text and sentence["start"] is not None
                 and sentence["end"] is not None and sentence["start"] < sentence["end"]]
        exact = any(abs(start - low - sentence["start"]) < .06 and abs(end - low - min(sentence["end"], case["length"])) < .06
                    for sentence in timed)
        if not exact and text in order and not row.get("estimated"):
            found.append(f"made-up time that is not marked: {row.get('text')!r} {start}-{end}")
        if not exact and text in order:
            index = order.index(text)
            before = [value for value in (sentence["end"] for sentence in reply["segments"][:index]) if value is not None]
            after = [value for value in (sentence["start"] for sentence in reply["segments"][index + 1:]) if value is not None]
            if start < low + max(before, default=0) - .06 or end > low + min(after, default=case["length"]) + .06:
                found.append(f"estimated time is not between its neighbours: {row.get('text')!r} {start}-{end}")
    for row, text in zip(held, kept):
        keys = [key for key, other in sentences.items() if content(other) == text and key in expected]
        if keys and not any(row.get("reason") in expected[key] for key in keys):
            found.append(f"reason {row.get('reason')!r} instead of {expected[keys[0]]}: {row.get('text')!r}")
        if not row.get("reason"):
            found.append(f"held without a reason: {row.get('text')!r}")
        request = row.get("request") or []
        if [round(value, 3) for value in request] != [low, high]:
            found.append(f"does not name its request: {row.get('text')!r} {request}")
        if not (isinstance(row.get("start"), (int, float)) and low - .001 <= row["start"] < row["end"] <= high + .001):
            found.append(f"no range to look for it in: {row.get('text')!r} {row.get('start')}-{row.get('end')}")
        meant = [reply["segments"][key] for key in keys if isinstance(key, int)]
        timed = [sentence for sentence in meant if sentence["start"] is not None]
        if timed and not any([sentence["start"], sentence["end"]] in (row.get("sent") or []) for sentence in timed):
            found.append(f"the service's own time is not kept: {row.get('text')!r} {row.get('sent')}")
        if row.get("exact") == "measured":
            words = reply["extra_words"] if "extra" in keys else [word for sentence in meant for word in sentence["words"]]
            inside = [word for word in words if word["start"] < case["length"]]
            own = any(sentence["start"] < case["length"] for sentence in timed)
            instead = case["damage"] == "another_sentence_in_the_full_text"       # the range of the words it replaces
            if not (inside or own or instead):
                found.append(f"calls a range measured that the service never gave: {row.get('text')!r}")
    return found


def run(read, chosen=None) -> dict:
    """{case id: problems} of every case that breaks a rule; ``read(case)`` gives the answer."""
    broken = {}
    for case in chosen if chosen is not None else cases():
        try:
            found = problems(case, read(copy.deepcopy(case)))
        except Exception as exc:  # noqa: BLE001 - a reader that stops has lost everything
            found = [f"stopped: {type(exc).__name__}: {exc}"]
        if found:
            broken[case["id"]] = found
    return broken


def _command(arguments):
    import subprocess

    def read(case):
        sent = json.dumps(dict(id=case["id"], start=case["start"], length=case["length"], reply=openai_reply(case["reply"])),
                          ensure_ascii=False) + "\n"
        done = subprocess.run(arguments, input=sent, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if done.returncode:
            raise RuntimeError(done.stderr[-400:])
        return json.loads(done.stdout.strip().splitlines()[-1])
    return read


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--command", nargs=argparse.REMAINDER)
    parser.add_argument("--adapter")
    parser.add_argument("--export")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # a Windows console may be set to another one
    everything = list(cases())
    if options.export:
        with open(options.export, "w", encoding="utf-8") as file:
            for case in everything:
                file.write(json.dumps(dict(id=case["id"], start=case["start"], length=case["length"],
                                           reply=openai_reply(case["reply"])), ensure_ascii=False) + "\n")
        print(f"{len(everything)} cases -> {options.export}")
        return 0
    if options.command:
        read = _command(options.command)
    elif options.adapter:
        from importlib import import_module
        module, _, name = options.adapter.partition(":")
        read = getattr(import_module(module), name)
        everything = [case for case in everything if case["damage"] not in getattr(read, "not_this_format", ())]
    else:
        parser.error("--command, --adapter or --export")
    broken = run(read, everything)
    for name, found in broken.items():
        print(name, "|", "; ".join(found))
    print(f"{len(everything) - len(broken)} of {len(everything)} cases keep every sentence")
    return bool(broken)


if __name__ == "__main__":
    sys.exit(main())
