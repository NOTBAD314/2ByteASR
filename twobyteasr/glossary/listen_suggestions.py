"""Shadow suggestions for the listen list: similar places this person decided, and how they corrected the same writing.

Text for a person to read, and nothing else. Only listen_learning.advise calls this module; the reader that
recognition uses (listen_learning.for_recording) does not know it. Nothing here removes, writes or decides.
docs/architecture/listen-check-learning.md has the measure and what is kept about each suggestion.
"""
from __future__ import annotations

from .adaptive_intent import digest, matches
from .listen_intent import content, sound_key

SAME_PLACE_MS = 300                 # as the protection of a kept word: that near it is this very place, not a similar one
# What makes two places alike, in points. The word (or its sound) is required; SIMILAR_FROM is reached by the same
# word at the same end of a line, or by the same sound there with one more thing in common.
POINTS = dict(word=3, sound=2, position=2, before=1, after=1, reason=1)
SIMILAR_FROM = 5
CLEAR_SHARE = .75                   # below this the answers point both ways and nothing is suggested
CLEAR_CASES = 2
EXAMPLES = 3
CORRECTION_RANK = .3                # a line with a known miswriting is listened to a little earlier


def _own(row, index):
    return row["origin"] == "user" or index.synthetic and row["origin"] == "synthetic"


def _here(row, item, place, start, end):
    return bool(row["item"] and row["item"] == str(item.get("id"))) or (
        start is not None and row["place"] == place and row["start_ms"] >= 0
        and row["start_ms"] < end * 1000 + SAME_PLACE_MS and start * 1000 < row["end_ms"] + SAME_PLACE_MS)


def _columns(index, group):
    """The group's answers as arrays, made once per state of the store."""
    if "alike" not in group:
        import numpy as np
        rows, code = group["rows"], lambda value: index.codes.setdefault(value, len(index.codes))
        group["alike"] = dict(
            own=np.array([_own(r, index) for r in rows]),
            language=np.array([code(r["language"] or "und") for r in rows]),
            reason=np.array([code("reason:" + (r["reason_code"] or "")) for r in rows]),
            item=np.array([code("item:" + (r["item"] or "")) for r in rows]),
            place=np.array([code("place:" + r["place"]) for r in rows]),
            start=np.array([r["start_ms"] for r in rows]), end=np.array([r["end_ms"] for r in rows]),
            born=np.array([r["born_version"] for r in rows]), ids=np.array([r["id"] for r in rows], dtype=object),
            game=np.array([code("game:" + (r["game"] or "")) for r in rows]))
    return group["alike"]


def similar(index, ctx, item, view, place, start, end):
    """What this person heard at places like this one, or None.

    {total, extra, real, says ("extra" | "real" | "mixed"), sentence, examples, samples}. Counted are places the
    person decided by ear on this computer (no imported answers, not this place itself), in the same language, that
    reach SIMILAR_FROM points. A place counts once however often it was confirmed.
    """
    import numpy as np
    word, position, before, after = view
    group = index.groups.get(sound_key(word)) if word else None
    if group is None:
        return None
    more, code = _columns(index, group), lambda value: index.codes.get(value, -1)
    reason = str((item.get("reason") or {}).get("code") or "") if isinstance(item.get("reason"), dict) else ""
    game = ctx.get("game") or ""
    same = dict(word=group["suspect"] == code(word), position=(group["position"] == code(position)) & (position != "other"),
                before=(group["before"] == code(before)) & bool(before), after=(group["after"] == code(after)) & bool(after),
                reason=(more["reason"] == code("reason:" + reason)) & bool(reason))
    score = np.where(same["word"], POINTS["word"], POINTS["sound"])
    for name in ("position", "before", "after", "reason"):
        score = score + POINTS[name] * same[name]
    wanted = (score >= SIMILAR_FROM) & more["own"] & (more["language"] == code(ctx.get("language") or "und"))
    # The same game is no likeness of its own; among equally alike places it is named first.
    order = score * 2 + ((more["game"] == code("game:" + game)) & bool(game))
    here = (more["item"] == code("item:" + str(item.get("id")))) & bool(item.get("id"))           # as _here, for all at once
    if start is not None:
        here |= ((more["place"] == code("place:" + place)) & (more["start"] >= 0)
                 & (more["start"] < end * 1000 + SAME_PLACE_MS) & (more["end"] > start * 1000 - SAME_PLACE_MS))
    rows, found = group["rows"], np.flatnonzero(wanted & ~here)
    if not len(found):
        return None
    extra = int(group["invented"][found].sum())
    total, real = len(found), len(found) - extra
    says = "mixed"
    if total >= CLEAR_CASES and max(extra, real) >= CLEAR_SHARE * total:
        says = "extra" if extra > real else "real"
    best = found[np.lexsort((-more["born"][found], -order[found]))[:EXAMPLES]]
    return dict(total=total, extra=extra, real=real, says=says, sentence=_heard(total, extra, real),
                examples=[dict(sample=rows[i]["id"], said="extra" if rows[i]["polarity"] > 0 else "real", word=rows[i]["suspect"],
                               original=rows[i]["original"] or "", corrected=rows[i]["corrected"] or "",
                               alike=[name for name in same if same[name][i]] + ([] if same["word"][i] else ["sound"]))
                          for i in best],
                samples=more["ids"][found].tolist())


def _heard(total, extra, real):
    from ..i18n import tr
    if total == 1:
        return str(tr("类似的地方你听过 1 次：是多字") if extra else tr("类似的地方你听过 1 次：确实说了"))
    if not real:
        return str(tr("类似的地方你听过 {count} 次：都是多字", count=total))
    if not extra:
        return str(tr("类似的地方你听过 {count} 次：都确实说了", count=total))
    return str(tr("类似的地方你听过 {count} 次：{extra} 次是多字，{real} 次确实说了", count=total, extra=extra, real=real))


def correction(index, ctx, item, place, start, end):
    """A writing in this line that the person corrected by ear before, or None.

    {source, target, count, span, line (the text with it applied), sentence, samples}. Only where the doubtful
    word is part of that writing (or the item names no word), and only when it was always corrected the same way.
    """
    text, span = str(item.get("text") or ""), item.get("span")
    marked = isinstance(span, (list, tuple)) and len(span) == 2 and 0 <= span[0] < span[1] <= len(text)
    votes = {}
    for row in index.pairs:
        if (row["source"] in text and _own(row, index) and (row["language"] or "und") == (ctx.get("language") or "und")
                and not _here(row, item, place, start, end) and matches(row["source"], text)):
            at = text.index(row["source"])
            if not marked or at < span[1] and span[0] < at + len(row["source"]):
                votes.setdefault((at, row["source"]), {}).setdefault(row["target"], []).append(row["id"])
    clear = [(len(ids), len(source), at, source, target, ids) for (at, source), targets in votes.items() if len(targets) == 1
             for target, ids in targets.items()]
    if not clear:
        return None
    from ..i18n import tr
    count, _length, at, source, target, ids = max(clear)
    return dict(source=source, target=target, count=count, span=[at, at + len(source)],
                line=text[:at] + target + text[at + len(source):], samples=ids,
                sentence=str(tr("你之前 {count} 次把「{wrong}」改成「{right}」", count=count, wrong=source, right=target)))


def line_key(text):
    """What a line says without its marks, as a digest: two lines are compared, no line is kept."""
    return digest("line", content(text))


def ledger_rows(item_id, alike, fix):
    """What is kept about the suggestions of one item. Answers that point both ways suggest nothing."""
    rows = []
    if alike and alike["says"] != "mixed":
        rows.append(dict(item=item_id, kind="similar", says=alike["says"], cases=alike["total"],
                         basis=[example["sample"] for example in alike["examples"]]))
    if fix:
        rows.append(dict(item=item_id, kind="correction", says="rewrite", source=fix["source"], target=fix["target"],
                         expected=line_key(fix["line"]), cases=fix["count"], basis=fix["samples"][:200]))
    return rows


def agreement(rows):
    """{similar: {...}, correction: {...}}: suggestions made, answered since, and how the answers compare.

    ``rows``: Store.suggestions(). Counts only. ``agreed`` and ``disagreed`` are answers to the very question the
    suggestion was about; ``other``: the person decided something else there (a rewrite where the question was
    whether the word was said). One answer counts once, however many projects list the place.
    """
    result = {kind: dict(made=0, answered=0, agreed=0, disagreed=0, other=0) for kind in ("similar", "correction")}
    seen = set()
    for row in rows:
        counts, answer = result.get(row["kind"]), row["answer"]
        if counts is None:
            continue
        if answer is not None:
            if (row["kind"], answer["id"]) in seen:
                continue
            seen.add((row["kind"], answer["id"]))
        counts["made"] += 1
        if answer is None:
            continue
        if row["kind"] == "similar":
            how = "other" if not answer["polarity"] else "agreed" if (answer["polarity"] > 0) == (row["says"] == "extra") else "disagreed"
        else:
            how = "agreed" if (answer["target"] and (answer["source"], answer["target"]) == (row["source"], row["target"])
                               or line_key(answer["corrected"]) == row["expected"]) else "disagreed"
        counts[how] += 1
        counts["answered"] += how != "other"
    return result
