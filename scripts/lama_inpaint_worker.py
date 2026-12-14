"""Erase boxes of pictures with LaMa (ONNX), in the RapidOCR runtime's Python (2026-12-09).

Never runs in the app's own process: the app does not carry ONNX Runtime. The model is the
big-lama ONNX export with a fixed 512 x 512 input (image 0..1 RGB, mask 1 = erase); it is loaded
once per request, which may hold many pictures (loading takes 4-15 s, one square 1-3 s).
Nearby boxes are erased together: their area is cut out as a square (at least twice its size, so
LaMa sees the background), scaled to 512, erased, scaled back and pasted in. An area longer than
0.7 of the square a frame allows (a line wider than the frame is tall) is cut into pieces along
its length, each with its own square, erased one after another. The hole is the area grown by
``grow`` x the line height, so outlines and drop shadows go too (they reach well past the box OCR
gives); the paste fades out over ``feather`` x the line height outside the hole, so every pixel
inside it is LaMa's and pixels far from the words are the picture's own.

usage: python -I -X utf8 -B scripts/lama_inpaint_worker.py --request request.json
request: {"model": ..., "jobs": [{"picture": ..., "output": ..., "boxes": [[x, y, w, h] fractions]}],
          "side": 512, "grow": 0.3, "feather": 0.15}
A job may have "mask", the path of a picture of the same size (white: erase), in place of "boxes": the whole picture is
then scaled into one square and only what the mask covers is replaced (the hidden parts of a puppet's layers).
prints one JSON line per finished picture, {"done": n, "of": total}, then {"ok": true, "regions": n}
or {"error": ...}
"""
from __future__ import annotations

import json
import math
import os
import sys

REACH = .7      # the longest piece one square erases, as a share of the square


def regions(boxes, width, height, side):
    """Squares (left, top, size, piece, line) in pixels: ``piece`` (left, top, right, bottom) is the
    part of a group of nearby boxes this square erases, ``line`` the tallest box's height in it."""
    rects = []
    for x, y, w, h in boxes:
        left, top = x*width, y*height
        rects.append([left, top, left + w*width, top + h*height, h*height])
    merged = []
    for rect in sorted(rects):
        for other in merged:
            pad = max(rect[3]-rect[1], other[3]-other[1])
            if rect[0] <= other[2] + pad and rect[2] >= other[0] - pad and rect[1] <= other[3] + pad and rect[3] >= other[1] - pad:
                other[:] = [min(rect[0], other[0]), min(rect[1], other[1]), max(rect[2], other[2]), max(rect[3], other[3]),
                            max(rect[4], other[4])]
                break
        else:
            merged.append(list(rect))
    limit = min(width, height) if min(width, height) >= side // 2 else max(width, height)
    squares = []
    for left, top, right, bottom, line in merged:
        across = max(1, math.ceil((right - left) / (REACH*limit)))
        down = max(1, math.ceil((bottom - top) / (REACH*limit)))
        for i in range(across):
            for j in range(down):
                piece = (left + (right-left)*i/across, top + (bottom-top)*j/down,
                         left + (right-left)*(i+1)/across, top + (bottom-top)*(j+1)/down)
                size = int(min(limit, max(side // 2, 2.2*max(piece[2]-piece[0], piece[3]-piece[1]))))
                cx, cy = (piece[0]+piece[2])/2, (piece[1]+piece[3])/2
                x0 = int(max(0, min(width - size, cx - size/2)))
                y0 = int(max(0, min(height - size, cy - size/2)))
                squares.append((x0, y0, size, piece, line))
    return squares


def erase(session, picture, boxes, side, grow_share=.3, feather_share=.15):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    image = picture.convert('RGB')
    width, height = image.size
    names = [item.name for item in session.get_inputs()]
    mask_name = next((name for name in names if 'mask' in name.lower()), names[-1])
    image_name = next(name for name in names if name != mask_name)
    count = 0
    grown = []
    for x, y, w, h in boxes:
        margin = max(2, round(h*height*grow_share))
        grown.append((x*width - margin, y*height - margin, (x+w)*width + margin, (y+h)*height + margin))
    for x0, y0, size, (left, top, right, bottom), line in regions(boxes, width, height, side):
        crop = image.crop((x0, y0, x0 + size, y0 + size))
        grow, fade = max(2, round(line*grow_share)), max(1, round(line*feather_share))
        hole = (left - x0 - grow, top - y0 - grow, right - x0 + grow, bottom - y0 + grow)
        # Every box in the square is a hole, not only this piece: LaMa copies whatever texture it
        # sees, and the rest of a long line beside the piece came back as ghost strokes
        # (measured with the real model, 2026-12-09). Only the piece is pasted back.
        mask = Image.new('L', crop.size, 0)
        draw = ImageDraw.Draw(mask)
        draw.rectangle(hole, fill=255)
        for a, b, c, d in grown:
            if a < x0 + size and c > x0 and b < y0 + size and d > y0:
                draw.rectangle((a - x0, b - y0, c - x0, d - y0), fill=255)
        small = np.asarray(crop.resize((side, side), Image.Resampling.BICUBIC), dtype=np.float32) / 255.
        holes = (np.asarray(mask.resize((side, side), Image.Resampling.NEAREST), dtype=np.float32) > 127).astype(np.float32)
        small = small * (1. - holes[..., None])          # what the model sees of the hole: nothing
        result = session.run(None, {image_name: small.transpose(2, 0, 1)[None], mask_name: holes[None, None]})[0][0]
        result = result.transpose(1, 2, 0)
        if float(result.max()) <= 1.5:
            result = result * 255.
        cleaned = Image.fromarray(np.clip(result, 0, 255).astype(np.uint8)).resize(crop.size, Image.Resampling.BICUBIC)
        blend = Image.new('L', crop.size, 0)
        ImageDraw.Draw(blend).rectangle((hole[0] - fade, hole[1] - fade, hole[2] + fade, hole[3] + fade), fill=255)
        blend = blend.filter(ImageFilter.GaussianBlur(fade / 2))
        image.paste(Image.composite(cleaned, crop, blend), (x0, y0))
        count += 1
    return image, count


def erase_mask(session, picture, mask, side):
    """``picture`` with what the picture ``mask`` covers made anew, in one look at all of it."""
    import numpy as np
    from PIL import Image
    image, hole = picture.convert('RGB'), mask.convert('L').point(lambda value: 255 if value > 127 else 0)
    if hole.getbbox() is None:
        return image, 0
    names = [item.name for item in session.get_inputs()]
    mask_name = next((name for name in names if 'mask' in name.lower()), names[-1])
    image_name = next(name for name in names if name != mask_name)
    size = tuple(max(1, round(length*side/max(image.size))) for length in image.size)
    seen, covered = np.zeros((side, side, 3), np.float32), np.ones((side, side), np.float32)
    seen[:size[1], :size[0]] = np.asarray(image.resize(size, Image.Resampling.LANCZOS), np.float32)/255.
    covered[:size[1], :size[0]] = np.asarray(hole.resize(size, Image.Resampling.BILINEAR)) > 0
    result = np.asarray(session.run(None, {image_name: seen.transpose(2, 0, 1)[None], mask_name: covered[None, None]})[0])[0]
    result = result.transpose(1, 2, 0)
    if float(result.max()) <= 1.5:
        result = result*255.
    cleaned = Image.fromarray(np.clip(result[:size[1], :size[0]], 0, 255).astype(np.uint8)).resize(
        image.size, Image.Resampling.BICUBIC)
    image.paste(cleaned, (0, 0), hole)
    return image, 1


def main():
    channel = os.fdopen(os.dup(1), 'w', encoding='utf-8', newline='\n')
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def emit(value):
        channel.write(json.dumps(value, ensure_ascii=False) + '\n')
        channel.flush()

    try:
        arguments = sys.argv[1:]
        request = json.loads(open(arguments[arguments.index('--request') + 1], encoding='utf-8').read())
        import onnxruntime
        from PIL import Image
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 2) - 2))
        session = onnxruntime.InferenceSession(request['model'], options, providers=['CPUExecutionProvider'])
        side = int(request.get('side', 512))
        shares = dict(grow_share=float(request.get('grow', .3)), feather_share=float(request.get('feather', .15)))
        jobs, count = request['jobs'], 0
        for number, job in enumerate(jobs, 1):
            with Image.open(job['picture']) as picture:
                if job.get('mask'):
                    with Image.open(job['mask']) as mask:
                        cleaned, done = erase_mask(session, picture, mask, side)
                else:
                    cleaned, done = erase(session, picture, job['boxes'], side, **shares)
            cleaned.save(job['output'])
            count += done
            emit(dict(done=number, of=len(jobs)))
        emit(dict(ok=True, regions=count))
        return 0
    except Exception as error:  # noqa: BLE001 - the app shows this text
        emit(dict(error=f'{type(error).__name__}: {error}'))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
