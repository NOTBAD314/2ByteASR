"""A user does one everyday thing on the real workbench page, saves, comes back, undoes and redoes it.

The window, the writer and the file must say the same after every step, and nothing may close the way to saving.
The film is on disk; the AI service is a fake one. A new everyday action belongs in ``ACTIONS``.
"""
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from tests.layer_parity import FPS, SIZE, write_movie
from tests.studio_layers import opened
from tests.test_translation_failure_window import _run, _window, service        # noqa: F401 (fixture)
from tests.writer_desk import Desk, needs_writer, same


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QApplication.processEvents()
        time.sleep(.005)
    return bool(until())


def film(folder, *, probed=True):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    QApplication.instance() or QApplication([])
    movie = write_movie(folder/'film.mkv', frames=250)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 10_000, '', width=SIZE[0], height=SIZE[1]),
                              speakers=[StudioSpeaker('S00', 'A'), StudioSpeaker('S01', 'B')],
                              cues=[StudioCue('one', 0, 900, 'first words'), StudioCue('two', 3000, 4900, 'second words', speaker_id='S01'),
                                    StudioCue('three', 7000, 7900, 'third words')])
    project.validate()
    if probed:
        project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
        project.media_pool[0].audio_metadata.update(has_audio=False)
    return save_project(project, folder/'p.2byteproj')


class Visit(Desk):
    """The page of ``studio_layers.opened``, read with the words of ``writer_desk``."""
    def __init__(self, page):
        from twobyteasr.projects.unified_document import attached
        self.page, self.rust, self.session = page, True, attached(page.project)
        assert self.session is not None

    def agree(self, note):
        seen = self.meaning()
        same(self.writer(), seen, f'{note}: the writer -> the window')
        self.drawn(note)
        return seen

    def drawn(self, note):
        """The timeline draws the captions where the project has them, and is as long as the project."""
        from twobyteasr.timeline.studio_edit_sequence import projected_cues, timeline_duration_ms
        project, timeline = self.page.project, self.page.timeline
        want = {cue.id: (cue.start_ms, cue.end_ms) for cue in projected_cues(project, domain='timeline')}
        shown = lambda: {key: (cue.start_ms, cue.end_ms) for key, cue in timeline._timeline_cue_by_id.items()}
        pump(1, lambda: shown() == want)
        assert shown() == want, note
        assert timeline._project_duration_ms == timeline_duration_ms(project), note

    def save(self, note):
        done = []
        self.page.project_controller.save(on_finished=lambda path, error: done.append(error))
        assert pump(40, lambda: done), f'{note}: saving never ended'
        if done[0] is not None:
            raise done[0]
        assert self.page.undo_stack.isClean(), f'{note}: saved, and still shown as unsaved'
        return self.agree(note)


def on_disk(path):
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.save_ownership import own_loaded_project
    from types import SimpleNamespace
    project = load_project(path)
    own_loaded_project(project)
    return Desk.meaning(SimpleNamespace(project=project, fields=lambda: Desk.fields(SimpleNamespace(project=project))))


def typed(page, text='typed', cue=None):
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    cue = cue or read_cues(page.project)[0].id
    page.undo_stack.push(SetCueFieldsCommand(page.project, cue, {'text': text}, 'typed'))


# --- the actions -------------------------------------------------------------------------------------------------

def translated(page, folder):
    dialog = _window(page, 'all')
    _run(dialog)
    dialog.close()


def second_film(page, folder, how):
    other = folder/'second.mkv'
    shutil.copy2(folder/'film.mkv', other)
    before = len(page.project.media_pool)
    how(str(other))
    assert pump(20, lambda: len(page.project.media_pool) > before)
    pump(.5)


def dropped(page, folder, name='second.mkv'):
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(folder/name))])
    page.dropEvent(QDropEvent(QPointF(700, 300), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                              Qt.KeyboardModifier.NoModifier))


def dropped_after_click(page, folder):
    track = page.project.video_tracks[0]
    page._video_clip_selected(track.id, track.clips[0].id)
    second_film(page, folder, lambda path: dropped(page, folder))


def marks(page, folder):
    from twobyteasr.studio.studio_source_monitor import open_source_monitor
    open_source_monitor(page, page.project.media_pool[0].asset_id)
    monitor = page.source_monitor
    pump(.5)
    monitor.set_boundary('in_ms', 1000)
    monitor.set_boundary('out_ms', 3000)
    pump(.3)


def highlights(page, folder):
    from twobyteasr.studio import studio_edit_assembly as module
    old, module.current_request = module.current_request, lambda *a: True
    try:
        page._highlights_ready({'candidates': [], 'llm_status': 'ok'}, None)
    finally:
        module.current_request = old


def pool_panel(page):
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    return next(value for value in vars(page).values() if isinstance(value, StudioMediaPoolPanel))


def unplugged(page, folder, back=False):
    """The drive of the film goes away: Windows tells the page, the page asks for the file."""
    from twobyteasr.media import media_availability as health
    from twobyteasr.studio import studio_media_availability as panel
    real = health.probe_sources
    gone = [True]

    def probe(sources, **options):
        lost = [str(path) for path in sources if path and gone[0]]
        results = {} if lost else real(sources, **options)
        for path in lost:
            results[path] = health.record_probe(dict(path=path, status='offline', reason='offline'),
                                                (options.get('previous') or {}).get(path, {}), started=time.monotonic())
        return results
    health.probe_sources = panel.probe_sources = probe
    try:
        for state in (True, False) if back else (True,):
            gone[0] = state
            page.media_availability.device_changed()
            assert pump(25, lambda: page.project.media_pool[0].offline is state)
    finally:
        health.probe_sources = panel.probe_sources = real


def audio_from(page, folder):
    box = page.video_audio_mode
    now = page.project.studio_state.get('audio_master_mode')
    box.setCurrentIndex(next(i for i in range(box.count()) if box.itemData(i) not in (now, box.currentData())))
    box.activated.emit(box.currentIndex())              # as a click on the row does
    assert page.project.studio_state.get('audio_master_mode') == box.currentData()


def translated_then(what):
    def act(page, folder):
        page.cue_controller.set_translation('two', '第二句话在这里')
        what(page)
    return act


def past_the_next_clip(page, folder):
    """A clip and its captions are dragged behind the clip that follows."""
    key('split', 5000)(page)
    first = page.project.video_tracks[0].clips[0].id
    from twobyteasr.timeline.studio_selection import ClipSelection
    page.timeline.group_move_committed.emit(ClipSelection(video_ids={first}, cue_ids={'one', 'two'}), 60_000)
    assert [clip.id for clip in page.project.video_tracks[0].clips][-1] == first


def translated_in_two_languages(page, folder):
    """The view changes to two languages together with the first translations: the texts stay."""
    page.project.studio_state.pop('bilingual_mode', None)
    translated(page, folder)
    assert page.project.studio_state['bilingual_mode'] is True
    page._set_bilingual_mode(False)
    assert set(page.project.generation_metadata['translations']) == {'one', 'two', 'three'}


def shorter_without_a_picture(page, folder):
    track = page.project.video_tracks[0]
    page.timeline.selected_segment_ids = {track.clips[0].id}
    page._delete_selected_timeline_segments()
    assert not page.project.video_tracks[0].clips
    assert page.cue_controller.set_timing('three', 7000, 7500)


def key(action, at):
    def act(page, folder=None):
        from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
        push_playhead_edit(page.undo_stack, page.project, action, at, page=page)
    return act


def deleted_track(page, folder):
    from twobyteasr.timeline.studio_track_delete import delete_track
    delete_track(page, 'subtitle', 'S01')
    from twobyteasr.projects.document_read import read_cues
    assert [cue.id for cue in read_cues(page.project)] == ['one', 'three']


def locked_track(page, folder):
    from twobyteasr.studio.unified_caption_lock import toggle
    toggle(page.timeline, {'S01'}, locked=False)
    assert page.timeline.locked_speakers == {'S01'}


def renamed_speaker(page, folder):
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_commands import SpeakerStateCommand
    from copy import deepcopy
    rows = deepcopy(page.project.speakers)
    rows[0].name = 'Someone'
    page.undo_stack.push(SpeakerStateCommand(page.project, rows, deepcopy(list(read_cues(page.project))), 'rename'))


def split_in_the_editor(page, folder):
    """Cut at the text cursor of the caption editor, then Finish."""
    from types import SimpleNamespace
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.studio.caption_split_editor import CaptionSplitSession, SplitStep
    from twobyteasr.timeline.caret_split import caret_split_command, plan_caret_cut
    project, target = page.project, SimpleNamespace(cue_id='two', layer='original')
    cue = next(cue for cue in read_cues(project) if cue.id == 'two')
    session = CaptionSplitSession(project, target)
    plan = plan_caret_cut(project, cue, cue.text, 7, playhead_ms=None)
    session.stage(SplitStep(caret_split_command(project, cue, cue.text, plan), target, cue.text, 7, True))
    session.commit(page.undo_stack)
    assert len(read_cues(project)) == 4


def adopted_wording(page, folder):
    """「采用这个译文」 and 「采用 AI 译文」 of the translation window."""
    from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.subtitle_rules.translation_failures import adopt
    project = page.project
    before, after = adopt(project, 'one', 'taken by hand', commit=False)
    assert 'one' not in (project.generation_metadata.get('translations') or {})
    page.undo_stack.push(ApplyTranslationSnapshotCommand(project, before, after, ('one',), label='one', refresh_text_ids=('one',)))
    result = st.TranslationResult(st.container_target(project), 'model', 'provider')
    result.suggestions['two'] = st.TranslatedItem(cue_id='two', text='suggested', source_text='second words',
                                                  source_sha=st.source_sha('second words'), context_sha='')
    before, after = st.accept_suggestions(project, result, locked=(), commit=False)
    assert 'two' not in project.generation_metadata['translations']
    page.undo_stack.push(ApplyTranslationSnapshotCommand(project, before, after, ['two'], label='two'))
    said = project.generation_metadata['translations']
    assert (said['one'], said['two']) == ('taken by hand', 'suggested')


def at_double_speed(page, folder):
    from twobyteasr.timeline.clip_speed import clip_speed_command
    track = page.project.video_tracks[0]
    page.undo_stack.push(clip_speed_command(page.project, track.id, track.clips[0].id, 2.0))
    key('ripple_start', 3500)(page)


def styled(page, folder):
    from twobyteasr.timeline.studio_commands import SetCuesAppearanceCommand
    page.undo_stack.push(SetCuesAppearanceCommand(page.project, {'two': {'font_size': 70}}))
    key('ripple_start', 3500)(page)


def look(*names):
    """Controls of the style page, moved one after the other on one caption."""
    def act(page, folder):
        page.cue_controller.select_cue('two') if hasattr(page.cue_controller, 'select_cue') else page._select_cue('two')
        pump(3, lambda: page.style_glow_strength.isEnabled())
        for name in names:
            control, steps = getattr(page, name), page.undo_stack.count()
            shown = control.value if hasattr(control, 'value') else control.isChecked
            before = shown()
            if hasattr(control, 'setValue'):
                control.setValue(control.value() + (7 if control.value() + 7 <= control.maximum() else -7))
                control.editingFinished.emit()
            else:
                control.click()
            pump(1, lambda: page.undo_stack.count() > steps)
            assert page.undo_stack.count() > steps, f'{name}: {page.save_state.text()}'
            changed = shown()
            page.undo_stack.undo()
            assert page.undo_stack.index() == steps, f'{name}, taken back: {page.save_state.text()}'
            pump(2, lambda: shown() == before)
            assert shown() == before, f'{name}: the page goes on showing what was taken back'
            page.undo_stack.redo()
            assert page.undo_stack.index() == steps + 1, f'{name}, done again: {page.save_state.text()}'
            pump(2, lambda: shown() == changed)
            assert shown() == changed, f'{name}: the page does not show what was done again'
    return act


def pasted_with_a_short_recipe(page, folder):
    """A caption copied elsewhere, whose glow says only what the style page of that time wrote."""
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
    copied = capture_captions(page.project, ['two'])
    style = next(row for row in copied['styles'] if row['id'] == copied['rows'][0]['cue']['style_id'])
    style['font_size'] = 61
    copied.setdefault('recipes', {})[style['id']] = dict(name='short', engine='native', effects=dict(glow=dict(strength=9.)))
    steps = page.undo_stack.count()
    page.undo_stack.push(PasteCaptionsCommand(page.project, copied, 14_000))
    assert page.undo_stack.count() == steps + 1
    page.undo_stack.undo()
    assert page.undo_stack.index() == steps, page.save_state.text()
    page.undo_stack.redo()
    assert any((recipe.get('effects') or {}).get('glow', {}).get('strength') == 9. for recipe in page.project.style_recipes.values())


def with_the_translation_locked(what):
    def act(page, folder):
        from twobyteasr.studio.unified_caption_lock import toggle
        page.cue_controller.set_translation('two', 'New words')
        toggle(page.timeline, {'translation'}, locked=False)
        assert 'translation' in page.timeline.locked_speakers
        what(page)
        assert page.project.generation_metadata['translations'].get('two', 'New words') == 'New words'
    return act


def heard(page, state, *rows):
    page.apply_recognition_cue_delta(dict(source_path=page.project.media.path, state=state, cues=[
        dict(id=key, start_ms=start, end_ms=start + 800, text=text) for key, start, text in rows]))


def heard_so_far(page, folder):
    """A recognition sends its captions while the project is open: they are shown, as one step."""
    steps = page.undo_stack.count()
    heard(page, 'provisional', ('live-1', 1000, 'heard'))
    heard(page, 'provisional', ('live-1', 1000, 'heard better'), ('live-2', 5000, 'more'))
    assert [cue.id for cue in page.project.cues] == ['one', 'live-1', 'two', 'live-2', 'three']
    assert page.undo_stack.count() == steps + 1


def recognised_again(page, folder):
    """The finished recognition takes the place of what was there, a translated caption included."""
    page.cue_controller.set_translation('two', 'New words')
    page._recognition_replace_baseline_ids = {'one', 'two', 'three'}
    heard_so_far(page, folder)
    heard(page, 'final', ('new-1', 1000, 'heard at last'), ('new-2', 5000, 'more of it'))
    assert [cue.id for cue in page.project.cues] == ['new-1', 'new-2']


def recognition_failed(page, folder):
    heard_so_far(page, folder)
    typed(page, 'my own words', 'live-2')
    page.fail_recognition_runtime('stopped')
    assert [cue.id for cue in page.project.cues] == ['one', 'two', 'live-2', 'three']


ACTIONS = {
    'nothing': lambda page, folder: None,
    'typing': lambda page, folder: typed(page, 'other words', 'two'),
    'the translation window is opened': lambda page, folder: _window(page, 'all').close(),
    'AI translation': translated,
    'a translation is typed': lambda page, folder: page.cue_controller.set_translation('two', 'New words'),
    'a second film into the pool': lambda page, folder: second_film(
        page, folder, lambda path: page._begin_media_ingest(path, add_to_pool=True)),
    'a second film onto the timeline': lambda page, folder: second_film(
        page, folder, lambda path: page._begin_media_drop([path], 12_000)),
    'a film dropped while a clip is selected': dropped_after_click,
    'in and out marks in the source monitor': marks,
    'highlights found': highlights,
    'a caption reviewed': lambda page, folder: page._mark_review_resolved('two'),
    'pool as pictures': lambda page, folder: pool_panel(page).thumbnail_button.click(),
    'pool as a list': lambda page, folder: pool_panel(page).list_button.click(),
    'captions make room for each other': lambda page, folder: page.auto_stacking_toggle.click(),
    'continuous review': lambda page, folder: page.continuous_review_toggle.click(),
    'the drive goes away': unplugged,
    'the drive goes away and comes back': lambda page, folder: unplugged(page, folder, back=True),
    'where the sound comes from': audio_from,
    'a translated caption is split': translated_then(lambda page: page.cue_controller.split_at('two', 4000)),
    'a translated caption is cut': translated_then(key('ripple_start', 3500)),
    'a caption track is locked': locked_track,
    'captions joined': lambda page, folder: page.cue_controller.merge_pair('one', 'two'),
    'a caption track is deleted': deleted_track,
    'the last caption is trimmed without a picture': shorter_without_a_picture,
    'a clip with its captions is dragged past the next one': past_the_next_clip,
    'the first translations and the view of two languages': translated_in_two_languages,
    'Q': key('ripple_start', 3500),
    'W': key('ripple_end', 3500),
    'a cut': key('split', 3500),
    'a speaker is renamed': renamed_speaker,
    'a caption is split in the editor': split_in_the_editor,
    'wording is adopted': adopted_wording,
    'a film at double speed is cut': at_double_speed,
    'a styled caption is cut': styled,
    'a cut while the translation is locked': with_the_translation_locked(key('ripple_start', 2500)),
    'typing while the translation is locked': with_the_translation_locked(lambda page: typed(page, 'other words', 'two')),
    'the first captions of a new recognition arrive': heard_so_far,
    'a new recognition is finished': recognised_again,
    'a new recognition fails': recognition_failed,
    'the picture track is locked': lambda page, folder: page._toggle_video_lock(),
    'a glow': look('style_glow_strength'),
    'a caption with a recipe of its own is pasted': pasted_with_a_short_recipe,
    'a glow and a shadow': look('style_glow', 'style_shadow_switch', 'style_shadow_opacity'),
    'an outline, slanted and wider letters': look('style_outline_width', 'style_italic', 'style_spacing', 'style_font_size'),
    'a box and no fill': look('style_background', 'style_fill_switch', 'style_outline_switch'),
}


@pytest.mark.parametrize('name', ACTIONS)
def test_everyday_action(tmp_path, monkeypatch, service, name):
    needs_writer()
    path = film(tmp_path)
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        typed(page)
        before, start = visit.save('before'), visit.head
        ACTIONS[name](page, tmp_path)
        QApplication.processEvents()
        after = visit.agree('the action')
        same(visit.save('after the action'), after, 'saving changed something')
        same(on_disk(path), after, 'the file -> the window')
        head = visit.head
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        same(visit.agree('opened again'), after, 'opened again')
        if head != start:
            from twobyteasr.studio.history_drawer_ui import journal
            while visit.head != start:
                page.undo_stack.checkout(journal(page.project)['nodes'][visit.head]['parent'])
                undone = visit.agree('undone')
            same(undone, before, 'undone -> before')
            visit.save('undone')
            page.undo_stack.checkout(head)
            same(visit.agree('done again'), after, 'done again -> after')
        typed(page, 'and on')
        visit.save('the next edit')


def test_undo_moves_the_caption_back_on_the_timeline(tmp_path, monkeypatch):
    needs_writer()
    with opened(film(tmp_path), monkeypatch) as page:
        visit = Visit(page)
        page.project.cues                                   # a tool that wants the captions as one list
        shorter_without_a_picture(page, tmp_path)
        visit.agree('trimmed')
        page.undo_stack.undo()
        visit.agree('undone')
        assert page.timeline._project_duration_ms == 7900


@pytest.mark.parametrize('how', ['begin', 'drop', 'pool'])
def test_first_film_of_a_blank_project(tmp_path, monkeypatch, how):
    needs_writer()
    from twobyteasr.projects.studio_project_controller import new_blank_project
    write_movie(tmp_path/'film.mkv', frames=250)
    path = new_blank_project()
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        before, start = visit.agree('blank'), visit.head
        if how == 'begin':
            page._begin_media_ingest(str(tmp_path/'film.mkv'))
        elif how == 'pool':
            page._begin_media_ingest(str(tmp_path/'film.mkv'), add_to_pool=True)
        else:
            dropped(page, tmp_path, 'film.mkv')
        assert pump(20, lambda: page.project.media_pool)
        pump(.5)
        after = visit.agree('first film')
        assert how == 'pool' or after['sequence']['segments'] and any(track.get('clips') for track in page.project.to_dict()['video_tracks'])
        same(visit.save('first film'), after, 'saving changed something')
        if how == 'pool':               # opening gives a project without lanes its first one, with the film on it
            after = on_disk(path)
        else:
            same(on_disk(path), after, 'the file -> the window')
        head = visit.head
        assert head != start
        page.undo_stack.checkout(start)
        same(visit.agree('undone'), before, 'undone -> before')
        page.undo_stack.checkout(head)
        done = visit.agree('done again')
        assert how == 'pool' or not same(done, after, 'done again -> after')
        visit.save('done again')
    with opened(path, monkeypatch) as page:
        visit = Visit(page)
        same(visit.agree('opened again'), after, 'opened again')
        visit.save('opened again')


def test_older_project_learns_what_its_film_is(tmp_path, monkeypatch):
    """The look at the film ends after the project is on screen."""
    needs_writer()
    from twobyteasr.projects import project_open_preparation
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    path = film(tmp_path, probed=False)
    real, tries = GLOBAL_MEDIA_SERVICE.metadata, []

    def busy(*args, **options):
        tries.append(args)
        if len(tries) == 1:
            raise OSError('busy')
        return real(*args, **options)
    monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, 'metadata', busy)
    with opened(path, monkeypatch) as page:
        assert pump(20, lambda: 'has_audio' in page.project.media_pool[0].audio_metadata), len(tries)
        visit = Visit(page)
        after = visit.agree('looked at')
        typed(page)
        visit.save('typed')
        page.undo_stack.undo()
        same(visit.agree('typing undone'), after)
        visit.save('undone')


def test_the_first_save_finds_its_process_running(tmp_path, monkeypatch):
    needs_writer()
    from twobyteasr.system import resident_worker
    resident_worker.close_shared_worker()
    with opened(film(tmp_path), monkeypatch) as page:
        assert pump(20, lambda: resident_worker._writer is not None and resident_worker._writer.running)
        warmed = resident_worker._writer
        process = warmed._process.pid
        typed(page)
        Visit(page).save('first')
        assert resident_worker._writer is warmed and warmed._process.pid == process
