"""A virus scanner or sync tool may hold a file for a few milliseconds (WinError 5 / 32).

1.1.5 made the project file wait that out. The same step elsewhere still gives up at once: exporting subtitles,
the glossary, the recognition history, the answer of a recognition worker. The lock is imitated here, so this runs
anywhere; windows/share_lock.py holds a real one.
"""
import importlib
import json
import os
from pathlib import Path

import pytest


def attribute(name, *modules):
    for module in modules:
        try:
            return getattr(importlib.import_module(module), name)
        except (ImportError, AttributeError):
            continue
    pytest.skip(f"HRM: 此版沒有 {name}")


@pytest.fixture
def brief_lock(monkeypatch):
    """The first replacement of the final file is refused the way Windows refuses it; the next one works."""
    real, refused = os.replace, []

    def replace(source, target, **options):
        if not refused:
            refused.append(str(target))
            error = PermissionError(13, "The process cannot access the file because it is being used by another process")
            error.winerror = 32
            raise error
        return real(source, target, **options)

    monkeypatch.setattr(os, "replace", replace)
    return refused


def test_the_project_file_waits(tmp_path, brief_lock):
    save_project = attribute("save_project", "twobyteasr.projects.studio_project", "twobyteasr.studio_project")
    module = importlib.import_module(save_project.__module__)
    project = module.SubtitleProject(media=module.StudioMedia(path=str(tmp_path / "a.mp4"), duration_ms=3000),
                                     cues=[module.StudioCue("a", 0, 1000, "one")])
    (tmp_path / "a.mp4").write_bytes(b"mp4")
    path = save_project(project, tmp_path / "a.2byteproj")
    assert brief_lock and Path(path).is_file()


def test_exported_subtitles_wait(tmp_path, brief_lock):
    write = attribute("_atomic_text_write", "twobyteasr.exports.studio_subtitle_export", "twobyteasr.studio_subtitle_export")
    write(tmp_path / "a.srt", "1\n00:00:00,000 --> 00:00:01,000\none\n")
    assert brief_lock and (tmp_path / "a.srt").read_text("utf8").endswith("one\n")


def test_learned_terms_wait(tmp_path, brief_lock):
    write = attribute("_atomic_write", "twobyteasr.glossary.glossary_learning", "twobyteasr.glossary_learning")
    write(tmp_path / "learned.json", {"a": 1})
    assert brief_lock and json.loads((tmp_path / "learned.json").read_text("utf8")) == {"a": 1}


def test_the_knowledge_base_waits(tmp_path, brief_lock):
    write = attribute("_atomic_write", "twobyteasr.glossary.knowledge_base", "twobyteasr.knowledge_base")
    write(tmp_path / "a.md", "text")
    assert brief_lock and (tmp_path / "a.md").read_text("utf8") == "text"


def test_the_recognition_history_waits(tmp_path, brief_lock):
    index = attribute("RecognitionHistoryIndex", "twobyteasr.recognition.recognition_history", "twobyteasr.recognition_history")
    index.write(tmp_path / "index.json", {"entries": {}})
    assert brief_lock and (tmp_path / "index.json").is_file()


@pytest.mark.parametrize("worker", ["qwen_asr_worker", "qwen_aligner_worker", "cohere_asr_worker", "sensevoice_worker", "mfa_aligner_worker"])
def test_the_answer_of_a_worker_waits(tmp_path, brief_lock, worker):
    attribute("_atomic_write", worker)(tmp_path / "answer.json", {"segments": [1]})
    assert brief_lock and json.loads((tmp_path / "answer.json").read_text("utf8")) == {"segments": [1]}
