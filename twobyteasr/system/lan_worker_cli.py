"""Run with python -m twobyteasr.system.lan_worker_cli in a source checkout."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import secrets
import signal
import ssl
import subprocess
import sys
import tempfile
import threading

from .lan_client import KEY_ENV, file_digest, lan_address
from .lan_worker import LanServer
from .platform_media import executable_name, ffmpeg_tool
from .processes import hidden_subprocess_kwargs

# Only single-file demuxers. Never hand an uploaded playlist, project,
# filtergraph, arbitrary font or original client path to a desktop service.
_INPUT = ["-protocol_whitelist", "file", "-format_whitelist",
          "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,wav,avi,ogg,aac,flac,mp3,mpegts,flv"]
_ASR = {"sensevoice", "paraformer", "funasr_nano"}


def _require_profile(root):
    """Refuse to probe or decode if an inherited path points outside this task."""
    from ..runtime_paths import get_runtime_paths
    from ..test_isolation import isolation_root

    if root != isolation_root():
        raise RuntimeError("Unexpected node data root")
    paths = get_runtime_paths(refresh=True)
    mutable = [paths.user_data_root, paths.model_root, paths.cache_root, paths.project_root,
               paths.config_root, paths.log_root, paths.temp_root, paths.managed_runtime_root,
               Path.home(), Path(tempfile.gettempdir())]
    mutable.extend(Path(os.environ[key]) for key in
                   ("HF_HOME", "MODELSCOPE_CACHE", "TORCH_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"))
    if not all(path.resolve().is_relative_to(root) for path in mutable):
        raise RuntimeError("Node profile outside the sandbox")


def _inventory(args):
    from .hardware import _visible_nvidia_gpu, windows_display_adapters
    from ..exports.studio_render import VIDEO_ENCODERS, available_encoders, probe_encoder_detail

    ffmpeg = str(args.ffmpeg)
    gpu, memory = _visible_nvidia_gpu()
    adapters = list(windows_display_adapters())
    listed = available_encoders(ffmpeg)
    encoders = [name for name in VIDEO_ENCODERS["h264"] if name in listed and
                probe_encoder_detail(ffmpeg, name, include_driver=False)["functional"]]
    installed = {}
    if args.model_root:
        from ..local_models.model_registry import scan_model_registry
        registry = scan_model_registry(model_root=args.model_root)
        for name in registry.installed_keys():
            path = registry.record(name).installation_path.resolve()
            if path.is_relative_to(args.model_root):
                installed[name] = str(path)
    models = {name: installed[name] for name in _ASR & installed.keys() if args.asr_python}
    if args.test_asr:
        models["test"] = ""
    public = dict(gpu={"name": gpu or next(iter(adapters), None), "vram_mb": memory or None,
                       "adapters": adapters}, models=sorted(installed), asr_models=sorted(models),
                  encoders=encoders, test_asr=args.test_asr)
    private = dict(ffmpeg=ffmpeg, models=models, python=str(args.asr_python or ""))
    return public, private


def _tool(*command, capture=False, timeout=3600):
    return subprocess.run(command, check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=timeout, **hidden_subprocess_kwargs()).stdout


def _log(message, **fields):
    # Only these short, local stage messages cross the network. Raw process
    # output can include installation paths, environment data and transcripts.
    with Path("events").open("ab") as stream:
        stream.write(json.dumps(dict(message=message, **fields)).encode() + b"\n")


def _asr_events(stream):
    """Only the worker's public stage and count. Never echo arbitrary JSON or stdout."""
    prefix = b"[2BYTEASR_FUNASR] "
    for line in iter(lambda: stream.readline(8192), b""):
        if not line.startswith(prefix):
            continue
        try:
            row = json.loads(line[len(prefix):])
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get("event") not in ("loading", "loaded", "completed", "failed"):
            continue
        count = row.get("parsed_result_count")
        fields = {"windows_done": count} if type(count) is int and count >= 0 else {}
        _log("ASR " + row["event"], **fields)


def _asr_worker(*command):
    # The node's outer Job/process group owns both this adapter and the model.
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, **hidden_subprocess_kwargs())
    reader = threading.Thread(target=_asr_events, args=(process.stdout,), daemon=True)
    reader.start()
    try:
        if process.wait(timeout=21600):
            raise RuntimeError("Local speech worker failed")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=2)
        if not reader.is_alive():
            process.stdout.close()


def _windows(source, ffmpeg):
    """Match the local FunASR pause policy, keeping speech and padded times distinct."""
    import numpy as np
    from ..recognition.asr import build_qwen_asr_chunks, write_pcm16_wav
    from ..recognition.pipeline_defaults import AUDIO_SAMPLE_RATE

    _log("audio preparation")
    raw = Path("mono.f32")
    _tool(ffmpeg, "-nostdin", "-v", "error", "-xerror", *_INPUT, "-i", source,
          "-map", "0:a:0", "-map_metadata", "-1", "-ac", "1", "-af",
          f"aresample={AUDIO_SAMPLE_RATE}:async=1:first_pts=0", "-f", "f32le", raw)
    audio = np.memmap(raw, dtype="<f4", mode="r")
    chunks = build_qwen_asr_chunks(audio, [], AUDIO_SAMPLE_RATE, local_pause_split=True, focus_speech=True)
    if not chunks:
        raise ValueError("No audio")
    jobs, times = [], []
    for i, chunk in enumerate(chunks, 1):
        path = Path.cwd() / f"pcm-{i}.wav"
        write_pcm16_wav(path, chunk["audio"][0])
        jobs.append(dict(segment_id=i, path=str(path), start=chunk["start"], end=chunk["end"]))
        times.append((chunk.get("speech_start", chunk["start"]), chunk.get("speech_end", chunk["end"])))
        if i % 100 == 0 or i == len(chunks):
            _log("audio windows prepared", prepared=i, windows=len(chunks))
    return jobs, times, round(len(audio) * 1000 / AUDIO_SAMPLE_RATE)


def _recognize(task, ffmpeg):
    from ..exports.studio_subtitle_export import compile_srt
    from ..projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from ..recognition.asr_schema import worker_windows

    jobs, times, duration_ms = _windows(task["source"], ffmpeg)
    Path("mono.f32").unlink()
    model = task["model"]
    _log("recognition", model=model, windows=len(jobs))
    if model == "test":  # Explicit loopback-only fixture, never a production fallback.
        rows = [dict(job, text="[TEST] Offline recognition fixture") for job in jobs]
    else:
        manifest = Path("manifest.json")
        manifest.write_text(json.dumps(dict(model_key=model, jobs=jobs, language="auto")), encoding="utf-8")
        worker = Path(__file__).resolve().parents[2] / "sensevoice_worker.py"
        _log("isolated ASR worker", model=model)
        _asr_worker(task["python"], "-I", "-X", "utf8", worker, "--manifest", manifest,
                    "--output", "results.json", "--model-key", model, "--model-dir", task["model_dir"])
        rows = json.loads(Path("results.json").read_text(encoding="utf-8"))["results"]
    cues = []
    verified = worker_windows(rows, jobs, model, require_ids=True)
    for row, (left, right) in zip(verified, times):
        text = re.sub(r"<\|[^|>]+\|>", "", row["text"]).strip()
        if text:
            start = round(left * 1000)
            cues.append(StudioCue(str(row["segment_id"]), start, max(start+1, round(right * 1000)),
                                  text, original_text=text))
    if not cues:
        raise ValueError("No recognized text")
    _log("subtitle export", cues=len(cues))
    # A subtitle-only project cannot leak a server path or reconnect to an
    # unrelated local file. The client can bind the original by full digest.
    metadata = dict(model=model, media_sha256=task["media"], timing="local_pause_windows",
                    duration_ms=duration_ms, test_asr=model == "test")
    project = SubtitleProject(StudioMedia("", "LAN ASR"), cues=cues, speakers=[StudioSpeaker("S00")],
                              generation_metadata={"lan_asr": metadata})
    save_project(project, Path("subtitles.2byteproj"))
    Path("subtitles.srt").write_bytes(compile_srt(project.cues).encode("utf-8"))


def _video(task, ffmpeg):
    from ..media.media_service import MediaService

    probe = ffmpeg.with_name(executable_name("ffprobe"))
    _log("media preparation")
    info = json.loads(_tool(probe, "-v", "error", *_INPUT, "-show_entries",
                            "format=format_name,duration", "-of", "json", task["source"], capture=True, timeout=30))
    # Remux only elementary video/audio streams into a new, local container.
    # Preserve MOV edit-list timing (notably AAC preroll) for MP4 inputs.
    source = Path("input.mp4" if "mov" in info["format"]["format_name"].split(",") else "input.mkv")
    _tool(ffmpeg, "-nostdin", "-v", "error", "-xerror", "-copyts", "-start_at_zero", *_INPUT,
          "-i", task["source"], "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
          "-map_chapters", "-1", "-c", "copy", "-avoid_negative_ts", "disabled", source)
    service = MediaService(ffmpeg_path=ffmpeg, ffprobe_path=probe, cache_root=Path("cache"))
    if task["kind"] == "proxy":
        _log("proxy generation")
        job = service.start_proxy(source)
        # The media service only guarantees a final manifest. Report actual
        # written bytes during long encodes instead of guessing a percentage.
        while not job.done:
            job.wait(timeout=.8)
            for partial in service.cache_root.glob("proxy/*/*.partial.mp4"):
                try:
                    _log("proxy progress", bytes_written=partial.stat().st_size)
                except FileNotFoundError:
                    pass  # already renamed to the verified file
        proxy = job.wait(timeout=1)
        if not proxy or not proxy.switch_ready:
            raise RuntimeError("Proxy not ready")
        Path(proxy.proxy_path).replace("proxy.mp4")
        _log("proxy validated")
        return

    from ..exports.studio_render import RenderJob, RenderSettings, parse_ffmpeg_out_time_seconds, run_render_job
    from ..exports.srt_codec import parse_srt
    captions = ""
    if task["subtitles"]:
        _log("subtitle preparation")
        text = Path(task["subtitles"]).read_text(encoding="utf-8-sig").rstrip("\n") + "\n"
        rows, errors = parse_srt(text)
        if errors or not rows:
            raise ValueError("Expected UTF-8 SRT")
        Path("captions.srt").write_bytes(text.encode("utf-8"))
        captions = "captions.ass"
        _tool(ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
              "-f", "srt", "-i", "captions.srt", "-c:s", "ass", captions, timeout=60)
    duration = service.metadata(source).duration_ms / 1000

    def progress(data):
        seconds = parse_ffmpeg_out_time_seconds(data)
        if seconds is not None and duration > 0:
            _log("encoding", percent=min(99, max(0, round(seconds * 100 / duration, 2))))
        elif data.get("stage"):
            _log(data["stage"])

    encoder = task["encoder"]
    _log("render", encoder=encoder)
    settings = RenderSettings(encoder=encoder, audio_codec="aac", preset="" if encoder.endswith("_amf") else "medium")
    run_render_job(ffmpeg, RenderJob(str(source), captions, "movie.mp4", settings), progress=progress)


def _run_job(path):
    # The node writes this trusted descriptor. Only media bytes are supplied
    # by a client; this interface is never routed from an HTTP request body.
    _require_profile(path.parent / "tmp")
    task = json.loads(path.read_text(encoding="utf-8"))
    os.chdir(path.parent)
    _log("input verification")
    if file_digest(Path(task["source"])) != task["media"]:
        raise ValueError("Source has changed")
    if task["subtitles"] and file_digest(Path(task["subtitles"])) != Path(task["subtitles"]).name:
        raise ValueError("Subtitles have changed")
    ffmpeg = Path(task["ffmpeg"])
    if task["kind"] == "asr":
        _recognize(task, ffmpeg)
    else:
        _video(task, ffmpeg)
    _log("result verification")


def _serve(args, folder, key, tls):
    # Keep the project's media cache and process telemetry out of the user's
    # desktop profile, even when the CLI is launched outside a test runner.
    from ..test_isolation import install
    # The isolation contract requires a literal tmp component on every OS.
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(folder / "tmp")
    install()
    _require_profile(folder / "tmp")
    capabilities, settings = _inventory(args)
    with LanServer((args.bind, args.port), key, folder, capabilities, settings,
                   limit=args.max_upload_gb << 30, timeout=args.job_timeout, tls=tls) as node:
        url = f"{'https' if tls else 'http'}://{args.bind}:{node.server_port}"
        print(json.dumps({"url": url}), flush=True)
        if args.stop_on_eof:
            def supervise():
                while sys.stdin.buffer.read(1):
                    pass
                node.shutdown()
            threading.Thread(target=supervise, daemon=True).start()
        try:
            node.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description="2ByteASR LAN node. HTTP is not encrypted. Use a trusted LAN or TLS.")
    parser.add_argument("--bind", default="127.0.0.1", type=lan_address, help="Loopback or a specific RFC 1918 IPv4")
    parser.add_argument("--port", type=int, default=8848)
    parser.add_argument("--root", type=Path, help="Parent of a disposable private session directory")
    parser.add_argument("--max-upload-gb", type=int, default=256, help="Total session upload limit in GiB")
    parser.add_argument("--job-timeout", type=float, default=21600, help="Seconds per running job")
    parser.add_argument("--ffmpeg", type=Path, help="Trusted ffmpeg executable with ffprobe in the same folder")
    parser.add_argument("--model-root", type=Path, help="Explicit local model workshop folder")
    parser.add_argument("--asr-python", type=Path, help="Trusted Python with FunASR installed")
    parser.add_argument("--test-asr", action="store_true", help="Enable the loopback-only model named test")
    parser.add_argument("--cert", help="TLS certificate chain")
    parser.add_argument("--key-file", help="TLS private key file")
    parser.add_argument("--stop-on-eof", action="store_true", help="Stop when the supervising process closes stdin")
    parser.add_argument("--run-job", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run_job:
        return _run_job(args.run_job)
    if args.test_asr and not args.bind.startswith("127."):
        parser.error("The test fixture is loopback-only")
    if (not math.isfinite(args.job_timeout) or args.job_timeout <= 0
            or args.max_upload_gb <= 0 or not 0 <= args.port <= 65535):
        parser.error("Invalid timeout, quota or port")
    if args.model_root:
        args.model_root = args.model_root.resolve(strict=True)
        if not args.model_root.is_dir():
            parser.error("Invalid model folder")
    if args.asr_python:
        # Resolving the venv symlink on macOS would run the system interpreter.
        args.asr_python = args.asr_python.absolute()
        if not args.asr_python.is_file() or not args.model_root:
            parser.error("--asr-python requires a local interpreter and --model-root")
    # Honor the installed tool resolver, including an explicitly selected
    # 2BYTEASR_INSTALL_ROOT. Never search PATH on behalf of the server.
    args.ffmpeg = (args.ffmpeg or ffmpeg_tool()).resolve()
    if not args.ffmpeg.is_file() or not args.ffmpeg.with_name(executable_name("ffprobe")).is_file():
        parser.error("Configure --ffmpeg with ffprobe alongside")
    if bool(args.cert) != bool(args.key_file):
        parser.error("Set both --cert and --key-file")
    tls = None
    if args.cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(args.cert, args.key_file)
    key = os.environ.pop(KEY_ENV, "")
    if not key:
        if not sys.stderr.isatty():
            parser.error(f"Non-interactive nodes must set {KEY_ENV} to secrets.token_urlsafe(32)")
        key = secrets.token_urlsafe(32)
        print(f"Session pairing key: {key}", file=sys.stderr, flush=True)
    if args.root:
        args.root.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    with tempfile.TemporaryDirectory(prefix="2byte-lan-", dir=args.root) as folder:
        _serve(args, Path(folder).resolve(), key, tls)


if __name__ == "__main__":
    main()
