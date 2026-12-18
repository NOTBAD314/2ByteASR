"""素材索引（2026-12-13）：AI 不用看整段视频也知道素材里有什么、在第几秒。

每个素材一个文件夹::

    sheet-01.jpg …   带时间码的缩略图表（缺省每 2 秒一格，6 × 5 格，一张管一分钟）
    index.md         片长、尺寸、镜头切点、每张图表管哪一段、画面里的文字（要了才有）
    index.json       同上，给程序读

缩略图和镜头切点在同一遍解码里出来（ffmpeg 先缩小再算场景变化），4K60 的片子大约是片长的五分之一。
画面文字用工作台的画面文字识别（``recognition.visual_ocr``：RapidOCR，没下载时用 Windows OCR），
PV 里烧进去的台词字幕就能按文字查到时间点。不碰 Qt。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import tempfile
import time
from pathlib import Path

COLUMNS, ROWS = 6, 5
CELL_WIDTH = 320
SCENE_THRESHOLD = 0.30
_PTS = re.compile(r'pts_time:([0-9.]+)')


def _ffmpeg() -> str:
    from ..playback.audio_engine import studio_ffmpeg_path
    return str(studio_ffmpeg_path())


def _clock(ms) -> str:
    seconds = max(0, int(ms)) / 1000
    minutes, rest = divmod(seconds, 60)
    return f'{int(minutes):02d}:{rest:05.2f}'


def _font(size):
    from PIL import ImageFont
    for name in ('arial.ttf', 'msyh.ttc', 'DejaVuSans.ttf'):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def decode_pass(path, folder, *, step_ms=2000, width=CELL_WIDTH, threshold=SCENE_THRESHOLD, timeout=1800, cancelled=None):
    """One decode of ``path``: a still every ``step_ms`` into ``folder`` and the scene changes (ms)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rate = 1000 / step_ms
    graph = (f'[0:v]scale={width}:-2,split=2[s][f];'
             f'[s]select=\'gt(scene,{threshold})\',showinfo,nullsink;'
             f'[f]fps={rate:.6f}:round=down,format=yuvj420p[o]')     # JPEG takes no RGB film (FFV1, PNG, ProRes 4444)
    command = [_ffmpeg(), '-hide_banner', '-nostats', '-loglevel', 'info', '-threads', '0', '-i', str(path),
               '-an', '-sn', '-filter_complex', graph, '-map', '[o]', '-q:v', '4', str(folder / 'f%05d.jpg')]
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    from collections import deque
    _check(cancelled)
    with tempfile.TemporaryFile(dir=folder) as log:
        proc = popen_hidden_subprocess(command, purpose='AI cut footage index', stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=log)
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                _check(cancelled)
                if time.monotonic() >= deadline:
                    raise TimeoutError('素材索引解码超时')
                try:
                    proc.wait(timeout=.1)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                stop_process_tree(proc)
        _check(cancelled)
        log.seek(0)
        if proc.returncode:
            tail = b''.join(deque(log, maxlen=5)).decode('utf8','replace')
            raise RuntimeError(f'ffmpeg 解码失败：{tail}')
        cuts = sorted({round(float(v)*1000) for line in log for v in _PTS.findall(line.decode('utf8','replace'))})
    frames = sorted(folder.glob('f*.jpg'))
    return [(index * step_ms, frame) for index, frame in enumerate(frames)], cuts


def still(path, ms, out, *, width=CELL_WIDTH, timeout=60) -> Path:
    """One frame of ``path`` at ``ms`` as a small JPEG at ``out`` (made once; an image file is just scaled)."""
    out = Path(out)
    if out.is_file():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name(out.stem + '.part.jpg')
    seek = [] if Path(path).suffix.lower() in IMAGE_SUFFIXES else ['-ss', f'{max(0, int(ms)) / 1000:.3f}']
    command = [_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', *seek, '-i', str(path), '-an', '-sn',
               '-frames:v', '1', '-vf', f'scale={width}:-2,format=yuvj420p', '-q:v', '4', str(temporary)]
    from ..system.processes import hidden_subprocess_kwargs
    done = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=timeout, **hidden_subprocess_kwargs())
    if done.returncode != 0 or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        raise RuntimeError(f'取不了画面：{done.stderr.strip()[-200:]}')
    temporary.replace(out)
    return out


IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp')


def contact_sheets(frames, out_dir, *, columns=COLUMNS, rows=ROWS, cuts=(), cancelled=None):
    """Tile ``[(ms, jpg)]`` into labelled sheets; ``[(file name, first ms, last ms)]``. A cell where the
    picture changes shot is marked with a red edge."""
    from PIL import Image, ImageDraw
    out_dir = Path(out_dir)
    per = columns * rows
    font = _font(15)
    result, cut_list = [], list(cuts)
    for number in range(math.ceil(len(frames) / per)):
        _check(cancelled)
        chunk = frames[number * per:(number + 1) * per]
        pictures = [Image.open(path).convert('RGB') for _ms, path in chunk]
        cell_w, cell_h = pictures[0].size
        sheet = Image.new('RGB', (cell_w * columns, cell_h * math.ceil(len(chunk) / columns)), (12, 12, 12))
        draw = ImageDraw.Draw(sheet)
        for index, ((stamp, _path), picture) in enumerate(zip(chunk, pictures)):
            x, y = index % columns * cell_w, index // columns * cell_h
            sheet.paste(picture, (x, y))
            label = _clock(stamp)
            box = draw.textbbox((0, 0), label, font=font)
            draw.rectangle((x + 3, y + 3, x + 9 + box[2] - box[0], y + 7 + box[3] - box[1]), fill=(0, 0, 0))
            draw.text((x + 6, y + 4), label, fill=(255, 255, 255), font=font)
            step = chunk[1][0] - chunk[0][0] if len(chunk) > 1 else 2000
            if any(stamp - step < cut <= stamp for cut in cut_list):
                draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1), outline=(255, 59, 48), width=3)
            picture.close()
        name = f'sheet-{number + 1:02d}.jpg'
        sheet.save(out_dir / name, quality=82)
        result.append((name, chunk[0][0], chunk[-1][0]))
    return result


def screen_text(path, duration_ms, cache, *, step_ms=1000, skip_bottom=0., cancelled=None):
    """``[(first ms, last ms, text)]`` read off the picture every ``step_ms`` (unchanged frames skipped)."""
    from ..recognition.visual_ocr import scan_video
    result = scan_video(str(path), 0, max(1, int(duration_ms)), cache=str(cache), step_ms=step_ms,
                        skip_bottom=skip_bottom, **({'cancel': _Stop(cancelled)} if cancelled else {}))
    rows = []
    for frame in result.frames:
        text = ' / '.join(line.text.strip() for line in frame.lines if line.text.strip())
        if text and not (rows and rows[-1][2] == text and frame.at_ms - rows[-1][1] <= step_ms * 2):
            rows.append([frame.at_ms, frame.last_ms, text])
        elif text:
            rows[-1][1] = frame.last_ms
    return [tuple(row) for row in rows], result.backend


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('已取消素材索引')


class _Stop:
    """Event interface expected by the optional OCR worker."""
    def __init__(self, cancelled):
        self.is_set = cancelled

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < end:
            time.sleep(min(.025, max(0., end-time.monotonic())))
        return self.is_set()


def _key(path, step_ms, ocr, ocr_step_ms):
    from .shot_cache import source_stamp
    return hashlib.sha256(json.dumps([2, source_stamp(path), step_ms, ocr, ocr_step_ms]).encode()).hexdigest()


def index_folder(root, path, *, ocr=False, step_ms=2000, ocr_step_ms=1000):
    """A content-bound alternative when another source already owns the short name."""
    key = _key(path, step_ms, ocr, ocr_step_ms)
    return Path(root) / ((Path(path).stem[:40] or 'media') + '-' + key[:24])


def _read_text(data,path,report,ocr_step_ms,cancelled):
    duration = data['duration_ms']
    report(f'读 {path.name} 画面里的文字')
    try:
        # The scan's frames go to the local temp folder: on a network share (projects on Z:) a frame the reader
        # just closed cannot be deleted yet and the scan failed. Its results are kept in index.json anyway.
        with tempfile.TemporaryDirectory(prefix='2byteasr-ocr-', ignore_cleanup_errors=True) as cache:
            rows, backend = screen_text(path, duration, cache, step_ms=ocr_step_ms, cancelled=cancelled)
        data['text'] = [dict(from_ms=a, to_ms=b, text=text) for a, b, text in rows]
        data['text_backend'] = backend
        data.pop('text_error', None)
    except Exception as error:  # noqa: BLE001 - the shots and cuts are still worth having
        data['text_error'] = str(error)[:300]


def prepare_index(root, path, *, ocr=False, step_ms=2000, progress=None, cancelled=None):
    """Use the original folder convention when free, without overwriting an old index."""
    _check(cancelled)
    root, path = Path(root), Path(path)
    key = _key(path, step_ms, ocr, 1000)
    folder = root / (path.stem[:60] or 'media')
    def matching(folder):
        try:
            data = json.loads((folder/'index.json').read_text('utf8'))
            if (data['index_key'] == key and Path(data['path']) == path
                    and (folder/'index.md').read_text('utf8') == describe(data)):
                if ocr and data.get('text_error'):
                    from ..storage.atomic_files import write_text_atomic
                    _read_text(data,path,progress or (lambda _: None),1000,cancelled)
                    _check(cancelled)
                    if not data.get('text_error') and key == _key(path,step_ms,ocr,1000):
                        write_text_atomic(folder/'index.md',describe(data))
                        write_text_atomic(folder/'index.json',json.dumps(data,ensure_ascii=False,indent=1))
                return data
        except InterruptedError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass
        return None
    if folder.exists():
        data = matching(folder)
        if data:
            return folder, data
        folder = index_folder(root, path, step_ms=step_ms, ocr=ocr)
        if folder.exists():
            data = matching(folder)
            if data:
                return folder, data
            # Never replace a damaged or hand-edited folder. A successful
            # alternate is reusable on subsequent visits.
            original = folder
            for number in range(1, 100):
                folder = original.with_name(f'{original.name}-{number}')
                if not folder.exists():
                    break
                data = matching(folder)
                if data:
                    return folder, data
            else:
                raise RuntimeError('素材索引目录已被占用，请检查索引文件夹')
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='index-',dir=root) as tmp:
        stage = Path(tmp)/'ready'
        data = index_media(path,stage,step_ms=step_ms,ocr=ocr,progress=progress,cancelled=cancelled)
        _check(cancelled)
        if key != data['index_key']:
            raise RuntimeError('创建索引前素材已改变，请重试')
        try:
            stage.rename(folder)
        except FileExistsError:
            if not matching(folder):
                raise RuntimeError('素材索引目录已被其他任务占用，请重试')
    return folder, data


def index_media(path, out_dir, *, step_ms=2000, ocr=False, ocr_step_ms=1000, progress=None, cancelled=None) -> dict:
    """Index one file into ``out_dir`` and return what ``index.json`` holds."""
    from .media_service import GLOBAL_MEDIA_SERVICE
    path, out_dir = Path(path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = progress or (lambda _text: None)
    _check(cancelled)
    key = _key(path, step_ms, ocr, ocr_step_ms)
    identity = GLOBAL_MEDIA_SERVICE.metadata(path, refresh=True, cancelled=cancelled).to_dict()
    duration = int(identity.get('duration_ms') or 0)
    data = {'index_key': key, 'path': str(path), 'duration_ms': duration, 'width': identity.get('width', 0),
            'height': identity.get('height', 0), 'fps': identity.get('fps', 0),
            'has_audio': bool(identity.get('has_audio')), 'step_ms': step_ms, 'made': time.strftime('%Y-%m-%d %H:%M')}
    if identity.get('has_video'):
        report(f'解码 {path.name}（缩略图和镜头切点）')
        with tempfile.TemporaryDirectory(prefix='frames-', dir=out_dir) as scratch:
            frames, cuts = decode_pass(path, scratch, step_ms=step_ms, cancelled=cancelled)
            data['cuts_ms'] = cuts
            data['sheets'] = [dict(file=name, from_ms=first, to_ms=last)
                              for name, first, last in contact_sheets(frames, out_dir, cuts=cuts, cancelled=cancelled)]
    if ocr and identity.get('has_video'):
        _read_text(data,path,report,ocr_step_ms,cancelled)
    _check(cancelled)
    if key != _key(path, step_ms, ocr, ocr_step_ms):
        raise RuntimeError('素材在建立索引期间已改变，请重试')
    (out_dir / 'index.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    (out_dir / 'index.md').write_text(describe(data), encoding='utf-8')
    return data


def describe(data) -> str:
    """``index.json`` as the page an AI reads first."""
    lines = [f'# {Path(data["path"]).name}', '',
             f'- 路径：{data["path"]}',
             f'- 片长：{_clock(data["duration_ms"])}　尺寸：{data.get("width")}×{data.get("height")}'
             f'　帧率：{data.get("fps")}　{"有声音" if data.get("has_audio") else "没有声音"}']
    if data.get('sheets'):
        lines += ['', f'## 缩略图表（每 {data["step_ms"] / 1000:g} 秒一格，左上角是时间，红框 = 这一格里换了镜头）']
        lines += [f'- {row["file"]}：{_clock(row["from_ms"])}–{_clock(row["to_ms"])}' for row in data['sheets']]
    if data.get('cuts_ms') is not None:
        lines += ['', f'## 镜头切点（{len(data["cuts_ms"])} 处）', '',
                  '　'.join(_clock(ms) for ms in data['cuts_ms']) or '（没有检测到）']
    if data.get('text_error'):
        lines += ['', f'## 画面文字没读成：{data["text_error"]}']
    if data.get('text'):
        lines += ['', f'## 画面文字（{data.get("text_backend", "")}）']
        lines += [f'- {_clock(row["from_ms"])}–{_clock(row["to_ms"])}　{row["text"]}' for row in data['text']]
    return '\n'.join(lines) + '\n'


def search(index_root, words) -> list:
    """``[(media folder, from ms, to ms, text)]`` of screen text containing every word (case and spaces ignored)."""
    wanted = [''.join(str(word).casefold().split()) for word in words if str(word).strip()]
    hits = []
    for manifest in sorted(Path(index_root).glob('*/index.json')):
        data = json.loads(manifest.read_text(encoding='utf-8'))
        for row in data.get('text', ()):
            plain = ''.join(row['text'].casefold().split())
            if all(word in plain for word in wanted):
                hits.append((manifest.parent.name, row['from_ms'], row['to_ms'], row['text']))
    return hits
