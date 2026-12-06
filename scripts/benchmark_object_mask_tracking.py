"""Compare uncached standard SAM tracking against saved source-PTS alpha planes.

Run from the source tree to measure, using the model runtime Python. The output
holds only isolated runtime data, timings, and the generated 8-bit alpha planes.
The same saved seed, media, interval, and runtime must be used on both sides.
"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter


def boundary_fscore(a,b,tolerance=2):
    """Pixel boundary F-score. An exact inside contour, disk tolerance in output pixels."""
    from scipy.ndimage import binary_erosion,distance_transform_edt
    import numpy as np
    from PIL import Image
    box=Image.fromarray(a|b).getbbox()
    if box is None:
        return 1.
    l,t,r,u=box
    x,y = a[t:u,l:r],b[t:u,l:r]
    left,right = x ^ binary_erosion(x), y ^ binary_erosion(y)
    if not (left.any() and right.any()):
        return 0.
    p=(distance_transform_edt(~left)[right]<=tolerance).mean()
    recall=(distance_transform_edt(~right)[left]<=tolerance).mean()
    return float(2*p*recall/(p+recall)) if p+recall else 0.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('video', 'seed', 'model', 'output'):
        parser.add_argument('--'+name, required=True, type=Path)
    for name in ('anchor', 'low', 'high'):
        parser.add_argument('--'+name, required=True, type=int)
    parser.add_argument('--direction', choices=('forward', 'backward', 'both'), default='forward')
    parser.add_argument('--profile',choices=('standard','ultra','fast'),default='standard')
    parser.add_argument('--light-model',type=Path)
    parser.add_argument('--runs',type=int,choices=range(1,6),default=1)
    parser.add_argument('--compare', type=Path, help='Baseline NPZ with millisecond keys')
    args = parser.parse_args()
    root = Path.cwd()
    sys.path.insert(0, str(root))
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str((args.output/'runtime').resolve())
    from twobyteasr.test_isolation import install
    install()
    import numpy as np
    from twobyteasr.media import sam2_engine as engine
    from twobyteasr.media.smart_object_mask import VideoFrames, propagate
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    engine.model_path = lambda:args.model.resolve()
    engine.runtime_python = lambda:sys.executable
    engine.worker_script = lambda:root/'scripts/sam2_mask_worker.py'

    if args.light_model:
        engine.efficient_model_path = lambda:args.light_model.resolve()
    frames = VideoFrames(args.video, max_side=1080)
    seed_frame = frames.at(args.anchor)
    seed = np.load(args.seed, allow_pickle=False)
    if seed.dtype != np.uint8 or seed.shape != seed_frame.rgb.shape[:2]:
        parser.error('the saved uint8 seed must match the decoded frame dimensions')
    mask = ObjectMask.new(seed_frame.ms, Shape.bitmap(seed))
    import inspect
    supports_modes = 'profile' in inspect.signature(propagate).parameters
    if not supports_modes and args.profile != 'ultra':
        parser.error('use --profile ultra to measure the earlier Base+ implementation')
    mode_args = {'profile':args.profile} if supports_modes else {}
    samples = []
    try:
        if not engine.warm():
            raise RuntimeError('SAM 2.1 GPU worker unavailable')
        for _ in range(args.runs+1):
            start = perf_counter()
            # An observer without on_reuse requires actual inference on every run.
            run = propagate(frames, seed_frame.ms, mask, args.direction, args.low, args.high,
                            step=5 if args.profile=='fast' else 1, on_frame=lambda *_:True, **mode_args)
            samples.append(perf_counter()-start)
            if run.backend not in (engine.LABEL, getattr(engine, "EFFICIENT_LABEL", engine.LABEL)) or run.lost or run.cancelled or getattr(run, 'stops', ()):
                raise RuntimeError((run.backend, run.lost, getattr(run, 'stops', ())))
        planes = {str(k.ms):ObjectMask.new(k.ms,k.shape).alpha(k.ms, seed.shape[::-1], styled=False)
                  for k in run.keys}
        if not planes:
            raise ValueError('no generated keys')
        signs = {'forward':(1,), 'backward':(-1,), 'both':(-1,1)}[args.direction]
        decoded = sum(1 for sign in signs for _ in frames.walk(seed_frame.ms,sign,args.low,args.high,lambda:False,lazy=True))
        t = median(samples[1:])
        data = dict(profile=args.profile,backend=run.backend,anchor_ms=seed_frame.ms, low=args.low, high=args.high, direction=args.direction,
                    decoder_frames=decoded, keys=len(planes), warmup_seconds=samples[0],
                    seconds=samples[1:], median_seconds=t, source_fps=decoded/t, key_fps=len(planes)/t)
        if args.compare:
            with np.load(args.compare, allow_pickle=False) as base:
                if set(base.files) != set(planes):
                    raise ValueError('key timestamps differ')
                ious, edges, changed, changed_soft = [], [], 0, 0
                for stamp, alpha in planes.items():
                    old = base[stamp]
                    if old.shape != alpha.shape:
                        raise ValueError('alpha dimensions differ')
                    left, right = old >= 128, alpha >= 128
                    union = (left | right).sum()
                    ious.append(float((left & right).sum()/union) if union else 1.)
                    edges.append(boundary_fscore(left,right))
                    changed += int((left ^ right).sum())
                    changed_soft += int((old != alpha).sum())
                data.update(mean_iou=float(np.mean(ious)),min_iou=min(ious),worst_ms=int(list(planes)[np.argmin(ious)]),
                            mean_boundary_f_2px=float(np.mean(edges)), changed_binary_pixels=changed, changed_alpha_pixels=changed_soft)
        np.savez_compressed(args.output/'masks.npz', **planes)
        (args.output/'timing.json').write_text(json.dumps(data,indent=2),encoding='utf8')
        print(json.dumps(data))
    finally:
        engine.shutdown()


if __name__ == '__main__':
    main()

