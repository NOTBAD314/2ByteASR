"""G02: validate every candidate before replacing any user's artifact."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia
from twobyteasr.exports import studio_subtitle_export as export

def project(text="中文😀字幕"):
    p = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=3000),
                        cues=[StudioCue("c", 100, 2100, text)])
    p.validate()
    return p

@pytest.mark.parametrize("fmt,text", [("srt", "第一行\r\n第二行"), ("txt", "甲\u2028乙"), ("txt", "甲\u2029乙"), ("ass", "甲\r\n乙{x} C:\\path")])
def test_real_newline_variants_export_and_read_back(tmp_path, fmt, text):
    p = project(text)
    artifacts = export.export_subtitle_artifacts(p, tmp_path, "result", export.SubtitleExportOptions(frozenset({fmt})))
    assert export.verify_subtitle_artifact(artifacts[0], p).valid

def test_verification_failure_preserves_all_old_formats(tmp_path, monkeypatch):
    originals = {fmt: ("旧成果" + fmt).encode("utf8") for fmt in ("json", "srt", "txt")}
    for fmt, data in originals.items(): (tmp_path / f"result.{fmt}").write_bytes(data)
    real = export.verify_subtitle_artifact
    def fail_last(artifact, p):
        if artifact.format == "txt": raise RuntimeError("injected verification failure")
        return real(artifact, p)
    monkeypatch.setattr(export, "verify_subtitle_artifact", fail_last)
    with pytest.raises(RuntimeError):
        export.export_subtitle_artifacts(project(), tmp_path, "result", export.SubtitleExportOptions(frozenset(originals)))
    assert {fmt: (tmp_path / f"result.{fmt}").read_bytes() for fmt in originals} == originals
    assert len(list(tmp_path.iterdir())) == 3

def test_disk_full_during_staging_preserves_previous_outputs(tmp_path, monkeypatch):
    for fmt in ("json", "txt"): (tmp_path / f"result.{fmt}").write_bytes(b"old")
    real = export._atomic_text_write
    def write(path, content):
        if path.suffix == ".txt": raise OSError(28, "disk full")
        real(path, content)
    monkeypatch.setattr(export, "_atomic_text_write", write)
    with pytest.raises(OSError):
        export.export_subtitle_artifacts(project(), tmp_path, "result", export.SubtitleExportOptions(frozenset({"json", "txt"})))
    assert all((tmp_path / f"result.{fmt}").read_bytes() == b"old" for fmt in ("json", "txt"))
    assert len(list(tmp_path.iterdir())) == 2

def test_locked_publish_target_reports_partial_success(tmp_path, monkeypatch):
    target = tmp_path / "result.txt"
    target.write_bytes(b"old-txt")
    from twobyteasr.exports import own_exports
    real = own_exports.replace_atomic
    def replace(source, dest):
        if os.fspath(dest) == str(target): raise PermissionError("locked target")
        return real(source, dest)
    monkeypatch.setattr(own_exports, "replace_atomic", replace)
    with pytest.raises(Exception) as caught:
        export.export_subtitle_artifacts(project(), tmp_path, "result", export.SubtitleExportOptions(frozenset({"json", "txt"})))
    assert target.read_bytes() == b"old-txt"
    assert [a.format for a in caught.value.published] == ["json"]
    assert "1" in str(caught.value)
    assert len(list(tmp_path.iterdir())) == 2

def test_success_all_formats_reopens_with_same_unicode_and_times(tmp_path):
    from twobyteasr.projects.studio_project import save_project, load_project
    p = project()
    loaded = load_project(save_project(p, tmp_path / "input.2byteproj"))
    artifacts = export.export_subtitle_artifacts(loaded, tmp_path / "out", "result", export.SubtitleExportOptions(frozenset({"json", "txt", "srt", "ass"})))
    assert len(artifacts) == 4
    assert all(export.verify_subtitle_artifact(a, loaded).valid for a in artifacts)

def test_speaker_filename_collisions_remain_unique_on_windows(tmp_path):
    from twobyteasr.projects.studio_project import StudioSpeaker
    p = project()
    ids = ["A", "A_3", "a"]
    p.speakers = [StudioSpeaker(s, s) for s in ids]
    p.cues = [StudioCue(str(i), 0, 1000, s, speaker_id=s) for i, s in enumerate(ids)]
    artifacts = export.export_subtitle_artifacts(p, tmp_path, "result", export.SubtitleExportOptions(frozenset({"json"}), "per_speaker"))
    assert len({a.path.name.casefold() for a in artifacts}) == 3
    import json
    assert [json.loads(a.path.read_text(encoding="utf8"))["cues"][0]["speaker_id"] for a in artifacts] == ids

def test_empty_first_srt_cue_does_not_consume_next_record(tmp_path):
    p = project('')
    p.cues.append(StudioCue('second', 2200, 2800, '第二条'))
    artifacts = export.export_subtitle_artifacts(p, tmp_path, 'empty-first', export.SubtitleExportOptions(frozenset({'srt'})))
    # Delivery omits the blank display row. Compare against the exact published view.
    from dataclasses import replace
    assert artifacts[0].cue_count == 1
    assert export.verify_subtitle_artifact(artifacts[0], replace(p, cues=[p.cues[1]])).valid
    # The raw SRT codec must also retain an explicitly encoded empty first row.
    raw = tmp_path / "raw.srt"
    raw.write_text(export.compile_srt(p.cues), encoding="utf8")
    assert export.verify_subtitle_artifact(replace(artifacts[0], path=raw, cue_count=2), p).valid


@pytest.mark.parametrize("failure", ["mismatched-id", "folder-rename", "locked-companion"])
def test_whole_draft_survives_failed_publication(tmp_path, monkeypatch, failure):
    from twobyteasr.exports import subtitle_formats_extra as extra
    import json
    options = export.SubtitleExportOptions(frozenset({"jianying"}))
    first, = export.export_subtitle_artifacts(project(), tmp_path, "draft", options)
    folder = first.path.parent
    meta = folder / "draft_meta_info.json"
    (folder / "custom.bin").write_bytes(b"editor assets")
    old = {p.name: p.read_bytes() for p in folder.iterdir()}
    assert json.loads(old[first.path.name])["id"] == json.loads(old[meta.name])["draft_id"]
    close = lambda: None
    if failure == "mismatched-id":
        compile_pair = extra.compile_jianying

        def broken(*args, **kwargs):
            content, companion = compile_pair(*args, **kwargs)
            data = json.loads(companion)
            data["draft_id"] = "another draft"
            return content, json.dumps(data)

        monkeypatch.setattr(extra, "compile_jianying", broken)
    elif failure == "folder-rename":
        rename = os.rename

        def fail_install(source, destination):
            if destination == folder and source.parent != tmp_path:
                raise PermissionError("locked")
            rename(source, destination)

        monkeypatch.setattr(extra.os, "rename", fail_install)
    else:
        if os.name != "nt":
            pytest.skip("Windows sharing lock")
        lock = meta.open("rb")
        close = lock.close
    try:
        with pytest.raises(OSError):
            export.export_subtitle_artifacts(project("new"), tmp_path, "draft", options)
    finally:
        close()
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == old
    assert list(tmp_path.iterdir()) == [folder]


def test_successful_draft_keeps_previous_folder_intact(tmp_path):
    import json
    options = export.SubtitleExportOptions(frozenset({"jianying"}))
    first, = export.export_subtitle_artifacts(project(), tmp_path, "draft", options)
    old = first.path.read_bytes()
    second, = export.export_subtitle_artifacts(project("new"), tmp_path, "draft", options)
    assert (second.kept / first.path.name).read_bytes() == old != second.path.read_bytes()
    for folder in (second.kept, second.path.parent):
        assert json.loads((folder / first.path.name).read_bytes())["id"] == json.loads(
            (folder / "draft_meta_info.json").read_bytes())["draft_id"]


@pytest.mark.parametrize("when", ["during", "after"])
def test_external_edits_never_become_our_own(tmp_path, monkeypatch, when):
    import tempfile
    from twobyteasr.storage import guarded_publish
    from twobyteasr.exports import own_exports
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "preview"))
    monkeypatch.setattr(own_exports, "_register", lambda: tmp_path / "owned.json")
    options = export.SubtitleExportOptions(frozenset({"srt"}))
    first, = export.export_subtitle_artifacts(project(), tmp_path, "film", options)
    original = first.path.read_bytes()
    edited = original + b"editor"
    with monkeypatch.context() as m:
        if when == "during":
            exchange = guarded_publish._exchange

            def concurrent(new, target, backup):
                if target == first.path and backup.suffix == ".displaced":
                    first.path.write_bytes(edited)
                exchange(new, target, backup)

            m.setattr(guarded_publish, "_exchange", concurrent)
            with pytest.raises(export.SubtitlePublicationError):
                export.export_subtitle_artifacts(project("next"), tmp_path, "film", options)
        else:
            publish = own_exports.replace_atomic

            def external_edit(new, target):
                publish(new, target)
                if target == first.path:
                    first.path.write_bytes(edited)

            m.setattr(own_exports, "replace_atomic", external_edit)
            export.export_subtitle_artifacts(project("next"), tmp_path, "film", options)
    assert first.path.read_bytes() == edited
    third, = export.export_subtitle_artifacts(project("third"), tmp_path, "film", options)
    assert third.kept.read_bytes() == edited
