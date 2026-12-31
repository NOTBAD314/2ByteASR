"""Replay long synthetic recordings through the joins between recognized pieces.

``tests/long_seam_corpus.py`` makes what was really said, unit by unit. This
module plays a recognizer that hears the recording in overlapping windows and
then checks what the application makes of the pieces:

* a virtual recognizer cuts each window into lines its own way, jitters every
  time, spells same-sounding words differently, numbers the speakers anew and
  is weak at the very edge of a window -- all from a fixed seed;
* the score compares the joined text with what was said, in order and in time,
  so a line that was spoken twice counts twice and a line that was only sent
  twice counts as a duplicate.

No model, audio, account or network is involved, and the numbers say nothing
about recognition accuracy.
"""
from __future__ import annotations

from bisect import bisect_left
import contextlib
import copy
from functools import lru_cache
import io
import json
import random
import re
import time
from types import SimpleNamespace

from tests.long_seam_corpus import corpus, corpus_bytes

UNIT = re.compile(r"[A-Za-z0-9]+(?:[.,'’%][A-Za-z0-9]+)*|[\u3400-\u9fff\u3005\u3041-\u3096\u30a1-\u30fa\u30fc]")
OVERLAP = 20.0      # moss_worker.WINDOW_POLICY and MOSS_CHUNK_OVERLAP_SECONDS
MATCH_SECONDS = 4.0


@lru_cache
def _text(part):
    return corpus_bytes(corpus(part))


def load(part):
    """The recordings of one set."""
    return {row["id"]: row for row in json.loads(_text(part))["recordings"]}


def spoken(recording):
    """Every spoken unit: (start s, end s, speaker, accepted spellings, utterance id)."""
    units = []
    for row in recording["utterances"]:
        begin, marks = row["start_ms"] / 1000, row["marks_cs"]
        for index, text in enumerate(row["units"]):
            core = UNIT.search(text)[0]
            other = row["spellings"].get(str(index))
            units.append(SimpleNamespace(start=begin + marks[index] / 100, end=begin + marks[index + 1] / 100,
                                         speaker=row["speaker"], text=text, core=core, other=other, line=row["id"]))
    return units


# ---- virtual recognizer ------------------------------------------------------------------------

def window_bounds(recording, nominal, cut="quiet"):
    """Windows that overlap by exactly 20 s, cut like moss_worker.window_bounds.

    ``quiet`` puts each cut into the longest silence within 45 s of its target,
    ``speech`` into the middle of a spoken line (no silence was in reach).
    """
    seconds = recording["seconds"]
    count = max(2, round(seconds / nominal))
    lines = sorted((row["start_ms"] / 1000, (row["start_ms"] / 10 + row["marks_cs"][-1]) / 100) for row in recording["utterances"])
    cuts = []
    for index in range(1, count):
        target = seconds * index / count
        if cut == "speech":
            start, end = min(lines, key=lambda line: abs(sum(line) / 2 - target))
            cuts.append(round(start + (end - start) * .5, 3))
            continue
        reach, latest, best = min(45, nominal / 4), 0., (0., target)
        for start, end in lines:
            if start > latest and target - reach <= (latest + start) / 2 <= target + reach:
                best = max(best, (round(start - latest, 3), (latest + start) / 2))
            latest = max(latest, end)
        cuts.append(round(best[1], 3))
    edges = [0., *cuts, seconds]
    return [(0. if i == 0 else round(edges[i] - OVERLAP / 2, 3),
             seconds if i == count - 1 else round(edges[i + 1] + OVERLAP / 2, 3)) for i in range(count)]


def heard(recording, start, end, seed, faults=True):
    """One window's rows with window-relative times, as the MOSS worker returns them.

    ``said`` (which spoken units a row holds) and ``voice`` (who it was) are for
    the test only; ``join_moss`` takes them out before the application runs.

    ``faults``: near a join a window now and then overhears one whole line, and at
    its end it may say its last line once more although nobody did (the decoder's
    repeated ending; ``said`` of that row is empty).
    """
    rng = random.Random(f"{recording['id']}|{start:.3f}|{end:.3f}|{seed}")
    chance = random.Random(f"{recording['id']}|{start:.3f}|{end:.3f}|{seed}|faults")
    longest, pause = rng.choice((6., 12., 25.)), rng.choice((.18, .4, .9))
    drift = rng.uniform(-.12, .12)
    voices = sorted({row["speaker"] for row in recording["utterances"]})
    names = [f"S{number + 1:02}" for number in range(len(voices))]
    rng.shuffle(names)
    label = dict(zip(voices, names))
    lanes = {}
    for index, unit in enumerate(spoken(recording)):
        if start <= (unit.start + unit.end) / 2 <= end:
            lanes.setdefault(unit.speaker, []).append((index, unit))
    rows = []
    for voice, units in sorted(lanes.items()):
        lines = {}
        for _, unit in units:
            low, high = lines.get(unit.line, (unit.start, unit.end))
            lines[unit.line] = min(low, unit.start), max(high, unit.end)
        # The first and last moments of a window are the weak ones: a line there can go
        # unheard. The neighbouring window hears that same line far from its own edge.
        lost = {line for line, (low, high) in lines.items()
                if ((start > 0 and low < start + 1.5) or (end < recording["seconds"] and high > end - 1.5)) and rng.random() < .3}
        if faults:
            lost |= {line for line, (low, high) in lines.items()
                     if (start > 0 and low < start + OVERLAP or end < recording["seconds"] and high > end - OVERLAP)
                     and chance.random() < .05}
        row = []
        for index, unit in units:
            if unit.line in lost:
                continue
            if row and (unit.start - row[-1][1].end > pause or unit.end - row[0][1].start > longest and unit.line != row[-1][1].line):
                rows.append((voice, row))
                row = []
            row.append((index, unit))
        if row:
            rows.append((voice, row))
    result = []
    for voice, row in rows:
        text = ""
        for _, unit in row:
            word = unit.other + unit.text[len(unit.core):] if unit.other and rng.random() < .5 else unit.text
            if text and re.match(r"[A-Za-z0-9]", word) and re.search(r"[A-Za-z0-9]$", text):
                text += " "
            text += word
        low = min(end, max(start, row[0][1].start + drift + rng.gauss(0, .05)))
        high = min(end, max(low + .05, row[-1][1].end + drift + rng.gauss(0, .05)))
        result.append(dict(start=round(low - start, 2), end=round(max(low - start + .02, high - start), 2),
                           speaker=label[voice], text=text, voice=voice, said=[index for index, _ in row]))
    result.sort(key=lambda row: (row["start"], row["end"]))
    if faults and result and end < recording["seconds"]:
        last = max(result, key=lambda row: row["end"])
        room = end - start - last["end"]
        if room >= .5 and chance.random() < .4:
            low = max(last["end"] + .08, end - start - .05 - min(6., last["end"] - last["start"]))
            result.append(dict(last, start=round(low, 2), end=round(end - start - .05, 2), said=[]))
    return result


def moss_payload(recording, bounds, seed=1, faults=True):
    return dict(result_type="MOSSResult", schema_version="1.0", chunks=[
        dict(chunk_id=index + 1, offset=low, duration=round(high - low, 3), segments=heard(recording, low, high, seed, faults))
        for index, (low, high) in enumerate(bounds)])


def audible(payload):
    """The spoken units at least one window wrote down; nothing after it can bring back the others."""
    return {index for chunk in payload["chunks"] for row in chunk["segments"] for index in row["said"]}


def firered_payload(recording, seed=1, *, length=38., step=36., incomplete=.03):
    """FireRed windows, 38 s every 36 s; ``incomplete`` of the words are in the text but have no time."""
    units, seconds = spoken(recording), recording["seconds"]
    starts = [unit.start for unit in units]
    jobs, results = [], []
    offset = 0.
    while offset < seconds - .01:
        end = min(seconds, offset + length)
        rng = random.Random(f"{recording['id']}|fr|{offset}|{seed}")
        words = []
        drift = rng.uniform(-.04, .04)
        for index in range(max(0, bisect_left(starts, offset - 8)), bisect_left(starts, end)):
            unit = units[index]
            middle = (unit.start + unit.end) / 2
            if offset <= middle <= end:
                shift = drift + rng.gauss(0, .02)
                low = min(end - .03, max(offset, unit.start + shift))
                word = unit.other if unit.other and rng.random() < .5 else unit.core
                timed = rng.random() >= incomplete
                words.append((low, word, round(low - offset, 3), round(min(end, max(low + .03, unit.end + shift)) - offset, 3), timed, index))
        words.sort()
        stamps = [[word, low, high] for _, word, low, high, timed, _ in words if timed]
        jobs.append(dict(segment_id=len(jobs) + 1, offset=offset, duration=round(end - offset, 3)))
        results.append(dict(segment_id=len(jobs), text="".join(row[1] for row in words), confidence=.8, timestamp=stamps,
                            said=[row[5] for row in words if row[4]]))
        if end >= seconds - .01:
            break
        offset += step
    return dict(results=results), jobs


# ---- the application under test ----------------------------------------------------------------

def _quiet_core():
    import subtitle_core as core
    return core


def join_moss(payload, seconds, *, voiceprints=True):
    """The application's join of the windows.

    ``voiceprints``: every voice is recognized again in every window, as when the
    ECAPA model works. Without them a label follows the words two windows share.
    """
    from unittest.mock import patch
    import moss_firered_pipeline as pipeline
    core = _quiet_core()
    import numpy
    clean, prints = copy.deepcopy(payload), {}
    order = sorted({row["voice"] for chunk in clean["chunks"] for row in chunk["segments"]})
    for number, chunk in enumerate(clean["chunks"]):
        for row in chunk["segments"]:
            row.pop("said")
            prints[number, row["speaker"]] = numpy.eye(len(order), dtype=numpy.float32)[order.index(row.pop("voice"))]
    with patch.object(pipeline, "_compute_chunk_speaker_embeddings", lambda *a, **k: prints if voiceprints else {}), \
            core.capture_review_items() as reviews, contextlib.redirect_stdout(io.StringIO()):
        result = pipeline._merge_moss_chunks(clean, seconds, core)
        rows = pipeline._drop_redundant_cover_segments(result["segments"], core)   # build_moss_host_primary_segments does it again
    return rows, list(reviews), result


@contextlib.contextmanager
def task(language, **values):
    """A task of the application with its review list and its console output kept to itself."""
    core = _quiet_core()
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.language_rules import language_scope
    context = RuntimeContext(task_language=language, requested_language=language, **values)
    with language_scope(language), activate_runtime_context(context, legacy=core), core.capture_review_items(), \
            contextlib.redirect_stdout(io.StringIO()):
        yield context


def language_of(recording):
    return {"ja": "ja", "en": "en"}.get(recording["id"].split("-")[1], "zh")


def primary(recording, limit=400., window=180, seed=1):
    """(rows, timed words, speech, spoken units in them, reviews) for the start of a recording.

    The rows end in the first silence after ``limit``, so that no line is cut by the choice.
    """
    import moss_firered_pipeline as pipeline
    core = _quiet_core()
    payload = moss_payload(recording, window_bounds(recording, window, "speech"), seed)
    _, reviews, result = join_moss(payload, recording["seconds"])
    tokens = join_firered(*firered_payload(recording, seed))
    speech, stop = [], recording["seconds"]
    for unit in sorted(spoken(recording), key=lambda unit: unit.start):
        if speech and unit.start <= speech[-1]["end"] + .2:
            speech[-1]["end"] = max(speech[-1]["end"], unit.end + .1)
        else:
            if speech and speech[-1]["end"] > limit and unit.start - speech[-1]["end"] > 1.:
                stop = (speech[-1]["end"] + unit.start) / 2
                break
            speech.append(dict(start=max(0., unit.start - .1), end=unit.end + .1))
    with task(language_of(recording), speaker_source="moss", expected_speakers=0, dialogue_coverage_mode="all_dialogue") as context:
        rows = pipeline.build_moss_host_primary_segments(result, copy.deepcopy(tokens), copy.deepcopy(speech), recording["seconds"], core,
                                                         runtime_context=context)
    units = spoken(recording)
    known = {index for index in audible(payload) if units[index].start < stop}
    return [row for row in rows if row.start < stop], [token for token in tokens if token["start"] < stop], speech, known, reviews


def answers(fails, seed):
    """An offline model: the same question gets the same answer, however late it comes."""
    asked = {}

    def complete(messages, **_):
        body = json.loads(messages[1]["content"])
        if "protected_terms" in body:                  # older versions wrote these in another order at every start
            body["protected_terms"].sort()
        key = json.dumps(body, ensure_ascii=False, sort_keys=True)
        asked[key] = asked.get(key, 0) + 1
        dice = random.Random(f"{seed}|{asked[key]}|{key}")
        time.sleep(dice.random() * .01)
        if "failed_constraints" in body:
            return json.dumps(dict(boundaries=body["current_boundaries"]))
        kind = dice.choice(["no answer", "cut short", "too long", "backwards", "half"]) if fails and dice.random() < .45 else ""
        if kind == "no answer":
            raise TimeoutError("offline: no answer")
        if kind == "cut short":
            return '{"boundaries":[3,'
        if "segments" not in body:
            return json.dumps(dict(boundaries=[]))
        ends = {segment["content_end"] for segment in body["segments"]}
        total, at, cuts = max(ends), 0, []
        while at < total:
            at = min([end for end in ends if at < end <= at + 18], default=min(total, at + dice.randint(6, 16)))
            cuts.append(at)
        return json.dumps(dict(boundaries=cuts + [total + 5] if kind == "too long" else cuts[::-1] if kind == "backwards"
                               else cuts[:len(cuts) // 2] if kind == "half" else cuts))
    return complete


def grouped(rows, tokens, speech, language, *, characters=1000, lines=40, workers=1, fails=False, seed=1, use_ai=True):
    """The captions the grouping step makes of ``rows`` with this size, number and luck of requests."""
    from unittest.mock import patch
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.subtitle_rules import grouping
    snapshot = resolve_provider_snapshot({"models": {"ai_service": "custom", "provider_profiles": {
        "custom": {"base_url": "http://127.0.0.1:1/v1", "model": "offline-fixed-answers"}}}})
    with task(language, provider_snapshot=snapshot), \
            patch.object(grouping, "provider_for_stage", return_value=SimpleNamespace(complete=answers(fails, seed))), \
            patch.object(grouping, "PARALLEL_CLOUD_BATCHES", workers > 1), patch.object(grouping, "CLOUD_BATCH_WORKERS", workers), \
            patch.object(grouping, "GROUP_API_BATCH_MAX_CHARS", characters), patch.object(grouping, "GROUP_API_BATCH_MAX_CUES", lines):
        return grouping.group_subtitles(copy.deepcopy(rows), tokens, speech, use_ai=use_ai,
                                        provider_snapshot=snapshot if use_ai else None, max_workers=workers)


def join_firered(payload, jobs):
    from twobyteasr.recognition.asr_schema import flatten_segment_tokens, normalize_firered_worker_result
    clean = dict(results=[{key: value for key, value in row.items() if key != "said"} for row in payload["results"]])
    return flatten_segment_tokens(normalize_firered_worker_result(clean, jobs))


def score_words(recording, payload, tokens, reach=.35):
    """Timed words: each one a window timed must come out once, near the time it was said."""
    known = {index for row in payload["results"] for index in row["said"]}
    lanes, outs = {}, {}
    units = spoken(recording)
    # Two accepted spellings (在/再) are one word here, wherever either of them stands.
    names = {}
    for unit in units:
        if unit.other:
            one, two = (names.get(_fold(text), _fold(text)) for text in (unit.core, unit.other))
            names.update({text: one for text, name in names.items() if name == two})
            names.update({_fold(unit.core): one, _fold(unit.other): one})
    for index in sorted(known):
        unit = units[index]
        key = names.get(_fold(unit.core), _fold(unit.core))
        lanes.setdefault(key, []).append(((unit.start + unit.end) / 2, index))
    for token in tokens:
        key = names.get(_fold(token["text"]), _fold(token["text"]))
        outs.setdefault(key, []).append((float(token["start"]) + float(token["end"])) / 2)
    missing, repeated, errors = [], [], []
    for key in set(lanes) | set(outs):
        times, waiting = sorted(outs.get(key, ())), 0
        for middle, index in sorted(lanes.get(key, ())):
            while waiting < len(times) and times[waiting] < middle - reach:
                repeated.append((round(times[waiting], 2), key))
                waiting += 1
            if waiting < len(times) and times[waiting] <= middle + reach:
                errors.append(abs(times[waiting] - middle))
                waiting += 1
            else:
                missing.append((round(middle, 2), key))
        repeated.extend((round(time, 2), key) for time in times[waiting:])
    return dict(said=len(known), written=len(tokens), missing=len(missing), repeated=len(repeated),
                missing_at=sorted(missing), repeated_at=sorted(repeated), edge_p95=percentile(errors, .95), edge_max=percentile(errors, 1))


# ---- score -------------------------------------------------------------------------------------

def _fold(text):
    try:
        from twobyteasr.subtitle_rules.chinese_script import fold
        text = fold(text)
    except ImportError:
        pass
    return text.casefold()


def written(rows):
    """Units of the joined rows with their row; a time inside a row is only a guide for matching."""
    units = []
    for number, row in enumerate(rows):
        get = row.get if isinstance(row, dict) else lambda key: getattr(row, key)
        text, start, end = str(get("text")), float(get("start")), float(get("end"))
        # The captions write a thousands separator as 2，000 or, in Japanese, 2 000; it is still one number.
        text = re.sub(r"(?<=[0-9])[， ](?=[0-9]{3}(?![0-9]))", ",", text)
        found = [match[0] for match in UNIT.finditer(text)]
        for index, core in enumerate(found):
            units.append(SimpleNamespace(core=core, at=start + (end - start) * (index + .5) / len(found),
                                         slack=(end - start) / 4, speaker=str(get("speaker") or "S00"),
                                         row=number, first=index == 0, last=index == len(found) - 1, start=start, end=end))
    return units


def _pairs(said, wrote):
    """Longest in-order pairing of one voice; between equal pairings the one closest in time."""
    import numpy
    if not said or not wrote:
        return []
    names = {}
    code = lambda text: names.setdefault(_fold(text), len(names))
    spelled = numpy.array([code(unit.core) for unit in wrote])
    first = [code(unit.core) for unit in said]
    second = [code(unit.other) if unit.other else first[index] for index, unit in enumerate(said)]
    at = numpy.array([unit.at for unit in wrote])
    reach = numpy.array([MATCH_SECONDS + unit.slack for unit in wrote])
    times = [(unit.start + unit.end) / 2 for unit in said]
    band = float(reach.max())
    lows = numpy.searchsorted(numpy.maximum.accumulate(at), [time - band for time in times], side="left")
    highs = numpy.searchsorted(numpy.minimum.accumulate(at[::-1])[::-1], [time + band for time in times], side="right")
    lows, highs = numpy.maximum.accumulate(lows), numpy.maximum.accumulate(highs)
    best, edge, trace = numpy.zeros(len(wrote) + 1), 0, []
    for index, time in enumerate(times):
        low, high = int(lows[index]), int(highs[index])
        best[edge + 1:high + 1] = best[edge]          # columns the band had not reached yet
        edge = max(edge, high)
        away = numpy.abs(at[low:high] - time)
        fits = ((spelled[low:high] == first[index]) | (spelled[low:high] == second[index])) & (away <= reach[low:high])
        before = best[low:high + 1].copy()
        reached = before.copy()
        reached[1:] = numpy.maximum(before[1:], numpy.where(fits, before[:-1] + 1 - .01 * away, 0))
        reached = numpy.maximum.accumulate(reached)
        best[low:high + 1] = reached
        trace.append((low, before, reached))
    pairs, column = [], len(wrote)
    for index in range(len(said) - 1, -1, -1):
        low, before, reached = trace[index]
        column = min(column, low + len(reached) - 1)
        if column < low:
            continue
        value = reached[column - low]
        while column > low and reached[column - low - 1] == value:
            column -= 1
        if before[column - low] != value:
            column -= 1
            pairs.append((index, column))
    return pairs[::-1]


def score(recording, rows, known=None, reviews=()):
    """Missing and repeated units, and how far each row edge is from its first and last word.

    ``known``: the units some window wrote down (``audible``); the rest was never recognized.
    """
    said, wrote = spoken(recording), written(rows)
    # A label of the joined result stands for the voice it shares most units with.
    votes = {}
    index_by_core = {}
    for unit in said:
        for name in (unit.core, unit.other):
            if name:
                index_by_core.setdefault(_fold(name), []).append(((unit.start + unit.end) / 2, unit.speaker))
    for unit in wrote:
        for at, speaker in index_by_core.get(_fold(unit.core), ()):
            if abs(at - unit.at) < 1.5:
                table = votes.setdefault(unit.speaker, {})
                table[speaker] = table.get(speaker, 0) + 1.5 - abs(at - unit.at)
    voice = {name: max(sorted(table), key=table.get) for name, table in votes.items()}
    missing, repeated, edges = [], [], []
    for speaker in sorted({unit.speaker for unit in said}):
        lane = [unit for index, unit in enumerate(said) if unit.speaker == speaker and (known is None or index in known)]
        output = [unit for unit in wrote if voice.get(unit.speaker) == speaker]
        pairs = _pairs(lane, output)
        kept, used = {a for a, _ in pairs}, {b for _, b in pairs}
        missing.extend(unit for index, unit in enumerate(lane) if index not in kept)
        repeated.extend(unit for index, unit in enumerate(output) if index not in used)
        for a, b in pairs:
            if output[b].first:
                edges.append(("start", output[b].start - lane[a].start, output[b]))
            if output[b].last:
                edges.append(("end", output[b].end - lane[a].end, output[b]))
    repeated.extend(unit for unit in wrote if unit.speaker not in voice)
    # The right words under another person's label are a speaker mistake, not lost and repeated text.
    # Where a word stands inside a long row is only a guess, so anywhere in its row will do.
    swapped = 0
    for unit in list(missing):
        twin = min((other for other in repeated if _fold(other.core) in {_fold(unit.core), _fold(unit.other or unit.core)}
                    and (abs(other.at - (unit.start + unit.end) / 2) < 1.5 or other.start - .5 < unit.start < other.end + .5)),
                   key=lambda other: abs(other.at - unit.start), default=None)
        if twin is not None:
            missing.remove(unit)
            repeated.remove(twin)
            swapped += 1
    endings = len({unit.row for unit in repeated if unit.last})
    # Text a person is pointed to is an open question; text that is gone without a word is the real harm.
    marks = [(float(span[0]) - .8, float(span[1]) + .8) for item in reviews for span in item.get("ranges") or ()]
    told = lambda at: any(low <= at <= high for low, high in marks)
    return dict(said=len(said) if known is None else len(known), written=len(wrote), missing=len(missing), repeated=len(repeated),
                repeated_endings=endings, wrong_voice=swapped,
                missing_at=[(round(unit.start, 2), unit.speaker, unit.core, unit.line) for unit in missing],
                repeated_at=[(round(unit.at, 2), unit.speaker, unit.core, unit.row) for unit in repeated],
                silent_missing=sum(not told((unit.start + unit.end) / 2) for unit in missing), silent_repeated=sum(not told(unit.at) for unit in repeated),
                edges=[(side, round(error, 3), round(unit.start, 2), unit.row) for side, error, unit in edges], reviews=len(reviews),
                labels=len(voice), voices=len({unit.speaker for unit in said}))


def percentile(values, share):
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(share * len(ordered)))], 3) if ordered else 0.
