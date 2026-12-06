from dataclasses import replace
import pickle
from types import SimpleNamespace

from twobyteasr.projects.persistence_queue import same_content
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project, load_project
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


def opened(tmp_path):
    source = SubtitleProject(StudioMedia('a.mp4', duration_ms=100000),
        cues=[StudioCue(str(i),i*1000,i*1000+800,str(i)) for i in range(100)])
    source.render_settings['_cue_domain'] = 'timeline'
    source.validate()
    source.video_tracks[0].locked = False
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    sequence_of(source).video_track_locked = False
    source.generation_metadata['opaque'] = {'history':['first']}
    return load_project(save_project(source,tmp_path/'source.2byteproj'))


def test_pinned_capture_and_mutable_loan(tmp_path):
    p = opened(tmp_path)
    runtime = state_for(p)
    store = StudioRevisionStore(p)
    runtime.subscribe(store.consume)
    page = SimpleNamespace(_revision_store=store)
    before = capture_manual_save(page,p,0)
    cmd = ripple_ranges_command(p,[(10000,20000)])
    cmd.redo()
    saved = capture_manual_save(page,p,1)
    assert saved.content_token is not None and saved.cues is cmd.caption_roots[1].tree
    assert len(before.cues) == 100 and len(saved.cues) == 90
    assert same_content(saved, replace(saved, generation=5))
    assert not same_content(saved, replace(saved, report_path='different'))
    assert pickle.loads(pickle.dumps(saved)).to_payload() == saved.to_payload()
    alias = p.generation_metadata['opaque']['history']
    alias.append('second')
    later = capture_manual_save(page,p,1)
    assert later.content_token is None
    alias.append('third')
    assert saved.to_payload()['generation_metadata']['opaque']['history'] == ['first']
    assert later.to_payload()['generation_metadata']['opaque']['history'] == ['first','second']
    cmd.undo()
    assert p.generation_metadata['opaque']['history'] == ['first','second','third']


def test_existing_legacy_alias_before_store_never_qualifies(tmp_path):
    p = opened(tmp_path)
    row = p.cues[0]
    store = StudioRevisionStore(p)
    page = SimpleNamespace(_revision_store=store)
    first = capture_manual_save(page,p,0)
    row.text = 'changed by importer'
    assert first.content_token is None
    assert capture_manual_save(page,p,0).cues[0].text == row.text
    ripple_ranges_command(p, [(20000,30000)]).redo()
    row.text = 'still editable before the cut'
    assert capture_manual_save(page,p,1).cues[0].text == row.text


def test_managed_add_delete_merge_match_legacy_after_undo_and_wire_transfer(tmp_path):
    from twobyteasr.timeline.studio_commands import add_cue_command, delete_cues_command, merge_cues_command
    from twobyteasr.timeline.managed_caption_splice import ManagedSplice

    actions = (lambda p: add_cue_command(p, StudioCue('new', 850, 950, '插入')),
               lambda p: delete_cues_command(p, ('1','3')),
               lambda p: merge_cues_command(p, ('2','3')))
    for action in actions:
        project = opened(tmp_path)
        runtime = state_for(project)
        store = StudioRevisionStore(project)
        runtime.subscribe(store.consume)
        owner = vars(project)['_formal_owner']
        owner.studio_bound = True
        before = vars(project)['_caption_revision']
        command = action(project)
        assert isinstance(command, ManagedSplice)
        command.redo()
        after = vars(project)['_caption_revision']
        transferred = pickle.loads(pickle.dumps(after))
        reference = opened(tmp_path)
        reference.cues  # A legacy importer holds an editable loan.
        action(reference).redo()
        assert transferred.field('cues') == reference.cues
        assert transferred.field('studio_state') == reference.studio_state
        command.undo()
        assert vars(project)['_caption_revision'] is before
        command.redo()
        assert vars(project)['_caption_revision'] is after and not owner.legacy
