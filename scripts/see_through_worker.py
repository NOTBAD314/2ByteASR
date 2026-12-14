"""Split one character picture into layers with See-through (shitagaki-lab, SIGGRAPH 2026), hidden parts drawn in.

Run by the app (``twobyteasr.puppet.see_through.split``) with the See-through runtime's Python, on the user's click,
2026-12-13. See-through's own code (Apache-2.0, pinned commit) and its two models (OpenRAIL++, pinned commits) are files
the user downloaded; this script only drives them:

    --code       See-through's source folder (the one holding ``common/``)
    --layerdiff  the LayerDiff 3D model folder        --marigold  the depth model folder
    --picture    an RGBA PNG                          --out       an empty folder for the result

The picture is made square here (transparent margins) so that See-through's frame is the picture scaled, nothing more.
Prints ``progress <share 0..1> <stage>`` while it works and writes ``<out>/result.json``:
``{"side": <square side>, "frame": <See-through's side>, "pad": [x, y], "parts": [{"tag", "file", "box": [x0, y0, x1,
y1] in the frame, "depth"}]}``; larger depth is farther back. Exits non-zero with the reason on stderr when it fails.

``--self-test`` (the runtime installer, 2026-12-14): imports what this script needs, asks torch for the graphics card
and prints one JSON line ``{"ready", "torch", "cuda", "card", "diffusers", "transformers"}``.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
from pathlib import Path

STAGES = (('load', .0, .12), ('layers', .12, .62), ('depth-load', .62, .7), ('depth', .7, .9), ('parts', .9, 1.))
# What See-through holds on the card, measured on a 16 GB RTX 5070 Ti (2026-12-14): 14.4 GB at 1280, 12.9 GB at 1024,
# 8.8 GB at 1024 with its layers swapped in and out (2.4 s a step without, 5.7 s with). Short of that, Windows moves part
# of it to the computer's memory and a step takes minutes. Browsers and the desktop held 2.7-5 GB of that card and their
# share comes and goes: at 1024 without swapping, 14.7 GB free at the start, the run went from 2.4 s a step to minutes
# halfway. So each needs room to spare, and a 16 GB card swaps: (resolution, swap, GB free at the start).
# 2026-12-14 afternoon: torch said 14.7 GB free while the card already held 5.5 GB that torch does not count (on that
# computer the card is shared with another system; browsers and the desktop are the same kind of user); at 1024 with
# swapping a step went from 5 s to minutes at 53 %. So "free" is the smaller of torch's figure and the driver's own
# (``nvidia-smi``: total less used), and short of room for 1024 it draws at 768.
FITS = ((1280, False, 19.), (1024, False, 16.5), (1024, True, 12.5), (768, True, 0.))


def say(share, stage):
    print(f'progress {share:.3f} {stage}', flush=True)


class Bar:
    """What See-through's pipelines take for a progress bar: its steps go into the stage's share."""
    started = 0

    def __init__(self, stage, total):
        Bar.started += 1
        self.stage, self.total, self.done = stage, max(1, int(total or 1)), 0
        low, high = next((low, high) for name, low, high in STAGES if name == stage)
        if stage == 'layers':           # LayerDiff 3D runs twice: the body, then the head
            middle = (low + high) / 2
            low, high = (low, middle) if Bar.started % 2 else (middle, high)
        self.low, self.high = low, high

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def update(self, count=1):
        self.done = min(self.total, self.done + count)
        say(self.low + (self.high - self.low) * self.done / self.total, self.stage)

    def close(self):
        pass


def driver_free(listing, uuid=''):
    """Bytes free on the card by ``nvidia-smi --query-gpu=uuid,memory.total,memory.used --format=csv,noheader,nounits``
    (``listing``), the card whose UUID torch gave; the only card when there is one; None when it cannot tell."""
    cards = []
    for line in (listing or '').splitlines():
        fields = [field.strip() for field in line.split(',')]
        if len(fields) == 3 and fields[1].isdigit() and fields[2].isdigit():
            cards.append((fields[0].lower().removeprefix('gpu-'), int(fields[1]), int(fields[2])))
    wanted = str(uuid or '').lower().removeprefix('gpu-')
    chosen = [card for card in cards if wanted and card[0] == wanted] or (cards if len(cards) == 1 else [])
    return max(0, chosen[0][1] - chosen[0][2]) * 2**20 if chosen else None


def card_free(torch):
    """Bytes free on CUDA card 0: the smaller of torch's figure and the driver's; torch's alone if nvidia-smi fails."""
    import subprocess
    free, _total = torch.cuda.mem_get_info()
    try:
        listing = subprocess.run(['nvidia-smi', '--query-gpu=uuid,memory.total,memory.used', '--format=csv,noheader,nounits'],
                                 capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
        seen = driver_free(listing, getattr(torch.cuda.get_device_properties(0), 'uuid', ''))
    except (OSError, subprocess.SubprocessError, RuntimeError):
        seen = None
    return free if seen is None else min(free, seen)


def fitted(free_gb, resolution=0, offload='auto'):
    """(resolution, swap layers in and out) for ``free_gb`` GB free on the card; a resolution or offload given wins."""
    for side, swap, needs in FITS:
        if free_gb >= needs and resolution in (0, side) and offload in ('auto', 'yes' if swap else 'no'):
            return side, swap
    return resolution or 1024, offload in ('auto', 'yes')


def loads_as(dtype, kinds):
    """Each kind's ``from_pretrained`` loads as ``dtype`` unless told otherwise. See-through loads its models as float32
    and only then makes them bfloat16 on the card: its UNet, 4 billion weights kept as bfloat16 (8 GB), is 16 GB as
    float32, and on a 16 GB computer the worker died loading it (access violation, nothing on stderr; 2026-12-13).
    Loaded as bfloat16 from the start the same weights reach the card, with 9 GB of memory at most."""
    for kind in kinds:
        load = kind.from_pretrained.__func__

        def from_pretrained(cls, *args, _load=load, **kwargs):
            kwargs.setdefault('torch_dtype', dtype)
            return _load(cls, *args, **kwargs)
        kind.from_pretrained = classmethod(from_pretrained)


CARD_CHECK = 'self-test: torch imported, asking it for the card'


def self_test():
    """For the runtime installer: torch sees the card, and the packages this script reaches import. One JSON line."""
    import importlib
    import torch
    # The card first: a CUDA driver that cannot start kills the process inside this call with nothing on stderr (and
    # ``import diffusers`` asks torch for the card too, 2026-12-14); this line tells the installer where it died.
    print(CARD_CHECK, file=sys.stderr, flush=True)
    cuda = bool(torch.cuda.is_available())
    for name in ('numpy', 'cv2', 'PIL', 'scipy', 'einops', 'kornia', 'accelerate', 'safetensors', 'psd_tools',
                 'pycocotools', 'matplotlib', 'transformers'):
        importlib.import_module(name)
    import diffusers
    import transformers
    diffusers.ModelMixin, diffusers.DiffusionPipeline  # noqa: B018 - diffusers loads lazily; this loads what main uses
    print(json.dumps(dict(ready=True, torch=torch.__version__, cuda=cuda, card=torch.cuda.get_device_name(0) if cuda else '',
                          diffusers=diffusers.__version__, transformers=transformers.__version__)), flush=True)
    return 0


def main(argv=None):
    if '--self-test' in (sys.argv[1:] if argv is None else argv):
        return self_test()
    parser = argparse.ArgumentParser()
    for name in ('--code', '--layerdiff', '--marigold', '--picture', '--out'):
        parser.add_argument(name, required=True)
    parser.add_argument('--resolution', type=int, default=0, help='0: by the free memory on the card (FITS)')
    parser.add_argument('--steps', type=int, default=30)
    parser.add_argument('--offload', choices=('auto', 'yes', 'no'), default='auto')
    arguments = parser.parse_args(argv)
    out = Path(arguments.out)
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(arguments.code) / 'common'))
    say(0., 'load')

    import numpy as np
    import torch
    from PIL import Image
    if not torch.cuda.is_available():
        print('no CUDA device', file=sys.stderr)
        return 3
    free = card_free(torch)
    resolution, offload = fitted(free / 2**30, arguments.resolution, arguments.offload)
    print(f'card: {free / 2**30:.1f} GB free, resolution {resolution}, swap {offload}', file=sys.stderr, flush=True)

    import diffusers
    loads_as(torch.bfloat16, (diffusers.ModelMixin, diffusers.DiffusionPipeline))
    stage = {'name': 'layers'}
    diffusers.DiffusionPipeline.progress_bar = lambda _self, iterable=None, total=None: Bar(stage['name'], total)
    from utils import inference_utils
    from utils.inference_utils import apply_layerdiff, apply_marigold, further_extr
    from utils.torch_utils import seed_everything

    picture = Image.open(arguments.picture).convert('RGBA')
    side = max(picture.size)
    pad = ((side - picture.width) // 2, (side - picture.height) // 2)
    square = Image.new('RGBA', (side, side))
    square.paste(picture, pad)
    source = out / 'picture.png'
    square.save(source)

    seed_everything(42)
    apply_layerdiff(str(source), arguments.layerdiff, save_dir=str(out), seed=42, resolution=resolution,
                    disable_progressbar=False, num_inference_steps=arguments.steps, group_offload=offload)
    inference_utils.layerdiff_pipeline = None       # the depth model gets the card to itself
    gc.collect()
    torch.cuda.empty_cache()
    say(STAGES[2][1], 'depth-load')
    stage['name'] = 'depth'
    apply_marigold(str(source), arguments.marigold, save_dir=str(out), seed=42, disable_progressbar=False, resolution=768,
                   num_inference_steps=-1, group_offload=offload)
    inference_utils.marigold_pipeline = None
    gc.collect()
    torch.cuda.empty_cache()
    say(STAGES[4][1], 'parts')
    saved = out / 'picture'
    further_extr(str(saved), rotate=False, save_to_psd=False, tblr_split=True)
    info = json.loads((saved / 'optimized' / 'info.json').read_text(encoding='utf-8'))
    parts = []
    for tag, part in info['parts'].items():
        file = saved / 'optimized' / f'{tag}.png'
        if not file.is_file():
            continue
        alpha = np.asarray(Image.open(file).convert('RGBA'))[..., 3]
        if not np.any(alpha > 8):
            continue
        parts.append(dict(tag=tag, file=str(file), box=[int(value) for value in part['xyxy']],
                          depth=float(part.get('depth_median', 1.))))
    frame = int(info['frame_size'][0])
    (out / 'result.json').write_text(json.dumps(dict(side=side, frame=frame, pad=list(pad), parts=parts)),
                                     encoding='utf-8')
    say(1., 'parts')
    return 0


if __name__ == '__main__':
    os.environ.setdefault('HF_HUB_OFFLINE', '1')        # the models are folders on disk; nothing is fetched
    os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
    raise SystemExit(main())
