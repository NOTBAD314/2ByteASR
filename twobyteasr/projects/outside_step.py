"""What changes a saved project beside its edit history becomes the newest step of that history.

The history names a caption by its place in the list. The finished page, a retry, a recognition and
the cutting tool put captions in or take them out in the file itself: the steps made before then met
other captions, and a jump wrote one caption's old text into its neighbour. As a step like any other
the change is taken back first, so every earlier step finds the captions it knew.
"""
from datetime import datetime, timezone
from uuid import uuid4

from .edit_journal import changes, named_captions


def _external(project):
    """The recognition evidence of a project that nobody read yet: where it is kept."""
    return vars(project).get('_external_asr')


def _values(project):
    from ..studio.history_drawer_ui import FIELDS, _plain
    return {name: _plain(project, name, capture=True) for name in FIELDS
            if name != 'asr_evidence' or not _external(project)}


class OutsideStep:
    """Made of the project as its history left it. ``add`` files what has changed since."""

    def __init__(self, project):
        from ..studio.history_drawer_ui import journal
        self.graph = journal(project)
        self.evidence = _external(project)
        self.values = _values(project) if self.graph['nodes'] else None

    def add(self, project, label):
        """``project`` is the same document as it is about to be written, perhaps another copy of it."""
        if self.values is None:
            return
        from ..studio.history_drawer_ui import _named_rows, _store
        before, now = self.values, _values(project)
        if ('asr_evidence' in before) != ('asr_evidence' in now):
            from .recognition_evidence_store import read_or_recover
            try:
                before.setdefault('asr_evidence', self.evidence and read_or_recover(*self.evidence))
                now.setdefault('asr_evidence', project.asr_evidence)
            except (OSError, ValueError):
                now.pop('asr_evidence', None)   # damaged where it is kept: the change is written without it
        delta = []
        for name in now:
            changes(before[name], now[name], [name], delta)
        graph = self.graph
        if delta:
            node, captions, rows = uuid4().hex, named_captions(delta, project.cues), _named_rows(project, delta)
            graph = {**graph, 'head': node, 'nodes': {**graph['nodes'], node: dict(
                parent=graph['head'], time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                label=str(label), delta=delta, star=False, **({'captions': captions} if captions else {}),
                **({'rows': rows} if rows else {}))}}
        _store(project, graph)


__all__ = ['OutsideStep']
