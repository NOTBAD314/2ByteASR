"""Studio commands on a private Rust project. No model, account or real media."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from tests.test_native_clip_gestures import editor
from twobyteasr.playback.project_loudness import project_gain_command
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project, save_project_revision
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio import video_property_keys
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.timeline import studio_media_pool as pool
from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
from twobyteasr.timeline.studio_media_commands import media_graph_command, media_pool_import_command
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.timeline.studio_track_gain import gain_command


def roundtrip(editor, tmp_path, submit, probe, expected):
    page, core = editor
    stack, project = page.undo_stack, page.project
    head = core.head
    before = probe(core._send('studio_snapshot'))
    assert before != expected
    submit()
    assert core.head != head, page.errors
    saved = core.head
    assert probe(core._send('studio_snapshot')) == expected
    stack.undo()
    assert core.head == head and probe(core._send('studio_snapshot')) == before
    stack.redo()
    assert core.head == saved and probe(core._send('studio_snapshot')) == expected

    verify_export(project)
    from twobyteasr.projects.studio_save import capture_manual_save
    revision = capture_manual_save(page, project, core.client.revision)
    path, _ = save_project_revision(revision, tmp_path / 'roundtrip.2byteproj')
    loaded = load_project(path, apply_annotations=False)
    bind_studio_reader(loaded)
    try:
        restored = bind(loaded)
        assert restored.head == saved
        assert probe(restored._send('studio_snapshot')) == expected
        verify_export(loaded)
        restored.checkout(head)
        assert probe(restored._send('studio_snapshot')) == before
    finally:
        release(loaded)


def test_media_import_and_remove_unused(editor, tmp_path):
    page, _ = editor
    project = page.project
    source = tmp_path / 'second.wav'

    def add(working):
        pool.add_media_asset(working, source, duration_ms=1500, audio_metadata={'has_audio': True})

    def present(doc):
        return any(item['canonical_source'] == str(source) for item in doc['media_pool'])

    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(media_pool_import_command(project, add)),
              present, True)
    folder = tmp_path / 'remove'
    folder.mkdir()
    roundtrip(editor, folder, lambda: page.undo_stack.push(media_graph_command(
        project, '移除未使用素材', pool.remove_unused_media)), present, False)


def test_new_video_track(editor, tmp_path):
    page, _ = editor
    command = media_graph_command(page.project, '新建视频轨', pool.create_video_track)
    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(command), lambda d: len(d['video_tracks']), 2)


def test_bgm_audio_lanes(editor, tmp_path):
    page, _ = editor

    def add(working):
        for i in range(2):
            asset = pool.add_media_asset(working, tmp_path / f'bed{i}.wav', duration_ms=2000,
                                         audio_metadata={'has_audio': True}, materialize_audio=False)
            track = pool.create_audio_track(working)
            pool.add_audio_clip(working, track.id, asset.asset_id, timeline_in_ms=500 * i)

    def beds(doc):
        return [clip['timeline_in_ms'] for t in doc['audio_tracks'] if not t.get('linked_video_track_id')
                for clip in t['clips']]

    command = media_graph_command(page.project, '添加背景声音', add)
    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(command), beds, [0, 500])


def test_batch_delete(editor, tmp_path):
    page, core = editor
    chosen = ClipSelection(video_ids={'v0', 'v1'}, audio_ids={'a0', 'a1'})

    def submit():
        assert page.undo_stack.native_delete(chosen)
        assert core.last_receipt['intent'] == 'delete'

    def ids(doc):
        return [[c['id'] for c in doc[k][0]['clips']] for k in ('video_tracks', 'audio_tracks')]

    roundtrip(editor, tmp_path, submit, ids, [['v2'], ['a2']])


def test_pointer_razor(editor, tmp_path):
    page, core = editor
    # This fixture is a controller and timeline, with no video canvas.
    preview_positions = []
    page._sync_multitrack_preview_at = preview_positions.append
    old_order = page.project.studio_state.get('speaker_track_order')
    timeline = page.timeline = WaveformTimeline()
    timeline.resize(1300, 600)
    timeline.thumbnail_requests_enabled = False
    timeline.set_project(page.project)
    assert page.project.studio_state.get('speaker_track_order') == old_order
    timeline.video_clip_razor_requested.connect(page._razor_video_clip_at)
    timeline.set_tool_mode('razor')
    timeline.set_visible_window(0, 12000)

    def submit():
        point = QPoint(round(timeline._time_to_x(2000)), round(timeline._video_track_rect('V1').center().y()))
        QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, point)
        assert core.last_receipt['intent'] == 'split'
        assert preview_positions

    try:
        roundtrip(editor, tmp_path, submit,
                  lambda d: [len(d[k][0]['clips']) for k in ('video_tracks', 'audio_tracks')], [4, 4])
    finally:
        timeline.close()


def test_keyframe(editor, tmp_path):
    page, _ = editor
    page._selected_video_clip = lambda: (page.project.video_tracks[0], page.project.video_tracks[0].clips[0])

    def submit():
        assert video_property_keys.toggle_keys(page, ['opacity'], '不透明度')

    def points(doc):
        effects = doc['video_tracks'][0]['clips'][0]['effects']
        return effects.get(video_property_keys.MOTION, {}).get('opacity')

    roundtrip(editor, tmp_path, submit, points, [[1234, .75, 'linear']])


@pytest.mark.parametrize('master', [False, True], ids=['track', 'project'])
def test_gain(editor, tmp_path, master):
    page, _ = editor
    command = project_gain_command(page.project, -5) if master else gain_command(page.project, 'A1', -5)

    def read(doc):
        state = doc['studio_state']
        return state.get('project_gain_db') if master else state.get('audio_track_gain_db', {}).get('A1')

    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(command), read, -5)


def test_review_candidate(editor, tmp_path):
    page, _ = editor
    command = AdoptReviewCandidateCommand(page.project, 'c0', 'verified', 'fixture')
    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(command), lambda d: d['cues'][0]['text'], 'verified')


def test_lyrics_import(editor, tmp_path):
    from twobyteasr.studio.studio_lyrics_alignment import _import_plan
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand

    page, _ = editor
    request = SimpleNamespace(points=(4000, 4800), lines=('a',), enhance_voice=False)
    word = dict(start_ms=30, end_ms=240, posterior=.9)
    plan = _import_plan(page.project, request, [dict(word, text='a', words=[word])])
    command = ImportSubtitlesCommand(page.project, plan)

    def timings(doc):
        return [(c['start_ms'], c['end_ms']) for c in doc['cues'] if c['id'] == plan.cues[0].id]

    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(command), timings, [(4030, 4240)])


def test_audio_fades(editor, tmp_path):
    from twobyteasr.studio.studio_transition_ui import _push
    from twobyteasr.timeline.studio_transitions import set_transition, KEY

    page, _ = editor
    page._sync_multitrack_preview_at = lambda _: None
    page.timeline.update = lambda: None
    page.timeline.selected_video_clip_id = page.timeline.selected_segment_id = 'v0'

    def mutate(project):
        set_transition(project, 'audio', 'A1', '', 'a0', 'in', 300)
        set_transition(project, 'audio', 'A1', 'a2', '', 'out', 400)

    def fades(doc):
        return sorted((row['edge'], row['duration_ms']) for row in doc['studio_state'].get(KEY, []))

    roundtrip(editor, tmp_path, lambda: _push(page, mutate, '淡入淡出'), fades, [('in', 300), ('out', 400)])


def test_cleanup(editor, tmp_path):
    from twobyteasr.timeline.caption_tidy import prepare_cleanup_command

    page, _ = editor
    command = prepare_cleanup_command(page.project, {'c0': 'A', 'c1': 'B'}, [])
    roundtrip(editor, tmp_path, lambda: page.undo_stack.push(command),
              lambda d: [c['text'] for c in d['cues'][:2]], ['A', 'B'])


def test_bunny_subtitle_replacement(editor, monkeypatch, tmp_path):
    from twobyteasr.app import bunny_subtitle_tools

    page, _ = editor
    monkeypatch.setattr(bunny_subtitle_tools, '_studio', lambda _: page)
    page.timeline.locked_speakers = set()
    page._changed = lambda: None

    def submit():
        bunny_subtitle_tools._replace_text(None, dict(number=1, find='Line', replace='Revised'))

    def text(doc):
        return [c['text'] for c in doc['cues'][:2]]

    roundtrip(editor, tmp_path, submit, text, ['Revised 0', 'Line 1'])
