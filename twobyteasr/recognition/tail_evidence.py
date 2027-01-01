"""Were the words at the edges of a sentence really spoken? (2026-12-23, second round)

Reported hour of 白银之城: 啊这 (only 啊 was said), 一定很漂亮这, 他懒懒的不,
保密协议我. The first round looked only at last words with a suspicious position
and asked FireRed a second time; it found 10 of 68 planted words. Now every
word next to a sentence edge or a pause is measured: FireRed's own pass over the
recording keeps what its encoder heard in each 40 ms (sound_evidence.py), and
the line is scored with the word, without it, and with any other sound in its
place. No model is started again, and no character is special.

``heard``    the word's sound is there: kept.
``later``    it is there, but right in front of the next sentence, after a
             pause: the word is real and moves to the line it belongs to, with
             the measured time.
``voice``    FireRed has a whole phrase there that starts with the word: another
             voice was cut down to one character. It becomes a row of its own,
             marked for listening.
``absent``   the line reads far better without the word, its sound is nowhere
             near, no other sound fits either, and the sentence itself was
             followed. Removed when the sound of the place agrees as well: the
             voice detector has no voice there, or nothing starts there that a
             listener could take for a syllable. Otherwise listed for listening.
``open``     anything else: kept.

What this rests on. The scores and FireRed's text are one opinion of one model;
the level of the place and the trained voice detector are the second. A missing
word in FireRed's text alone decides nothing, and neither does a low volume.
In 516 s of the same stream, words that two unrelated recognizers also wrote:
1 of 2027 came out absent. Where the detector hears a voice over most of the place
a word only goes when the scores leave no doubt: a softly spoken last word looks
much like an invented one. Made 12 dB softer all last words stayed, 18 dB softer
2 of 185 went, 24 dB softer 6. A word that is a line of its own, repeats its
neighbour or belongs to a longer word (确实, 第一) needs more, or is only listed.

Before line breaking on purpose: a doubtful word that the line breaker moves to
the next line has already been judged, on either side of every pause.

Third round (2026-12-24, v4). The second round found planted words and none of
the words a recognizer really made up. Why: it only looked at single syllables
at a row edge or beside a pause, on Qwen rows; it kept every word whose sound
was near (a word doubled from the next line always is); and it only removed in
true silence, which is where planted words were put and invented ones are not.

Now a second, unrelated listener is asked: SenseVoiceSmall's CTC scores, 60 ms
apart (FireRed: 40 ms), weighed in the same way. Two listeners that share no
weights rarely miss the same real word: of 2,821 words three recognizers agree
on, one came out absent in both (an 啊 at a line start; interjections are only
listed), against 1 in 300 for each alone. With both absent, a word goes without
the silence proof, anywhere in a line, as a syllable or as a short word, and on
rows of every online recognizer.

``dedupe``   the word is its neighbour said twice in writing, once in sound:
             both listeners score one syllable there, not two.
``move``     also to the left: a first word that sounds before the pause.
``another``  both miss the word but one hears a different sound in its place:
             a wrong word, not an extra one. Listed, with what was heard.
Every judged word leaves a verdict (KEEP, REMOVE, MOVE_LEFT, MOVE_RIGHT, DEDUPE,
REVIEW), the reason and the numbers behind it. None of the numbers is a
probability, and nothing here reads the provider's confidence field.
"""
from __future__ import annotations

import re
from bisect import bisect_left

from .speech_coverage import _content

VERSION = 'tail-evidence-v4'
MAX_WINDOWS = 12                    # and one more for every two minutes past the first 24
BEFORE, AFTER = 5.5, 2.5            # a recheck window around the word; never the main grid's edges
MARGIN = .30                        # provider and CTC clocks disagree by up to this much
PAUSE = .30                         # a hole inside a row that makes its two sides edges as well
SYLLABLE = .10                      # less voice than this is no spoken syllable
DOUBTLESS = -12.                    # log odds; with a voice there a softly spoken last word reaches -7 to -11
ONSET = 12.                         # dB: something starts here that a listener would notice
EFFECT = 20.                        # the same where the scores leave no doubt at all: a game sound, not a syllable
QUIETER = 3.                        # dB below the sentence itself
# Two listeners (v4). Set on 白银之城 516 s, then left alone for every other recording.
BOTH_GAIN = -4.                     # each: the line reads better without the word by this much
BOTH_NEAR = .1                      # each: the sound is nowhere near the word's time
BOTH_OTHER = 1.                     # neither: another sound in its place explains more than this
SCOUT_GAIN = -2.                    # one listener doubts the word: worth asking the other
UNIT = 4                            # syllables of one word, or of neighbours that are all doubted
BREATH = .6                         # a neighbour this close was said in the same breath
NEARBY = 1.2                        # the three syllables on one side count when they are this close
FOLLOWED = .5                       # a listener heard the words around this one at least this surely
SECOND_WINDOW, SECOND_STEP = 15., 11.
_CJK = re.compile(r'[㐀-鿿]')
_MARKED = re.compile(r'[，,、。！？!?…；;]\s*$')
_INTERJECTION = re.compile('[啊哎诶欸哦噢呀唉嗯呃哇嗨喂嘿哈哼]+')
_NUMERALS = frozenset('零〇一二两三四五六七八九十百千万亿')
_EDGE_MARKS = ' ，,、。.！!？?…；;：:'


def _sound(text):
    from ..subtitle_rules.text_similarity import phonetic_text
    return phonetic_text(text)


def _flag(content):
    from ..subtitle_rules.word_tags import pos_tags
    token = pos_tags(content)[-1]
    return token.word, token.flag


def words_of(row):
    """The provider's timed words that are still part of the row's text."""
    gone = {round(float(w['start']), 3) for w in (row.get('recording_edit') or {}).get('words') or ()}
    return [w for w in (row.get('provider_source') or {}).get('valid_word_times') or ()
            if isinstance(w.get('start'), (int, float)) and isinstance(w.get('end'), (int, float))
            and _content(w.get('text')) and round(float(w['start']), 3) not in gone]


def _online(row):
    """A row with the provider's own word clock; also one that came from a second request for a gap."""
    return (row.get('source') == 'api-primary' and row.get('native_timing_owner')
            and str(row.get('timestamp_source', '')).startswith(('qwen31_native', 'qwen3_filetrans_native', 'qwen4_native')))


def _judged(row):
    """A row some online recognizer wrote: FireRed and SenseVoice had no part in it, so they can be asked."""
    return row.get('source') == 'api-primary'


def _sounds(text):
    """One sound per syllable; a Latin word counts once."""
    return [_sound(c) for c in text] if _CJK.match(text) else [_sound(text)]


def _signs(row, following, words, suffix, body):
    """Why a final word deserves a second decoding where no sound scores exist; empty for an ordinary ending."""
    from ..subtitle_rules.sentence_heads import head_role
    if suffix in _NUMERALS or _INTERJECTION.fullmatch(suffix) or body.endswith(suffix):
        return []
    if body:
        word, flag = _flag(body+suffix)
        if flag[:1] in ('y', 'e', 'o', 'u') or len(word) > 1:
            return []                               # a particle closes any sentence
    source = row.get('provider_source') or {}
    raw = re.sub(r'[\s。.！!？?…，,、]+$', '', str(source.get('raw_sentence_text') or ''))
    low, high = float(words[-1]['start']), float(words[-1]['end'])
    signs = []
    if not body:
        signs.append('own_row')
    elif raw.endswith(suffix) and _MARKED.search(raw[:-len(suffix)]):
        signs.append('mark_before')
    if len(words) > 1 and low-float(words[-2]['end']) >= .25:
        signs.append('hole_before')
    if not .07 <= high-low < 1.2:
        signs.append('impossible_length' if high-low < .07 else 'overlong')
    if following is not None and body and 0 <= float(following['start'])-high <= 3.:
        after = _content(following.get('text'))
        if after and _sound(after[:1]) == _sound(suffix):
            signs.append('next_starts_with_it')
    if body:
        gap = float(following['start'])-high if following is not None else 0.
        if head_role(body+suffix, _content(following.get('text')) if following is not None else '好',
                     gap=min(gap, 1.)):
            signs.append('cannot_close')
        elif len(body) < 3 and word == suffix and flag[:1] == 'r' and _INTERJECTION.fullmatch(body):
            signs.append('cannot_close')            # 啊这: said on purpose or added by the language model
    return signs


def candidates(rows, *, conflicts=(), protected=(), multiple=False, everywhere=False):
    """The words whose sound can be asked for, on rows an online recognizer wrote.

    Without sound scores (``everywhere`` false): single syllables beside a row
    edge or a pause, where the provider gave a word clock. With them: every
    word of up to four syllables, and the first and last syllable of rows that
    have no word clock at all (their time is the row's, spread evenly).

    ``multiple``: several speakers. Then only words whose neighbours are the
    same person's undisturbed lines are looked at.
    """
    ordered = sorted(rows, key=lambda r: (float(r['start']), float(r['end'])))
    stream, spans = [], []                          # every syllable of the recording with its clock
    for row in ordered:
        content, words = _content(row.get('text')), words_of(row)
        first = len(stream)
        if words and ''.join(_content(w['text']) for w in words) == content:
            for word in words:
                text = _content(word['text'])
                stream += [(c, float(word['start']), float(word['end'])) for c in (text if _CJK.match(text) else [text])]
        elif content:
            step = max(.01, (float(row['end'])-float(row['start']))/len(content))
            words = [dict(text=c, start=float(row['start'])+i*step, end=float(row['start'])+(i+1)*step, spread=True)
                     for i, c in enumerate(content)]
            stream += [(w['text'], w['start'], w['end']) for w in words]
        spans.append((words, first))
    found = []
    for index, row in enumerate(ordered):
        words, first = spans[index]
        if not words or not _judged(row) or row.get('overlapping_speaker_conflict'):
            continue
        spread = bool(words[0].get('spread'))
        if spread and not everywhere or not spread and not everywhere and not _online(row):
            continue
        content = _content(row['text'])
        around = [r for r in ordered[max(0, index-3):index+4] if r is not row]
        if multiple and any(r.get('speaker') != row.get('speaker') for r in around
                            if float(r['start']) < float(row['end'])+3. and float(r['end']) > float(row['start'])-3.):
            continue
        following = ordered[index+1] if index+1 < len(ordered) else None
        previous = ordered[index-1] if index else None
        place, at = 0, first
        for k, word in enumerate(words):
            suffix, position, here = _content(word['text']), place, at
            place += len(suffix)
            at += len(suffix) if _CJK.match(suffix) else 1
            low, high = float(word['start']), float(word['end'])
            last = k == len(words)-1
            edge = (k == 0 or last or float(words[k+1]['start'])-high >= PAUSE or low-float(words[k-1]['end']) >= PAUSE)
            if spread:
                edge = (k == 0 or last) and len(words) > 1      # an evenly spread clock knows nothing of pauses
                if not edge:
                    continue
            elif not (edge or everywhere):
                continue
            if (not _CJK.fullmatch(suffix[:1]) or not all(_CJK.match(c) for c in suffix)
                    or len(suffix) > (UNIT if everywhere else 1)
                    or not float(row['start'])-.02 <= low < high or high > float(row['end'])+.05):
                continue
            # Numbers are checked by value, not by syllable.
            if any(c in _NUMERALS for c in suffix):
                continue
            width = len(suffix)
            # Written twice in a row: inside the line, or as the neighbouring line's nearest syllable.
            run = here
            while run and _sound(stream[run-1][0]) == _sound(suffix[0]) and stream[run][1]-stream[run-1][2] < 1.5:
                run -= 1
            beyond = here+width
            twin = ('before' if position and _sound(content[position-1]) == _sound(suffix[0])
                    else 'after' if place < len(content) and _sound(content[place]) == _sound(suffix[-1])
                    else 'previous_row' if run < here and width == 1
                    else 'next_row' if (width == 1 and beyond < len(stream) and _sound(stream[beyond][0]) == _sound(suffix)
                                        and stream[beyond][1]-high < 1.5) else '')
            if twin in ('before', 'after') and not everywhere:
                continue                                    # a doubled syllable is a stutter until two listeners say otherwise
            if not everywhere:
                twin = ''
            if any(len(term) > len(suffix) and suffix in term and any(
                    content.startswith(term, at_) for at_ in range(max(0, position-len(term)+1), position+1))
                   for term in protected if term):
                continue
            if any(float(r['start']) < high-.02 and float(r['end']) > low+.02 for r in around):
                continue
            conflict = any(r['start'] < high and r['end'] > low for r in conflicts)
            if conflict and multiple:
                continue
            before = [x for x in stream[max(0, here-6):here] if x[2] >= low-4.]
            after = [x for x in stream[here+width:here+width+6] if x[1] <= high+4.]
            body = content[:position] if last else content[:position]+content[place:]
            rest = (dict(start=float(words[k+1]['start']), text=content[place:]) if not last else following)
            found.append(dict(
                kind='final_word' if last else 'first_word' if k == 0 else 'edge_word' if edge else 'inner_word',
                index=k, indexes=[k], position=position, start=low, end=high,
                text=row['text'], suffix=suffix, body=body, row=row, following=rest, last=last, edge=edge,
                previous=previous if k == 0 else None, spread=spread, content=content, clock=bool(_online(row)) and not spread,
                signs=_signs(row, following, words, suffix, body) if last and width == 1 and not spread else [],
                conflict=conflict, twin=twin, run=run,
                repeated=bool(twin or after and _sound(after[0][0]) == _sound(suffix[-1])
                              or before and _sound(before[-1][0]) == _sound(suffix[0])),
                before=before, following_words=after, after=''.join(x[0] for x in after)[:6],
                context=''.join(x[0] for x in before), context_end=before[-1][2] if before else low))
    return found


def _inside_word(item):
    """确|实, 第|一个: without the one character the other is no word. Worked out only for a word in doubt."""
    if 'inside_word' not in item:
        from ..subtitle_rules.word_tags import pos_tags
        content, low = item['content'], item['position']
        high, end, split = low+len(item['suffix']), 0, False
        for token in pos_tags(content):
            start, end = end, end+len(token.word)
            split = split or start < high and end > low and (start < low or end > high)
        item['inside_word'] = len(content) > len(item['suffix']) and (split or _only_particles(item['body']))
    return item['inside_word']


def _light(item):
    """啊 哦, and the mood word that closes a sentence (呢 吧 吗): said so lightly that real ones get lost too."""
    if _INTERJECTION.fullmatch(item['suffix']):
        return True
    if len(item['suffix']) > 2:
        return False
    from ..subtitle_rules.word_tags import pos_tags
    end, final = 0, item['position']+len(item['suffix'])-1      # 是吧, 对吗: the question hangs on its last syllable
    for token in pos_tags(item['content']):
        end += len(token.word)
        if final < end:
            return len(token.word) == 1 and token.flag in ('y', 'e')
    return False


def _alone(item):
    """好, 不是 as a line of their own with a pause on both sides: no neighbour shows that anybody was followed there."""
    if item['body']:
        return False
    before, after = item['before'], item['following_words']
    return not (before and item['start']-before[-1][2] < BREATH or after and after[0][1]-item['end'] < BREATH)


def _read_without(item):
    """第|一个问题: what is left still reads as words (一个), and FireRed's own sentence reads the line that way.

    确|实 stays listed: 实 alone is no word, whatever anybody heard.
    """
    from ..subtitle_rules.word_tags import pos_tags
    if (len(item['suffix']) != 1 or item['spread'] or _only_particles(item['body'])
            or not all(d['state'] == 'silent' for d in (item['main'], item.get('recheck')) if d)):
        return False
    content, position, end = item['content'], item['position'], 0
    for token in pos_tags(content):
        start, end = end, end+len(token.word)
        if position < end:
            break
    left = set(range(start, end-1))               # where the rest of that word stands once the syllable is gone
    rest, end = content[:position]+content[position+1:], 0
    for token in pos_tags(rest):
        start, end = end, end+len(token.word)
        if len(token.word) > 1:
            left -= set(range(start, end))
    return not left


def _only_particles(rest):
    """完|了: what would be left of the line is a particle that never stands alone, so the line as a whole is in doubt."""
    from ..subtitle_rules.word_tags import pos_tags
    return bool(rest) and all(token.flag[:1] == 'u' or token.flag == 'y' for token in pos_tags(rest))


def _heard(tokens, low, high):
    """(sound, token) for each syllable between two times; an English word counts once."""
    out = []
    for token in tokens:
        text = _content(token['text'])
        if low <= token['start'] <= high and text:
            out += [(_sound(c), token) for c in text] if _CJK.match(text) else [(_sound(text), token)]
    return out


def align(item, tokens):
    """Put what was heard beside the sentence before and the sentence after the word.

    Returns (pairs, extra): ``pairs[i]`` is the token heard for reference
    syllable i or None, ``extra`` the tokens heard between the two sentences.
    The word itself is not part of the reference, so it can only show up in
    ``extra``. What the grid holds outside this passage is free.
    """
    before = [_sound(c) for c in item['context'][-6:]]
    after = [_sound(c) for c in item.get('after') or '']
    following = item.get('following')
    next_start = float(following['start']) if following is not None else item['end']+4.
    until = max(next_start, item['end'])+2. if after else item['end']+1.
    heard = _heard(tokens, item['context_end']-3., until)
    reference, rows, columns = before+after, len(before)+len(after)+1, len(heard)+1
    split = len(before)

    def cost(i, j):
        sound, token = heard[j]
        if reference[i] != sound:
            return 1. if i < split else 1.1       # a syllable in the gap is no first word of the next sentence
        # The next sentence begins with the same sound: near the word it is the word.
        return .5 if i == split and abs(token['start']-item['start']) < abs(token['start']-next_start) else 0.

    # Another voice may say a whole sentence between the two, so syllables there cost little.
    between = [.2 if i == split else 1. for i in range(rows)]
    table = [[0.]*columns for _ in range(rows)]
    for i in range(1, rows):
        table[i][0] = float(i)
        for j in range(1, columns):
            table[i][j] = min(table[i-1][j-1]+cost(i-1, j-1), table[i-1][j]+1., table[i][j-1]+between[i])
    # Free ends: the window may stop before the next sentence is over, and more may follow it.
    i, j = min(((i, j) for i in range(split, rows) for j in range(columns)
                if i == rows-1 and after or j == columns-1), key=lambda x: (table[x[0]][x[1]], -x[0], x[1]))
    pairs, extra = [None]*len(reference), []
    while i and j:
        if table[i][j] == table[i-1][j-1]+cost(i-1, j-1):
            i, j = i-1, j-1
            pairs[i] = heard[j]
        elif table[i][j] == table[i][j-1]+between[i]:
            j -= 1
            if i == split:
                extra.append(heard[j])
        else:
            i -= 1
    return pairs, extra[::-1]


def listen(item, tokens):
    """What one decoding says about the word: heard, voice, later, other, silent or unknown."""
    low, high, sound = item['start'], item['end'], _sound(item['suffix'])
    following = item.get('following')
    next_start = float(following['start']) if following is not None else float('inf')
    pairs, extra = align(item, tokens)
    context = [_sound(c) for c in item['context'][-6:]]
    split = len(context)
    first = pairs[split] if len(pairs) > split else None
    if first and first[0] == sound and abs(first[1]['start']-low) < abs(first[1]['start']-next_start):
        return dict(state='heard')                # the next sentence repeats it, but this one is here
    # Only what lies between the two sentences; past the next one's start it is that sentence.
    extra = [x for x in extra if x[1]['start'] < next_start+MARGIN]
    phrase = _content(''.join({id(t): t['text'] for _s, t in extra}.values()))
    if len(phrase) >= 4 and high-low >= .9 and extra[0][0] == sound and extra[0][1]['start'] < high+.1:
        return dict(state='voice', phrase=phrase)
    same = [t for s, t in extra if s == sound]
    if same:
        last, start = same[-1], first[1]['start'] if first else next_start
        if last is extra[-1][1] and last['start'] >= high+MARGIN and start-last['start'] <= .6:
            return dict(state='later', start=last['start'], end=min(last['end'], start))
        return dict(state='heard')
    if any(got and got[0] == sound != want for want, got in zip(context[-2:], pairs[max(0, split-2):split])):
        return dict(state='heard')                # 保密协[议]我: written in the place of a syllable it lost
    known = sum(1 for want, got in zip(context[-4:], pairs[max(0, split-4):split]) if got and got[0] == want)
    last = pairs[split-1] if split else None
    # The recognizer has to have followed this very sentence to its last word.
    if (known < min(2, split) or last is None
            or not low-1.5-max(0., low-item['context_end']) <= last[1]['start'] <= low+MARGIN):
        return dict(state='unknown')
    if extra:
        return dict(state='other', text=phrase, there=any(low-MARGIN <= t['start'] <= high+MARGIN for _s, t in extra))
    # And has to have gone on after the word, not stopped there.
    if not any(t['start'] >= high for t in tokens) and not item.get('window_open'):
        return dict(state='unknown')
    return dict(state='silent')


def measure(item, frames):
    """The sound scores of the line with and without the word; None where nothing was kept."""
    # Only what the kept sound can hold: a short window may end before the next sentence.
    before = [(c, a, b) for c, a, b in item['before'] if b >= item['start']-3.5 and a >= frames.begin]
    after = [(c, a, b) for c, a, b in item['following_words'][:4] if a <= item['end']+3. and b <= frames.end-.1]
    sounds = _sounds(item['suffix'])
    margin = MARGIN*2 if item.get('spread') else MARGIN
    for left, right in ((before, after), (before[-3:], after[:2])):       # a seam of the grid may cut the longer one
        low = max(frames.begin, (left[0][1] if left else item['start'])-.6)
        high = min(frames.end, (right[-1][2] if right else item['end'])+.6)
        found = frames.weigh([_sound(c) for c, _a, _b in left], sounds, [_sound(c) for c, _a, _b in right], low, high)
        if found is not None:
            # Anywhere near the provider's time, apart from a neighbour of the same sound.
            found['near'] = round(min(frames.best(x, item['start']-margin, item['end']+margin) for x in sounds), 4)
            return found
    return None


def _heard_there(found):
    return found['heard'] >= .1 or found['gain'] >= 1.


def _absent(item, found):
    """Nothing at all was said where the word should be, in a line that was otherwise followed."""
    known = [found['known_before'], found['known_after']]
    # The neighbour in the word's own line; the next line may be ten seconds away.
    known = known[0] if item['last'] and len(item['body']) else known[1] if item['index'] == 0 and item['body'] else max(known)
    return (found['gain'] <= -6. and found['heard'] <= .002 and found['other'] <= 1.2
            and known >= .3 and found['near'] <= .02)


def _later(item, found):
    """The word is the next sentence's first: measured after its own sentence ended, right before the other."""
    following = item.get('following')
    if not item['last'] or following is None or not _heard_there(found) or item['repeated']:
        return False
    before, after = found['before_end'], found['after_start']
    return (before is not None and after is not None and found['start'] >= item['end']+MARGIN-.05
            and found['start']-before >= .5 and -.05 <= after-found['end'] <= .35)


def _levels(pcm, low, high):
    import numpy as np
    samples = np.asarray(pcm[max(0, round(low*16000)):max(0, round(high*16000))], np.float32)
    if len(samples) < 1600:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(samples, 400)[::160]*np.hanning(400)
    return (np.abs(np.fft.rfft(frames))**2)[:, 8:86].mean(axis=1)+1e-10        # the speech band


def _physical(item, pcm, speech):
    """The sound of the place itself: voice, level and whether anything starts there."""
    import numpy as np
    found = item.get('measure') or {}
    before, after = found.get('before_end'), found.get('after_start')
    facts = {}
    low = max(before+.04 if before is not None else item['start'], item['start']-.35)
    high = min(after-.16 if after is not None else item['end']+.4, item['end']+.45)
    if speech:
        # A syllable rings on after its spike; the voice of the neighbours is not the word's.
        a, b = max(before+.16, item['start']-.35) if before is not None else item['start'], high+.1
        facts['room'] = round(b-a, 2)
        facts['voiced'] = round(sum(max(0., min(b, y)-max(a, x)) for x, y in speech), 2)
        if b-a >= SYLLABLE and facts['voiced'] < SYLLABLE:
            facts['no_voice'] = True
    if pcm is None or not len(pcm) or high-low < .12:
        return facts
    until = (before if before is not None else low)+.1
    since = max(until-2., min(item['before'][0][1] if item['before'] else until, until-.15))
    place, sentence = _levels(pcm, low, high), _levels(pcm, max(0., since), until)
    if place is None or sentence is None:
        return facts
    size = min(6, len(place))
    place = 10*np.log10(np.convolve(place, np.ones(size)/size, 'valid'))
    rise = place-np.minimum.accumulate(place)
    facts['onset_db'] = round(float(rise.max()), 1)
    # A voice that simply runs on has no onset. The syllable before rings for a quarter of a
    # second at most; what is as loud as the sentence after that is somebody speaking.
    rung = min(len(place)-1, max(0, round(((before or low)+.25-low)*100)))
    later = np.sort(place[rung:])[::-1]
    loud = max(place[int(rise.argmax())], later[min(len(later)-1, 11)])          # for an eighth of a second in all
    facts['quieter_db'] = round(float(10*np.log10(np.percentile(sentence, 85))-loud), 1)
    certain = found and found['gain'] <= -10. and found['heard'] <= .0001
    if facts['onset_db'] < (EFFECT if certain else ONSET) and facts['quieter_db'] >= QUIETER:
        facts['no_onset'] = True
    return facts


def _proved(item, speech):
    """Whether the place agrees that nothing was said. Volume alone is no witness."""
    facts = item['facts']
    if (not speech or item['conflict'] or _inside_word(item) or not item.get('edge', True)
            or item.get('twin') in ('before', 'after') or len(item.get('suffix', '')) > 1 or item.get('clock', True) is False):
        return False                                # the silence proof needs the provider's own word clock
    if facts.get('voiced', 0.) >= max(.12, facts.get('room', 0.)/2) and item['measure']['gain'] > DOUBTLESS:
        return False                                # the trained detector hears a voice there: a listener decides
    if not item['body'] or item['repeated']:        # an answer (不, 啊) or 我、我还要: both signs are needed
        return bool(facts.get('no_voice') and facts.get('no_onset') and facts['onset_db'] < 8.)
    return bool(facts.get('no_onset') or facts.get('no_voice') and facts.get('onset_db', 0.) < ONSET+4.
                and facts.get('quieter_db', QUIETER) >= QUIETER)


def _windows(items, duration, weight=lambda item: 0, scouted=False):
    """A few short windows for the most suspicious words; about 7% of the recording at most.

    ``scouted``: the second listener went through all of it first, so each window is asked for a
    reason: then one a minute, about 13%. A word that fits into a window already chosen shares it.
    """
    from math import floor
    limit = max(MAX_WINDOWS, min(8*MAX_WINDOWS, int(duration//60)) if scouted else min(4*MAX_WINDOWS, int(duration//120)))
    chosen, windows = [], []
    def order(x):
        # Words the second listener misses first, line edges before the inside of a line, the surest first.
        suspect = _suspect(x)
        return (-len(x['signs'])-2*bool(x['facts'].get('no_voice') or x['facts'].get('no_onset'))
                - 4*suspect - 2*(suspect and x['edge']) - min(2, weight(x)),
                x['second']['gain'] if suspect else 0., x['start'])

    for item in sorted(items, key=order):
        shared = next((w for w in windows if w[0]+2. <= item['start'] and item['end']+1.2 <= w[1]), None)
        if shared is None:
            if len(windows) >= limit:
                continue
            low, high = max(0., item['start']-BEFORE), min(duration, item['end']+AFTER)
            if high-low < 3. or high-low > 16.:
                continue
            shared = (floor(low*100)/100, floor(high*100)/100)
            windows.append(shared)
        item['window'] = shared
        chosen.append(item)
    return sorted(chosen, key=lambda x: x['window'])


def _measured(tokens):
    rows = [t for t in tokens if t.get('timing_basis') == 'firered_ctc_measured'
            and isinstance(t.get('start'), (int, float)) and isinstance(t.get('end'), (int, float))
            and t['end'] > t['start'] and _content(t.get('text'))]
    return sorted(rows, key=lambda t: (t['start'], t['end']))


def _worker_recognize(pcm, windows):
    """(tokens, sound scores) per window; windows overlap, so their words are never pooled."""
    from ..runtime_paths import resolve_model_dir
    from .asr import _transcribe_firered_worker
    from .asr_schema import flatten_segment_tokens
    from .sound_evidence import frames_of
    results = _transcribe_firered_worker(pcm, len(pcm)/16000, str(resolve_model_dir('FireRedASR2-AED')),
                                         local_check=True, windows=windows)
    return [(flatten_segment_tokens(result), frames_of(result, _sound)) for result in results]


MISSING_SECOND_LISTENER = "缺少 SenseVoiceSmall，句尾仅按原有规则核对。可在模型工坊安装后重新识别。"


def second_listener():
    """The function that asks SenseVoiceSmall for its sound scores, or None where the model is not installed."""
    from .asr import resolve_funasr_local_source
    return _worker_second if resolve_funasr_local_source('sensevoice') else None


def _second_windows(spans, duration):
    """Quarter-minute windows over the spans (None: the whole recording), overlapping so no word sits on a seam.

    In half a minute of speech over music SenseVoice loses whole sentences; in a quarter it follows them.
    """
    spans = sorted(spans) if spans is not None else [(0., duration)]
    merged = []
    for low, high in spans:
        low, high = max(0., low), min(duration, high)
        if merged and low <= merged[-1][1]+2.:
            merged[-1][1] = max(merged[-1][1], high)
        elif high-low >= .5:
            merged.append([low, high])
    windows = []
    for low, high in merged:
        at = low
        while True:
            end = min(high, at+SECOND_WINDOW)
            windows.append((round(at, 2), round(end, 2)))
            if end >= high:
                break
            at += SECOND_STEP
    return windows


def _worker_second(pcm, spans):
    """SenseVoiceSmall's scores for the spans (None: all of it), as sound_evidence.SoundFrames."""
    from .asr import _transcribe_funasr_worker
    from .sound_evidence import SoundFrames
    windows = _second_windows(spans, len(pcm)/16000)
    if not windows:
        return None
    chunks = [dict(audio=(pcm[round(a*16000):round(b*16000)],), start=a, end=b) for a, b in windows]
    values = _transcribe_funasr_worker('sensevoice', chunks, native=True, sound_frames=True)
    return SoundFrames([(a, b-a, value['sound_frames']) for (a, b), value in zip(windows, values)
                        if isinstance(value.get('sound_frames'), dict)], _sound)


def _gone(found):
    """One listener: the line reads better without the word and its sound is nowhere near."""
    return bool(found) and found['gain'] <= BOTH_GAIN and found['near'] <= BOTH_NEAR


def _suspect(item):
    """The second listener alone already misses the word (for a doubled one: hears it once)."""
    other = item.get('second')
    if not other:
        return False
    return other['gain'] <= BOTH_GAIN if item['twin'] else _gone(other)


def _doubted(found, item):
    return bool(found) and found['gain'] <= SCOUT_GAIN and (item['twin'] or found['near'] <= .3)


def _known(item, *found):
    """How surely the words beside this one were followed, by the listener that followed them worst.

    A listener that lost the words around this one is deaf there (music, an effect, two
    voices): it finds nothing at all, and "nothing" is then no statement about this word.
    Each of the two has to have heard one of the three syllables before it and one of the
    three after it, on every side where the line goes on in the same breath; across a
    pause on both sides, the neighbour in the word's own line.
    """
    def one(found):
        sides = []
        heard = found.get('heard_before') or []
        words = item['before'][-len(heard):] if heard else []
        if words and item['start']-words[-1][2] < BREATH:
            sides.append(max(h for h, x in zip(heard[-3:], words[-3:]) if item['start']-x[2] < NEARBY))
        heard = found.get('heard_after') or []
        words = item['following_words'][:len(heard)]
        if words and words[0][1]-item['end'] < BREATH:
            sides.append(max(h for h, x in zip(heard[:3], words[:3]) if x[1]-item['end'] < NEARBY))
        if sides:
            return min(sides)
        known = [found['known_before'], found['known_after']]
        return known[0] if item['last'] and len(item['body']) else known[1] if item['index'] == 0 and item['body'] else max(known)
    return min(map(one, found))


def review(payload, independent, pcm, *, frames=None, speech=(), conflicts=(), protected=(), guarded=lambda item: False,
           weight=lambda item: 0, multiple=False, cancel=lambda: None, recognize=None, record=lambda *a, **k: None,
           second=None):
    """Judge the words of every line; returns findings with ``action`` keep / remove / move / voice / review.

    ``frames``: the sound scores FireRed kept from its pass over the recording
    (sound_evidence.SoundFrames). Without them (gaps only, or a result saved by
    an older version) the most suspicious words are heard once in short
    windows, which bring scores of their own.
    ``second``: ``second(pcm, spans)`` returns the second listener's scores for
    those spans, or for everything when spans is None (second_listener()).
    ``speech``: ranges of the trained voice detector only; an energy detector proves nothing here.
    """
    from .last_good_result import cancelled
    duration = len(pcm)/16000 if pcm is not None and len(pcm) else 0.
    usable = second is not None and duration > 0

    def ask(spans):
        try:
            return second(pcm, spans) or None
        except Exception as error:
            if cancelled(error):
                raise
            record('tail_words_no_second_listener', policy=VERSION, error=type(error).__name__)
            return None

    whole = None
    if usable and not frames:
        cancel()
        whole = ask(None)                           # FireRed only heard the gaps: the second listener scouts
        cancel()
    scout = frames or whole
    items = candidates(payload.get('segments') or (), conflicts=conflicts, protected=protected, multiple=multiple,
                       everywhere=bool(scout))
    known = {(id(x['row']), x['index']): x for x in items}
    tokens = _measured(independent or ())
    starts = [t['start'] for t in tokens]
    asked = []
    for number, item in enumerate(items):
        if not number % 200:
            cancel()
        item['measure'] = item['second'] = None
        if scout:
            sounds = _sounds(item['suffix'])
            near = min(scout.best(x, item['start']-.12, item['end']+.12) for x in sounds)
            if near >= .3 and item['end']-item['start'] < .9*len(sounds) and not item['twin']:
                item['action'] = 'keep'             # plainly there: most words end here
                continue
            found = measure(item, scout)
            item['measure' if frames else 'second'] = found
            if not frames:
                item['second_frames'] = scout
            if not item['edge'] or item['twin'] or len(sounds) > 1 or item['spread']:
                # Inside a line only a word its first listener doubts is worth more work.
                if not _doubted(found, item):
                    item['action'] = 'keep'
                    continue
        if item['measure'] is None and item['second'] is None and not item['signs']:
            item['action'] = 'keep'
            continue
        asked.append(item)
    items = [x for x in asked if not guarded(x)]
    for item in items:
        nearby = tokens[bisect_left(starts, item['start']-12.):bisect_left(starts, item['end']+9.)]
        # Words further on prove that the grid was still being decoded after this one.
        after = bisect_left(starts, item['end'])
        item['window_open'] = after < len(starts) and starts[after] < item['end']+30.
        item['main'] = (listen(item, nearby) if len(item['suffix']) == 1 and not item['spread']
                        else dict(state='unknown'))
        item['facts'] = _physical(item, pcm, speech)
    if usable and frames:
        doubted = [x for x in items if _doubted(x['measure'], x)]
        if doubted:
            cancel()
            heard = ask([(x['start']-8., x['end']+6.) for x in doubted])
            cancel()
            for item in doubted if heard else ():
                item['second'], item['second_frames'] = measure(item, heard), heard
    undecided = [x for x in items if x.get('measure') is None
                 and (x['main']['state'] in ('silent', 'unknown', 'later', 'other') or _suspect(x))]
    # A model start is only worth it for a word whose answer can change something.
    if (recognize is not None and duration
            and any(x['facts'].get('no_voice') or x['facts'].get('no_onset') or x['main']['state'] == 'later'
                    or _suspect(x) for x in undecided)):
        cancel()
        chosen = _windows(undecided, duration, weight, scouted=whole is not None)
        if chosen:
            _recheck(chosen, pcm, speech, recognize, record)
            cancel()
    items = _units(items, frames, whole, ask if usable else None)
    # Speakers told apart on this computer are only known later: until then nobody can say
    # that one person speaks undisturbed, and such words are listed, not changed.
    nobody = multiple and len({r.get('speaker') for r in payload.get('segments') or () if r.get('speaker')}) < 2
    for item in items:
        item['action'], item['reason'] = _decide(item, speech)
        if multiple and item['action'] == 'voice' or nobody and item['action'] in ('remove', 'move'):
            item['action'], item['reason'] = 'review', 'speakers_unknown'   # whose sentence it is belongs to the speaker evidence
    # Written twice, said once: each of the two says "one of us is extra". Only one goes: the one
    # that ends a line (the other opens the next), else the later one.
    doubled = {}
    for item in items:
        if item['action'] == 'remove' and item['reason'] == 'said_once':
            doubled.setdefault(item['run'], []).append(item)
    for group in doubled.values():
        goes = max(group, key=lambda x: (x['twin'] == 'next_row', x['start']))
        for item in group:
            if item is not goes:
                item['action'], item['reason'] = 'keep', 'twin_goes'
        _to_line_end(goes, known, guarded)
    _again_without_neighbours(items, frames, speech)
    return items


def _to_line_end(item, known, guarded):
    """预告信就 | 就和…: the copy that closes the line before goes, so the next line keeps its first word.

    ``known``: every word that could be asked about, by (row, index). A word that is not among
    them (part of a term, under another voice) or that the user put back stays where it is.
    """
    previous = item.get('previous')
    if item['twin'] != 'previous_row' or item['index'] or previous is None or not _judged(previous):
        return
    words = words_of(previous)
    if (not words or ''.join(_content(w['text']) for w in words) != _content(previous.get('text'))
            or _content(words[-1]['text']) != item['suffix']):
        return
    there = known.get((id(previous), len(words)-1))
    if there is None or there['conflict'] or there['spread'] or guarded(there):
        return
    last = words[-1]
    item.update(row=previous, text=previous['text'], index=len(words)-1, indexes=[len(words)-1], kind='final_word',
                last=True, start=float(last['start']), end=float(last['end']), moved_from=item['start'])


def _again_without_neighbours(items, frames, speech):
    """A word about to go was weighed beside other doubted words; their syllables may have bent the scores.

    需要 after an invented 不吧 looked absent as well. Each such word is weighed once more in a line
    that no longer holds the others, and stays unless both listeners still miss it. The others are
    every word both listeners miss, also one that is only listed (a mood word, half of a word).
    """
    going = [x for x in items if x['action'] == 'remove' and x['reason'] in ('absent_both', 'said_once')]
    missed = going+[x for x in items if x['action'] != 'remove' and _gone(x.get('measure')) and _gone(x.get('second'))]
    syllables = {id(x): {(c, round(float(w['start']), 3)) for w in (words_of(x['row'])[k] for k in x['indexes'])
                         for c in _content(w['text'])} for x in missed if not x['spread']}
    for item in going:
        others = set().union(*(v for k, v in syllables.items() if k != id(item)))
        clean = lambda rows: [r for r in rows if (r[0], round(r[1], 3)) not in others]   # noqa: E731
        before, after = clean(item['before']), clean(item['following_words'])
        if 'moved_from' in item or (len(before), len(after)) == (len(item['before']), len(item['following_words'])):
            continue
        first, second = item.get('frames_used') or frames, item.get('second_frames')
        if not first or not second:
            item['action'], item['reason'] = 'review', 'neighbour_in_doubt'
            continue
        alone = dict(item, before=before, following_words=after)
        alone['measure'], alone['second'] = measure(alone, first), measure(alone, second)
        again = _two(alone, alone['measure'], alone['second']) if alone['measure'] and alone['second'] else None
        if not again or again[0] != 'remove':
            item['action'], item['reason'] = 'review', 'neighbour_in_doubt'


def _together(run, key):
    """What FireRed's text says of several syllables at once: written anywhere counts for all of them."""
    states = {(x.get(key) or {}).get('state') or 'unknown' for x in run}
    for state in ('heard', 'later', 'voice', 'other', 'unknown'):
        if state in states:
            return dict(state='heard' if state in ('later', 'voice') else state,
                        there=any((x.get(key) or {}).get('there') for x in run))
    return dict(state='silent')


def _units(items, frames, whole, ask):
    """Neighbours that both listeners miss are one invented word (对不对, 女仆): weighed together, judged once."""
    both = lambda x: _gone(x.get('measure')) and _gone(x.get('second')) and not x['twin'] and not x['spread']   # noqa: E731
    out, run = [], []

    def close():
        if len(run) > 1 and sum(len(x['suffix']) for x in run) <= UNIT:
            first, last = run[0], run[-1]
            unit = dict(last, kind=last['kind'] if last['last'] else first['kind'] if first['index'] == 0 else 'inner_word',
                        index=first['index'], indexes=[k for x in run for k in x['indexes']], position=first['position'],
                        start=first['start'], suffix=''.join(x['suffix'] for x in run), before=first['before'],
                        context=first['context'], context_end=first['context_end'], previous=first['previous'],
                        edge=first['edge'] or last['edge'], signs=[], main=_together(run, 'main'), parts=len(run),
                        conflict=any(x['conflict'] for x in run),
                        body=first['content'][:first['position']]+first['content'][last['position']+len(last['suffix']):])
            unit.pop('inside_word', None)
            if any(x.get('recheck') for x in run):
                unit['recheck'] = _together(run, 'recheck')
            unit['measure'] = measure(unit, last['frames_used']) if last.get('frames_used') else (
                measure(unit, frames) if frames else None)
            heard = last.get('second_frames') or whole or (ask([(unit['start']-8., unit['end']+6.)]) if ask else None)
            unit['second'], unit['second_frames'] = (measure(unit, heard) if heard else None), heard
            out.append(unit)
        else:
            out.extend(run)
        run.clear()

    for item in items:
        if run and not (both(item) and item['row'] is run[-1]['row'] and item['index'] == run[-1]['indexes'][-1]+1):
            close()
        if both(item):
            run.append(item)
        else:
            out.append(item)
    close()
    return sorted(out, key=lambda x: (x['start'], x['end']))


def _recheck(asked, pcm, speech, recognize, record):
    from .last_good_result import cancelled
    windows = sorted({x['window'] for x in asked})
    try:
        answers = recognize(pcm, windows)
        if len(answers) != len(windows):
            raise ValueError('one answer per window expected')
    except Exception as error:
        if cancelled(error):
            raise
        record('tail_words_not_rechecked', policy=VERSION, windows=len(windows), error=type(error).__name__)
        return
    answered = dict(zip(windows, answers))
    for item in asked:
        tokens, frames = answered[item['window']]
        words = _measured(tokens)
        item['window_open'] = item['window'][1]-item['end'] >= 1.
        if len(item['suffix']) == 1 and not item['spread']:
            item['recheck'] = listen(item, words)
        item['measure'] = measure(item, frames) if frames else None
        if item['measure'] is not None:
            item['frames_used'] = frames
            item['facts'] = _physical(item, pcm, speech)
    record('tail_words_rechecked', policy=VERSION, windows=[list(w) for w in windows],
           seconds=round(sum(b-a for a, b in windows), 2), words=sum(len(t) for t, _f in answers))


def _earlier(item, found):
    """The word is the previous sentence's last: measured right after it, before the pause its own line starts with."""
    previous = item.get('previous')
    if (item['index'] or previous is None or not _heard_there(found) or item['repeated']
            or item['spread'] or len(item['suffix']) > 1):
        return False
    before, after = found['before_end'], found['after_start']
    return (before is not None and after is not None and found['end'] <= item['start']-MARGIN+.05
            and after-found['end'] >= .5 and -.05 <= found['start']-before <= .35
            and 0. <= item['start']-float(previous['end']) <= 3. and _judged(previous))


def _decide(item, speech=()):
    """(action, reason). ``action``: keep / remove / move / voice / review; the verdict follows in verdict()."""
    states = {d['state'] for d in (item['main'], item.get('recheck')) if d}
    found, other = item.get('measure'), item.get('second')
    if item['last'] and item['main']['state'] == 'voice':
        return 'voice', 'another_voice'
    marked = set(item['signs']) & {'own_row', 'mark_before', 'overlong', 'hole_before'}
    if found is None and other is None:
        # Nobody measured the sound: FireRed's text alone never removes a word.
        if 'heard' in states or not states & {'silent', 'other'}:
            return 'keep', 'heard_in_text' if 'heard' in states else 'no_evidence'
        return ('review', 'text_only') if marked or len(item['signs']) > 1 else ('keep', 'no_evidence')
    if found is not None and other is not None:
        both = _two(item, found, other)
        if both:
            return both
    if found is None:
        # The second listener alone: it can ask for a listen, never change the text.
        if _suspect(item) and other['gain'] <= -6. and (item['twin'] or other['near'] <= .02):
            return 'review', 'doubled_one_listener' if item['twin'] else 'one_listener'
        return 'keep', 'heard' if _heard_there(other) else 'not_sure'
    if not item['spread'] and len(item['suffix']) == 1:
        if item['body'] and _later(item, found):
            item['direction'] = 'right'
            return 'move', 'sounds_in_next_line'
        if _earlier(item, found):                       # also a line of one word: 发光 | 了, written seconds late
            item['direction'] = 'left'
            return 'move', 'sounds_in_previous_line'
    if states & {'heard', 'later'} or _heard_there(found):
        return 'keep', 'heard'                       # FireRed wrote it, if only elsewhere: it is not made up
    if item['twin'] in ('before', 'after'):
        return 'keep', 'doubled_one_listener'
    if _absent(item, found):
        if other is not None and not _gone(other):
            return 'review', 'listeners_disagree'
        return ('remove', 'absent_and_silent') if _proved(item, speech) else ('review', 'one_listener')
    if marked and states & {'silent', 'other'} and found['gain'] < 0:
        return 'review', 'text_only'
    return 'keep', 'not_sure'


def _two(item, found, other):
    """Both listeners measured the word. None: they leave it to the older rules."""
    if item['twin']:
        # Its neighbour has the same sound, so "near" says nothing: one syllable or two is the question.
        if found['gain'] <= BOTH_GAIN and other['gain'] <= BOTH_GAIN:
            if max(found['other'], other['other']) > BOTH_OTHER:
                return 'review', 'another_sound'      # 看着书 written 看看书: a wrong word, not a second copy
            if item['conflict'] or _known(item, found, other) < FOLLOWED:
                return 'review', 'doubled_unclear'
            if item['twin'] in ('before', 'after') and _inside_word(item):
                return 'review', 'part_of_word'       # 谢谢, 看看: the second syllable is said lightly
            return 'remove', 'said_once'
        return 'keep', 'said_twice' if found['gain'] > 0 and other['gain'] > 0 else 'doubled_not_sure'
    written = {d['state'] for d in (item['main'], item.get('recheck')) if d}
    if _gone(found) and _gone(other):
        if written & {'heard', 'later'}:
            return None                               # FireRed's own text has the word: nobody made it up
        if max(found['other'], other['other']) > BOTH_OTHER or any(
                d and d['state'] == 'other' and d.get('there') for d in (item['main'], item.get('recheck'))):
            return 'review', 'another_sound'          # a wrong word stands there, not an extra one
        if item['conflict']:
            return 'review', 'overlap'
        if _known(item, found, other) < FOLLOWED:
            return 'review', 'line_not_followed'
        if _alone(item) and not (item['facts'].get('no_voice') and item['facts'].get('no_onset')):
            return 'review', 'alone_in_pause'         # a short answer between two sentences: both can drop it
        if _light(item):
            return 'review', 'interjection'           # a breath of a word: both listeners drop those now and then
        if _inside_word(item) and not _read_without(item):
            return 'review', 'part_of_word'
        if item['spread']:
            return 'review', 'no_word_clock'
        return 'remove', 'absent_both'
    if _gone(found) != _gone(other):
        gone, heard = (found, other) if _gone(found) else (other, found)
        if _heard_there(heard):
            return None                               # one listener has it: the older rules (move, keep)
        if gone['gain'] <= -6. and gone['near'] <= .02:
            return 'review', 'listeners_disagree'
    return None


def verdict(item):
    """KEEP, REMOVE, MOVE_LEFT, MOVE_RIGHT, DEDUPE or REVIEW; ``voice`` is a REVIEW that already split the line."""
    action = item['action']
    if action == 'remove':
        return 'DEDUPE' if item.get('reason') == 'said_once' else 'REMOVE'
    if action == 'move':
        return 'MOVE_LEFT' if item.get('direction') == 'left' else 'MOVE_RIGHT'
    return 'KEEP' if action == 'keep' else 'REVIEW'


def _receipt(item):
    receipt = dict(policy=VERSION, where=item['kind'], signs=list(item['signs']), main=dict(item['main']),
                   facts=dict(item['facts']), verdict=verdict(item), reason=item.get('reason', ''),
                   auto=item['action'] in ('remove', 'move'),
                   listeners=[name for name, key in (('FireRedASR2-AED', 'measure'), ('SenseVoiceSmall', 'second'))
                              if item.get(key)])
    if item.get('measure'):
        receipt['sound'] = dict(item['measure'])
    if item.get('second'):
        receipt['second'] = dict(item['second'])
    if 'recheck' in item:
        receipt['recheck'] = dict(item['recheck'])
    if 'window' in item:
        receipt['window'] = list(item['window'])
    if item.get('parts'):
        receipt['parts'] = item['parts']
    return receipt


def apply(payload, findings, tokens):
    """Write the decisions into both working views; the provider's raw text stays in its evidence."""
    key = lambda row: (row['start'], row['end'], row['text'])
    tails, heads, ends = {}, {}, {}
    for item in findings:
        if item['action'] in ('remove', 'voice', 'move'):
            tails.setdefault(key(item['row']), []).append(item)
        if item['action'] == 'move':
            if item.get('direction') == 'left':
                ends[key(item['previous'])] = item
            else:
                heads[key(item['following'])] = item
    if not tails:
        return []
    applied = {}
    for name in ('segments', 'references'):
        rows = payload.get(name)
        if not rows:
            continue
        # A word moves only when both of its lines are here to take part.
        # A line that gives its own last word away is no place to put one: 走 | 吧 | … would lose 走.
        ready = {id(x) for r in rows if _judged(r) and _without(r, list(tails.get(key(r)) or ())) is not None
                 for x in (heads.get(key(r)), ends.get(key(r))) if x is not None}
        shortened, taken = [], {}
        for row in rows:
            items = tails.get(key(row)) or () if _judged(row) else ()
            items = [x for x in items if x['action'] != 'move' or id(x) in ready]
            shorter = _without(row, items) if items else row
            if items and shorter is row:                # the text and its words do not match: leave it alone
                items = []
            taken.update((id(x), x) for x in items)
            shortened.append((row, shorter, items))
        updated = []
        for row, shorter, items in shortened:
            first, final = (heads.get(key(row)), ends.get(key(row))) if _judged(row) else (None, None)
            if shorter is not None and first is not None and id(first) in taken:
                shorter = _with_first_word(shorter, first)
            if shorter is not None and final is not None and id(final) in taken:
                shorter = _with_last_word(shorter, final)
            if shorter is not None:
                updated.append(shorter)
            for item in items:
                if item['action'] == 'voice':
                    updated.extend(_voice_rows(item, tokens))
        applied.update(taken)
        payload[name] = updated
    return list(applied.values())


def _without(row, items):
    """The row without the words of ``items``; None when nothing is left of it."""
    if not items:
        return row
    text = str(row['text'])
    places = [i for i, c in enumerate(text) if _content(c)]
    words = words_of(row)
    if any(x.get('spread') for x in items):
        # No word clock: the row's first or last syllable, by its place in the text.
        if not all(x.get('spread') for x in items) or len(places) != len(_content(text)):
            return row
        words = [dict(text=text[i], start=None, end=None) for i in places]
    elif ''.join(_content(w['text']) for w in words) != _content(row['text']):
        return row
    gone = {k for x in items for k in x['indexes']}
    starts, position = [], 0
    for word in words:
        starts.append(position)
        position += len(_content(word['text']))
    if position != len(places):
        return row
    kept = [w for k, w in enumerate(words) if k not in gone]
    if not kept:
        return None
    drop = {places[starts[k]+j] for k in gone for j in range(len(_content(words[k]['text'])))}
    left = ''.join(c for i, c in enumerate(text) if i not in drop)
    if len(words)-1 in gone:
        # Its own mark goes with it; a question that ended before it stays one.
        end = [i for i, c in enumerate(left) if _content(c)][-1]+1
        own = str(row['text'])[places[-1]+1:]
        left = left[:end]+left[end:len(left)-len(own)].rstrip(' ，,、')
    if 0 in gone:
        left = left.lstrip(_EDGE_MARKS)
    left = re.sub(r'([，,、])\s*[，,、]', r'\1', left)
    first, last = items[0], items[-1]
    # One entry for every provider word that went (对不对 is three): words_of() finds them by their start.
    went = [dict(text=_content(words[k]['text']), evidence=_receipt(x),
                 **(dict(start=x['start'], end=x['end']) if words[k]['start'] is None
                    else dict(start=float(words[k]['start']), end=float(words[k]['end']))))
            for x in items for k in x['indexes']]
    changed = dict(row, text=left, recording_edit=dict(
        kind='remove_verified_tail' if gone == {len(words)-1} else 'remove_verified_words', before=row['text'], after=left,
        start=first['start'], end=last['end'], verified_by=VERSION, evidence=_receipt(last),
        words=[*((row.get('recording_edit') or {}).get('words') or ()), *went]))
    if kept[0]['start'] is None:
        if len(words)-1 in gone:
            changed['end'] = max(float(row['start'])+.02, float(last['start']))
        if 0 in gone:
            changed['start'] = min(float(changed['end'])-.02, float(first['end']))
        return changed
    if len(words)-1 in gone:
        changed['end'] = min(float(row['end']), max(float(kept[-1]['end']), float(row['start'])+.02))
    if 0 in gone:
        changed['start'] = max(float(row['start']), min(float(kept[0]['start']), float(changed['end'])-.02))
    if row.get('tokens'):
        times = {(_content(words[k]['text']), round(float(words[k]['start']), 3)) for k in gone}
        changed['tokens'] = [t for t in row['tokens']
                             if (_content(t.get('text')), round(float(t.get('start', -1)), 3)) not in times]
    return changed


def _with_first_word(row, item):
    """The next sentence gets its first word back, at the time the recognizer measured."""
    found = item['measure']
    end = min(found['end'], float(row['start']))
    word = dict(text=item['suffix'], start=min(found['start'], end-.02), end=end, source='firered_ctc_measured')
    source = row.get('provider_source') or {}
    longer = dict(row, text=item['suffix']+str(row['text']), start=word['start'],
                  provider_source=dict(source, valid_word_times=[word, *(source.get('valid_word_times') or ())]))
    if row.get('tokens'):
        longer['tokens'] = [dict(word), *row['tokens']]
    return longer


def _with_last_word(row, item):
    """The sentence before gets its last word back, in front of its closing mark, at the measured time."""
    found = item['measure']
    start = max(found['start'], float(row['end']))
    word = dict(text=item['suffix'], start=start, end=max(found['end'], start+.02), source='firered_ctc_measured')
    text = str(row['text'])
    places = [i for i, c in enumerate(text) if _content(c)]
    cut = places[-1]+1 if places else len(text)
    source = row.get('provider_source') or {}
    longer = dict(row, text=text[:cut]+item['suffix']+text[cut:], end=word['end'],
                  provider_source=dict(source, valid_word_times=[*(source.get('valid_word_times') or ()), word]))
    if row.get('tokens'):
        longer['tokens'] = [*row['tokens'], dict(word)]
    return longer


def _voice_rows(item, tokens):
    from .speech_coverage import _fill_rows
    label = f"RECOVERY_{round(item['start']*16000)}_FIRERED"
    _pairs, extra = align(item, [t for t in tokens if item['start']-9. < t['end'] and t['start'] < item['end']+9.])
    inside = list({id(t): t for _s, t in extra}.values())
    if not inside:
        return []
    rows = _fill_rows(inside, inside[0]['start']-.01, inside[-1]['end']+.01, label)
    return [dict(r, start=max(r['start'], item['context_end']), fill_kind='cut_down_voice') for r in rows
            if r['end'] > item['context_end']]


_WHERE = dict(final_word='末字', first_word='首字', edge_word='停顿旁的字', inner_word='句中的字')
_WHY = dict(
    one_listener='只有主识别给出，本地识别没有听到对应的字，证据还不够',
    text_only='只有主识别给出，本地识别的文字里没有它，但没有量到声音',
    listeners_disagree='两路本地声音证据意见不一：一路完全没有听到，另一路不确定',
    another_sound='两路本地声音证据都没有听到这个字，但在它的位置听到了别的音，可能是写错的字而不是多出来的字',
    part_of_word='两路本地声音证据都没有听到，但它是一个词的一部分，去掉后剩下的不成词',
    interjection='两路本地声音证据都没有听到，但语气词本来就轻，容易被漏听',
    line_not_followed='这一句本地识别自己也没有跟上，无法判断',
    overlap='这里有人同时说话，无法判断是谁的字',
    doubled_unclear='写了两遍、声音里只像一遍，但这一句本地识别没有跟上',
    doubled_one_listener='写了两遍，一路本地声音证据只听到一遍，还没有第二路证据',
    neighbour_in_doubt='两路本地声音证据都没有听到，但它旁边还有别的存疑的字，分开重量后不够确定',
    no_word_clock='两路本地声音证据都没有听到，但主识别没有给出每个字的时间',
    alone_in_pause='两路本地声音证据都没有听到，但它单独成行、前后都有停顿，而且那里不是安静的',
    speakers_unknown='本机还没有分清说话人，先不改动',
    confirmed_elsewhere='两路本地声音证据都没有听到，但你在别的录音里确认过同样位置的这个字确实有说，所以只列出',
)


def note(item):
    """(title, detail) for the review list, or None."""
    suffix, action, reason = item['suffix'], item['action'], item.get('reason', '')
    where = _WHERE.get(item['kind'], '字')
    kept = '原始识别文字保留在识别证据中。'
    if action == 'remove':
        if reason == 'said_once':
            return ('重复的字已校正', f"「{suffix}」连写了两遍，两路本地声音证据都只听到一遍，已去掉多出的一个。{kept}")
        if reason == 'absent_both':
            return ('多出的字已校正', f"{where}「{suffix}」已去掉：两路互不相干的本地声音证据（FireRed、SenseVoice）"
                    f"在这里都没有听到这个字，也没有听到别的字。{kept}")
        why = '人声检测在该处没有人声' if item['facts'].get('no_voice') else '该处没有任何声音起头'
        return ('句尾已校正', f"{where}「{suffix}」已去掉：逐帧声音里没有这个字，也没有别的字，且{why}。{kept}")
    if action == 'move':
        if item.get('direction') == 'left':
            return ('句首已校正', f"「{suffix}」是上一句的最后一个字：声音紧跟在上一句后面，已移过去并改用实测时间。{kept}")
        return ('句尾已校正', f"「{suffix}」是下一句的第一个字：声音在下一句开头，已移过去并改用实测时间。{kept}")
    if action == 'voice':
        return ('句尾待试听', f"末字「{suffix}」其实是另一句话的开头，本地识别在这里听到「{item['main']['phrase']}」，已单独成句，请试听确认。")
    if action == 'review':
        return ('字词待试听', f"{where}「{suffix}」{_WHY.get(reason, _WHY['one_listener'])}，原文已保留。")
    return None


__all__ = ['VERSION', 'apply', 'candidates', 'listen', 'measure', 'note', 'review', 'second_listener', 'verdict', 'words_of']
