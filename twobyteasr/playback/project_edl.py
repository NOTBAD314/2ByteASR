"""Project-time demux for a continuous film lane. No transcoding or project changes."""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import json
import os
import time
from pathlib import Path
from uuid import uuid4

from .cut_preview import CutRun
from ..timeline.studio_edit_sequence import EditSequence, VideoSegment
from ..timeline.studio_sequence_mapper import write_mpv_edl


@dataclass(frozen=True)
class EditList:
    track_id: str
    runs: tuple
    duration_ms: int
    sound: tuple | None
    source_versions: tuple = ()

    @property
    def audible(self):
        return bool(self.sound)


def _with_versions(project, spec):
    """Snapshot the reader's versions. No filesystem access on the GUI thread."""
    known = getattr(project, '_media_availability', None) or {}
    if not known or spec is None:
        return spec
    used = {r.path for r in spec.runs if r.path}
    used.update(row[4] for row in spec.sound or ())
    versions = tuple(sorted((path, token) for path in used
                            if (token := known.get(path, {}).get('file_revision'))))
    return replace(spec, source_versions=versions) if versions else spec


def describe(project, plan):
    """mpv clocks original, unextended in/out points. Followers own the two handles."""
    if getattr(plan,'linked_preview',None) is not None:
        return _with_versions(project, plan.linked_preview.edl)
    from ..timeline.studio_media_pool import asset_has_video
    active = [track for track, index, _ in plan.tracks if index.rows]
    if not active or project.studio_state.get('av_sync_overrides'):
        return None
    track = active[0]
    runs = []
    end = 0
    sources = {}
    for clip in sorted(track.clips, key=lambda item: item.timeline_in_ms):
        asset = plan.assets.get(clip.asset_id)
        if not clip.enabled or not asset or asset.offline:
            return None
        if clip.asset_id not in sources:
            path=Path(asset.canonical_source)
            if not asset_has_video(asset) or not path.is_absolute() or path.suffix.lower() not in {'.mp4', '.mkv', '.mov', '.m4v', '.webm', '.flv'}:
                return None
            sources[clip.asset_id]=str(path)
        path=sources[clip.asset_id]
        if (clip.playback_rate != 1 or clip.timeline_in_ms < end
                or clip.source_out_ms - clip.source_in_ms != clip.timeline_out_ms - clip.timeline_in_ms
                or clip.source_in_ms < 0 or clip.source_out_ms > asset.duration_ms or clip.timeline_out_ms <= clip.timeline_in_ms):
            return None
        if clip.timeline_in_ms > end:
            runs.append(CutRun('', 0, clip.timeline_in_ms-end, None, 0.))
        if runs and runs[-1].path == str(path) and runs[-1].end_ms == clip.source_in_ms:
            runs[-1] = replace(runs[-1], end_ms=clip.source_out_ms)
        else:
            runs.append(CutRun(str(path), clip.source_in_ms, clip.source_out_ms, None, 0.))
        end = clip.timeline_out_ms
    if end < plan.duration_ms:
        runs.append(CutRun('', 0, plan.duration_ms-end, None, 0.))
    if len(runs) < 2 or end > plan.duration_ms:
        return None
    return _with_versions(project, EditList(track.id, tuple(runs), plan.duration_ms, _sound(plan)))


def _sound(plan):
    """Coalesce graph partitions without crossing an envelope, stream or mix change."""
    rows = []
    last = {}
    offsets = {}
    for layer in plan.audio_graph['segments']:
        env = layer['audio_envelopes']
        if (layer['playback_rate'] != 1 or layer.get('effects') or layer['audio_unprobed']
                or any(e['role'] == 'track_gain' for e in env)):
            return None  # use the ordinary mixer with this project's automation
        # Older graphs only populated the offset for alternate streams.
        # Keep the absolute container start out of the project time domain.
        offset = layer['stream_start_ms']
        if not offset and layer['stream_index'] == 0:
            from ..media.audio_streams import stream_by_ordinal
            asset_id=layer['asset_id']
            if asset_id not in offsets:
                stream = stream_by_ordinal(plan.assets.get(asset_id), 0)
                offsets[asset_id] = (stream or {}).get('start_ms') or 0.
            offset=offsets[asset_id]
        key = (layer['audio_track_id'], layer['source_path'], layer['stream_index'],
               layer['gain_db'] + layer['project_gain_db'], max(0., float(offset)))
        begin, stop, src = layer['timeline_in_ms'], layer['timeline_out_ms'], layer['source_in_ms']
        if stop-begin != layer['source_out_ms']-src:
            return None
        prior = last.get(key)
        if (prior is not None and not env and not rows[prior][-1] and rows[prior][1] == begin
                and rows[prior][2] + begin - rows[prior][0] == src):
            rows[prior][1] = stop
        else:
            last[key] = len(rows)
            rows.append([begin, stop, src, *key, env])
    return tuple(tuple(r) for r in rows)


def _black_clip(folder, picture=None):
    """Reuse one encoded IDR. Matching the previous picture avoids two
    decoder-size changes at a single gap. Keep a small fallback and at most
    two matching variants for the lifetime of this preview.
    """
    import av
    from fractions import Fraction

    width, height, rate = picture or (64, 36, 30)
    name = f"gap-{width}x{height}-{rate}.mp4" if picture else "gap.mp4"
    path = folder / name
    if path.exists():
        return str(path)
    if picture and len(list(folder.glob("gap-*.mp4"))) >= 2:
        return _black_clip(folder)
    tmp = path.with_suffix(".partial")
    try:
        with av.open(str(tmp), "w", format="mp4") as mux:
            stream = mux.add_stream("libx264", rate=rate)
            stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
            stream.options = {"preset": "ultrafast", "g": "1", "threads": "1"}
            frame = av.VideoFrame(width, height, "yuv420p")
            for plane, level in zip(frame.planes, (16, 128, 128)):
                plane.update(bytes([level]) * plane.buffer_size)
            frame.pts = 0
            keyframe, = [*stream.encode(frame), *stream.encode()]
            encoded = bytes(keyframe)
            # Independent pictures, all at the same black level. Only the
            # packet timestamps change. No second full-size frame buffer.
            base = Fraction(1, rate)
            for index in range(rate * 10):
                packet = av.Packet(encoded)
                packet.pts = packet.dts = index
                packet.duration = 1
                packet.time_base = base
                packet.stream = stream
                packet.is_keyframe = True
                mux.mux(packet)
        tmp.replace(path)
    except (OSError, ValueError, av.FFmpegError):
        if not picture:
            raise
        return _black_clip(folder)
    finally:
        tmp.unlink(missing_ok=True)
    return str(path)


def _recording_source(source, cache, cancelled, deadline):
    """Share an existing stream-copy job, with one budget for the whole edit.

    Never cancel another page's job or use an unverified clock. A continuous
    proxy is mandatory if a scan found holes, even on a secondary audio lane.
    """
    requested = False
    while True:
        if cancelled():
            raise InterruptedError
        if time.monotonic() >= deadline:
            raise TimeoutError("录播索引或时间戳检查尚未完成")
        path, kind = cache.playback_source(source)
        sync = cache.sync_map(source)
        if path and (kind == 'proxy' or (sync is not None and sync.is_identity)):
            return str(path)
        if not path and not requested:
            if not Path(source).is_file():
                raise FileNotFoundError(source)
            cache.resolve(source, reason='edited_flv_random_access')
            requested = True
        if requested and cache.status(source).get('state') in ('FAILED', 'CANCELLED'):
            raise RuntimeError('录播索引未完成，保留原片预览')
        time.sleep(.1)


@lru_cache(maxsize=256)
def _source_info(path, _size, _modified, _revision=None):
    """Get the raw timestamp origin and compatible gap size in the same open."""
    import av
    start = 0.
    try:
        with av.open(path) as source:
            start = max(0., (source.start_time or 0) / av.time_base * 1000.)
            if source.streams.video:
                stream = source.streams.video[0]
                width, height = stream.width, stream.height
                if (stream.codec_context.name == "h264" and stream.pix_fmt == "yuv420p"
                        and 16 <= width <= 1920 and 16 <= height <= 1920 and width * height <= 1920 * 1080
                        and not (width % 2 or height % 2)):
                    # The gap has no source PTS. An integer cadence gives
                    # exactly ten seconds even between NTSC-rate recordings.
                    rate = round(stream.average_rate or 30)
                    return start, (width, height, min(60, max(15, rate)))
    except (OSError, ValueError, av.FFmpegError):
        pass
    return start, None


def prepare(spec, folder, retain=(), *, cancelled=lambda: False):
    # The directory belongs exclusively to this preview. Retain the file
    # still in mpv, including its audio schedule, until the next handoff.
    for previous in folder.glob('*.edl'):
        if str(previous) not in retain:
            try:
                previous.unlink()
                previous.with_suffix('.pcm.json').unlink(missing_ok=True)
            except OSError:
                pass  # Windows may still hold the last demuxer open.

    # Use the same verified, lossless timestamp domain for both decoders.
    # Never start an extra indexer on a GUI tick.
    resolved = {}
    deadline = time.monotonic() + 120.
    paths = dict.fromkeys(r.path for r in spec.runs)
    paths.update(dict.fromkeys(r[4] for r in spec.sound or ()))
    for source in paths:
        if source.lower().endswith('.flv'):
            from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
            resolved[source] = _recording_source(source, GLOBAL_INDEXED_MEDIA, cancelled, deadline)
    if cancelled():
        raise InterruptedError

    sources = {}

    def info(path):
        if path not in sources:
            try:
                seen = os.stat(path)
                from ..system.cache_identity import file_revision
                try:
                    token = file_revision(path, allow_scan=False)
                except OSError:
                    # Probe again rather than hashing the entire recording on open.
                    sources[path] = _source_info.__wrapped__(path, seen.st_size, seen.st_mtime_ns)
                else:
                    sources[path] = _source_info(path, seen.st_size, seen.st_mtime_ns, token)
                    if file_revision(path, allow_scan=False) != token:
                        raise RuntimeError('准备播放清单时素材已改变')
            except OSError:
                sources[path] = 0., None  # the player reports a missing file itself
        return sources[path]

    segments = []
    cursor = 0
    first_path = next((r.path for r in spec.runs if r.path), "")
    neighbor = resolved.get(first_path, first_path)
    gaps = {}
    for run in spec.runs:
        if cancelled():
            raise InterruptedError
        stop = cursor + run.end_ms - run.start_ms
        if run.path:
            neighbor = resolved.get(run.path, run.path)
            origin, _ = info(neighbor)
            segments.append(VideoSegment(str(cursor), neighbor, run.start_ms + origin,
                                         run.end_ms + origin, cursor, stop))
        else:
            picture = info(neighbor)[1] if neighbor else None
            if picture not in gaps:
                gaps[picture] = _black_clip(folder, picture)
            black = gaps[picture]
            for start in range(cursor, stop, 10_000):
                end = min(stop, start+10_000)
                segments.append(VideoSegment(str(start), black, 0, end-start, start, end))
        cursor = stop
    path = folder / (uuid4().hex + '.edl')
    write_mpv_edl(EditSequence(segments=segments), path)
    if spec.sound:
        rows = [(*r[:4], resolved.get(r[4], r[4]), *r[5:]) for r in spec.sound]
        path.with_suffix('.pcm.json').write_text(json.dumps(rows), encoding='utf8')
    return path
