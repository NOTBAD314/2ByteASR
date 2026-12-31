"""Differential tests for small native receipts and the complete Studio read model."""
import json
import math
import os
import random
from collections import defaultdict
from time import perf_counter

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.document_client import DocumentClient
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.native_projection import apply_patch
from twobyteasr.timeline.studio_edit_sequence import EditSequenceRuntime, runtime_of


pytestmark = pytest.mark.skipif(
    not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"),
    reason="requires an isolated Rust worker and Studio sandbox",
)


def _fixture(tmp_path, monkeypatch, n):
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    data = fixture("movie.mp4", n, n // 2)
    path = tmp_path / "shift.2byteproj"
    path.write_text(json.dumps(data), encoding="utf8")
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    return path, project


def _compare(project, expected, rng):
    runtime = runtime_of(project)
    rebuilt = EditSequenceRuntime(runtime.sequence)
    assert [(r.id, r.start_ms, r.end_ms, r.text) for r in read_cues(project)] == [
        (r["id"], r["start_ms"], r["end_ms"], r["text"]) for r in expected["cues"]]
    fields = ("id", "source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms")
    for name in ("video_tracks", "audio_tracks", "edit_sequence"):
        if name == "edit_sequence":
            rows, canonical = runtime.sequence.segments, expected[name]["segments"]
        else:
            rows, canonical = getattr(project, name)[0].clips, expected[name][0]["clips"]
        if name == "audio_tracks":
            assert [row.linked_video_clip_id for row in rows] == [v["linked_video_clip_id"] for v in canonical]
        assert [tuple(getattr(r, f) for f in fields) for r in rows] == [
            tuple(r[f] for f in fields) for r in canonical]
    assert runtime.segment_by_id == rebuilt.segment_by_id
    duration = runtime.sequence.timeline_duration_ms
    for at in (0, duration, duration - 1, rng.randrange(duration + 1)):
        assert runtime.segment_at(at) is rebuilt.segment_at(at)
        assert runtime.visible_segments(at, at + 9000) == rebuilt.visible_segments(at, at + 9000)
    for at in (0, 4000, 99999, 100000, rng.randrange(100000)):
        assert runtime.segment_for_source(at) is rebuilt.segment_for_source(at)


def test_random_native_edits_undo_redo_and_branches(tmp_path, monkeypatch):
    path, project = _fixture(tmp_path, monkeypatch, 112)
    rng = random.Random(84731)
    with DocumentClient(path) as client:
        client.request("studio_bind", head="root")
        initial = client.request("studio_snapshot")
        path_to_head = ["root"]
        assert current(project).untranslated() and not current(project)._derived()
        told = []

        def carried():
            """The view after a cut says the same of all captions as all captions do."""
            root = current(project)
            told.append("_identities" in vars(root) and "_has_derived" in vars(root))
            assert root.identities() == tuple((row.id, row.speaker_id) for row in root.tree)
            assert root.untranslated() == {row.id for row in root.tree}

        def checkout(parent, target):
            result = client.request("studio_checkout", parent=parent, target=target)
            apply_patch(project, result["patch"])
            carried()
            _compare(project, client.request("studio_snapshot"), rng)

        for index in range(120):
            parent = path_to_head[-1]
            if len(path_to_head) > 1 and rng.random() < .27:
                checkout(parent, path_to_head[-2])
                if rng.random() < .5:
                    checkout(path_to_head[-2], parent)
                else:
                    path_to_head.pop()
                continue
            seg = rng.choice([s for s in runtime_of(project).sequence.segments if s.duration_ms >= 400])
            left, right = seg.timeline_in_ms, seg.timeline_out_ms
            at = rng.randrange(left + 100, right - 99)
            target = f"edit-{index}"
            cmd = rng.choice([
                dict(op="split", id="video:" + seg.id, at=at, new_id=f"split-{index}"),
                dict(op="ripple", start=left, end=at),
                dict(op="ripple", start=at, end=right),
                dict(op="ripple", start=at - 50, end=at + 50),
                dict(op="delete", ids=["video:" + seg.id]),
            ])
            result = client.request("studio_native", parent=parent, target=target, command=cmd)
            apply_patch(project, result["patch"])
            carried()
            path_to_head.append(target)
            _compare(project, client.request("studio_snapshot"), rng)
        while len(path_to_head) > 1:
            checkout(path_to_head.pop(), path_to_head[-1])
        assert client.request("studio_snapshot") == initial
        assert sum(told) > .9 * len(told)


@pytest.mark.parametrize("bad", [-(2**63), None, "bad"])
def test_shift_rejects_invalid_word_without_advancing(tmp_path, bad):
    data = fixture("movie.mp4", 10, 5)
    data["studio_state"]["caption_timeline"] = dict(instances={
        "c5": dict(words=[dict(start_ms=bad, end_ms=11000)])})
    path = tmp_path / "invalid-word.2byteproj"
    path.write_text(json.dumps(data), encoding="utf8")
    with DocumentClient(path) as client:
        client.request("studio_bind", head="root")
        before = client.request("studio_snapshot")
        with pytest.raises(RuntimeError, match="clock"):
            client.request("studio_native", parent="root", target="bad",
                           command=dict(op="ripple", start=0, end=900))
        assert client.request("studio_snapshot") == before
        assert client.request("studio_status")["head"] == "root"


@pytest.mark.skipif(not os.getenv("TWOBYTE_SHIFT_BENCH"), reason="opt-in CPU sampling")
def test_sample_native_shift(tmp_path, monkeypatch):
    path, project = _fixture(tmp_path, monkeypatch, 10000)
    samples = defaultdict(list)
    with DocumentClient(path) as client:
        client.request("studio_bind", head="root")
        for index in range(101):
            key = f"q{index}"
            for name, op, args in (
                ("Q", "studio_native", dict(parent="root", target=key,
                    command=dict(op="ripple", start=0, end=2000))),
                ("undo", "studio_checkout", dict(parent=key, target="root")),
            ):
                result = client.request(op, **args)
                patch = result["patch"]
                assert len(patch["rows"]) == 3 and patch["shifted"] == 19997
                started = perf_counter()
                apply_patch(project, patch)
                samples[name + ".projection"].append((perf_counter() - started) * 1000)
                samples[name + ".core"].append(result["core_us"] / 1000)
                samples[name + ".ipc"].append(client.transport_stats["roundtrip_ms"])
    for name, times in samples.items():
        warm = sorted(times[1:])
        print(name, "cold/p50/p95/p99/max (ms)", round(times[0], 3),
              *(round(warm[math.ceil(p * len(warm)) - 1], 3) for p in (.5, .95, .99, 1)))
