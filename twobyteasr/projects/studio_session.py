"""Canonical core state for a Subtitle Studio editing session."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QUndoStack

    from .studio_project import StudioCue, SubtitleProject
    from .studio_runtime_state import ProjectStateRuntime


@dataclass(slots=True)
class StudioSession:
    """Core Studio state without QObject ownership or UI responsibilities."""

    project: SubtitleProject | None = None
    project_path: Path | None = None
    # Which caption is which (2026-12-23, user: playing, choosing and editing must not share a field).
    # The playhead itself is ``timeline.playhead_ms``.
    selected_cue_id: str = ""           # chosen by the user, or by the edit named next; the inspector shows it
    borrowed_selection_id: str = ""     # ... chosen by an edit only: let go where the playhead leaves it
    left_selection_id: str = ""         # ... that the playhead has since passed another caption of
    # Transient presentation state, never serialized or used as an edit scope.
    active_cue_id: str = ""
    active_cue_ids: frozenset[str] = field(default_factory=frozenset)
    # E's clock target is independent of manual selection and the editor lock.
    playhead_target_id: str = ""        # the caption the playhead is at: E and commands without a choice
    observed_playhead_target_id: str | None = None
    preferred_subtitle_speaker: str = ""
    _cue_lookup: dict[str, StudioCue] = field(default_factory=dict)
    undo_stack: QUndoStack | None = None
    runtime: ProjectStateRuntime | None = None
    generation: int = 0
    close_reason: str = ""

    def choose(self, cue_id: str) -> None:
        """The one caption editing commands are about. The document keeps the same note: an edit that names
        no caption brings that one back, and a choice taken away has to be gone there as well (2026-12-24:
        after Esc and one cut, Delete removed a caption nobody saw as chosen)."""
        self.selected_cue_id = str(cue_id or "")
        runtime = getattr(self.project, "_studio_state_runtime", None)
        if runtime is not None:
            runtime.selected_cue_id = self.selected_cue_id

    def close(self, reason: str = "") -> int:
        """Invalidate every project-owned reference without closing page services."""
        self.generation += 1
        self.close_reason = str(reason or "")
        from .project_disk import release_open
        from .studio_project import release_formal_cache
        release_open(self.project)
        release_formal_cache(self.project_path)
        self.project = None
        self.project_path = None
        self.selected_cue_id = ""
        self.borrowed_selection_id = self.left_selection_id = ""
        self.active_cue_id = ""
        self.active_cue_ids = frozenset()
        self.playhead_target_id = ""
        self.observed_playhead_target_id = None
        self.preferred_subtitle_speaker = ""
        self._cue_lookup = {}
        self.runtime = None
        if self.undo_stack is not None:
            self.undo_stack.clear()
        return self.generation
