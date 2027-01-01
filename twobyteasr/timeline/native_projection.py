"""Publish one committed Document Core patch into Studio's display indexes.

The direction, boundary objects, audio links and split ancestry are all supplied
by the worker. No command, journal or reversible Python edit is constructed here.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import replace
from itertools import accumulate
import marshal
from operator import attrgetter
from types import MappingProxyType, SimpleNamespace

from .caption_revision import ChangedIds, current
from .set_aside_captions import KEY as WAITING, waiting
from .managed_view import CaptionView, TERMS, bands_after, entry, epochs_after, flatten, published, with_statuses
from .studio_caption_timeline import DISABLED_KEY, KEY
from .studio_edit_sequence import TimelineMarker, VideoSegment, runtime_of, sequence_of
from ..projects.document_read import read_fields, read_value
from ..projects.save_ownership import access
from ..projects.studio_project import AudioClip, StudioCue, VideoClip
from ..projects.studio_revisions import CaptionField, RenderCueDTO, thaw_json
from ..projects.studio_runtime_state import DirtyDomain as D, StateDelta, state_for


_VIDEO_GESTURES = frozenset(("move", "trim_start", "trim_end", "timing"))
_MEDIA_OPS = _VIDEO_GESTURES | {"ripple", "split", "delete"}
# What an edit can take along besides clips and captions (``along``, ``with_transitions``).
_ALONG = frozenset((("edit_sequence", "in_point_ms"), ("edit_sequence", "out_point_ms"), ("edit_sequence", "markers"),
                    ("studio_state", "chapter_bar"), ("studio_state", "audio_keyframes"),
                    ("studio_state", "clip_transitions"), ("studio_state", WAITING)))


def _gesture_reason(project, command):
    """Check the domain shared by Studio's primary lane and native media edits."""
    from .held_pictures import held
    from ..projects.studio_project import _asset_has_audio

    op = command["op"]
    move = op == "move"
    keys = command.get("ids", ()) if move else (command.get("id"),)
    if (not keys or not all(isinstance(key, str) and key.startswith("video:") for key in keys)
            or "target_track" in command):
        return "non-primary selection"
    selected = {key[6:] for key in keys}
    lane = project.video_tracks[0]
    seq = sequence_of(project)
    if len(seq.segments) != len(lane.clips):
        return "noncanonical sequence"
    audio = project.audio_tracks[0] if project.audio_tracks else None
    groups = project.av_track_groups
    if audio is not None:
        if (len(groups) != 1 or groups[0].video_track_id != lane.id or groups[0].audio_track_id != audio.id
                or audio.stream_ordinal >= 0 or len(audio.clips) != len(lane.clips)):
            return "noncanonical audio linkage"
    elif groups:
        return "missing linked audio"
    by = command.get("by", 0)
    if move and (not isinstance(by, int) or not by):
        return "empty movement"
    assets = {m.asset_id: m for m in project.media_pool}
    found = cursor = previous_end = 0
    for index, clip in enumerate(lane.clips):
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        if start < previous_end:
            return "existing overlap"
        previous_end = end
        if clip.id not in selected:
            continue
        found += 1
        asset = assets.get(clip.asset_id)
        if (asset is None or held(asset) or clip.playback_rate != 1 or
                end - start != clip.source_out_ms - clip.source_in_ms or
                not 0 <= clip.source_in_ms < clip.source_out_ms <= asset.duration_ms):
            return "retimed or synthetic media"
        if any(k not in ("blendMode", "chromaKey") for k in clip.effects):
            return "clip automation"
        segment = seq.segments[index]
        if (segment.id != clip.id or segment.source_path != asset.canonical_source or
                (segment.timeline_in_ms, segment.timeline_out_ms, segment.source_in_ms, segment.source_out_ms)
                != (start, end, clip.source_in_ms, clip.source_out_ms)):
            return "noncanonical segment"
        if audio is not None:
            sound = audio.clips[index]
            if (not _asset_has_audio(asset) or sound.linked_video_clip_id != clip.id or
                    sound.link_group_id != groups[0].id or sound.asset_id != clip.asset_id or
                    sound.playback_rate != 1 or
                    (sound.timeline_in_ms, sound.timeline_out_ms, sound.source_in_ms, sound.source_out_ms)
                    != (start, end, clip.source_in_ms, clip.source_out_ms)):
                return "unaligned sound"
        elif clip.audio_enabled:
            return "missing audio component"
        if move:
            # A common displacement preserves the order of all selected rows.
            # Walk stationary neighbours once, including gaps beyond the tail.
            if start + by < 0 or end + by > 2**63 - 1:
                return "outside timeline"
            while cursor < len(lane.clips):
                other = lane.clips[cursor]
                if other.id in selected or other.timeline_out_ms <= start + by:
                    cursor += 1
                    continue
                if other.timeline_in_ms < end + by:
                    return "destination collision"
                break
        else:
            left = command.get("at") if op == "trim_start" else command.get("start", start)
            right = command.get("at") if op == "trim_end" else command.get("end", end)
            if (not isinstance(left, int) or not isinstance(right, int)
                    or not start <= left < right <= end or (left, right) == (start, end)):
                return "extension or empty trim"
    return "" if found == len(selected) else "unknown clip selection"


def unsupported_reason(project, command, *, page=None, _split_hit=None, _linked_primary=False):
    op = command.get("op")
    if op not in _MEDIA_OPS:
        return "unsupported operation"
    if op == "split" and not command.get("id", "").startswith("video:"):
        return "non-video split"
    if op == "delete" and not all(k.startswith("video:") for k in command.get("ids", ())):
        return "non-video selection"
    if getattr(project, "_caption_preview_active", False):
        return "caption preview"
    with access(project):
        if project.render_settings.get("_cue_domain") != "timeline":
            return "source-time captions"
        if not project.video_tracks or (len(project.video_tracks)!=1 and not _linked_primary) or project.video_tracks[0].id != "V1":
            return "multiple video lanes"
        beds = [t for t in project.audio_tracks if not t.linked_video_track_id]
        if beds:
            # Inward trims touch only V1 and its aligned A1 partner. Keep
            # checking secondary links and locks before _gesture_reason.
            if (op not in ("ripple", "split", "delete", "trim_start", "trim_end", "timing")
                    or len(project.audio_tracks) != len(beds) + 1):
                return "independent audio"
            if any(t.stream_ordinal >= 0 or any(c.linked_video_clip_id or c.link_group_id for c in t.clips)
                   for t in beds):
                return "ambiguous secondary audio"
            if any(any(a.timeline_out_ms > b.timeline_in_ms for a,b in zip(t.clips,t.clips[1:])) for t in beds):
                return "noncanonical secondary audio"
            if command.get('fixed_audio') and command['fixed_audio'] != [t.id for t in beds]:
                return "stale sound selection"
        if not _linked_primary and (any(t.linked_video_track_id not in ('V1', '', None) for t in project.audio_tracks) or (
                len(project.audio_tracks) > 1 and not beds)):
            return "multiple linked audio lanes"
        if any(not group.linked for group in project.av_track_groups):
            return "detached audio"
        if any(t.locked for t in (*project.video_tracks, *project.audio_tracks)) or sequence_of(project).video_track_locked:
            return "locked media"
        points = [v for v in (sequence_of(project).in_point_ms, sequence_of(project).out_point_ms) if v is not None]
        if points and op not in ("ripple", "split") and max(points) > _kept_end(project, command):
            return "playback range moves with the edit"
        state = read_fields(project, "studio_state")
        if state.get("link_imports"):
            return "captions of a download"
        if not (all(hasattr(item, "get") for item in state.get("clip_transitions") or ())
                and all(hasattr(lane, "get") for lane in (state.get("audio_keyframes") or {}).values())):
            return "unreadable transitions or sound curves"
        if op == "ripple":
            if state.get("audio_stem_replacements"):
                return "separated voices"
            if getattr(getattr(page, "timeline", None), "locked_speakers", ()) or any(
                    state.get(k) for k in (DISABLED_KEY, "locked_speakers", "locked_cue_ids",
                                           "intentional_empty_sources", "term_word_overrides")):
                return "protected captions"
        if op in ("ripple", "split"):       # the keys of a grade count from the start of its clip
            edges = [command[key] for key in ("at", "start", "end") if key in command]
            if edges:
                first, last = min(edges), max(edges)
                # Inspect effects only near a cut, without assuming that
                # imported clips are ordered or that they never overlap.
                candidates = project.video_tracks[0].clips
                if op == "split" and _split_hit is not None:
                    lane, at, selected = _split_hit
                    if (lane is project.video_tracks[0] and first == last == at
                            and command.get("id") == "video:" + selected.id):
                        candidates = (selected,)
                for clip in candidates:
                    if clip.timeline_out_ms <= first or clip.timeline_in_ms >= last:
                        continue
                    if ((clip.effects.get("colorGradeV1") or {}).get("keyframes")
                            and any(clip.timeline_in_ms < at < clip.timeline_out_ms for at in edges)):
                        return "colour animation across the cut"
        root = current(project)
        if root is None:
            return "caption ownership"
        if op in _VIDEO_GESTURES:
            return _gesture_reason(project, command)
    return ""


def _kept_end(project, command):
    """Up to where the film certainly still goes once the clips a command names are gone or moved."""
    named = {key.partition(":")[2] for key in (*command.get("ids", ()), command.get("id", ""))}
    root = current(project)
    ends = [clip.timeline_out_ms for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips
            if clip.id not in named and getattr(clip, "linked_video_clip_id", "") not in named]
    return max((*ends, root.tree.max_end_ms if root is not None else 0), default=0)


def supports(project, command, *, page=None):
    return not unsupported_reason(project, command, page=page)


def along(project, command):
    """``(reason, what a cut takes along besides clips and captions)``: the in and out points, markers, chapters and
    sound curves, before and after it, by the rules of the ordinary cut. The writer keeps them as one step with it.

    Any other edit leaves them where they are and only says so of the curves. Transitions: ``with_transitions``."""
    from .audio_keyframes import KEY as CURVES, curves_follow, without
    from .studio_edit_sequence import timeline_duration_ms
    if command["op"] != "ripple":
        with access(project):
            curves = thaw_json(read_fields(project, "studio_state").get(CURVES))
        return "", dict(along=[[["studio_state", CURVES], [curves], [curves]]]) if curves else {}
    from .cut_clock import after_cut, chapters_follow
    start, end = command["start"], command["end"]
    moved = lambda ms: after_cut(ms, [(start, end)])
    with access(project):
        sequence, found = sequence_of(project), []
        def take(group, key, was, now, always=False):
            if always or was != now:
                found.append([[group, key], [was], [now]])
        points = {}
        for key in ("in_point_ms", "out_point_ms"):
            if (value := getattr(sequence, key)) is not None:
                points[key] = moved(value)
                if not 0 <= value <= timeline_duration_ms(project):
                    return "playback range outside the film", None
                take("edit_sequence", key, value, points[key])
        if len(points) == 2 and points["out_point_ms"] <= points["in_point_ms"]:
            return "playback range is cut out", None
        marks = [mark.to_dict() for mark in sequence.markers]
        take("edit_sequence", "markers", marks, [dict(mark, time_ms=moved(mark["time_ms"])) for mark in marks])
        state = read_fields(project, "studio_state")
        held = {key: thaw_json(state[key]) for key in ("chapter_bar", CURVES) if state.get(key)}
        after = SimpleNamespace(studio_state=dict(held))
        chapters_follow(after, moved)
        fixed = command.get("fixed_audio", ())
        curves_follow(after, lambda curve: without(curve, start, end),
                      {track.id for track in project.audio_tracks if track.id not in fixed})
        for key, was in held.items():
            # The writer refuses a cut under curves that nobody speaks for, changed or not.
            take("studio_state", key, was, after.studio_state[key], always=key == CURVES)
        if waiting(project):
            # The captions of an ignored speaker go through this cut when they come back. The writer adds it to
            # the list itself. One that cannot answers "unsupported", and the ordinary cut is made.
            found.append([["studio_state", WAITING], [], []])
    return "", dict(along=found) if found else {}


def with_transitions(project, command, foresee):
    """The command, with the transitions as they are after it. ``foresee(command)`` is what the writer would do.

    A transition names its clips: only the writer knows what a cut one is called afterwards."""
    from .studio_transitions import KEY as TRANSITIONS, reconciled
    with access(project):
        was = thaw_json(read_fields(project, "studio_state").get(TRANSITIONS))
    if not was:
        return command
    told = lambda now: dict(command, along=[*command.get("along", ()), [["studio_state", TRANSITIONS], [was], [now]]])
    plan = foresee(told(was))
    patch, (begin, end) = plan["patch"], plan["suffix"] or (0, 0)
    changed = {}
    for key, _, now in patch["rows"]:
        kind, _, identity = key.partition(":")
        changed.setdefault(kind, {})[identity] = now
    named = {item.get(side + key) for item in was for side in ("left", "right")
             for key in ("_clip_id", "_linked_video_clip_id")} - {None, ""}
    with access(project):
        lineage, _ = _lineage_after(sequence_of(project), ((key, (None, now)) for key, now in changed.get("video", {}).items()))
        def lanes(kind, tracks):
            rows, found = changed.get(kind, {}), []
            for track in tracks:
                clips = [dict(new, linked_video_clip_id=new.get("linked_video_clip_id", ""))
                         for new in rows.values() if new is not None and new["_track"] == track.id]
                for clip in track.clips:
                    own = getattr(clip, "linked_video_clip_id", "") or clip.id
                    if clip.id in rows or not (clip.id in named or own in lineage and not named.isdisjoint(lineage[own])):
                        continue
                    by = begin - end if clip.timeline_in_ms >= end and track.id not in command.get("fixed_audio", ()) else 0
                    clips.append(dict(
                        id=clip.id, asset_id=clip.asset_id, linked_video_clip_id=getattr(clip, "linked_video_clip_id", ""),
                        source_in_ms=clip.source_in_ms, source_out_ms=clip.source_out_ms,
                        timeline_in_ms=clip.timeline_in_ms + by, timeline_out_ms=clip.timeline_out_ms + by))
                found.append(dict(id=track.id, clips=sorted(clips, key=lambda clip: (clip["timeline_in_ms"], clip["id"]))))
            return found
        graph = dict(video_tracks=lanes("video", project.video_tracks), audio_tracks=lanes("audio", project.audio_tracks),
                     media_pool=[dict(asset_id=asset.asset_id, canonical_source=asset.canonical_source,
                                      duration_ms=asset.duration_ms) for asset in project.media_pool],
                     clip_transitions=was)
    return told(reconciled(graph, lineage))


def cut_captions(project, start, end):
    """``(reason, what the command says of the captions this cut goes through)``.

    The writer keeps whole words with the times stored beside the caption: it is only told which
    captions have none (``unmeasured``). Where the words first have to be worked out from the
    recognition evidence, a person rewrote the caption, or captions give way to each other, the
    editor works out those few and the writer checks and commits them with the cut (``settled``).
    So it does for a caption with a movement of its own, whose keys count from its start.
    """
    from ..caption_style.caption_keyframes import moves
    from .managed_handoffs import _NEAR
    from .studio_caption_timeline import _words
    with access(project):
        root = current(project)
        rows = sorted(root.tree.query_range(max(0, start - _NEAR), end + _NEAR), key=lambda r: r.start_ms)
        crossed = [r for r in rows if r.start_ms < end and r.end_ms > start
                   and not (start <= r.start_ms and r.end_ms <= end)]
        gone = [r for r in rows if start <= r.start_ms and r.end_ms <= end]
        if root.translation_record_header() is None and any(root.translation_at(r.id) for r in (*crossed, *gone)):
            return "translations without records", None         # this cut may be what gives them some
        manual = read_value(project, "studio_state", "manual_caption_text", {}) or {}
        ends = accumulate((r.end_ms for r in rows), max)
        overlap = any(end > r.start_ms for end, r in zip(ends, rows[1:]))
        if (overlap or any(r.id in manual or moves(r) for r in crossed) or crossed and KEY not in root.state_keys
                or any((thaw_json(r.transform) or {}).get("display_handoff") for r in rows)):
            return _settled(project, root, start, end)
        unmeasured = {}
        for row in crossed:
            words, reason = _words(project, row)
            receipt = root.row_state(row.id)[0] or {}
            if not words:
                unmeasured[row.id] = reason
            elif (receipt.get("text") != row.text or receipt.get("words") != words
                    or receipt.get("word_alignment", "exact_token_text") != reason):
                return _settled(project, root, start, end)
        return "", dict(unmeasured=unmeasured) if KEY in root.state_keys else {}


def _settled(project, root, start, end):
    """The captions the editor's own cut writes, for the writer to check and commit."""
    from .caption_moves import rewritten
    from .managed_handoffs import after_cut
    from .studio_edit_sequence import source_cue_id_of
    cut = root.cut(start, end, ())
    cut.bind_translations(root)
    after = step = after_cut(project, root, cut, frozenset())
    written = {}
    while step is not root:
        written.update(dict.fromkeys(rewritten(step)))
        step = step.parent
    plans = {}
    for key in written:
        parent = key if root.tree.get_by_id(key) is not None else key.rpartition("-part-")[0]
        old, new = root.tree.get_by_id(parent), after.tree.get_by_id(key)
        if old is None or new is None:
            return "caption beside the cut", None
        if old.start_ms >= end:         # it only moves; the first one of a project also got a note of that
            if (new.end_ms - new.start_ms, new.transform) != (old.end_ms - old.start_ms, old.transform):
                return "caption beside the cut", None
            continue
        piece = dict(text=new.text, start_ms=new.start_ms, end_ms=new.end_ms, receipt=after.row_state(key)[0],
                     review=cut.statuses.get(source_cue_id_of(parent)) == "issue")
        if new.transform != old.transform:
            piece["transform"] = thaw_json(new.transform)
        plan = plans.setdefault(parent, dict(was=[old.start_ms, old.end_ms, old.text], pieces=[]))
        if key == parent:
            plan["pieces"].insert(0, piece)
        else:
            plan["pieces"].append(dict(piece, id=key))
    return "", dict(settled=plans) if plans else {}


def _stored(tree, order):
    """``tree`` in the order the writer stores it, where that is not simply by time."""
    if order is None:
        return tree
    ranks = {key: rank for rank, key in enumerate(order)}
    if len(ranks) != len(order) or len(order) != len(tree) or any(tree.get_by_id(key) is None for key in order):
        raise ValueError("invalid caption order")
    return replace(tree, original_order=tuple(order), original_ranks=MappingProxyType(ranks))


def _linked_epochs(facts, changes):
    """Splice a few translation clocks into the already sorted immutable map.

    Freezing all 100,000 records again also allocated one new tuple per
    caption in the middle of the key event. Keep unchanged pairs by identity.
    """
    from ..projects.studio_revisions import FrozenMap, freeze_json
    values, frozen = facts.epochs
    if (len(values) < 1024 or len(changes) > 128 or not isinstance(frozen, FrozenMap)
            or len(frozen.items) != len(values)):
        return epochs_after(facts, changes)
    updates = {key: record.get('manual_punctuation_epoch', 0) for key, (_, record) in changes.items()
               if record and record.get('origin') == 'manual'}
    if not updates and changes.keys().isdisjoint(values):
        return facts.epochs
    copied = dict(values)
    start, result = 0, []
    for key in sorted(changes):
        end = bisect_left(frozen.items, (key,), start)
        result.extend(frozen.items[start:end])
        start = end + int(end < len(frozen.items) and frozen.items[end][0] == key)
        if key in updates:
            copied[key] = updates[key]
            result.append((key, freeze_json(updates[key])))
        else:
            copied.pop(key, None)
    result.extend(frozen.items[start:])
    return copied, FrozenMap(tuple(result))


def _caption_view(root, rows, translation, patch=MappingProxyType({}), *, linked_primary=False):
    before = root.tree
    if not rows and not translation:
        return root, 0
    opening, bands, entries, facts = flatten(root)
    if "timeline" in patch:             # the first cut of a project brings the word clocks, and undo takes them away
        header = {"version": 1, **marshal.loads(facts.timeline_header)}
        facts = replace(facts, timeline_header=marshal.dumps(header, 2) if patch["timeline"] else facts.timeline_header,
                        state_keys=facts.state_keys | {KEY} if patch["timeline"] else facts.state_keys - {KEY})
    tree = before.with_visible_rows(rows, ()) if rows else before
    count = 0
    if translation:
        pivot, by = translation
        count = len(tree) - tree.starts_before(pivot)
        if count:
            tree = tree.open_gap(pivot, by, ())
            bands = bands_after(bands, pivot, by)
    if not rows and not count:
        return root, 0
    added, removed, changed = set(), set(), set()
    replacements = []
    for key, (old, new) in rows.items():
        live = before.get_by_id(key)
        if (live is None) != (old is None) or live is not None and (
                live.start_ms, live.end_ms, live.text, live.speaker_id) != (
                old["start_ms"], old["end_ms"], old["text"], old["_track"]):
            raise ValueError(f"stale subtitle projection: {key}")
        if new is None:
            removed.add(key)
            entries[key] = entry(None, None)
            continue
        (added if old is None else changed).add(key)
        data = {k: v for k, v in new.items() if not k.startswith("_")}
        cue = StudioCue(**data)
        if cue.speaker_id != new["_track"] or not 0 <= cue.start_ms < cue.end_ms:
            raise ValueError(f"invalid subtitle projection: {key}")
        replacements.append(RenderCueDTO.capture(cue))
        if KEY in facts.state_keys and "_receipt" not in new:
            raise ValueError("missing subtitle timing receipt")
        override = root.row_state(key)[1] if TERMS in root.state_keys else None
        entries[key] = entry(cue.start_ms, new.get("_receipt"), override, cut=bool(new.get("_cut")))
    if replacements:
        tree = tree.with_visible_rows((), replacements)
    if held := {key: tuple(pair) for key, pair in (patch.get("translations") or {}).items()}:
        facts = replace(facts, translations=MappingProxyType({**facts.translations, **held}),
                        epochs=(_linked_epochs if linked_primary else epochs_after)(facts, held))
    facts = with_statuses(opening, facts, patch.get("statuses") or {},
                          only_from_cuts=patch.get("statuses_only_from_cuts", False))
    if 'order_from' in patch:
        pin = patch.get('_accepted_order')
        if pin is None or pin.parent != patch['order_from']:
            raise ValueError('Missing parent caption order')
        view = CaptionView(opening, pin.restore(tree, rows), bands, entries, facts)
        if pin.identities is not None:
            # The parent is an exact immutable history node. Keep its known
            # (ID, speaker) list as well so the next click need not rebuild it.
            vars(view)['_identities'] = pin.identities
        if pin.finish_preset is not None:
            # The empty string is a valid answer. No palette, style object
            # or mutable project state is borrowed across the transaction.
            vars(view)['_finish_preset'] = pin.finish_preset
    else:
        view = CaptionView(opening, _stored(tree, patch.get("order")), bands, entries, facts)
    return published(root, view, shift=tuple(translation) if translation else None,
                     removed=removed, inserted=added, modified=changed), count


_start = attrgetter("timeline_in_ms")


def _media_rows(track, changes, cls):
    """Read only boundary records. Untouched rows keep their identity."""
    remaining = set()
    replacements = []
    for key, (old, new) in changes.items():
        if new is not None:
            if new["_track"] != track.id:
                raise ValueError("unsupported track change")
            row = cls(**{k: v for k, v in new.items() if not k.startswith("_")})
            row.validate()
            if (not 0 <= row.timeline_in_ms < row.timeline_out_ms or
                    row.timeline_out_ms != new["timeline_out_ms"] or row.source_out_ms <= row.source_in_ms):
                raise ValueError(f"invalid clip geometry: {key}")
            replacements.append(row)
        if old is not None:
            remaining.add(key)
    if not changes:
        return track.clips.copy(), replacements
    result = []
    # Copy untouched runs together. Still visit every ID, including any
    # unexpected collision with an insertion or duplicate of a removed row.
    start = 0
    for i, clip in enumerate(track.clips):
        if clip.id not in changes:
            continue
        result.extend(track.clips[start:i])
        start = i + 1
        old = changes[clip.id][0]
        if clip.id not in remaining or old["_track"] != track.id or (
                clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, clip.asset_id
        ) != (old["timeline_in_ms"], old["timeline_out_ms"], old["source_in_ms"], old["source_out_ms"], old["asset_id"]):
            raise ValueError(f"stale clip projection: {clip.id}")
        remaining.remove(clip.id)
    if remaining:
        raise ValueError("missing clip in native projection")
    result.extend(track.clips[start:])
    return result, replacements


def _follow(project, patch):
    """``(fields of the sequence, settings)`` that moved with a cut; both versions must be known here."""
    found = {"edit_sequence": {}, "studio_state": {}}
    if not (records := patch.get("along")):
        return found.values()
    sequence, state = sequence_of(project), read_fields(project, "studio_state")
    for (group, key), *sides in records:
        if (group, key) not in _ALONG:
            raise ValueError(f"unknown field in a cut: {key}")
        was, now = (side[0] if side else None for side in sides)
        if group == "studio_state":
            held = thaw_json(state.get(key))
        else:
            held = getattr(sequence, key)
            if key == "markers":
                held, now = [mark.to_dict() for mark in held], [TimelineMarker.from_dict(mark) for mark in now]
        if held != was:
            raise ValueError(f"stale {key} in a cut")
        found[group][key] = now
    return found.values()


def _lineage_after(sequence, rows):
    """Who descends from whom after these changes of clips, and the clips that are gone."""
    lineage, gone = dict(sequence.segment_lineage), set()
    for key, (old, new) in rows:
        if new is None:
            gone.add(key)
            if old is None or old.get("_lineage"):
                lineage.pop(key, None)
        elif new.get("_lineage"):
            path = new["_lineage"]
            lineage[key] = list(path) if isinstance(path, list) else [path, *lineage.get(path, ())]
    return lineage, gone


def _project_media(project, video, audio, translation, fixed_audio=(), follow=(), *, linked_primary=False):
    """Stage new containers before moving any clocks in the live Qt model."""
    videos, audios = project.video_tracks, project.audio_tracks
    if not videos or (len(videos) != 1 and not linked_primary) or (audio and not audios):
        raise ValueError("unsupported native lane configuration")
    if linked_primary:
        # Only V1 can have changed boundary rows. All other aligned lanes
        # participate in the receipt's single reversible suffix, if any.
        primary_sounds = {t.id for t in audios if t.linked_video_track_id == videos[0].id}
        if (fixed_audio or len(primary_sounds)!=1
                or any(row['_track'] not in primary_sounds
                       for pair in audio.values() for row in pair if row is not None)):
            raise ValueError("unexpected secondary sound boundary")
    kept, added = _media_rows(videos[0], video, VideoClip)
    by_track = {t.id:{} for t in audios}
    if len(by_track) != len(audios):
        raise ValueError("duplicate sound track")
    if fixed_audio and list(fixed_audio) != [t.id for t in audios if not t.linked_video_track_id]:
        raise ValueError("stationary audio mismatch")
    for key, pair in audio.items():
        lane = (pair[0] or pair[1])['_track']
        if lane not in by_track or lane in fixed_audio:
            raise ValueError("unexpected sound edit")
        by_track[lane][key] = pair
    audio_lanes = []
    published = []
    for track in audios:
        # A suffix shift can change a lane even without boundary records.
        if track.id in fixed_audio or (not translation and not by_track[track.id]
                                      and not track.linked_video_track_id):
            published.append(track)
            continue
        sound, inserted = _media_rows(track, by_track[track.id], AudioClip)
        audio_lanes.append((sound, inserted))
        published.append(replace(track, clips=sound))
    seq = sequence_of(project)
    if len(seq.segments) != len(videos[0].clips):
        raise ValueError("stale V1 sequence")
    segments = [s for s in seq.segments if s.id not in video]
    if len(segments) != len(kept):
        raise ValueError("missing V1 segment")
    sources = {m.asset_id: m.canonical_source for m in project.media_pool}
    lineage, gone = _lineage_after(seq, video.items())
    selected = "" if seq.selected_segment_id in gone else seq.selected_segment_id
    additions = []
    index = runtime_of(project).segment_by_id
    for clip in added:
        prior = index.get(clip.id)
        source = prior.source_path if prior else sources.get(clip.asset_id, project.media.path)
        additions.append(VideoSegment(clip.id, source, clip.source_in_ms, clip.source_out_ms,
                                      clip.timeline_in_ms, clip.timeline_out_ms))
    updated = replace(seq, segments=segments, selected_segment_id=selected, segment_lineage=lineage,
                      empty_timeline=not (kept or added), **dict(follow))
    tails = [(track.clips.copy(), []) for track in videos[1:]]
    lanes = ((kept, added), *tails, *audio_lanes, (segments, additions))
    pivot, by = translation or (0, 0)
    shifted = [items[bisect_left(items, pivot, key=_start):] if by else [] for items, _ in lanes]
    if len(shifted[0]) != len(shifted[-1]) or any(rows and rows[0].timeline_in_ms + by < 0 for rows in shifted):
        raise ValueError("invalid media suffix")
    pictures = [replace(videos[0], clips=kept)]
    pictures.extend(replace(track, clips=items) for track, (items, _) in zip(videos[1:], tails))
    return (pictures, published, updated, lanes, shifted)


def _shift_media(shifted, by):
    # The Qt read model owns these scalars. Render/save revisions contain
    # frozen records. Never allocate a new dataclass for a rigid displacement.
    for suffix in shifted:
        for row in suffix:
            row.timeline_in_ms += by
            row.timeline_out_ms += by


def _write_wording(project, patch):
    """A person's wording goes with its caption, and undo brings both back."""
    held = {**(read_value(project, "studio_state", "manual_caption_text") or {}), **patch["wording"]}
    held = {key: text for key, text in held.items() if text is not None}
    if held or patch["wording_container"]:
        project.studio_state["manual_caption_text"] = held
    else:
        project.studio_state.pop("manual_caption_text", None)


def _write_settings(project, settings):
    for key, value in settings.items():
        if value is None:
            project.studio_state.pop(key, None)
        else:
            project.studio_state[key] = value


def _install(project, root, view, media, by, state, patch, settings):
    videos, audios, sequence, lanes, shifted = media
    old_video, old_audio = project.video_tracks, project.audio_tracks
    runtime = runtime_of(project)
    previous = runtime.sequence
    owner = vars(project).get("_formal_owner")
    held = {key: read_value(project, "studio_state", key) for key in settings}
    _shift_media(shifted, by)
    try:
        for items, additions in lanes:
            if additions:
                items.extend(additions)
                items.sort(key=_start)
        runtime.replace_native(sequence)
        project.video_tracks, project.audio_tracks = videos, audios
        if root is not view:
            view.install(project)
            state.adopt_caption_root(project, view)
            if "wording" in patch:
                _write_wording(project, patch)
        _write_settings(project, settings)
        if owner is not None and owner.snapshot is not None:
            owner.exposed.update(("video_tracks", "audio_tracks", "edit_sequence"))
            words = {} if "translations" not in patch else dict(
                generation_metadata=CaptionField(view, "generation_metadata"))
            owner.publish(replace(owner.snapshot, generation=state.revision + 1,
                                  cues=view.tree, studio_state=view.render_state(), **words))
    except Exception:
        _shift_media(shifted, -by)
        runtime.replace(previous, validate=False)
        project.video_tracks, project.audio_tracks = old_video, old_audio
        if root is not view:
            root.install(project)
            state.adopt_caption_root(project, root)
        _write_settings(project, {key: thaw_json(value) for key, value in held.items()})
        raise


def _publish(state, patch, root, view, rows, ranges, page, project):
    if patch["op"] in ("split", "delete"):
        # Undo supplies the same boundary records in the opposite direction.
        ranges = tuple((row["timeline_in_ms"], row["timeline_out_ms"])
                       for pair in rows["video"].values() for row in pair if row is not None)
    dirty = (D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_TIMING | D.VIDEO_COMPOSITION |
             D.SEQUENCE_STRUCTURE | D.TIMELINE_INDEX | D.TIMELINE_PIXELS | D.QC | D.AUTOSAVE)
    if any(key == "audio_keyframes" for (_, key), _, _ in patch.get("along", ())):
        dirty |= D.AUDIO_GAIN
    ids = frozenset(rows["cue"])
    if view is not root:
        dirty |= D.CUE_TIMING | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW
        if ids:
            dirty |= D.CUE_MODEL | D.CUE_CONTENT
            state.presentation_revision += 1
            state._pending_content_roots.append((tuple(ids), state.revision + 1))
        if patch.get("translate"):
            ids = ChangedIds(root.tree, view.tree)
    state.revision += 1
    state.commit_count += 1
    state.playback_revision += 1
    state.language_source_revision += 1
    state.qc_revision += 1
    from ..playback.native_playback import native_playback_plan
    # The project has already committed. An unusable derived preview must
    # never turn success into a failed history operation after installation.
    try:
        with access(project):
            state._playback_plan = native_playback_plan(project, state, rows, patch.get("translate"), view.tree.max_end_ms)
    except (AttributeError, LookupError, TypeError, ValueError):
        state._playback_plan = None
    state.playback_invalidation = "native_" + patch["op"]
    delta = StateDelta(state.playback_invalidation, dirty, ids, frozenset(rows["video"]), ranges,
                       state.selected_cue_id, state.selected_cue_id, state.revision,
                       previous_tree_id=id(root.tree), caption_revision=view, cue_replacement_complete=True)
    state.last_delta = delta
    state.delta_history.append(delta)
    del state.delta_history[:-128]
    if page is not None:
        prior = getattr(page, "_defer_clip_edit_seek", False)
        page._defer_clip_edit_seek = True
    try:
        state._emit(delta)
    finally:
        if page is not None:
            page._defer_clip_edit_seek = prior
    return delta


def _verify_gesture_rows(project, rows):
    """Never publish half of a linked move, including during history traversal."""
    video, audio = rows["video"], rows["audio"]
    if not video or (len(video) if project.audio_tracks else 0) != len(audio):
        raise ValueError("incomplete native clip gesture")
    seen = set()
    for pair in audio.values():
        key = pair[0]["linked_video_clip_id"]
        if key in seen or key not in video or pair[1]["linked_video_clip_id"] != key:
            raise ValueError("invalid native audio link")
        seen.add(key)
        for sound, picture in zip(pair, video[key]):
            if any(sound[k] != picture[k] for k in ("timeline_in_ms", "timeline_out_ms", "source_in_ms",
                                                     "source_out_ms", "asset_id", "playback_rate")):
                raise ValueError("unaligned native clip gesture")


def apply_patch(project, patch, *, page=None, _linked_primary=False):
    """Apply a single directional receipt. Reject an incompatible patch before publication."""
    if patch.get("op") not in _MEDIA_OPS or patch.get("tracks"):
        raise ValueError("unsupported native patch")
    rows = {"video": {}, "audio": {}, "cue": {}}
    ranges = []
    translation = patch.get("translate")
    if translation:
        pivot, by = translation
        if not isinstance(pivot, int) or not isinstance(by, int) or not by or min(pivot, pivot + by) < 0:
            raise ValueError("invalid native range shift")
        ranges.append((min(pivot, pivot + by), max(pivot, pivot + by)))
    for key, old, new in patch["rows"]:
        kind, _, identity = key.partition(":")
        if (kind not in rows or not identity or identity in rows[kind] or not (old or new)
                or any(v["id"] != identity for v in (old, new) if v is not None)):
            raise ValueError(f"invalid native row: {key}")
        rows[kind][identity] = old, new
        if kind == "cue":
            ranges.extend((v["start_ms"], v["end_ms"]) for v in (old, new) if v is not None)
        if patch["op"] in _VIDEO_GESTURES:
            if kind == "cue" or old is None or new is None or translation or old["_track"] != new["_track"]:
                raise ValueError("invalid native clip gesture")
            if kind == "video":
                ranges.extend((v["timeline_in_ms"], v["timeline_out_ms"]) for v in (old, new))
    with access(project):
        root = current(project)
        state = state_for(project)
        if root is None or state._active is not None:
            raise ValueError("native projection requires an idle, published caption root")
        if patch["op"] in _VIDEO_GESTURES:
            _verify_gesture_rows(project, rows)
        view, count = _caption_view(root, rows["cue"], translation, patch, linked_primary=_linked_primary)
        follow, settings = _follow(project, patch)
        media = _project_media(project, rows["video"], rows["audio"], translation, patch.get('fixed_audio', ()), follow,
                               linked_primary=_linked_primary)
        if translation and count + sum(map(len, media[-1][:-1])) != patch["shifted"]:
            raise ValueError("native range count does not match Studio")
        _install(project, root, view, media, translation[1] if translation else 0, state, patch, settings)
    return _publish(state, patch, root, view, rows, tuple(ranges), page, project)
