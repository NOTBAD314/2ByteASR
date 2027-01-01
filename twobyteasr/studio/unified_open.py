"""Import into the isolated full Studio. The selected original is never a save target."""
from __future__ import annotations

from ..system import studio_mode

import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4

from .document_client import DocumentClient, native_file


def isolated_home() -> Path:
    """Require the sandbox's startup receipt before accepting a project."""
    home = Path(os.environ.get("TWOBYTE_UNIFIED_HOME", ""))
    data = Path(os.environ.get("2BYTEASR_USER_DATA_ROOT", ""))
    if (not home.is_absolute() or not data.is_absolute()
            or not (home / f"roots-{os.getpid()}.json").is_file()
            or not data.resolve().is_relative_to(home.resolve())):
        raise RuntimeError("Rust Studio 需要独立的数据目录，请从试用入口启动。")
    return home.resolve()


def _copy_attached(source: Path, target: Path):
    """Copy only a named file, never recurse through the user's folder or follow links."""
    if source.resolve() != source or not source.is_file():
        raise OSError(f"工程附件缺失或指向其他位置，未导入：{source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def _clip_files(payload, source, target):
    from ..projects.studio_project import _journal_in, _named_documents
    from ..puppet import store

    original = store.project_folder_for(source)
    named = _named_documents(payload)
    journal = _journal_in(payload)

    def transfer(folder, sha, ext):
        if not isinstance(sha, str) or not re.fullmatch(r'[a-f0-9]{64}', sha):
            raise ValueError("工程附件名称无效，未导入。")
        rel = Path(folder) / (sha + ext)
        path = target.parent / rel
        if not path.exists():
            _copy_attached(original / rel, path)
        return path

    if 'puppet' in named or (journal and (original/'puppets').is_dir()):
        from ..puppet.project_io import _history_docs, referenced_docs

        for sha in referenced_docs(payload) | _history_docs(journal, original):
            doc = store._load(transfer('puppets', sha, store.DOC_SUFFIX), sha)
            if doc is None:
                raise ValueError("木偶文档无法读取，未导入。")
            for item in doc['textures']:
                digest = item['sha256']
                if not store._texture_intact(transfer('puppets/textures', digest, '.png'), digest):
                    raise ValueError("木偶贴图校验失败，未导入。")
    if 'paint' in named or (journal and (original/'paints').is_dir()):
        from ..playback import paint_store as paint

        pending = paint.referenced(payload) | paint._history(journal, [original/'paints'])
        done = set()
        while pending:
            sha = pending.pop()
            path = transfer('paints', sha, paint.SUFFIX)
            data = json.loads(paint._unpacked(path.name, path.read_bytes()))
            if data.get('format') != '2bpaint' or data.get('version') != 1:
                raise ValueError("不支持的画稿版本，未导入。")
            done.add(sha)
            pending.update(set(data['blocks']) - done)
            for key, suffix in (('presets', paint.PRESET_SUFFIX), ('stills', paint.STILL_SUFFIX)):
                for digest in data.get(key, ()):
                    part = transfer('paints', digest, suffix)
                    paint._unpacked(part.name, part.read_bytes())
    if 'code' in named or (journal and (original/'codeclips').is_dir()):
        from ..playback import code_store

        pages, films = code_store._named(payload, None)
        old, _ = code_store._named({}, journal)
        for sha in pages | {s for s in old if (original/'codeclips'/f'{s}.html').is_file()}:
            if code_store._page(transfer('codeclips', sha, '.html'), sha) is None:
                raise ValueError("代码片段校验失败，未导入。")
        for digest in films:
            transfer('codeclips', digest, '.mkv')


def _restore_inline_evidence(source, target, field, ref, project_id):
    """Only recover the named bytes in the unpublished copy. Never repair the original."""
    from ..projects import recognition_evidence_store as blobs
    import hashlib

    if not project_id or field not in blobs.FIELDS | {'asr_evidence'}:
        return False
    candidates = (source.with_name(source.name + '.bak'),
                  source.parent / 'backup' / f'{source.stem}.previous{source.suffix}')
    for backup in candidates:
        try:
            if backup.is_symlink() or backup.resolve() != backup or not backup.is_file():
                continue
            raw = backup.read_bytes()
            if raw.startswith(b'2BYTES'):
                from ..storage.studio_checkpoint import decode
                saved = decode(raw)
            else:
                saved = json.loads(raw)
            if not isinstance(saved,dict) or saved.get('project_id') != project_id:
                continue
            owner = saved if field == 'asr_evidence' else saved.get('generation_metadata')
            if not isinstance(owner,dict) or field not in owner:
                continue
            content = blobs.encoded(owner[field])
            if len(content) != ref['bytes'] or hashlib.sha256(content).hexdigest() != ref['sha256']:
                continue
        except (OSError, ValueError, TypeError):
            continue
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            restored = blobs._write_encoded(Path(tmp), content)
            if not restored or restored['file'] != ref['file']:
                return False
            item = blobs.field_path(Path(tmp), ref)
            os.replace(item, target)
        blobs._record('project.evidence_restored_in_copy', ref['file'], field=field)
        return True
    return False


def _copy_attachments(source: Path, target: Path) -> bool:
    """Read metadata from the staged JSON only. Loading the original could repair it in place."""
    from ..projects.project_read_cache import read_payload
    from ..projects.recognition_evidence_store import DAMAGED, KEY, evidence_folder, field_path, _verify_existing
    from ..projects.studio_project import _autosave_overlay_path, _autosave_overlay, _apply_autosave_overlay

    payload = read_payload(target, defer_journal=True)
    from ..projects.project_compatibility import check_disk_fields
    check_disk_fields(payload)
    manifest = payload.get(KEY)
    if manifest:
        for field, ref in manifest['fields'].items():
            copy = field_path(target.parent, ref)
            if not copy.exists():  # A native Worker may already have materialised the evidence.
                original = field_path(evidence_folder(source, ref), ref)
                if original.is_symlink() or original.resolve() != original:
                    raise ValueError('识别证据附件路径异常，未导入。')
                if original.exists():
                    _copy_attached(original, copy)
            def verify():
                stat = copy.stat()
                _verify_existing(copy, ref['sha256'], ref['bytes'], (stat.st_ino, stat.st_mtime_ns, stat.st_size))
            try:
                verify()
            except (FileNotFoundError, *DAMAGED):
                if not _restore_inline_evidence(source, copy, field, ref, payload.get('project_id')):
                    raise
                verify()
    overlay = _autosave_overlay_path(source)
    if overlay.is_file():
        _copy_attached(overlay, _autosave_overlay_path(target))
        update = _autosave_overlay(target, payload)
        if update is None:
            raise ValueError("自动恢复侧档与工程不匹配，未导入。")
        payload = _apply_autosave_overlay(payload, update)
    if 'portable_archive_v1' in (payload.get('studio_state') or {}):
        from ..projects.portable_project import import_files
        import_files(payload, source, target)
    _clip_files(payload, source, target)
    return 'portable_archive_v1' in (payload.get('studio_state') or {})


def editable_copy(path, *, register=False) -> Path:
    """Publish the copy and its attachments together, in a new project directory."""
    from ..projects.studio_project import project_library_root, register_recent_project
    from ..projects.project_read_cache import identity

    home = None if studio_mode.daily() else isolated_home()
    source = Path(path).expanduser().resolve(strict=True)
    origin = identity(source)
    library = project_library_root().resolve()
    if home is not None and not library.is_relative_to(home):
        raise RuntimeError("工程库不在隔离目录，已停止创建副本。")
    library.mkdir(parents=True, exist_ok=True)
    destination = library / uuid4().hex[:12]
    name = source.stem[:48] + " · Studio 副本.2byteproj"
    info = {}
    # Do not expose half-written projects to the library scanner.
    with tempfile.TemporaryDirectory(dir=home or library, prefix='.import-') as staging:
        target = Path(staging) / name
        native = native_file(source)
        if native:
            worker = Path(os.environ.get("TWOBYTE_DOCUMENT_EXE", ""))
            if not worker.is_absolute() or not worker.is_file():
                raise FileNotFoundError(f"找不到 Rust 工程核心：{worker}")
            with DocumentClient(source, exe=worker) as document:
                info = document.info
                result = document.request("legacy", path=target)
                if not target.stat().st_size or result["bytes"] != target.stat().st_size:
                    raise OSError("Rust 工程副本写入不完整。")
        else:
            shutil.copyfile(source, target)
        portable = _copy_attachments(source, target)
        # A sync can replace the bytes in place and restore the timestamp.
        # Only the Document worker intentionally emits a different encoding.
        candidate_mark = studio_mode.content_mark(target)
        if not native and candidate_mark != 'sha256-' + origin[-1]:
            raise OSError('工程副本和来源内容不一致，已停止复制。请确认原工程后重试。')
        if identity(source) != origin:
            raise OSError('复制期间原工程已变化，请重新打开。')
        Path(staging).rename(destination)
    copy = destination / name
    if studio_mode.daily():
        studio_mode.remember_import(copy, expected=candidate_mark)
        # Studio is editing a new copy. The unmodified original remains outside.
        from ..projects import before_upgrade
        before_upgrade.written(copy, mark=candidate_mark)
    if register:
        if portable:
            from ..projects.project_summary import read_project_summary
            summary = read_project_summary(copy)
            info = {'media': {'path': summary['source_media']}, 'counts': {'cue': summary['cue_count']}}
        register_recent_project(copy, name=copy.stem,
                                source_media=(info.get("media") or {}).get("path", ""),
                                cue_count=info.get("counts", {}).get("cue", 0))
    return copy


def prepare_open(parent, path):
    """Called by both Home and direct Studio navigation, before path-based readiness."""
    try:
        source = Path(path).expanduser().resolve()
        if studio_mode.daily():
            if studio_mode.editable(source):
                return source if isinstance(path, Path) else str(source)
            # Preserve older files byte for byte. The library shows the new copy
            # separately and the same path can pass through Home and Studio.
            return str(editable_copy(source))
        home = isolated_home()
        if source.is_relative_to(home) and not native_file(source):
            return source if isinstance(path, Path) else str(source)
        return str(editable_copy(source))
    except Exception as exc:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(parent, "无法打开工程副本", str(exc))
        return None
