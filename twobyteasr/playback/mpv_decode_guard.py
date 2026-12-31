"""Use one software decode on a natural load after a confirmed D3D11 failure.

Only the mpv actor reads this instance's private log. No renderer, resolution,
driver preferences or persistent fallback state are changed.
"""
from __future__ import annotations

import re


_LIMIT = 65536
_CONTEXT = 512*1024
_LOAD = re.compile(rb'^\[\s*\d+\.\d+\]\[d\]\[cplayer\] Run command: loadfile,', re.M)
_DECODER = re.compile(rb'^\[\s*\d+\.\d+\]\[i\]\[vd\] Using (?:hardware|software) decoding.*$', re.M)
_FAILURE = re.compile(
    rb'^\[\s*(\d+\.\d+)\]\[e\]\[ffmpeg/video\] ([\w-]+): Failed to begin frame: '
    rb'0x(?:8000000a|8007000e)\r?\n'
    rb'\[\s*\d+\.\d+\]\[e\]\[ffmpeg/video\] \2: hardware accelerator failed to decode picture\r?\n',
    re.M | re.I,
)


def failed_frame_offset(data: bytes) -> int | None:
    """Only accept complete diagnostic lines under this load's active decoder."""
    load = next(reversed(list(_LOAD.finditer(data))), None)
    if load is None:
        return None
    decoder = next(reversed(list(_DECODER.finditer(data, load.end()))), None)
    if not decoder or not decoder.group().rstrip().endswith(b'Using hardware decoding (d3d11va).'):
        return None
    failure = _FAILURE.search(data, decoder.end())
    return failure.end() if failure else None


class DecodeGuard:
    """An observed fault is consumed only after the file-local command is accepted."""

    def __init__(self, path):
        self.path = path
        self._consumed = 0
        self.count = 0
        self.last_epoch = None

    def prepare(self, command):
        if len(command) not in (3, 5) or command[:1] != ['loadfile']:
            return command, None
        if len(command) == 5 and (not isinstance(command[4], dict) or 'hwdec' in command[4]):
            return command, None
        try:
            with open(self.path, 'rb') as stream:
                size = stream.seek(0, 2)
                if size <= self._consumed:
                    return command, None
                start = max(self._consumed, size - _LIMIT)
                stream.seek(start)
                tail=stream.read(size-start)
                failure=failed_frame_offset(tail)
                # A cold GPU load can log over 100 KiB of shader details
                # before its first frame. The incident must still be recent.
                if failure is None and start>self._consumed and _FAILURE.search(tail):
                    boundary=max(self._consumed,size-_CONTEXT)
                    stream.seek(boundary)
                    failure=failed_frame_offset(stream.read(start-boundary)+tail)
                    if failure is not None and boundary+failure<=start:
                        return command,None
                    start=boundary
        except OSError:
            return command, None
        if failure is None:
            return command, None
        options = command[4] if len(command) == 5 else {}
        index = command[3] if len(command) == 5 else -1
        return [*command[:3], index, dict(options, hwdec='no')], start + failure

    def accepted(self, offset, epoch):
        self._consumed = offset
        self.count += 1
        self.last_epoch = epoch
