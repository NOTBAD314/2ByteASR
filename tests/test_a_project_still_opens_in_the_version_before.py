"""A project that uses nothing new opens in the versions before.

Every reader builds ``SubtitleStyle(**item)``, so one unknown key refuses the whole file. 1.3.2 added
``latin_font_family`` and wrote it into every style, also when no English font was chosen: 1.3.1 and all
earlier versions refused each project saved since.
"""
import copy
import json
import os
from dataclasses import asdict

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import head, workspace
from twobyteasr.caption_style.scoped_preset import preset_command
from twobyteasr.caption_style.style_field_patch import style_fields_command
from twobyteasr.caption_style.style_presets import BUILTIN_PRESETS
from twobyteasr.projects import studio_project as projects
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, load_project, save_autosave,
    save_autosave_revision, save_project, save_project_revision)
from twobyteasr.projects.studio_revisions import StudioRevisionStore

# The fields version 1.3.1 knows, record by record. A field added later belongs in a file only when it is used.
KNOWN_TO_1_3_1 = {key: set(names.split()) for key, names in {
    'media': '''
        path display_name duration_ms fingerprint width height''',
    'media_pool': '''
        asset_id canonical_source display_name fingerprint duration_ms video_metadata audio_metadata
        proxy_identity offline relink_state''',
    'video_tracks': '''
        id name clips enabled muted soloed locked z_index kind''',
    'video_clips': '''
        id asset_id source_in_ms source_out_ms timeline_in_ms timeline_out_ms playback_rate enabled
        audio_enabled transform effects''',
    'transform': '''
        position_x position_y scale_x scale_y rotation opacity anchor_x anchor_y fit_mode''',
    'audio_tracks': '''
        id name clips enabled muted soloed locked z_index linked_video_track_id kind stream_ordinal''',
    'audio_clips': '''
        id asset_id source_in_ms source_out_ms timeline_in_ms timeline_out_ms stream_index linked_video_clip_id
        link_group_id enabled playback_rate gain_db''',
    'av_track_groups': '''
        id video_track_id audio_track_id linked''',
    'cues': '''
        id start_ms end_ms text speaker_id style_id base_preset_id effect_id original_text evidence_refs
        raw_ass_override appearance_override appearance_generation transform''',
    'speakers': '''
        id name style_id color hidden is_host name_color name_font name_bold''',
    'styles': '''
        id name font_family font_size primary_color outline_color outline_width outline2_color outline2_width
        shadow bold italic underline back_color border_style spacing alignment margin_l margin_r margin_v
        position_x position_y scale_x scale_y font_style_name font_weight font_file font_face_index''',
}.items()}


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def recording(*styles):
    project = SubtitleProject(
        media=StudioMedia(path='C:/film.mp4', duration_ms=9000),
        cues=[StudioCue('a', 0, 1000, '第一句', speaker_id='S01'), StudioCue('b', 1500, 3000, '第二句')],
        speakers=[StudioSpeaker('S01', '甲'), StudioSpeaker('S00', '乙')])
    project.styles.extend(styles)
    project.validate()
    return project


def by_the_save_button(project, folder, **options):
    revision = StudioRevisionStore(project).refresh_persistence(1)
    return save_project_revision(revision, folder / 'saved.2byteproj', **options)[0]


WRITERS = {
    'project': lambda project, folder: save_project(project, folder / 'saved.2byteproj'),
    'owned project': lambda project, folder: save_project(copy.deepcopy(project), folder / 'saved.2byteproj', owned=True),
    'save button': by_the_save_button,
    'save button, compact': lambda project, folder: by_the_save_button(project, folder, compact=True),
    'recovery file': lambda project, folder: save_autosave(project, folder / 'saved.2byteproj', folder),
    'recovery file of the editor': lambda project, folder: save_autosave_revision(
        StudioRevisionStore(project).refresh_persistence(1), folder / 'saved.2byteproj', folder)[0],
}


def written(path):
    return json.loads(path.read_text(encoding='utf-8'))


def unknown(payload):
    """``{record: keys}`` that version 1.3.1 refuses."""
    records = [('media', payload['media'])]
    records += [(key, row) for key in ('media_pool', 'av_track_groups', 'cues', 'speakers', 'styles') for row in payload[key]]
    for lane in payload['video_tracks']:
        records.append(('video_tracks', lane))
        for clip in lane['clips']:
            records += [('video_clips', clip), ('transform', clip['transform'])]
    for lane in payload['audio_tracks']:
        records.append(('audio_tracks', lane))
        records += [('audio_clips', clip) for clip in lane['clips']]
    assert {'media', 'media_pool', 'cues', 'speakers', 'styles', 'video_tracks', 'video_clips'} <= {key for key, _ in records}
    result = {}
    for key, row in records:
        if set(row) - KNOWN_TO_1_3_1[key]:
            result.setdefault(key, set()).update(set(row) - KNOWN_TO_1_3_1[key])
    return result


@pytest.mark.parametrize('writer', WRITERS)
def test_every_way_of_saving_writes_what_the_version_before_knows(writer, tmp_path):
    path = WRITERS[writer](recording(SubtitleStyle('mine', '我的样式', font_family='Arial')), tmp_path)
    assert unknown(written(path)) == {}
    assert [style.id for style in load_project(path).styles][-1] == 'mine'


@pytest.mark.parametrize('writer', WRITERS)
def test_a_chosen_english_font_is_kept(writer, tmp_path):
    path = WRITERS[writer](recording(SubtitleStyle('plain', '普通'), SubtitleStyle('mine', '我的样式', latin_font_family='Georgia')),
                           tmp_path)
    assert {style['id']: style.get('latin_font_family') for style in written(path)['styles']}['plain'] is None
    assert {style.id: style.latin_font_family for style in load_project(path).styles} == {
        'default': '', 'plain': '', 'mine': 'Georgia'}


def test_the_copies_of_one_project_agree():
    """Else the recovery file looks changed next to the project it was made from."""
    for styles in ((), (SubtitleStyle('mine', '我的样式', latin_font_family='Georgia'),)):
        project = recording(*styles)
        expected = project.to_dict()['styles']
        assert StudioRevisionStore(project).refresh_persistence(1).to_payload()['styles'] == expected
        assert projects._private_project_payload(project)['styles'] == expected
        assert projects.detached_snapshot_payload(copy.deepcopy(project))['styles'] == expected


def saved_by_1_3_3(path):
    payload = written(path)
    for style in payload['styles']:
        style.setdefault('latin_font_family', '')
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    return path


def test_a_project_of_1_3_3_opens_and_the_next_save_repairs_it(tmp_path):
    path = saved_by_1_3_3(save_project(recording(), tmp_path / 'saved.2byteproj'))
    assert unknown(written(path)) == {'styles': {'latin_font_family'}}
    assert unknown(written(save_project(load_project(path), path))) == {}


@pytest.mark.parametrize('before', [False, True], ids=['saved now', 'saved by 1.3.3'])
def test_style_steps_can_be_undone_after_opening_again(before, tmp_path):
    """The history remembers whole styles; it has to match the styles read back from the file."""
    def look(project):
        payload = project.to_dict()
        return ([dict(style) for style in payload['styles']], payload['style_recipes'],
                [(cue['style_id'], cue['appearance_override']) for cue in payload['cues']])

    path = save_project(recording(), tmp_path / 'saved.2byteproj')
    project = load_project(path)
    page, stack = workspace(project)
    seen = [(head(project), look(project))]
    for command in (lambda: preset_command(project, ['a'], asdict(list(BUILTIN_PRESETS.values())[3]), layer='original'),
                    lambda: style_fields_command(project, ['b'], {'font_size': 44.0}),
                    lambda: style_fields_command(project, ['b'], {'latin_font_family': 'Georgia'}),
                    lambda: style_fields_command(project, ['b'], {'latin_font_family': ''})):
        stack.push(command())
        seen.append((head(project), look(project)))
    save_project_revision(page._revision_store.refresh_persistence(1), path, compact=True)
    if before:
        saved_by_1_3_3(path)
    again = load_project(path)
    page, stack = workspace(again)
    assert (head(again), look(again)) == seen[-1]
    for step, expected in [*reversed(seen[:-1]), *seen[1:], seen[0], seen[-1]]:
        assert stack.checkout(step) and look(again) == expected
