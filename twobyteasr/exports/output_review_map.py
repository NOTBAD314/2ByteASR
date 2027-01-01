"""Visible changes in a cut list. Times are integer, half-open milliseconds.

The project has already been detached by Studio. Keep small fingerprints of
rendered rows, not caption text, a second edit history or another render cache.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from math import ceil, floor
from pathlib import Path

from .output_delivery import ranges

CONTEXT_MS = 1500


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                             sort_keys=True, allow_nan=False).encode()).hexdigest()


def _check(cancelled):
    if cancelled():
        raise InterruptedError()


def pieces(cuts, start, end):
    """Film interval -> ordered workbench intervals, retaining repeated takes."""
    offset = 0
    for a, b in cuts:
        lo, hi = max(offset, start), min(offset + b - a, end)
        if lo < hi:
            yield a + lo - offset, a + hi - offset
        offset += b - a


def _project(cuts, start, end):
    offset = 0
    for a, b in cuts:
        lo, hi = max(a, start), min(b, end)
        if lo < hi:
            yield offset + lo - a, offset + hi - a
        offset += b - a


def _media(asset):
    path = Path(asset.canonical_source)
    if asset.offline or not path.is_file():
        raise ValueError("片段素材离线")
    st = path.stat()
    return digest([asset.asset_id, asset.fingerprint, str(path), st.st_size,
                   st.st_mtime_ns, st.st_ino, asset.duration_ms])


def _mask_bounds(clip, mask):
    # ObjectMask times are on the source, before trimming and speed changes.
    lo = max(clip.source_in_ms, int(mask.get("start_ms", clip.source_in_ms)))
    hi = min(clip.source_out_ms, int(mask.get("end_ms", clip.source_out_ms)))
    rate = float(clip.playback_rate)
    if rate <= 0:
        raise ValueError("无法核对素材速率")
    return (clip.timeline_in_ms + floor((lo - clip.source_in_ms) / rate),
            min(clip.timeline_out_ms, clip.timeline_in_ms + ceil((hi - clip.source_in_ms) / rate)))


def capture(book, key, cancelled=lambda: False):
    """Sidecar-sized projection of the same detached revision used by StudioDelivery."""
    from .export_timeline import export_project_snapshot
    from ..timeline.studio_edit_sequence import sequence_of, source_cue_id_of
    from ..timeline.studio_transitions import transition_records
    from ..subtitle_rules.subtitle_translation import read_records

    _check(cancelled)
    s = book.settings(key)
    cuts = [list(row) for row in ranges(s)]
    project = book.project(key)
    project.validate()
    seq = sequence_of(project)
    length = seq.timeline_duration_ms
    if not length or max(b for _, b in cuts) > length:
        raise ValueError("成片超出当前时间轴")
    _check(cancelled)
    frozen = export_project_snapshot(project, start_ms=min(a for a, _ in cuts),
                                     end_ms=max(b for _, b in cuts), render_only=True)
    state = frozen.studio_state
    rows = {}
    assets = {a.asset_id: a for a in frozen.media_pool}
    revisions = {}
    lanes = {}

    def used(a, b):
        return a < b and any(a < hi and b > lo for lo, hi in cuts)

    def include(identity, kind, a, b, data):
        if not used(a, b):
            return
        name = digest([kind, identity])
        if name in rows:
            raise ValueError("复查片段编号重复")
        rows[name] = [kind, a, b, digest(data)]

    translations = read_records(frozen) if s["translated"] else {}
    words = state.get("term_word_overrides", {})
    references = {}
    for index, cue in enumerate(frozen.cues):
        if not index % 128:
            _check(cancelled)
        a, b = cue.start_ms, cue.end_ms
        if not used(a, b):
            continue
        owner = cue.id if cue.id in book._owners else source_cue_id_of(cue.id)
        # A retained prefix can acquire a new segment ID after an upstream
        # split. Only its visible occurrence, content and time matter here.
        occurrence = references.get(owner, 0)
        references[owner] = occurrence + 1
        identity = [owner, occurrence]
        translated = translations.get(cue.id, translations.get(owner, {}))
        text = [cue.text, cue.speaker_id, words.get(owner), translated.get("text"),
                translated.get("cleared"), translated.get("source_sha")]
        style = [cue.style_id, cue.base_preset_id, cue.effect_id, cue.raw_ass_override,
                 cue.appearance_override, cue.transform]
        # Timing belongs to the caption, not to its style. A removed or
        # shifted line should not also claim a style edit.
        rows[digest(["字幕", identity])] = ["字幕", a, b, [digest(text), digest(style)]]

    tracks = list(frozen.video_tracks)
    if s["audio"]:
        tracks.extend(frozen.audio_tracks)
    for track in tracks:
        _check(cancelled)
        video = track.kind == "video"
        if not track.enabled or track.muted:
            continue
        lane = [track.z_index, track.soloed]
        if not video:
            lane.extend([state.get(k, {}).get(track.id) for k in ("audio_track_gain_db", "audio_keyframes")])
        clips = []
        visuals = {}
        for c in track.clips:
            a, b = c.timeline_in_ms, c.timeline_out_ms
            if not c.enabled or not used(a, b):
                continue
            if c.asset_id not in revisions:
                revisions[c.asset_id] = _media(assets[c.asset_id])
            content = [revisions[c.asset_id], lane, c.playback_rate]
            if video:
                content.append(c.audio_enabled if s["audio"] else None)
            else:
                content.extend([c.stream_index, c.gain_db])
            clips.append([a, b, c.source_in_ms, c.source_out_ms, digest(content)])
            if not video:
                continue
            effects = dict(c.effects)
            for mask in effects.pop("object_masks", ()):
                lo, hi = _mask_bounds(c, mask)
                if mask.get("use") != "none" and used(lo, hi):
                    visuals.setdefault(("蒙版", mask["id"]), []).append([lo, hi, lo, hi, digest(mask)])
            # A cut assigns new clip IDs. Compare the visible transform on
            # each span, independently of those IDs and of the source clock.
            shape = digest([asdict(c.transform), effects])
            visuals.setdefault(("画幅", ""), []).append([a, b, a, b, shape])
        for (kind, visual_id), spans in visuals.items():
            spans.sort()
            if any(u[1] > v[0] for u, v in zip(spans, spans[1:])):
                for i, row in enumerate(spans):
                    include([track.id, visual_id, i], kind, row[0], row[1], row[4])
            else:
                lanes[kind + "/" + digest([track.id, visual_id])] = spans

        # Compare the actual source and rate on each lane. A razor split
        # changes IDs without changing the source of every frame around it.
        # An overlapping lane has independent contributors, kept separately.
        clips.sort()
        if any(one[1] > two[0] for one, two in zip(clips, clips[1:])):
            for i, row in enumerate(clips):
                include([track.id, i], "剪点" if video else "音效", row[0], row[1], row[2:])
        elif clips:
            lanes[track.kind + "/" + track.id] = clips

    for t in transition_records(frozen):
        if t["media"] != "audio" or s["audio"]:
            include([t["media"], t["track_id"], t["id"]], "转场",
                    int(t["start_ms"]), int(t["end_ms"]), t)
    globals_ = {
        "画幅": digest([s["width"], s["height"], s["layout"], s["host"],
                       state.get("portrait_canvas"), state.get("canvas_background"),
                       state.get("sequence_fps"), state.get("chapter_bar")]),
        "样式": digest([[asdict(t) for t in frozen.styles], [asdict(t) for t in book._source.styles],
                       [asdict(t) for t in frozen.speakers], frozen.effects, frozen.style_recipes,
                       s["size"], s["translated"], {k: state.get(k) for k in (
                           "auto_subtitle_stacking", "bilingual", "caption_global_link",
                           "caption_group_transform", "show_speaker_names", "speaker_labels",
                           "subtitle_track_visibility", "speaker_track_order", "punctuation")}]),
        "音效": digest([s["audio"], s["gain"] if s["audio"] else None, {k: state.get(k) for k in (
            "project_gain_db", "audio_master_mode", "audio_master_track_id", "audio_solo_track_ids",
            "audio_stem_replacements", "av_sync_overrides")} if s["audio"] else None]),
        "混合画面": digest([state.get(k) for k in ("nestedSequences", "codeClips", "media_time_mapping")]),
    }
    timeline = [[t.timeline_in_ms, t.timeline_out_ms, t.source_in_ms, t.source_out_ms,
                 digest(t.source_path)] for t in seq.segments]
    return dict(cuts=cuts, timeline=timeline, lanes=lanes, rows=rows, global_keys=globals_)


@dataclass(frozen=True)
class Reason:
    kind: str
    start: int
    end: int
    change: str
    detail: str = ""


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    reasons: tuple[Reason, ...]
    token: str


def _version_data(rows):
    # Use stable, path-safe IDs, including for derived captions and reused takes.
    result = {"cues": [], "video_tracks": {}, "audio_tracks": {}}
    for name, row in rows.items():
        kind, a, b, _ = row
        if kind == "字幕":
            result["cues"].append(dict(id=name, start_ms=a, end_ms=b, text=digest(row)))
        else:
            result["audio_tracks" if kind == "音效" else "video_tracks"][name] = digest(row)
    return result


def _changed(before, after):
    from ..projects.version_vault import compare
    if before == after:
        return ()
    found = set()
    for diff in compare(_version_data(before), _version_data(after)):
        field = diff[1].split("/")
        if len(field) >= 2 and field[0] in ("字幕", "audio_tracks", "video_tracks"):
            found.add(field[1])
        elif diff[0] in ("删除字幕", "新增字幕"):
            found.add(diff[1])
    # A truncated or incompatible worker reply must never hide a change.
    if found != {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}:
        raise ValueError("版本差异无法核对")
    return sorted(found)


def _film_map(cuts):
    start = 0
    for a, b in cuts:
        yield [start, start + b - a, a, b, ""]
        start += b - a


def _mapping_changes(old, new, *, expand=True):
    """Compare source positions and slopes, not just the IDs on either side of a cut."""
    from fractions import Fraction
    def parts(rows):
        for a, b, x, y, source in rows:
            rate = Fraction(y-x, b-a)
            yield a, b, (source, str(rate), str(x - a*rate))
    before, after = list(parts(old)), list(parts(new))
    i = j = 0
    stop = max(row[1] for row in old + new)
    markers = sorted({t for a, b, *_ in old + new for t in (a, b)})
    for a, b in zip(markers, markers[1:]):
        while i < len(before) and before[i][1] <= a:
            i += 1
        while j < len(after) and after[j][1] <= a:
            j += 1
        left = before[i][2] if i < len(before) and before[i][0] <= a else None
        right = after[j][2] if j < len(after) and after[j][0] <= a else None
        if left != right:
            ripple = expand and old[-1][1] != new[-1][1]
            yield ("波纹" if ripple else "剪点"), a, stop if ripple else b, digest([left, right])
            if ripple:
                return


def changes(old, new, cancelled=lambda: False):
    """Compare both clocks. A removal still implicates the join on the new film."""
    _check(cancelled)
    length = sum(b-a for a, b in new["cuts"])
    hits = set()

    def add(kind, a, b, token, detail=""):
        lo = min(length-1, max(0, a))
        hits.add(Reason(kind, lo, min(length, max(lo+1, b)), token, detail))

    for kind, value in new["global_keys"].items():
        if old["global_keys"][kind] != value:
            add(kind, 0, length, value, "全片设置已变更")
    if old["cuts"] != new["cuts"]:
        left, right = [list(_film_map(v["cuts"])) for v in (old, new)]
        altered = list(_mapping_changes(left, right))
        if not altered:
            for point in {x[0] for x in left[1:]} ^ {x[0] for x in right[1:]}:
                add("剪点", point, point+1, digest(["take", point]))
        for item in altered:
            add(*item, "片长改变，后续位置已移动" if item[0] == "波纹" else "成片分段已调整")
    if old["timeline"] != new["timeline"]:
        projection = list(_mapping_changes(old["timeline"], new["timeline"]))
        if not projection:
            # A new seam may use exactly the same media on both sides.
            seams = [{row[0] for row in v["timeline"][1:]} for v in (old, new)]
            for point in seams[0] ^ seams[1]:
                projection.append(("剪点", point, point+1, digest(["seam", point])))
        for kind, a, b, token in projection:
            for lo, hi in _project(new["cuts"], a, b):
                add(kind, lo, hi, token, "上游剪辑改变了素材位置")
    for lane in sorted(old["lanes"].keys() | new["lanes"].keys()):
        left, right = old["lanes"].get(lane, []), new["lanes"].get(lane, [])
        if left == right:
            continue
        kind, detail = {
            "audio": ("音效", "音轨内容或音量已变更"),
            "video": ("剪点", "片段或速率已变更"),
            "画幅": ("画幅", "构图或效果已变更"),
            "蒙版": ("蒙版", "范围或效果已变更"),
        }[lane.split("/", 1)[0]]
        for _, a, b, token in _mapping_changes(left, right, expand=False):
            for lo, hi in _project(new["cuts"], a, b):
                add(kind, lo, hi, digest([lane, token]), detail)
    for name in _changed(old["rows"], new["rows"]):
        _check(cancelled)
        token = digest([name, old["rows"].get(name), new["rows"].get(name)])
        before, after = old["rows"].get(name), new["rows"].get(name)
        moved = before and after and before[1:3] != after[1:3]
        for view in (old, new):
            if name in view["rows"]:
                kind, a, b, _ = view["rows"][name]
                for lo, hi in _project(view["cuts"], a, b):
                    if not before:
                        why = "新增"
                    elif not after:
                        why = "已移除"
                    elif moved:
                        why = "原位置" if view is old else "新位置"
                    else:
                        why = "内容已变更"
                    if kind == "字幕" and before and after:
                        if before[3][1] != after[3][1]:
                            add("样式", lo, hi, token, "单句外观已变更")
                        if not moved and before[3][0] == after[3][0]:
                            continue
                    add(kind, lo, hi, token, why)
    return sorted(hits, key=lambda x: (x.start, x.end, x.kind, x.change))


def windows(reasons, length, basis):
    groups = []
    for item in reasons:
        lo, hi = max(0, item.start - CONTEXT_MS), min(length, item.end + CONTEXT_MS)
        if groups and lo <= groups[-1][1]:
            groups[-1][1] = max(hi, groups[-1][1])
            groups[-1][2].append(item)
        else:
            groups.append([lo, hi, [item]])
    return tuple(Window(a, b, tuple(items), digest([basis, a, b, [asdict(i) for i in items]]))
                 for a, b, items in groups)
