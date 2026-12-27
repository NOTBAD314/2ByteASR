"""MOSI visual chat. The bytes checked here are the bytes written to HTTP."""
from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .mosi_asr import API_BASE, normalize_api_base
from ..storage.half_characters import whole_reply
from .usage_ledger import Attempt
from ..system.platform_media import ffmpeg_tool
from ..system.processes import hidden_subprocess_kwargs

MODEL = 'nex-n2.6'
MAX_BODY_BYTES = 10 * 1024 * 1024
RATES = ('0.138', '0.48', '1.68')
MAX_CLIP_MS = 30_000


class RequestBudgetError(ValueError):
    """No supported media representation fits the complete request."""


@dataclass(frozen=True)
class FrameImage:
    time_ms: int
    image: object = field(repr=False)


@dataclass(frozen=True)
class Clip:
    path: Path
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class PreparedRequest:
    body: bytes = field(repr=False)
    mode: str
    frame_times: tuple[int, ...] = ()


@dataclass(frozen=True)
class StoredSheet:
    path: Path
    size: int
    digest: bytes
    frame_times: tuple[int, ...]

    def load(self):
        if not 0 < self.size <= MAX_BODY_BYTES or self.path.stat().st_size != self.size:
            raise RequestBudgetError('拼图请求大小已变化；未发送。')
        with self.path.open('rb') as source:
            body = source.read(self.size + 1)
        if len(body) != self.size or hashlib.sha256(body).digest() != self.digest:
            raise ValueError('拼图与确认的内容不一致；未发送。')
        return PreparedRequest(body, 'sheet', self.frame_times)


class SheetBatch:
    """Freeze the exact consented bodies on disk, not a whole film's base64 in RAM."""
    mode = 'sheet'

    def __init__(self, cache):
        Path(cache).mkdir(parents=True, exist_ok=True)
        self._directory = tempfile.TemporaryDirectory(prefix='nex-send-', dir=cache)
        self.entries = []

    def add(self, scope, request):
        size = len(request.body)
        if request.mode != 'sheet' or not 0 < size <= MAX_BODY_BYTES:
            raise RequestBudgetError('单批完整拼图请求必须在 10 MiB 以内；未发送。')
        path = Path(self._directory.name) / f'{len(self.entries):06}.json'
        path.write_bytes(request.body)
        self.entries.append((scope, StoredSheet(path, size, hashlib.sha256(request.body).digest(), request.frame_times)))

    def close(self):
        self._directory.cleanup()


def clock(ms):
    seconds, milli = divmod(int(ms), 1000)
    hours, rest = divmod(seconds, 3600)
    minute, second = divmod(rest, 60)
    return f'{hours:02}:{minute:02}:{second:02}.{milli:03}'


def evenly(items, count):
    if len(items) <= count:
        return tuple(items)
    return tuple(items[round(index * (len(items)-1) / (count-1))] for index in range(count))


def _rgb(source):
    from PIL import Image, ImageOps
    if isinstance(source, Image.Image):
        return ImageOps.exif_transpose(source).convert('RGB')
    with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as opened:
        return ImageOps.exif_transpose(opened).convert('RGB')


def contact_sheet(frames, tile_width=768):
    """Keep aspect ratios; labels sit on their own band, not on game UI text."""
    from PIL import Image, ImageDraw, ImageFont
    if not 1 <= len(frames) <= 12:
        raise ValueError('拼图需要 1–12 帧')
    columns = min(len(frames), 2 if len(frames) <= 6 else 3)
    height = tile_width * 9 // 16
    canvas = Image.new('RGB', (columns*tile_width, math.ceil(len(frames)/columns)*(height+34)), '#131b28')
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype('DejaVuSans.ttf', 22)
    except OSError:
        font = ImageFont.load_default()
    for index, frame in enumerate(frames):
        image = _rgb(frame.image)
        image.thumbnail((tile_width, height), Image.Resampling.LANCZOS)
        left, top = index % columns * tile_width, index // columns * (height+34)
        canvas.paste(image, (left+(tile_width-image.width)//2, top+(height-image.height)//2))
        draw.text((left+8, top+height+4), f'F{index+1:02}  {clock(frame.time_ms)}', font=font, fill='white')
    return canvas


def media_tool(name):
    path = ffmpeg_tool(name)
    if path.is_file():
        return str(path)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f'未找到 {name}；请检查本地媒体工具。')
    return found


def _run(arguments, timeout=30):
    return subprocess.run(arguments, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                          timeout=timeout, **hidden_subprocess_kwargs()).stdout


def _video_versions(clip, scratch):
    length = clip.end_ms-clip.start_ms
    if clip.start_ms < 0 or not 0 < length <= MAX_CLIP_MS:
        raise ValueError('请选择不超过 30 秒的短片段')
    tool = media_tool('ffmpeg')
    prefix = [tool, '-nostdin', '-v', 'error', '-y', '-ss', str(clip.start_ms/1000), '-i', str(clip.path)]
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        output = Path(directory) / 'silent.mp4'
        for width, fps, crf in ((960, 8, 24), (640, 4, 30)):
            try:
                _run(prefix + ['-t', str(length/1000), '-map', '0:v:0', '-an', '-sn', '-dn', '-map_metadata', '-1',
                               '-map_chapters', '-1', '-vf', f'fps={fps},scale=min(iw\\,{width}):-2:force_divisible_by=2,pad=ceil(iw/2)*2:ceil(ih/2)*2',
                               '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-threads', '2', '-preset', 'veryfast',
                               '-crf', str(crf), '-movflags', '+faststart', str(output)])
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                continue
            if output.is_file() and 0 < output.stat().st_size <= MAX_BODY_BYTES * 3 // 4:
                yield 'video', output.read_bytes()
        frames = []
        for index in range(min(6, max(1, math.ceil(length/500)))):
            time_ms = clip.start_ms + length * index // min(6, max(1, math.ceil(length/500)))
            try:
                image = _run([tool, '-nostdin', '-v', 'error', '-ss', str(time_ms/1000), '-i', str(clip.path),
                              '-map', '0:v:0', '-frames:v', '1', '-vf', 'scale=min(iw\\,960):-2',
                              '-f', 'image2pipe', '-c:v', 'mjpeg', 'pipe:1'], 12)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                continue
            if image:
                frames.append(FrameImage(time_ms, image))
        if frames:
            yield 'sheet', tuple(frames)


def _url(value):
    parsed = urlsplit(value)
    host = parsed.hostname or ''
    if parsed.scheme not in ('https', 'http') or not host or parsed.username or parsed.password:
        raise ValueError('需要公网 HTTP(S) 媒体地址')
    try:
        private = not ipaddress.ip_address(host).is_global
    except ValueError:
        private = '.' not in host or host.lower().rstrip('.').endswith(('.localhost', '.local', '.internal'))
    if private:
        raise ValueError('不接受本机或内网媒体地址')
    return value


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def prepare_request(prompt, *, frames=(), image=None, video=None, max_tokens=1024,
                    limit=MAX_BODY_BYTES, scratch=None):
    """Prepare exactly one call. Clip inputs always strip audio and non-video streams."""
    if not str(prompt).strip() or not 1 <= max_tokens <= 8192:
        raise ValueError('需要提示词及有效的输出长度')
    if sum((bool(frames), image is not None, video is not None)) > 1:
        raise ValueError('每次选择一种视觉输入')
    limit = min(MAX_BODY_BYTES, int(limit))
    def body(kind='', url=''):
        content = [{'type': 'text', 'text': prompt}]
        if kind:
            content.append({'type': kind, kind: {'url': url}})
        return _encoded({'model': MODEL, 'messages': [{'role': 'user', 'content': content if kind else prompt}], 'max_tokens': max_tokens})
    def checked(data, mode, times=()):
        if len(data) > limit:
            raise RequestBudgetError('完整请求超过预算；请缩短文字或缩小区间。未发送。')
        return PreparedRequest(data, mode, tuple(times))
    text = checked(body(), 'text')
    def inline(kind, mime, raw, mode, times=()):
        head = f'data:{mime};base64,'
        if len(body(kind, head)) + 4*((len(raw)+2)//3) > limit:
            return None
        return checked(body(kind, head+base64.b64encode(raw).decode('ascii')), mode, times)
    def fit_image(picture, mode, times=()):
        from PIL import Image
        for width, quality in ((4096, 92), (2304, 85), (1536, 75), (1024, 65), (640, 55), (320, 45)):
            picture.thumbnail((width, width), Image.Resampling.LANCZOS)
            stream = io.BytesIO()
            picture.save(stream, 'JPEG', quality=quality)
            result = inline('image_url', 'image/jpeg', stream.getvalue(), mode, times)
            if result:
                return result
        raise RequestBudgetError('缩小图片后仍超出完整请求预算。未发送。')
    if frames:
        selected = evenly(frames, 12)
        return fit_image(contact_sheet(selected), 'sheet', (frame.time_ms for frame in selected))
    value = video if video is not None else image
    if value is None:
        return text
    kind = 'video_url' if video is not None else 'image_url'
    if isinstance(value, str) and value.startswith(('https://', 'http://')):
        return checked(body(kind, _url(value)), 'video' if video is not None else 'image')
    if isinstance(value, str) and value.startswith('data:'):
        header, separator, encoded = value.partition(',')
        allowed = ('video/mp4', 'video/webm') if video is not None else ('image/jpeg', 'image/png', 'image/webp')
        if not separator or header not in {f'data:{mime};base64' for mime in allowed}:
            raise ValueError('不支持的媒体 data URI')
        raw = base64.b64decode(encoded, validate=True)
        result = inline(kind, header[5:-7], raw, 'video' if video is not None else 'image')
        if result:
            return result
        if image is not None:
            return fit_image(_rgb(raw), 'image')
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            source = Path(directory) / ('clip.webm' if 'webm' in header else 'clip.mp4')
            source.write_bytes(raw)
            return prepare_request(prompt, video=source, max_tokens=max_tokens, limit=limit, scratch=scratch)
    if image is not None:
        return fit_image(_rgb(image), 'image')
    if not isinstance(video, Clip):
        source = Path(video)
        duration = float(_run([media_tool('ffprobe'), '-v', 'error', '-show_entries', 'format=duration',
                               '-of', 'default=nw=1:nk=1', str(source)], 10))
        video = Clip(source, 0, math.ceil(duration*1000))
    versions = _video_versions(video, scratch)
    try:
        for mode, media in versions:
            if mode == 'sheet':
                return fit_image(contact_sheet(media), mode, [frame.time_ms for frame in media])
            result = inline('video_url', 'video/mp4', media, mode)
            if result:
                return result
    finally:
        versions.close()
    raise RequestBudgetError('无法在请求预算内读取短片或关键帧。未发送。')


class NexMultimodalClient:
    def __init__(self, api_key, base_url=API_BASE, *, post=None):
        self.endpoint = normalize_api_base(str(base_url).removesuffix('/chat/completions')) + '/chat/completions'
        self._key = api_key
        self._post = post

    def complete(self, prepared):
        import requests
        if not self._key:
            raise ValueError('请先在 API 设置中配置 MOSS (MOSI) 的密钥')
        if not 0 < len(prepared.body) <= MAX_BODY_BYTES:
            raise RequestBudgetError('完整请求超过 10 MiB。未发送。')
        attempt = Attempt(endpoint=self.endpoint, provider='mosi_moss_pro', model=MODEL,
                          stage='visual_context', mode=prepared.mode)
        official = urlsplit(self.endpoint)
        known = official.scheme == 'https' and official.hostname == 'api.mosi.cn' and official.port in (443, None)
        attempt.row['price'] = dict(known=known, source='https://platform.moss.cn/docs/models/nex-n2.6',
                                    verified_at='2026-12-02', version='mosi-nex-2026-12-02', model=MODEL,
                                    applied_at=attempt.row['at'], currency='CNY', rates_low=list(RATES),
                                    rates_high=list(RATES), reason='' if known else '自定义端点的实际费率未知')
        diagnostics, error = {}, 'transport_error'
        attempt.start()
        try:
            reply = (self._post or requests.post)(self.endpoint, data=prepared.body, timeout=(8, 60),
                     allow_redirects=False, headers={'Authorization': f'Bearer {self._key}', 'Content-Type': 'application/json'})
            diagnostics['http_status'] = reply.status_code
            if not 200 <= reply.status_code < 300:
                error = 'http_error'
                raise RuntimeError(f'MOSI HTTP {reply.status_code}；未自动重试。')
            error = 'invalid_response'
            data = reply.json()
            diagnostics['raw_usage'] = data.get('usage') or {}
            content = whole_reply(data['choices'][0]['message']['content'])
            if not isinstance(content, str) or not content.strip():
                raise ValueError('MOSI 没有返回文本')
            error = ''
            return content
        except requests.RequestException as exc:
            raise RuntimeError('MOSI 连接失败或超时；未自动重试。') from exc
        finally:
            attempt.finish(diagnostics, error=error)
