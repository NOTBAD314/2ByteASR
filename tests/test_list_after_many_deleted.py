"""Several captions that are not beside each other deleted at once, after some code borrowed all captions."""
import pytest

from tests import translation_layers as walk


@pytest.mark.parametrize('gone', [('c1', 'c14', 'c60'), ('c0', 'c79')])
def test_the_list_follows_when_captions_far_apart_are_deleted_together(tmp_path, monkeypatch, gone):
    from twobyteasr.timeline.studio_selection import ClipSelection
    lines = {f'c{n}': f'line {n}' for n in range(80)}    # from 64 captions on the project keeps them as one document
    with walk.opened(walk.film(tmp_path, lines), monkeypatch) as page:
        model, listed = page.cue_model, lambda: [model.cue_at(row).id for row in range(model.rowCount())]
        assert len(page.project.cues) == 80              # what moving a caption or the translation window does first
        first = listed()
        assert first == list(lines)
        page.timeline._publish_clip_selection(ClipSelection(set(), set(), set(gone)))
        page._command_callbacks['delete']()
        assert [cue.id for cue in page.project.cues] == [key for key in first if key not in gone]
        assert listed() == [key for key in first if key not in gone]
        assert not getattr(page.project._studio_state_runtime, 'subscriber_errors', ())
        page.undo_stack.undo()
        assert listed() == first
