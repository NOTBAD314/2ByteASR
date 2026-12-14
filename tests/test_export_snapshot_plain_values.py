"""Subtitle export after edits whose recorded values are str/int/dict subclasses.

2026-12-13 (user report): 「ValueError: unmarshallable object」 in SubtitleSnapshot.capture. A
grouped edit (undo macro) labelled with tr(...) - editing a caption and its translation in the
list, for example - put a TranslatedText into the edit history, and marshal refuses str
subclasses. The project still saved (JSON takes them), so only export failed, every time.
"""
from collections import OrderedDict
from enum import Enum, IntFlag

import pytest
from PySide6.QtWidgets import QApplication

from tests.layer_parity import SIZE, write_movie
from tests.studio_layers import opened


def test_grouped_edit_with_translated_label_keeps_export_working(tmp_path, monkeypatch):
    from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
    from twobyteasr.i18n import tr
    from twobyteasr.projects.document_read import read_cues, read_value
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline.timeline_cue_gesture import CueInterval
    movie = write_movie(tmp_path/'film.mkv', frames=50)
    cues = [StudioCue(f'c{i}', 200+i*800, 980+i*800, f'字幕{i}', speaker_id='S00' if i % 2 else 'S01') for i in range(4)]
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 4000, 'macro', width=SIZE[0], height=SIZE[1]),
                              cues=cues, speakers=[StudioSpeaker('S00', '甲'), StudioSpeaker('S01', '乙')])
    project.validate()
    with opened(save_project(project, tmp_path/'macro.2byteproj'), monkeypatch) as page:
        rows = {row.id: row for row in read_cues(page.project)}
        page.undo_stack.beginMacro(tr('编辑字幕与译文'))
        page.cue_controller.commit_timeline_edit({'c1': CueInterval(rows['c1'].start_ms, rows['c1'].end_ms, 'S01')})
        page.undo_stack.endMacro()
        QApplication.processEvents()
        labels = [node['label'] for node in read_value(page.project, 'studio_state', 'editor_branch_journal_v1')['nodes'].values()]
        assert labels == ['编辑字幕与译文'] and type(labels[0]) is str
        snapshot = SubtitleSnapshot.capture(page.project)
        assert [cue.speaker_id for cue in snapshot.materialize().cues if cue.id == 'c1'] == ['S01']


class Mode(str, Enum):
    WIDE = 'wide'


class Flag(IntFlag):
    ON = 4


def _project(**state):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    project = SubtitleProject(StudioMedia('', duration_ms=2000), cues=[StudioCue('cue', 0, 1000, '字幕')])
    project.validate()
    project.studio_state.update(state)
    return project


def test_snapshot_writes_subclass_values_as_the_save_does():
    from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
    from twobyteasr.i18n import tr
    project = _project(scratch=OrderedDict(label=tr('编辑字幕与译文'), mode=Mode.WIDE, flag=Flag.ON, rows=[tr('音轨')]))
    state = SubtitleSnapshot.capture(project).materialize().studio_state['scratch']
    assert state == {'label': '编辑字幕与译文', 'mode': 'wide', 'flag': 4, 'rows': ['音轨']}
    assert type(state) is dict and {type(state[key]) for key in ('label', 'mode', 'flag')} == {str, int}
    assert type(state['rows'][0]) is str


def test_snapshot_names_where_a_value_is_not_data():
    from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
    project = _project(scratch={'owner': object()})
    with pytest.raises(TypeError, match=r'studio_state\.scratch\.owner.*object'):
        SubtitleSnapshot.capture(project)
