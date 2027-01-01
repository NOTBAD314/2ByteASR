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


def test_retry_preview_and_status_preserve_the_native_document(studio):
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.recognition.processing_recovery import capture_unit, input_matches
    from twobyteasr.subtitle_rules import subtitle_translation as st

    page = studio()
    project = page.project
    session = attached(project)
    assert session is not None and page.cue_controller.set_translation("b", "保留译文")
    root = published_root(project)
    owner = vars(project)["_formal_owner"]
    start = session.head, session.client.revision, page.undo_stack.index()
    assert root is not None and owner.snapshot is not None
    preview = capture_unit(project, {"capture_by_id": True, "cue_ids": ["b"]})
    assert input_matches(project, preview)
    assert st.cue_status(project, "b") == st.MANUAL
    assert st.translation_view(project)["b"]["text"] == "保留译文"
    assert st.translation_source(project).records["b"]["text"] == "保留译文"
    assert attached(project) is session and published_root(project) is root
    assert owner.snapshot is not None and not owner.legacy
    assert (session.head, session.client.revision, page.undo_stack.index()) == start
    page.undo_stack.undo()
    assert not input_matches(project, preview)
    page.undo_stack.redo()
    assert input_matches(project, preview)
    assert attached(project) is session and not owner.legacy
