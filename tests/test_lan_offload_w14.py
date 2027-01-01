"""Real loopback protocol and owned-process tests. No installed model or personal media."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
import wave

import psutil
import pytest

from twobyteasr.system.lan_client import (
    KEY_ENV, DownloadInterrupted, LanClient, LanError, file_digest, lan_address, open_asr_project, signed_headers,
)
from twobyteasr.system.lan_worker import _Auth, _Blobs
from twobyteasr.system.platform_media import executable_name, ffmpeg_tool
from twobyteasr.system.processes import hidden_subprocess_kwargs


ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ffmpeg_tool(root=ROOT)
if not FFMPEG.is_file():
    FFMPEG = Path(shutil.which("ffmpeg") or "ffmpeg")
PROBE = FFMPEG.with_name(executable_name("ffprobe"))
MODULE = "twobyteasr.system.lan_worker_cli"


def tool(*args):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                          timeout=45, **hidden_subprocess_kwargs()).stdout


def fail(code, method, *args, **kwargs):
    with pytest.raises(LanError) as error:
        method(*args, **kwargs)
    assert error.value.status == code


@contextmanager
def node(folder, *args):
    assert FFMPEG.is_file() and PROBE.is_file(), "FFmpeg and ffprobe are required for this integration test"
    key = secrets.token_urlsafe(32)
    cmd = [sys.executable, "-X", "utf8", "-m", MODULE, "--root", folder, "--ffmpeg", FFMPEG,
           "--port", "0", "--stop-on-eof", *args]
    child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             cwd=ROOT, env={**os.environ, KEY_ENV: key}, **hidden_subprocess_kwargs())
    started = queue.Queue()
    threading.Thread(target=lambda: started.put(child.stdout.readline()), daemon=True).start()
    try:
        ready = started.get(timeout=120)
        assert ready and key.encode() not in ready
        url = json.loads(ready)["url"]
        assert "127.0.0.1:" in url
        session, = folder.iterdir()
        yield url, key, child.pid, session
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=30)
        except subprocess.TimeoutExpired:
            for proc in psutil.Process(child.pid).children(recursive=True):
                try:
                    proc.kill()
                except psutil.NoSuchProcess:
                    pass
            child.kill()
            child.wait(timeout=5)
            raise
        finally:
            child.stdout.close()
            errors = child.stderr.read()
            child.stderr.close()
        assert key.encode() not in errors
        assert child.returncode == 0, errors[-2000:]
        assert not list(folder.iterdir()), "shutdown must clear only this session's data"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with node(tmp_path_factory.mktemp("lan"), "--test-asr") as item:
        yield item


@pytest.fixture
def client(server):
    return LanClient(*server[:2])


@pytest.fixture(scope="module")
def movie(tmp_path_factory):
    target = tmp_path_factory.mktemp("source") / "input with space.mp4"
    tool(FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=960x900:r=30:d=1.5",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", target)
    return target


def test_address_and_key_policy():
    for host in ("0.0.0.0", "255.255.255.255", "203.0.113.7", "224.0.0.1", "::"):
        with pytest.raises(ValueError):
            lan_address(host)
    assert lan_address("192.168.1.9") == "192.168.1.9"
    with pytest.raises(ValueError):
        _Auth("x" * 64)
    with pytest.raises(ValueError):
        LanClient("http://name:password@127.0.0.1", "secret")
    refused = subprocess.run([sys.executable, "-m", MODULE, "--bind", "192.168.1.9", "--test-asr"],
                             cwd=ROOT, capture_output=True, timeout=15, **hidden_subprocess_kwargs())
    assert refused.returncode != 0 and b"loopback-only" in refused.stderr


def test_capabilities_and_bad_pairing(client, server):
    caps = client.capabilities()
    assert caps["queue"] == {"waiting": 0, "active": 0}
    assert (server[3] / "tmp" / "profile").is_dir()
    assert (server[3] / "tmp" / "hf-cache").is_dir()
    assert {"name", "vram_mb"} <= caps["gpu"].keys()
    assert caps["models"] == [] and caps["asr_models"] == ["test"]
    assert "libx264" in caps["encoders"]
    assert server[1] not in json.dumps(caps)
    assert str(server[3]) not in json.dumps(caps)
    fail(401, LanClient(server[0], secrets.token_urlsafe(32)).capabilities)


def raw(client, method, target, headers, data=b""):
    connection = http.client.HTTPConnection(client.host, client.port, timeout=5)
    try:
        connection.request(method, target, body=data, headers=headers)
        with connection.getresponse() as reply:
            reply.read()
            return reply.status
    finally:
        connection.close()


def test_request_auth_replay_body_and_session(client, server, monkeypatch):
    client.capabilities()
    target = "/v1/capabilities"
    key = server[1].encode()
    headers = signed_headers(key, client._epoch, "GET", target, b"")
    assert raw(client, "GET", target, {}) == 401
    assert raw(client, "GET", target, headers) == 200
    assert raw(client, "GET", target, headers) == 401
    assert raw(client, "GET", target, signed_headers(key, "f"*32, "GET", target, b"")) == 401
    with monkeypatch.context() as mp:
        mp.setattr(time, "time", lambda: 1700000000)
        expired = signed_headers(key, client._epoch, "GET", target, b"")
    assert raw(client, "GET", target, expired) == 401
    target = "/v1/jobs/" + secrets.token_hex(16)
    headers = signed_headers(key, client._epoch, "POST", target, b"{}")
    assert raw(client, "POST", target, headers, b"[]") == 422
    headers = signed_headers(key, client._epoch, "POST", target, b"{}")
    assert raw(client, "POST", target + "/cancel", headers, b"{}") == 401


def test_server_rejects_client_paths_and_commands(client, tmp_path):
    marker = tmp_path / "outside"
    marker.write_bytes(b"untouched")
    for target in ("/v1/blobs/../../outside", "/v1/blobs/%2e%2e/outside", "/v1/jobs/C:\\outside"):
        fail(403, client._request, "GET", target)
    fail(403, client.submit, "proxy", str(marker))
    fail(403, client._request, "POST", "/v1/jobs/" + secrets.token_hex(16),
         json.dumps({"kind": "render", "output_path": str(marker)}).encode())
    blob = client.upload(marker)
    fail(422, client.submit, "render", blob, encoder="-h")
    fail(422, client.submit, "asr", blob, model="unconfigured")
    assert marker.read_bytes() == b"untouched"


def test_upload_quota_and_aliases(tmp_path):
    folder = tmp_path / "node"
    folder.mkdir()
    blobs = _Blobs(folder, 128)
    target = tmp_path / "outside"
    target.write_bytes(b"keep")
    digest = file_digest(target)
    fail(413, blobs.transfer, digest, 129, 0, b"x")
    fail(403, blobs.transfer, "../outside", 4, 0, b"test")
    os.link(target, folder / (digest + ".part"))
    fail(403, blobs.transfer, digest, 4, 0, b"test")
    os.link(target, folder / digest)
    fail(403, blobs.completed, digest)
    assert target.read_bytes() == b"keep"


def test_chunk_and_file_integrity(client, server):
    body = b"test bytes"
    digest = hashlib.sha256(body).hexdigest()
    wrong = "f" * 64
    base = f"/v1/blobs/{digest}/{len(body)}/0/"
    fail(422, client._request, "PUT", base + wrong, body)
    fail(422, client._request, "PUT", f"/v1/blobs/{wrong}/{len(body)}/0/{digest}", body)
    assert not (server[3] / (wrong + ".part")).exists()
    assert not (server[3] / wrong).exists()


def test_resumable_dedup_and_concurrent_transfers(client, server, tmp_path):
    path = tmp_path / "audio.bin"
    path.write_bytes(os.urandom(133013))
    digest = file_digest(path)

    def interrupt(done, total):
        if done >= 8192:
            raise InterruptedError()

    with pytest.raises(InterruptedError):
        client.upload(path, chunk_size=4096, progress=interrupt)
    partial = server[3] / (digest + ".part")
    assert partial.read_bytes() == path.read_bytes()[:8192]
    resumed = []
    new_client = LanClient(*server[:2])
    assert new_client.upload(path, chunk_size=4096, progress=lambda n, m: resumed.append(n)) == digest
    assert resumed[0] == 8192 and resumed[-1] == path.stat().st_size
    assert not partial.exists() and (server[3] / digest).read_bytes() == path.read_bytes()
    resumed.clear()
    assert client.upload(path, progress=lambda n, m: resumed.append(n)) == digest
    assert resumed == [path.stat().st_size]
    path.write_bytes(os.urandom(81007))
    with ThreadPoolExecutor(max_workers=2) as pool:
        transfers = [pool.submit(c.upload, path, chunk_size=n) for c, n in ((client, 4000), (new_client, 6500))]
        assert [t.result(timeout=30) for t in transfers] == [file_digest(path)] * 2


def test_lost_replies_do_not_duplicate_jobs_asr_and_download(client, server, tmp_path, monkeypatch):
    # Lose a genuine reply after the node committed each operation.
    source = tmp_path / "mic.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(b"\x00\x01" * 64000 + b"\0\0" * 32000 + b"\x00\x01" * 160000)
    dropped = set()
    send = client._once

    def unstable(method, target, body):
        data = send(method, target, body)
        if (method in {"PUT", "POST"} or "/results/project/1024/" in target) and method not in dropped:
            dropped.add(method)
            raise http.client.RemoteDisconnected("reply lost")
        return data

    monkeypatch.setattr(client, "_once", unstable)
    media = client.upload(source, chunk_size=32768)
    job = client.submit("asr", media, model="test")
    fail(409, client.submit, "proxy", media, job_id=job)
    events = []
    status = client.wait(job, timeout=45, interval=.08, on_event=events.append)
    assert status["state"] == "done", status
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert [event["message"] for event in events].count("running") == 1
    assert set(status["results"]) == {"project", "srt"}
    srt = client.download(job, tmp_path / "out.srt")
    counts = []
    project = client.download(job, tmp_path / "out.2byteproj", chunk_size=1024,
                              progress=lambda n, m: counts.append(n))
    assert counts[:2] == [1024, 2048] and counts[-1] == project.stat().st_size
    assert dropped == {"PUT", "POST", "GET"}
    for kind, path in (("project", project), ("srt", srt)):
        assert file_digest(path) == status["results"][kind]["sha256"]
        assert path.read_bytes() == (server[3] / f"{job}-{kind}").read_bytes()
    from twobyteasr.media.media_service import MediaService
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.exports.studio_subtitle_export import compile_srt
    raw_project = load_project(project)
    assert not raw_project.media.path and not raw_project.media_pool
    assert raw_project.generation_metadata["lan_asr"]["test_asr"]
    assert raw_project.generation_metadata["lan_asr"]["media_sha256"] == media
    assert len(raw_project.cues) == 2 and raw_project.cues[-1].end_ms == 16000
    assert compile_srt(raw_project.cues).encode() == srt.read_bytes()
    assert "[TEST]" in srt.read_text(encoding="utf-8")
    bound = open_asr_project(project, source, media_service=MediaService(ffmpeg_path=FFMPEG, ffprobe_path=PROBE))
    assert bound.media.path == str(source) and not bound.media_pool[0].offline
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.timeline.studio_edit_sequence import projected_cues, sequence_of
    assert sequence_of(bound).segments[0].source_path == str(source)
    assert compile_srt(projected_cues(bound)).encode() == srt.read_bytes()
    reopened = load_project(save_project(bound, tmp_path / "linked.2byteproj"))
    assert compile_srt(projected_cues(reopened)).encode() == srt.read_bytes()
    assert file_digest(project) == status["results"]["project"]["sha256"]
    with pytest.raises(ValueError):
        open_asr_project(project, srt)
    with pytest.raises(FileExistsError):
        client.download(job, project)
    # Simulated disk damage after the receipt: final file hash must still gate publication.
    (server[3] / f"{job}-srt").write_bytes(b"x" * srt.stat().st_size)
    other = tmp_path / "wrong.srt"
    fail(502, client.download, job, other)
    assert not other.exists() and not list(tmp_path.glob(".lan-*"))


def test_reject_response_tampering(client, monkeypatch):
    client.capabilities()
    read = http.client.HTTPResponse.read
    monkeypatch.setattr(http.client.HTTPResponse, "read", lambda self: read(self)[:-1] + b"!")
    fail(502, client.capabilities)


def media_info(path):
    return json.loads(tool(PROBE, "-v", "error", "-show_entries",
                           "stream=codec_type,codec_name,width,height,nb_frames,duration:stream_tags=encoder",
                           "-of", "json", path))["streams"]


def frame(path, at):
    return tool(FFMPEG, "-v", "error", "-nostdin", "-ss", str(at), "-i", path, "-frames:v", "1",
                "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1")


def test_real_proxy_and_caption_burn_in(client, server, tmp_path, movie):
    before = file_digest(movie)
    captions = tmp_path / "captions.srt"
    captions.write_text("1\n00:00:00,400 --> 00:00:01,200\n2ByteASR LAN\n", encoding="utf-8")
    events = []
    proxy = client.offload("proxy", movie, tmp_path / "proxy.mp4", on_event=events.append, timeout=90)
    streams = media_info(proxy)
    assert [row["codec_type"] for row in streams] == ["video", "audio"]
    assert streams[0]["height"] == 720 and int(streams[0]["nb_frames"]) == 45
    assert proxy.read_bytes() == (server[3] / (events[-1]["id"] + "-proxy")).read_bytes()
    working = client.capabilities()["encoders"]
    for encoder in ["libx264"] + (["h264_nvenc"] if "h264_nvenc" in working else []):
        events.clear()
        result = client.offload("render", movie, tmp_path / (encoder + ".mp4"), subtitles=captions,
                                encoder=encoder if encoder == "libx264" else "auto",
                                on_event=events.append, timeout=90)
        assert any(event.get("encoder") == encoder for event in events)
        assert any(event["message"] == "encoding" for event in events)
        assert events[-1]["percent"] == 100
        job = events[-1]["id"]
        assert result.read_bytes() == (server[3] / (job + "-render")).read_bytes()
        assert file_digest(result) == client.status(job)["results"]["render"]["sha256"]
        streams = media_info(result)
        assert [row["codec_name"] for row in streams] == ["h264", "aac"]
        assert int(streams[0]["nb_frames"]) == 45
        if "encoder" in streams[0].get("tags", {}):
            assert encoder in streams[0]["tags"]["encoder"]
        blank, title = frame(result, .15), frame(result, .8)
        assert len(blank) == len(title) == 960 * 900
        assert max(blank) < 50 and sum(pixel > 150 for pixel in title) > 100
    assert file_digest(movie) == before


def test_cancel_stops_running_encoder_and_removes_workspace(client, server, tmp_path):
    source = tmp_path / "cancel.mp4"
    tool(FFMPEG, "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=s=1920x1080:r=60:d=12",
         "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2", source)
    media = client.upload(source)
    # A Windows venv's launcher itself owns a Python server and console host.
    # Only descendants started for this job should disappear on cancellation.
    node_process = psutil.Process(server[2])
    baseline = set(node_process.children(recursive=True))
    job = client.submit("render", media, encoder="libx264")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        children = set(node_process.children(recursive=True)) - baseline
        try:
            if any(child.name().lower().startswith("ffmpeg") and "-progress" in child.cmdline()
                   for child in children):
                break
        except psutil.NoSuchProcess:
            pass
        time.sleep(.04)
    else:
        pytest.fail(f"Did not observe running FFmpeg: {client.status(job)}")
    work, = server[3].glob("run-*")
    assert (work / "tmp" / "profile").is_dir()
    assert (work / "tmp" / "torch-cache").is_dir()
    queued = client.submit("proxy", media)
    assert client.capabilities()["queue"] == {"active": 1, "waiting": 1}
    assert client.cancel(queued)["state"] == "cancelled"
    client.cancel(job)
    cancelled = client.wait(job, timeout=20, interval=.05)
    assert cancelled["state"] == "cancelled" and not cancelled["results"]
    assert client.cancel(job)["state"] == "cancelled"
    assert not psutil.wait_procs(children, timeout=5)[1]
    assert not set(node_process.children(recursive=True)) - baseline
    assert not list(server[3].glob("run-*")) and not list(server[3].glob(job + "-*"))
    fail(409, client.download, job, tmp_path / "cancelled.mp4")
    assert client.capabilities()["queue"] == {"active": 0, "waiting": 0}


def test_no_nested_inputs_or_arbitrary_ffmpeg_formats(client, server, tmp_path):
    file = tmp_path / "not-a-movie.mp4"
    file.write_bytes(b"#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:1,\nmissing.ts\n#EXT-X-ENDLIST\n")
    job = client.submit("proxy", client.upload(file))
    status = client.wait(job, timeout=45)
    assert status["state"] == "failed" and not status["results"]
    assert not list(server[3].glob("run-*"))
    assert str(server[3]) not in json.dumps(status)


def test_production_worker_manifest_and_result_ownership(tmp_path, monkeypatch):
    """Exercise the real adapter and PCM extraction. No model is opened."""
    from twobyteasr.system import lan_worker_cli as cli
    from twobyteasr.projects.studio_project import load_project

    monkeypatch.chdir(tmp_path)
    source = tmp_path / "mic.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(b"\x00\x01" * 64000 + b"\0\0" * 32000 + b"\x00\x01" * 160000)
    requests = []

    def local_worker(*command):
        assert command[:5] == (sys.executable, "-I", "-X", "utf8", ROOT / "sensevoice_worker.py")
        assert command[9:] == ("--model-key", "sensevoice", "--model-dir", "node-only-model")
        manifest = json.loads(Path(command[6]).read_text(encoding="utf-8"))
        assert manifest["model_key"] == "sensevoice" and manifest["language"] == "auto"
        requests.append(manifest)
        rows = []
        for job in manifest["jobs"]:
            clip = Path(job["path"])
            assert clip.is_file() and clip.parent == tmp_path
            rows.append(dict(job, text=f"<|zh|>window {job['segment_id']}"))
        Path(command[8]).write_text(json.dumps({"results": rows[::-1]}), encoding="utf-8")

    monkeypatch.setattr(cli, "_asr_worker", local_worker)
    cli._recognize(dict(source=str(source), media=file_digest(source), model="sensevoice",
                        python=sys.executable, model_dir="node-only-model"), FFMPEG)
    project = load_project(tmp_path / "subtitles.2byteproj")
    assert len(requests) == 1
    assert [cue.text for cue in project.cues] == ["window 1", "window 2"]
    # The speech edge excludes most of the long pause but decoder input keeps context.
    first, second = requests[0]["jobs"]
    assert project.cues[0].end_ms == 4080 < first["end"]*1000
    assert second["start"]*1000 < project.cues[1].start_ms == 5920
    assert project.cues[-1].end_ms == 16000


def test_tls_and_default_no_test_backend(tmp_path, movie):
    from datetime import datetime, timedelta, timezone
    import ipaddress
    import ssl
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "isolated node")])
    now = datetime.now(timezone.utc)
    san = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
            .not_valid_after(now+timedelta(hours=1)).add_extension(san, critical=False)
            .sign(key, hashes.SHA256()))
    chain, private = tmp_path / "local.crt", tmp_path / "local.key"
    chain.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    try:
        with node(tmp_path / "tls", "--cert", chain, "--key-file", private,
                  "--job-timeout", ".05") as (url, secret, pid, session):
            assert url.startswith("https://")
            with pytest.raises(ssl.SSLCertVerificationError):
                LanClient(url, secret).capabilities()
            client = LanClient(url, secret, cafile=chain)
            assert client.capabilities()["asr_models"] == []
            fail(422, client.offload, "asr", tmp_path / "missing.wav", tmp_path / "out.srt", model="test")
            assert not any(path.is_file() for path in session.iterdir())
            baseline = set(psutil.Process(pid).children(recursive=True))
            job = client.submit("render", client.upload(movie))
            status = client.wait(job, timeout=20, interval=.1)
            assert status["state"] == "failed" and "TimeoutError" in status["events"][-1]["message"]
            assert not list(session.glob("run-*")) and not status["results"]
            assert not set(psutil.Process(pid).children(recursive=True)) - baseline
    finally:
        private.unlink(missing_ok=True)


def test_long_disconnect_resumes_owned_bytes_in_another_client(server, client, movie, tmp_path, monkeypatch):
    job = client.submit("proxy", client.upload(movie))
    state = client.wait(job, timeout=60)
    assert state["state"] == "done"
    target = tmp_path / "proxy.mp4"
    send = client._once
    client.retries = 1

    def lost(method, path, body):
        if "/results/proxy/2048/" in path:
            raise http.client.RemoteDisconnected("network offline")
        return send(method, path, body)

    monkeypatch.setattr(client, "_once", lost)
    with pytest.raises(DownloadInterrupted) as interrupted:
        client.download(job, target, chunk_size=1024)
    receipt = interrupted.value
    assert receipt.job_id == job and receipt.offset == 2048 and job in str(receipt)
    part = receipt.resume_from
    expected = (server[3] / (job + "-proxy")).read_bytes()
    assert not target.exists() and part.read_bytes() == expected[:2048]
    replacement = LanClient(*server[:2])
    with pytest.raises(ValueError):
        replacement.download(job, tmp_path / "different.mp4", resume_from=part)
    unrelated = tmp_path / (".lan-" + "a"*64 + ".part")
    unrelated.write_bytes(b"keep")
    with pytest.raises(ValueError):
        replacement.download(job, target, resume_from=unrelated)
    assert unrelated.read_bytes() == b"keep"
    part.write_bytes(b"x" * 2048)
    with pytest.raises(ValueError):
        replacement.download(job, target, resume_from=part)
    assert part.read_bytes() == b"x" * 2048
    part.write_bytes(expected[:2048])
    calls = []
    original = replacement._once

    def trace(method, path, body):
        if "/results/" in path:
            calls.append(path)
            if len(calls) == 2:
                raise TimeoutError("out of range again")
        return original(method, path, body)

    monkeypatch.setattr(replacement, "_once", trace)
    replacement.retries = 0
    with pytest.raises(DownloadInterrupted) as another:
        replacement.download(job, target, resume_from=part, chunk_size=1024)
    assert calls[0].endswith("/2048/1024") and another.value.offset == 3072
    assert not part.exists() and not target.exists()
    retained = another.value.resume_from
    completed = subprocess.run([sys.executable, "-B", "-m", "twobyteasr.system.lan_client", server[0],
                                "download", job, target, "--resume-from", retained],
                               env={**os.environ, KEY_ENV: server[1]}, cwd=ROOT, capture_output=True,
                               timeout=30, **hidden_subprocess_kwargs())
    assert server[1].encode() not in completed.stdout + completed.stderr
    assert completed.returncode == 0, completed.stderr
    assert not retained.exists() and target.read_bytes() == expected


def test_inventory_confined_to_node_models(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.system import lan_worker_cli as cli
    from twobyteasr.system import hardware
    from twobyteasr.exports import studio_render

    monkeypatch.setattr(hardware, "_visible_nvidia_gpu", lambda: ("", 0))
    monkeypatch.setattr(studio_render, "available_encoders", lambda path: set())
    args = SimpleNamespace(model_root=tmp_path, ffmpeg=FFMPEG, asr_python=sys.executable, test_asr=False)
    spec = json.loads((ROOT / "dependencies.lock.json").read_text(encoding="utf-8"))["models"]["sensevoice"]
    folder = tmp_path / Path(spec["path"]).name
    folder.mkdir()
    # Inventory only, never sent for inference. The worker verifies real weight hashes before use.
    for name in spec["required_files"]:
        (folder / name).write_bytes(b"placeholder")
    public, config = cli._inventory(args)
    assert public["models"] == public["asr_models"] == ["sensevoice"]
    assert str(folder) == config["models"]["sensevoice"] and str(folder) not in json.dumps(public)
    (folder / spec["required_files"][0]).unlink()
    assert not cli._inventory(args)[0]["asr_models"]


def test_model_status_never_forwards_paths_or_recognized_text(monkeypatch):
    from io import BytesIO
    from twobyteasr.system import lan_worker_cli as cli

    seen = []
    monkeypatch.setattr(cli, "_log", lambda message, **fields: seen.append((message, fields)))
    notices = [dict(event="loading", model_path="SECRET"), dict(event="loaded", pid=22),
               dict(event="unknown", message="SECRET"), dict(event="completed", text="SECRET", parsed_result_count=8)]
    wire = b"SECRET\n" + b"".join(b"[2BYTEASR_FUNASR] " + json.dumps(n).encode() + b"\n" for n in notices)
    cli._asr_events(BytesIO(wire))
    assert seen == [("ASR loading", {}), ("ASR loaded", {}), ("ASR completed", {"windows_done": 8})]


def test_socket_timeout_does_not_cancel_or_lose_job_id(tmp_path, monkeypatch):
    import socket

    client = LanClient("http://127.0.0.1", secrets.token_urlsafe(32))
    submitted, cancelled = [], []

    def submit(kind, media, **options):
        submitted.append(options["job_id"])

    def cancel(job_id):
        cancelled.append(job_id)
        raise ConnectionError("network unavailable")

    def offline(job_id):
        raise socket.timeout("socket timed out")

    monkeypatch.setattr(client, "capabilities", lambda: {"encoders": ["libx264"]})
    monkeypatch.setattr(client, "upload", lambda path: "a"*64)
    monkeypatch.setattr(client, "submit", submit)
    monkeypatch.setattr(client, "cancel", cancel)
    monkeypatch.setattr(client, "status", offline)
    with pytest.raises(LanError) as lost:
        client.offload("proxy", "movie", tmp_path / "proxy.mp4")
    assert submitted[-1] in str(lost.value) and not cancelled
    monkeypatch.setattr(client, "status", lambda job: {"state": "running", "events": []})
    with pytest.raises(LanError) as unknown:
        client.offload("proxy", "movie", tmp_path / "proxy.mp4", timeout=0)
    assert cancelled == [submitted[-1]] and submitted[-1] in str(unknown.value)


def test_cancel_releases_queue_capacity_immediately(tmp_path, monkeypatch):
    from twobyteasr.system.lan_worker import _Jobs

    blobs = _Blobs(tmp_path, 1024)
    digest = hashlib.sha256(b"media").hexdigest()
    blobs.transfer(digest, 5, 0, b"media")
    body = json.dumps(dict(kind="proxy", media=digest, subtitles="", encoder="auto", model="")).encode()
    jobs = _Jobs(tmp_path, blobs, {"encoders": []}, {}, 10)
    active, release = threading.Event(), threading.Event()

    def hold(job):
        active.set()
        release.wait(timeout=10)

    monkeypatch.setattr(jobs, "_execute", hold)
    try:
        fail(403, jobs.submit, "../bad", body)
        jobs.submit(secrets.token_hex(16), body)
        assert active.wait(timeout=5)
        ids = [jobs.submit(secrets.token_hex(16), body)["id"] for _ in range(64)]
        fail(503, jobs.submit, secrets.token_hex(16), body)
        jobs.status(ids[0], cancel=True)
        assert jobs.inventory()["queue"] == {"active": 1, "waiting": 63}
        assert jobs.submit(secrets.token_hex(16), body)["state"] == "queued"
    finally:
        release.set()
        jobs.close()


def test_resolved_profile_must_not_escape_sandbox(monkeypatch):
    from twobyteasr.system.lan_worker_cli import _require_profile

    root = Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve()
    _require_profile(root)
    monkeypatch.setenv("XDG_CACHE_HOME", str(root.parent / "outside"))
    with pytest.raises(RuntimeError, match="outside"):
        _require_profile(root)


def test_deduplicated_upload_still_checks_source_version(client, tmp_path):
    media = tmp_path / "edited.mp4"
    media.write_bytes(b"first edit")
    client.upload(media)

    def replace_when_known(done, size):
        assert done == size
        media.write_bytes(b"newer edit with a new length")

    with pytest.raises(OSError, match="changed"):
        client.upload(media, progress=replace_when_known)


def test_remote_transcript_relinks_moves_returns_from_each_editor_and_burns_in(
        client, tmp_path, monkeypatch, request):
    """A downloaded transcript must project onto the returned timeline, including after reopening."""
    from twobyteasr.exports.nle_exchange import export_nle
    from twobyteasr.exports.studio_subtitle_export import compile_srt
    from twobyteasr.media.media_availability import shutdown_probe_worker
    from twobyteasr.media.media_service import MediaService
    from twobyteasr.projects.nle_import import import_nle
    from twobyteasr.projects.portable_bundle import pack_bundle, unpack_bundle, verify_bundle
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.timeline.studio_edit_sequence import projected_cues

    # Supply the installed FFprobe layout to the existing fingerprint worker.
    install = tmp_path / "install"
    probe = install / "tools/ffmpeg/bin" / PROBE.name
    probe.parent.mkdir(parents=True)
    shutil.copy2(PROBE, probe)
    request.addfinalizer(probe.unlink)
    shutdown_probe_worker()
    request.addfinalizer(shutdown_probe_worker)
    monkeypatch.setenv("2BYTEASR_INSTALL_ROOT", str(install))
    sender = tmp_path / "sender"
    sender.mkdir()
    source = sender / "中文 A.mp4"
    tool(FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
         "color=c=black:size=640x360:rate=30000/1001:duration=4.6", "-f", "lavfi", "-i",
         "sine=frequency=440:sample_rate=48000:duration=4.6", "-c:v", "libx264", "-threads", "2",
         "-c:a", "aac", source)
    digest = file_digest(source)
    raw = client.offload("asr", source, sender / "asr.2byteproj", model="test", timeout=60)
    service = MediaService(ffmpeg_path=FFMPEG, ffprobe_path=PROBE, cache_root=tmp_path / "cache")
    project = open_asr_project(raw, source, media_service=service)
    expected = compile_srt(projected_cues(project))
    assert "[TEST]" in expected
    linked = save_project(project, sender / "linked.2byteproj")
    proxy = client.offload("proxy", source, sender / "preview.mp4", timeout=60)
    package = pack_bundle(linked, tmp_path / "handoff.2bytebundle", proxies={project.media_pool[0].asset_id: proxy})
    assert len(verify_bundle(package)["files"]) >= 3
    old = sender.rename(tmp_path / "offline")
    target = unpack_bundle(package, tmp_path / "receiver", platform="darwin", available_fonts=["PingFang SC"])
    restored = load_project(target)
    assert all(not a.offline for a in restored.media_pool)
    assert file_digest(Path(restored.media_pool[0].video_metadata["proxy_path"])) == file_digest(old / proxy.name)
    for fmt in ("otio", "xml", "fcpxml"):
        transfer = export_nle(target, tmp_path / ("cut." + fmt))
        dest = tmp_path / (fmt + ".2byteproj")
        import_nle(transfer, dest)
        edit = load_project(dest)
        assert file_digest(Path(edit.media.path)) == digest
        assert compile_srt(projected_cues(edit)) == expected
    captions = tmp_path / "return.srt"
    captions.write_text(compile_srt(projected_cues(edit)), encoding="utf-8")
    rendered = client.offload("render", edit.media.path, tmp_path / "final.mp4", subtitles=captions, timeout=60)
    video, audio = media_info(rendered)
    assert video["codec_name"] == "h264" and int(video["nb_frames"]) == 138
    assert audio["codec_name"] == "aac" and abs(float(video["duration"]) - float(audio["duration"])) < 1 / 30
    assert max(frame(rendered, 1.5)) > 120 and file_digest(old / source.name) == digest
