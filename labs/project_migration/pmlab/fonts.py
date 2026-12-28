"""Font files that hold the names and the weight of a face, and no glyphs.

The project code reads a face's identity (``name``, ``OS/2``, ``head``) to normalise a caption style. It draws nothing
while a project is opened or saved, so the 34 MB of real outlines are not needed. The values below are those of the
released Source Han Sans SC faces.
"""
from __future__ import annotations

import struct
from pathlib import Path

_FACES = {
    "SourceHanSansSC-Heavy.otf": ("Heavy", 900, "思源黑体 Heavy"),
    "SourceHanSansSC-Medium.otf": ("Medium", 500, "思源黑体 Medium"),
}


def _identity(style: str, weight: int, chinese: str) -> bytes:
    full = f"Source Han Sans SC {style}"
    names = [(3, 1, 0x409, 1, full), (3, 1, 0x409, 2, "Regular"), (3, 1, 0x409, 4, full),
             (3, 1, 0x409, 6, f"SourceHanSansSC-{style}"), (3, 1, 0x409, 16, "Source Han Sans SC"),
             (3, 1, 0x409, 17, style), (3, 1, 0x804, 1, chinese), (3, 1, 0x804, 2, "Regular"),
             (3, 1, 0x804, 4, chinese), (3, 1, 0x804, 16, "思源黑体"), (3, 1, 0x804, 17, style)]
    records, strings = b"", b""
    for platform, encoding, language, kind, text in names:
        data = text.encode("utf-16-be")
        records += struct.pack(">6H", platform, encoding, language, kind, len(data), len(strings))
        strings += data
    name = struct.pack(">3H", 0, len(names), 6 + len(records)) + records + strings
    os2 = bytearray(96)
    struct.pack_into(">H", os2, 4, weight)
    struct.pack_into(">HH", os2, 74, 1160, 288)
    head = bytearray(54)
    struct.pack_into(">H", head, 18, 1000)
    tables = [(b"OS/2", bytes(os2)), (b"head", bytes(head)), (b"name", name)]
    offset = 12 + 16 * len(tables)
    directory, body = b"", b""
    for tag, data in tables:
        directory += tag + struct.pack(">3I", 0, offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    return b"OTTO" + struct.pack(">4H", len(tables), 32, 1, 16) + directory + body


def write_identities(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for filename, face in _FACES.items():
        (folder / filename).write_bytes(_identity(*face))
