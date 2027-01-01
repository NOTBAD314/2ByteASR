"""Headless Story Cut Plan v1. UTF-8 JSON in, one UTF-8 JSON result out."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import os
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
from tempfile import TemporaryDirectory

from ..local_mcp.director_harness_tools import DIRECTOR_TOOLS, Director, decode, encode, _MAX_REQUEST


def _path(value):
    return (Path(os.environ.get("TWOBYTEASR_INVOKER_CWD") or Path.cwd()) / Path(value).expanduser()).absolute()


def read_project(path):
    """Read saved bytes only. Never finish a backup or recover an attachment in the source folder."""
    from ..projects.project_compatibility import check_disk_fields, verify_audio_survived
    from ..projects.project_read_cache import read_payload, identity
    from ..projects.recognition_evidence_store import KEY, evidence_folder, read_field
    from ..projects.studio_project import PROJECT_SUFFIX, SubtitleProject
    from ..studio.document_client import DocumentClient, native_file

    if path.suffix.lower() != PROJECT_SUFFIX or not path.is_file() or path.is_symlink():
        raise ValueError("请选择已保存的 .2byteproj 工程。")
    stamp = identity(path)
    if native_file(path):
        # The native writer sees only an isolated copy, even during legacy conversion.
        with TemporaryDirectory(prefix="director-") as folder:
            copy = Path(folder) / ("input" + PROJECT_SUFFIX)
            target = copy.with_name("snapshot" + PROJECT_SUFFIX)
            shutil.copyfile(path, copy)
            with DocumentClient(copy) as doc:
                info = doc.request("legacy", path=target)
            if target.stat().st_size != info["bytes"]:
                raise ValueError("工程快照不完整。")
            data = read_payload(target, defer_journal=True)
    else:
        data = read_payload(path, defer_journal=True)
    if data.get("autosave") or data.get("_render_snapshot_only") or not data.get("project_id"):
        raise ValueError("请先将恢复点或预览副本另存为正式工程。")
    check_disk_fields(data)
    if "portable_archive_v1" in (data.get("studio_state") or {}):
        from ..projects.portable_project import bind_paths
        bind_paths(data, path)
    for name, ref in data.pop(KEY, {}).get("fields", {}).items():
        owner = data if name == "asr_evidence" else data.setdefault("generation_metadata", {})
        owner[name] = read_field(evidence_folder(path, ref), ref)
    project = SubtitleProject.from_dict(data, owned=True)
    verify_audio_survived(data, project)
    if identity(path) != stamp:
        raise ValueError("读取期间工程变化，请重试。")
    return project


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parser():
    parser = _Parser(prog="2ByteASR --director", allow_abbrev=False,
                     description="Read a saved project, validate v1, or publish reversible drafts. No GUI or model.")
    parser.add_argument("method", choices=(*DIRECTOR_TOOLS, "prepare-evidence"))
    parser.add_argument("--ocr", action="store_true", help="Run local OCR during explicit prepare-evidence")
    parser.add_argument("--timeout", type=int, help="Cooperative W11 preparation deadline, in seconds")
    parser.add_argument("--project", metavar="FILE")
    parser.add_argument("--input", metavar="JSON", help="JSON arguments file, or - for stdin")
    for option in ("level", "event-id", "speaker-id", "tag", "query", "section", "format", "draft-id",
                   "undo-batch-id", "batch-revision"):
        parser.add_argument("--" + option, default=argparse.SUPPRESS)
    for option in ("start-ms", "end-ms", "offset", "limit"):
        parser.add_argument("--" + option, type=int, default=argparse.SUPPRESS)
    return parser


def _prepare(project, path, *, ocr, timeout, check_saved):
    from ..studio.harness_dossier import collect_w11_evidence
    from ..local_mcp.director_harness_tools import _file
    target = _file(path, ".director-evidence.json")
    if target.exists():
        raise ValueError("同名分析旁车已存在，请保留或移走旧文件后再采集。")
    blob = collect_w11_evidence(project, evidence_dir=path.parent, ocr=ocr,
                                timeout_s=300 if timeout is None else timeout)
    with NamedTemporaryFile(dir=path.parent, prefix="director-stage-", delete=False) as temp:
        stage = Path(temp.name)
        try:
            temp.write(encode(blob).encode())
            temp.close()
            # An existing file is never replaced, including a competing publisher.
            check_saved()
            os.link(stage, target)
        finally:
            temp.close()
            stage.unlink(missing_ok=True)
    return dict(ok=True, project_id=project.project_id, evidence=target.name,
                counts={k: len(v) for k, v in blob["measurements"].items()})


def _execute(argv):
    args = vars(_parser().parse_args(argv))
    method, path, source = (args.pop(name) for name in ("method", "project", "input"))
    ocr, timeout = args.pop("ocr"), args.pop("timeout")
    if method != "prepare-evidence" and (ocr or timeout is not None):
        raise ValueError("仅 prepare-evidence 支持 --ocr 和 --timeout。")
    if source:
        if source == "-":
            raw = sys.stdin.buffer.read(_MAX_REQUEST + 1)
        else:
            with _path(source).open("rb") as stream:
                raw = stream.read(_MAX_REQUEST + 1)
        if len(raw) > _MAX_REQUEST:
            raise ValueError("请求超过 3 MiB。")
        payload = decode(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict) or payload.keys() & args.keys():
            raise ValueError("请求应为 JSON 对象，参数不能重复。")
        args.update(payload)
    if method == DIRECTOR_TOOLS[0] and args == {"section": "schema"}:
        from ..timeline.story_solver import STORY_PLAN_SCHEMA
        return dict(ok=True, schema=STORY_PLAN_SCHEMA)
    if not path:
        raise ValueError("缺少 --project。")
    path = _path(path)
    from ..projects.project_read_cache import identity
    original = identity(path)

    def check_saved():
        if identity(path) != original:
            raise ValueError("磁盘工程在操作期间发生变化，请重新读取。")

    project = read_project(path)
    if method == "prepare-evidence":
        if args or source:
            raise ValueError("本机预分析仅接受 --project、--timeout 和 --ocr。")
        return _prepare(project, path, ocr=ocr, timeout=timeout, check_saved=check_saved)
    result = Director(project, path, check_saved=check_saved).run(method, **args)
    return dict(result, project_id=project.project_id)


def main(argv=None):
    from ..local_models.haas_preparation import bind_worker_output
    bind_worker_output()
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--director"]:
        args = args[1:]
    try:
        with redirect_stdout(sys.stderr):
            answer = _execute(args)
        raw = encode(answer)
    except (ValueError, OSError, RuntimeError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        answer = dict(ok=False, errors=[dict(code="input", path="/", hint=str(exc)[:320])])
        raw = encode(answer)
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((raw + "\n").encode("utf-8", "replace"))
        sys.stdout.buffer.flush()
    else:
        print(raw)
    return 0 if answer["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
