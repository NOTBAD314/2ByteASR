"""F92: a step that drops an emptied track below another one: from then on the project cannot be saved (Rust line).

Two layers, each on a track of its own, are nested together while a third layer lies above them. The track in the middle goes. The window counts
the tracks again (the third layer moves from place 3 to place 2), the step had handed the old places to the Rust document.
"""
import pytest

from tests import translation_layers as walk
from tests.studio_layers import studio
from tests.test_nested_sequences import add_matte, clips, nest


def saved(page, when):
    page.save()
    walk.pump(8, lambda: any(word in page.save_state.text() for word in ('已保存', '失败')))
    said = page.save_state.text(), page.save_state.toolTip()
    assert '失败' not in said[0], f'{when}: {said}'
    assert [track.z_index for track in page.project.video_tracks] == list(range(len(page.project.video_tracks)))


def there_and_back(page):
    saved(page, 'done')
    page.undo_stack.undo()
    saved(page, 'undone')
    page.undo_stack.redo()
    saved(page, 'done again')


@pytest.mark.parametrize('above, two', [(True, True), (False, True), (True, False)], ids=['two-under-a-third', 'two-alone', 'one-under-a-second'])
def test_nested_and_saved(tmp_path, monkeypatch, above, two):
    with studio(tmp_path, monkeypatch) as page:
        made = [add_matte(page, '#e03030')]
        if two:
            made.append(add_matte(page, '#30c050'))
        if above:
            add_matte(page, '#4060e0')
        saved(page, 'layers made')
        nest(page, made)
        there_and_back(page)


def test_a_track_emptied_by_any_step_of_the_media_graph(tmp_path, monkeypatch):
    """The way 撤掉一处 of the AI's cuts goes as well (edit_ledger_commands.withdraw_command)."""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import remove_video_clip
    with studio(tmp_path, monkeypatch) as page:
        add_matte(page, '#e03030')
        middle = add_matte(page, '#30c050')
        add_matte(page, '#4060e0')
        track = clips(page)[middle][0]
        page.undo_stack.push(media_graph_command(page.project, 'take away', lambda working: remove_video_clip(working, track, middle)))
        assert track not in [item.id for item in page.project.video_tracks]
        there_and_back(page)
