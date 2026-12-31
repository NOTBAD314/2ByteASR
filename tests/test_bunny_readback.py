"""Offline Studio read-back and stack identity, not model acceptance."""
from types import SimpleNamespace
from PySide6.QtWidgets import QWidget
from twobyteasr.app import bunny_tools as bt, bunny_mcp, bunny_permissions
from twobyteasr.caption_style.style_resolution import resolve_cue_visual
from .test_bunny_tools import app, studio


def differences(a,b,path=''):
    if a==b:
        return []
    if isinstance(a,dict) and isinstance(b,dict):
        return [entry for key in set(a)|set(b) for entry in differences(a.get(key),b.get(key),path+'/'+key)]
    if isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
        return [entry for i in range(len(a)) for entry in differences(a[i],b[i],path+'/'+str(i))]
    return [(path,str(a)[:60],str(b)[:60])]


def said(project):
    """The project without its list of steps (steps taken back stay in it, to be done again) and the look at the film."""
    from twobyteasr.projects.project_fields import formal_media
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
    value = project.to_dict()
    value['media_pool'] = [formal_media(row) for row in value['media_pool']]
    steps = value['studio_state'].pop(EDIT_JOURNAL_KEY, None) or {'head': 'root'}
    return dict(value, at=steps['head'])


def looked_for_comments(page):
    """The search for the comments of the film ended; finding none is not an edit of the project."""
    return 'media_xml_match' in page.project.studio_state or hasattr(page.project, '_xml_observation')


def test_mixed(app, studio, monkeypatch):
    page, _, _ = studio
    window = QWidget()
    window.built_page = lambda name: page if name == 'studio' else None
    monkeypatch.setattr(bunny_permissions,'load',lambda: dict(bunny_permissions.DEFAULTS,level='auto'))
    records = []
    token = bunny_mcp._chat.set(SimpleNamespace(_generation=1,_hands_record=lambda record, line: records.append(record)))
    try:
        bridge = bunny_mcp._bridge(window)
        bridge._page()
        before = said(page.project)
        shifted = bt.run_turn(window, [('shift_timing',dict(number=3,ms=300))])
        assert '6300' in shifted.receipts[0], shifted.receipts
        records.extend(shifted.undo)
        bunny_mcp.dispatch(window,'apply_chapters',dict(project_id=page.project.project_id,
                           revision=bridge.revision,chapters=[dict(start_ms=0,title='第一章')]))
        edit = bt.run_turn(window,[('edit_cue',dict(number=3,speaker='派蒙'))])
        assert '成功' in edit.receipts[0],edit.receipts
        records.extend(edit.undo)
        assert page.project.cues[2].speaker_id != 'S01'
        assert all(c.speaker_id == 'S01' for c in page.project.cues if c.id != 'c2')
        assert bt.undo_records(records) == (3,'')
        after = said(page.project)
        assert not differences(before, after), repr(differences(before,after)[:12])
    finally:
        bunny_mcp._chat.reset(token)
        bridge.stop()
        window.close()


def test_cue_fields_and_targets(app, studio):
    page, window, _ = studio
    before = said(page.project)
    result = bt.run_turn(window,[
        ('edit_cue',dict(number=3,speaker='派蒙',text='你好')),
        ('edit_cue',dict(number=4,speaker='派蒙')),
        ('apply_style',dict(speaker='派蒙',fill_color='#1769ff',font_size=68)),
        ('apply_style',dict(number=5,font_size=64))])
    assert all('成功' in line for line in result.receipts),result.receipts
    assert page.project.cues[2].text == '你好'
    for i,c in enumerate(page.project.cues,1):
        style = resolve_cue_visual(page.project,c).style
        assert (style.primary_color=='#1769FF') == (i in (3,4))
        assert (style.font_size == 64) == (i==5)
    assert bt.undo_records(result.undo) == (4,'')
    after = said(page.project)
    assert not differences(before, after), repr(differences(before,after)[:12])


def test_mistargets(app, studio, monkeypatch):
    page, window, _ = studio
    page._empty_playback_state = False
    original = page.video.controller
    page.video.controller = object()
    page._seek = lambda *_: None
    result = bt.run_turn(window,[
        ('apply_style',dict(scope='all',speaker='主播',font_size=70)),
        ('apply_style',dict(scope='all',number=3,font_size=70)),
        ('shift_timing',dict(scope='all',number=2,ms=300)),
        ('edit_cue',dict(number=2.8,text='失误')),
        ('seek',dict(time='0:45'))])
    page.video.controller = original
    assert not result.undo and all('没做成' in line for line in result.receipts),result.receipts
    assert '未核实' in result.receipts[-1]


def test_prior_branch_and_redo(app, studio):
    from twobyteasr.projects.project_range import set_range, range_points
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
    page,window,_ = studio
    stack = page.undo_stack
    set_range(page.project,1000,5000,stack)
    set_range(page.project,1000,8000,stack)
    stack.undo()
    before = said(page.project)
    old_ids = set(page.project.to_dict()['studio_state'][EDIT_JOURNAL_KEY]['nodes'])
    result = bt.run_turn(window,[('shift_timing',dict(number=3,ms=200))])
    assert bt.undo_records(result.undo) == (1,'')
    assert said(page.project) == before
    assert stack.canRedo()
    assert old_ids < set(stack.graph['nodes'])
    stack.redo()
    assert page.project.cues[2].start_ms == 6200
    assert range_points(page.project) == (1000,5000)
    stack.undo()
    set_range(page.project,2000,9000,stack)
    assert old_ids < set(page.project.to_dict()['studio_state'][EDIT_JOURNAL_KEY]['nodes'])


def test_real_save_then_exact_undo(app,studio):
    from .test_bunny_tools import _until
    from twobyteasr.app.bunny_readback import bind_save_undo
    page,window,_ = studio
    assert _until(app,lambda: looked_for_comments(page),5)
    before = said(page.project)
    edits = bt.run_turn(window,[('shift_timing',dict(number=3,ms=300)),('edit_cue',dict(number=3,speaker='派蒙'))])
    assert len(edits.undo) == 2
    bt.run_turn(window,[('save_project',{})],confirmed=True)
    receipt = page._bunny_formal_save
    assert _until(app, lambda: receipt['state'] != 'pending', 10) and receipt['state']=='saved'
    version = page.project._studio_disk_version
    saved = page.session.project_path.read_bytes()
    bind_save_undo(page,receipt,edits.undo)
    assert bt.undo_records(edits.undo)==(2,'')
    restored = said(page.project)
    assert before == restored, differences(before,restored)[:10]
    assert page.session.project_path.read_bytes()==saved and page.project._studio_disk_version==version
    assert not page.undo_stack.isClean() and page.undo_stack.canRedo()


def test_background_stops_before_paid(monkeypatch):
    called=[]
    worker = SimpleNamespace(isInterruptionRequested=lambda:bool(called))
    monkeypatch.setattr(bunny_permissions,'load',lambda:dict(bunny_permissions.DEFAULTS,level='auto',allow_paid=True))
    for name in ('first','paid'):
        monkeypatch.setitem(bt.TOOLS,name,bt.Tool(name,'{}',name,lambda *_,n=name:called.append(n),paid=name=='paid'))
    bt.run_background([('first',{}),('paid',{})],worker=worker)
    assert called == ['first']


def test_keep_newer_view_on_undo(app,studio):
    from .test_bunny_tools import _until
    from twobyteasr.app.bunny_readback import bind_save_undo
    page,window,_ = studio
    assert _until(app,lambda: looked_for_comments(page),5)
    edits = bt.run_turn(window,[('shift_timing',dict(number=3,ms=300))])
    bt.run_turn(window,[('save_project',{})],confirmed=True)
    receipt = page._bunny_formal_save
    assert _until(app, lambda: receipt['state'] != 'pending', 10) and receipt['state']=='saved'
    bind_save_undo(page,receipt,edits.undo)
    page.project.studio_state['zoom'] = 2.25
    assert bt.undo_records(edits.undo) == (1,'')
    assert page.project.studio_state['zoom'] == 2.25
