"""Find a drawn character's joints with DWPose (ONNX), in the RapidOCR runtime's Python.

Started by ``twobyteasr.puppet.ai_pose.joints``; never runs in the app's own process, which carries no ONNX Runtime.
The model is ``dw-ll_ucoco_384.onnx`` (RTMPose with DWPose's training, Apache-2.0): one person cut out of the picture,
288 x 384, gives 133 points (17 of the body, 6 of the feet, 68 of the face, 21 of each hand) as SimCC, one row of
numbers across and one down for each point, twice as fine as the input's pixels; the place of the largest number is
the point, the smaller of the two largest numbers how sure it is.

usage: python -I -X utf8 -B scripts/puppet_pose_worker.py --request request.json
request: {"model": ..., "picture": RGB file, "box": [left, top, right, bottom] of the person, "reply": file to write}
reply: {"points": [[x, y, score] x 133]} in the picture's pixels; without a reply the last line printed says why.
"""
from __future__ import annotations

import json
import os
import sys

WIDE, HIGH = 288, 384
SPLIT = 2.                                  # numbers of a SimCC row per input pixel
ROOM = 1.25                                 # the person's box grown, as the model was trained
MEAN, SPREAD = (123.675, 116.28, 103.53), (58.395, 57.12, 57.375)


def window(box):
    """(left, top, width, height) of the part of the picture the model sees: the box grown, in the input's shape."""
    left, top, right, bottom = (float(value) for value in box)
    wide, high = (right-left)*ROOM, (bottom-top)*ROOM
    wide, high = max(wide, high*WIDE/HIGH), max(high, wide*HIGH/WIDE)
    return (left+right-wide)/2, (top+bottom-high)/2, wide, high


def prepared(image, seen):
    """The model's input from a Pillow RGB image."""
    import numpy as np
    from PIL import Image
    left, top, wide, high = seen
    share = wide/WIDE
    cut = image.transform((WIDE, HIGH), Image.Transform.AFFINE, (share, 0, left, 0, high/HIGH, top),
                          Image.Resampling.BILINEAR, fillcolor=(128, 128, 128)) if share <= 1 else None
    if cut is None:                         # a large picture is averaged down, not skipped through
        cut = image.transform((WIDE*2, HIGH*2), Image.Transform.AFFINE, (wide/WIDE/2, 0, left, 0, high/HIGH/2, top),
                              Image.Resampling.BICUBIC, fillcolor=(128, 128, 128)) if share <= 2 else _reduced(image, seen)
        cut = cut.resize((WIDE, HIGH), Image.Resampling.BOX)
    pixels = (np.asarray(cut, dtype=np.float32)-np.float32(MEAN))/np.float32(SPREAD)
    return pixels.transpose(2, 0, 1)[None].astype(np.float32)


def _reduced(image, seen):
    from PIL import Image
    left, top, wide, high = seen
    sheet = Image.new('RGB', (max(1, round(wide)), max(1, round(high))), (128, 128, 128))
    sheet.paste(image, (round(-left), round(-top)))
    return sheet.resize((WIDE*2, HIGH*2), Image.Resampling.BOX)


def decoded(across, down, seen):
    """The points in the picture from the model's two outputs, (points, numbers) each, or (1, points, numbers)."""
    import numpy as np
    across, down = (np.asarray(rows, dtype=np.float32).reshape(-1, np.shape(rows)[-1]) for rows in (across, down))
    left, top, wide, high = seen
    x, y = across.argmax(axis=1), down.argmax(axis=1)
    score = np.minimum(across.max(axis=1), down.max(axis=1))
    return [[float(left+x[i]/SPLIT*wide/WIDE), float(top+y[i]/SPLIT*high/HIGH), float(max(0., score[i]))]
            for i in range(len(x))]


def main():
    arguments = sys.argv[1:]
    with open(arguments[arguments.index('--request')+1], encoding='utf-8') as file:
        request = json.load(file)
    import onnxruntime
    from PIL import Image
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 2)-2))
    session = onnxruntime.InferenceSession(request['model'], options, providers=['CPUExecutionProvider'])
    with Image.open(request['picture']) as picture:
        image = picture.convert('RGB')
    seen = window(request['box'])
    rows = session.run(None, {session.get_inputs()[0].name: prepared(image, seen)})
    across, down = sorted(rows[:2], key=lambda row: row.shape[-1])      # 576 numbers across, 768 down
    with open(request['reply'], 'w', encoding='utf-8') as file:
        json.dump({'points': decoded(across, down, seen)}, file)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
