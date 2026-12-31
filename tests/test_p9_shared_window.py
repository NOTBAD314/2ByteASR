"""A short dense cut can read consecutively only inside a verified bounded window."""
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest

from twobyteasr.exports import native_frame_windows as native
from twobyteasr.exports.export_filtergraph import _shared_cut_input


@pytest.mark.parametrize("count,parts,expected", [
    (1440, 8, True), (1440, 4, True), (1440, 3, True), (1441, 8, False),
    (1440, 9, False), (1440, 1, False),
])
def test_forward_window_and_cut_count(tmp_path, monkeypatch, count, parts, expected):
    src = tmp_path / "segments.mp4"
    src.write_bytes(b"probe fixture")
    assets = {"m": {"canonical_source": str(src)}}
    job = NS(settings=NS(encoder="h264_nvenc"), export_context={"delivery_mode": "auto"})
    span = 24000 // parts
    clips = []
    for i in range(parts):
        a, b = i * span, (i + 1) * span if i < parts - 1 else 25000
        clips.append(dict(asset_id="m", timeline_in_ms=a, timeline_out_ms=b,
                          source_in_ms=a + i * 1000, source_out_ms=b + i * 1000))

    def probe(*args, **kwargs):
        return 1920, 1080, Fraction(32), 1, Fraction(60), True

    monkeypatch.setattr(native, "_stream_shape", probe)
    result = _shared_cut_input(job, clips, assets, Fraction(1, 4), Fraction(60), count, (1920, 1080))
    if not expected:
        assert result is None
        return
    assert result is not None
    path, ranges = result
    assert path == str(src)
    assert len(ranges) == parts and sum(b - a for a, b in ranges) == count
    assert ranges[0][0] == 15
    assert ranges[-1][1] == 15 + count + (parts - 1) * 60
    assert all(c - b == 60 for (_, b), (c, _) in zip(ranges, ranges[1:]))


@pytest.mark.parametrize("failure", ["clock", "truncated", "rate", "unavailable", "seek"])
def test_do_not_enter_shared_path_on_uncertain_source(tmp_path, monkeypatch, failure):
    src = tmp_path / "source.mp4"
    src.write_bytes(b"stub")
    assets = {"m": {"canonical_source": str(src)}}
    clips = [dict(asset_id="m", timeline_in_ms=i*6000, timeline_out_ms=(i+1)*6000,
                  source_in_ms=i*7000, source_out_ms=i*7000+6000) for i in range(4)]
    job = NS(settings=NS(encoder="h264_nvenc"), export_context={"delivery_mode": "auto"})
    if failure == "seek":
        clips[-1].update(source_in_ms=22000, source_out_ms=28000)

    def probe(*args, **kwargs):
        if failure == "unavailable":
            raise OSError("source offline")
        return (1920, 1080, Fraction(26 if failure == "truncated" else 32), 1,
                Fraction(30 if failure == "rate" else 60), failure != "clock")

    monkeypatch.setattr(native, "_stream_shape", probe)
    assert _shared_cut_input(job, clips, assets, Fraction(0), Fraction(60), 1440, (1920, 1080)) is None
