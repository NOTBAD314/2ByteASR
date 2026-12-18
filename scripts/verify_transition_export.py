"""Verify MP4 presentation grid, continuous PCM and picture alignment near edits.

Supply a matching baseline. When comparing against a clean timeline, specify
--insert START STOP WINDOW_ORIGIN REFERENCE for each authored transition.
For example, use --insert 1423 1453 1140 reference-window.mp4 when the
reference window starts at 19 s on a 60 fps timeline. All indices are zero-based
output frames, with STOP exclusive. Compares luma every four pixels in each
direction. Ambiguous frames (e.g. static images) cannot prove temporal identity.

To check ordinary frames against actual recording PTS instead of a legacy
export which used fps rounding, append the following options to the paths:
  --project PROJECT --source-clock --all-frames --exclude 1423 1453
For the 19-39 s window use --origin-ms 19000 --end-ms 39000 --exclude 283 313
in place of the full-length exclusion. Use --top-fraction 0.6 to avoid comparing
subtitle glyphs with uncaptioned input. This only checks background timing.
"""

import argparse
import hashlib
import json
import math
from fractions import Fraction
from itertools import chain
from pathlib import Path

import av
import numpy as np


def require(value, message):
    if not value:
        raise ValueError(message)


def inspect(path):
    with av.open(str(path), timeout=10) as src:
        (video,) = src.streams.video
        require(video.codec_context.format.name == 'yuv420p', 'expected 8-bit 4:2:0 video')
        ctx = video.codec_context
        fps, count = video.average_rate, video.frames
        duration = Fraction(count, 1) / fps
        # MP4 edit lists may be quantized to the 1000 Hz movie time base.
        # Permit <1 ms in the track header only. Every packet must be exact.
        header_delta = video.duration * video.time_base - duration
        require(abs(header_delta) < Fraction(1, 1000), 'incorrect video duration')
        clocks = set()
        previous = None
        for packet in src.demux(video):
            if not packet.size:
                continue
            require(packet.duration * packet.time_base * fps == 1, 'bad packet duration')
            at = packet.pts * packet.time_base * fps
            require(at.denominator == 1 and 0 <= at < count and at not in clocks, f'bad video packet PTS at {at}')
            require(previous is None or packet.dts > previous, 'nonmonotonic DTS')
            previous = packet.dts
            clocks.add(int(at))
        require(len(clocks) == count, 'missing video packet')
        audio_count = len(src.streams.audio)
        require(audio_count, 'no audio')
        metadata = dict(
            codec=ctx.name,
            size=[ctx.width, ctx.height],
            fps=str(fps),
            frames=count,
            color=[ctx.color_range, ctx.colorspace, ctx.color_primaries, ctx.color_trc],
            audio=[],
        )
    for track in range(audio_count):
        with av.open(str(path), timeout=10) as src:
            stream = src.streams.audio[track]
            samples = 0
            # AAC mux rounding can move an isolated timestamp by one sample.
            # Require the same offsets and PCM on both sides of the comparison.
            jitter = []
            h = hashlib.sha256()
            for block in src.decode(stream):
                offset = block.pts * block.time_base * stream.rate - samples
                if offset:
                    jitter.append((samples, str(offset)))
                require(abs(offset) <= 1, f'audio clock discontinuity at sample {samples}')
                h.update(block.to_ndarray().tobytes())
                samples += block.samples
            require(samples and abs(samples - duration * stream.rate) <= 1024, 'audio end mismatch')
            metadata['audio'].append(
                dict(
                    codec=stream.codec_context.name,
                    rate=stream.rate,
                    channels=stream.channels,
                    samples=samples,
                    jitter=jitter,
                    pcm=h.hexdigest(),
                )
            )
    return metadata, float(header_delta * 1000)


def luma(frame, full=False):
    plane = frame.planes[0]
    y = np.frombuffer(plane, np.uint8).reshape(frame.height, plane.line_size)
    stride = 1 if full else 4
    return y[::stride, : frame.width : stride].astype(np.float32)


def source_pictures(segments, origin_ms, indices, fps, *, full=False):
    """Independent CPU oracle for gapless CFR base edits with recording jitter.

    Decode starting before each cut. Choose the nearest real presentation time
    once, then follow decoded order, even when the requested range is sparse.
    No FFmpeg fps filter, rate-based rounding of the source index or app imports.
    """
    pos = 0
    origin = Fraction(origin_ms, 1000)
    for clip in segments:
        first = max(0, math.ceil((Fraction(clip['timeline_in_ms'], 1000) - origin) * fps))
        stop = math.ceil((Fraction(clip['timeline_out_ms'], 1000) - origin) * fps)
        if pos == len(indices) or indices[pos] >= stop:
            continue
        require(first <= indices[pos], 'gap in source timeline')
        require(
            abs(clip['source_out_ms'] - clip['source_in_ms'] - clip['timeline_out_ms'] + clip['timeline_in_ms'])
            <= 1,
            'unsupported retiming',
        )
        with av.open(clip['source_path'], timeout=10) as src:
            stream = src.streams.video[0]
            stream.thread_type = 'AUTO'
            stream.thread_count = 5
            require(stream.average_rate == fps and src.start_time is not None, 'unsupported source')
            require(
                (stream.width, stream.height) == (1920, 1080) and stream.codec_context.format.name == 'yuv420p',
                'unsupported source format',
            )
            target = (
                Fraction(src.start_time, av.time_base)
                + origin
                + first / fps
                + Fraction(clip['source_in_ms'] - clip['timeline_in_ms'], 1000)
            )
            src.seek(math.floor(max(0, target - 2 / fps) / stream.time_base), stream=stream)
            before = None
            decoded = src.decode(stream)
            for frame in decoded:
                at = frame.pts * frame.time_base
                if at >= target:
                    break
                before = frame
            else:
                raise ValueError('cut beyond the last source frame')
            if before is not None and before.pts * before.time_base + at > 2 * target:
                decoded = chain((before, frame), decoded)
            else:
                decoded = chain((frame,), decoded)
            last = None
            for n, frame in enumerate(decoded, first):
                stamp = frame.pts * frame.time_base
                if last is not None:
                    require(abs((stamp - last) * fps - 1) <= Fraction(1, 5), 'source PTS gap')
                else:
                    require(abs(stamp - target) * fps <= Fraction(3, 5), 'unmatched first sample')
                last = stamp
                if n == indices[pos]:
                    yield (stamp, luma(frame, True)) if full else luma(frame)
                    pos += 1
                    if pos == len(indices) or indices[pos] >= stop:
                        break
            else:
                raise ValueError('source ended early')
    require(pos == len(indices), 'uncovered timeline')


def pictures(path, frames, *, full=False):
    wanted = sorted(frames)
    with av.open(str(path), timeout=10) as src:
        stream = src.streams.video[0]
        stream.thread_count = 5
        stream.thread_type = 'AUTO'
        idx = 0
        while idx < len(wanted):
            start = idx
            src.seek(int(wanted[idx] / stream.average_rate / stream.time_base), stream=stream)
            for frame in src.decode(stream):
                n = frame.pts * frame.time_base * stream.average_rate
                if n < wanted[idx]:
                    continue
                require(n == wanted[idx], f'missing decoded frame {wanted[idx]} in {path}')
                # Read the decoded luma without interpolating the temporal neighbours.
                yield luma(frame, full)
                idx += 1
                if idx == len(wanted) or wanted[idx] - n > 100:
                    break
            require(idx > start, f'failed seek at {wanted[start]}')


def review_motion(args, segments, fps, suspects):
    """Resolve compression bias using pixels which actually changed.

    A near-static background can dominate MSE even on a correctly timed
    frame. Only reconsider isolated source-clock alerts with enough motion.
    Leave all other alerts unresolved and retain the original measurements.
    """
    if not args.source_clock or args.insert or not 0 < len(suspects) <= 8:
        return []
    pairs = {i: j for i, j, *_ in suspects}
    indices = sorted(set(pairs) | set(pairs.values()))
    stream = source_pictures(segments, args.origin_ms, indices, fps, full=True)
    refs = dict(zip(indices, stream, strict=True))
    result = []
    rows = math.ceil(1080 * args.top_fraction)
    for i, candidate in zip(sorted(pairs), pictures(args.candidate, pairs, full=True), strict=True):
        j = pairs[i]
        own_pts, own = refs[i]
        other_pts, other = refs[j]
        mask = np.abs(own[:rows] - other[:rows]) >= 20
        count = int(mask.sum())
        if count < 256:
            continue
        actual = candidate[:rows][mask]
        same = np.square(own[:rows][mask] - actual)
        adjacent = np.square(other[:rows][mask] - actual)
        votes = int((same < adjacent).sum())
        result.append(
            dict(
                frame=i,
                neighbour=j,
                timestamps=[str(own_pts), str(other_pts)],
                changed=count,
                closer=votes,
                mse=[float(same.mean()), float(adjacent.mean())],
                resolved=bool(votes > 0.55 * count and 2 * same.mean() < adjacent.mean()),
            )
        )
    return result


def compare(args):
    a, reference_delta = inspect(args.reference)
    b, candidate_delta = inspect(args.candidate)
    require(a == b, (a, b))
    fps = Fraction(a['fps'])
    require(fps == 60 and a['size'] == [1920, 1080], 'expected 1080p60')
    count = a['frames']
    points = {0, count - 1, *args.seams}
    require(all(0 <= i < count for i in points), 'seam outside output')
    segments = []
    if args.project:
        segments = json.loads(args.project.read_text(encoding='utf-8-sig'))['edit_sequence']['segments']

        def grid(ms):
            return math.ceil((ms - args.origin_ms) * fps / 1000)

        stop = max(row['timeline_out_ms'] for row in segments)
        require(count == grid(args.end_ms or stop), 'unexpected project frame count')
        points.update(grid(row['timeline_in_ms']) for row in segments if 0 <= grid(row['timeline_in_ms']) < count)
    targets = {n + d for n in points for d in range(-4, 5) if 0 <= n + d < count}
    for lo, hi in args.span:
        require(0 <= lo < hi <= count, 'invalid span')
        targets.update(range(lo, hi))
    replacement = {}
    for lo, hi, origin, filename in args.insert:
        lo, hi, origin = int(lo), int(hi), int(origin)
        require(0 <= lo < hi <= count and origin <= lo, 'invalid insert')
        require(not replacement.keys() & set(range(lo, hi)), 'overlapping transition spans')
        targets.update(range(max(0, lo - 4), min(count, hi + 4)))
        replacement.update(zip(range(lo, hi), pictures(filename, range(lo - origin, hi - origin)), strict=True))
    if args.all_frames:
        targets = set(range(count))
    for lo, hi in args.exclude:
        require(0 <= lo < hi <= count, 'invalid excluded range')
        targets.difference_update(range(lo, hi))
    require(targets, 'no frames selected')
    indices = sorted({i + d for i in targets for d in (-1, 0, 1) if 0 <= i + d < count})
    if args.source_clock:
        require(args.project, '--source-clock needs --project')
        reader = source_pictures(segments, args.origin_ms, indices, fps)
    else:
        reader = pictures(args.reference, indices)
    ref = {}
    suspects = []
    low = []
    minimum = (100, None)
    pos = 0
    ambiguous = 0
    for i, candidate in zip(sorted(targets), pictures(args.candidate, targets), strict=True):
        ref = {j: pic for j, pic in ref.items() if j >= i - 1}
        while pos < len(indices) and indices[pos] <= i + 1:
            j = indices[pos]
            baseline = next(reader, None)
            require(baseline is not None, 'incomplete reference')
            ref[j] = replacement.get(j, baseline)
            pos += 1
        rows = math.ceil(candidate.shape[0] * args.top_fraction)
        errors = {j: float(np.mean((pic[:rows] - candidate[:rows]) ** 2)) for j, pic in ref.items()}
        own = errors.pop(i)
        other, adjacent = min((m, j) for j, m in errors.items()) if errors else (math.inf, None)
        psnr = round(10 * math.log10(255**2 / own), 3) if own else 100
        if psnr < minimum[0]:
            minimum = (psnr, i)
        if psnr < args.min_psnr:
            low.append(i)
        if own > max(1, other * 1.25):
            suspects.append([i, adjacent, round(own, 2), round(other, 2)])
        elif other <= max(1, own * 1.25):
            ambiguous += 1
    reviews = review_motion(args, segments, fps, suspects)
    unresolved = len(suspects) - sum(r['resolved'] for r in reviews)
    print(
        json.dumps(
            dict(
                candidate=args.candidate.name,
                reference=args.reference.name,
                metadata=a,
                header_delta_ms=[reference_delta, candidate_delta],
                source_clock=args.source_clock,
                top_fraction=args.top_fraction,
                points=sorted(points),
                excluded=args.exclude,
                checked=len(targets),
                minimum_luma_psnr=minimum,
                ambiguous=ambiguous,
                suspect_count=len(suspects),
                suspects=suspects[:60],
                low_psnr_count=len(low),
                low_psnr=low[:60],
                motion_reviews=reviews,
                unresolved=unresolved,
            )
        )
    )
    return int(bool(unresolved or low))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--project', type=Path)
    parser.add_argument('--origin-ms', type=int, default=0)
    parser.add_argument('--end-ms', type=int)
    parser.add_argument('--seams', type=int, nargs='*', default=[])
    parser.add_argument('--span', type=int, nargs=2, action='append', default=[])
    parser.add_argument('--insert', nargs=4, action='append', default=[])
    parser.add_argument(
        '--source-clock',
        action='store_true',
        help='Read ordinary pictures directly from the source edits. '
        'Reference still supplies the expected output metadata and PCM.',
    )
    parser.add_argument(
        '--exclude',
        type=int,
        nargs=2,
        action='append',
        default=[],
        help='Skip an independently verified frame interval [first,stop)',
    )
    parser.add_argument('--all-frames', action='store_true')
    parser.add_argument('--min-psnr', type=float, default=26)
    parser.add_argument(
        '--top-fraction', type=float, default=1.0, help='Compare just the top portion for text-free timing checks'
    )
    args = parser.parse_args()
    require(0 < args.top_fraction <= 1, 'invalid region')
    raise SystemExit(compare(args))
