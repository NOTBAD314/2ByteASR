"""Preferences in the full Studio document history, isolated/offscreen."""
from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QVBoxLayout

from tests.test_unified_native_lifecycle import edge, shell
from twobyteasr.projects.studio_project import load_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio import field_projection, studio_transition_ui as transitions
from twobyteasr.studio.project_defaults import ProjectDefaultsCommand
from twobyteasr.studio.project_loudness_panel import ProjectLoudnessPanel


@pytest.mark.parametrize('force_proposal', [False, True])
def test_defaults_use_one_transaction_and_reopen(shell, tmp_path, monkeypatch, force_proposal):
    page, core = shell
    edge(page, core)
    page._schedule_autosave = lambda: None
    transitions.create_default_durations(page, QVBoxLayout(page))
    panel = SimpleNamespace(page=page, project=page.project, current=lambda: True,
                            _restore_target=lambda: None, _sync_destinations=lambda: None,
                            refresh_values=lambda: None)
    def state():
        return core.client.request('studio_snapshot')['studio_state']

    # The direct proposal path must not execute a live Qt command.
    if force_proposal:
        original = field_projection.proposal
        def proposal(project, command):
            if type(command) is ProjectDefaultsCommand:
                return command.studio_proposal(project)
            return original(project, command)
        monkeypatch.setattr(field_projection, 'proposal', proposal)
    if field_projection.proposal(page.project, ProjectDefaultsCommand(
            page.project, {'loudness_destination': 'video'}, 'test')) is not None:
        monkeypatch.setattr(ProjectDefaultsCommand, 'redo', lambda _: pytest.fail('live mutation'))
    before = core.client.revision
    ProjectLoudnessPanel.choose_destination(panel, SimpleNamespace(key='podcast', target=-16.))
    assert core.client.revision == before + 1
    assert state()['loudness_target'] == -16. and state()['loudness_destination'] == 'podcast'
    page.undo_stack.undo()
    assert 'loudness_target' not in state() and 'loudness_destination' not in state()
    page.undo_stack.redo()
    ProjectLoudnessPanel.target_changed(panel, -17.5)
    transitions.set_default_look(page, {'id': 'push'})
    transitions.set_default_look(page, None)
    assert 'default_video_transition_look' not in state()
    page.undo_stack.undo()
    assert page.default_video_transition_look.currentData() == 'push'
    for kind, initial, value in (('video', 500, 610), ('audio', 300, 325)):
        spin = getattr(page, 'default_'+kind+'_transition_duration')
        spin.setValue(value)
        spin.editingFinished.emit()
        assert state()['default_'+kind+'_transition_ms'] == value
        page.undo_stack.undo()
        assert spin.value() == initial
        page.undo_stack.redo()
        assert spin.value() == value
    verify_export(page.project)
    path, _ = save_project_revision(capture_manual_save(page, page.project, 4),
                                    tmp_path/'preferences.2byteproj', compact=True)
    restored = load_project(path, apply_annotations=False)
    try:
        other = bind(restored)
        assert other.head == core.head
        result = other.client.request('studio_snapshot')['studio_state']
        assert result['loudness_target'] == -17.5 and result['loudness_destination'] == 'podcast'
        assert result['default_video_transition_look']['id'] == 'push'
        assert result['default_video_transition_ms'] == 610 and result['default_audio_transition_ms'] == 325
        verify_export(restored)
    finally:
        release(restored)


def held_with_its_difference(path, target):
    from twobyteasr.studio.history_drawer_ui import journal
    project = load_project(path, apply_annotations=False)
    try:
        writer = bind(project)
        assert writer.client.request('studio_snapshot')['studio_state']['loudness_target'] == target
        graph = journal(project)
        assert graph['nodes'][graph['head']]['label'] == '打开时自动整理' and not writer.unmatched
    finally:
        release(project)


def test_legacy_post_cut_target_becomes_baseline_for_the_first_rust_edit(shell, tmp_path):
    import orjson
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    page, core = shell
    edge(page, core)
    path, _ = save_project_revision(capture_manual_save(page, page.project, 1),
                                    tmp_path/'old.2byteproj', compact=True)
    release(page.project)
    raw = orjson.loads(path.read_bytes())
    raw['studio_state']['loudness_target'] = -13.5
    path.write_bytes(orjson.dumps(raw))
    # The content is kept; what the steps do not explain becomes a step of its own.
    held_with_its_difference(path, -13.5)
    # Previous Studio versions saved this field outside the edit journal.
    del raw['studio_state']['editor_branch_journal_v1']['rust_anchor_v1']['defaults_tracked']
    path.write_bytes(orjson.dumps(raw))
    page.project = project = load_project(path, apply_annotations=False)
    page.undo_stack = HistoryStack(page)
    bind(project)
    page.undo_stack.push(ProjectDefaultsCommand(project, {'loudness_target': -15.5}, 'target'))
    new, _ = save_project_revision(capture_manual_save(page, project, 2),
                                   tmp_path/'edited.2byteproj', compact=True)
    release(project)
    page.project = project = load_project(new, apply_annotations=False)
    restored = bind(project)
    assert restored.client.request('studio_snapshot')['studio_state']['loudness_target'] == -15.5
    raw = orjson.loads(new.read_bytes())
    raw['studio_state']['loudness_target'] = -11.5
    new.write_bytes(orjson.dumps(raw))
    held_with_its_difference(new, -11.5)

def test_av_sync_preview_follows_authoritative_history(shell, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QInputDialog
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
    page, core = shell
    seen, outside = [], []
    page._schedule_autosave = lambda: None
    page._changed_outside_undo = lambda: outside.append(True)
    page._changed = lambda: pytest.fail('second legacy transaction')
    page._studio_trace = lambda *args, **kwargs: None
    page._maybe_apply_av_sync_map = lambda: seen.append(page.project.studio_state.get('av_sync_overrides', []))
    monkeypatch.setattr(QInputDialog, 'getText', lambda *args: ('400', True))
    original = core.head
    at = core.client.revision
    StudioVideoFlowMixin._av_sync_manual_correction(page)
    def current():
        return core.client.request('studio_snapshot')['studio_state'].get('av_sync_overrides', [])
    expected = [{'at_ms': page.timeline.playhead_ms, 'offset_ms': 400}]
    assert current() == seen[-1] == expected
    assert core.client.revision == at + 1
    page.undo_stack.undo()
    assert current() == seen[-1] == []
    page.undo_stack.redo()
    assert current() == seen[-1] == expected
    assert not outside
    verify_export(page.project)
    path, _ = save_project_revision(capture_manual_save(page, page.project, 4),
                                    tmp_path/'preview-sync.2byteproj', compact=True)
    restored = load_project(path, apply_annotations=False)
    try:
        other = bind(restored)
        assert other.head == core.head
        assert other.client.request('studio_snapshot')['studio_state']['av_sync_overrides'] == expected
        verify_export(restored)
    finally:
        release(restored)
    for _ in range(8):
        edge(page, core, 0, 100)
    assert page.undo_stack.checkout(original)
    assert current() == seen[-1] == []
    verify_export(page.project)


def test_scanned_flv_gap_never_mutates_bound_media(monkeypatch):
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
    from twobyteasr.media.indexed_media import GLOBAL_INDEXED_MEDIA
    from twobyteasr.playback.avsync import AVSyncMap, TimestampGap
    data = fixture('movie.flv', 50, 3)
    data.setdefault('studio_state', {})['av_sync_overrides'] = [{'at_ms': 5000, 'offset_ms': 400}]
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    core = bind(project)
    try:
        before = core.client.request('studio_snapshot')
        length = project.media.duration_ms
        assert length > 4000
        scan = AVSyncMap([TimestampGap(2000, 4000, 2000, video=True, audio=True)],
                         source_duration_ms=length)
        monkeypatch.setattr(GLOBAL_INDEXED_MEDIA, 'sync_map', lambda _: scan)
        monkeypatch.setattr(GLOBAL_INDEXED_MEDIA, 'playback_source', lambda _: (None, 'original'))
        seen, audio = [], []
        # Check the two actual maps, without starting an audio endpoint.
        video = SimpleNamespace(_set_playback_time_domain=lambda _: None, set_av_sync_map=seen.append)
        page = SimpleNamespace(project=project, video=video, audio_engine=SimpleNamespace(set_av_sync_map=audio.append),
                               _studio_trace=lambda *a, **kw: None)
        StudioVideoFlowMixin._maybe_apply_av_sync_map(page)
        assert seen[0].content_duration_ms == length - 2000
        assert seen[0].content_to_source_ms(6000) == 8400
        assert audio[0].content_to_source_ms(6000) == 8000
        assert project.media.duration_ms == length
        assert core.client.request('studio_snapshot') == before
        verify_export(project)
    finally:
        release(project)
