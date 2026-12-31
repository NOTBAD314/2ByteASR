"""What is pinned after a published step and a quiet one is the film as it stands (QA F82, 2026-12-26)."""
from marshal import loads
from types import SimpleNamespace

from tests import translation_layers as walk
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.save_ownership import SaveOwner


def owner_of(project):
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    owner = SaveOwner()
    owner.studio_bound = True
    store = StudioRevisionStore(project)
    owner.publish(store._persistence)
    owner.exposed.update(('video_tracks', 'edit_sequence'))
    return owner


def test_a_state_seen_before_the_publish_is_pinned_again(tmp_path):
    project = load_project(walk.film(tmp_path, {f'c{n}': f'line {n}' for n in range(4)}))
    owner = owner_of(project)
    hidden = lambda: loads(owner.pin(project).video_tracks.data)[0]['enabled'] is False
    project.video_tracks[0].enabled = False
    assert hidden()
    project.video_tracks[0].enabled = True                  # the jump: its step publishes the film
    from twobyteasr.projects.studio_runtime_state import MEDIA_DOMAINS
    root = SimpleNamespace(tree=owner.snapshot.cues, render_state=lambda: owner.snapshot.studio_state)
    owner.committed_clip(project, SimpleNamespace(retained_razor=False, action_id='jump', caption_revision=root, revision=2,
                                                  affected_sequence_ids=('V1',), local_caption_state=False, dirty=MEDIA_DOMAINS))
    assert loads(owner.snapshot.video_tracks.data)[0]['enabled'] is True       # looking through ``pin`` would refresh what it remembers
    project.video_tracks[0].enabled = False                 # the eye again: only marked as touched
    assert hidden(), 'the pinned film is the one before the last step'
