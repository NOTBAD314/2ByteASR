"""Stage on the same volume and journal a complete set before making any member visible."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import uuid

from .queue_store import file_stamp, save_json, read_json

OWNER = ".2byteasr-batch.json"


def _new_file(source: Path, destination: Path):
    if os.name == "nt":
        source.rename(destination)  # Windows rejects an existing destination.
    else:
        os.link(source, destination)
        source.unlink()


def _owned(store, item):
    folder = store.folder(item)
    name = {"queue_id": store.id, "index": item.index}
    if not folder.exists():
        # Publish the ownership marker and the folder together, never an ownerless directory.
        incoming = store.output / f".batch-owner-{store.id}-{item.index}"
        incoming.mkdir(exist_ok=True)
        if incoming.resolve() != incoming or any(p.name != OWNER for p in incoming.iterdir()):
            raise ValueError("输出暂存位置已被占用")
        save_json(incoming / OWNER, name)
        incoming.rename(folder)
    elif (folder.resolve() != folder or not (folder / OWNER).is_file()
          or read_json(folder / OWNER) != name):
        raise FileExistsError(f"输出文件夹已被占用，原文件已保留 {folder}")
    return folder


def discard_incomplete_stage(store, item):
    if item.staging_id and not item.publishing:
        folder = _owned(store, item)
        stage = folder / (".batch-" + uuid.UUID(hex=item.staging_id).hex)
        if stage.exists():
            if stage.resolve() != stage:
                raise ValueError("暂存目录已被替换")
            shutil.rmtree(stage)
        item.staging_id = ""
        store.save(item)


def finish_publication(store, item):
    """A crash between two renames leaves a replayable manifest. Never replace foreign bytes."""
    pending = item.publishing
    if not pending:
        return
    folder = _owned(store, item)
    stage = folder / (".batch-" + uuid.UUID(hex=pending["stage"]).hex)
    if stage.resolve() != stage:
        raise ValueError("暂存目录已被替换")
    kind = pending["kind"]
    primary = store.paths(item)[kind]
    receipt = {}
    for relative, stamp in pending["files"].items():
        source, target = stage / relative, folder / relative
        if (not source.resolve().is_relative_to(stage) or not target.resolve().is_relative_to(folder)
                or source.resolve() != source or target.resolve() != target):
            raise ValueError("输出清单包含无效的相对路径")
        if source.exists():
            if file_stamp(source) != stamp:
                raise ValueError(f"暂存内容被改动，已停止发布 {source.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and os.path.samefile(source, target):  # POSIX link succeeded before exit
                source.unlink()
            elif target.exists() and item.receipts.get(kind, {}).get(str(target)) == file_stamp(target):
                # An intact companion survived while another member was removed by the user.
                source.unlink()
                stamp = file_stamp(target)
            else:
                _new_file(source, target)
        previous = item.receipts.get(kind, {}).get(str(target))
        if previous and file_stamp(target) == previous:
            stamp = previous
        if file_stamp(target) != stamp:
            raise ValueError(f"输出文件被改动，已保留 {target}")
        receipt[str(target)] = stamp
    if primary not in receipt:
        raise RuntimeError(f"未找到导出结果 {primary}")
    item.outputs[kind] = primary
    item.receipts[kind] = receipt
    item.publishing = {}
    store.save(item)
    for directory in sorted((p for p in stage.rglob("*") if p.is_dir()), reverse=True):
        directory.rmdir()
    stage.rmdir()


@contextmanager
def staging(store, item, kind, control):
    store.output.mkdir(parents=True, exist_ok=True)
    folder = _owned(store, item)
    identifier = uuid.uuid4().hex
    stage = folder / f".batch-{identifier}"
    item.staging_id = identifier
    store.save(item)
    stage.mkdir()
    try:
        yield stage
        control.raise_if_cancelled()
        main = Path(store.paths(item)[kind]).relative_to(folder)
        if not (stage / main).is_file() or not (stage / main).stat().st_size:
            raise RuntimeError(f"导出没有生成有效文件 {main}")
        files = {str(f.relative_to(stage)): file_stamp(f) for f in stage.rglob("*") if f.is_file()}
        item.staging_id = ""
        item.publishing = dict(stage=identifier, kind=kind, files=files)
        store.save(item)
    except BaseException:
        item.publishing = {}
        # Only this invocation's fresh scratch directory, never a path read from disk.
        shutil.rmtree(stage, ignore_errors=True)
        if not stage.exists():
            item.staging_id = ""
        raise
    finish_publication(store, item)
