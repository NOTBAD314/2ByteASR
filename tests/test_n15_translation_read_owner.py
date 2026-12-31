"""Looking at a translation lock must not change the next formal save."""
from types import SimpleNamespace

import pytest
from tests.test_workbench_edits_keep_locked_captions import studio
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.unified_document import attached
from twobyteasr.studio.studio_text_tools import locked_translations, split_locked


@pytest.mark.parametrize('locked', [True, False])
def test_split_eligibility_keeps_the_managed_root(studio, locked):
    page = studio()
    project = page.project
    session = attached(project)
    assert session is not None
    owner = vars(project)['_formal_owner']
    # The original fixture only supplies source text.
    page.cue_controller.set_translation("b", "my translation")
    from twobyteasr.projects.document_read import read_value
    assert read_value(project, "generation_metadata", "translations")["b"] == "my translation"
    cue = read_cue_by_id(project, "b")
    view = SimpleNamespace(locked_speakers={"translation"} if locked else set())
    start = session.head, session.client.revision, page.undo_stack.index()
    assert not owner.legacy and owner.snapshot is not None
    assert locked_translations(project, [cue], view) == locked
    free, blocked = split_locked(project, ["b"], view, recut=True, lookup={"b": cue})
    assert bool(blocked) == locked and bool(free) != locked
    assert not owner.legacy and owner.snapshot is not None
    assert (session.head, session.client.revision, page.undo_stack.index()) == start
