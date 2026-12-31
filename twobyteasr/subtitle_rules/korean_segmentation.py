"""Korean line breaking (2026-10-19).

Korean subtitles are cut between words (어절, separated by spaces), never
inside one. Each recognizer utterance stays one subtitle when it fits; a
longer one is split at the best places, chosen by these rules (also written
into the AI prompt below, so both follow the same rules):

1. Break after a sentence end (. ? ! … or a final ending such as -요, -니다,
   -죠, -다) first, then after a comma, then after a connective ending
   (-고, -지만, -는데, -서, -니까, -면, -면서…). A clear pause in the audio
   between two words also favours a break.
2. Never break before an auxiliary verb (먹어 | 봐, 하고 | 있어, 하지 | 않아,
   가고 | 싶어), before a dependent noun (할 | 수, 먹을 | 것, 갈 | 때, 본 | 적),
   after a determiner or number word (이 | 사람, 그런 | 거, 몇 | 개, 세 | 번),
   after 안 / 못 (안 | 해), or between a number and its counter (3 | 개).
3. Lines up to 16 characters (Netflix Korean guide: a space, Latin letter,
   digit or mark counts half) and a subtitle up to two lines, so an utterance
   of up to 32 characters and 7 seconds stays whole (2026-10-21; one line of 16
   before); a longer one is split into pieces of about 24; avoid a one-word
   piece unless it is a sentence by itself.

Timing comes from the aligner's units (Qwen3-ForcedAligner in Korean, which
may split a word into stem and particle) matched character by character;
otherwise it is shared out by characters inside the utterance and the final
per-caption alignment measures it. A unit timed outside its own utterance is
not used (see english_segmentation).

The optional AI pass sends numbered words and gets back only the indexes after
which to break, so it can never change a word; anything invalid, a forbidden
break, or more pieces than the local rules need falls back to these local
rules. An utterance whose pieces fail the source check stays one subtitle with
a review note.
"""
from __future__ import annotations

import difflib
import json
import re

from .english_segmentation import (ai_pieces_with_local_repair, break_problem, drop_closing_break, refine_long_lines,
                                   join_orphan_words,
                                   FORBIDDEN_BREAK, SOURCE_TIME_TOLERANCE, _fill_times, _note_sentence_kept,
                                   _source_problem)
from .korean_text import RULES, display_length, join, normalize_spaces, word_core, words as split_words
from ..recognition.transcript_data import SubtitleCue
from ..providers import ai_journal

SENTENCE_END = re.compile(r"[.!?…。？！]+[\"'”’)\]」』]*$")
CLAUSE_END = re.compile(r"[,;:，、—–]+[\"'”’)\]」』]*$")
# Endings that close a spoken sentence even without punctuation.
FINAL_ENDINGS = ("요", "니다", "니까요", "죠", "다", "냐", "까", "군요", "네요", "거든", "잖아")
# Connective endings: a clause ends here.
CONNECTIVE_ENDINGS = ("고", "지만", "는데", "은데", "인데", "던데", "서", "니까", "면", "면서", "며", "거나",
                      "도록", "자마자", "려고", "다가", "든지", "더니", "아도", "어도", "해도", "니")
# A word starting like this completes the previous verb (보조 용언).
AUXILIARY_STARTS = ("싶", "있", "없", "않", "말", "주", "줘", "줄", "보", "봐", "봤", "버리", "버렸", "놓", "놔", "두",
                    "계", "못", "되", "돼", "됐", "하", "해", "했", "가", "와", "오")
AUXILIARY_AFTER = ("고", "어", "아", "여", "지", "게", "야", "러", "려", "도")
DEPENDENT_NOUNS = {"수", "것", "거", "게", "걸", "건", "때", "적", "줄", "데", "뿐", "만큼", "듯", "척", "채", "대로", "바",
                   "지", "중", "편", "번", "개", "명", "분", "초", "시", "판", "킬", "레벨", "원", "살", "등"}
DETERMINERS = {"이", "그", "저", "이런", "그런", "저런", "어떤", "무슨", "몇", "한", "두", "세", "네", "다섯", "여섯",
               "일곱", "여덟", "아홉", "열", "이번", "저번", "다음", "모든", "각", "첫", "새", "웬", "온", "전", "제"}
NEGATIONS = {"안", "못"}
_NUMBER = re.compile(r"^[$€£¥₩]?\d[\d,.]*%?$")


def _core(word: str) -> str:
    return word_core(word)


def _final(word: str) -> bool:
    core = _core(word)
    return bool(SENTENCE_END.search(word)) or (len(core) >= 2 and core.endswith(FINAL_ENDINGS))


def _connective(word: str) -> bool:
    core = _core(word)
    return bool(CLAUSE_END.search(word)) or (len(core) >= 2 and core.endswith(CONNECTIVE_ENDINGS))


def break_scores(tokens: list[str], gaps: list[float] | None = None) -> list[float]:
    """Score for breaking after token i (higher is better; very negative is forbidden)."""
    scores = []
    gaps = gaps or [0.0] * max(0, len(tokens) - 1)
    for index in range(len(tokens) - 1):
        left, right = tokens[index], tokens[index + 1]
        left_core, right_core = _core(left), _core(right)
        score = 0.0
        punctuated = bool(SENTENCE_END.search(left) or CLAUSE_END.search(left))
        if SENTENCE_END.search(left):
            score += 100
        elif CLAUSE_END.search(left):
            score += 60
        elif _final(left):
            score += 70
        elif _connective(left):
            score += 40
        pause = gaps[index] if index < len(gaps) else 0.0
        if pause >= 0.35:
            score += 50
        elif pause >= 0.2:
            score += 20
        if not punctuated:
            if right_core in DEPENDENT_NOUNS or (len(right_core) <= 2 and right_core[:1] in {"수", "것", "거", "때", "적", "줄"}):
                score -= 90
            if right_core.startswith(AUXILIARY_STARTS) and left_core.endswith(AUXILIARY_AFTER) and len(left_core) >= 2:
                score -= 70
            if left_core in DETERMINERS:
                score -= 80
            if left_core in NEGATIONS:
                score -= 80
            if _NUMBER.match(left_core or left):
                score -= 70
        scores.append(score)
    return scores


def split_tokens(tokens: list[str], gaps: list[float] | None = None, *, durations: list[float] | None = None,
                 rules=RULES,source_text=None) -> list[tuple[int, int]]:
    """Best split of ``tokens`` into (start, end) ranges, end exclusive."""
    count = len(tokens)
    if count == 0:
        return []
    from .segmentation_profiles import profile_for,word_spans
    spans=word_spans(source_text) if source_text is not None else []
    def raw(a,b):
        return source_text[spans[a][0]:spans[b-1][1]] if len(spans)==count else ' '.join(tokens[a:b])
    forced=[i+1 for i,g in enumerate(gaps or ()) if g>=profile_for('ko').long_pause_seconds]
    if forced:
        edges=[0,*forced,count];pieces=[]
        for a,b in zip(edges,edges[1:]):
            pieces.extend((a+x,a+y) for x,y in split_tokens(tokens[a:b],(gaps or [])[a:b-1],
                durations=durations[a:b] if durations is not None else None,rules=rules,source_text=raw(a,b)))
        return pieces
    if display_length(raw(0,count)) <= rules.cue_max_chars and (durations is None or sum(durations) <= rules.max_seconds):
        return [(0, count)]
    scores = break_scores(tokens, gaps)
    lengths = [display_length(token) for token in tokens]

    def piece_cost(start, end):
        length = display_length(raw(start,end))
        if length > rules.cue_max_chars and end - start > 1:
            return None
        seconds = sum(durations[start:end]) if durations else 0.0
        # Every extra subtitle costs about what a connective-ending break earns (2026-10-21: whole
        # sentences, not scraps); short scraps cost more.
        cost = 40 + abs(length - rules.cue_preferred_chars) * 1.5
        if length < rules.min_chars:
            cost += 45
        if end - start == 1 and not _final(tokens[start]):
            cost += 60     # one word on its own only when it is a sentence by itself
        if durations and seconds > rules.max_seconds:
            cost += 40 * (seconds - rules.max_seconds)
        return cost

    best = [0.0] + [float("inf")] * count
    back = [0] * (count + 1)
    for end in range(1, count + 1):
        for start in range(end - 1, -1, -1):
            cost = piece_cost(start, end)
            if cost is None:
                break
            bonus = -scores[start - 1] if start > 0 else 0.0
            total = best[start] + cost + bonus
            if total < best[end]:
                best[end], back[end] = total, start
    pieces, end = [], count
    while end > 0:
        start = back[end]
        pieces.append((start, end))
        end = start
    return list(reversed(pieces))


# ---------------------------------------------------------------- timing
def _word_times(segment, tokens: list[str], aligned: list[dict]) -> list[tuple[float, float] | None]:
    """Each token's (start, end) from aligner units matched character by character, else None.

    The Korean aligner may split one word into stem and particle (방송 + 을), so
    units are matched on their characters, not as whole words.
    """
    pool = [row for row in aligned if float(row.get("end", 0)) > segment.start - 0.3
            and float(row.get("start", 0)) < segment.end + 0.3 and _core(row.get("text", ""))]
    if not pool:
        return [None] * len(tokens)
    left, owner_left = [], []
    for index, token in enumerate(tokens):
        for char in _core(token):
            left.append(char)
            owner_left.append(index)
    right, owner_right = [], []
    for index, row in enumerate(pool):
        for char in _core(row.get("text", "")):
            right.append(char)
            owner_right.append(index)
    matched = [0] * len(tokens)
    shares: dict[int, dict[int, int]] = {}      # row -> {token: matched characters}, in text order
    matcher = difflib.SequenceMatcher(a=left, b=right, autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            token, row = owner_left[block.a + offset], owner_right[block.b + offset]
            matched[token] += 1
            per_row = shares.setdefault(row, {})
            per_row[token] = per_row.get(token, 0) + 1
    # One unit may cover several words (the aligner can return one coarse span
    # for a repeated "0715 0715 …"): its time is shared out between them in
    # order, by matched characters, so the words never all start together.
    spans: dict[int, list[float]] = {}
    for row, per_row in shares.items():
        start, end = float(pool[row]["start"]), float(pool[row]["end"])
        total = sum(per_row.values())
        cursor = start
        for token in sorted(per_row):
            part = (end - start) * per_row[token] / total
            span = spans.setdefault(token, [cursor, cursor + part])
            span[0], span[1] = min(span[0], cursor), max(span[1], cursor + part)
            cursor += part
    # A token counts as measured only when every character of it was matched, inside its own utterance.
    first, last = float(segment.start), float(segment.end)
    times = []
    for index, token in enumerate(tokens):
        span = spans.get(index)
        if (span is None or matched[index] != len(_core(token))
                or span[0] < first - SOURCE_TIME_TOLERANCE or span[1] > last + SOURCE_TIME_TOLERANCE):
            times.append(None)
            continue
        start = min(max(span[0], first), last)
        times.append((start, max(start, min(span[1], last))))
    return times


def group_korean(segments, firered_tokens=(), *, breaks_for=None, ai_only=False) -> list[SubtitleCue]:
    """Korean cues from recognizer utterances: one per utterance, long ones split by the rules.

    ``breaks_for(segment, tokens)`` may return break indexes for one utterance
    (the AI pass); invalid answers fall back to :func:`split_tokens`.
    """
    cues: list[SubtitleCue] = []
    aligned = [row for row in (firered_tokens or ()) if isinstance(row, dict)]
    for segment in sorted(segments, key=lambda item: (item.start, item.end, item.segment_id)):
        from .segmentation_profiles import word_spans,slice_word_pieces
        tokens = [w[2] for w in word_spans(segment.text)]
        if not tokens:
            continue
        measured_times=_word_times(segment,tokens,aligned)
        measured_mask=[t is not None for t in measured_times]
        times = _fill_times(segment, tokens, measured_times)
        gaps = [max(0.0, times[i + 1][0] - times[i][1]) for i in range(len(tokens) - 1)]
        durations = [max(0.0, end - start) for start, end in times]
        status = 'source_unchanged_short'
        piece_origins = None
        pieces = [(0, len(tokens))] if ai_only else split_tokens(tokens, gaps, durations=durations, source_text=segment.text)
        if breaks_for is not None and display_length(segment.text) > RULES.cue_max_chars:
            raw_breaks = breaks_for(segment, tokens)
            answer = pieces_from_breaks(tokens, raw_breaks, gaps=gaps, strict=ai_only)
            from .segmentation_profiles import profile_for as _profile_for
            repaired = None if answer or not ai_only else ai_pieces_with_local_repair(
                tokens, raw_breaks, scores=break_scores(tokens, gaps),
                forced={i for i, gap in enumerate(gaps) if gap >= _profile_for('ko').long_pause_seconds},
                length_of=display_length, max_chars=RULES.cue_max_chars,
                local_split=lambda a, b: split_tokens(tokens[a:b], gaps[a:b - 1], durations=durations[a:b],
                                                      source_text=' '.join(tokens[a:b])))
            if answer and (ai_only or len(answer) <= len(pieces)):
                pieces = answer
                status = 'ai_accepted'
            elif repaired:
                pieces, piece_origins = repaired
                status = 'ai_accepted' if set(piece_origins) == {'ai_accepted'} else 'local_fallback_split'
            if ai_only and status in ('ai_accepted', 'local_fallback_split') and len(pieces) > 1:
                joined, changed = join_orphan_words(pieces, tokens, length_of=display_length, max_chars=RULES.cue_max_chars)
                if changed:
                    before = dict(zip((b for a, b in pieces), piece_origins or [status] * len(pieces)))
                    pieces = joined
                    piece_origins = ['local_orphan_join' if b in changed else before.get(b, status) for a, b in pieces]
            if ai_only and status == 'source_unchanged_short':
                # 2026-11-25: unanswered after the retry -> local word rules, labelled local.
                local = split_tokens(tokens, gaps, durations=durations, source_text=segment.text)
                if local and len(local) > 1:
                    pieces = local
                    status = 'local_fallback_split'
                else:
                    status = 'unresolved'
                    _note_sentence_kept(segment, 'ai_boundary_unresolved')
        locked, speaker = bool(getattr(segment, "timing_locked", False)), segment.speaker or "S00"
        own = []
        for (first,last),(a,b,raw_piece) in zip(pieces,slice_word_pieces(segment.text,pieces)):
            cue_start = times[first][0] if first else float(segment.start)
            cue_end = times[last - 1][1] if last < len(tokens) else float(segment.end)
            own.append(SubtitleCue(0, round(cue_start, 3), round(max(cue_end, cue_start + 0.2), 3),
                                   raw_piece, locked, speaker))
            own[-1].source_spans=[dict(source_id=segment.segment_id,char_start=a,char_end=b,raw_text=raw_piece,
                index_unit='python_unicode_codepoint',source_time=[segment.start,segment.end])]
            own[-1].timing_basis='matched_word_evidence' if all(measured_mask[first:last]) else 'estimated_within_source_sentence'
            own[-1].segmentation_language='ko'
        if piece_origins and len(piece_origins) == len(own):
            for cue, origin in zip(own, piece_origins):
                cue._piece_origin = origin
        problem = _source_problem(segment, own)
        if problem:
            own = [SubtitleCue(0, round(float(segment.start), 3),
                               round(max(float(segment.end), float(segment.start) + 0.2), 3),
                               segment.text, locked, speaker)]
            _note_sentence_kept(segment, problem)
            own[0].source_spans=[dict(source_id=segment.segment_id,char_start=0,char_end=len(segment.text),raw_text=segment.text,
                index_unit='python_unicode_codepoint',source_time=[segment.start,segment.end])]
            own[0].timing_basis='original_source_sentence'
            own[0].segmentation_language='ko'
        for cue in own:
            if ai_only:
                cue.grouping_origin = 'unresolved' if problem else getattr(cue, '_piece_origin', status)
            cue.cue_id = len(cues) + 1
            cues.append(cue)
    return cues


def pieces_from_breaks(tokens: list[str], breaks, gaps=None, *, strict=False) -> list[tuple[int, int]] | None:
    """Ranges from 'break after word i' indexes; None when they are not valid, a piece is too long
    or a break is one the rules forbid (before an auxiliary verb, after a determiner…)."""
    if not isinstance(breaks,(list,tuple)):
        return None
    breaks = drop_closing_break(tokens, breaks)
    from .segmentation_profiles import profile_for
    scores=break_scores(tokens,gaps)
    forced={i for i,gap in enumerate(gaps or ()) if gap>=profile_for('ko').long_pause_seconds}
    accepted = {v for v in breaks if type(v) is int and 0 <= v < len(tokens)-1
                and (v in forced or scores[v] > FORBIDDEN_BREAK)}
    if strict and (len(accepted) != len(breaks) or not forced <= accepted):
        return None
    cuts = sorted(accepted if strict else forced | accepted)
    edges = [0] + [cut + 1 for cut in cuts] + [len(tokens)]
    pieces = [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]
    if any(display_length(" ".join(tokens[a:b])) > RULES.cue_max_chars and b - a > 1 for a, b in pieces):
        return None
    return pieces


# ---------------------------------------------------------------- the AI pass
# v2: shared aligner units are split between words; v3: two-line subtitles, checked AI breaks (2026-10-21).
KOREAN_GROUPING_PROMPT_VERSION = "korean-word-breaks-v3"
KOREAN_GROUPING_SYSTEM_PROMPT = f"""You split Korean game-stream subtitles into readable lines.
You receive utterances as numbered words (어절, separated by spaces). Return ONLY JSON: {{"breaks": {{"<utterance id>": [word numbers]}}}}
where each number n means "a new subtitle starts after word n". Never change, add, remove or join words.
Rules:
1. A subtitle shows up to two lines: at most {RULES.cue_max_chars:g} characters (a Hangul syllable counts 1; a space, Latin letter, digit or punctuation mark counts 0.5), ideally about {RULES.cue_preferred_chars:g}; at most {RULES.max_seconds:g} seconds.
   Keep a whole sentence or clause in one subtitle whenever it fits; use as few subtitles as these limits allow.
2. Prefer breaking after a sentence end (. ? ! or a final ending such as -요, -니다, -죠, -다), then after a comma, then after a connective ending (-고, -지만, -는데, -서, -니까, -면, -면서).
3. Never break before an auxiliary verb (먹어 봐, 하고 있어, 하지 않아, 가고 싶어), before a dependent noun (할 수, 먹을 것, 갈 때, 본 적), after a determiner or number word (이 사람, 그런 거, 몇 개, 세 번), after 안/못, or between a number and its counter.
4. Keep a short utterance whole; avoid one-word pieces unless the word is a sentence by itself.
Utterances that already fit need no breaks: return [] for them."""


def build_ai_messages(batch: list[tuple[str, list[str]]], problems=None) -> list[dict]:
    from .grouping_request import word_grouping_system_prompt
    payload = [{"id": key, "words": {str(i): token for i, token in enumerate(tokens)},
                'allowed_break_after':[i for i,score in enumerate(break_scores(tokens)) if score>FORBIDDEN_BREAK],
                'units_through_word':[display_length(' '.join(tokens[:i + 1])) for i in range(len(tokens))],
                **(dict(previous_breaks=problems[key][0], problem=problems[key][1]) if problems and key in problems else {})}
               for key, tokens in batch]
    return [{"role": "system", "content": word_grouping_system_prompt('ko')},
            {"role": "user", "content": json.dumps({"utterances": payload}, ensure_ascii=False)}]


def ai_breaks(segments, provider_snapshot, *, complete=None) -> dict:
    """See ``_ai_breaks``; an answer that left out what no second try brought either is not kept for the next run."""
    with ai_journal.second_tries() as tries:
        found = _ai_breaks(segments, provider_snapshot, complete=complete)
        tries.still_open({str(segment.segment_id) for segment in segments} - set(found))
        return found


def _ai_breaks(segments, provider_snapshot, *, complete=None) -> dict:
    """Break indexes per long utterance from the grouping AI (one request per ~40 utterances)."""
    from .english_segmentation import parse_ai_breaks
    if complete is None:
        from ..providers.ai_providers import provider_for_stage
        from .grouping import post_chat_completion
        provider = provider_for_stage(provider_snapshot.execution_settings(), "group", sender=post_chat_completion)

        def complete(messages):
            with ai_journal.keeping('word_breaks', stage='grouped') as kept:
                answer = provider.complete(messages, stage="grouped", operation_kind="group", max_tokens=provider_snapshot.max_output_tokens,
                                         temperature=0.0, timeout=provider_snapshot.timeout_policy.total,
                                         _timeout_policy=provider_snapshot.timeout_policy, enable_thinking=provider_snapshot.enable_thinking, thinking_protocol=provider_snapshot.thinking_protocol,
                                         response_format={"type": "json_object"})
                # One nobody can read, or that leaves an utterance out, is not kept for the next run.
                left = {row['id'] for row in json.loads(messages[-1]['content'])['utterances']} - set(parse_ai_breaks(answer))
                if left:
                    kept.leaves_open(left, ValueError('utterances left out'))
                return answer
    long = [(str(segment.segment_id), split_words(segment.text)) for segment in segments
            if display_length(segment.text) > RULES.cue_max_chars and len(split_words(segment.text))>1
            and any(s>FORBIDDEN_BREAK for s in break_scores(split_words(segment.text)))]
    found: dict = {}
    import time
    from ..recognition.cache import record_run_event
    from ..recognition.service import CancelledError
    for offset in range(0, len(long), 40):
        # 2026-11-25: same as English: one retry, then only the missing utterances.
        pending = list(long[offset:offset + 40])
        failures = resent = 0
        problems = {}
        for attempt in (1, 2, 3):
            if not pending:
                break
            try:
                decoded = parse_ai_breaks(complete(build_ai_messages(pending, problems)))
            except CancelledError:
                raise
            except Exception as error:
                record_run_event('word_grouping_batch_unresolved', language='ko', batch_index=offset//40+1,
                    attempt=attempt, source_ids=[key for key, tokens in pending],
                    reason=getattr(error, 'category', type(error).__name__),
                    action='retry_once' if not failures else 'local_word_rules')
                failures += 1
                if failures > 1:
                    break
                if failures == 1:
                    from ..providers.provider_input_budget import retry_delay
                    delay = retry_delay(error, 1)
                    if delay is None:
                        break
                    time.sleep(min(delay, 30.0))
                continue
            wanted = {key for key, tokens in pending}
            # Answers are checked where they are used (group_english / group_korean);
            # here only utterances that got no answer at all are asked again.
            accepted = {key: value for key, value in decoded.items() if key in wanted}
            found.update(accepted)
            tokens_of = dict(pending)
            problems = {}
            for key, value in accepted.items():
                problem = break_problem(tokens_of[key], value, length_of=display_length,
                                        max_chars=RULES.cue_max_chars, scores=break_scores(tokens_of[key]),
                                        preferred=RULES.cue_preferred_chars)
                if problem:
                    problems[key] = (value, problem)
            accepted = {key: value for key, value in accepted.items() if key not in problems}
            record_run_event('word_grouping_batch', language='ko', prompt_version=grouping_prompt_version(),
                batch_index=offset//40+1, attempt=attempt, source_ids=sorted(wanted), received_ids=sorted(accepted),
                partial_response=bool(decoded.partial), source_retained_ids=sorted(wanted-set(accepted)))
            pending = [(key, tokens) for key, tokens in pending if key not in accepted]
            if pending and resent:
                break
            resent = bool(pending)
        refine_long_lines(found, dict(long[offset:offset + 40]), length_of=display_length,
                          max_chars=RULES.cue_max_chars, scorer=lambda tokens: break_scores(tokens),
                          ask=lambda work, problems: parse_ai_breaks(complete(build_ai_messages(work, problems))),
                          record=record_run_event, language='ko')
    return found


def group_korean_with_ai(segments, firered_tokens=(), provider_snapshot=None, *, complete=None) -> list[SubtitleCue]:
    answers = ai_breaks(segments, provider_snapshot, complete=complete) if (provider_snapshot or complete) else {}
    return group_korean(segments, firered_tokens,
                        breaks_for=lambda segment, _tokens: answers.get(str(segment.segment_id)), ai_only=True)


def grouping_prompt_version():
    from .grouping_request import grouping_prompt_key
    return grouping_prompt_key('ko')


def describe_rules() -> str:
    return normalize_spaces(__doc__.split("\n\n", 2)[1])
