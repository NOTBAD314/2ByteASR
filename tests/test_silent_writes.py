"""What the program does to an open project without being asked for an edit, or beside one: the writer hears of it.

A project written past the writer looks fine until the next save, which is then refused for ever.
"""
import pytest

from tests.studio_layers import planted, opened
from tests.test_everyday_actions import Visit, film, pump, typed
from tests.writer_desk import needs_writer


def made(folder, change=lambda project: None):
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.studio_project_controller import save_project
    path = film(folder)
    project = load_project(path)
    change(project)
    return save_project(project, path)


def names(page):
    return [speaker.name for speaker in page.project.speakers]


# --- a scheme on the open project --------------------------------------------------------------------------------

@pytest.fixture
def scheme(tmp_path, monkeypatch):
    """A scheme with a name for a speaker and a word it always puts right."""
    data = tmp_path/'data'
    data.mkdir()
    monkeypatch.setenv('LOCALAPPDATA', str(data))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(data))
    from twobyteasr.projects.series_store import SeriesStore
    store = SeriesStore()
    made_of = store.create('系列')
    store.settle(made_of.id, [dict(kind='cast_add', checked=True, payload=dict(name='小兔', color='#ff0000', role=''))])
    for episode in ('1', '2', '3'):
        store.record_rule_outcome(made_of.id, 'alias:words->WORDS', 'words', episode_id=episode, clean_adopted=True)
    store.set_rule_graduated(made_of.id, 'alias:words->WORDS', True)
    store.set_last_selected(made_of.id)
    record = store.get(made_of.id)
    record.pipeline = dict(record.pipeline, enabled=True, run_glossary=True, run_speakers=True, auto_apply_graduated=True)
    store.save(record)
    return store, store.get(made_of.id)


def scheme_does(page, how, store, record):
    from twobyteasr.projects.auto_pipeline import AutoPipelineConfig
    from twobyteasr.studio import studio_finish_flow as finish
    if how == 'switched':                                       # 「新片自动套用」
        finish.handle_pipeline_quick_toggle(page, AutoPipelineConfig.from_dict(record.pipeline))
    elif how == 'applied':                                      # 「现在套用到本片」
        assert finish.run_scheme_now(page)
    elif how == 'names':                                        # 「套用常用说话人」
        assert finish.apply_series_cast_to_project(page, record.id, store=store)[0]
    elif how == 'remembered':
        finish.remember_project_speakers(page, store=store, series_id=record.id)
    elif how == 'delivered':                                    # a recognition result that comes in
        assert page.project_controller._maybe_run_auto_pipeline(page.project, expected_result_ref=dict(any=1), refresh_ui=True)


@pytest.mark.parametrize('how', ('switched', 'applied', 'names', 'remembered', 'delivered'))
def test_a_scheme_on_the_open_project_is_saved_and_undone(tmp_path, monkeypatch, scheme, how):
    needs_writer()

    def unnamed(project):
        project.speakers[0].name = 'S00'
        project.studio_state['locked_cue_ids'] = ['two']
    with opened(made(tmp_path, unnamed), monkeypatch) as page:
        visit = Visit(page)
        before = visit.meaning()
        scheme_does(page, how, *scheme)
        pump(.3)
        after = visit.agree('done')
        assert after != before
        assert page.project.studio_state['series_binding']['series_id'] == scheme[1].id
        if how in ('applied', 'names', 'delivered'):
            assert names(page)[0] == '小兔'
        if how in ('applied', 'delivered'):
            assert [row[1] for row in texts(page)] == ['first WORDS', 'second words', 'third WORDS']    # one is locked
        visit.save('done')
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        pump(.2)
        assert visit.agree('undone') == before
        assert names(page)[0] == 'S00'
        visit.save('undone')
        while page.undo_stack.canRedo():
            page.undo_stack.redo()
        pump(.2)
        assert visit.agree('done again') == after
        typed(page)
        visit.save('worked on')


def texts(page):
    from twobyteasr.projects.document_read import read_cues
    return [(cue.id, cue.text) for cue in read_cues(page.project)]


def test_a_scheme_that_runs_while_a_project_opens_is_a_step(tmp_path, monkeypatch, scheme):
    needs_writer()

    def bound(project):
        project.speakers[0].name = 'S00'
        project.studio_state['series_binding'] = dict(series_id=scheme[1].id, series_name=scheme[1].name)
        project.asr_evidence['e1'] = dict(words=[])
    path = made(tmp_path, bound)
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        assert names(page)[0] == '小兔'
        visit.agree('opened')
        visit.save('opened')
    with opened(path, monkeypatch) as page:
        assert names(page)[0] == '小兔'
        assert Visit(page).agree('opened again')


def test_what_older_versions_wrote_without_a_step_opens_with_its_history(tmp_path, monkeypatch):
    """The unfolded group and the note of the scheme were written past the history: no reason to doubt it."""
    needs_writer()
    from twobyteasr.projects.unified_document import attached
    path = made(tmp_path, grouped)
    with opened(path, monkeypatch) as page:
        typed(page)
        Visit(page).save('worked on')
    from twobyteasr.projects.studio_project import load_project, save_project
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '0')           # the version before
    project = load_project(path)
    project.studio_state['speaker_roles']['expanded'] = True
    project.studio_state['series_binding'] = dict(series_id='x', series_name='X')
    save_project(project, path)
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    with opened(path, monkeypatch) as page:
        assert not attached(page.project).unmatched
        assert page.project.studio_state['series_binding']['series_id'] == 'x'
        typed(page, 'more')
        Visit(page).save('worked on')


# --- the folded group --------------------------------------------------------------------------------------------

def grouped(project):
    project.studio_state['speaker_roles'] = dict(version=1, grouped=True, expanded=False, auto={},
                                                 manual={'S00': 'secondary', 'S01': 'secondary'})


def test_unfolding_a_group_is_no_change_of_the_project(tmp_path, monkeypatch):
    needs_writer()
    with opened(made(tmp_path, grouped), monkeypatch) as page:
        visit, timeline = Visit(page), page.timeline
        for turn in range(2):
            timeline.set_group_expanded(not timeline._group_expanded)
            assert timeline._group_expanded is (turn == 0)
            pump(.2)
            assert page.undo_stack.isClean()
            visit.save('turned')
            typed(page, f'after {turn}')
            visit.save('worked on')


# --- a nest from another computer --------------------------------------------------------------------------------

def test_a_nest_from_another_computer_is_worked_on_and_saved(tmp_path, monkeypatch):
    needs_writer()
    import json
    from pathlib import Path

    from tests.studio_layers import save_page, studio
    from tests.test_nested_sequence_ui import add_matte, nest_asset
    from twobyteasr.studio.nested_sequence_ui import nest_selection
    from twobyteasr.timeline import nested_sequences as nests
    with studio(tmp_path, monkeypatch) as page:
        info = nest_selection(page, {add_matte(page, color, position_x=.4, position_y=.4, scale_x=.4, scale_y=.4)
                                     for color in ('#e03030', '#30c050')})
        here = nests.record_of(page.project, info['sequence_id'])['render']['path']
        saved = save_page(page, tmp_path/'moved.2byteproj')
    text = saved.read_text('utf-8')
    there = 'D:/another-computer/nested-renders/' + Path(here).name
    assert text.count(json.dumps(here, ensure_ascii=False)) >= 2
    saved.write_text(text.replace(json.dumps(here, ensure_ascii=False), json.dumps(there)), 'utf-8')
    with opened(saved, monkeypatch) as page:
        visit = Visit(page)
        assert pump(20, lambda: not nest_asset(page.project, info['sequence_id']).offline)
        assert nest_asset(page.project, info['sequence_id']).canonical_source == here
        assert nests.record_of(page.project, info['sequence_id'])['render']['path'] == here
        assert page.undo_stack.count() == 0
        visit.save('opened')
        typed(page)
        visit.save('worked on')


# --- when the two differ all the same -----------------------------------------------------------------------------

@pytest.mark.parametrize('borrowed', (False, True))
def test_what_the_user_made_is_in_the_recovery_point_when_a_save_is_refused(tmp_path, monkeypatch, borrowed):
    """A fault of the program may stop the project file. It does not take the user's work with it."""
    needs_writer()
    from twobyteasr.projects.studio_project import load_project, recovery_points
    path = made(tmp_path)
    before = path.read_bytes()
    with opened(path, monkeypatch) as page:
        if borrowed:
            page.project.video_tracks[0].name = 'told nobody'               # the film's rows, lent out and changed
        typed(page, 'words of the user')
        page.project.studio_state['locked_cue_ids'] = ['three']                  # a write past the writer
        done = []
        page.project_controller.save(on_finished=lambda _path, error: done.append(error))
        assert pump(40, lambda: done) and done[0] is not None
        assert path.read_bytes() == before
        page._schedule_autosave()
        page._start_autosave_worker(page._autosave_generation)
        assert pump(20, lambda: not page._persistence_queue.busy)
        found = recovery_points(page.project.project_id, page.session.project_path)
        assert any(load_project(point).cues[0].text == 'words of the user' for point in found)
        assert page.flush_autosave() is not None
        planted(page)


# --- answers that come late --------------------------------------------------------------------------------------

REQUEST = 'a'*32


def answer(page, cues=()):
    import json
    line = [dict(id=c.id, text=c.text, start_ms=c.start_ms, end_ms=c.end_ms, speaker_id=c.speaker_id) for c in cues]
    folder = page.session.project_path.parent
    (folder/f'background_lyrics.{REQUEST}.json').write_text(
        json.dumps(dict(project_id=page.project.project_id, request=REQUEST, status='completed', lines=line)), 'utf-8')


def waiting(project):
    project.generation_metadata['background_lyrics'] = dict(status='pending', request=REQUEST, lines=[])


def voices(page):
    from twobyteasr.projects.document_read import read_cues
    return [cue.speaker_id for cue in read_cues(page.project)]


def test_lyrics_found_after_the_project_was_opened_are_a_step(tmp_path, monkeypatch):
    """The classifier answers after the delivery: the ordinary way of a new Chinese project."""
    needs_writer()
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.recognition.background_lyrics import SPEAKER_ID
    path = made(tmp_path, waiting)
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        before = visit.meaning()
        answer(page, read_cues(page.project)[:1])
        assert pump(10, lambda: voices(page)[0] == SPEAKER_ID)
        assert page.undo_stack.count() == 1
        after = visit.agree('answered')
        visit.save('answered')
        page.undo_stack.undo()
        assert visit.agree('undone') == before
        typed(page)
        visit.save('worked on')
    with opened(path, monkeypatch) as page:             # what the user took back does not come again by itself
        visit = Visit(page)
        assert voices(page)[0] == 'S00'
        pump(1)
        assert voices(page)[0] == 'S00' and page.undo_stack.index() == page.undo_stack.count()
        visit.save('opened again')
    assert after != before


def test_an_answer_without_lyrics_stops_no_save(tmp_path, monkeypatch):
    needs_writer()
    path = made(tmp_path, waiting)
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        answer(page)
        pump(1.5)
        assert page.undo_stack.count() == 0
        typed(page)
        visit.save('worked on')
    with opened(path, monkeypatch) as page:
        assert page.project.generation_metadata['background_lyrics']['status'] == 'completed'
        typed(page, 'more')
        Visit(page).save('worked on again')


def test_lyrics_wait_for_the_end_of_a_drag(tmp_path, monkeypatch):
    needs_writer()
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.recognition.background_lyrics import SPEAKER_ID
    with opened(made(tmp_path, waiting), monkeypatch) as page:
        visit = Visit(page)
        page.undo_stack.beginMacro('drag')
        typed(page, 'dragged', 'two')
        answer(page, read_cues(page.project)[:1])
        pump(1)
        assert voices(page)[0] == 'S00'
        page.undo_stack.endMacro()
        assert pump(10, lambda: voices(page)[0] == SPEAKER_ID)
        assert page.undo_stack.count() == 2
        visit.save('answered')


@pytest.mark.parametrize('known', (9000, 0))
def test_a_file_that_is_as_long_as_nobody_said_stops_no_save(tmp_path, monkeypatch, known):
    """Its card reads the file. The length the project was made with stays; an unknown one is a step."""
    needs_writer()
    import copy
    import shutil

    def second(project):
        other = tmp_path/'second.mkv'
        shutil.copy2(tmp_path/'film.mkv', other)
        asset = copy.deepcopy(project.media_pool[0])
        asset.asset_id, asset.canonical_source, asset.display_name = 'second', str(other), other.name
        asset.video_metadata, asset.audio_metadata, asset.duration_ms = dict(has_video=True), {}, known
        project.media_pool.append(asset)
    with opened(made(tmp_path, second), monkeypatch) as page:
        visit, panel = Visit(page), page.media_pool_panel
        panel.show()
        find = lambda: next(asset for asset in page.project.media_pool if asset.asset_id == 'second')
        steps = page.undo_stack.count()
        panel._queue_visible([find()])
        assert pump(15, lambda: 'width' in find().video_metadata or 'codec' in find().video_metadata)
        pump(.3)
        assert find().duration_ms == 9000 if known else find().duration_ms > 9000
        assert page.undo_stack.count() == steps + (not known)
        visit.save('read')
        typed(page)
        visit.save('worked on')


# --- one step that touches a caption more than once ---------------------------------------------------------------

def test_a_style_control_that_is_dragged_through_several_values_is_one_step(tmp_path, monkeypatch):
    needs_writer()
    from twobyteasr.projects.document_read import read_cues
    with opened(made(tmp_path), monkeypatch) as page:
        visit = Visit(page)
        before = visit.meaning()
        page.select_cue('one')
        pump(.3)
        control = page.style_font_size if hasattr(page, 'style_font_size') else page.style_size
        page._begin_style_scrub()
        for _turn in range(3):
            control.setValue(control.value() + 1)
            pump(.05)
        page._finish_style_scrub()
        assert page.undo_stack.count() == 1
        after = visit.agree('dragged')
        assert after != before
        visit.save('dragged')
        page.undo_stack.undo()
        assert visit.agree('undone') == before
        page.undo_stack.redo()
        assert visit.agree('done again') == after


def test_captions_cut_and_changed_twice_in_one_step(tmp_path, monkeypatch):
    needs_writer()
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, split_cue_command
    with opened(made(tmp_path), monkeypatch) as page:
        visit, stack = Visit(page), page.undo_stack
        before = visit.meaning()
        typed(page, 'earlier', 'two')
        stack.beginMacro('several')
        stack.push(split_cue_command(page.project, 'one', 500, 'first', 'words'))
        for text in ('x', 'xy', 'xyz'):
            stack.push(SetCueFieldsCommand(page.project, 'two', {'text': text}, text))
            stack.push(SetCueFieldsCommand(page.project, 'one', {'text': text}, text))
        stack.endMacro()
        after = visit.agree('several')
        assert [cue.text for cue in read_cues(page.project)] == ['xyz', 'words', 'xyz', 'third words']
        visit.save('several')
        stack.undo()
        stack.undo()
        assert visit.agree('undone') == before
        stack.redo()
        stack.redo()
        assert visit.agree('done again') == after
