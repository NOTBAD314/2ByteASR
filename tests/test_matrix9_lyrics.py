"""Non-file lyrics and file-backed ASS tracks can share an import plan."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace

import pytest

from tests.test_native_clip_gestures import editor
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.subtitle_import import prepare_import
from twobyteasr.projects.unified_document import verify_export
from twobyteasr.studio.studio_lyrics_alignment import _import_plan
from twobyteasr.studio.subtitle_import_ass import bind_ass_placement
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand


def test_local_timings_do_not_bypass_ass_verification(tmp_path):
    project = SubtitleProject(StudioMedia("", duration_ms=8000))
    project.validate()
    request = SimpleNamespace(points=(3000, 4000), lines=("a",), enhance_voice=False)
    row = dict(start_ms=10, end_ms=190, posterior=.8)
    plan = _import_plan(project, request, [dict(row, text="a", words=[row])])
    path = tmp_path / 'position.ass'
    path.write_text("[Script Info]\nPlayResX: 1920\nPlayResY: 1080\n[Events]\n"
                    r"Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{\pos(250,450)}b",
                    encoding='utf8')
    plan.instances['file'] = dict(path=str(path), sha256=sha256(path.read_bytes()).hexdigest())
    plan.cue_sources['b'] = dict(instance_id='file', file_number=5)
    plan.cues.append(StudioCue('b', 0, 1000, 'b'))

    bind_ass_placement(project, plan)
    lyric, caption = plan.cues
    assert lyric.transform == {'subtitle_role': 'lyrics'}
    assert (lyric.start_ms, lyric.end_ms) == (3010, 3190)
    assert (caption.transform['position_x'], caption.transform['position_y']) == (250, 450)
    path.write_text('changed', encoding='utf8')
    with pytest.raises(ValueError, match='已在预览后改变'):
        bind_ass_placement(project, plan)


def test_import_and_replace_register_speaker_names_on_the_same_rust_edge(editor, tmp_path):
    page, core = editor
    project, stack = page.project, page.undo_stack

    def checked_names():
        names = core._send('studio_snapshot')['generation_metadata']['speaker_names']
        assert project.generation_metadata['speaker_names'] == names
        verify_export(project)
        return names['entries']

    original = checked_names()
    path = tmp_path / 'S00zh.srt'
    path.write_text('1\n00:00:01,000 --> 00:00:02,000\nfirst\n', encoding='utf8')
    plan = prepare_import(project, [path])
    speaker, = plan.speakers
    stack.push(ImportSubtitlesCommand(project, plan))
    added = checked_names()
    assert added.keys() == original.keys() | {speaker.id}
    assert all(added[k] == v for k, v in original.items())
    assert added[speaker.id]['name'] == speaker.name

    second = tmp_path / 'S01it.srt'
    second.write_text('1\n00:00:02,000 --> 00:00:03,000\nsecond\n', encoding='utf8')
    replacement = prepare_import(project, [second], replace_track_id=speaker.id)
    stack.push(ImportSubtitlesCommand(project, replacement))
    renamed = deepcopy(added)
    renamed[speaker.id]['name'] = replacement.replacement_name
    assert added != renamed
    assert checked_names() == renamed
    for names in (added, original):
        stack.undo()
        assert checked_names() == names
    for names in (added, renamed):
        stack.redo()
        assert checked_names() == names


def test_local_undo_keeps_other_speaker_records(tmp_path):
    project = SubtitleProject(StudioMedia("", duration_ms=8000), speakers=[StudioSpeaker('S00', '主持')])
    project.validate()
    path = tmp_path / 'S01zh.srt'
    path.write_text('1\n00:00:01,000 --> 00:00:02,000\nfirst\n', encoding='utf8')
    command = ImportSubtitlesCommand(project, prepare_import(project, [path]))
    command.redo()
    entries = project.generation_metadata['speaker_names']['entries']
    assert len(entries) == 2
    entries['S00']['note'] = 'preserved'
    command.undo()
    remaining = project.generation_metadata['speaker_names']['entries']
    assert set(remaining) == {'S00'} and remaining['S00']['note'] == 'preserved'
