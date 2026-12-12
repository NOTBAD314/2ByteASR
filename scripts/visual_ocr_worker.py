"""RapidOCR (PP-OCRv6) reader for the picture-text scan, in its own downloaded runtime (2026-12-08).

Runs under ``<runtime root>\ocr\rapidocr-<id>`` (scripts/install_ocr_runtime.py), never in the
app's own process: the app does not carry RapidOCR or ONNX Runtime.

Protocol, one JSON object per line. On start: ``{"ready": true, "version": ...}`` or
``{"error": ...}``. Then for every ``{"path": "<picture>"}`` on stdin: ``{"lines": [[text,
confidence, corner points], ...], "size": [width, height]}`` or ``{"error": ...}`` (the corner
points and size since 2026-12-09; the app also reads the older two-item rows). ``--self-test`` loads the models, reads one
generated picture, prints the ready line and exits.

usage: python -I -X utf8 -B scripts/visual_ocr_worker.py [--self-test]
"""
from __future__ import annotations

import json
import os
import sys

MODEL_SIZE = 'small'
MODEL_FILES = ('PP-OCRv6_det_small.onnx', 'PP-OCRv6_rec_small.onnx')


def threads():
    # Half the cores, four at most: a scan must not starve playback.
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def load():
    from pathlib import Path
    import rapidocr
    models = Path(rapidocr.__file__).parent / 'models'
    missing = [name for name in MODEL_FILES if not (models / name).is_file()]
    if missing:
        # RapidOCR would fetch a missing model itself; the scan promises to stay offline.
        raise RuntimeError('PP-OCRv6 model files are missing: ' + ', '.join(missing))
    version6 = rapidocr.OCRVersion.PPOCRV6
    size = rapidocr.ModelType(MODEL_SIZE)
    return rapidocr.RapidOCR(params={
        'Global.log_level': 'error',
        'Det.ocr_version': version6, 'Det.model_type': size,
        'Rec.ocr_version': version6, 'Rec.model_type': size,
        'EngineConfig.onnxruntime.intra_op_num_threads': threads(),
    })


def read(engine, picture):
    result = engine(picture)
    texts, scores = getattr(result, 'txts', None) or (), getattr(result, 'scores', None) or ()
    boxes = getattr(result, 'boxes', None)
    boxes = [] if boxes is None else list(boxes)
    rows = []
    for number, (text, score) in enumerate(zip(texts, scores)):
        if not str(text).strip():
            continue
        corners = boxes[number] if number < len(boxes) else None
        corners = [[round(float(x), 1), round(float(y), 1)] for x, y in corners] if corners is not None else []
        rows.append([str(text).strip(), round(float(score), 4), corners])
    return rows


def size(picture):
    if isinstance(picture, str):
        from PIL import Image
        with Image.open(picture) as image:
            return list(image.size)
    return [int(picture.shape[1]), int(picture.shape[0])]


def main():
    # The protocol owns the real stdout; anything a library prints goes to stderr.
    channel = os.fdopen(os.dup(1), 'w', encoding='utf-8', newline='\n')
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def emit(value):
        channel.write(json.dumps(value, ensure_ascii=False) + '\n')
        channel.flush()

    try:
        from importlib.metadata import version
        engine = load()
        ready = dict(ready=True, version=version('rapidocr'), onnxruntime=version('onnxruntime'), threads=threads())
        if '--self-test' in sys.argv[1:]:
            import numpy
            read(engine, numpy.full((120, 480, 3), 255, numpy.uint8))
    except Exception as error:  # noqa: BLE001 - the app shows this text
        emit(dict(error=f'{type(error).__name__}: {error}'))
        return 1
    emit(ready)
    if '--self-test' in sys.argv[1:]:
        return 0
    for raw in sys.stdin.buffer:
        try:
            request = json.loads(raw.decode('utf-8'))
            path = str(request['path'])
            emit(dict(lines=read(engine, path), size=size(path)))
        except Exception as error:  # noqa: BLE001 - one unreadable picture must not end the scan's worker
            emit(dict(error=f'{type(error).__name__}: {error}'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
