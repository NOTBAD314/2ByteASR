"""A ripple's history step is written out from its two caption roots once, not at every later step."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_split_journal_20261208 import app, page_for  # noqa: F401
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import read_cues
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.subtitle_rules.subtitle_translation import translation_view
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


def shown(project):
    return ([(c.id, c.start_ms, c.end_ms, c.text) for c in read_cues(project)],
            dict(translation_view(project, include_status=False)))


def test_a_second_reading_of_the_history_does_not_work_the_ripple_out_again(app, tmp_path, monkeypatch):
    page, stack, owner = page_for(tmp_path, 'records')
    project = page.project
    start = shown(project)
    stack.push(ripple_ranges_command(project, [(20_000, 27_500)]))
    stack.push(ripple_ranges_command(project, [(40_000, 43_000)]))
    rippled = shown(project)
    assert rippled != start and not owner.legacy
    graph = history.journal(project)
    deferred = [node['delta'] for node in graph['nodes'].values()
                if isinstance(node.get('delta'), edit_journal.JournalRecords) and node['delta'].deferred]
    assert len(deferred) == 2
    worked_out = []
    original = edit_journal.CaptionChange.records
    monkeypatch.setattr(edit_journal.CaptionChange, 'records',
                        lambda self: worked_out.append(self) or original(self))
    plain = edit_journal.plain_graph(graph)          # a reader on the managed path leaves the steps as they are
    assert len(worked_out) == 2 and all(delta.deferred for delta in deferred)
    first = edit_journal.plain_graph(graph, keep=True)
    assert len(worked_out) == 4 and not any(delta.deferred for delta in deferred) and first == plain
    again = edit_journal.plain_graph(graph, keep=True)
    assert len(worked_out) == 4
    assert again == first and all(isinstance(node['delta'], list) for node in again['nodes'].values())
    # The written-out steps still take the document back and forth.
    stack.undo()
    stack.undo()
    assert shown(project) == start
    stack.redo()
    stack.redo()
    assert shown(project) == rippled


def test_undo_after_leaving_the_managed_path_reads_the_written_steps(app, tmp_path, monkeypatch):
    page, stack, owner = page_for(tmp_path, 'records')
    project = page.project
    start = shown(project)
    stack.push(ripple_ranges_command(project, [(20_000, 27_500)]))
    rippled = shown(project)
    project.cues[3].text = project.cues[3].text          # something borrows the whole caption list
    assert owner.legacy
    worked_out = []
    original = edit_journal.CaptionChange.records
    monkeypatch.setattr(edit_journal.CaptionChange, 'records',
                        lambda self: worked_out.append(self) or original(self))
    stack.undo()
    assert shown(project) == start
    stack.redo()
    assert shown(project) == rippled
    assert not worked_out
