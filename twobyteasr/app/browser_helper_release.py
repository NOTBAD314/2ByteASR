"""Build the unpacked Chromium release from the shipped helper assets."""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

from ..storage.atomic_files import write_bytes_atomic

CHROMIUM_FILES = (
    "common.js", "icon.png", "popup.css", "popup.html", "popup.js", "worker.js",
    "_locales/en/messages.json", "_locales/zh_CN/messages.json", "_locales/zh_TW/messages.json",
    "fonts/MaokenAssortedSans.woff2", "fonts/MaokenAssortedSans-OFL.txt",
    "INSTALL.zh-CN.md", "INSTALL.zh-TW.md",
)
EXTENSION_ID = "gnhdebdclianhhghhomcankgbbapkkom"


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def chromium_archive(assets: Path) -> tuple[str, bytes, dict]:
    helper = assets / "browser-helper"
    manifest = json.loads((helper / "manifest.json").read_bytes())
    version = manifest["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or manifest.get("manifest_version") != 3:
        raise ValueError("Invalid Chromium release version")
    public_key = base64.b64decode(manifest["key"], validate=True)
    digest = hashlib.sha256(public_key).hexdigest()[:32]
    extension_id = "".join(chr(ord("a") + int(char, 16)) for char in digest)
    origins = json.loads((assets / "browser-helper-host.json").read_bytes())["allowed_origins"]
    if extension_id != EXTENSION_ID or origins != [f"chrome-extension://{extension_id}/"]:
        raise ValueError("Chromium public key or host origin changed")
    manifest.pop("browser_specific_settings", None)
    manifest["background"].pop("scripts", None)
    entries = {name: (helper / name).read_bytes() for name in CHROMIUM_FILES}
    entries["manifest.json"] = _json_bytes(manifest)
    release = {
        "version": version,
        "extension_id": extension_id,
        "browsers": ["Chrome", "Edge", "Brave"],
        "desktop_protocols": {"legacy": 1, "full": 2},
        "legacy_modes": ["both", "subtitles", "recognize"],
        "full_modes": ["both", "video", "audio", "subtitles", "recognize"],
        "files": {name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                  for name, data in sorted(entries.items())},
    }
    entries["RELEASE.json"] = _json_bytes(release)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return f"2ByteASR-Browser-Helper-Chromium-v{version}.zip", output.getvalue(), release


def publish_chromium(assets: Path, output: Path) -> Path:
    name, data, release = chromium_archive(assets)
    path = write_bytes_atomic(output / name, data)
    digest = hashlib.sha256(data).hexdigest()
    write_bytes_atomic(path.with_suffix(".sha256"), f"{digest}  {name}\n".encode("ascii"))
    write_bytes_atomic(path.with_suffix(".release.json"), _json_bytes(
        {**release, "archive": name, "archive_sha256": digest, "archive_bytes": len(data)}))
    return path
