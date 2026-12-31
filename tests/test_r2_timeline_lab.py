"""Windows port of claude/rust-property-testing 0609ee05f, using the current translation revision contract."""
import os
from pathlib import Path
from types import SimpleNamespace                                                   # noqa: E402

import pytest                                                                        # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget                                  # noqa: E402

APP = QApplication.instance() or QApplication([])

from twobyteasr.projects import studio_project as sp                                 # noqa: E402
from twobyteasr.projects.save_ownership import bind_studio_reader                    # noqa: E402
from twobyteasr.projects.studio_save import capture_manual_save                      # noqa: E402
from twobyteasr.recognition.cue_word_alignment import cue_words                      # noqa: E402
from twobyteasr.studio import history_drawer_ui as history                           # noqa: E402
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand, set_manual_translation  # noqa: E402
from twobyteasr.studio.studio_reasr import protected_reasr_ids                       # noqa: E402
from twobyteasr.studio.subtitle_text_targets import entry_lookup                     # noqa: E402
from twobyteasr.studio.text_edit_submission import submit_text_changes               # noqa: E402
from twobyteasr.subtitle_rules import subtitle_translation as st                     # noqa: E402
from twobyteasr.timeline import media_clipboard, studio_clip_edit as edit            # noqa: E402
from twobyteasr.timeline import studio_commands as commands                          # noqa: E402
from twobyteasr.timeline import studio_media_pool as pool                            # noqa: E402
from twobyteasr.timeline.audio_keyframes import KEY as GAIN_KEY, Keyframe, edit_keyframe_command  # noqa: E402
from twobyteasr.timeline.studio_caption_timeline import SetCaptionRippleCommand     # noqa: E402
from twobyteasr.timeline.studio_media_commands import TrackStateCommand, media_graph_command         # noqa: E402
from twobyteasr.timeline.studio_selection import (ClipSelection, copy_selection_command,            # noqa: E402
                                                  delete_selection_command, move_selection_command)  # noqa: E402

LONG = 3_600_000


@pytest.fixture(autouse=True)
def close_writers():
    try:
        yield
    finally:
        from twobyteasr.projects.unified_document import release
        for page in Page.active:
            release(page.project)
            page.close()
        Page.active.clear()


class Page(QWidget):
    active = []

    def __init__(self, project):
        super().__init__()
        self.project = project
        self.active.append(self)
        self.rust = os.getenv("TWOBYTE_UNIFIED_STUDIO") == "1"
        if self.rust:
            from twobyteasr.projects.unified_document import bind
            from twobyteasr.projects.studio_revisions import StudioRevisionStore
            from twobyteasr.projects.studio_runtime_state import state_for
            self.authority = bind(project)
            self._revision_store = StudioRevisionStore(project)
            state_for(project).subscribe(self._revision_store.consume)
            self.save_state = SimpleNamespace(setText=lambda text: None, setToolTip=lambda text: None)

        self.undo_stack = history.HistoryStack(self)
        self.session = SimpleNamespace(project=project, undo_stack=self.undo_stack)

    def _changed(self, *_a, **_k):
        pass

    @property
    def head(self):
        return history.journal(self.project)['head']

    def text(self, cue):
        return next(c for c in self.saved()['cues'] if c['id'] == cue)['text']

    def saved(self):
        """What a save would write now."""
        return capture_manual_save(self, self.project, 0).to_payload()

    def adopt(self, cue, text):
        """What the proofreading window does with a confirmed correction."""
        seen = entry_lookup(self.project, cue_ids={cue}, mode='original')
        key, = seen
        result = submit_text_changes(self, {key: text}, seen, label='听校', review_receipt={'source': 'user_confirmed'})
        assert result.changed and not result.error

    def type_text(self, cue, text):
        self.undo_stack.push(commands.SetCueFieldsCommand(self.project, cue, {'text': text}, '编辑字幕'))


def project(cues=(), clips=((0, 4000),), length=LONG, sounds=True):
    media = sp.MediaAsset('m', '/lab/a.mp4', duration_ms=length, video_metadata={'width': 100, 'height': 100},
                          audio_metadata={'has_audio': True, 'streams': [{'index': 0, 'codec_type': 'audio'}]})
    p = sp.SubtitleProject(media=sp.StudioMedia('/lab/a.mp4', duration_ms=length), media_pool=[media],
                           render_settings={'_cue_domain': 'timeline'})
    p.video_tracks = [sp.VideoTrack('V1', 'V1', [
        sp.VideoClip(f'v{k}', 'm', 0, end - start, start, end, audio_enabled=sounds) for k, (start, end) in enumerate(clips)])]
    p.cues = [sp.StudioCue(f'c{k}', k * 2000, k * 2000 + 1500, text, speaker_id='s') for k, text in enumerate(cues)]
    p.speakers = [sp.StudioSpeaker('s', '甲')]
    p.validate()
    return p


def timed(p):
    """Every character of every caption was measured: 100 ms each."""
    rows = {}
    for c in p.cues:
        words = [dict(text=t, char_start=i, char_end=i + 1, start_ms=c.start_ms + 100 * i, end_ms=c.start_ms + 100 * i + 100, evidence_ref='')
                 for i, t in enumerate(c.text)]
        rows[c.id] = dict(source_cue_id=c.id, source_start_ms=c.start_ms, source_end_ms=c.end_ms, source_path='/lab/a.mp4', evidence_refs=[],
                          text=c.text, words=words, word_alignment='exact_token_text', word_base_words=words,
                          word_base_alignment='exact_token_text', word_base_interval=[c.start_ms, c.end_ms])
    p.studio_state['caption_timeline'] = {'version': 1, 'source_archive': [], 'instances': rows}
    return p


def opened(p, folder):
    path = Path(folder) / 'lab.2byteproj'
    sp.save_project(p, path)
    return reopened(path)


def reopened(path, page=None):
    if page is not None:
        if page.rust:
            from tests.writer_desk import Desk
            from twobyteasr.projects.unified_document import release
            Desk.save(SimpleNamespace(page=page, project=page.project, rust=True, path=path))
            assert path.read_bytes()[:8] == b'2BYTES01'
            release(page.project)
        else:
            sp.save_project_revision(capture_manual_save(page, page.project, 0), path)
    p = sp.load_project(path)
    bind_studio_reader(p)
    result = Page(p)
    result.path = path
    return result


# ---- history branches ----

def test_going_back_in_history_restores_an_adopted_correction(tmp_path):
    page = opened(project(['第一句原文', '第二句原文']), tmp_path)
    start = page.head
    page.adopt('c0', '第一句改文')
    assert page.head != start, 'the correction is a step in the history'
    corrected = page.head
    page.undo_stack.checkout(start)
    assert page.text('c0') == '第一句原文'
    page.undo_stack.checkout(corrected)
    assert page.text('c0') == '第一句改文'


def test_history_opens_after_a_text_edit_was_undone(tmp_path):
    page = opened(project(['第一句原文', '第二句原文']), tmp_path)
    page.type_text('c0', '第一句改文')
    edited = page.head
    page.undo_stack.undo()
    assert page.undo_stack.checkout(edited)
    assert page.text('c0') == '第一句改文'


def test_history_opens_past_a_ripple_cut_after_a_text_edit_was_undone(tmp_path):
    page = opened(project(['第一句原文', '第二句原文', '第三句原文'], clips=[(0, 10000)]), tmp_path)
    start = page.head
    page.undo_stack.push(edit.ripple_ranges_command(page.project, [(0, 1600), (3900, 5600)], locked_speakers=set()))
    page.type_text('c1', '第二句改文')
    page.undo_stack.undo()
    assert page.undo_stack.checkout(start)
    assert [c['text'] for c in page.saved()['cues']] == ['第一句原文', '第二句原文', '第三句原文']


def test_history_opens_after_a_typed_translation_was_saved_and_opened(tmp_path):
    page = opened(project(['第一句原文', '第二句原文']), tmp_path)
    start = page.head
    assert set_manual_translation(page, 'c0', 'first')
    page = reopened(page.path, page)
    assert page.undo_stack.checkout(start)
    assert not (page.saved()['generation_metadata'].get('translations') or {}).get('c0')


def test_history_opens_after_a_typed_translation_was_undone(tmp_path):
    page = opened(project(['第一句原文', '第二句原文', '第三句原文'], clips=[(0, 10000)]), tmp_path)
    start = page.head
    page.undo_stack.push(edit.ripple_ranges_command(page.project, [(0, 1600), (3900, 5600)], locked_speakers=set()))
    assert set_manual_translation(page, 'c1', 'second')
    page.undo_stack.undo()
    assert page.undo_stack.checkout(start)


def test_history_opens_after_a_timing_edit_was_undone(tmp_path):
    page = opened(project(clips=[(0, 10000)]), tmp_path)
    start = page.head
    page.undo_stack.push(commands.add_cue_command(page.project, sp.StudioCue('new', 6000, 9000, '新字幕', speaker_id='s')))
    page.undo_stack.push(commands.EditCueIntervalsCommand(page.project, {'new': SimpleNamespace(start_ms=0, end_ms=1000, speaker_id='s')}))
    page.undo_stack.undo()
    assert page.undo_stack.checkout(start)
    assert not page.project.cues


def test_history_opens_after_captions_were_moved_and_the_move_undone(tmp_path):
    page = opened(timed(project(['第一句原文'], clips=[(0, 1000), (1000, 9000)])), tmp_path)
    page.undo_stack.push(move_selection_command(page.project, ClipSelection(cue_ids={'c0'}), 5000))
    moved = page.head
    page.undo_stack.push(edit.ripple_ranges_command(page.project, [(1000, 3000)], locked_speakers=set()))
    cut, after = page.head, page.saved()['cues'][0]['start_ms']
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page.undo_stack.checkout(cut)
    assert page.saved()['cues'][0]['start_ms'] == after == 3000
    assert page.undo_stack.checkout(moved)


def test_history_opens_after_a_lane_switch_was_undone(tmp_path):
    page = opened(project(['第一句原文']), tmp_path)
    page.undo_stack.push(SetCaptionRippleCommand(page.project, 's', False))
    switched = page.head
    page.undo_stack.undo()
    assert page.undo_stack.checkout(switched)
    assert page.saved()['studio_state']['caption_ripple_disabled_speakers'] == ['s']


def test_history_opens_after_a_lane_switch_in_a_longer_project(tmp_path):
    """From 64 captions on, the step also noted a stream number of -1 on every sound lane."""
    page = opened(project([f'第{k}句原文' for k in range(80)]), tmp_path)
    start = page.head
    page.undo_stack.push(SetCaptionRippleCommand(page.project, 's', False))
    switched = page.head
    page.undo_stack.undo()
    assert page.undo_stack.checkout(switched)
    assert page.saved()['studio_state']['caption_ripple_disabled_speakers'] == ['s']
    assert page.undo_stack.checkout(start)


def test_a_jump_to_the_same_switch_on_another_branch_can_be_undone(tmp_path):
    page = opened(project(['一句']), tmp_path)
    page.undo_stack.push(SetCaptionRippleCommand(page.project, 's', False))
    first = page.head
    page.undo_stack.undo()
    page.undo_stack.push(SetCaptionRippleCommand(page.project, 's', False))
    second = page.head
    assert first != second and page.undo_stack.checkout(first)
    page.undo_stack.undo()
    assert page.head == second and page.project.studio_state['caption_ripple_disabled_speakers'] == ['s']


def test_going_back_past_a_join_can_be_undone(tmp_path):
    """Opening notes the first observed context of the joined translation; going back takes it away again."""
    page = opened(project(['第一句原文', '第二句原文', '第三句原文']), tmp_path)
    assert set_manual_translation(page, 'c1', 'second')
    start = page.head
    page.undo_stack.push(commands.merge_cues_command(page.project, ['c0', 'c1']))
    page = reopened(page.path, page)
    page.undo_stack.push(commands.SetCueFieldsCommand(page.project, 'c0', {'start_ms': 200, 'end_ms': 3300}, '修改时间'))
    timed_again, before = page.head, page.saved()['cues']
    assert page.undo_stack.checkout(start)
    page.undo_stack.undo()
    assert page.head == timed_again
    assert page.saved()['cues'] == before


def translate(page, cue, text):
    """A translation arrives from the service."""
    source, original = st.translation_source(page.project), page.text(cue)
    result = st.TranslationResult(source.target_at_start, 'lab', 'lab', project_instance=source.project_instance,
                                  project_id=source.project_id,
                                  revisions=dict(source.revisions), baseline_records=dict(source.records),
                                  target_at_start=source.target_at_start, requested=(cue,), sources={cue: original})
    result.translations[cue] = st.TranslatedItem(cue, text, original, st.source_sha(original), '')
    before, after = st.apply_translation_result(page.project, result, commit=False)
    page.undo_stack.push(ApplyTranslationSnapshotCommand(page.project, before, after, [cue], label='AI 翻译字幕'))
    assert page.saved()['generation_metadata']['translations'][cue] == text


def test_history_keeps_the_context_of_a_translation_made_after_opening(tmp_path):
    """Opening noted the context, the service then gave the same one: the step held only the part that differed."""
    page = opened(project(['第一句原文', '第二句原文', '第三句原文']), tmp_path)
    start = page.head
    translate(page, 'c1', 'second')
    page.undo_stack.push(commands.merge_cues_command(page.project, ['c0', 'c1']))
    page = reopened(page.path, page)
    translate(page, 'c0', 'both')
    translated, record = page.head, dict(st.records_of(page.project)['c0'])
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 1000, '第一句', '原文第二句原文'))
    divided = page.head
    assert page.undo_stack.checkout(start)
    assert page.undo_stack.checkout(translated)
    assert dict(st.records_of(page.project)['c0']) == record
    assert page.undo_stack.checkout(start)
    assert page.undo_stack.checkout(divided)


def test_history_opens_at_an_undone_translation_of_joined_captions(tmp_path):
    """Undone, then opened again: the joined translation got a first observed context meanwhile."""
    page = opened(project(['第一句原文', '第二句原文', '第三句原文']), tmp_path)
    translate(page, 'c1', 'second')
    page.undo_stack.push(commands.merge_cues_command(page.project, ['c0', 'c1']))
    translate(page, 'c0', 'both')
    translated = page.head
    page.undo_stack.undo()
    page = reopened(page.path, page)
    page = reopened(page.path, page)
    assert page.undo_stack.checkout(translated)
    assert page.saved()['generation_metadata']['translations']['c0'] == 'both'


def test_history_opens_past_a_divided_translated_caption_in_a_longer_project(tmp_path):
    """From 64 captions on, dividing one is written down another way."""
    page = opened(project([f'第{k}句原文' for k in range(80)]), tmp_path)
    assert set_manual_translation(page, 'c0', 'first')
    page = reopened(page.path, page)
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 700, '第0句', '原文'))
    assert set_manual_translation(page, 'c5', 'sixth')
    typed = page.head
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page.undo_stack.checkout(typed)
    assert page.saved()['generation_metadata']['translations']['c5'] == 'sixth'


def test_history_opens_at_a_translation_of_a_piece_whose_translation_was_empty(tmp_path):
    """Copying a divided caption writes an empty text for the half without translation; undoing a typed one leaves none at all."""
    page = opened(project(['第一句原文']), tmp_path)
    assert set_manual_translation(page, 'c0', 'first')
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 700, '第一句', '原文'))
    page.undo_stack.push(copy_selection_command(page.project, ClipSelection(cue_ids={c.id for c in page.project.cues}), 8000))
    right = page.project.cues[-1].id
    assert page.saved()['generation_metadata']['translations'][right] == ''
    assert set_manual_translation(page, right, 'second')
    typed = page.head
    page.undo_stack.push(copy_selection_command(page.project, ClipSelection({'v0'}), 20000))
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page.undo_stack.checkout(typed)
    assert page.saved()['generation_metadata']['translations'][right] == 'second'


def test_copying_beside_a_locked_lane_with_two_sounds_starting_together(tmp_path):
    p = project(clips=[(0, 4000)])
    p.audio_tracks.append(sp.AudioTrack('A8', 'A8', [sp.AudioClip('z', 'm', 0, 1000, 500, 1500), sp.AudioClip('a', 'm', 0, 2000, 500, 2500)]))
    p.audio_tracks.append(sp.AudioTrack('A9', 'A9', [sp.AudioClip('own', 'm', 0, 1000, 0, 1000)]))
    # The writer must see the lock before binding. Direct changes afterwards
    # are rejected by the projection check before the copy itself can run.
    next(t for t in p.audio_tracks if t.id == 'A8').locked = True
    page = opened(p, tmp_path)
    before = page.saved()['audio_tracks']
    page.undo_stack.push(copy_selection_command(page.project, ClipSelection(audio_ids={'own'}, alone=True), 5000))
    after = page.saved()['audio_tracks']
    lane = {t['id']: t for t in after}
    assert len(lane['A9']['clips']) == 2
    assert lane['A8'] == next(t for t in before if t['id'] == 'A8')


def test_history_opens_after_a_clip_was_moved_past_another(tmp_path):
    page = opened(project(clips=[(0, 1000), (2000, 3000)]), tmp_path)
    start, before = page.head, page.saved()['video_tracks']
    page.undo_stack.push(move_selection_command(page.project, ClipSelection({'v0'}), 5000))
    moved, after = page.head, page.saved()['video_tracks']
    assert page.undo_stack.checkout(start)
    assert page.saved()['video_tracks'] == before
    assert page.undo_stack.checkout(moved)
    assert page.saved()['video_tracks'] == after


@pytest.mark.parametrize('start, end, at', [(1000, 1500, 3000), (0, 1500, 500), (3000, 3500, 3000)])
def test_a_split_over_other_sound_can_be_undone(tmp_path, start, end, at):
    p = project(clips=[(0, 4000)])
    p.audio_tracks = []
    p.validate()
    p.audio_tracks[0].clips.append(sp.AudioClip('other', 'm', 0, end - start, start, end))
    page = opened(p, tmp_path)
    before = page.saved()['audio_tracks']
    assert len(before[0]['clips']) == 2
    page.undo_stack.push(edit.clip_edit_command(page.project, 'V1', 'split', clip_id='v0', time_ms=at))
    split, first = page.head, history.journal(page.project)['nodes'][page.head]['parent']
    page.undo_stack.push(move_selection_command(page.project, ClipSelection(audio_ids={'other'}), 100))
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page.saved()['audio_tracks'] == before
    assert page.undo_stack.checkout(split) and page.undo_stack.checkout(first)


def test_removing_the_last_clip_with_sound_is_one_step_of_the_history(tmp_path):
    p = project(clips=[(0, 1000), (1000, 3000)])
    p.video_tracks[0].clips[1].audio_enabled = False
    p.audio_tracks[0].clips = [c for c in p.audio_tracks[0].clips if c.linked_video_clip_id != 'v1']
    page = opened(p, tmp_path)
    start, before = page.head, page.saved()
    assert [c['linked_video_clip_id'] for c in before['audio_tracks'][0]['clips']] == ['v0']
    page.undo_stack.push(edit.ripple_ranges_command(page.project, [(0, 1000)], locked_speakers=set()))
    assert [len(t.clips) for t in page.project.video_tracks] == [1]
    assert page.head != start and page.undo_stack.checkout(start)
    assert page.saved()['audio_tracks'] == before['audio_tracks']


# ---- media ----

def test_unlocking_an_empty_sound_lane_is_one_step_of_the_history(tmp_path):
    p = project(clips=[(0, 4000)], sounds=False)
    p.audio_tracks = [sp.AudioTrack('A1', 'A1', [], locked=True, linked_video_track_id='V1')]
    p.av_track_groups = [sp.AVTrackGroup('av-v1-a1', 'V1', 'A1')]
    page = opened(p, tmp_path)

    def unlock(working):
        working.audio_tracks[0].locked = False
    start = page.head
    page.undo_stack.push(TrackStateCommand(page.project, '锁定轨道', unlock))
    end = page.head
    assert end != start and not any(t.locked for t in page.project.audio_tracks)
    page.undo_stack.undo()
    assert [(t.id, t.locked) for t in page.project.audio_tracks] == [('A1', True)] and len(page.project.av_track_groups) == 1
    page.undo_stack.redo()
    assert page.undo_stack.checkout(start) and [(t.id, t.locked) for t in page.project.audio_tracks] == [('A1', True)]
    assert page.undo_stack.checkout(end) and not any(t.locked for t in page.project.audio_tracks)


@pytest.mark.parametrize('edge', ['start', 'end'])
@pytest.mark.parametrize('rate', [0.5, 1.5, 0.333])
def test_pulling_an_edge_forty_times_lands_where_one_pull_does(tmp_path, edge, rate):
    def pulled(folder, steps):
        folder.mkdir()
        p = project(clips=((10_000, 20_000),))
        clip = p.video_tracks[0].clips[0]
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 1_000_000, 1_000_000 + round(10_000 * rate), rate
        sound = p.audio_tracks[0].clips[0]
        sound.source_in_ms, sound.source_out_ms, sound.playback_rate = clip.source_in_ms, clip.source_out_ms, rate
        page = opened(p, folder)
        for step in steps:
            clip = page.project.video_tracks[0].clips[0]
            start, end = clip.timeline_in_ms - step * (edge == 'start'), clip.timeline_out_ms + step * (edge == 'end')
            page.undo_stack.push(edit.clip_edit_command(page.project, 'V1', 'trim', clip_id=clip.id, start=start, end=end))
        clip = page.project.video_tracks[0].clips[0]
        return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms
    many, once = pulled(tmp_path / 'many', [1] * 40), pulled(tmp_path / 'once', [40])
    assert many[:2] == once[:2]
    assert max(abs(a - b) for a, b in zip(many, once)) <= 1


@pytest.mark.parametrize('op', ['ripple_start', 'ripple_end'])
@pytest.mark.parametrize('rate', [0.333, 0.75, 1.25])
def test_a_ripple_cut_of_a_clip_at_another_speed_leaves_no_hole_and_no_overlap(tmp_path, rate, op):
    p = project(clips=((0, 10_000), (10_000, 12_000)))
    for clip in (p.video_tracks[0].clips[0], p.audio_tracks[0].clips[0]):
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 0, round(10_000 * rate), rate
    page = opened(p, tmp_path)
    for k in range(1, 26):
        first = page.project.video_tracks[0].clips[0]
        page.undo_stack.push(edit.playhead_edit_command(page.project, op, 101 if op == 'ripple_start' else first.timeline_out_ms - 101))
        first, second = page.project.video_tracks[0].clips
        assert (k, first.timeline_out_ms, second.timeline_in_ms) == (k, 10_000 - 101 * k, 10_000 - 101 * k)
        assert abs(first.source_out_ms - first.source_in_ms - first.timeline_out_ms * rate) <= max(1, rate)


@pytest.mark.parametrize('rate', [0.333, 0.75, 1.25])
def test_trimming_a_clip_at_another_speed_moves_only_the_edge_that_is_pulled(tmp_path, rate):
    p = project(clips=((0, 10_000),))
    for clip in (p.video_tracks[0].clips[0], p.audio_tracks[0].clips[0]):
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 0, round(10_000 * rate), rate
    page = opened(p, tmp_path)
    for k in range(1, 26):
        page.undo_stack.push(edit.clip_edit_command(page.project, 'V1', 'trim', clip_id='v0', start=3 * k, end=10_000))
        clip = page.project.video_tracks[0].clips[0]
        assert (k, clip.timeline_in_ms, clip.timeline_out_ms) == (k, 3 * k, 10_000)


@pytest.mark.parametrize('start, end', [(700, 720), (930, 950)])
def test_a_fast_clip_pulled_past_its_own_end_takes_the_times_asked_for(tmp_path, start, end):
    p = project(clips=((888, 894),))
    for clip in (p.video_tracks[0].clips[0], p.audio_tracks[0].clips[0]):
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 3053, 3103, 8.0
    page = opened(p, tmp_path)
    page.undo_stack.push(edit.clip_edit_command(page.project, 'V1', 'trim', clip_id='v0', start=start, end=end))
    clip = page.project.video_tracks[0].clips[0]
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (start, end)


@pytest.mark.parametrize('rate, span, start, end', [(0.9, 400, 15, -17), (0.9, 456, 20, 3), (0.75, 428, 15, 7)])
def test_pulling_both_edges_at_once_takes_the_times_asked_for(tmp_path, rate, span, start, end):
    """``start`` earlier and ``end`` later than the clip, which lasts span / rate."""
    p = project(clips=((1000, 1000 + round(span / rate)),))
    for clip in (p.video_tracks[0].clips[0], p.audio_tracks[0].clips[0]):
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 5000, 5000 + span, rate
    page = opened(p, tmp_path)
    clip = page.project.video_tracks[0].clips[0]
    asked = clip.timeline_in_ms - start, clip.timeline_out_ms + end
    page.undo_stack.push(edit.clip_edit_command(page.project, 'V1', 'trim', clip_id='v0', start=asked[0], end=asked[1]))
    clip = page.project.video_tracks[0].clips[0]
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == asked


def test_volume_keys_outlive_the_last_sound_of_their_lane(tmp_path):
    page = opened(project(clips=((0, 4000),)), tmp_path)
    page.undo_stack.push(edit_keyframe_command(page.project, 'A1', point=Keyframe(1000, -6.0, 'linear')))
    clip = page.project.video_tracks[0].clips[0]
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(audio_ids={page.project.audio_tracks[0].clips[0].id}, alone=True)))
    assert page.project.video_tracks[0].clips[0].id == clip.id
    kept = capture_manual_save(page, page.project, 0).to_payload()['studio_state'].get(GAIN_KEY) or {}
    assert 'A1' in [t.id for t in page.project.audio_tracks] and kept.get('A1')


def test_removing_the_last_volume_key_of_an_empty_lane_can_be_undone(tmp_path):
    page = opened(project(clips=((0, 4000),)), tmp_path)
    page.undo_stack.push(edit_keyframe_command(page.project, 'A1', point=Keyframe(1000, -6.0, 'linear')))
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(audio_ids={page.project.audio_tracks[0].clips[0].id}, alone=True)))
    before = page.saved()
    page.undo_stack.push(edit_keyframe_command(page.project, 'A1', previous_ms=1000))
    page.undo_stack.undo()
    after = page.saved()
    assert [t['id'] for t in before['audio_tracks']] == ['A1']
    assert {k: after[k] for k in ('audio_tracks', 'av_track_groups')} == {k: before[k] for k in ('audio_tracks', 'av_track_groups')}
    assert after['studio_state'][GAIN_KEY] == before['studio_state'][GAIN_KEY]


def test_a_jump_in_the_history_keeps_an_empty_lane_with_volume_keys_in_its_place(tmp_path):
    p = project(clips=((0, 4000),))
    p.video_tracks.append(sp.VideoTrack('V2', 'V2', [sp.VideoClip('upper', 'm', 0, 1000, 0, 1000)], z_index=1))
    p.validate()
    page = opened(p, tmp_path)
    page.undo_stack.push(edit_keyframe_command(page.project, 'A1', point=Keyframe(1000, -6.0, 'linear')))
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(audio_ids={page.project.audio_tracks[0].clips[0].id}, alone=True)))
    before, start = page.saved()['audio_tracks'], page.head
    assert [t['id'] for t in before] == ['A1', 'A2']
    page.undo_stack.push(move_selection_command(page.project, ClipSelection(video_ids={'upper'}), 500))
    page = reopened(page.path, page)
    assert page.undo_stack.checkout(start) and page.saved()['audio_tracks'] == before


def test_history_opens_after_sound_was_released_beside_other_sound(tmp_path):
    """The released sound gets a new name, and with it another place among sounds that start together."""
    p = project(clips=[(0, 4000)])
    p.audio_tracks[0].clips.append(sp.AudioClip('audio-g', 'm', 0, 4000, 0, 4000))
    page = opened(p, tmp_path)
    start = page.head
    names = [c.id for c in page.project.audio_tracks[0].clips]
    page.undo_stack.push(media_graph_command(page.project, '分离音频', lambda w: pool.detach_clip_audio(w, 'V1', 'v0')))
    assert names == ['audio-g', 'audio-v0'] and [c.id for c in page.project.audio_tracks[0].clips][1] == 'audio-g'
    page.undo_stack.push(edit_keyframe_command(page.project, 'A1', point=Keyframe(1000, -6.0, 'linear')))
    assert page.undo_stack.checkout(start)
    assert [c.id for c in page.project.audio_tracks[0].clips] == names


def test_the_history_stays_walkable_after_a_middle_lane_went(tmp_path):
    p = project(clips=((0, 4000),))
    p.video_tracks += [sp.VideoTrack('V2', 'V2', [sp.VideoClip('middle', 'm', 0, 1000, 1000, 2000)], z_index=1),
                       sp.VideoTrack('V3', 'V3', [sp.VideoClip('top', 'm', 0, 2500, 500, 3000)], z_index=2)]
    p.validate()
    page = opened(p, tmp_path)
    before, start = page.saved()['video_tracks'], page.head
    page.undo_stack.push(edit.playhead_edit_command(page.project, 'ripple_start', 2500, target_track_id='V3'))
    assert [t.id for t in page.project.video_tracks] == ['V1', 'V3']
    top = page.project.video_tracks[1].clips[0].id
    page.undo_stack.push(move_selection_command(page.project, ClipSelection(video_ids={top}), 500))
    assert page.undo_stack.checkout(start) and page.saved()['video_tracks'] == before


def test_volume_keys_on_a_lane_without_sound_outlive_its_last_picture(tmp_path):
    p = project(clips=((0, 4000),))
    p.media_pool.append(sp.MediaAsset('silent', '/lab/silent.mp4', duration_ms=LONG, video_metadata={'width': 100, 'height': 100},
                                      audio_metadata={'has_audio': False, 'streams': []}))
    p.video_tracks.append(sp.VideoTrack('V2', 'V2', [sp.VideoClip('silent-clip', 'silent', 0, 2000, 0, 2000)]))
    p.validate()
    page = opened(p, tmp_path)
    assert [(t.id, len(t.clips)) for t in page.project.audio_tracks] == [('A1', 1), ('A2', 0)]
    page.undo_stack.push(edit_keyframe_command(page.project, 'A2', point=Keyframe(1000, -6.0, 'linear')))
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(video_ids={'silent-clip'})))
    kept = page.saved()['studio_state'].get(GAIN_KEY) or {}
    assert 'A2' in [t.id for t in page.project.audio_tracks] and kept.get('A2')


def test_saving_does_not_stretch_the_main_file(tmp_path):
    page = opened(project(length=2000, clips=[(0, 2000)]), tmp_path)
    for k in (1, 2, 3):
        page.undo_stack.push(copy_selection_command(page.project, ClipSelection({'v0'}), 2000 * k))
    page = reopened(page.path, page)
    assert page.project.media_pool[0].duration_ms == 2000
    last = max(page.project.video_tracks[0].clips, key=lambda c: c.timeline_in_ms)
    try:
        page.undo_stack.push(edit.clip_edit_command(page.project, 'V1', 'trim', clip_id=last.id,
                                                    start=last.timeline_in_ms, end=last.timeline_out_ms + 4000))
    except ValueError:
        pass
    assert max(c['source_out_ms'] for c in page.saved()['video_tracks'][0]['clips']) <= 2000


def test_paste_does_not_go_past_the_end_of_a_replaced_file(tmp_path):
    p = project()
    p.media_pool.append(sp.MediaAsset('n', '/lab/b.mp4', duration_ms=2000, video_metadata={'width': 100, 'height': 100}))
    p.video_tracks[0].clips.append(sp.VideoClip('w', 'n', 0, 2000, 5000, 7000, audio_enabled=False))
    page = opened(p, tmp_path)
    board = media_clipboard.capture(page.project, ClipSelection({'w'}), set())
    page.undo_stack.push(media_graph_command(page.project, '重新链接素材', lambda w: pool.relink_media_asset(
        w, 'n', '/lab/short.mp4', identity={'duration_ms': 500, 'width': 100, 'height': 100, 'has_video': True})))
    try:
        page.undo_stack.push(media_clipboard.paste_command(page.project, board, 9000, locked=set()))
    except ValueError:
        return
    assert max(c['source_out_ms'] for t in page.saved()['video_tracks'] for c in t['clips'] if c['asset_id'] == 'n') <= 500


def test_a_sound_lane_that_came_back_with_a_paste_goes_when_it_is_emptied_again(tmp_path):
    """The lane still named a picture lane that had gone meanwhile."""
    p = project(clips=[(0, 4000)])
    p.video_tracks.append(sp.VideoTrack('V2', 'V2', [sp.VideoClip('upper', 'm', 0, 1000, 0, 1000)], z_index=1))
    p.validate()
    page = opened(p, tmp_path)
    page.undo_stack.push(media_graph_command(page.project, '分离音频', lambda w: pool.detach_clip_audio(w, 'V2', 'upper')))
    sound, = page.project.audio_tracks[1].clips
    board = media_clipboard.capture(page.project, ClipSelection(audio_ids={sound.id}), set())
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection({'upper'}, audio_ids={sound.id})))
    assert [t.id for t in page.project.audio_tracks] == ['A1']
    page.undo_stack.push(media_clipboard.paste_command(page.project, board, 5000, locked=set()))
    lane = page.project.audio_tracks[1]
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(audio_ids={lane.clips[0].id})))
    assert [t.id for t in page.project.audio_tracks] == ['A1']


def test_a_picture_lane_goes_although_sound_was_pasted_on_its_former_sound_lane(tmp_path):
    """The silent lane had done without a sound lane; the one that came back kept it alive and it got a third."""
    p = project(clips=[(0, 4000)])
    p.video_tracks.append(sp.VideoTrack('V2', 'V2', [sp.VideoClip('upper', 'm', 0, 1000, 0, 1000)], z_index=1))
    p.validate()
    page = opened(p, tmp_path)
    page.undo_stack.push(media_graph_command(page.project, '分离音频', lambda w: pool.detach_clip_audio(w, 'V2', 'upper')))
    sound, = page.project.audio_tracks[1].clips
    board = media_clipboard.capture(page.project, ClipSelection(audio_ids={sound.id}), set())
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(audio_ids={sound.id})))
    assert [t.id for t in page.project.audio_tracks] == ['A1']
    page.undo_stack.push(media_clipboard.paste_command(page.project, board, 5000, locked=set()))
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection({'upper'})))
    assert [t.id for t in page.project.video_tracks] == ['V1']
    assert [(t.id, len(t.clips)) for t in page.project.audio_tracks] == [('A1', 1), ('A2', 1)]


# ---- locks ----

def test_detaching_sound_leaves_a_locked_sound_lane_alone(tmp_path):
    page = opened(project(), tmp_path)
    page.undo_stack.push(media_graph_command(page.project, '锁定', lambda w: setattr(w.audio_tracks[0], 'locked', True)))
    before = page.saved()['audio_tracks']
    assert before[0]['locked']
    try:
        page.undo_stack.push(media_graph_command(page.project, '分离音频', lambda w: pool.detach_clip_audio(w, 'V1', 'v0')))
    except ValueError:
        pass
    assert page.saved()['audio_tracks'] == before


def test_replacing_a_file_leaves_a_locked_lane_alone(tmp_path):
    page = opened(project(), tmp_path)
    page.undo_stack.push(media_graph_command(page.project, '锁定', lambda w: pool.set_video_track_state(w, 'V1', locked=True)))
    before = page.saved()['video_tracks']
    assert before[0]['locked']
    try:
        page.undo_stack.push(media_graph_command(page.project, '重新链接素材', lambda w: pool.relink_media_asset(
            w, 'm', '/lab/short.mp4', identity={'duration_ms': 1000, 'width': 100, 'height': 100, 'has_video': True,
                                                'audio_streams': [{'index': 0, 'codec_type': 'audio'}]})))
    except ValueError:
        pass
    assert page.saved()['video_tracks'] == before


def test_a_longer_file_is_accepted_when_it_leaves_the_locked_lane_as_it_is(tmp_path):
    """The clip that used the whole file is not the last of its lane, so nothing grows; nor does its sound."""
    p = project(clips=[(0, 3000), (3000, 4000)], length=3000)
    p.video_tracks[0].clips[1].audio_enabled = False
    page = opened(p, tmp_path)
    page.undo_stack.push(media_graph_command(page.project, '锁定', lambda w: setattr(w.audio_tracks[0], 'locked', True)))
    before = page.saved()['audio_tracks'], page.saved()['video_tracks']
    assert before[0][0]['locked'] and before[0][0]['clips']
    page.undo_stack.push(media_graph_command(page.project, '重新链接素材', lambda w: pool.relink_media_asset(
        w, 'm', '/lab/longer.mp4', identity={'duration_ms': 4000, 'width': 100, 'height': 100, 'has_video': True,
                                            'audio_streams': [{'index': 0, 'codec_type': 'audio'}]})))
    assert (page.saved()['audio_tracks'], page.saved()['video_tracks']) == before
    assert page.saved()['media_pool'][0]['duration_ms'] == 4000


def test_an_arriving_translation_leaves_locked_captions_alone(tmp_path):
    p = project(['第一句原文'])
    p.studio_state['locked_speakers'] = ['s']
    page = opened(p, tmp_path)
    source = st.translation_source(page.project)
    result = st.TranslationResult(source.target_at_start, 'lab', 'lab', project_instance=source.project_instance,
                                  project_id=source.project_id,
                                  revisions=dict(source.revisions), baseline_records=dict(source.records),
                                  target_at_start=source.target_at_start, requested=('c0',), sources={'c0': '第一句原文'})
    result.translations['c0'] = st.TranslatedItem('c0', 'first', '第一句原文', st.source_sha('第一句原文'), '')
    before, after = st.apply_translation_result(page.project, result, commit=False)
    if before != after:
        page.undo_stack.push(ApplyTranslationSnapshotCommand(page.project, before, after, sorted(result.translations), label='AI 翻译字幕'))
    assert not (page.saved()['generation_metadata'].get('translations') or {}).get('c0')


def test_an_adopted_correction_leaves_locked_captions_alone(tmp_path):
    p = project(['第一句原文'])
    p.studio_state['locked_speakers'] = ['s']
    page = opened(p, tmp_path)
    seen = entry_lookup(page.project, cue_ids={'c0'}, mode='original')
    submit_text_changes(page, {key: '第一句改文' for key in seen}, seen, label='听校', review_receipt={'source': 'user_confirmed'})
    assert page.text('c0') == '第一句原文'


# ---- translations ----

def test_a_ripple_cut_never_gives_a_caption_the_translation_of_another(tmp_path):
    page = opened(timed(project(['甲乙丙', '丁戊己', '庚辛壬癸'], clips=[(0, 10000)])), tmp_path)
    assert set_manual_translation(page, 'c0', 'only for the first')
    page.undo_stack.push(edit.ripple_ranges_command(page.project, [(0, 3600), (4100, 4200)], locked_speakers=set()))
    saved = page.saved()
    assert [c['text'] for c in saved['cues']] == ['庚', '壬癸']
    assert not any((saved['generation_metadata'].get('translations') or {}).get(c['id']) for c in saved['cues'])


@pytest.mark.parametrize('ranges', [[(0, 1600), (4100, 4200)], [(0, 3600), (4100, 4200)]])
def test_a_ripple_cut_never_gives_a_caption_the_translation_of_another_in_a_longer_project(tmp_path, ranges):
    """From 64 captions on, an edit takes another way through the application."""
    page = opened(timed(project(['甲乙丙', '丁戊己', '庚辛壬癸'] + [f'第{k}句原文' for k in range(80)], clips=[(0, 200_000)])), tmp_path)
    assert set_manual_translation(page, 'c0', 'only for the first')
    page.undo_stack.push(edit.ripple_ranges_command(page.project, ranges, locked_speakers=set()))
    saved = page.saved()
    assert [c['text'] for c in saved['cues']][-82:-80] == ['庚', '壬癸'] and 'c0' not in [c['id'] for c in saved['cues']]
    assert not any((saved['generation_metadata'].get('translations') or {}).get(c['id']) for c in saved['cues'])


@pytest.mark.parametrize('others', [0, 80])
def test_a_translation_a_person_took_away_stays_away_in_both_halves(tmp_path, others):
    """A cut through the caption and a join keep that decision; dividing it lost it for the second half."""
    page = opened(project(['甲乙丙丁'] + ['戊己'] * others, clips=[(0, 200000)]), tmp_path)
    assert set_manual_translation(page, 'c0', 'first')
    assert set_manual_translation(page, 'c0', '')
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 600, '甲乙', '丙丁'))
    halves = [c.id for c in page.project.cues][:2]
    texts = dict(zip(halves, ('甲乙', '丙丁')))
    source = st.translation_source(page.project)
    result = st.TranslationResult(source.target_at_start, 'lab', 'lab', project_instance=source.project_instance,
                                  project_id=source.project_id,
                                  revisions=dict(source.revisions), baseline_records=dict(source.records),
                                  target_at_start=source.target_at_start, requested=tuple(halves), sources=texts)
    for key, text in texts.items():
        result.translations[key] = st.TranslatedItem(key, 'machine', text, st.source_sha(text), '')
    before, after = st.apply_translation_result(page.project, result, commit=False)
    if before != after:
        page.undo_stack.push(ApplyTranslationSnapshotCommand(page.project, before, after, halves, label='AI 翻译字幕'))
    view = page.saved()['generation_metadata'].get('translations') or {}
    assert [view.get(key) or '' for key in halves] == ['', '']


def test_joining_two_of_three_pieces_repeats_no_translation(tmp_path):
    page = opened(project(['甲乙丙丁。']), tmp_path)
    translate(page, 'c0', 'one two. three')
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 1200, '甲乙丙丁', '。'))
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 600, '甲乙', '丙丁'))
    texts = page.saved()['generation_metadata']['translations']
    pieces = [texts.get(c.id) or '' for c in page.project.cues]
    page.undo_stack.push(commands.merge_cues_command(page.project, [c.id for c in page.project.cues[:2]]))
    texts = page.saved()['generation_metadata']['translations']
    letters = lambda parts: ''.join(''.join(parts).split())
    assert pieces[2] and letters(texts.get(c.id) or '' for c in page.project.cues) == letters(pieces)


def test_joining_pieces_leaves_out_what_another_caption_has_taken(tmp_path):
    """The piece of punctuation went into the caption after it, with its part of the translation."""
    page = opened(project(['甲乙！', '丙丁']), tmp_path)
    translate(page, 'c0', 'one two, three')
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 1200, '甲乙', '！'))
    mark = page.project.cues[1].id
    translations = lambda: page.saved()['generation_metadata']['translations']
    assert translations()[mark]
    page.undo_stack.push(commands.merge_cues_command(page.project, [mark, 'c1']))
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 600, '甲', '乙'))
    letters = lambda: ''.join(''.join(translations().get(c.id) or '' for c in page.project.cues).split())
    before = letters()
    page.undo_stack.push(commands.merge_cues_command(page.project, ['c0', page.project.cues[1].id]))
    assert letters() == before


# ---- word times ----

def test_joining_captions_that_changed_places_keeps_their_word_times(tmp_path):
    page = opened(timed(project(['甲乙丙', '丁戊己'], clips=[(0, 10000)])), tmp_path)
    page.undo_stack.push(move_selection_command(page.project, ClipSelection(cue_ids={'c0'}), 4000))
    assert [len(cue_words(page.project, c)[0]) for c in page.project.cues] == [3, 3]
    page.undo_stack.push(commands.merge_cues_command(page.project, ['c0', 'c1']))
    joined, = page.project.cues
    assert joined.text == '丁戊己甲乙丙'
    assert [(w.text, w.start_ms) for w in cue_words(page.project, joined)[0]] == [
        ('丁', 2000), ('戊', 2100), ('己', 2200), ('甲', 4000), ('乙', 4100), ('丙', 4200)]


def test_neighbouring_words_changed_one_after_the_other_keep_a_time_each(tmp_path):
    """Not repaired: the text is compared anew after every change, and two changed words side by side become one."""
    page = opened(timed(project(['甲乙丙丁戊'])), tmp_path)
    for text in ('甲子丙丁戊', '甲子丑丁戊'):
        page.undo_stack.push(commands.SetCueFieldsCommand(page.project, 'c0', {'text': text}, '修改字幕文字'))
    cue, = page.project.cues
    assert [(w.text, w.start_ms) for w in cue_words(page.project, cue)[0]] == [('甲', 0), ('子', 100), ('丑', 200), ('丁', 300), ('戊', 400)]


# ---- text a person wrote ----

def pieces_are_protected(page):
    cues = page.project.cues
    return {c.id for c in cues if '改文' in c.text} <= protected_reasr_ids(page.project, cues, ())


def test_both_halves_of_a_divided_caption_stay_protected(tmp_path):
    page = opened(project(['第一句原文']), tmp_path)
    page.type_text('c0', '人工改文人工改文')
    assert pieces_are_protected(page)
    page.undo_stack.push(commands.split_cue_command(page.project, 'c0', 700, '人工改文', '人工改文'))
    assert len(page.project.cues) == 2 and pieces_are_protected(page)


def test_a_joined_caption_stays_protected(tmp_path):
    page = opened(project(['第一句原文', '第二句原文']), tmp_path)
    page.type_text('c1', '人工改文')
    page.undo_stack.push(commands.merge_cues_command(page.project, ['c0', 'c1']))
    assert len(page.project.cues) == 1 and pieces_are_protected(page)


def test_a_copied_caption_stays_protected(tmp_path):
    page = opened(project(['第一句原文']), tmp_path)
    page.type_text('c0', '人工改文')
    page.undo_stack.push(copy_selection_command(page.project, ClipSelection(cue_ids={'c0'}), 8000))
    assert len(page.project.cues) == 2 and pieces_are_protected(page)


def test_both_sides_of_a_ripple_cut_stay_protected(tmp_path):
    page = opened(timed(project(['人工改文后面还有人工改文'], clips=[(0, 10000)])), tmp_path)
    page.type_text('c0', '人工改文前面还有人工改文')
    page.undo_stack.push(edit.ripple_ranges_command(page.project, [(450, 550)], locked_speakers=set()))
    assert len(page.project.cues) == 2 and pieces_are_protected(page)


def test_clipboard_preserves_manual_ownership_at_capture(tmp_path):
    page = opened(project(['原稿']), tmp_path)
    page.type_text('c0', '人工版本甲')
    board = media_clipboard.capture(page.project, ClipSelection(video_ids={'v0'}, cue_ids={'c0'}))
    page.type_text('c0', '人工版本乙')
    page.undo_stack.push(media_clipboard.paste_command(page.project, board, 8000, locked=set()))
    other = next(c.id for c in page.project.cues if c.id != 'c0')
    assert page.text(other) == '人工版本甲'
    assert other in protected_reasr_ids(page.project, page.project.cues, ())
    page.undo_stack.undo()
    assert other not in page.saved()['studio_state']['manual_caption_text']
    page.undo_stack.redo()
    page = reopened(page.path, page)
    assert page.text(other) == '人工版本甲'
    assert other in protected_reasr_ids(page.project, page.project.cues, ())
