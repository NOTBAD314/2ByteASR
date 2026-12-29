"""The index of captions shown together says nothing about a caption that is alone: it keeps its place anyway."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style import collision_layout as layout
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.caption_style.continuity_layout import continuity_components
from twobyteasr.subtitle_rules.display_continuity import layout_cues


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def project():
    cues = [StudioCue(f'c{n}', n * 5000, n * 5000 + (6200 if n in (4, 5, 11) else 1500), f'line {n}', style_id='s')
            for n in range(40)]
    project = SubtitleProject(media=StudioMedia('film.mp4', duration_ms=300_000), styles=[SubtitleStyle('s', 'Style')], cues=cues)
    state_for(project)
    return project


def test_only_groups_of_two_or_more_are_kept(project):
    revision = StudioRevisionStore(project).render
    groups = {tuple(cue.id for cue in group) for group in continuity_components(layout_cues(project, project.cues))}
    shared = {group for group in groups if len(group) > 1}
    assert shared == {('c4', 'c5', 'c6'), ('c11', 'c12')}
    for index in (layout._detached_component_index(revision), layout.prepare_component_index(project, revision)):
        assert {tuple(cue.id for cue in group) for group in index.values()} == shared
        assert set(index) == {'c4', 'c5', 'c6', 'c11', 'c12'}


def test_every_caption_lies_where_it_lay_with_an_entry_for_each(project):
    revision = StudioRevisionStore(project).render
    whole = {cue.id: group for group in continuity_components(layout_cues(project, project.cues)) for cue in group}
    assert len(whole) == len(project.cues)

    def places(index):
        project._prepared_collision_components = layout.component_index_key(project, revision), index
        view = layout.ProjectCollisionLayout()
        found = {}
        for cue in project.cues:
            answer = view.for_cues(project, [cue], revision)
            found[cue.id] = answer.offsets, answer.warnings, answer.ready
        return found
    short, long = places(layout._detached_component_index(revision)), places(whole)
    assert short == long
    assert any(offsets[key] for key, (offsets, *_) in short.items())
