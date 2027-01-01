"""Story Cut Plan v1. Solve against local evidence, never against model-supplied paths.

Everything is integer milliseconds. Input cuts use the *current program* clock.
The output keeps that clock, the media clock and the proposed program clock separate.
No decoder, model, network, disk, Qt or project write on the solving path.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from math import gcd
from os.path import normcase, normpath
import unicodedata


def _object(properties, *required):
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(required)}


def _text(length=400):
    return {"type": "string", "minLength": 1, "maxLength": length, "pattern": r"\S"}


def _ids():
    return {"type": "array", "maxItems": 250, "items": _text(128), "uniqueItems": True}


_TIME = {"type": "integer", "minimum": 0, "maximum": 2**53 - 1}
_BEAT = _object({
    "event_id": _text(128), "role": _text(64), "why": _text(), "cause": _text(),
    "consequence": _text(), "requires": _ids(), "theme": _text(100), "scare": _text(100),
    "priority": {"type": "integer", "minimum": 0, "maximum": 100},
    "start_ms": _TIME, "end_ms": _TIME, "camera": _text(160), "bgm": _text(160),
    "transition": {"enum": ["cut", "J", "L"]},
}, "event_id", "role", "why", "cause", "consequence")
_BEAT["dependentRequired"] = {"start_ms": ["end_ms"], "end_ms": ["start_ms"]}
STORY_PLAN_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:2byteasr:story-cut-plan:1", "title": "Story Cut Plan v1",
    **_object({
        "version": {"type": "integer", "const": 1}, "dossier_revision": _text(128),
        "title": _text(100), "target_ms": {"type": "integer", "minimum": 40, "maximum": 86_400_000},
        "hook": _text(128), "must_keep": _ids(), "unique_themes": _ids(),
        "locked_event_ids": _ids(),
        "redraft": _object({"draft_id": _text(128), "revision": _text(128)}, "draft_id", "revision"),
        "beats": {"type": "array", "minItems": 1, "maxItems": 250, "items": _BEAT},
    }, "version", "dossier_revision", "title", "target_ms", "hook", "must_keep", "beats"),
}


@lru_cache(maxsize=1)
def _validator():
    from jsonschema import Draft202012Validator, validators
    # The wire format has integer milliseconds. No bools, numeric strings or 1.0.
    types = Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda _, v: type(v) is int)
    return validators.extend(Draft202012Validator, type_checker=types)(STORY_PLAN_SCHEMA)


def plan_errors(plan):
    """JSON pointers and stable codes, also used by CLI and MCP."""
    errors = []
    for error in _validator().iter_errors(plan):
        path = "/" + "/".join(map(str, error.absolute_path))
        errors.append({"code": "schema", "path": path, "hint": error.message[:320]})
        if len(errors) == 12:
            break
    return errors


class StoryRefusal(ValueError):
    def __init__(self, code, path, hint, **details):
        super().__init__(hint)
        self.issue = dict(code=code, path=path, hint=hint, **details)


def _key(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


@dataclass(frozen=True)
class _Range:
    start: int
    end: int

    @property
    def length(self):
        return self.end - self.start


@dataclass
class _Beat:
    index: int
    spec: dict
    event: dict
    span: dict
    ranges: list[_Range]
    groups: set[str]
    frozen: dict | None = None

    @property
    def id(self):
        return self.spec["event_id"]

    @property
    def rank(self):
        return self.spec.get("priority", 50), -self.index

    def source(self, point):
        return self.span["source_in_ms"] + point - self.span["start_ms"]


class _Edges:
    """Legal points have evidence and do not bisect even an overlapping sentence."""
    def __init__(self, dossier):
        self.points = set(dossier.cut_points)
        self.scenes = set(dossier.scene_cuts)
        self.valleys = set(dossier.valleys)
        self.starts = []
        self.ends = []
        for start, end in sorted(dossier.sentences):
            if self.ends and start < self.ends[-1]:
                self.ends[-1] = max(end, self.ends[-1])
            else:
                self.starts.append(start)
                self.ends.append(end)
        self.legal = sorted(p for p in self.points if self.safe(p))
        # Context handles must not smuggle a different event (even an omitted
        # one) past causal, required or repeat constraints.
        self.limits = {}
        ordered = sorted(dossier.by_id.values(), key=lambda e: e["start_ms"])
        for i, event in enumerate(ordered):
            self.limits[event["event_id"]] = (
                ordered[i - 1]["end_ms"] if i else 0,
                ordered[i + 1]["start_ms"] if i + 1 < len(ordered) else 2**53)

    def bounded_span(self, event, span):
        lo, hi = self.limits[event["event_id"]]
        start = max(lo, span["start_ms"])
        end = min(hi, span["end_ms"])
        return dict(span, start_ms=start, end_ms=end,
                    source_in_ms=span["source_in_ms"] + start - span["start_ms"],
                    source_out_ms=span["source_out_ms"] + end - span["end_ms"])

    def safe(self, point):
        before = bisect_left(self.starts, point)
        return not before or self.ends[before - 1] <= point

    def margin(self, point, direction):
        """Room without speech immediately before/after a legal cut."""
        if not self.safe(point):
            return 0
        if direction < 0:
            i = bisect_right(self.ends, point)
            return point - self.ends[i - 1] if i else point
        i = bisect_left(self.starts, point)
        return self.starts[i] - point if i < len(self.starts) else 2**53

    def around(self, point, edge, direction):
        limit = point + direction * min(5000, abs(edge - point))
        a, b = sorted((point, limit))
        points = self.legal[bisect_left(self.legal, a):bisect_right(self.legal, b)]
        def rank(p):
            return (0 if p in self.valleys else 1 if p in self.scenes else 2, abs(p - point))
        best = min((p for p in points if abs(p - point) <= 450), key=rank, default=point)
        # At most one longer contextual handle per edge. Never invent a trim to fill the target.
        extra = min((p for p in points if abs(p - point) > 450), key=lambda p: abs(p - point), default=point)
        return list(dict.fromkeys([best, point, extra]))

    def ranges(self, event, span, spec, path, fixed, frozen):
        a, b = event["start_ms"], event["end_ms"]
        start, end = spec.get("start_ms", a), spec.get("end_ms", b)
        if frozen:
            if "start_ms" in spec and (start, end) != (frozen["start_ms"], frozen["end_ms"]):
                raise StoryRefusal("locked_change", path, "明确指定的剪口与本地锁定范围不同。", event_id=spec["event_id"])
            start, end = frozen["start_ms"], frozen["end_ms"]
        if not (span["start_ms"] <= start <= a < b <= end <= span["end_ms"] and end - start >= 40):
            raise StoryRefusal("invalid_range", path, "选区须覆盖整件事，且在同一原片段内，至少 40 毫秒。",
                               event_id=spec["event_id"], core_ms=[a, b],
                               allowed_ms=[span["start_ms"], span["end_ms"]])
        for point in (start, end):
            if point not in self.points or not self.safe(point):
                i = bisect_left(self.legal, point)
                nearby = [p for p in self.legal[max(0, i - 2):i + 2]
                          if span["start_ms"] <= p <= span["end_ms"]]
                raise StoryRefusal("illegal_edge", path, "请改用 L2 的句界、静音谷或切镜点，不能截断台词。",
                                   point_ms=point, nearby_ms=nearby)
        if fixed or frozen or "start_ms" in spec:
            return [_Range(start, end)]
        left = self.around(a, span["start_ms"], -1)
        right = self.around(b, span["end_ms"], 1)
        return list(dict.fromkeys([_Range(left[0], right[0]), _Range(a, b)]
                                  + [_Range(x, b) for x in left] + [_Range(a, y) for y in right]))


def _groups(event, spec, unique):
    themes = {_key(s) for s in (event.get("topic"), spec.get("theme"), *event.get("tags", ())) if s}
    groups = {"theme:" + s for s in themes & unique}
    if spec.get("scare"):
        groups.add("scare:" + _key(spec["scare"]))
    for tag in event.get("tags", ()):
        if _key(tag).startswith(("scare:", "惊吓:", "驚嚇:")):
            groups.add("scare:" + _key(tag).split(":", 1)[1])
        if _key(tag) in {"scare", "scream", "惊吓", "驚嚇", "jumpscare"} and event.get("topic"):
            groups.add("scare:" + _key(event["topic"]))
    return groups


def _read_beats(project, dossier, plan, edges, locked):
    spans = {s["clip_id"]: s for s in dossier.spans}
    from .studio_media_pool import primary_video_track_id
    assets = {a.asset_id: a for a in project.media_pool}
    by_source = defaultdict(set)
    for asset in assets.values():
        by_source[normcase(normpath(asset.canonical_source))].add(asset.asset_id)
    primary = primary_video_track_id(project)
    clips = {c.id: c for track in project.video_tracks if track.id == primary for c in track.clips}
    frozen = {c["event_id"]: c for c in locked}
    fixed = set(plan.get("locked_event_ids", ())) | frozen.keys()
    required = set(plan["must_keep"]) | fixed | {plan["hook"]}
    unique = {_key(s) for s in plan.get("unique_themes", ())}
    beats, warnings = {}, []
    for i, spec in enumerate(plan["beats"]):
        path = f"/beats/{i}"
        key = spec["event_id"]
        event = dossier.by_id.get(key)
        if event is None:
            raise StoryRefusal("unknown_event", path + "/event_id", "从当前 L1 选择事件。", event_id=key)
        span = spans.get(event["clip_id"])
        asset = assets.get(event["asset_id"])
        clip = clips.get(event["clip_id"])
        if (not span or not asset or not clip or clip.asset_id != asset.asset_id
                or span["asset_id"] != asset.asset_id or not asset.canonical_source
                or not 0 <= span["source_in_ms"] < span["source_out_ms"] <= asset.duration_ms
                or (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms)
                != (span["source_in_ms"], span["source_out_ms"], span["start_ms"], span["end_ms"])):
            raise StoryRefusal("invalid_source", path, "请核对媒体池、原片时长及片段归属，重新读取场记。", event_id=key)
        if len(by_source[normcase(normpath(asset.canonical_source))]) != 1:
            raise StoryRefusal("ambiguous_source", path, "多个素材共用路径，无法唯一匹配来源。", event_id=key)
        if (not clip.enabled or clip.playback_rate != 1 or clip.effects.get("speed_curve")
                or clip.effects.get("variable_speed")
                or span["source_out_ms"] - span["source_in_ms"] != span["end_ms"] - span["start_ms"]):
            raise StoryRefusal("unsupported_clip", path, "v1 仅剪启用的原速片段，请换用同一来源的原速事件。", event_id=key)
        span = edges.bounded_span(event, span)
        ranges = edges.ranges(event, span, spec, path, key in fixed, frozen.get(key))
        beat = _Beat(i, spec, event, span, ranges, _groups(event, spec, unique), frozen.get(key))
        if (beat.source(event["start_ms"]), beat.source(event["end_ms"])) != (
                event["source_in_ms"], event["source_out_ms"]):
            raise StoryRefusal("source_mismatch", path, "素材与工程时间映射不一致，请重新读取。", event_id=key)
        if key in beats:
            if beats[key].spec != spec:
                raise StoryRefusal("ambiguous_duplicate", path, "同一事件只能有一种剪法，请合并两处声明。", event_id=key)
            warnings.append({"code": "duplicate_event", "event_id": key, "path": path})
        else:
            beats[key] = beat
    missing = sorted(required - beats.keys())
    if missing:
        raise StoryRefusal("missing_required", "/beats", "请为开场、必留和锁定事件各提供一刀。", event_ids=missing)
    if next(iter(beats)) != plan["hook"]:
        raise StoryRefusal("hook_order", "/hook", "请把开场事件置于 beats 第一项。")
    if [b.id for b in beats.values() if b.frozen] != list(frozen):
        raise StoryRefusal("lock_order", "/beats", "锁定片段顺序不可变，请只调整空槽。")
    for beat in beats.values():
        for parent in beat.spec.get("requires", ()):
            if parent not in beats or beats[parent].index >= beat.index:
                raise StoryRefusal("causal_order", f"/beats/{beat.index}/requires",
                                   "前因必须在本刀之前出现，不能自指或循环。", event_id=parent)
    return beats, required, warnings


def _duration_rows(groups, floor, target, ceiling):
    """Multiple-choice subset sum. One bit per reachable duration; trace in short blocks.

    The highest priority group is traced first. This is a lexicographic preference
    after distance to target, not a greedy fill that can strand mandatory events.
    """
    if ceiling < 0 or floor > ceiling:
        return None
    step = 0
    for _, options in groups:
        for _, span in options:
            step = gcd(step, span.length)
    step = step or 1
    maxima = [max(s.length for _, s in opts) for _, opts in groups]
    total = sum(maxima)
    # For a near-complete recording the amount left out is much smaller
    # than the amount retained. Solve the exact complement with identical ties.
    reverse = total - floor < ceiling
    if reverse:
        floor, target, ceiling = total - ceiling, total - target, total - floor
    cap = min(ceiling, total) // step
    low = max(0, (floor + step - 1) // step)
    if low > cap:
        return None
    mask = (1 << (cap + 1)) - 1

    weights = []
    for (optional, choices), maximum in zip(groups, maxima):
        rows = [(b, s, (maximum - s.length if reverse else s.length) // step) for b, s in choices]
        if optional:
            rows.append((None, None, maximum // step if reverse else 0))
        weights.append([row for row in rows if row[2] <= cap])

    def add(bits, group):
        result = 0
        for length in {w for _, _, w in group}:
            result |= bits << length
        return result & mask

    checkpoints = []
    bits = 1
    for i, group in enumerate(weights):
        if i % 16 == 0:
            checkpoints.append(bits)
        bits = add(bits, group)
        if not bits:
            return None
    bits &= -(1 << low)
    if not bits:
        return None
    split = max(low, min(cap + 1, target // step + 1))
    before, after = bits & ((1 << split) - 1), bits >> split
    possible = []
    if before:
        possible.append(before.bit_length() - 1)
    if after:
        possible.append(split + (after & -after).bit_length() - 1)
    wanted = min(possible, key=lambda t: (abs(t * step - target), -t if reverse else t))
    chosen = {}
    for block in reversed(range(len(checkpoints))):
        rows = weights[block * 16:(block + 1) * 16]
        reachable = [checkpoints[block]]
        for group in rows[:-1]:
            reachable.append(add(reachable[-1], group))
        for options, previous in reversed(list(zip(rows, reachable))):
            for beat, span, weight in options:
                remaining = wanted - weight
                if remaining >= 0 and previous >> remaining & 1:
                    if beat is not None:
                        chosen[beat.id] = span
                    wanted = remaining
                    break
    return chosen


def _choose_slot(pool, mandatory, excluded, floor, target, ceiling):
    # A repeated scare or explicitly unique theme is one choice, even when its
    # alternatives are far apart in narrative order.
    merged = defaultdict(list)
    for beat in pool:
        key = min(beat.groups, default="id:" + beat.id)
        merged[key].append(beat)
    groups = []
    for alternatives in merged.values():
        fixed = [b for b in alternatives if b.id in mandatory]
        if len(fixed) > 1:
            return None
        options = [(b, r) for b in sorted(fixed or alternatives, key=lambda b: b.rank, reverse=True)
                   for r in b.ranges if (b.id, r) not in excluded]
        if options:
            groups.append((not fixed, options))
        elif fixed:
            return None
    # A lower-ranked alternative cannot inherit the priority of a shot that
    # could not fit. Re-rank only those groups whose fallback was selected.
    while True:
        groups.sort(key=lambda row: row[1][0][0].rank)
        selected = _duration_rows(groups, floor, target, ceiling)
        if not selected:
            return selected
        for i in reversed(range(len(groups))):
            optional, options = groups[i]
            first = options[0][0].id
            if first not in selected and any(b.id in selected for b, _ in options):
                groups[i] = (optional, [(b, r) for b, r in options if b.id != first])
                break
        else:
            return selected


def _attempt(beats, mandatory, banned, excluded, floor, target, ceiling):
    occupied = {}
    for beat in reversed(list(beats.values())):
        if beat.id in mandatory:
            mandatory.update(beat.spec.get("requires", ()))
            for group in sorted(beat.groups):
                if group in occupied:
                    raise StoryRefusal("required_repeat", "/must_keep", "必留项属于同一禁重主题或惊吓类，请调整条件。",
                                       group=group, event_ids=[beat.id, occupied[group]])
                occupied[group] = beat.id
    if mandatory & banned:
        return None
    pool, chosen, cursor = [], {}, 0
    for beat in beats.values():
        if beat.id in banned or (beat.id not in mandatory and beat.groups & occupied.keys()):
            continue
        if not beat.frozen:
            pool.append(beat)
            continue
        # Locks divide the film into holes. No shifting a locked shot to make
        # an approximate solution fit, even by a single millisecond.
        slot = beat.frozen["timeline_in_ms"] - cursor
        part = _choose_slot(pool, mandatory, excluded, slot, slot, slot)
        if part is None or (beat.id, beat.ranges[0]) in excluded:
            return None
        chosen.update(part)
        chosen[beat.id] = beat.ranges[0]
        cursor += slot + beat.ranges[0].length
        pool.clear()
    tail = _choose_slot(pool, mandatory, excluded, floor - cursor, target - cursor, ceiling - cursor)
    if tail is None:
        return None
    chosen.update(tail)
    return {key: chosen[key] for key in beats if key in chosen}


def _conflict(beats, chosen):
    themes = {}
    media = defaultdict(list)
    for key, span in chosen.items():
        beat = beats[key]
        for parent in beat.spec.get("requires", ()):
            if parent not in chosen:
                return "dependency", key, parent
        for group in sorted(beat.groups):
            if group in themes:
                return "repeat", key, themes[group]
            themes[group] = key
        media[beat.event["asset_id"]].append((beat.source(span.start), beat.source(span.end), key))
    for spans in media.values():
        spans.sort()
        for left, right in zip(spans, spans[1:]):
            if left[1] > right[0]:
                return "overlap", left[2], right[2]
    return None


def _pin_conflict(beats, chosen, edges):
    # A hole may have two equally long legal fills but only one leaves the
    # exact unspoken handle needed by its locked neighbour.
    for left, right in zip(chosen, list(chosen)[1:]):
        a, b = beats[left], beats[right]
        if not (a.frozen or b.frozen):
            continue
        offset = (a.frozen["audio_timeline_out_ms"] - a.frozen["timeline_out_ms"] if a.frozen
                  else b.frozen["audio_timeline_in_ms"] - b.frozen["timeline_in_ms"])
        if not offset:
            continue
        direction = 1 if offset > 0 else -1
        for beat, point in ((a, chosen[left].end), (b, chosen[right].start)):
            if not beat.frozen and (edges.margin(point, direction) < abs(offset)
                                    or not beat.span["start_ms"] <= point + offset <= beat.span["end_ms"]):
                return "locked_audio", left, right
    return None


def _choose(beats, required, target, minimum, edges):
    floor, ceiling = max(minimum, target - target // 100), target + target // 100
    if minimum > ceiling:
        raise StoryRefusal("protected_tail", "/target_ms", "未参与重排的轨道或锁定字幕会超出目标时长。",
                           min_duration_ms=minimum)
    # Solve the common independent case in one pass. When two optional rows
    # interact across groups/slots, split only that disjunction and solve again.
    pending = [(frozenset(required), frozenset(), frozenset())]
    seen = set()
    last = None
    while pending:
        state = pending.pop()
        if state in seen:
            continue
        seen.add(state)
        if len(seen) > 128:
            raise StoryRefusal("search_limit", "/beats", "冲突组合过多，请减少重叠的备选或拆分因果链。")
        must, banned, excluded = state
        mandatory = set(must)
        try:
            chosen = _attempt(beats, mandatory, banned, excluded, floor, target, ceiling)
        except StoryRefusal:
            if must == required:
                raise
            continue
        if chosen is None:
            continue
        clash = _conflict(beats, chosen) or _pin_conflict(beats, chosen, edges)
        if not clash:
            return chosen, mandatory
        last = clash
        kind, a, b = clash
        if kind == "dependency":
            if a not in mandatory:
                pending.append((must, banned | {a}, excluded))
            pending.append((must | {b}, banned, excluded))
        else:
            for key in sorted((a, b), key=lambda k: beats[k].rank, reverse=True):
                if kind in {"overlap", "locked_audio"}:
                    if not beats[key].frozen:
                        pending.append((must, banned, excluded | {(key, chosen[key])}))
                elif key not in mandatory:
                    pending.append((must, banned | {key}, excluded))
    if last and last[0] == "locked_audio":
        raise StoryRefusal("locked_audio", "/beats", "锁定剪口需要原有声画余量，请替换相邻片段。",
                           event_ids=list(last[1:]))
    if last and last[0] == "overlap":
        raise StoryRefusal("overlap", "/beats", "同一素材的保留范围重叠，请移除重复来源或收短选区。",
                           event_ids=list(last[1:]))
    lower = sum(min(r.length for r in b.ranges) for b in beats.values() if b.id in required)
    upper = sum(max(r.length for r in b.ranges) for b in beats.values())
    raise StoryRefusal("duration", "/target_ms", "没有符合时长和锁定位置的完整剪法，请增减备选或调整目标。",
                       accepted_ms=[floor, ceiling], required_min_ms=lower, candidates_max_ms=upper,
                       locked_at_ms=[b.frozen["timeline_in_ms"] for b in beats.values() if b.frozen])


def _give_sound_room(beats, chosen, edges, target, fixed):
    """Spend spare tolerance on requested J/L handles, never on a made-up time.

    The minimal-error solution often ends exactly at a sentence. A nearby real
    valley can accommodate a split without clipping the last syllable. A frozen
    position or a stated exact range takes precedence over this preference.
    """
    budget = target + target // 100 - sum(span.length for span in chosen.values())
    last_lock = max((b.index for b in beats.values() if b.frozen), default=-1)
    for left, right in zip(chosen, list(chosen)[1:]):
        style = beats[right].spec.get("transition")
        if style not in ("J", "L") or budget < 20:
            continue
        key, direction = (left, 1) if style == "J" else (right, -1)
        b, old = beats[key], chosen[key]
        if b.index <= last_lock or key in fixed or "start_ms" in b.spec:
            continue
        point = old.end if direction > 0 else old.start
        if edges.margin(point, -direction) >= 20:
            continue
        limit = b.span["end_ms" if direction > 0 else "start_ms"]
        for candidate in edges.around(point, limit, direction):
            cost = abs(candidate - point)
            if not 20 <= cost <= min(budget, 450, edges.margin(point, direction)):
                continue
            chosen[key] = _Range(old.start, candidate) if direction > 0 else _Range(candidate, old.end)
            if not _conflict(beats, chosen):
                budget -= cost
                break
            chosen[key] = old


def _cut(beat, span, at, mandatory, beats, chosen, fixed):
    event, spec = beat.event, beat.spec
    a, b = beat.source(span.start), beat.source(span.end)
    dependents = [key for key in chosen if beat.id in beats[key].spec.get("requires", ())]
    return dict(event_id=beat.id, asset_id=event["asset_id"], clip_id=event["clip_id"],
                start_ms=span.start, end_ms=span.end, source_in_ms=a, source_out_ms=b,
                timeline_in_ms=at, timeline_out_ms=at + span.length, audio_in_ms=a, audio_out_ms=b,
                audio_timeline_in_ms=at, audio_timeline_out_ms=at + span.length, transition="cut",
                role=spec["role"], why=spec["why"], cause=spec["cause"], consequence=spec["consequence"],
                requires=spec.get("requires", []), camera=spec.get("camera", ""), bgm=spec.get("bgm", ""),
                locked=beat.id in fixed, required=beat.id in mandatory,
                removal_impact=dict(lost_ms=span.length, breaks=dependents, prohibited=beat.id in mandatory),
                evidence=dict(quote=event.get("quote", ""), tags=event.get("tags", []),
                              speakers=event.get("speakers", []), core_ms=[event["start_ms"], event["end_ms"]]))


def _sound(cuts, beats, edges, split, warnings):
    """Move only the audio seam, using real unspoken handles on both sides.

    J starts the incoming audio early; L lets the outgoing sound linger.
    An adjacent frozen audio edge overrides the new direction, never vice versa.
    """
    for left, right in zip(cuts, cuts[1:]):
        lb, rb = beats[left["event_id"]], beats[right["event_id"]]
        seam = left["timeline_out_ms"]
        left_pin = lb.frozen and lb.frozen["audio_timeline_out_ms"] - seam
        right_pin = rb.frozen and rb.frozen["audio_timeline_in_ms"] - seam
        pin = left_pin if left_pin is not None else right_pin
        style = rb.spec.get("transition", "cut")
        direction = {"J": -1, "L": 1, "cut": 0}[style]
        if pin is not None:
            direction = (pin > 0) - (pin < 0)
        if not direction:
            continue
        room = 120 if split else 0
        for beat, edge in ((lb, left["end_ms"]), (rb, right["start_ms"])):
            limit = beat.span["end_ms" if direction > 0 else "start_ms"]
            room = min(room, edges.margin(edge, direction), abs(limit - edge))
        room = min(room, seam - left["audio_timeline_in_ms"] - 40 if direction < 0
                   else right["timeline_out_ms"] - seam - 40)
        # An earlier non-adjacent shot in program order can be the immediate
        # neighbour on disk. Do not replay its sound when moving this seam.
        extending = right if direction < 0 else left
        for other in cuts:
            if other is left or other is right or other["asset_id"] != extending["asset_id"]:
                continue
            if direction < 0 and other["audio_out_ms"] <= right["audio_in_ms"]:
                room = min(room, right["audio_in_ms"] - other["audio_out_ms"])
            if direction > 0 and other["audio_in_ms"] >= left["audio_out_ms"]:
                room = min(room, other["audio_in_ms"] - left["audio_out_ms"])
        if pin is not None and abs(pin) > room:
            raise StoryRefusal("locked_audio", "/beats", "锁定剪口的声音余量不足，请换用相邻片段。",
                               event_ids=[lb.id, rb.id])
        if room < 20:
            warnings.append(dict(code="no_audio_handle", event_id=rb.id, requested=style, used="cut"))
            continue
        delta = pin if pin is not None else direction * room
        left["audio_timeline_out_ms"] = right["audio_timeline_in_ms"] = seam + delta
        left["audio_out_ms"] += delta
        right["audio_in_ms"] += delta
        right["transition"] = "J" if delta < 0 else "L"
    for cut in cuts:
        length = min(cut["audio_out_ms"] - cut["audio_in_ms"], cut["source_out_ms"] - cut["source_in_ms"])
        cut["fade_ms"] = min(40, length // 4)
        cut["audio_fade_ms"] = min(12, cut["fade_ms"])
        beat = beats[cut["event_id"]]
        if not (beat.span["source_in_ms"] <= cut["audio_in_ms"] < cut["audio_out_ms"] <= beat.span["source_out_ms"]
                and cut["audio_out_ms"] - cut["audio_in_ms"] ==
                cut["audio_timeline_out_ms"] - cut["audio_timeline_in_ms"] and length >= 40):
            raise StoryRefusal("audio_range", "/beats", "声音剪口没有足够的原片余量。", event_id=beat.id)
        if beat.frozen:
            differences = [k for k in cut if k not in ("required", "locked", "removal_impact")
                           and cut[k] != beat.frozen.get(k)]
            if differences:
                raise StoryRefusal("locked_change", "/beats", "锁定片段的内容、位置和过渡均不可变。",
                                   event_id=beat.id, fields=differences)


def _solve(project, dossier, plan, locked):
    if plan["dossier_revision"] != dossier.revision:
        raise StoryRefusal("stale_dossier", "/dossier_revision", "工程证据已变化，请重新读取场记。")
    constraints = story_track_constraints(project)
    if constraints["blocked"]:
        raise StoryRefusal("protected_track", "/beats", constraints["blocked"])
    edges = _Edges(dossier)
    beats, required, warnings = _read_beats(project, dossier, plan, edges, locked)
    target = plan["target_ms"]
    chosen, mandatory = _choose(beats, required, target, constraints["min_duration_ms"], edges)
    cuts, at = [], 0
    fixed = set(plan.get("locked_event_ids", ())) | {c["event_id"] for c in locked}
    if constraints["can_split_audio"]:
        _give_sound_room(beats, chosen, edges, target, fixed)
    for key, span in chosen.items():
        cut = _cut(beats[key], span, at, mandatory, beats, chosen, fixed)
        cut["edge_evidence"] = ["silence" if p in edges.valleys else "scene" if p in edges.scenes
                                else "sentence" for p in (span.start, span.end)]
        cuts.append(cut)
        at = cut["timeline_out_ms"]
    if not required.issubset(chosen) or abs(at - target) * 100 > target:
        raise StoryRefusal("infeasible", "/target_ms", "必留或时长条件无法同时满足。")
    _sound(cuts, beats, edges, constraints["can_split_audio"], warnings)
    return dict(ok=True, version=1, title=plan["title"], dossier_revision=dossier.revision,
                target_ms=target, duration_ms=at, error_ms=at - target,
                error_percent=round(abs(at - target) * 100 / target, 6),
                constraints=dict(must_keep=plan["must_keep"], locked_event_ids=[k for k in chosen if k in fixed],
                                 protected_tail_ms=constraints["min_duration_ms"],
                                 sources_checked=len(plan["beats"]), retained=len(chosen)),
                cuts=cuts, skipped=[k for k in beats if k not in chosen], warnings=warnings, errors=[])


def solve_story_plan(project, plan, *, dossier=None, locked=None):
    """Dry-run a v1 plan. Pass a local dossier to share the index across versions.

    Only the store supplies 'locked' after looking up a redraft parent. No client
    can submit output ranges, lock records, paths or private operation arguments.
    """
    errors = plan_errors(plan)
    if errors:
        return dict(ok=False, errors=errors, cuts=[])
    if "redraft" in plan and locked is None:
        return dict(ok=False, errors=[dict(code="missing_parent", path="/redraft",
                                           hint="请通过草案审阅台导出的续剪上下文验证。")], cuts=[])
    try:
        if dossier is None:
            from ..studio.harness_dossier import build_dossier
            dossier = build_dossier(project)
        return _solve(project, dossier, plan, locked or ())
    except StoryRefusal as exc:
        return dict(ok=False, errors=[exc.issue], cuts=[])


def _story_audio_tracks(project, primary):
    """The ordinary A lane and any additional streams that move with the recording."""
    linked = {g.audio_track_id for g in project.av_track_groups if g.linked and g.video_track_id == primary}
    return [t for t in project.audio_tracks if t.id in linked
            or t.stream_ordinal >= 0 and t.linked_video_track_id == primary]


def story_track_constraints(project):
    """Read-only Studio constraints, usable before Qt is imported or a draft is written."""
    from ..media.audio_streams import asset_streams
    from ..projects.document_read import read_records_only, read_value
    from ..projects.save_ownership import access
    from .studio_media_pool import primary_video_track_id

    with access(project):
        primary = primary_video_track_id(project)
        main = next((t for t in project.video_tracks if t.id == primary), None)
        lanes = _story_audio_tracks(project, primary)
        linked = {t.id for t in lanes}
        blocked = ''
        if not main or not main.clips:
            blocked = '主视频轨没有可剪片段。'
        elif main.locked or project.edit_sequence.get("video_track_locked") or getattr(
                getattr(getattr(project, "_edit_sequence_runtime", None), "sequence", None),
                "video_track_locked", False):
            blocked = '主视频轨已锁定。'
        elif any(t.locked for t in lanes):
            blocked = '主视频关联的音轨已锁定。'
        elif any(not c.linked_video_clip_id for t in lanes for c in t.clips):
            blocked = '主音轨已有独立声音，请先移到其他音轨，避免重叠。'
        singles = set(read_value(project, 'studio_state', 'locked_cue_ids') or ())
        stationary = set()
        for field in ('locked_speakers', 'subtitle_track_locks', 'caption_ripple_disabled_speakers'):
            stationary.update(read_value(project, 'studio_state', field) or ())
        if not blocked and 'translation' in stationary:
            blocked = '译文轨已锁定，重排可能改变译文位置。'
        end = max((c.timeline_out_ms for t in (*project.video_tracks, *project.audio_tracks)
                   if t.id != primary and t.id not in linked for c in t.clips), default=0)
        if singles or stationary:
            end = max(end, max((c.end_ms for c in read_records_only(project)
                                if c.id in singles or c.speaker_id in stationary), default=0))
        assets = {a.asset_id: a for a in project.media_pool}
        sounding = {c.linked_video_clip_id for t in lanes if t.enabled and not t.muted
                    for c in t.clips if c.enabled}
        split = not blocked and not main.muted and len(lanes) == 1 and lanes[0].stream_ordinal < 0 and all(
            c.id in sounding and c.audio_enabled and c.asset_id in assets
            and len(asset_streams(assets[c.asset_id])) <= 1 for c in main.clips)
        return dict(blocked=blocked, min_duration_ms=end, can_split_audio=split)


def _story_segments(project, track, solution, constraints):
    """Resolve each cut against the *current* clip, including both sides of a split edit."""
    from uuid import uuid4
    from .studio_edit_sequence import VideoSegment, MIN_SEGMENT_MS

    assets = {a.asset_id: a for a in project.media_pool}
    originals = {c.id: c for c in track.clips}
    segments = []
    picture = sound = 0
    for cut in solution['cuts']:
        old = originals.get(cut['clip_id'])
        asset = assets.get(cut['asset_id'])
        if not old or not asset or old.asset_id != asset.asset_id or not asset.canonical_source:
            raise ValueError('来源片段已变化，请重新读取工程。')
        a, b = cut['source_in_ms'], cut['source_out_ms']
        u, v = cut['audio_in_ms'], cut['audio_out_ms']
        start, end = cut['timeline_in_ms'], cut['timeline_out_ms']
        left, right = cut['audio_timeline_in_ms'], cut['audio_timeline_out_ms']
        fade = cut['fade_ms']
        if (any(type(ms) is not int for ms in (a, b, u, v, start, end, left, right, fade))
                or not (0 <= old.source_in_ms <= min(a, u) and max(b, v) <= old.source_out_ms <= asset.duration_ms)
                or old.playback_rate != 1 or start != picture or left != sound
                or b - a != end - start or u - a != left - start or v - b != right - end
                or b - a < MIN_SEGMENT_MS or not 0 < fade * 2 <= min(v - u, b - a)):
            raise ValueError('素材时间、草案长度或声画剪口不合法。')
        if (u, v) != (a, b) and not constraints['can_split_audio']:
            raise ValueError('当前音轨无法分离，请使用普通剪口。')
        prefix = 'story-split-' if (u, v) != (a, b) else 'clip-'
        segments.append(VideoSegment(prefix + uuid4().hex[:12], asset.canonical_source, a, b, start, end))
        picture, sound = end, right
    if not segments or not picture == sound == solution['duration_ms'] or picture < constraints['min_duration_ms']:
        raise ValueError('草案时长不符，或另有轨道超出片尾。')
    return segments


def _story_media(working, track, cuts, sequence):
    """Rebuild only V1 and linked sounds. Finish native transitions in one reconciliation pass."""
    from copy import deepcopy
    from uuid import uuid4
    from .studio_edit_commands import _sync_recorded_track
    from .studio_media_pool import detach_clip_audio
    from .studio_transitions import KEY, transition_records

    lanes = _story_audio_tracks(working, track.id)
    replaced = {track.id, *(t.id for t in lanes)}
    records = [t for t in transition_records(working) if t['track_id'] not in replaced]
    working.studio_state[KEY] = records
    for lane in lanes:
        # Seed the AV synchronizer with actual parent streams, gain, mute and effects.
        parents = {c.linked_video_clip_id: c for c in lane.clips}
        for cut, segment in zip(cuts, sequence.segments):
            if parent := parents.get(cut['clip_id']):
                clone = deepcopy(parent)
                clone.id = 'audio-' + uuid4().hex[:12]
                clone.linked_video_clip_id = segment.id
                lane.clips.append(clone)
    _sync_recorded_track(working, sequence)

    def fades(media, lane, clip, ms):
        # Edge fades sample strictly inside the solved region. A seam dissolve can
        # extend beyond either handle and reintroduce words outside the cut.
        for edge in ('in', 'out'):
            records.append(dict(id='transition-' + uuid4().hex[:12], media=media, track_id=lane.id,
                                left_clip_id=clip.id if edge == 'out' else '',
                                right_clip_id=clip.id if edge == 'in' else '', edge=edge, duration_ms=ms))

    sounds = {t.id: {c.linked_video_clip_id: c for c in t.clips} for t in lanes}
    for cut, video in zip(cuts, track.clips, strict=True):
        if video.asset_id != cut['asset_id']:
            raise ValueError('多个素材共用路径，无法唯一匹配来源。')
        fades('video', track, video, cut['fade_ms'])
        for lane in lanes:
            audio = sounds[lane.id].get(video.id)
            if not audio:
                continue
            if (cut['audio_in_ms'], cut['audio_out_ms']) != (video.source_in_ms, video.source_out_ms):
                audio = detach_clip_audio(working, track.id, video.id)
                audio.id = 'story-split-' + uuid4().hex[:12]
                audio.source_in_ms, audio.source_out_ms = cut['audio_in_ms'], cut['audio_out_ms']
                audio.timeline_in_ms = cut['audio_timeline_in_ms']
                audio.timeline_out_ms = cut['audio_timeline_out_ms']
            fades('audio', lane, audio, min(12, cut['fade_ms']))
    working.studio_state[KEY] = records
    return replaced, {t['id'] for t in records if t['track_id'] in replaced}


def prepare_story_edit(project, solution, *, locked_speakers=()):
    """Prepare the expensive caption remap on a pinned project, off the GUI thread."""
    from ..projects.save_ownership import access
    from .generated_cut_captions import carry_captions_through_cut
    from .sequence_history import Ancestors, clone_sequence
    from .set_aside_captions import note_sequence, waiting
    from .studio_caption_timeline import locked_caption_speakers
    from .studio_clip_edit import _working_copy
    from .studio_edit_sequence import sequence_of
    from .studio_media_pool import primary_video_track_id, track_by_id

    if solution.get('ok') is not True:
        raise ValueError('草案尚未通过校验。')
    constraints = story_track_constraints(project)
    if constraints['blocked']:
        raise ValueError(constraints['blocked'])
    with access(project):
        locked = locked_caption_speakers(project, explicit=locked_speakers)
        if 'translation' in locked:
            raise ValueError('译文轨已锁定，重排可能改变译文位置。')
        working = _working_copy(project)
        working.generation_metadata = dict(project.generation_metadata)
        working._owns_speaker_metadata = True
        track = track_by_id(working, primary_video_track_id(working))
        sequence = sequence_of(working)
        before = clone_sequence(sequence)
        sequence.segments = _story_segments(working, track, solution, constraints)
        sequence.segment_lineage = {
            s.id: Ancestors.child(before.segment_lineage, cut['clip_id'])
            for s, cut in zip(sequence.segments, solution['cuts'])}
        sequence.empty_timeline = False
        sequence.selected_segment_id = ''
        sequence.in_point_ms = sequence.out_point_ms = None
        working._edit_sequence_runtime.reindex()
        replaced, fades = _story_media(working, track, solution['cuts'], sequence)
        skipped, dropped, translations = carry_captions_through_cut(working, before, sequence, locked=locked)
        note_sequence(working, waiting(project), before, sequence, restore=False, locked=locked)
        return working, locked, skipped, dropped, translations, replaced, fades


def make_story_command(project, solution, *, page=None, _prepared=None):
    """Recheck the live locks and return one native Studio command. Only the creator pushes it."""
    from ..projects.save_ownership import access
    from .studio_caption_timeline import locked_caption_speakers
    from .studio_clip_edit import _finalize_edit
    from .studio_edit_sequence import timeline_duration_ms
    from .studio_transitions import transition_records

    live_locks = locked_caption_speakers(project, page)
    prepared = _prepared or prepare_story_edit(project, solution, locked_speakers=live_locks)
    working, locked, skipped, dropped, translations, replaced, fades = prepared
    if locked != live_locks or story_track_constraints(project)["blocked"]:
        raise ValueError('轨道锁定状态已变化，请刷新草案。')
    with access(project):
        command = _finalize_edit(project, working, '采纳导演草案', page=page, playhead_after=0,
                                 locked_speakers=locked, returning_translations=translations)

        # Finalization can remap captions, remove empty lanes and reconcile transitions.
        # Refuse a changed bystander or a longer project before publishing anything.
        protected = set(project.studio_state.get('locked_cue_ids') or ())
        def untouched(p):
            return ([t for t in (*p.video_tracks, *p.audio_tracks) if t.id not in replaced],
                    [t for t in transition_records(p) if t['track_id'] not in replaced],
                    [c for c in p.cues if c.id in protected or c.speaker_id in locked],
                    p.studio_state.get('audio_track_gain_db'), p.studio_state.get('audio_keyframes'))

        if untouched(project) != untouched(working):
            raise ValueError('草案会改动锁定内容或其他轨道，已停止。')
        if (timeline_duration_ms(working) != solution['duration_ms']
                or {t['id'] for t in transition_records(working) if t['track_id'] in replaced} != fades):
            raise ValueError('生成后的时长或淡入淡出与草案不一致。')
        command.skipped_caption_speakers = frozenset(skipped)
        command.left_out_captions = len(dropped)
        return command
