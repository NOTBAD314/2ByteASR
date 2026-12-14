"""bunny.psd: the app's own layered mascot (assets/mascot/bunny, rig.json) as a PSD a drawing program would save.

    python -X utf8 scripts/puppet_samples/bunny_psd.py <folder>
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from psd_writer import write_psd  # noqa: E402

FOLDER = HERE.parents[1]/'assets/mascot/bunny'


def write(folder):
    rig, scale = json.loads((FOLDER/'rig.json').read_text(encoding='utf-8')), 2
    layers = []
    for layer in rig['layers']:
        if layer['name'] in ('17钥匙', '反光2'):
            continue                            # the key ring: not part of her
        image = Image.open(FOLDER/layer['img']).convert('RGBA')
        image = image.resize([side*scale for side in image.size], Image.Resampling.LANCZOS)
        box = image.getbbox()
        rgba = np.asarray(image.crop(box))
        layers.append(dict(name=layer['name'], rgba=rgba, x=box[0]+round(scale*layer['shift'][0]), y=box[1]+round(scale*layer['shift'][1]),
                           clipped=layer['mask'] is not None, visible=layer['role'] not in ('mouthOpen', 'blink')))
    write_psd(Path(folder)/'bunny.psd', [side*scale for side in rig['canvas']], layers)


if __name__ == '__main__':
    write(sys.argv[1])
