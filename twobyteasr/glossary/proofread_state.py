"""Deterministic proofreading rules. Only the supplied rows and proposals may change.

The page owns the document, widgets, threads and undo stack. It passes the current
policy and text helpers at call time so callers can still replace them on the page.
"""
from __future__ import annotations

from bisect import bisect_left
from difflib import SequenceMatcher
import re


def _short_names(names, limit=4):
    names = list(names)
    return "、".join(names[:limit]) + ("…" if len(names) > limit else "")


# --------------------------------------------------------------------------
# Glossary input: "古龙 - 骨龙", "古龙 骨龙", Tab columns, arrows, one word
# --------------------------------------------------------------------------

_ITEM_SPLIT = re.compile(r"[\n、，,；;]+")
_ARROW = re.compile(r"\s*(?:→|->|=>|＝|=)\s*")
_DASH = re.compile(r"\s+[-–—－]+\s+")
_CJK = re.compile(r"[㐀-鿿豈-﫿]")


def parse_term_entry(item, *, arrow=_ARROW, dash=_DASH, cjk=_CJK):
    """One typed entry → dict(alias, canonical, how, ambiguous).

    Left is the wrong spelling / alias, right the standard spelling. Names
    keep their own hyphens and inner spaces ("Spider-Man", "Lord of Fire")."""
    item = str(item or "").strip()
    if not item:
        return None
    if "\t" in item:
        parts = [part.strip() for part in item.split("\t") if part.strip()]
        how = "tab"
    elif arrow.search(item):
        parts = [part.strip() for part in arrow.split(item) if part.strip()]
        how = "arrow"
    elif dash.search(item):
        parts = [part.strip() for part in dash.split(item) if part.strip()]
        how = "dash"
    else:
        words = item.split()
        if len(words) == 2 and (cjk.search(words[0]) or cjk.search(words[1])
                                or words[0].casefold() == words[1].casefold()):
            parts, how = words, "space"
        elif len(words) >= 2 and all(cjk.search(word) for word in words):
            parts, how = words, "space"
        elif len(words) >= 2:
            # Latin words with spaces are usually one name; ask, never guess.
            return dict(alias=None, canonical=item, how="name", ambiguous=True, pair=(words[0], words[-1]))
        else:
            parts, how = [item], "single"
    if not parts:
        return None
    canonical = parts[-1]
    aliases = [part for part in parts[:-1] if part != canonical]
    if how == "tab" and len(parts) > 2:
        canonical, aliases = parts[1], [parts[0]] if parts[0] != parts[1] else []
    return dict(alias=aliases[0] if aliases else None, aliases=tuple(aliases), canonical=canonical, how=how,
                ambiguous=False)


def parse_term_input(text, overrides=None, *, parse_entry=parse_term_entry, split=_ITEM_SPLIT):
    """Entries in input order without duplicates; ``overrides`` flips
    ambiguous lines ({line: "pair"|"name"})."""
    overrides = dict(overrides or {})
    entries, seen = [], set()
    for line in str(text or "").splitlines():
        items = [line] if "\t" in line else split.split(line)
        for item in items:
            entry = parse_entry(item)
            if entry is None:
                continue
            key = item.strip()
            if entry.get("ambiguous") and overrides.get(key) == "pair":
                alias, canonical = entry["pair"]
                entry = dict(alias=alias, aliases=(alias,), canonical=canonical, how="space", ambiguous=False,
                             flipped=True)
            elif entry.get("ambiguous") and overrides.get(key) == "name":
                entry = dict(entry, ambiguous=False, confirmed=True)
            entry["source"] = key
            pairs = [(alias, entry["canonical"]) for alias in entry.get("aliases") or ()] or [(None, entry["canonical"])]
            for pair in pairs:
                if pair in seen:
                    continue
                seen.add(pair)
                entries.append(dict(entry, alias=pair[0]))
    return entries


def _occurs(key, texts, fold=None):
    """Cues containing ``key`` with the resolver's ASCII word edges; ``fold``
    (a 繁體 project, 2026-10-19) compares both sides 简/繁 folded."""
    fold = fold or (lambda text: text)
    key = fold(key)
    edge = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[:1]) else ""
    tail = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[-1:]) else ""
    pattern = re.compile(edge + re.escape(key) + tail, re.I | re.ASCII)
    return sum(1 for text in texts if pattern.search(fold(str(text or ""))))


def recorded_revisions(project):
    snapshot = (getattr(project, "generation_metadata", None) or {}).get("terminology_snapshot") or {}
    return {str(row.get("id")): str(row.get("revision") or "") for row in snapshot.get("libraries", ())
            if isinstance(row, dict) and row.get("id")}


def issue_key(row_id, issue):
    return (row_id, issue["kind"] if issue["kind"] != "near" else "term", issue["span"], issue["original"],
            issue["replacement"])


def row_source_text(row):
    return row["base"]


def row_effective_text(row, stutter=True):
    """The caption as it is in the project. Every action on the page is
    written at once (2026-10-10), so nothing is waiting to be applied."""
    return row["base"]


def relocate_issue(issue, text):
    """Re-anchor ``issue`` to ``text`` or mark it stale (never reuse old indices).

    A name marker whose word is gone was answered by the edit itself."""
    a, b = issue["span"]
    if text[a:b] == issue["original"] and issue["original"]:
        return True
    hits = [m.start() for m in re.finditer(re.escape(issue["original"]), text)] if issue["original"] else []
    if len(hits) == 1:
        issue["span"] = (hits[0], hits[0] + len(issue["original"]))
        return True
    issue["stale"], issue["checked"] = True, False
    return False


TERM_KINDS = {"term", "near", "ai", "ai_review", "association", "consistency", "evidence"}
# Proposals from the page's own background checks, not from the glossary match.
LOCAL_KINDS = {"stutter", "merge", "consistency", "evidence"}


def resolve_overlaps(row, *, priority, term_kinds=TERM_KINDS):
    """One ticked proposal per character span; the higher-priority one wins.

    A stammer guess yields to any glossary/AI candidate on the same
    characters (对又又盾 may be 优优盾): it stays available, unticked."""
    for issue in row["issues"]:
        if issue["kind"] == "stutter" and issue["checked"] and not issue["reviewed"]:
            a, b = issue["span"]
            if any(other["kind"] in term_kinds and not other["stale"] and other["span"][0] < max(b, a + 1) + 1
                   and a - 1 < other["span"][1] for other in row["issues"]):
                issue["checked"] = False
    taken = []
    for issue in sorted(row["issues"], key=lambda item: priority.get(item["kind"], 8)):
        if not issue["checked"] or issue["stale"] or issue["kind"] == "suspect":
            continue
        a, b = issue["span"]
        if any(x < b and a < y or (a == b == x) for x, y in taken):
            issue["checked"] = False
            continue
        taken.append((a, max(b, a + 1) if a == b else b))


def replace_spans(text, spans, new):
    """``text`` with each [start, end) replaced by ``new`` exactly as typed;
    right to left, so earlier positions never shift."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _map_position(opcodes, position, *, end=False, before_insert=False):
    """Index in the new text for ``position`` of the old text.

    At an insertion point the position has two places; ``before_insert``
    picks the one in front of the inserted text."""
    for tag, i1, i2, j1, j2 in opcodes:
        if before_insert and tag == "insert" and position == i1 and not end:
            return j1
        if tag == "equal":
            if i1 <= position < i2 or end and i1 < position <= i2:
                return j1 + (position - i1)
        elif tag in {"replace", "delete"}:
            if i1 <= position < i2:
                return j2 if end else j1
            if end and position == i2:
                return j2
        elif tag == "insert" and position == i1 and not end:
            continue
    return opcodes[-1][4] if opcodes else position


def _context(text, a, b, size=2):
    return text[max(0, a - size):a], text[b:b + size]


def rebase_issue(issue, old_text, new_text, opcodes=None, *, matcher=SequenceMatcher,
                 map_position=_map_position, context=_context):
    """Follow ``issue`` from ``old_text`` to ``new_text``.

    Whether a proposal is in the project is read from the text itself, so
    writes from this page, Studio, undo and redo all land in the same state:
    the original wording at its place = not adopted, the replacement there =
    adopted; neither = stale (never reuse old indices)."""
    original, replacement = issue["original"], issue["replacement"]
    a, b = issue["span"]
    current = replacement if issue["checked"] else original
    left, right = issue.get("context") or context(old_text, a, b)
    if old_text == new_text:
        return True
    opcodes = opcodes if opcodes is not None else matcher(None, old_text, new_text, autojunk=False).get_opcodes()
    start = map_position(opcodes, a)
    end = map_position(opcodes, b, end=True) if b > a else start
    starts = list(dict.fromkeys((start, map_position(opcodes, a, before_insert=True))))

    def place(position, applied):
        length = len(replacement if applied else original)
        issue["span"] = (position, position + length)
        issue["checked"] = applied
        issue["context"] = context(new_text, position, position + length)
        issue["stale"] = False
        issue.pop("anchor", None)
        return True

    # 1) The same place with its neighbours: decide adopted / not adopted.
    order = sorted((True, False), key=lambda flag: -len(replacement if flag else original))
    for applied in order:
        word = replacement if applied else original
        for candidate in starts:
            anchor = candidate - len(left)
            if anchor >= 0 and new_text.startswith(left + word + right, anchor):
                return place(candidate, applied)
    # 2) The place itself, without neighbours (a neighbour changed too).
    # A diff can align either surviving copy of a repeated fragment.
    ambiguous = bool(current and old_text.count(current) > 1 and old_text.count(current) != new_text.count(current))
    for applied in order:
        word = replacement if applied else original
        for candidate in starts:
            unchanged = any(tag == 'equal' and x1 <= a and b <= x2
                            and candidate == y1+a-x1 for tag,x1,x2,y1,y2 in opcodes)
            if word and new_text.startswith(word, candidate) and (unchanged and not ambiguous or applied and word != current):
                return place(candidate, applied)
    if not replacement and original and start == end and current == original:
        return place(start, True)  # the characters this deletion named are gone
    # A unique word elsewhere alone does not establish its identity.
    for applied, word in ((False, original), (True, replacement)):
        if not word:
            continue
        hits = [m.start() for m in re.finditer(re.escape(word), new_text)]
        if len(hits) == 1 and (left or right) and new_text[max(0,hits[0]-len(left)):hits[0]+len(word)+len(right)] == left+word+right:
            return place(hits[0], applied)
    # Keep the text it was last valid in: undo/redo may bring that back.
    issue["anchor"] = (old_text, issue["checked"])
    issue["stale"], issue["checked"] = True, False
    return False


def rebase_issues(issues, old_text, new_text, *, proposal_changes, rebase=rebase_issue, matcher=SequenceMatcher):
    """``rebase_issue`` for a caption's proposals. A stale one is checked
    again against the text it was last valid in, so a replacement that is
    undone (or redone) shows the proposal as it was, not as expired."""
    opcodes = matcher(None, old_text, new_text, autojunk=False).get_opcodes()
    for issue in issues:
        if not issue["stale"]:
            rebase(issue, old_text, new_text, opcodes)
            continue
        anchor = issue.get("anchor")
        if anchor is None:
            continue
        anchor_text, checked = anchor
        issue["stale"], issue["checked"] = False, checked
        if anchor_text == new_text:
            issue.pop("anchor", None)
        else:
            rebase(issue, anchor_text, new_text)
    issues[:] = [issue for issue in issues if issue['stale'] or proposal_changes(issue, new_text)]


def adopt_text(text, issues, adopt=True):
    """``text`` with ``issues`` adopted (or reverted), right to left."""
    for issue in sorted(issues, key=lambda item: item["span"][0], reverse=True):
        a, b = issue["span"]
        if adopt and not issue["checked"] and text[a:b] == issue["original"]:
            text = text[:a] + issue["replacement"] + text[b:]
        elif not adopt and issue["checked"] and text[a:a + len(issue["replacement"])] == issue["replacement"]:
            text = text[:a] + issue["original"] + text[a + len(issue["replacement"]):]
    return text


def issue_pair(row, issue, *, single_replacement, adopt_text=adopt_text):
    """(old, new) words of a proposal, e.g. 古龙 → 骨龙 for a 古 → 骨 hit.

    Used for the batch replace offered on right click and for the proposal
    line: whole words (like 记住), never a lone character that would replace
    every 古 in the project. None for deletions, and for a lone character no
    name can be found around."""
    if not issue["replacement"]:
        return None
    key = (row["base"], issue["checked"], issue["span"])
    cached = issue.get("_pair")
    if cached is not None and cached[0] == key:
        return cached[1]
    text = row["base"]
    before, after = ((adopt_text(text, [issue], adopt=False), text) if issue["checked"]
                     else (text, adopt_text(text, [issue], adopt=True)))
    pair = single_replacement(before, after) if before != after else None
    own = issue["original"], issue["replacement"]
    if pair is None or issue["kind"] in ("term", "near") and pair[0] in own[0]:
        pair = own if len(own[0]) > 1 else None  # what the glossary found is the whole name already
    issue["_pair"] = (key, pair)
    return pair


def group_pair(row, group, *, text_changes, issue_pair):
    """(old, new) for a batch replace started from a proposal group: the
    whole name when the group belongs to one (魔草巫灵 → 魔草乌灵), else the
    whole word (古龙 → 骨龙); never a lone character. None for deletions."""
    if group is None or group["options"] or group["after"] is None:
        return None
    before, after = group["before"], group["after"]
    changes = text_changes(before, after)
    if not changes:
        return None
    if len(group["parts"]) == 1 and not (group["name"] or group["formed"]):
        return issue_pair(row, row["issues"][group["parts"][0]])
    i1, i2, j1, j2 = changes[0][0], changes[-1][1], changes[0][2], changes[-1][3]
    for name, text, (x1, x2) in ((group["name"], before, (i1, i2)), (group["formed"], after, (j1, j2))):
        if not name:
            continue
        at = text.find(name)
        while at >= 0:
            if at <= x1 and x2 <= at + len(name):
                # The text around the changes is the same on both sides.
                left, right = x1 - at, at + len(name) - x2
                left = min(left, i1, j1)
                right = min(right, len(before) - i2, len(after) - j2)
                i1, i2, j1, j2 = i1 - left, i2 + right, j1 - left, j2 + right
                break
            at = text.find(name, at + 1)
        break
    old, new = before[i1:i2], after[j1:j2]
    if not old or not new:
        return None
    return old, new


def keep_applied(row, kinds):
    """Proposals already written stay attached while their check reruns."""
    return [issue for issue in row["issues"] if issue["kind"] in kinds
            and (issue.get('application_parts') or issue["checked"] and not issue["stale"])]


def row_state(row, groups, *, moves_of):
    """(has proposals, needs a look, changed here) of one caption.

    A group is one proposal (one decision); a suspected name without a
    candidate is something to look at, not a proposal."""
    current = any(group['state'] != 'adopted' and not group['reviewed'] for group in groups)
    if current and not row.get('review_dismissed'):
        row['review_retained'] = True
    moves = bool(moves_of(row))
    suggested = bool(current) and not row.get('review_dismissed') or moves
    pending = moves or any(group["state"] != "adopted" and not group["reviewed"] for group in groups) or any(
        issue["kind"] == "suspect" and not issue["stale"] and not issue["reviewed"] for issue in row["issues"])
    changed = row["base"] != row["origin"]
    return suggested, pending, changed


def row_summary(row, groups):
    """Return counters for this row and the number eligible for direct adoption."""
    summary = dict(
        proposals=len(groups),
        adopted=sum(g['state'] == 'adopted' for g in groups),
        remaining=sum(g['state'] != 'adopted' and not g['reviewed'] for g in groups),
        asked=sum(g['pending'] and g['state'] != 'adopted' and not g['reviewed'] for g in groups),
        suspects=sum(i['kind'] == 'suspect' and not i['stale'] for i in row['issues']),
        changed=int(row['base'] != row['origin']),
        ignored=int(bool(row.get('review_dismissed')) or any(i.get('ignored') for i in row['issues'])),
    )
    sure = 0 if row.get('review_dismissed') else sum(
        group['state'] != 'adopted' and not group['reviewed'] and not group['options'] and not group['pending']
        and all(row['issues'][part]['kind'] != 'merge' for part in group['parts']) for group in groups)
    return summary, sure


def grouped_counts(rows, included, states, summaries):
    """The filter counts only visible groups. Totals also cover hidden speakers."""
    counted = {'all': set(), 'suggested': set(), 'pending': set(), 'changed': set()}
    changed, ignored = set(), set()
    for row in rows:
        identity = row['cue_id']
        group = row.get('group_id', identity)
        if included.get(identity, False):
            counted['all'].add(group)
            flags = states.get(identity, (False, False, False))
            for label, flag in zip(('suggested', 'pending', 'changed'), flags):
                if flag:
                    counted[label].add(group)
        if row['base'] != row['origin']:
            changed.add(group)
        if summaries.get(identity, {}).get('ignored'):
            ignored.add(group)
    return {label: len(values) for label, values in counted.items()}, len(changed), len(ignored)


def sorted_groups(rows, group_indices, visible, hidden, *, searching, unnamed):
    """Group bilingual rows and place one gap per run of hidden speakers."""
    gaps = {}
    shown = sorted(i for group in visible for i in group_indices.get(group, ()))
    for index in sorted(hidden):
        row = rows[index]
        gap = gaps.setdefault(bisect_left(shown, index), dict(count=0, names=[], speakers=[], search=searching))
        gap['count'] += 1
        if row.get('speaker_id', '') not in gap['speakers']:
            gap['speakers'].append(row.get('speaker_id', ''))
            gap['names'].append(row['speaker'][0] or unnamed)
    return shown, gaps


def batch_choices(row, groups, unresolved, auto):
    """Separate direct choices from proposals requiring explicit confirmation."""
    chosen, confirm = [], False
    for group in groups:
        issues = [row['issues'][index] for index in group['parts']]
        pending = [issue for issue in issues if issue in unresolved]
        if not pending:
            continue
        if (group['options'] or group['after'] in (None, row['base'])
                or any(issue['kind'] == 'merge' for issue in issues)
                or group['pending'] and row['cue_id'] in auto):
            confirm = True
        else:
            chosen.extend(pending)
    return chosen, confirm or bool(unresolved and not chosen)


def ordered_proposals(row, fresh, keep, *, priority, key_of=issue_key, context=_context):
    """Prefer already applied proposals, break ties stably, then sort by span."""
    new = []
    seen = {key_of(row['cue_id'], issue) for issue in keep if issue['checked'] or issue.get('application_parts')}
    for issue in sorted(fresh, key=lambda item: priority.get(item["kind"], 8)):
        key = key_of(row["cue_id"], issue)
        if key in seen:
            continue
        if issue['kind'] in {'suspect', 'merge'}:
            seen.add(key)
        issue["context"] = context(row["base"], *issue["span"])
        new.append(issue)
    new.sort(key=lambda item: (item["span"][0], priority.get(item["kind"], 8)))
    return new + keep


def merge_sources(candidates, parts, issue, *, proposal_kinds):
    """Keep the original order of distinct sources for a combined proposal."""
    issue['source_kinds'] = proposal_kinds(candidates, parts)
    sources = []
    for part in parts:
        provenance = dict(candidates[part].get('provenance') or {})
        for source in provenance.pop('sources', []) + [provenance]:
            if source and source not in sources:
                sources.append(source)
    issue['provenance'] = dict(issue.get('provenance') or {}, sources=sources)


def ordered_libraries(catalog, chosen):
    return sorted(catalog, key=lambda row: (str(row["id"]) not in chosen, str(row["name"]).casefold()))
