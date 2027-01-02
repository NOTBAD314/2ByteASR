"""Download segment onset anchors, kept separate from measured acoustic words.

YouTube automatic captions give one segment per word with its start time;
those onsets become the caption's words (``onset_words``, 2026-10-26)."""
from __future__ import annotations
import copy

SENTENCE_TIMING = "downloaded_sentence_or_segment_start"
CUT_REVIEW = "download_clip_cut_needs_text_review"


def single_word(text, start_ms, end_ms, evidence_ref):
    """An automatic caption row that is one space-separated word ("wearing"):
    YouTube sends it as one segment without an offset, so it starts with its
    row. Chinese / Japanese rows are never one word."""
    import unicodedata
    stripped = text.strip()
    if not stripped or any(ch.isspace() or unicodedata.east_asian_width(ch) in ("W", "F") for ch in stripped):
        return []
    lo = text.index(stripped)
    return [dict(text=stripped, char_start=lo, char_end=lo + len(stripped), start_ms=int(start_ms),
                 end_ms=int(end_ms), evidence_ref=evidence_ref)]


def onset_words(text, anchors, start_ms, end_ms, evidence_ref):
    """Words of a downloaded caption from its segment onsets, or [].

    Only when every word of ``text`` starts at a known onset; a word ends where
    the next one starts (the caption's end for the last) because the source
    gives no word ends. Punctuation-only segments are not words; two segments
    starting at the same moment become one word."""
    from ..recognition.cue_word_alignment import content_positions
    rows = []
    for anchor in sorted(anchors, key=lambda a: (int(a["char_start"]), int(a["start_ms"]))):
        if anchor.get("precision") in {"estimated", "shared_segment", "row_start"}:
            continue
        lo, hi = int(anchor["char_start"]), int(anchor["char_end"])
        while lo < hi and text[lo].isspace():
            lo += 1
        while hi > lo and text[hi-1].isspace():
            hi -= 1
        if hi <= lo or not content_positions(text[lo:hi]):
            continue
        onset = min(max(int(anchor["start_ms"]), int(start_ms)), int(end_ms) - 1)
        if rows and onset < rows[-1]["start_ms"]:
            return []   # onsets out of text order: not a word stream
        if rows and (onset == rows[-1]["start_ms"] or lo < rows[-1]["char_end"]):
            rows[-1]["char_end"] = max(rows[-1]["char_end"], hi)
            continue
        rows.append(dict(char_start=lo, char_end=hi, start_ms=onset,
                         interval_end=anchor.get("end_ms") if anchor.get("precision") == "segment_interval" else None))
    if not rows:
        return []
    covered = set()
    for row in rows:
        covered.update(range(row["char_start"], row["char_end"]))
    if any(index not in covered for index, _char in content_positions(text)):
        return []
    words = []
    for index, row in enumerate(rows):
        end = rows[index+1]["start_ms"] if index + 1 < len(rows) else int(end_ms)
        if row["interval_end"] is not None and row["start_ms"] < int(row["interval_end"]) < end:
            end = int(row["interval_end"])
        if end <= row["start_ms"]:
            return []
        words.append(dict(text=text[row["char_start"]:row["char_end"]], char_start=row["char_start"],
                          char_end=row["char_end"], start_ms=row["start_ms"], end_ms=end,
                          evidence_ref=evidence_ref))
    return words


def cue_start_anchors(project, cue):
    if project is None:
        return []
    return starts_in(project.studio_state.get("caption_timeline", {}).get("instances", {}).get(cue.id, {}), cue)


def starts_in(receipt, cue):
    """The known word starts of ``cue``, whose receipt this is, where it is now."""
    if receipt.get("anchor_base_text") != cue.text:
        return []  # A text edit must not keep stale character indexes.
    base = receipt.get("anchor_base_interval", ())
    if len(base) != 2 or cue.end_ms-cue.start_ms != base[1]-base[0]:
        return []  # Trimming/stretching needs a new explicit mapping.
    delta = cue.start_ms-base[0]
    return [dict(row, start_ms=row["start_ms"]+delta,
                 **({"end_ms":row["end_ms"]+delta} if "end_ms" in row else {})) for row in receipt.get("segment_anchors", [])
            if cue.start_ms <= row["start_ms"]+delta < cue.end_ms
            and row.get("precision") not in {"estimated", "shared_segment", "row_start"}
            and cue.text[row["char_start"]:row["char_end"]] == row["text"]]


def split_at_source_starts(project, cue, indices):
    anchors = cue_start_anchors(project, cue)
    times = []
    for index in indices:
        right = next((a for a in anchors if a["char_start"] >= index+1
                      and not cue.text[index+1:a["char_start"]].strip()), None)
        if right is None:
            return []
        times.append(right["start_ms"])
    bounds = [cue.start_ms, *times, cue.end_ms]
    if any(b-a < 50 for a, b in zip(bounds, bounds[1:])):
        return []
    return list(zip(bounds, bounds[1:]))


def inherit_start_anchors(project, removed, inserted, after):
    """Only a text-conserving split/merge can inherit source start indexes."""
    if "".join(c.text for c in removed) != "".join(c.text for c in inserted):
        return
    anchors, offset = [], 0
    for cue in removed:
        anchors.extend(dict(a, char_start=a["char_start"]+offset, char_end=a["char_end"]+offset)
                       for a in cue_start_anchors(project, cue))
        offset += len(cue.text)
    offset = 0
    for cue in inserted:
        rows = [dict(a, char_start=a["char_start"]-offset, char_end=a["char_end"]-offset)
                for a in anchors if offset <= a["char_start"] < a["char_end"] <= offset+len(cue.text)
                and cue.start_ms <= a["start_ms"] < cue.end_ms]
        if rows and after.get(cue.id) is not None:
            after[cue.id].update(segment_anchors=copy.deepcopy(rows),
                anchor_base_text=cue.text, anchor_base_interval=[cue.start_ms, cue.end_ms])
        offset += len(cue.text)


def _linked_clips(project, link):
    """(track, clip) for each clip that is, or was cut from, the one the caption came with.

    A generated edit can play one passage twice; ``instance_id`` then says which one the caption is on."""
    from .studio_edit_sequence import sequence_of
    lineage = sequence_of(project).segment_lineage
    clips = [(track, clip) for track in project.video_tracks for clip in track.clips if clip.asset_id == link["asset_id"]]

    def family(name):
        return [pair for pair in clips if name and (pair[1].id == name or name in lineage.get(pair[1].id, []))]
    own, every = family(link.get("instance_id")), family(link["clip_id"])
    if not own:
        return every
    # What plays on from that clip without a gap (two highlights side by side, a change of speed) belongs to it.
    ends = {(id(track), at, source) for track, clip in own
            for at, source in ((clip.timeline_in_ms, clip.source_in_ms), (clip.timeline_out_ms, clip.source_out_ms))}
    known = {id(clip) for _track, clip in own}
    for ahead in (False, True):
        for track, clip in sorted(every, key=lambda pair: pair[1].timeline_in_ms, reverse=not ahead):
            start, end = ((id(track), clip.timeline_in_ms, clip.source_in_ms), (id(track), clip.timeline_out_ms, clip.source_out_ms))
            if id(clip) not in known and (start if ahead else end) in ends:
                own.append((track, clip))
                known.add(id(clip))
                ends.update((start, end))
    return own


def _shown_at(clip, source_ms):
    """Project time of a source moment inside the clip. In a slowed clip the source's last
    millisecond can round to just past the clip's end; it is still the end."""
    from .clip_time_mapper import source_to_project
    mapped = source_to_project(clip, source_ms)
    return clip.timeline_out_ms if mapped is None else mapped


def _shown_pieces(clips, link):
    """The pieces of the caption's passage it is shown on, as (source start, source end, shown from,
    shown to, clip), and whether they play it whole. Pieces that play on without a gap count as one,
    so a razor cut changes nothing; of several such runs only the longest counts."""
    source_lo, source_hi = link["source_interval"]
    spans = []
    for _track, clip in clips:
        a,b=max(source_lo,clip.source_in_ms),min(source_hi,clip.source_out_ms)
        if b>a:
            spans.append((a,b,_shown_at(clip,a),_shown_at(clip,b),clip))
    spans.sort(key=lambda s:s[0])
    runs = []
    for span in spans:
        # The clips' own edges: a slowed clip's last source millisecond rounds to some way off its end.
        joined = next((run for run in runs if run[-1][1]==span[0]
                       and abs(run[-1][4].timeline_out_ms-span[4].timeline_in_ms)<=1), None)
        if joined:
            joined.append(span)
        else:
            runs.append([span])
    if not runs:
        return [], False
    run = max(runs,key=lambda run:run[-1][1]-run[0][0])
    return run, run[0][0]==source_lo and run[-1][1]==source_hi


def following(receipt, start_ms, end_ms):
    """The link of a caption that is where its clip put it: None without one, and once it was timed by hand."""
    link = (receipt or {}).get("link_follow")
    return link if link and link["timeline_interval"] in (None, [start_ms, end_ms]) else None


def part_basis(project, cue):
    """What the parts of a caption take over when a cut divides it between words:
    (link, or None when it no longer follows its clip; known word starts).
    None in a project without downloads. Read it before the parts' receipts are written."""
    if not project.studio_state.get("link_imports"):
        return None
    receipt = project.studio_state["caption_timeline"]["instances"].get(cue.id)
    return following(receipt, cue.start_ms, cue.end_ms), cue_start_anchors(project, cue)


def source_span(project, basis, start_ms, end_ms):
    """The source interval heard at [start_ms, end_ms), read from the clips before they
    are cut and rounded as the razor rounds. None when the clip is not there."""
    from .studio_clip_edit import split_source
    if not basis or not basis[0]:
        return None
    lo, hi = basis[0]["source_interval"]
    clips = _linked_clips(project, basis[0])

    def source(time_ms, end):
        found = [split_source(project, track, clip, time_ms) for track, clip in clips
                 if (clip.timeline_in_ms < time_ms <= clip.timeline_out_ms if end
                     else clip.timeline_in_ms <= time_ms < clip.timeline_out_ms)]
        inside = [min(max(value, lo), hi) for value in found]
        return min(zip(found, inside), key=lambda pair: abs(pair[0]-pair[1]))[1] if found else None
    a, b = source(start_ms, False), source(end_ms, True)
    return [a, b] if a is not None and b is not None and a < b else None


def follow_again(project, was, receipt):
    """A caption put back as it was before a generated edit follows its clip again.
    ``was``: its stored row, with the time it had then."""
    if project.studio_state.get("link_imports") and (link := following(receipt, was["start_ms"], was["end_ms"])):
        link["timeline_interval"] = None


def bind_part(project, basis, part, lo, offset, source, cut_word, *, on="", cut_from=()):
    """One part of a divided caption follows its own words only.

    ``part`` holds the caption's text from character ``lo`` on, moved by ``offset``;
    ``source`` is its own source interval. ``cut_word``: the cut went through a word, so
    the text needs a look. ``on``: the clip a generated edit put the part on, cut from the
    clips named in ``cut_from``. ``timeline_interval`` None tells the remap that ends this edit
    that the receipt already describes the part and only its place has to be read off the clips."""
    if basis is None:
        return
    link, anchors = basis
    receipt = project.studio_state["caption_timeline"]["instances"][part.id]
    receipt.pop("link_follow", None)
    if link and on:
        link = dict(link, instance_id=on) if {link["clip_id"], link.get("instance_id")}.intersection(cut_from) else None
    if link and source:
        receipt["link_follow"] = dict(link, source_interval=list(source), timeline_interval=None)
        if cut_word:
            receipt["link_follow"]["cut_word"] = True
    keep_starts(receipt, anchors, part, lo, offset, source)


def keep_starts(receipt, anchors, part, lo, offset, source=None):
    """The known word starts of a caption that ``part`` takes over; see ``bind_part``."""
    rows = []
    for anchor in anchors:
        at = anchor["char_start"]-lo
        text = anchor["text"][:max(0, len(part.text)-at)]
        start = anchor["start_ms"]+offset
        if (at < 0 or not text or anchor["text"][len(text):].strip()
                or not part.start_ms <= start < part.end_ms):
            continue
        row = dict(anchor, text=text, char_start=at, char_end=at+len(text), start_ms=start)
        if source and "source_start_ms" in row:
            row["source_start_ms"] = min(max(row["source_start_ms"], source[0]), source[1]-1)
        if "end_ms" in row:
            row["end_ms"] += offset
            if row["end_ms"] > part.end_ms:
                row.pop("end_ms")
                row["precision"] = "segment_start"
            elif source and "source_end_ms" in row:
                row["source_end_ms"] = min(row["source_end_ms"], source[1])
        rows.append(row)
    receipt.update(segment_anchors=rows, anchor_base_text=part.text,
                   anchor_base_interval=[part.start_ms, part.end_ms])


def shown_source(project, link):
    """The part of the recording that a caption following ``link`` is shown on, as [start, end]; None without one."""
    run = _shown_pieces(_linked_clips(project, link), link)[0]
    return [run[0][0], run[-1][1]] if run else None


def _follow_words(receipt, old, original, cue, shown, complete):
    """Downloaded word onsets move with their caption; a cut or retimed
    caption falls back to sentence timing instead of keeping stale words.
    A length that differs by a source millisecond is the rounding of a clip at another speed.
    Words measured by a re-alignment are ``_follow_measured``'s."""
    from ..recognition.cue_word_alignment import DOWNLOADED_WORD_ONSETS
    from .studio_clip_edit import _rate
    if old.get("word_alignment") != DOWNLOADED_WORD_ONSETS or not old.get("words"):
        return
    words, alignment = [], SENTENCE_TIMING
    rounding = max(1, 1/_rate(shown[0][4]))
    if complete and abs((cue.end_ms - cue.start_ms) - (original.end_ms - original.start_ms)) <= rounding:
        delta = cue.start_ms - original.start_ms
        moved = [dict(w, start_ms=w["start_ms"]+delta, end_ms=min(w["end_ms"]+delta, cue.end_ms))
                 for w in old["words"]]
        if all(w["start_ms"] < w["end_ms"] for w in moved):
            words, alignment = moved, DOWNLOADED_WORD_ONSETS
    receipt.update(words=words, word_alignment=alignment, word_base_words=copy.deepcopy(words),
                   word_base_interval=[cue.start_ms, cue.end_ms], word_base_alignment=alignment,
                   word_clock_offset_ms=0)


def _graded_at(rows, at):
    """Graded cut positions (``boundary_grades``) with each of their times put through ``at``."""
    return [dict(row, **{key: [at(value) for value in row[key]]
                         for key in ("at_ms", "second_ms", "pause_ms") if row.get(key)}) for row in rows]


def _sound_moves(before, link, now):
    """Where the sound heard at a project time plays after the edit, read through the source.
    ``now``: the pieces the caption is shown on. None when it was cut away; with ``cut`` False
    the time is only converted, for a pause that may lie outside the clip."""
    from .studio_clip_edit import _rate
    was = _shown_pieces(_linked_clips(before, link), link)[0]
    if not was:
        return None

    def at(time_ms, cut=True):
        old = min(was, key=lambda s: max(s[2]-time_ms, time_ms-s[3]))[4]
        rate = _rate(old)
        source = old.source_in_ms + (time_ms-old.timeline_in_ms)*rate
        new = min(now, key=lambda s: max(s[0]-source, source-s[1]))[4]
        moved = round(new.timeline_in_ms + (source-new.source_in_ms)/_rate(new))
        if not cut:
            return moved
        # At another speed whole project milliseconds do not name an exact source moment.
        slack = 0 if rate == 1 else max(1, rate)
        if not new.source_in_ms-slack <= source <= new.source_out_ms+slack:
            return None
        return min(max(moved, new.timeline_in_ms), new.timeline_out_ms)
    return at


def _carried(words, at):
    """``words`` where ``at`` (``_sound_moves``) puts their sound; none when one is no longer whole."""
    rows = [dict(w, start_ms=at(w["start_ms"]), end_ms=at(w["end_ms"])) for w in words] if at else []
    whole = all(None not in (w["start_ms"], w["end_ms"]) and w["start_ms"] < w["end_ms"] for w in rows)
    return rows if whole else []


def _follow_measured(before, after, cue, receipt, old, original, placed, link, shown, complete):
    """What a re-alignment measured is on the project clock too and goes where the caption goes:
    words and their basis, the evidence clock, graded cut positions, a batch replacement's words.

    ``placed`` is where the edit itself had put the caption. A ripple, a cut or an inserted hold
    has then moved the words already, so only the way from there is left; a remainder within the
    rounding of a clip at another speed is none. When the clip was trimmed into the caption or
    plays at another speed, every word is put where its sound is now. If one of them is no longer
    whole, none is kept: the caption has sentence timing until it is aligned again."""
    from ..recognition.cue_word_alignment import DOWNLOADED_WORD_ONSETS
    from .studio_caption_timeline import CLOCK, _shift_term_override
    from .studio_clip_edit import _rate
    here = cue.start_ms, cue.end_ms
    divided = link["timeline_interval"] is None
    settled = divided or placed != (original.start_ms, original.end_ms)
    rounding = max(1, 1/_rate(shown[0][4])) if settled else 0
    if max(abs(a-b) for a, b in zip(here, placed)) <= rounding:
        return
    onsets = old.get("word_alignment") == DOWNLOADED_WORD_ONSETS  # _follow_words places them
    override = after.studio_state.get("term_word_overrides", {}).get(cue.id)
    replaced = before.studio_state.get("term_word_overrides", {}).get(cue.id, override)
    if complete and (divided or abs((here[1]-here[0]) - (original.end_ms-original.start_ms)) <= 1):
        delta = here[0]-placed[0]
        if not onsets:
            for key in ("words", "word_base_words"):
                if receipt.get(key):
                    receipt[key] = [dict(w, start_ms=w["start_ms"]+delta, end_ms=w["end_ms"]+delta) for w in receipt[key]]
            if receipt.get("word_base_interval"):
                receipt["word_base_interval"] = [value+delta for value in receipt["word_base_interval"]]
        if CLOCK in receipt:
            receipt[CLOCK] = int(receipt[CLOCK])+delta
        if divided:  # these describe the whole caption; a part that still has its text needs them
            if override and override.get("words") and override.get("text") == cue.text:
                override["words"] = _carried(replaced.get("words", ()), _sound_moves(before, link, shown))
        else:
            _shift_term_override(after, cue.id, delta)
            if receipt.get("boundaries"):
                # A ripple does not move these, so they have the whole way to go.
                way = here[0]-original.start_ms
                receipt["boundaries"] = _graded_at(receipt["boundaries"], lambda value: value+way)
        return
    if settled and not receipt.get("words"):
        return  # the edit's own cut left no whole word
    at = None if divided else _sound_moves(before, link, shown)  # a part's words are on the cut's clock already
    measured = old.get("words") or []
    words = _carried(measured, at)
    if not onsets:
        alignment = old.get("word_alignment", "exact_token_text") if words or not measured else SENTENCE_TIMING
        receipt.update(text=old.get("text", cue.text), words=words, word_alignment=alignment,
                       word_base_words=copy.deepcopy(words), word_base_interval=list(here),
                       word_base_alignment=alignment, word_clock_offset_ms=0)
    # Evidence without kept words would only be read back as words at the old times.
    shifts = {b[key]-a[key] for a, b in zip(measured, words) for key in ("start_ms", "end_ms")}
    if receipt.pop(CLOCK, None) is not None and CLOCK in old and len(shifts) == 1:
        receipt[CLOCK] = int(old[CLOCK])+shifts.pop()
    if words and old.get("boundaries"):
        receipt["boundaries"] = _graded_at(old["boundaries"], lambda value: at(value, cut=False))
    else:
        for key in ("boundaries", "boundary_policy", "boundary_second"):
            receipt.pop(key, None)
    if override and override.get("words"):
        override["words"] = _carried(replaced.get("words", ()), at)


def remap_download_captions(before, after):
    """Follow only download-bound instances; unrelated independent captions stay put.

    A manual timing edit detaches the follow behavior. Razor-only adjacent
    instances remain one sentence; discontinuous/trimmed sentences get review
    rather than fabricated text or duplicated words. A caption this edit divided
    between words arrives with its own words and source interval (``bind_part``).
    """
    old_cues = {cue.id: cue for cue in before.cues}
    old_receipts = before.studio_state.get("caption_timeline", {}).get("instances", {})
    receipts = after.studio_state.get("caption_timeline", {}).get("instances", {})
    review, families = [], {}
    for cue in after.cues:
        receipt = receipts.get(cue.id, {})
        link = receipt.get("link_follow")
        if link and link["timeline_interval"] is None:
            old, original, anchors = dict(receipt), copy.copy(cue), cue_start_anchors(after, cue)
        else:
            old, original = old_receipts.get(cue.id, {}), old_cues.get(cue.id)
            if not link or original is None:
                continue
            if list(link["timeline_interval"]) != [original.start_ms, original.end_ms]:
                receipt.pop("link_follow", None)
                continue
            anchors = cue_start_anchors(before, original)
        family = link["asset_id"], link["clip_id"], link.get("instance_id")
        if family not in families:
            families[family] = _linked_clips(after, link)
        selected, complete = _shown_pieces(families[family], link)
        if not selected:
            # Removed media: preserve current text for review, never silently delete it.
            receipt["review"]="download_media_removed_needs_text_review"
            review.append(cue.id)
            receipt.pop("link_follow", None)
            continue
        placed = cue.start_ms, cue.end_ms
        cue.start_ms,cue.end_ms=selected[0][2],selected[-1][3]
        if not complete or link.get("cut_word"):
            receipt["review"]=CUT_REVIEW
            review.append(cue.id)
        _follow_measured(before, after, cue, receipt, old, original, placed, link, selected, complete)
        _follow_words(receipt, old, original, cue, selected, complete)
        mapped = []
        for anchor in anchors:
            # Source anchors persisted at import; an onset remains a point.
            source = anchor.get("source_start_ms")
            owner = next((s for s in selected if source is not None and s[0]<=source<s[1]),None)
            if owner:
                value = dict(anchor,start_ms=_shown_at(owner[4],source))
                if "end_ms" in value:
                    source_end = value.get("source_end_ms")
                    end_owner = next((s for s in selected if source_end is not None and s[0]<source_end<=s[1]),None)
                    if end_owner:
                        value["end_ms"] = _shown_at(end_owner[4],source_end)
                    else:
                        value.pop("end_ms",None);value["precision"]="segment_start"
                mapped.append(value)
        receipt.update(segment_anchors=mapped,anchor_base_interval=[cue.start_ms,cue.end_ms],
                       anchor_base_text=original.text)
        receipt["link_follow"] = dict(link,timeline_interval=[cue.start_ms,cue.end_ms])
    after.studio_state["link_import_clip_review"] = review
