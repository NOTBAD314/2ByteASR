"""Pinned Hy-MT downloads. Share the runtime transport, not its deletion policy."""
from __future__ import annotations

import hashlib
import io
import time
import uuid

from ..system.runtime_package_download import (
    CONTENT_RANGE, SourceFailed, SourcesExhausted, WheelDownload,
)


def selected_sources(model, choice):
    """A user choice is a label, never a URL. Explicit means no other probes."""
    if choice == 'auto':
        return model.sources
    matches = [s for s in model.sources if s['label'] == choice]
    if len(matches) != 1:
        raise ValueError('模型来源不在当前清单中，请重新选择')
    return matches


def verified_archive(stream, name, version, size, digest, check):
    """Keep the verified bytes for unpacking; never reopen a user-selected file."""
    expected = f'llama-{version}-bin-win-vulkan-x64.zip'
    if name != expected:
        raise ValueError(f'引擎版本或平台不符，请选择 {expected}')
    data = io.BytesIO()
    sha = hashlib.sha256()
    while True:
        check()
        block = stream.read(1 << 20)
        if not block:
            break
        if data.tell() + len(block) > size:
            raise ValueError('引擎包超过锁定大小')
        sha.update(block)
        data.write(block)
    if data.tell() != size or sha.hexdigest() != digest:
        raise ValueError(f'引擎 {version} 大小或 SHA-256 不符，未安装')
    check()
    data.seek(0)
    return data


class PinnedDownload(WheelDownload):
    """Keep valid prefixes across jobs; publish only after complete verification."""

    def __init__(self, *args, check, expected, **kwargs):
        super().__init__(*args, **kwargs)
        self.check = check
        self.expected = expected

    def _open(self, index, offset):
        self.check()
        self.reading = index
        self.emit('resume' if offset else 'connect', offset)
        expected = self.total
        try:
            reply = super()._open(index, offset)
        except SourceFailed as exc:
            # The generic wheel transport treats a shorter 416 as complete
            # and may unlink a longer partial. A pinned file cannot shrink.
            if exc.complete:
                self.total = expected
                raise SourceFailed('服务器拒绝断点范围', final=True) from exc
            raise
        try:
            self.check()
            headers = reply.headers
            if str(headers.get('Content-Encoding', 'identity')).lower() not in ('identity', ''):
                raise SourceFailed('来源未按原始字节传输', final=True)
            if (getattr(reply, 'status', None) or reply.getcode()) == 206:
                span = CONTENT_RANGE.fullmatch(headers.get('Content-Range', '').strip())
                length = headers.get('Content-Length')
                if (not span or int(span[2]) != self.total - 1 or
                        length is not None and str(length).strip() != str(self.total - offset)):
                    raise SourceFailed('来源返回的续传长度不符', final=True)
            return reply
        except BaseException:
            reply.close()
            raise

    def _progress(self, now, position, *, sample):
        self.check()
        super()._progress(now, position, sample=sample)

    def _failed(self, index, failure, gained):
        self.check()
        self.emit('retry', self._offset())
        try:
            super()._failed(index, failure, gained)
        except SourcesExhausted as exc:
            raise RuntimeError(f"{self.sources[index]['label']} 下载失败：{failure}。可换源后继续") from exc

    def _verified(self, path):
        self.check()
        size = path.stat().st_size
        if self.expected is not None and size != self.expected:
            return False
        self.emit('verify', size)
        sha = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(4 << 20), b''):
                self.check()
                sha.update(block)
        return sha.hexdigest() in self.hashes

    def _reject(self):
        # The prefix itself may be bad. Preserve it separately; don't retry
        # the same full corrupt file indefinitely or delete the old target.
        bad = self.folder / (self.name + '.' + uuid.uuid4().hex + '.rejected')
        self.partial.replace(bad)
        self.sidecar.unlink(missing_ok=True)
        raise RuntimeError('大小或 SHA-256 不符，已隔离错误文件。旧文件未替换，请换源重新下载')

    def fetch(self):
        self.check()
        if self.target.is_file() and self._verified(self.target):
            return
        self.total = self.expected
        if self.total is None:
            self._load_sidecar()
        if self.total and self._offset() > self.total:
            self._reject()
        self._download()
        if not self._verified(self.partial):
            self._reject()
        self.check()
        self.partial.replace(self.target)
        self.sidecar.unlink(missing_ok=True)
        self.emit('done', self.total)


def interruptible_sleep(seconds, check):
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        check()
        time.sleep(min(left, .1))
