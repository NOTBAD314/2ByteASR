"""Plan-only delta reads cannot resume, publish, cancel or supersede an active named job."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from twobyteasr.exports import delta_export as delta, export_checkpoints as checkpoints, studio_render
from twobyteasr.projects import studio_project


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_render, "_encoder_devices", lambda: ["synthetic"])
    monkeypatch.setattr(studio_project, "studio_data_root", lambda: tmp_path)
    ff = tmp_path / "input"
    ff.write_bytes(b"synthetic original")
    settings = studio_render.RenderSettings(encoder="libx264", fps=25, incremental=True)

    def request(name=None, collection="A"):
        job = SimpleNamespace(
            settings=settings, export_context={"delivery_mode": "full", "project_path": str(tmp_path / "edit.2byteproj"),
            "output_collection_id": collection, "queue_job_id": "reserved-id"},
            completion_metadata={}, composition_resolved=False, duration_seconds=4, start_seconds=0,
            direct_video_graph=dict(media_pool=[], audio_mix=[]), edit_segments=[], ass_path=None)
        if name is not None:
            job.output_path = name
        return job

    def plan(job):
        result = delta.plan(ff, job, lambda: False)
        assert result is not None
        return result

    return ff, request, plan


def content(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("name", [None, "", "   ", Path(".")])
def test_no_journal_without_a_filename(fixture, tmp_path, name):
    source, job, plan = fixture
    real = job(str(tmp_path / "published.mp4"))
    owner = plan(real)
    assert owner.journal.folder.is_dir()
    before = content(owner.root)
    definition = job(name)
    cold = plan(definition)
    assert owner.root != cold.root and cold.journal is None
    assert not cold.restore(0, tmp_path / "missing")
    with pytest.raises(ValueError):
        cold.commit(0, source)
    cold.save({"0": source, "1": source, "audio": source})
    warm = plan(definition)
    assert warm.restore(0, tmp_path / "warm")
    assert (tmp_path / "warm").read_bytes() == source.read_bytes()
    assert not (warm.root / "pending").exists()
    definition.ass_path = str(tmp_path / "missing.ass")
    definition.export_context["ass_sha256"] = "0" * 64
    checkpoints.preserve_ass(definition, b"caption")
    assert checkpoints.recovery_ass(definition) == definition.ass_path
    assert checkpoints.pending_summary(definition) == {}
    checkpoints.discard_pending(definition)
    assert not (warm.root / "pending").exists()
    assert content(owner.root) == before
    # A named request that already held the ticket must still be able to publish.
    owner.save({"0": source})
    assert owner.index.is_file()
    assert not plan(job(collection="another film")).old


def test_identity_and_owner_boundaries(fixture, tmp_path):
    src, job, plan = fixture
    one = plan(job(str(tmp_path / "one.mp4")))
    two = plan(job(str(tmp_path / "two.mp4")))
    assert one.journal.folder != two.journal.folder
    assert one.journal.folder.exists() and two.journal.folder.exists()
    assert plan(job(str(tmp_path / "one.mp4"), "another film")).root != one.root
    first = plan(job())
    first.save({"0": src, "1": src})
    for change in (dict(width=720), dict(quality=19)):
        other = job()
        other.settings = replace(other.settings, **change)
        assert plan(other).keys["0"] != first.keys["0"]
    # No placeholder name may reach the actual receipt namespace.
    with pytest.raises(ValueError):
        checkpoints.CheckpointJournal(first, job())


@pytest.mark.parametrize("mode", [None, "smart", "auto", "rust", "lossless"])
@pytest.mark.parametrize("variant", ["unnamed", "named"])
def test_only_full_may_plan(fixture, tmp_path, mode, variant):
    source, job, _ = fixture
    candidate = job(str(tmp_path / "out.mp4") if variant == "named" else None)
    if mode is None:
        candidate.export_context.pop("delivery_mode")
    else:
        candidate.export_context["delivery_mode"] = mode
    assert delta.plan(source, candidate, lambda: False) is None
    assert not checkpoints.segment_root(candidate).exists()
