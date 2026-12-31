"""Lossless timeline copy for transport recordings whose packet clocks restart."""
import hashlib
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from ..system.cache_identity import file_revision
from ..system.cache_receipt import read_receipt, write_receipt


def _packets(container, cancelled, report=None):
    for index, packet in enumerate(container.demux()):
        if cancelled and cancelled():
            raise InterruptedError('素材准备已取消')
        if report is not None:
            report(packet.pos)
        if packet.stream.type in ('video', 'audio', 'subtitle') and packet.dts is not None:
            yield index, packet.stream.index, packet


def _scan_joins(container, cancelled, report=None):
    """Return per-stream packet boundaries only when the main clocks agree."""
    primary = {s.index for s in container.streams if s.type in ('video', 'audio')}
    jumps = {stream: [] for stream in primary}
    previous, spans = {}, {}
    for index, stream, packet in _packets(container, cancelled, report):
        if stream not in primary:
            continue
        dts = packet.dts
        last = previous.get(stream, dts)
        previous[stream] = dts
        if dts < last:
            if (last - dts) * packet.time_base < .5:
                # A local overlap (or an ambiguous file). Keep the source clocks.
                return None
            jumps[stream].append((index, last * packet.time_base, dts * packet.time_base))
        pts = packet.pts if packet.pts is not None else dts
        end = pts + max(1, packet.duration or 0)
        span = spans.setdefault((len(jumps[stream]), stream), [pts, end, packet.time_base])
        span[0] = min(span[0], pts)
        span[1] = max(span[1], end)
    counts = {len(events) for events in jumps.values()}
    if len(counts) != 1 or 0 in counts:
        return None
    # Do not match two independent jumps just because they have the same
    # ordinal. Both sides of the jump and the place in packet order must agree.
    for join in zip(*jumps.values()):
        for values, limit in zip(zip(*join), (128, .5, .5)):
            if max(values) - min(values) > limit:
                return None
    cuts = {stream: [item[0] for item in events] for stream, events in jumps.items()}
    return cuts, spans


def continuous_source(source: Path, cache: Path, cancelled=None, progress=None):
    """Rebase each segment's streams by one shared offset; keep PTS-DTS and A/V offsets."""
    import av
    def identity():
        info = source.stat()
        return str(source), info.st_size, info.st_mtime_ns, file_revision(source)
    original = identity()
    def phase_meter(phase):
        # A growing capture need not ever reach EOF. Check during the scan as
        # well as before publication. Throttle filesystem calls and UI signals.
        last_check, last_percent = time.monotonic(), -1
        if progress:
            progress(phase, 0)
        def report(position):
            nonlocal last_check, last_percent
            now = time.monotonic()
            if now - last_check < .2 and (position or 0) < original[1]:
                return
            last_check = now
            if identity() != original:
                raise OSError('准备期间素材发生变化')
            if position is not None and position >= 0 and original[1]:
                percent = min(99, int(100 * position / original[1]))
                if progress and percent > last_percent:
                    last_percent = percent
                    progress(phase, percent)
        return report
    key = hashlib.sha256(json.dumps(('shared-ts-clock-v3', original)).encode()).hexdigest()[:24]
    folder = cache / key[:2] / key
    target, marker = folder / 'continuous.ts', folder / 'ready.json'
    known = read_receipt(marker, 'ts-3')
    if known.get('key') == key:
        try:
            if known.get('plain') is True:
                return source
            if known.get('copy') == file_revision(target) and identity() == original:
                return target
        except OSError:
            pass
    folder.mkdir(parents=True, exist_ok=True)
    with av.open(str(source)) as media:
        plan = _scan_joins(media, cancelled, phase_meter("scan"))
    if identity() != original:
        raise OSError('扫描期间素材发生变化')
    if progress:
        progress("scan", 100)
    if cancelled and cancelled():
        raise InterruptedError('素材准备已取消')
    if plan is None:
        write_receipt(marker, 'ts-3', dict(key=key, plain=True))
        return source
    cuts, spans = plan
    from bisect import bisect_right
    # Sparse subtitle packets may have no clock observation at a cut.
    common_cuts = [min(indices) for indices in zip(*cuts.values())]
    # DTS alone can miss the final displayed B pictures by several frame
    # intervals. Use presentation extents across all streams for each join.
    offsets, end = [], 0
    for epoch in range(1 + max(epoch for epoch, _ in spans)):
        limits = [span for (part, _), span in spans.items() if part == epoch]
        start = min(low * base for low, _, base in limits)
        stop = max(high * base for _, high, base in limits)
        offsets.append(end - start)
        end += stop - start
    from .indexed_media import IndexedMediaCache
    IndexedMediaCache._check_space(source, folder)
    with TemporaryDirectory(dir=folder) as work:
        pending = Path(work) / 'continuous.ts'
        with av.open(str(source)) as src, av.open(str(pending), 'w', format='mpegts') as dst:
            streams = {s.index: dst.add_stream_from_template(s) for s in src.streams
                       if s.type in ('video','audio','subtitle')}
            for index, stream, pkt in _packets(src, cancelled, phase_meter("remux")):
                epoch = bisect_right(cuts.get(stream, common_cuts), index)
                shift = round(offsets[epoch] / pkt.time_base)
                pkt.dts += shift
                if pkt.pts is not None:
                    pkt.pts += shift
                pkt.stream = streams[stream]
                dst.mux(pkt)
        if identity() != original:
            raise OSError('重封装期间素材发生变化')
        if cancelled and cancelled():
            raise InterruptedError('素材准备已取消')
        os.replace(pending, target)
        if identity() != original:
            raise OSError('重封装期间素材发生变化')
        write_receipt(marker, 'ts-3', dict(key=key, copy=file_revision(target)))
    if progress:
        progress("remux", 100)
    return target
