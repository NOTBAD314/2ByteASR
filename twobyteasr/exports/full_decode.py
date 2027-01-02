"""Decode every picture and every sound of a finished film, in sections that run side by side.

One decoder walks through a film from front to back and leaves most of a large processor idle. A section begins
at a keyframe and ends before the next section's keyframe, so every packet of the file is decoded exactly once
and every section must give as many pictures as it has packets.

Only a clean result counts. Anything else (another container, pictures that lean on the group before, damage)
is left to the caller's single pass, which alone says that a film is broken.
"""
from fractions import Fraction
import os
import time

SHORTEST = 600          # pictures a section needs before another decoder pays for itself


def sections(entries, workers, shortest=SHORTEST):
    """[(first packet, end packet), ...] in decode order; every section begins at a keyframe."""
    keys = [i for i, entry in enumerate(entries) if entry.is_keyframe]
    if not keys or keys[0] != 0:
        return []
    count = min(workers, max(1, len(entries)//shortest))
    from bisect import bisect_left
    edges = [0]
    for part in range(1, count):
        wanted = len(entries)*part//count
        at = bisect_left(keys, wanted)
        near = min((keys[i] for i in (at-1, at) if 0 <= i < len(keys)), key=lambda key: abs(key-wanted))
        if near > edges[-1]:
            edges.append(near)
    return list(zip(edges, [*edges[1:], len(entries)]))


class NeedsOnePass(Exception):
    """The sections do not add up to the film."""


def _video_section(path, first, end, stamps, threads, check):
    """Number of pictures packets ``first`` to ``end`` give, and the presentation times they span."""
    import av
    with av.open(str(path), timeout=30) as mux:
        stream = mux.streams.video[0]
        codec = stream.codec_context
        codec.options = {'err_detect': 'explode'}
        codec.thread_count, codec.thread_type = threads, 'AUTO'
        if first:
            # The index counts decode times. Asking for the exact one can land a group early when pictures are
            # reordered; the packets in front of the section are then read and not decoded.
            mux.seek(stamps[0], stream=stream, backward=True)
        frames, shown, last = 0, None, None
        packets = 0

        def take(found):
            nonlocal frames, shown, last
            for frame in found:
                if frame.is_corrupt or frame.pts is None:
                    raise NeedsOnePass('damaged picture or time stamp')
                if last is not None and frame.pts <= last:
                    raise NeedsOnePass('pictures out of order')
                shown = frame.pts if shown is None else shown
                last = frame.pts
                frames += 1
        for packet in mux.demux(stream):
            check()
            if not packet.size:
                continue
            if packet.dts is None or packet.dts < stamps[0]:
                continue
            if packets == end-first:
                break
            if packet.is_corrupt:
                raise NeedsOnePass('damaged packet')
            if packet.dts != stamps[packets] or not packets and not packet.is_keyframe:
                raise NeedsOnePass('the packets are not those of the index')
            packets += 1
            take(codec.decode(packet))
        take(codec.decode(None))
        if packets != end-first:
            raise NeedsOnePass(f'{packets} of {end-first} packets')
        return frames, shown, last


def _sound(path, index, check):
    import av
    with av.open(str(path), timeout=30) as mux:
        stream = mux.streams[index]
        stream.codec_context.options = {'err_detect': 'explode'}
        samples = 0
        for packet in mux.demux(stream):
            check()
            if packet.is_corrupt:
                raise NeedsOnePass('damaged sound packet')
            for frame in packet.decode():
                if frame.is_corrupt or frame.pts is None:
                    raise NeedsOnePass('damaged sound')
                samples += frame.samples
        if stream.duration and not samples:
            raise NeedsOnePass('no sound')
        return samples


def decode_everything(path, *, cancelled=None, timeout=30, workers=None, shortest=SHORTEST):
    """{'frames', 'sections', 'samples'}, or None when the caller has to decode the film in one pass."""
    if path.suffix.lower() not in {'.mp4', '.mov'}:
        return None
    try:
        import av
    except ImportError:
        return None
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from .export_validation import _check_cancelled
    cores = os.cpu_count() or 2
    try:
        with av.open(str(path), timeout=30) as mux:
            if len(mux.streams.video) != 1 or any(s.type not in {'video', 'audio'} for s in mux.streams):
                return None
            video = mux.streams.video[0]
            entries = video.index_entries
            if not video.frames or len(entries) != video.frames:
                return None
            pixels = (video.codec_context.width or 1920)*(video.codec_context.height or 1080)
            # Sections with one thread each beat one decoder with many. Every one keeps its own reference
            # pictures, so there are fewer of them for 4K and only one for 8K.
            most = workers or max(1, min(8, cores, 4*3840*2160//max(1, pixels)))
            cuts = sections(entries, most, shortest)
            if len(cuts) < 2:
                return None
            stamps = [[entries[i].timestamp for i in range(a, b)] for a, b in cuts]
            sounds = [s.index for s in mux.streams.audio]
            base, total = video.time_base, len(entries)
    except (av.FFmpegError, AttributeError):
        return None             # the single pass tells what is wrong
    stop, deadline = Event(), time.monotonic() + timeout

    def check():
        _check_cancelled(cancelled)
        if stop.is_set():
            raise InterruptedError('another section ended the check')
        if time.monotonic() > deadline:
            raise RuntimeError('导出成片检查超时')

    def guarded(work, *arguments):
        try:
            return work(*arguments, check)
        except av.FFmpegError as error:
            stop.set()
            raise NeedsOnePass(str(error)) from error
        except BaseException:
            stop.set()
            raise
    threads = max(1, min(16, -(-cores//len(cuts))))
    with ThreadPoolExecutor(len(cuts)+len(sounds), thread_name_prefix='export-full-check') as pool:
        pictures = [pool.submit(guarded, _video_section, path, a, b, row, threads) for (a, b), row in zip(cuts, stamps)]
        heard = [pool.submit(guarded, _sound, path, index) for index in sounds]
        errors = [job.exception() for job in [*pictures, *heard]]
    _check_cancelled(cancelled)
    if any(isinstance(error, NeedsOnePass) for error in errors):
        return None
    if any(errors):
        raise next((e for e in errors if e is not None and not isinstance(e, InterruptedError)), next(filter(None, errors)))
    rows = [job.result() for job in pictures]
    for (a, b), (frames, *_) in zip(cuts, rows):
        if frames != b-a:
            return None         # pictures that lean on the group before; one pass counts them right
    if any(left[2] >= right[1] for left, right in zip(rows, rows[1:])):
        return None
    return dict(frames=total, samples=[job.result() for job in heard], threads=threads, sections=[
        dict(first_packet=a, decoded_video_frames=frames, start_seconds=float(Fraction(shown)*base), last_seconds=float(Fraction(last)*base))
        for (a, b), (frames, shown, last) in zip(cuts, rows)])
