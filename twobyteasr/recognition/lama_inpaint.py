"""LaMa erasing of the original on-screen words: an optional layer downloaded on first use.

2026-12-09 (user): 「LaMa 原字抹除做成独立按需下载的外部可选运行层，不打进主包」. Nothing of it
is in the installer or an update: the model (big-lama exported to ONNX, Apache-2.0, 208 MB) is
downloaded into the model folder by ``scripts/prepare_lama_model.py`` when the user asks, checked
against a pinned size and SHA-256 whichever address it came from, and run by
``scripts/lama_inpaint_worker.py`` with the Python of the picture-text scan's RapidOCR runtime
(``visual_ocr_runtime``), which already has ONNX Runtime, NumPy and OpenCV. The app process never
imports ONNX Runtime. Without the runtime or the model, ``status`` says which is missing.

A second model, LaMa fine-tuned on anime and manga pictures (``MANGA``: dreMaz/AnimeMangaInpainting, MIT, exported
to ONNX by mayocream, Apache-2.0, 207 MB, same input and output), is downloaded the same way for the puppet layers' hidden
parts (``puppet_model``, 2026-12-13); the on-screen words keep the first one.

``erase_frames`` cleans the boxes of many pictures in one worker process (the model loads once:
4-15 s, then 1-3 s a square on a desktop CPU); ``erase_frame`` is one picture. ``erase_video``
writes a new video file: every item's box is cleaned once on its own frame and that patch is laid
over the item's time with FFmpeg, so it suits text over a still or slowly moving background; the
source file is not touched.
"""
from __future__ import annotations

import json
import os
import queue
from pathlib import Path
import subprocess
import tempfile
import threading
import time

LABEL = 'LaMa'
MODEL_FOLDER = 'LaMa'
MODEL_NAME = 'lama_fp32.onnx'
MODEL_SIZE = 208_044_816
MODEL_SHA256 = '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6'
_HF = '/Carve/LaMa-ONNX/resolve/main/' + MODEL_NAME
MODEL_URLS = ('https://hf-mirror.com' + _HF, 'https://huggingface.co' + _HF)
LICENSE = 'Apache-2.0'
MANGA = dict(name='lama-manga.onnx', size=207_482_644,
             sha256='4512adab295ee5a5e02ccd1bdf8d45dccbac88309d9cff1532ffd5de876f02a4',
             urls=tuple(host + '/mayocream/lama-manga-onnx/resolve/b55497aadbfcb9740e1ed16f008268d71b4f3f79/lama-manga.onnx'
                        for host in ('https://hf-mirror.com', 'https://huggingface.co')),
             license='Apache-2.0 (ONNX), MIT (weights)')
MODELS = {'lama': dict(name=MODEL_NAME, size=MODEL_SIZE, sha256=MODEL_SHA256, urls=MODEL_URLS, license=LICENSE),
          'manga': MANGA}
SIDE = 512                  # the exported model's fixed input size
FRAME_TIMEOUT_S = 240       # loading the model (cold disk, antivirus)
PICTURE_TIMEOUT_S = 60      # each picture after that (a square takes 1-3 s on a desktop CPU)
# The hole around each box grows by GROW x the line height and the paste fades out over FEATHER x
# the line height outside it: outlines and drop shadows reach 7-18 px past the box Windows OCR
# gives for 55-65 px text (measured with the real model, 2026-12-09). A video patch is the box plus
# PATCH_PAD x its height, which holds the hole, the fade and the blur's tail.
GROW = .3
FEATHER = .15
PATCH_PAD = GROW + 2.6*FEATHER


class LamaUnavailable(RuntimeError):
    pass


class LamaCancelled(Exception):
    pass


def _paths():
    from ..runtime_paths import get_runtime_paths
    return get_runtime_paths()


def model_path(kind='lama') -> Path:
    """Where model ``kind`` ('lama', or 'manga' for the anime one) is kept."""
    return Path(_paths().model_root) / MODEL_FOLDER / MODELS[kind]['name']


def worker_script() -> Path:
    return Path(_paths().install_root) / 'scripts' / 'lama_inpaint_worker.py'


def prepare_script() -> Path:
    return Path(_paths().install_root) / 'scripts' / 'prepare_lama_model.py'


def runtime_python() -> str:
    from . import visual_ocr_runtime
    try:
        return visual_ocr_runtime.runtime_python()
    except Exception:  # noqa: BLE001 - a broken runtime folder reads as "not there"
        return ''


def status(kind='lama') -> str:
    """'ready', or what is missing: 'no-runtime' (RapidOCR runtime), 'no-model', 'unsupported'."""
    if os.name != 'nt' or not worker_script().is_file() or not prepare_script().is_file():
        return 'unsupported'
    if not runtime_python():
        return 'no-runtime'
    try:
        if model_path(kind).stat().st_size != MODELS[kind]['size']:
            return 'no-model'
    except OSError:
        return 'no-model'
    return 'ready'


def puppet_model():
    """The model that remakes the seams of a puppet's hidden parts: the anime one when it is there, else the first one;
    None when neither can run."""
    return next((kind for kind in ('manga', 'lama') if status(kind) == 'ready'), None)


STATUS_TEXT = {
    'ready': 'LaMa 抹除组件已就绪',
    'no-runtime': '需要先下载画面文字识别组件（RapidOCR），再下载 LaMa 模型（约 208 MB）',
    'no-model': 'LaMa 模型还没有下载（约 208 MB，按需下载，不在安装包里）',
    'unsupported': '这台电脑或这个版本不能用 LaMa 抹除（目前只支持 Windows）',
}


def _hidden():
    from ..system.processes import hidden_subprocess_kwargs
    return hidden_subprocess_kwargs()


def _environment():
    from ..system.processes import external_python_environment
    return external_python_environment()


def download(progress=None, cancel=None, *, python=None, offline_file='', kind='lama'):
    """Download and check model ``kind``. ``progress(done, total, host)``; ``cancel()`` true stops it."""
    python = python or runtime_python()
    if not python:
        raise LamaUnavailable(STATUS_TEXT['no-runtime'])
    if cancel and cancel():
        raise LamaCancelled()
    command = [python, '-I', '-X', 'utf8', '-B', str(prepare_script()), '--target', str(model_path(kind)), '--model', kind]
    if offline_file:
        command += ['--offline-file', str(offline_file)]
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               cwd=str(Path(python).parent), env=_environment(), **_hidden())
    errors = []
    reader = threading.Thread(target=lambda: errors.extend(process.stderr.read().decode('utf-8', 'replace').splitlines()),
                              daemon=True)
    lines = queue.Queue()

    def relay():
        try:
            for raw in process.stdout:
                lines.put(raw)
        finally:
            lines.put(None)

    replies = threading.Thread(target=relay, daemon=True)
    reader.start()
    replies.start()
    host = ''
    try:
        while True:
            if cancel and cancel():
                raise LamaCancelled()
            try:
                raw = lines.get(timeout=.1)
            except queue.Empty:
                continue
            if raw is None:
                break
            words = raw.decode('utf-8', 'replace').split()
            if words[:1] == ['source'] and len(words) > 1:
                host = words[1]
            elif words[:1] == ['progress'] and len(words) == 3 and progress:
                progress(int(words[1]), int(words[2]), host)
        deadline = time.monotonic() + 30
        while process.poll() is None:
            if cancel and cancel():
                raise LamaCancelled()
            if time.monotonic() >= deadline:
                raise LamaUnavailable('LaMa 下载进程退出超时')
            time.sleep(.1)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=2)
        replies.join(timeout=2)
        process.stdout.close()
        process.stderr.close()
    if process.returncode:
        raise LamaUnavailable('LaMa 模型没有下载成功：' + (errors[-1] if errors else f'退出码 {process.returncode}'))
    return model_path(kind)


def erase_frames(jobs, *, cancel=None, progress=None, python=None, model=None, timeout=None):
    """Erase each job's ``boxes`` ((x, y, w, h) fractions) from its ``picture`` into its ``output`` (PNG).

    ``jobs`` are (picture, boxes, output); the path of a mask picture of the same size (white: erase) may stand for
    the boxes, and then exactly that is erased. One worker process loads the model once for all of
    them; ``progress(done, total)`` follows each finished picture. Returns the outputs.
    """
    jobs = [(Path(picture), dict(mask=str(Path(hole).resolve())) if isinstance(hole, (str, Path)) else
             dict(boxes=[[float(v) for v in box] for box in hole]), Path(output)) for picture, hole, output in jobs]
    python = python or runtime_python()
    if not python:
        raise LamaUnavailable(STATUS_TEXT['no-runtime'])
    model = Path(model or model_path())
    if not model.is_file():
        raise LamaUnavailable(STATUS_TEXT['no-model'])
    request = dict(model=str(model), side=SIDE, grow=GROW, feather=FEATHER,
                   jobs=[dict(picture=str(picture.resolve()), output=str(output.resolve()), **hole)
                         for picture, hole, output in jobs])
    timeout = timeout or FRAME_TIMEOUT_S + PICTURE_TIMEOUT_S*len(jobs)
    work = Path(tempfile.mkdtemp(prefix='lama-'))
    replies = []
    try:
        (work / 'request.json').write_text(json.dumps(request, ensure_ascii=False), encoding='utf-8')
        with open(work / 'errors.txt', 'wb') as errors:
            process = subprocess.Popen([python, '-I', '-X', 'utf8', '-B', str(worker_script()), '--request',
                                        str(work / 'request.json')],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                                       cwd=str(Path(python).parent), env=_environment(), **_hidden())

            def read():
                for line in process.stdout:
                    try:
                        replies.append(json.loads(line.decode('utf-8', 'replace')))
                    except ValueError:
                        continue
            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            deadline, seen = time.monotonic() + timeout, 0
            try:
                while process.poll() is None or reader.is_alive() or seen < len(replies):
                    if cancel and cancel():
                        raise LamaCancelled()
                    if time.monotonic() > deadline:
                        raise LamaUnavailable('LaMa 抹除超时')
                    fresh = replies[seen:]
                    seen += len(fresh)
                    for reply in fresh:
                        if progress and 'done' in reply:
                            progress(int(reply['done']), int(reply.get('of', len(jobs))))
                    reader.join(timeout=.1)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                reader.join(timeout=2)
        reply = replies[-1] if replies else {}
        if process.returncode or 'error' in reply or not all(output.is_file() for *_, output in jobs):
            text = (work / 'errors.txt').read_bytes().decode('utf-8', 'replace').strip().splitlines()
            detail = reply.get('error') or (text[-1] if text else f'退出码 {process.returncode}')
            raise LamaUnavailable('LaMa 没有抹除成功：' + detail)
        return [output for *_, output in jobs]
    finally:
        import shutil
        shutil.rmtree(work, ignore_errors=True)


def erase_frame(picture, boxes, output, *, cancel=None, python=None, model=None, timeout=None):
    """Write ``picture`` with ``boxes`` ((x, y, w, h) fractions) erased by LaMa to ``output`` (PNG)."""
    return erase_frames([(picture, boxes, output)], cancel=cancel, python=python, model=model, timeout=timeout)[0]


def _ffmpeg():
    from ..providers.nex_multimodal import media_tool
    return media_tool('ffmpeg')


def _run(arguments, timeout, cancel=None):
    process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               **_hidden())
    errors = []
    reader = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if cancel and cancel():
                raise LamaCancelled()
            if time.monotonic() > deadline:
                raise LamaUnavailable('FFmpeg 处理超时')
            time.sleep(.1)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=2)
    if process.returncode:
        text = (errors[0] if errors else b'').decode('utf-8', 'replace').strip().splitlines()
        raise LamaUnavailable('FFmpeg 没有完成：' + (text[-1] if text else f'退出码 {process.returncode}'))


def patch_geometry(box, width, height, pad=PATCH_PAD):
    """The pixel rectangle (left, top, right, bottom) that a box's patch covers: the box plus a margin."""
    x, y, w, h = box
    margin = max(4, round(h*height*pad))
    left, top = max(0, round(x*width) - margin), max(0, round(y*height) - margin)
    right, bottom = min(width, round((x+w)*width) + margin), min(height, round((y+h)*height) + margin)
    return left, top, max(left+2, right), max(top+2, bottom)


def _span(item):
    begin = item.source_ms / 1000
    return begin, begin + max(.2, (item.end_ms - item.start_ms) / 1000)


def _check_output(source, output):
    source = Path(source)
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise ValueError('抹除后的视频不能覆盖原视频，请选择另一个文件。')


def erase_video(source, items, output, *, progress=None, cancel=None, erase=erase_frames, duration_ms=0,
                timeout=3600):
    """A copy of ``source`` with each item's box covered by its LaMa patch during the item's source time.

    ``items`` need ``box``, ``source_ms`` and a duration (``end_ms - start_ms``). Each item's first
    frame is erased of every item on screen at that moment (so a patch never brings back a
    neighbour's words), all frames in one ``erase`` call (``erase_frames`` or a stand-in with its
    signature). The video is re-encoded (H.264, CRF 18), the audio copied.
    """
    from PIL import Image
    if not items:
        raise ValueError('没有要抹除的画面文字')
    output = Path(output)
    _check_output(source, output)
    ffmpeg = _ffmpeg()
    output.parent.mkdir(parents=True, exist_ok=True)
    total = len(items) + 1
    with tempfile.TemporaryDirectory(prefix='lama-video-') as work:
        work = Path(work)
        jobs = []
        for number, item in enumerate(items, 1):
            if cancel and cancel():
                raise LamaCancelled()
            if progress:
                progress(f'正在取第 {number}/{len(items)} 处画面文字的画面', 0, total)
            frame = work / f'frame-{number}.png'
            _run([ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-ss', f'{item.source_ms/1000:.3f}',
                  '-i', str(source), '-map', '0:v:0', '-frames:v', '1', '-y', str(frame)], 60, cancel)
            at = item.source_ms / 1000
            boxes = [other.box for other in items if other is item or _span(other)[0] <= at < _span(other)[1]]
            jobs.append((frame, boxes, work / f'clean-{number}.png'))
        if progress:
            progress('正在载入 LaMa 模型', 0, total)
        cleaned = erase(jobs, cancel=cancel, progress=(lambda done, of: progress(
            f'LaMa 已抹除 {done}/{of} 处画面文字', done, total)) if progress else None)
        overlays = []
        for number, (item, clean) in enumerate(zip(items, cleaned), 1):
            with Image.open(clean) as picture:
                picture = picture.convert('RGB')
                left, top, right, bottom = patch_geometry(item.box, *picture.size)
                patch = work / f'patch-{number}.png'
                picture.crop((left, top, right, bottom)).save(patch)
            overlays.append((patch, left, top, *_span(item)))
        if progress:
            progress('正在写出抹除后的视频', len(items), len(items) + 1)
        arguments = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(source)]
        for patch, *_ in overlays:
            arguments += ['-i', str(patch)]
        chain, last = [], '0:v'
        for number, (_patch, left, top, begin, end) in enumerate(overlays, 1):
            label = f'v{number}'
            chain.append(f"[{last}][{number}:v]overlay={left}:{top}:enable='between(t,{begin:.3f},{end:.3f})'[{label}]")
            last = label
        graph = ';'.join(chain)
        if len(graph) < 24_000:
            arguments += ['-filter_complex', graph]
        else:
            # Too long for a Windows command line: FFmpeg 7+ reads an option's value from a file with "-/".
            script = work / 'filters.txt'
            script.write_text(graph, encoding='utf-8')
            arguments += ['-/filter_complex', str(script)]
        with tempfile.TemporaryDirectory(prefix='.lama-', dir=output.parent) as staging:
            partial = Path(staging) / ('video' + output.suffix)
            arguments += ['-map', f'[{last}]', '-map', '0:a?', '-c:v', 'libx264',
                          '-crf', '18', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'copy', '-y', str(partial)]
            _run(arguments, max(120, timeout), cancel)
            if cancel and cancel():
                raise LamaCancelled()
            _check_output(source, output)
            os.replace(partial, output)
    if progress:
        progress('已写出抹除后的视频', len(items) + 1, len(items) + 1)
    return output
