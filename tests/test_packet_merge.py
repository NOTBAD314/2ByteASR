"""Real packet and decoded frame comparisons over a short B-frame recording."""
import hashlib
from pathlib import Path
import shutil
import subprocess

import pytest

av = pytest.importorskip("av")
from twobyteasr.exports.packet_merge import AudioUnsafe, merge


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    folder = tmp_path_factory.mktemp("拼接 ' #")
    path = folder / "第 1 段.mp4"
    font = "fontfile=arial.ttf:" if Path("C:/Windows/Fonts/arial.ttf").exists() else ""
    subprocess.run([
        ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
        "testsrc2=size=320x180:rate=30:duration=6.4",
        "-f", "lavfi", "-i", "aevalsrc=if(lt(mod(t\\,1)\\,0.03)\\,sin(440*2*PI*t)\\,0):s=48000:d=6.4",
        "-vf", "drawtext=" + font + "text='%{n} %{pts}':fontcolor=white:fontsize=18",
        "-c:v", "libx264", "-g", "30", "-sc_threshold", "0", "-bf", "3",
        "-c:a", "aac", str(path),
    ], cwd="C:/Windows/Fonts" if font else None, check=True, timeout=25)
    return path


def hashes(path, kind="video", decode=False):
    with av.open(str(path)) as source:
        stream = getattr(source.streams, kind)[0]
        if decode:
            return [hashlib.sha256(f.to_ndarray().tobytes()).digest() for f in source.decode(stream)]
        return [hashlib.sha256(p).digest() for p in source.demux(stream) if p.size]


def test_remux(sample, tmp_path):
    target = tmp_path / "result.mp4"
    target.touch()
    before = target.stat().st_ino
    progress = []
    stats = merge([(sample, 0, 6.4)], target, None, progress.append, audio=True)
    assert target.stat().st_ino == before and "MB/s" in progress[-1]
    assert stats["copied_packets"] == 192 and not stats["encoded_frames"]
    for kind in ("video", "audio"):
        assert hashes(target, kind) == hashes(sample, kind)


def test_concat_and_idr(sample, tmp_path):
    target = tmp_path / "joined.mp4"
    parts = [(sample, 0, 6.4), (sample, 2, 4), (sample, 1, 3)]
    assert merge(parts, target, None, None)["copied_packets"] == 312
    for decode in (False, True):
        original = hashes(sample, decode=decode)
        assert hashes(target, decode=decode) == original + original[60:120] + original[30:90]
    with av.open(str(target)) as src:
        frames = list(src.decode(video=0))
        assert all(frame.pts * frame.time_base * 30 == n for n, frame in enumerate(frames))


def test_reject(sample, tmp_path):
    target = tmp_path / "unsafe.mp4"
    with pytest.raises(ValueError, match="输入素材"):
        merge([(sample, 0, 6.4)], sample, None, None)
    with pytest.raises(AudioUnsafe):
        merge([(sample, 0, 6.4)] * 2, target, None, None, audio=True)
    assert not target.exists()
    with pytest.raises(InterruptedError):
        merge([(sample, 0, 6.4)], target, lambda: True, None)
    with pytest.raises(ValueError, match="IDR"):
        merge([(sample, 1.5, 3)], target, None, None)
    with pytest.raises(ValueError, match="IDR"):
        merge([(sample, 0, 2.5)], target, None, None)


def test_compatible_audio_join(sample, tmp_path):
    # Construct a second continuous packet sequence with no negative preroll.
    second = tmp_path / "片段二.mp4"
    with av.open(str(sample)) as src, av.open(str(second), "w") as out:
        dest = [out.add_stream_from_template(stream) for stream in src.streams]
        for packet in src.demux():
            if not packet.size or (packet.stream.type == "audio" and packet.pts < 0):
                continue
            packet.stream = dest[packet.stream.index]
            out.mux(packet)
    target = tmp_path / "全复制.mp4"
    merge([(sample, 0, 6.4), (second, 0, 6.4)], target, None, None, audio=True)
    for kind in ("video", "audio"):
        assert hashes(target, kind) == hashes(sample, kind) + hashes(second, kind)
    with av.open(str(target)) as output:
        assert all(s.start_time == 0 and s.duration * s.time_base * 10 == 128 for s in output.streams)
