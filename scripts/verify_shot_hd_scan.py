"""Compare independent cold scans with identical frame, cut, black and flash results."""
from pathlib import Path
import argparse
import json
import os
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(source, folder, original):
    from contextlib import nullcontext
    from twobyteasr.media import shot_detection as shots
    from unittest.mock import patch
    import av

    with av.open(str(source)) as media:
        stream = media.streams.video[0]
        workers = shots._decode_threads(stream)
        if stream.codec_context.name != 'h264' or (stream.width, stream.height) != (1920, 1080):
            raise ValueError("This benchmark requires an H.264 1080p recording.")
    old = 4 if original else max(1, min(28, (os.cpu_count() or 6) - 2))
    report = {}
    reference = None
    for name, count in [('reference', old), ('deep', workers)]:
        cache = folder / name
        ratios = []
        override = patch.object(shots, '_decode_threads', return_value=count) if name == 'reference' else nullcontext()
        with override:
            start = time.perf_counter()
            result = shots.scan_source(source, cache_root=cache, progress=ratios.append)
            elapsed = time.perf_counter() - start
        assert not result.cache_hit and ratios == sorted(ratios) and ratios[-1] == 1
        if reference is not None:
            assert result.pts_ms == reference.pts_ms and result.events == reference.events
        reference = result
        report[name] = dict(workers=count, seconds=elapsed, frames=len(result.pts_ms)-1,
                            events=len(result.events), progress_calls=len(ratios))
        print(name, report[name], flush=True)
    assert shots.scan_source(source, cache_root=cache).cache_hit
    start = time.perf_counter()
    try:
        shots.scan_source(source, cache_root=folder/'stop', cancelled=lambda: time.perf_counter()-start > .25)
    except InterruptedError:
        report['cancel_seconds'] = time.perf_counter()-start
        assert not list((folder/'stop').rglob('*.pts'))
    else:
        raise AssertionError('Cancellation failed')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('--four-threads', action='store_true', help='use the original decoder concurrency')
    args = parser.parse_args()
    (ROOT/'tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as scratch:
        os.environ['2BYTEASR_USER_DATA_ROOT'] = os.environ['LOCALAPPDATA'] = scratch
        verify(args.source, Path(scratch), args.four_threads)
