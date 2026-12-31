import pytest
from tests.test_unified_native_lifecycle import shell
from twobyteasr.projects.unified_document import verify_export,bind,release
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project,save_project_revision
from twobyteasr.media.danmaku_binding import DanmakuDiscovery,primary_source,normalized_source,binding_of
from twobyteasr.studio.danmaku_transaction import submit
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def test_review_display_is_not_a_background_edit(shell):
    from types import SimpleNamespace
    from twobyteasr.subtitle_rules.segmentation_review import update_records, RECORDS
    page,core=shell
    p=page.project
    row=SimpleNamespace(issue_id='x',input_version='first',disposition='actionable',cue_ids=('c0',),
                        start_ms=100,end_ms=200,detection_reason='manual review')
    before=core.client.request('studio_snapshot')
    update_records(p,[row])
    assert core.observed_segmentation['x']['status']=='actionable'
    assert RECORDS not in p.studio_state
    assert core.client.request('studio_snapshot')==before
    verify_export(p)
    update_records(p,[])
    assert core.observed_segmentation['x']['status']=='not_reproduced'
    from twobyteasr.subtitle_rules import current_issues as issues
    prepared=dict(version=issues.ISSUE_RULE_VERSION,project_id=p.project_id,
                  policy=issues.issue_policy_version(p),decisions=issues._decision_version(p),
                  view=None,parts=(),rows={},translations={},segmentation={'other':{'status':'handled'}})
    assert issues.adopt_issue_cache(p,None,prepared)
    assert 'other' in core.observed_segmentation and RECORDS not in p.studio_state
    verify_export(p)


def test_display_checklist_commits_only_a_user_decision(shell):
    from twobyteasr.studio.studio_finish_flow import _record_checklist_action
    from twobyteasr.projects.mission_plan import build_mission_plan
    page,core=shell
    p=page.project
    plan=build_mission_plan(term_candidates=[{'from':'typo','to':'term','count':2}])
    page._displayed_mission=(id(p),plan)
    item=plan.station('terms').items[0]
    verify_export(p)
    _record_checklist_action(page,p,None,item)
    assert core.head!='root' and not item.done
    assert core.client.request('studio_snapshot')['studio_state']['mission_plan']['stations'][0]['items'][0]['done']
    verify_export(p)
    page.undo_stack.undo()
    assert 'mission_plan' not in p.studio_state
    verify_export(p)
    page.undo_stack.redo()
    verify_export(p)


@pytest.mark.parametrize('status',['none','ambiguous','invalid'])
def test_no_match_does_not_pollute_document(shell,status):
    page,core=shell
    before=core.client.request('studio_snapshot')
    p=page.project
    assert submit(page,DanmakuDiscovery(normalized_source(primary_source(p)),status))
    assert not page.undo_stack.count() and not binding_of(p)
    verify_export(p)
    assert core.client.request('studio_snapshot')==before


@pytest.mark.parametrize('status',['manual','automatic'])
def test_real_binding_commits_reference_and_metadata(shell,tmp_path,status):
    page,core=shell
    p=page.project
    xml=tmp_path/'track.xml'
    xml.write_bytes(b'<i/>')
    discovery=DanmakuDiscovery(normalized_source(primary_source(p)),status,path=str(xml),count=3)
    assert submit(page,discovery)
    assert page.undo_stack.count()==1
    assert sequence_of(p).danmaku_path==str(xml)
    assert core.client.request('studio_snapshot')['edit_sequence']['danmaku_path']==str(xml)
    verify_export(p)
    submit(page,None)
    assert sequence_of(p).danmaku_path==''
    verify_export(p)
    page.undo_stack.undo()
    assert sequence_of(p).danmaku_path==str(xml)
    verify_export(p)
    page.undo_stack.undo()
    verify_export(p)
    assert core.head=='root' and not binding_of(p)
    page.undo_stack.redo()
    verify_export(p)
    path,_=save_project_revision(capture_manual_save(page,p,10),tmp_path/'xml.2byteproj',compact=True)
    other=load_project(path,apply_annotations=False)
    bind_studio_reader(other)
    try:
        assert bind(other).head==core.head
        verify_export(other)
    finally:
        release(other)
