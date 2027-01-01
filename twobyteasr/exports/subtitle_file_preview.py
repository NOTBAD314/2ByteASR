"""What a subtitle file will say, before it is written (导出 › 只要字幕, 2026-12-20).

The real exporters write a small copy of the project (the first captions of the file) into a temporary folder
and the text is read back, so the preview cannot differ from the file. The document is copied once on the GUI
thread, as an export does, and checked once (the check fills in old media tracks, so a second one on the same
copy reports a duplicate); everything after that runs on one worker thread. Only the newest request is shown.
"""
from __future__ import annotations

import copy
import tempfile
import threading
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .studio_subtitle_export import SubtitleExportOptions

CAPTIONS, LINES = 14, 400


@dataclass(frozen=True)
class PreviewFile:
    """One planned file: which format, whose captions, which language."""
    format: str
    speaker_id: str = ""
    layer: str = ""


def first_captions(project, speaker_id: str = "", layer: str = "", limit: int = CAPTIONS) -> list:
    """The captions the file begins with, as the project stores them."""
    from ..timeline.studio_edit_sequence import projected_cues, source_cue_id_of
    view = copy.copy(project)
    view.cues = project.visible_cues()
    if layer == "translation":          # this file leaves the untranslated ones out
        from .studio_subtitle_export import _translated_cues
        view.cues = _translated_cues(project, view.cues)
    shown = sorted((cue for cue in projected_cues(view, domain="timeline") if not speaker_id or cue.speaker_id == speaker_id),
                   key=lambda cue: (cue.start_ms, cue.end_ms, str(cue.id)))[:limit]
    wanted = {key for cue in shown for key in (cue.id, source_cue_id_of(cue.id))}
    return [cue for cue in view.cues if cue.id in wanted]


def file_text(project, file: PreviewFile, options: SubtitleExportOptions) -> str:
    """The beginning of ``file``, written and read back; ``project`` itself is not touched."""
    from .studio_subtitle_export import export_language_layers, export_subtitle_artifacts
    from .subtitle_snapshot import owned_export_project
    project = owned_export_project(project)
    view = copy.copy(project)
    view.cues = first_captions(project, file.speaker_id, file.layer)
    if not view.cues:
        return ""
    mode = "per_speaker" if file.speaker_id else "combined"
    with tempfile.TemporaryDirectory(prefix="2byte-subtitle-preview-", ignore_cleanup_errors=True) as folder:
        if options.language_layers and file.format in ("srt", "json"):
            result = export_language_layers(view, folder, "preview", (file.layer or "json",), speaker_mode=mode,
                                            translation_first=options.translation_first,
                                            punctuation_mode=options.punctuation_mode)
            artifacts = result.artifacts
        else:
            layers = (file.layer,) if file.layer else ()
            artifacts = export_subtitle_artifacts(view, folder, "preview", replace(
                options, formats=frozenset({file.format}), speaker_mode=mode, language_layers=layers))
        path = next((Path(item.path) for item in artifacts if item.format == file.format), None)
        text = path.read_text("utf-8") if path is not None else ""
    if file.format == "jianying":
        return _tracks(text)
    if file.format == "ass":
        # The styles fill the first screen; what people look for is the captions.
        head, mark, events = text.partition("[Events]")
        text = mark + events if mark else head
    return "\n".join(text.splitlines()[:LINES])


def _tracks(content: str) -> str:
    """A 剪映 draft is one long line of JSON: show what stands on its tracks."""
    from ..i18n import tr
    from .subtitle_formats_extra import parse_jianying
    lines, track = [], None
    for row in parse_jianying(content):
        if row.track != track:
            track = row.track
            lines += [*([""] if lines else []), tr("轨道：{name}", name=track), ""]
        lines += [f"{_time(row.start_ms)} --> {_time(row.end_ms)}", *row.text.splitlines(), ""]
    return "\n".join(lines[:LINES]).rstrip()


def _time(milliseconds: int) -> str:
    seconds, ms = divmod(max(0, int(milliseconds)), 1000)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d},{ms:03d}"


class SubtitleFilePreview(QObject):
    """Asks for a file's text; ``ready`` brings it back on the GUI thread with the ticket it was asked under."""

    ready = Signal(int, str, bool)      # ticket, text (or the problem), ok

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ticket = 0
        self._lock = threading.Lock()
        self._copy = (None, None)       # (what the copy was taken from, the copy)

    def ask(self, project, file: PreviewFile, options: SubtitleExportOptions, *, verified=None) -> int:
        from .subtitle_snapshot import SubtitleSnapshot, owned_export_project
        self._ticket += 1
        ticket = self._ticket
        source = (id(project), project.project_id, project.updated_at, id(verified),
                  getattr(getattr(project, "_studio_state_runtime", None), "revision", 0))
        taken, document = self._copy
        if taken != source:
            document = [SubtitleSnapshot.capture(project) if verified is None else verified, None]
            self._copy = (source, document)

        def work():
            with self._lock:
                if ticket != self._ticket:
                    return
                try:
                    if document[1] is None:
                        if verified is None:
                            local = document[0].materialize()
                        else:
                            # Rebuild from the checked ticket off-thread. Never
                            # call the Studio writer or borrow the editor here.
                            from ..projects.studio_project import SubtitleProject
                            local = SubtitleProject.from_dict(verified.to_payload(), owned=True)
                        document[1], document[0] = owned_export_project(local), None
                    text, ok = file_text(document[1], file, options), True
                except Exception as exc:        # the same problem the export would report
                    text, ok = str(exc), False
                try:
                    self.ready.emit(ticket, text, ok)
                except RuntimeError:
                    pass                        # the page was closed meanwhile
        threading.Thread(target=work, name="subtitle-file-preview", daemon=True).start()
        return ticket

    def is_newest(self, ticket: int) -> bool:
        return ticket == self._ticket

    def forget(self) -> None:
        """Nothing that is still running may answer, and the copy of the document goes."""
        self._ticket += 1
        self._copy = (None, None)


__all__ = ["PreviewFile", "SubtitleFilePreview", "file_text", "first_captions"]
