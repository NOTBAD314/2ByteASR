"""A command is tried on a copy and accepted before the project on screen changes.

For each kind: the result is what the plain program makes of it; a refusal leaves the document, the history,
the file and the player as they were; undo, redo and opening again give the same project.
"""
from copy import deepcopy

import pytest

from twobyteasr.projects.document_read import caption_list as captions
from twobyteasr.projects.save_ownership import access
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_runtime_state import state_for
from tests.test_writer_matches_editor import FILMS, film
from tests.writer_desk import Desk, alike, needs_writer, same


def first(project, number=0):
    return sorted(captions(project), key=lambda row: (row.start_ms, row.end_ms, row.id))[number]


def text(project, page):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    return SetCueFieldsCommand(project, first(project).id, {'text': '改过的字'}, '编辑字幕')


def colour(project, page):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    return SetCueFieldsCommand(project, first(project).id, {'appearance_override': {'primary_color': '#FF0000'}}, '字幕颜色')


def looks(project, page):
    from twobyteasr.timeline.studio_commands import SetCuesPresentationCommand
    ids = [cue.id for cue in captions(project)][:3]
    return SetCuesPresentationCommand(project, ids, style_id=first(project).style_id, effect_id='none',
                                      appearance_overrides={key: {'font_size': 70} for key in ids}, text='样式')


def edges(project, page):
    from twobyteasr.timeline.studio_commands import EditCueIntervalsCommand
    from twobyteasr.timeline.timeline_cue_gesture import CueInterval
    cue = first(project)
    return EditCueIntervalsCommand(project, {cue.id: CueInterval(cue.start_ms + 100, cue.end_ms - 100, cue.speaker_id)})


def bridge(project, page):
    from twobyteasr.timeline.studio_commands import BridgeShortGapsCommand
    cue = first(project)
    return BridgeShortGapsCommand(project, {cue.id: cue.end_ms + 60}, None)


def marker(project, page):
    from twobyteasr.timeline.studio_edit_commands import EditSequenceCommand
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
    after = deepcopy(sequence_of(project))
    after.markers.append(TimelineMarker('m1', 1500, '记号'))
    return EditSequenceCommand(project, after, None, '标记')


def lock_film(project, page):
    from twobyteasr.timeline.studio_edit_commands import set_video_lock_command
    return set_video_lock_command(project, True)


def rename(project, page):
    from twobyteasr.timeline.studio_commands import SetSpeakerCommand
    return SetSpeakerCommand(project, project.speakers[0].id, {'name': '小兔'})


def host(project, page):
    from twobyteasr.timeline.studio_commands import SetHostSpeakerCommand
    return SetHostSpeakerCommand(project, project.speakers[-1].id)


def merge_speakers(project, page):
    from twobyteasr.timeline.studio_commands import MergeSpeakerCommand
    return MergeSpeakerCommand(project, 'S01', 'S00')


def give_away(project, page):
    from twobyteasr.timeline.studio_commands import AssignSpeakerCommand
    return AssignSpeakerCommand(project, [first(project).id], 'S01')


def join_speakers(project, page):
    from twobyteasr.projects.speaker_organization import speaker_edit_command
    return speaker_edit_command(project, ['S01'], target='S00', label='合并说话人')


def paste(project, page):
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
    return PasteCaptionsCommand(project, capture_captions(project, [first(project).id]), 21000)


def add_track(project, page):
    from twobyteasr.timeline.studio_track_delete import AddSubtitleTrackCommand
    command = AddSubtitleTrackCommand(page)
    command.speaker.id = 'Snew'                             # each program would make up its own
    return command


def bare_lane(project, page):
    """A film lane without a sound lane of its own: reading the project makes one, so the step has to say so too."""
    from twobyteasr.projects.studio_project import VideoClip, VideoTrack
    from twobyteasr.timeline.studio_media_commands import media_graph_command

    def change(working):
        clip = VideoClip('above', working.video_tracks[0].clips[0].asset_id, 0, 900, 1000, 1900)
        clip.validate()
        working.video_tracks.append(VideoTrack('V8', 'V8', clips=[clip], z_index=1))
    return media_graph_command(project, '加一条视频轨', change)


def drop_track(project, page):
    from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand
    return DeleteSubtitleTracksCommand(project, ['S01'], page)


def rough_cut(project, page):
    from twobyteasr.studio.studio_autocut import rough_cut_apply_command
    return rough_cut_apply_command(project, [(1000, 2500), (6000, 7000)], page=page)


def follow(project, page):
    from twobyteasr.caption_style.caption_parents import CaptionParentCommand
    key = first(project).id

    def move(working):
        next(cue for cue in working.cues if cue.id == key).transform = {'position_x': 40.}
    return CaptionParentCommand(project, '绑定父级', [key], move)


def gain(project, page):
    from twobyteasr.playback.project_loudness import project_gain_command
    return project_gain_command(project, -6.)


def label(project, page):
    from twobyteasr.caption_style.speaker_labels import SetSpeakerLabelCommand
    return SetSpeakerLabelCommand(project, project.speakers[0].id, False)


def terms(project, page):
    from twobyteasr.glossary.translation_terms_ui import TerminologySettingsCommand
    return TerminologySettingsCommand(project, source_ids=['g1'], source_enabled=True)


def replace(project, page):
    from twobyteasr.timeline.studio_commands import ReplaceCuesCommand
    rows = [deepcopy(cue) for cue in captions(project)]
    rows[0].text = '整份换过'
    return ReplaceCuesCommand(project, rows[:-1] + [StudioCue('fresh', 20000, 21000, '新的一条', 'S00')], '清理')


def eye(project, page):
    from twobyteasr.studio.subtitle_visibility import VisibilityCommand
    return VisibilityCommand(page, 'S00', False)


def marks(project, page):
    from twobyteasr.studio.ai_rough_cut import ROUGH_CUT_MARKS_KEY
    from twobyteasr.studio.studio_rough_cut_marks import _MarkDecision
    key = first(project).id
    return _MarkDecision(page, {}, {ROUGH_CUT_MARKS_KEY: {key: {'reason': 'x'}}}, (key,))


def many_moves(project, page):
    from twobyteasr.caption_style.bulk_transform_preparation import BulkTransformCommand
    from twobyteasr.projects.studio_revisions import freeze_json
    entries = {cue.id: (freeze_json(dict(cue.transform)), freeze_json({'position_x': 30.})) for cue in captions(project)}
    return BulkTransformCommand(project, entries, None, page=page)


def drop_film(project, page):
    from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
    return DeleteTrackCommand(project, 'video', project.video_tracks[0].id, page)


def one_voice(project, page):
    from twobyteasr.projects.single_speaker import confirm_single_speaker_command
    return confirm_single_speaker_command(project, target_id='S00')


def export_range(project, page):
    from twobyteasr.projects import project_range
    kept = []
    project_range.set_range(project, 1000, 9000, type('Stack', (), {'push': staticmethod(kept.append)}))
    return kept[0]


def whole_film(project, page):
    from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
    return restore_full_sequence_command(project)


def lift_mask(project, page):
    from twobyteasr.timeline.object_masks import extract_command
    return extract_command(project, 'V1', 'v0', 'mask')[0]


def with_mask(data):
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import EFFECT_KEY, ObjectMask, Shape
    mask = replace(ObjectMask.new(0, Shape.box('rect', (.2, .2, .5, .5)), 4000), id='mask')
    data['video_tracks'][0]['clips'][0]['effects'] = {EFFECT_KEY: [mask.to_dict()]}


def with_range(data):
    """A project made from a part of a recording; it can go back to all of it."""
    whole = [dict(data['cues'][0], id='whole', start_ms=0, end_ms=2000, text='整段录音', evidence_refs=[])]
    data['generation_metadata']['timeline_recognition'] = dict(
        original_cues=whole, original_speakers=[dict(id='S00', name='S00')], original_asr_evidence={},
        original_caption_metadata={'translations': {}}, caption_metadata_keys=['translations'])


# --- several commands as one entry of the history

def two_layers(project, page):
    """The caption list: the words and the translation of a caption in one go."""
    from types import SimpleNamespace
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.studio.studio_bilingual import set_manual_translation
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    key = first(project).id
    controller = SimpleNamespace(session=SimpleNamespace(project=project, undo_stack=page.undo_stack))
    with one_step(page.undo_stack, project, '编辑字幕与译文') as step:
        step.push(SetCueFieldsCommand(step.project, key, {'text': '两行一起改'}, '编辑字幕'))
        set_manual_translation(controller, key, 'Both at once')


def tidy(project, page):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.timeline.caption_tidy import TidyPlan, TidySplice, apply_caption_tidy
    rows = list(captions(project))
    splices = []
    for number in (0, len(rows) - 1):
        cue = rows[number]
        middle = (cue.start_ms + cue.end_ms) // 2
        halves = [StudioCue(**dict(vars(cue), id=f'{cue.id}-half{part}', start_ms=start, end_ms=end, text=words))
                  for part, (start, end, words) in enumerate(((cue.start_ms, middle, '前半'), (middle, cue.end_ms, '后半')))]
        splices.append(TidySplice(number, [cue], halves))
    apply_caption_tidy(page.undo_stack, project, TidyPlan(splices=splices), page._changed)


def camera(project, page):
    from twobyteasr.timeline.space_commands import new_camera
    new_camera(page.undo_stack, project, 0, 4000)


def bound_control(project, page):
    """A new layer, and a caption that hangs on it."""
    from twobyteasr.caption_style import caption_parents
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.space_commands import new_camera
    with one_step(page.undo_stack, project, '新建控制层') as step:
        _track, clip = new_camera(page.undo_stack, step.project, 0, 4000)
        step.push(caption_parents.bind_command(step.project, [first(step.project).id], clip, 500))


def listed_cut(project, page):
    """A cut with its row in the list of the AI's edits."""
    from twobyteasr.timeline.cut_ripple import push_listed
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    push_listed(project, page.undo_stack, ripple_ranges_command(project, [(2000, 2600)], page=page), [(2000, 2600)], '太长')


def compact(project, page):
    from twobyteasr.studio.studio_bilingual import apply_compact_layout
    apply_compact_layout(page, order='original_first')


def candidate(project, page):
    from twobyteasr.studio.caption_editor import IssueDecisionsCommand
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
    key, key_text = first(project).id, first(project).text + '候选'
    with one_step(page.undo_stack, project, '采用完整原文候选') as step:
        step.push(AdoptReviewCandidateCommand(step.project, key, key_text, '', page._changed, resolve_review=False,
                                              text_applied=lambda text: page.said.append(text)))
        assert first(step.project).text == key_text
        step.push(IssueDecisionsCommand(step.project, {f'reviewed:{key}': dict(status='resolved')}, page._changed))


def cast(project, page):
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.studio.speaker_name_controls import SetSpeakerNamesCommand
    from twobyteasr.timeline.studio_commands import SetSpeakerCommand
    with one_step(page.undo_stack, project, '修改说话人名字样式') as step:
        step.push(SetSpeakerCommand(step.project, 'S00', {'name': '小兔'}))
        step.push(SetSpeakerNamesCommand(step.project, True))


STEPS = dict(two_layers=two_layers, tidy=tidy, camera=camera, bound_control=bound_control, listed_cut=listed_cut,
             compact=compact, candidate=candidate, cast=cast)


def act(desk, name):
    if name in STEPS:
        STEPS[name](desk.project, desk.page)
    else:
        desk.push(lambda project: COMMANDS[name](project, desk.page))


PREPARED = dict(lift_mask=with_mask, whole_film=with_range)
COMMANDS = dict(lift_mask=lift_mask, whole_film=whole_film, one_voice=one_voice, export_range=export_range, eye=eye, marks=marks, many_moves=many_moves, drop_film=drop_film, text=text, colour=colour, looks=looks, edges=edges, bridge=bridge, marker=marker, lock_film=lock_film,
                rename=rename, host=host, merge_speakers=merge_speakers, give_away=give_away, join_speakers=join_speakers,
                paste=paste, add_track=add_track, bare_lane=bare_lane, drop_track=drop_track, rough_cut=rough_cut, follow=follow, gain=gain,
                label=label, terms=terms, replace=replace)


def dress(page):
    """What the window would do; each call is noted."""
    said = page.said = []
    for name in ('_populate_speakers', 'ensure_active_subtitle_renderer', 'select_cue', '_changed',
                 '_show_subtitle_visibility', '_refresh_rough_cut_ui'):
        setattr(page, name, lambda *a, _name=name, **k: said.append(_name))
    for name in ('reindex_project', 'update', 'setFocus'):
        setattr(page.timeline, name, lambda *a, _name=name, **k: said.append(_name))
    page.timeline.hidden_speakers = set()
    page._seek = lambda at: said.append('_seek')


def managed(desk):
    """The captions as the window holds them: immutable, shared with the copy that a command runs on."""
    with access(desk.project):
        desk.project.cues                                   # lent out, and taken back at the next rest
    vars(desk.project)['_formal_owner'].retire()
    desk.rest()
    assert not vars(desk.project)['_formal_owner'].legacy and '_caption_revision' in vars(desk.project), desk.rests


def desks(tmp_path, monkeypatch, name, kind='two voices'):
    needs_writer()
    from twobyteasr.studio import rehearsal
    monkeypatch.setattr(rehearsal, 'CHECK', True)
    kind, held = kind.removesuffix(', held'), kind.endswith(', held')
    data = film(tmp_path/'film.mp4', kind)
    data.setdefault('generation_metadata', {})
    if name in PREPARED:
        PREPARED[name](data)
    for rust in (False, True):
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1' if rust else '0')
        desk = Desk(data, tmp_path/f'{rust}.2byteproj', rust=rust)
        dress(desk.page)
        if rust and held:
            managed(desk)
        yield desk


def worked_on(desks, monkeypatch):
    """Settings written since the project was opened: a step that brings an older view of them along would take them away."""
    for rust, desk in enumerate(desks):
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', str(rust))
        for name in ('terms', 'marks', 'text', 'label'):
            act(desk, name)


@pytest.mark.parametrize('kind', ['two voices', 'two voices, held', 'translated', 'translated, held', 'stored in another order',
                                  'two voices, worked on', 'translated, worked on, held'])
@pytest.mark.parametrize('name', [*COMMANDS, *STEPS])
def test_same_as_the_plain_program(tmp_path, monkeypatch, name, kind):
    kind, worked = kind.replace(', worked on', ''), ', worked on' in kind
    if worked and name in ('terms', 'marks', 'text', 'label'):
        pytest.skip('done before')
    if 'two voices' not in kind and name in ('merge_speakers', 'give_away', 'join_speakers', 'drop_track', 'one_voice'):
        pytest.skip('one voice')
    plain, desk = desks(tmp_path, monkeypatch, name, kind)
    try:
        if worked:
            worked_on((plain, desk), monkeypatch)
        steps = desk.stack.count()
        first_seen = desk.meaning()
        live, revision = [], state_for(desk.project).revision
        commit = type(desk.session).commit

        def watched(session, *args, **options):
            live.append((desk.meaning(), state_for(desk.project).revision))
            return commit(session, *args, **options)
        monkeypatch.setattr(type(desk.session), 'commit', watched)
        for rust, each in enumerate((plain, desk)):
            monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', str(rust))
            act(each, name)
        seen = desk.meaning()
        assert seen != first_seen, 'the command did nothing'
        assert len(live) == 1 and desk.stack.count() == plain.stack.count() == steps + 1
        same(first_seen, live[0][0], 'the project changed before the writer accepted')
        assert live[0][1] == revision
        same(alike(plain.meaning(), seen), seen, 'the plain program -> with the writer')
        same(desk.writer(), seen, 'the writer -> the editor')
        desk.stack.undo()
        same(first_seen, desk.meaning(), 'before -> after the undo')
        desk.stack.redo()
        same(seen, desk.meaning(), 'done -> done again')
        desk.save()
        desk.reopen()
        plain.save()
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '0')
        plain.reopen()
        same(alike(plain.meaning(), desk.meaning()), desk.meaning(), 'opened again')
    finally:
        plain.close()
        desk.close()


@pytest.mark.parametrize('name', [*COMMANDS, *STEPS])
def test_a_look_at_the_whole_project_changes_nothing(tmp_path, monkeypatch, name):
    """``to_dict`` checks the project first, and the check completed it: a name for a new speaker, past the writer.
    From then on no save went through (2026-12-25)."""
    needs_writer()
    plain, desk = desks(tmp_path, monkeypatch, name, 'two voices')
    plain.close()
    try:
        act(desk, name)
        head = desk.head
        desk.project.to_dict()
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
        desk.save()
        assert desk.head == head
    finally:
        desk.close()


@pytest.mark.parametrize('kind', ['two voices', 'two voices, held'])
@pytest.mark.parametrize('name', [*COMMANDS, *STEPS])
def test_a_refusal_changes_nothing(tmp_path, monkeypatch, name, kind):
    plain, desk = desks(tmp_path, monkeypatch, name, kind)
    plain.close()
    try:
        desk.save()
        held, file, head, count = desk.fields(), desk.path.read_bytes(), desk.head, desk.stack.count()
        runtime = state_for(desk.project)
        revision, chosen, steps = runtime.revision, runtime.selected_cue_id, []
        runtime.subscribe(steps.append)
        commit = type(desk.session).commit

        def refused(session, *args, **options):
            raise ValueError('refused')
        monkeypatch.setattr(type(desk.session), 'commit', refused)
        with pytest.raises(ValueError, match='refused'):
            act(desk, name)
        assert desk.fields() == held
        assert (desk.path.read_bytes(), desk.head, desk.stack.count()) == (file, head, count)
        assert (runtime.revision, runtime.selected_cue_id, steps, desk.page.said) == (revision, chosen, [], [])
        assert desk.page.timeline.playhead_ms == 0 and not desk.session.broken
        monkeypatch.setattr(type(desk.session), 'commit', commit)
        act(desk, name)                                     # the same edit works afterwards
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
    finally:
        desk.close()


def test_a_step_with_a_locked_caption_is_refused_whole(tmp_path, monkeypatch):
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    plain, desk = desks(tmp_path, monkeypatch, 'cast')
    plain.close()
    try:
        other = next(cue.id for cue in desk.project.cues if cue.speaker_id == 'S01')
        desk.push(lambda project: lock(project, desk.page))
        held, head, count = desk.fields(), desk.head, desk.stack.count()
        with one_step(desk.stack, desk.project, '两句') as step:
            step.push(SetCueFieldsCommand(step.project, first(step.project).id, {'text': '可以改'}, '改'))
            step.push(SetCueFieldsCommand(step.project, other, {'text': '锁住了'}, '改'))
        assert step.refused
        assert (desk.fields(), desk.head, desk.stack.count()) == (held, head, count)
        act(desk, 'cast')
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
    finally:
        desk.close()


def lock(project, page):
    from twobyteasr.studio.unified_caption_lock import _SetCaptionLocks
    return _SetCaptionLocks(project, None, ['S01'], True)


def test_an_error_in_the_middle_of_a_step_leaves_nothing(tmp_path, monkeypatch):
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    plain, desk = desks(tmp_path, monkeypatch, 'cast')
    try:
        for rust, each in enumerate((plain, desk)):
            monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', str(rust))
            held, head = each.meaning(), each.head
            with pytest.raises(KeyError, match='gone'):
                with one_step(each.stack, each.project, '两句') as step:
                    step.push(SetCueFieldsCommand(step.project, first(step.project).id, {'text': '改了'}, '改'))
                    raise KeyError('gone')
            same(held, each.meaning(), 'before -> after the error')
            assert (each.head, each.stack.count()) == (head, 0)
            act(each, 'cast')
            assert each.stack.count() == 1
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
    finally:
        plain.close()
        desk.close()


@pytest.mark.parametrize('accepted', [True, False])
def test_cutting_a_caption_at_the_cursor(tmp_path, monkeypatch, accepted):
    """The editor shows the parts before Finish. The writer sees one step; a refusal keeps what was typed."""
    from twobyteasr.studio.caption_split_editor import CaptionSplitSession, SplitStep
    from twobyteasr.timeline.caret_split import caret_split_command, plan_caret_cut
    from types import SimpleNamespace
    plain, desk = desks(tmp_path, monkeypatch, 'cast')
    try:
        for rust, each in enumerate((plain, desk)):
            monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', str(rust))
            project, before = each.project, each.meaning()
            cue = first(project)
            session = CaptionSplitSession(project, SimpleNamespace(cue_id=cue.id))
            session.stage(SplitStep(text(project, each.page), None, '', 0))
            cue = first(project)
            cut = plan_caret_cut(project, cue, cue.text, 2)
            session.stage(SplitStep(caret_split_command(project, cue, cue.text, cut), None, '', 0, True))
            shown = each.meaning()
            assert shown != before
            commit = type(desk.session).commit
            if rust and not accepted:
                def refused(session, *args, **options):
                    raise ValueError('refused')
                monkeypatch.setattr(type(desk.session), 'commit', refused)
                with pytest.raises(ValueError, match='refused'):
                    session.commit(each.stack)
                same(shown, each.meaning(), 'typed -> after the refusal')
                assert each.stack.count() == 0
                session.cancel()
                same(before, each.meaning(), 'before -> after giving up')
                monkeypatch.setattr(type(desk.session), 'commit', commit)
                continue
            session.commit(each.stack)
            assert each.stack.count() == 1
        if accepted:
            seen = desk.meaning()
            same(alike(plain.meaning(), seen), seen, 'the plain program -> with the writer')
            desk.stack.undo()
            same(before, desk.meaning(), 'before -> after the undo')
            desk.stack.redo()
            same(seen, desk.meaning(), 'done -> done again')
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
        desk.save()
    finally:
        plain.close()
        desk.close()


@pytest.mark.parametrize('kind', ['two voices', 'translated', 'translated, held'])
def test_captions_are_replaced_after_an_undo(tmp_path, monkeypatch, kind):
    """The window may count the looks of a caption on its own. That is no conflict."""
    plain, desk = desks(tmp_path, monkeypatch, 'cast', kind)
    plain.close()
    try:
        act(desk, 'colour')
        desk.stack.undo()
        desk.stack.redo()
        desk.stack.undo()
        before = desk.meaning()
        act(desk, 'tidy')
        seen = desk.meaning()
        same(desk.writer(), seen, 'the writer -> the editor')
        desk.stack.undo()
        same(before, desk.meaning(), 'before -> after the undo')
        desk.stack.redo()
        same(seen, desk.meaning(), 'done -> done again')
        desk.save()
        desk.reopen()
        same(seen, desk.meaning(), 'opened again')
        desk.stack.undo()
    finally:
        desk.close()


def test_the_copy_reads_what_the_window_noted(tmp_path, monkeypatch):
    """A note of the program about the film changes without a step. A command on the copy finds it."""
    from twobyteasr.studio.rehearsal import Draft, draft_of
    plain, desk = desks(tmp_path, monkeypatch, 'cast')
    plain.close()
    try:
        managed(desk)
        desk.project.generation_metadata['media_probe'] = {'seen': [1, 2]}
        desk.project.studio_state['panel'] = {'open': True}
        draft = draft_of(desk.project)
        assert isinstance(draft, Draft)
        assert draft.generation_metadata['media_probe'] == {'seen': [1, 2]}
        draft.studio_state['panel']['open'] = False
        assert desk.project.studio_state['panel'] == {'open': True}
    finally:
        desk.close()


@pytest.mark.parametrize('kind', ['two voices', 'two voices, held'])
def test_who_learns_from_the_words_hears_the_same(tmp_path, monkeypatch, kind):
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand
    plain, desk = desks(tmp_path, monkeypatch, 'cast', kind)
    heard = {}
    try:
        for rust, each in enumerate((plain, desk)):
            monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', str(rust))
            told = heard[rust] = []
            values = {each.project.cues[0].id: '第一句换了', each.project.cues[2].id: '第三句换了'}
            each.push(lambda project: BatchReplaceTextCommand(project, values, learning_observer=lambda command, undone:
                      told.append((undone, dict(command.before), dict(command.after)))))
            each.stack.undo()
            each.stack.redo()
        assert heard[0] == heard[1] and [row[0] for row in heard[1]] == [False, True, False]
    finally:
        plain.close()
        desk.close()


def test_a_window_that_fails_afterwards_does_not_undo_the_step(tmp_path, monkeypatch):
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    plain, desk = desks(tmp_path, monkeypatch, 'cast')
    plain.close()
    told = []

    def fails(*_args):
        raise RuntimeError('no such panel')
    desk.page.save_state.setText = told.append
    try:
        with one_step(desk.stack, desk.project, '两句') as step:
            for cue in step.project.cues[:2]:
                step.push(SetCueFieldsCommand(step.project, cue.id, {'text': '改了'}, '改', learning_observer=fails))
        assert desk.stack.count() == 1 and 'no such panel' in told
        assert [row['text'] for row in desk.meaning()['cues'][:2]] == ['改了'] * 2
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
    finally:
        desk.close()


def test_showing_a_step_writes_no_names_of_its_own():
    """A new speaker is shown as the writer accepted it: the table of given names is not filled in on the way."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, speaker_record
    from twobyteasr.studio.history_drawer_ui import _decode
    project = SubtitleProject(media=StudioMedia('', 'x', 1000), cues=[StudioCue('a', 0, 900, '一', 'S00')],
                              speakers=[StudioSpeaker('S00', '甲')])
    project.validate()
    names = deepcopy(project.generation_metadata['speaker_names'])
    new = dict(speaker_record(project.speakers[0]), id='S09', name='新来的')
    data = _decode(project, {'speakers': [speaker_record(project.speakers[0]), new],
                             'generation_metadata': deepcopy(project.generation_metadata)})
    assert [speaker.id for speaker in data['speakers']] == ['S00', 'S09']
    assert data['generation_metadata']['speaker_names'] == names


def test_a_setting_of_one_word_is_kept_by_a_step_that_copies_all_settings(tmp_path, monkeypatch):
    """The number of the chosen track was lost on the copy as soon as a command asked for all the settings."""
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    plain, desk = desks(tmp_path, monkeypatch, 'cast', 'two voices, held')
    plain.close()
    try:
        assert '_formal_owner' in vars(desk.project) and not vars(desk.project)['_formal_owner'].legacy
        chosen = desk.project.video_tracks[0].id
        desk.project.studio_state['selected_video_track_id'] = chosen
        seen = []
        with one_step(desk.stack, desk.project, '改名') as step:
            def rename(working):
                seen.append(working.studio_state.get('selected_video_track_id'))
                working.video_tracks[0].name = '改了名'
            step.push(media_graph_command(step.project, '改名', rename))
        assert seen == [chosen] and desk.stack.count() == 1
        assert desk.project.studio_state['selected_video_track_id'] == chosen
        assert desk.project.video_tracks[0].name == '改了名'
    finally:
        desk.close()


def test_a_step_shown_by_running_it_again_leaves_nothing_when_that_fails(tmp_path, monkeypatch):
    """The caret cut in the caption editor shows its accepted step this way."""
    from twobyteasr.studio.rehearsal import one_step
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    plain, desk = desks(tmp_path, monkeypatch, 'cast')
    plain.close()
    try:
        desk.project.cues                                       # the captions are lent out, as while the editor is open
        before, runs = desk.meaning(), []
        first = desk.project.cues[0].text

        class Second(SetCueFieldsCommand):
            def redo(self):
                runs.append(1)
                if len(runs) == 2:
                    raise RuntimeError('no such panel')
                super().redo()
        with pytest.raises(RuntimeError, match='no such panel'):
            with one_step(desk.stack, desk.project, '两句') as step:
                step.run_again = True
                step.push(SetCueFieldsCommand(step.project, step.project.cues[0].id, {'text': '一'}, '改'))
                step.push(Second(step.project, step.project.cues[1].id, {'text': '二'}, '改'))
        assert runs == [1, 1] and desk.stack.count() == 0
        same(before, desk.meaning(), 'before -> after the failure')
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
        with one_step(desk.stack, desk.project, '两句') as step:
            step.run_again = True
            step.push(SetCueFieldsCommand(step.project, step.project.cues[0].id, {'text': '一'}, '改'))
        assert desk.stack.count() == 1 and desk.project.cues[0].text == '一'
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
        desk.stack.undo()
        assert desk.project.cues[0].text == first
    finally:
        desk.close()


@pytest.mark.parametrize('kind', ['two voices', 'two voices, held'])
@pytest.mark.parametrize('name', ['give_away', 'merge_speakers', 'one_voice', 'rename', 'host', 'join_speakers', 'cast', 'add_track'])
def test_a_deleted_film_does_not_come_back(tmp_path, monkeypatch, name, kind):
    """Checking the whole project made a film track up again, and the undo of that step left it in the window only."""
    plain, desk = desks(tmp_path, monkeypatch, name, kind)
    plain.close()
    try:
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
        act(desk, 'drop_film')
        act(desk, name)
        kept = [track.id for track in desk.project.video_tracks if track.clips]
        assert not kept
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
        desk.stack.undo()
        assert not desk.project.video_tracks
        same(desk.writer(), desk.meaning(), 'after the undo')
        desk.save()
    finally:
        desk.close()


@pytest.mark.parametrize('rust', [False, True])
def test_the_glossary_learns_from_the_picture_once_the_words_are_there(tmp_path, monkeypatch, rust):
    from functools import partial

    from twobyteasr.studio import studio_glossary_autosave as autosave
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', str(int(rust)))
    data = film(tmp_path/'film.mp4', 'two voices')
    data.setdefault('generation_metadata', {})
    desk = Desk(data, tmp_path/'p.2byteproj', rust=rust)
    dress(desk.page)
    try:
        key, seen = first(desk.project).id, []
        look = lambda undone: seen.append((undone, next(cue.text for cue in captions(desk.project) if cue.id == key)))
        old = first(desk.project).text
        make = partial(autosave._VisualTermEdit, observe_visual=look)
        desk.push(lambda project: make(project, key, {'text': '画面上的字'}, '采用画面证据修正字幕'))
        desk.stack.undo()
        desk.stack.redo()
        assert seen == [(False, '画面上的字'), (True, old), (False, '画面上的字')]
    finally:
        desk.close()


@pytest.mark.parametrize('name', ['add_track', 'marker', 'terms', 'label', 'eye', 'candidate', 'gain', 'tidy'])
def test_a_step_after_a_changed_setting_of_the_film(tmp_path, monkeypatch, name):
    """The writer's answer was shown without a word to the page's owner, and the next comparison saw a change nobody made."""
    from types import SimpleNamespace

    from twobyteasr.studio.danmaku_transaction import BindDanmaku
    plain, desk = desks(tmp_path, monkeypatch, name)
    plain.close()
    try:
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
        chat = tmp_path/'chat.xml'
        chat.write_text('<i></i>', encoding='utf8')
        found = SimpleNamespace(status='manual', path=str(chat), count=3, duration_ms=1000, error='')
        with access(desk.project):
            command = BindDanmaku(desk.project, found)
        desk.stack.push(command)
        act(desk, name)
        same(desk.writer(), desk.meaning(), 'the writer -> the editor')
    finally:
        desk.close()


def test_whom_a_command_tells_is_known_to_the_trial():
    """An attribute that a command calls and that is no method of it tells somebody. During the trial nobody may hear."""
    import ast
    from pathlib import Path

    from twobyteasr.studio.rehearsal import _CALLBACKS
    kinds = {}
    for path in (Path(__file__).resolve().parents[1]/'twobyteasr').rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text('utf-8-sig'))):
            if isinstance(node, ast.ClassDef):
                kinds.setdefault(node.name, []).append((node, [getattr(base, 'id', getattr(base, 'attr', '')) for base in node.bases]))

    def above(node, bases, seen=()):
        """The class itself and what it is made from. Two classes of one name are told apart at the first step."""
        yield node
        for base in bases:
            for other, more in kinds.get(base, ()):
                if other is not node and base not in seen:
                    yield from above(other, more, (*seen, base))

    def is_command(bases, seen=()):
        return any(base == 'QUndoCommand' or base not in seen and any(
            is_command(more, (*seen, base)) for _node, more in kinds.get(base, ())) for base in bases)
    of_qt = {'setText', 'text', 'setObsolete', 'isObsolete', 'childCount', 'child', 'id'}
    after = {'learning', 'owner', 'refused'}                # the cursors, which are never tried
    helper = {'also'}                                       # writes a part of the same step
    unknown = set()
    for name, found in kinds.items():
        for node, bases in found:
            if not is_command(bases):
                continue
            line = list(above(node, bases))
            own = {part.name for kind in line for part in ast.walk(kind) if isinstance(part, ast.FunctionDef)}
            own |= {target.id for kind in line for part in kind.body if isinstance(part, ast.Assign)
                    for target in part.targets if isinstance(target, ast.Name)}
            unknown |= {(name, call.func.attr) for call in ast.walk(node) if isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
                        and call.func.value.id == 'self'
                        and call.func.attr not in own | of_qt | after | helper | set(_CALLBACKS)}
    assert unknown <= {('_MergeCaptions', 'refresh_list')}, unknown    # told by its ``on_screen``
