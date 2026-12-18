"""Offline source-time frame sampling, OCR and versioned, disposable visual indexes."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from ..providers.nex_multimodal import media_tool
from ..system.processes import hidden_subprocess_kwargs


class ScanCancelled(Exception):
    pass


class BackendUnavailable(RuntimeError):
    pass


def normalized(text):
    return ''.join(unicodedata.normalize('NFKC', text).casefold().split())


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float | None = None
    # Where the line is in the frame, as fractions of its width and height: (x, y, w, h).
    # None for indexes written before 2026-12-09 and for engines that do not say.
    box: tuple[float, float, float, float] | None = None


def _box(value, width=None, height=None):
    """A normalized (x, y, w, h), from [x, y, w, h] in pixels or fractions, or four corner points."""
    try:
        if not value:
            return None
        if all(isinstance(point, (list, tuple)) for point in value):
            xs, ys = [float(p[0]) for p in value], [float(p[1]) for p in value]
            x, y, w, h = min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys)
        else:
            x, y, w, h = (float(part) for part in value)
        if width and height:
            x, y, w, h = x/width, y/height, w/width, h/height
        x, y = max(0., min(1., x)), max(0., min(1., y))
        w, h = max(0., min(1.-x, w)), max(0., min(1.-y, h))
        return (round(x, 5), round(y, 5), round(w, 5), round(h, 5)) if w > 0 and h > 0 else None
    except (TypeError, ValueError, IndexError):
        return None


def _stored_line(row):
    return OcrLine(str(row['text']), row.get('confidence'), _box(row.get('box')))


@dataclass(frozen=True)
class FrameRecord:
    at_ms: int
    last_ms: int
    thumbnail: str
    lines: tuple[OcrLine, ...]

    @property
    def text(self):
        return '\n'.join(line.text for line in self.lines)


@dataclass(frozen=True)
class ScanResult:
    frames: tuple[FrameRecord, ...]
    samples: int
    backend: str
    languages: tuple[str, ...]
    cached: bool = False


_WINRT = r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
function Emit($obj) { [Console]::WriteLine((ConvertTo-Json -InputObject $obj -Compress -Depth 4)); [Console]::Out.Flush() }
try {
 Add-Type -AssemblyName System.Runtime.WindowsRuntime
 $fileT=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
 $streamT=[Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime]
 $decoderT=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
 $bitmapT=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
 $resultT=[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
 $engineT=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
 $async=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
 function Await-Op($operation,$type) { $task=$async.MakeGenericMethod($type).Invoke($null,@($operation)); return $task.GetAwaiter().GetResult() }
 $engines=@(); $tags=@()
 foreach($lang in $engineT::AvailableRecognizerLanguages) {
   $tag=$lang.LanguageTag
   if ($tag -match '^(zh|en|ja)(-|$)') { $engine=$engineT::TryCreateFromLanguage($lang); if ($null -ne $engine) { $engines+=@($engine); $tags+=@($tag) } }
 }
 if (-not $engines.Count) { throw 'No zh/en/ja Windows OCR language pack' }
 Emit @{languages=@($tags)}
 while ($null -ne ($encoded=[Console]::ReadLine())) {
   $stream=$null; $bitmap=$null
   try {
     $path=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encoded))
     $file=Await-Op ($fileT::GetFileFromPathAsync($path)) $fileT
     $stream=Await-Op ($file.OpenReadAsync()) $streamT
     $decoder=Await-Op ($decoderT::CreateAsync($stream)) $decoderT
     $bitmap=Await-Op ($decoder.GetSoftwareBitmapAsync()) $bitmapT
     $lines=@(); foreach ($engine in $engines) { $result=Await-Op ($engine.RecognizeAsync($bitmap)) $resultT; foreach ($line in $result.Lines) {
       $l=[double]::MaxValue; $t=[double]::MaxValue; $r=0.0; $b=0.0
       foreach ($word in $line.Words) { $box=$word.BoundingRect; $l=[Math]::Min($l,$box.X); $t=[Math]::Min($t,$box.Y); $r=[Math]::Max($r,$box.X+$box.Width); $b=[Math]::Max($b,$box.Y+$box.Height) }
       if ($r -gt $l) { $lines+=@(@{t=$line.Text; b=@($l,$t,($r-$l),($b-$t))}) } else { $lines+=@(@{t=$line.Text}) } } }
     Emit @{lines=@($lines); w=$bitmap.PixelWidth; h=$bitmap.PixelHeight}
   } catch { Emit @{error=$_.Exception.Message} } finally { if ($null -ne $bitmap) { $bitmap.Dispose() }; if ($null -ne $stream) { $stream.Dispose() } }
 }
} catch { Emit @{error=$_.Exception.Message}; exit 1 }
'''


class WinRTOcr:
    name = 'Windows WinRT OCR'
    languages = ()

    def __init__(self):
        self.process = None
        self.messages = queue.Queue()
        self.cache_id = 'winrt-' + (str(os.sys.getwindowsversion().build) if os.name=='nt' else 'unavailable')

    def _read(self, cancel):
        import time
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if cancel.is_set():
                raise ScanCancelled()
            try:
                raw = self.messages.get(timeout=.1)
            except queue.Empty:
                continue
            if raw is None:
                raise BackendUnavailable('Windows OCR 桥意外退出')
            value = json.loads(raw.decode('utf-8-sig'))
            if 'error' in value:
                raise BackendUnavailable(f"Windows OCR：{value['error']}。请在 Windows 语言选项中安装 OCR，或选择 RapidOCR。")
            return value
        raise BackendUnavailable('Windows OCR 超时，未缓存本次扫描')

    def _open(self, cancel):
        executable = shutil.which('powershell.exe')
        if os.name != 'nt' or not executable:
            raise BackendUnavailable('Windows WinRT OCR 不可用；请选择 RapidOCR。')
        script = base64.b64encode(_WINRT.encode('utf-16-le')).decode('ascii')
        process = subprocess.Popen([executable, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', script],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   **hidden_subprocess_kwargs())
        self.process = process
        messages = self.messages = queue.Queue()
        def relay():
            try:
                for line in process.stdout:
                    messages.put(line)
            finally:
                messages.put(None)
        self.reader = threading.Thread(target=relay, daemon=True)
        self.reader.start()
        self.languages = tuple(self._read(cancel)['languages'])

    def start(self, cancel):
        """Start the bridge now, so the first picture does not wait for it."""
        if self.process is None:
            self._open(cancel)

    def recognize(self, path, cancel):
        if self.process is None:
            self._open(cancel)
        self.process.stdin.write(base64.b64encode(str(path.resolve()).encode())+b'\n')
        self.process.stdin.flush()
        seen, lines = set(), []
        reply = self._read(cancel)
        width, height = reply.get('w'), reply.get('h')
        for row in reply['lines']:
            # Before 2026-12-09 the bridge sent bare strings; a running copy may still.
            text, box = (row, None) if isinstance(row, str) else (str(row.get('t', '')), row.get('b'))
            key = normalized(text)
            if key and key not in seen:
                lines.append(OcrLine(text.strip(), None, _box(box, width, height)))
                seen.add(key)
        return tuple(lines)

    def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                process.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
            self.reader.join(timeout=1)
            process.stdout.close()


class RapidOcr:
    """RapidOCR 3.x with PP-OCRv6, read by a worker in its own downloaded runtime (2026-12-08).

    User (2026-12-08): Windows OCR read a Japanese caption as nonsense; the default should be
    RapidOCR 3.x with PP-OCRv6. One detection and one recognition model read Chinese, English
    and Japanese. The same day: it is not sent with the app, most people never use it; the
    runtime (visual_ocr_runtime) is downloaded on first use and this class only talks to
    scripts/visual_ocr_worker.py running in it. Until it is there this is unavailable.
    """
    name = 'RapidOCR · PP-OCRv6'
    languages = ('中文', '英文', '日文')
    MODEL_SIZE = 'small'
    START_TIMEOUT_S = 120   # first start after the download: the files are read cold and scanned by antivirus
    READ_TIMEOUT_S = 60

    def __init__(self):
        from . import visual_ocr_runtime as runtime
        self.process = None
        self.python = runtime.runtime_python()
        if not self.python:
            raise BackendUnavailable('RapidOCR 识别组件还没有下载；可以先下载，或改用 Windows OCR。')
        self.script = runtime.worker_script()
        self.cache_id = f'rapidocr-{runtime.release()}-ppocrv6-{self.MODEL_SIZE}'

    def _read(self, cancel, seconds):
        import time
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if cancel.is_set():
                raise ScanCancelled()
            try:
                raw = self.messages.get(timeout=.1)
            except queue.Empty:
                continue
            if raw is None:
                raise BackendUnavailable('RapidOCR 识别进程意外退出；可改用 Windows OCR。')
            try:
                value = json.loads(raw.decode('utf-8'))
            except ValueError:
                continue
            if 'error' in value:
                raise BackendUnavailable(f"RapidOCR（PP-OCRv6）没有读成：{value['error']}。可改用 Windows OCR。")
            return value
        raise BackendUnavailable('RapidOCR 超时，未缓存本次扫描')

    def _open(self, cancel):
        from ..system.processes import external_python_environment
        try:
            process = subprocess.Popen([self.python, '-I', '-X', 'utf8', '-B', str(self.script)],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       cwd=str(Path(self.python).parent), env=external_python_environment(),
                                       **hidden_subprocess_kwargs())
        except OSError as exc:
            raise BackendUnavailable('RapidOCR 识别进程无法启动；可改用 Windows OCR。') from exc
        self.process = process
        messages = self.messages = queue.Queue()

        def relay():
            try:
                for line in process.stdout:
                    messages.put(line)
            finally:
                messages.put(None)
        self.reader = threading.Thread(target=relay, daemon=True)
        self.reader.start()
        self._read(cancel, self.START_TIMEOUT_S)

    def start(self, cancel):
        """Start the worker now, so the first picture does not wait for the models to load."""
        if self.process is None:
            self._open(cancel)

    def recognize(self, path, cancel):
        try:
            if self.process is None:
                self._open(cancel)
            self.process.stdin.write(json.dumps({'path': str(Path(path).resolve())}).encode('utf-8')+b'\n')
            self.process.stdin.flush()
            reply = self._read(cancel, self.READ_TIMEOUT_S)
        except (BrokenPipeError, OSError) as exc:
            raise BackendUnavailable('RapidOCR 识别进程意外退出；可改用 Windows OCR。') from exc
        width, height = (reply.get('size') or (None, None))[:2]
        # Rows are [text, score] or, since 2026-12-09, [text, score, corner points].
        return tuple(OcrLine(str(row[0]).strip(), round(float(row[1]), 4),
                             _box(row[2], width, height) if len(row) > 2 else None)
                     for row in reply['lines'] if str(row[0]).strip())

    def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
            self.reader.join(timeout=1)
            process.stdout.close()


def select_backend(choice='auto'):
    """'auto' is RapidOCR (PP-OCRv6) and falls back to Windows OCR while its runtime is not downloaded."""
    if choice not in ('auto', 'winrt', 'rapidocr'):
        raise ValueError('未知 OCR 后端')
    if choice == 'rapidocr':
        return RapidOcr()
    if choice == 'auto':
        try:
            return RapidOcr()
        except BackendUnavailable:
            pass
    return WinRTOcr()


def signature(picture):
    return picture.convert('RGB').resize((320, 180), Image.Resampling.BOX)


def same_frame(previous, current):
    if previous is None:
        return False
    delta = ImageChops.difference(previous, current)
    if delta.getbbox() is None:
        return True
    if max(ImageStat.Stat(delta).mean) > 1.6:
        return False
    tiles = delta.resize((40, 30), Image.Resampling.BOX)
    return max(max(channel) for channel in tiles.getextrema()) <= 8


_PTS = re.compile(r'\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-\d.e+]+)', re.I)


def decoded_frames(source, start_ms, end_ms, step_ms, directory, cancel):
    """Decode in bounded chunks. Timestamps are the selected frames' own PTS, not ordinal/fps."""
    tool = media_tool('ffmpeg')
    chunk = step_ms * max(1, min(16, 30_000//step_ms))
    for begin in range(start_ms, end_ms, chunk):
        if cancel.is_set():
            raise ScanCancelled()
        with tempfile.TemporaryDirectory(dir=directory) as work:
            work = Path(work)
            bound = min(end_ms, begin+chunk)
            graph = (f'select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{step_ms/1000-0.000001}),'
                     'scale=w=min(iw\\,1600):h=min(ih\\,1080):force_original_aspect_ratio=decrease,showinfo')
            args = [tool, '-nostdin', '-hide_banner', '-loglevel', 'info', '-ss', str(begin/1000), '-t', str((bound-begin)/1000),
                    '-i', str(source), '-map', '0:v:0', '-an', '-sn', '-dn', '-vf', graph, '-fps_mode', 'passthrough',
                    '-threads', '2', '-q:v', '2', str(work/'frame_%04d.jpg')]
            with (work/'pts.log').open('w+b') as output:
                with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=output,
                                      **hidden_subprocess_kwargs()) as process:
                    try:
                        for _ in range(450):
                            if cancel.wait(.1):
                                raise ScanCancelled()
                            if process.poll() is not None:
                                break
                        else:
                            raise TimeoutError('视频采样超时')
                    finally:
                        if process.poll() is None:
                            process.kill()
                    if process.returncode:
                        raise RuntimeError('FFmpeg 无法读取该视频的画面')
                output.seek(0)
                times = [begin+round(1000*float(match)) for match in _PTS.findall(output.read().decode('utf8', 'replace'))]
            files = sorted(work.glob('frame_*.jpg'))
            if len(files) != len(times):
                raise RuntimeError('采样帧和 PTS 不一致；未建立索引')
            for stamp, file in zip(times, files):
                if begin <= stamp < bound:
                    yield stamp, file


def scan_identity(source, start_ms, end_ms, step_ms, backend, region=None, skip_bottom=0.):
    source = Path(source).resolve(strict=True)
    stat = source.stat()
    identity = [3, os.path.normcase(str(source)), stat.st_size, stat.st_mtime_ns, start_ms, end_ms, step_ms, backend.cache_id]
    region, skip_bottom = clean_area(region, skip_bottom)
    if region is not None or skip_bottom:
        # Only a limited scan says so: an index of the whole picture keeps its old identity.
        identity.append(['area', list(region) if region else None, skip_bottom])
    return identity


def clean_area(region=None, skip_bottom=0.):
    """(region, skip): the part of the picture to read as (x, y, w, h) fractions, None for all of
    it, and how much of the bottom to leave out (the burned-in subtitle band), 0 to 0.6."""
    box = _box(region) if region is not None else None
    if box is not None and box[2]*box[3] >= .999:
        box = None
    try:
        skip = round(max(0., min(.6, float(skip_bottom or 0))), 4)
    except (TypeError, ValueError):
        skip = 0.
    return box, skip


def read_area(backend, path, cancel, region=None, skip_bottom=0., scratch=None):
    """OCR only ``region`` of the picture, with the bottom ``skip_bottom`` of the frame blacked out;
    boxes come back in whole-frame fractions and a line whose middle is in the skipped band is
    dropped (2026-12-09, user: 框选 ROI 与「跳过底部主字幕带」)."""
    region, skip = clean_area(region, skip_bottom)
    if region is None and not skip:
        return tuple(backend.recognize(Path(path), cancel))
    x, y, w, h = region or (0., 0., 1., 1.)
    band = 1. - skip
    with Image.open(path) as image:
        picture = image.convert('RGB')
    width, height = picture.size
    left, top = round(x*width), round(y*height)
    right, bottom = max(left+1, round((x+w)*width)), max(top+1, round((y+h)*height))
    crop = picture.crop((left, top, right, bottom))
    if skip:
        cut = round(band*height) - top
        if cut <= 0:
            return ()
        if cut < crop.height:
            crop.paste((0, 0, 0), (0, cut, crop.width, crop.height))
    handle, name = tempfile.mkstemp(suffix='.png', prefix='area-', dir=scratch)
    os.close(handle)
    try:
        crop.save(name)
        lines = backend.recognize(Path(name), cancel)
    finally:
        Path(name).unlink(missing_ok=True)
    kept, cw, ch = [], (right-left)/width, (bottom-top)/height
    for line in lines:
        box = line.box
        if box is not None:
            box = _box((left/width + box[0]*cw, top/height + box[1]*ch, box[2]*cw, box[3]*ch))
            if box is not None and box[1] + box[3]/2 >= band:
                continue
        kept.append(replace(line, box=box))
    return tuple(kept)


def _location(cache, identity):
    return Path(cache) / hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def _register_scan(root, identity, frames):
    from ..storage.storage_service import register_cache
    for path in {root / 'index.json', *(root / Path(f.thumbnail).name for f in frames)}:
        register_cache(path, 'thumbnail', producer='visual_ocr', source=str(identity[1]))


def load_cached(cache, identity):
    root = _location(cache, identity)
    try:
        data = json.loads((root/'index.json').read_text(encoding='utf8'))
        if data['identity'] != identity:
            return None
        frames = []
        for row in data['frames']:
            name = row['thumbnail']
            if not re.fullmatch(r'[a-f0-9]{64}\.jpg', name) or not (root/name).is_file():
                return None
            frames.append(FrameRecord(row['at_ms'], row['last_ms'], str(root/name), tuple(_stored_line(line) for line in row['lines'])))
        return ScanResult(tuple(frames), data['samples'], data['backend'], tuple(data['languages']), True)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def has_boxes(result):
    """False when the index has text but no line says where it is (written before boxes existed)."""
    lines = [line for frame in result.frames for line in frame.lines]
    return not lines or any(line.box is not None for line in lines)


def scan_video(source, start_ms, end_ms, *, cache, step_ms=2000, backend=None, cancel=None,
               progress=None, decoder=decoded_frames, region=None, skip_bottom=0., require_boxes=False):
    if start_ms < 0 or end_ms <= start_ms or not 250 <= step_ms <= 30_000:
        raise ValueError('区间须非空；采样步长须为 0.25–30 秒')
    backend = backend or select_backend()
    region, skip_bottom = clean_area(region, skip_bottom)
    area = dict(region=region, skip_bottom=skip_bottom) if region is not None or skip_bottom else {}
    identity = scan_identity(source, start_ms, end_ms, step_ms, backend, **area)
    cancel = cancel or threading.Event()
    existing = load_cached(cache, identity)
    if existing is not None and (not require_boxes or has_boxes(existing)):
        _register_scan(_location(cache, identity), identity, existing.frames)
        return existing
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    root = _location(cache, identity)
    frames, count, previous = [], 0, None
    with tempfile.TemporaryDirectory(dir=cache, prefix='scan-') as staging:
        staging = Path(staging)
        iterator = decoder(source, start_ms, end_ms, step_ms, staging, cancel)
        try:
            for stamp, path in iterator:
                if cancel.is_set():
                    raise ScanCancelled()
                with Image.open(path) as image:
                    current = signature(image)
                count += 1
                if same_frame(previous, current) and stamp-frames[-1].last_ms <= step_ms*1.6:
                    frames[-1] = replace(frames[-1], last_ms=stamp)
                else:
                    lines = read_area(backend, path, cancel, region, skip_bottom, staging)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()+'.jpg'
                    if not (staging/digest).exists():
                        shutil.copyfile(path, staging/digest)
                    frames.append(FrameRecord(stamp, stamp, digest, tuple(lines)))
                    previous = current
                if progress:
                    progress(stamp, count, len(frames))
        finally:
            if hasattr(iterator, 'close'):
                iterator.close()
            backend.close()
        if cancel.is_set():
            raise ScanCancelled()
        if not count:
            raise ValueError('所选区间没有可解码的视频帧')
        if identity != scan_identity(source, start_ms, end_ms, step_ms, backend, **area):
            raise RuntimeError('扫描期间素材已改变；请重新扫描')
        data = dict(identity=identity, backend=backend.name, languages=backend.languages,
                    samples=count, frames=[asdict(frame) for frame in frames])
        manifest = staging/'index.json'
        manifest.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf8')
        root.mkdir(exist_ok=True)
        for thumb in staging.glob('*.jpg'):
            os.replace(thumb, root/thumb.name)
        os.replace(manifest, root/'index.json')
    _register_scan(root, identity, frames)
    return ScanResult(tuple(replace(frame, thumbnail=str(root/frame.thumbnail)) for frame in frames),
                      count, backend.name, tuple(backend.languages))
