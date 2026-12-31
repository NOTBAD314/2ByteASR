"""Collect review-only evidence without writing or undoing formal terminology."""
from __future__ import annotations

from PySide6.QtCore import QTimer

from ..glossary.silent_term_harvester import capture, enqueue
from ..timeline.studio_commands import SetCueFieldsCommand


def _failed(page, exc):
    label = getattr(page, "save_state", None)
    if label is not None:
        label.setText("字幕修改已保留，学习候选暂未记录。" + str(exc)[:120])


def collect_manual_edit(page, studio_project, before, after, token, **metadata):
    """Sampling failure never prevents the caption transaction from completing."""
    ids = tuple(getattr(studio_project, "glossary_ids", None) or ())
    from ..subtitle_rules.language_rules import project_language
    from ..app import extension_events
    store = page._learning_store
    language = project_language(studio_project) or 'und'
    notify = metadata.get('origin') != 'visual_adopted' and extension_events.has('subtitle_edited')
    project_id = studio_project.project_id
    def collect():
        rows = capture(store, before, after, token=token, ids=ids, project_id=project_id, language=language, **metadata)
        pairs = ()
        if notify:
            from ..glossary.glossary_learning import extract_term_replacements
            from ..glossary.silent_term_harvester import vocabulary
            pairs = extract_term_replacements(before, after, canonical_terms=vocabulary(ids)[0])
        return rows, pairs
    task = enqueue(store.path, collect)
    def finished(result):
        rows, pairs = result
        if notify:
            _tell_extensions(studio_project, before, after, ids, pairs, language)
        return rows
    _after_write(page, studio_project, task, finished)
    return task


def after_evidence(page, project, callback):
    """Call back on the GUI thread once everything noted so far is on disk."""
    _after_write(page, project, enqueue(page._learning_store.path, lambda: ()), callback)


def _after_write(page, project, task, callback=None):
    from collections import deque
    timer = getattr(page, '_term_write_timer', None)
    if timer is None:
        jobs = page._term_write_jobs = deque()
        timer = page._term_write_timer = QTimer(page)
        timer.setInterval(80)

        def deliver():
            while jobs and jobs[0][1].done():
                owner, future, notify = jobs.popleft()
                if page.project is not owner:
                    continue
                try:
                    rows = future.result()
                    if notify:
                        rows = notify(rows)
                    if rows and getattr(page, '_term_harvest', None) is not None:
                        page._term_harvest.dirty()
                except Exception as exc:
                    _failed(page, exc)
            if not jobs:
                timer.stop()

        timer.timeout.connect(deliver)
    page._term_write_jobs.append((project, task, callback))
    if not timer.isActive():
        timer.start()


class _VisualTermEdit(SetCueFieldsCommand):
    def __init__(self, *args, observe_visual, **kwargs):
        super().__init__(*args, **kwargs)
        self.observe_visual = observe_visual

    def _apply(self, values):
        super()._apply(values)
        if (tell := self.on_screen()) is not None:
            tell(values is self.before)

    def on_screen(self):
        """The glossary learns from the words the project shows: after the writer took them, and again at an undo."""
        return self.observe_visual


def visual_command_for(page, project, cue, replacement, projected_id):
    from functools import partial
    panel = getattr(page, '_visual_context_panel', None)
    if panel is None or panel.project is not project:
        return SetCueFieldsCommand
    row = next((item for item in panel._selection() if item.cue.id == projected_id and
                item.original == cue.text and item.replacement == replacement), None)
    if row is None:
        return SetCueFieldsCommand
    from ..glossary.glossary_learning import new_evidence_token
    from ..timeline.studio_commands import cue_by_id
    token, identity, original = new_evidence_token(), cue.id, cue.text
    witness = {'text': row.evidence_text[:240], 'source': row.source, 'time_ms': row.evidence_time_ms}
    def observe(undo):
        if page.project is not project:
            return
        actual = cue_by_id(project, identity).text
        page._manual_text_baselines[identity] = actual
        try:
            if undo:
                revert_learning(page, [token])
            elif actual == replacement:
                collect_manual_edit(page, project, original, replacement, token, project=str(project.project_id),
                                    cue_id=identity, context=replacement, visual=witness,
                                    origin='visual_adopted', source=witness['source'])
        except Exception as exc:
            _failed(page, exc)
    return partial(_VisualTermEdit, observe_visual=observe)


def _tell_extensions(studio_project, before, after, ids, pairs, language):
    """Deliver the existing extension event on the UI thread."""
    try:
        from ..app import extension_events
        if not extension_events.has("subtitle_edited"):
            return
        extension_events.emit("subtitle_edited", before=str(before or ""), after=str(after or ""),
                              replacements=[tuple(pair) for pair in pairs], glossary_ids=list(ids),
                              language=language, project=studio_project)
    except Exception:
        pass


def revert_learning(page, tokens, *, cue_after_text=None):
    store = page._learning_store
    task = enqueue(store.path, store.revert_evidence_tokens, tuple(tokens), cue_after_text=cue_after_text)
    _after_write(page, page.project, task)
    return task
