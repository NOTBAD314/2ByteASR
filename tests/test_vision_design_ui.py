"""Isolated UI and storage checks for reference images and the independent reviewer."""
import copy
import hashlib
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from tests.test_candidate_generation_stage import window


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def sample():
    return {'models':dict(ai_service='deepseek',provider_profiles={
        'deepseek':{'model':'deepseek-flash'},'openai':{'model':'gpt-4o-mini'}})}


def ready(settings):
    return dict(enabled=settings.get('models',{}).get('ai_design_vision_mode')!='off',available=True,
                service='deepseek',model='deepseek-flash',message='已配置',target='a'*64)


def test_save_and_reload_allow_empty_model_never_reference_paths(app, tmp_path, monkeypatch):
    """2026-12-23: the group is saved by 应用设置, and saving the AI service dialog leaves it as it is."""
    from types import SimpleNamespace
    from twobyteasr.storage import settings
    from twobyteasr.app import application_settings, ui, vision_settings_ui
    import subtitle_core as legacy
    monkeypatch.setattr(settings,'stable_settings_root',lambda:tmp_path)
    monkeypatch.setattr(ui,'read_api_key',lambda *args:('','未设置'))
    monkeypatch.setattr(legacy,'get_dashscope_api_key',lambda:'')
    monkeypatch.setattr(legacy,'RUNTIME_SETTINGS',copy.deepcopy(settings.DEFAULT_SETTINGS))
    endpoint=dict(service='deepseek',transport='openai_compatible',provider='deepseek',
                  model='deepseek-flash',base_url='https://api.deepseek.com/v1',protocol='auto',key='')
    assert settings.DEFAULT_SETTINGS['models']['ai_design_vision_mode']=='auto'
    for mode,service,model in [('on','openai','test-visual'),('off','auto',''),('auto','custom','我的 视觉模型')]:
        values=dict(ai_design_vision_mode=mode,ai_design_vision_service=service,ai_design_vision_model=model)
        editor=vision_settings_ui.VisionSettings()
        editor.load(dict(models=dict(legacy.RUNTIME_SETTINGS['models'],**values)))
        assert editor.values()==values                    # what was saved before the move reads the same
        application_settings._store_vision_choice(SimpleNamespace(vision_settings=editor),legacy.RUNTIME_SETTINGS)
        settings.save_runtime_settings(legacy.RUNTIME_SETTINGS)
        ui.persist_ai_configuration(legacy,endpoint,endpoint,unified=True,share_key=False,require_ready=False)
        saved,path,_=settings.load_runtime_settings()
        assert all(saved['models'][k]==v for k,v in values.items())
        assert 'ai_design_reference_images' not in saved['models']
        assert saved['models']['polish_model']=='deepseek-flash'
        again=vision_settings_ui.VisionSettings()
        again.load(saved)
        assert again.values()==values


def test_the_advanced_page_saves_and_cancels_it(app,monkeypatch):
    """The real 应用设置 entry: 取消 stores nothing, 保存 stores the three fields, reopening shows them."""
    from PySide6.QtWidgets import QMessageBox, QWidget
    from twobyteasr.app import application_settings
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    from twobyteasr.storage import settings
    stored=lambda:{k:v for k,v in settings.load_runtime_settings()[0]['models'].items() if k.startswith('ai_design_vision')}
    held=settings.load_runtime_settings()[0]              # only services that were set up once are offered
    held['models']['provider_profiles']={'custom':{'model':'m','base_url':'https://relay.example/v1'}}
    settings.save_runtime_settings(held)
    before,seen,asked=stored(),[],[]
    monkeypatch.setattr(QMessageBox,'question',lambda *a:asked.append(a[1]) or QMessageBox.Discard)
    def visit(finish,change=True):
        def run(dialog):
            dialog.ensure_section('高级设置')
            editor=dialog.vision_settings
            seen.append(editor.values())
            assert dialog.reusable()                      # opening it is not a change
            if change:
                editor.service.setCurrentIndex(editor.service.findData('custom'))
                editor.model.setEditText('我的 视觉模型')
                assert not dialog.reusable()
            getattr(dialog,finish)()
            return dialog.result()
        return run
    owner=QWidget()
    monkeypatch.setattr(ApplicationSettingsDialog,'exec',visit('reject'))
    assert not application_settings.open_application_settings(owner)
    assert stored()==before and len(asked)==1             # an unsaved change like any other
    monkeypatch.setattr(ApplicationSettingsDialog,'exec',visit('accept'))
    assert application_settings.open_application_settings(owner)
    wanted=dict(ai_design_vision_mode='auto',ai_design_vision_service='custom',ai_design_vision_model='我的 视觉模型')
    assert stored()==wanted
    monkeypatch.setattr(ApplicationSettingsDialog,'exec',visit('reject',change=False))
    application_settings.open_application_settings(owner)
    assert seen==[before,before,wanted] and len(asked)==1
    owner.deleteLater()


def test_the_state_line_tells_a_missing_key_from_a_blind_model(app,monkeypatch):
    from twobyteasr.app import vision_settings_ui as ui
    asked=[]
    monkeypatch.setattr(ui.QMessageBox,'question',lambda *a:asked.append(a[2]) or ui.QMessageBox.StandardButton.No)
    editor=ui.VisionSettings()
    base=dict(service='deepseek',model='deepseek-flash')
    for info,word,can_try in ((dict(base,enabled=False,available=False,credentials=False),'还没有 Key',False),
                      (dict(base,enabled=False,available=False,credentials=True),'没有看图能力',False),
                      (dict(base,enabled=True,available=True,credentials=True,needs_probe=True),'还没确认',True),
                      (dict(base,enabled=True,available=True,credentials=True),'能看图',True)):
        monkeypatch.setattr(ui,'status',lambda _s,info=info:info)
        editor.check.click()                              # offline: reads what is known, asks nothing
        assert word in editor.state.text() and editor.try_image.isEnabled()==can_try and not asked
    # A command-line service signs in with its own account: there is no key to send the user to.
    blind=dict(enabled=False,available=False,credentials=False)
    for service in ('codex_cli','claude_code_cli'):
        line=ui.capability_line(dict(blind,service=service,model=''))
        assert 'Key' not in line and '没有看图能力' in line,line
    assert 'Key' not in ui.capability_line(dict(blind,service='',model='',message='读不到'))
    editor.try_image.click()                              # the paid one asks first; "no" sends nothing
    assert len(asked)==1 and '计费' in asked[0] and editor._sight is None


def test_independent_service_selection_and_restore(app,monkeypatch):
    from twobyteasr.app import vision_settings_ui as ui
    monkeypatch.setattr(ui,'status',ready)
    saved=sample()
    editor=ui.VisionSettings()
    editor.load(saved)
    assert editor.enabled.isChecked() and editor.service.currentData()=='auto'
    editor.service.setCurrentIndex(editor.service.findData('openai'))
    editor.model.setEditText('own-vision')
    assert editor.values()['ai_design_vision_model']=='own-vision'
    assert saved==sample()
    editor.service.setCurrentIndex(editor.service.findData('deepseek'))
    assert editor.model.currentText()!='own-vision'
    editor.enabled.setChecked(False)                      # a switch since 2026-12-23: 'on' and 'auto' act alike
    assert not editor.model.isEnabled() and editor.values()['ai_design_vision_mode']=='off'
    editor.reset.click()
    assert editor.values()==dict(ai_design_vision_mode='auto',ai_design_vision_service='auto',ai_design_vision_model='')
    editor.load(saved)
    assert editor.values()==dict(ai_design_vision_mode='auto',ai_design_vision_service='auto',ai_design_vision_model='')


def wait_checked(refs):
    import time
    for _ in range(300):
        time.sleep(.01)
        QApplication.processEvents()
        if not refs.pending:
            return
    pytest.fail('Image read did not finish')


def test_drop_validation_and_one_request_only(app,tmp_path,monkeypatch):
    from PIL import Image
    from twobyteasr.studio import vision_reference_ui as ui
    from twobyteasr.app import vision_settings_ui
    from twobyteasr.caption_design import vision_review
    monkeypatch.setattr(vision_review,'reference_status',ready)
    monkeypatch.setattr(vision_settings_ui,'status',ready)
    refs=ui.VisionReferences()
    refs.refresh(sample())
    files=[tmp_path/name for name in ('参考.png','sky.jpg','third.webp')]
    for path in files:
        Image.new('RGB',(80,38),'teal').save(path)
    mime=QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in files[:2]])
    drop=QDropEvent(QPointF(10,12),Qt.CopyAction,mime,Qt.LeftButton,Qt.NoModifier)
    refs.dropEvent(drop)
    wait_checked(refs)
    assert drop.isAccepted() and refs.paths()==list(map(str,files[:2]))
    assert refs.add([files[2]])
    wait_checked(refs)
    assert len(refs.paths())==3
    assert not refs.add([tmp_path/'fourth.png']) and len(refs.paths())==3
    assert all(item in refs.status.text() for item in ('deepseek-flash','视频','公开图片','参考图'))
    refs.clear_button.click()
    assert not refs.paths()
    bad=tmp_path/'video.png'
    bad.write_bytes(b'not an image')
    refs.add([bad])
    wait_checked(refs)
    assert not refs.paths()
    assert refs.add([files[0]])
    refs.refresh(dict(models=dict(ai_design_reference_mode='off')))
    assert not refs.paths() and not refs.choose.isEnabled()
    monkeypatch.setattr(vision_settings_ui,'status',lambda settings:dict(available=False,enabled=False,message='请先配置视觉模型'))
    monkeypatch.setattr(vision_review,'reference_status',vision_settings_ui.status)
    refs.refresh(sample())
    assert '配置' in refs.status.text() and not refs.add(files[:1])


def test_vision_stages_and_best_round(window):
    for phase, expected in [('research','查找参考'),('vision_review','视觉审稿'),('repair','返工')]:
        window.set_task_states({'planning-1':dict(stage=phase,status='running',vision_enabled=True,
            vision_model='own-vision',activity=dict(output_chars=23,preview=dict(text='准备作画')))})
        assert window.rail.steps.rows.accessibleName()==expected
        if phase=='vision_review':
            assert 'own-vision' in window.picture.generation.accessibleName()
    window.set_task_states({'planning-1':dict(status='failed',vision_note='未审，保留第 1 轮')})
    assert '保留第 1 轮' in window.action_feedback.text()



def test_real_page_request_only_passes_selected_images_to_first_worker(tmp_path,monkeypatch):
    from PIL import Image
    from PySide6.QtTest import QTest
    from types import SimpleNamespace
    from tests.test_studio_style_controller import _page,_finish
    from twobyteasr.app import vision_settings_ui
    from twobyteasr.studio import studio_ai_flow as flow
    from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY as registry
    from twobyteasr.caption_design import vision_review
    monkeypatch.setattr(vision_review,'reference_status',ready)
    monkeypatch.setattr(vision_settings_ui,'status',ready)
    app,page=_page(tmp_path,monkeypatch)
    try:
        observed=[]
        def request(*args,**kw):
            observed.append(args[3]['models'])
            raise InterruptedError('fixture')
        monkeypatch.setattr(flow,'request_web_theme_design',request)
        monkeypatch.setattr(page,'_commit_ai_design_provider_selection',lambda **kw:None)
        monkeypatch.setattr(page,'_ai_needs_key',lambda *_:False)
        monkeypatch.setattr(registry,'settings',sample)
        monkeypatch.setattr(registry,'selection',lambda *a,**kw:SimpleNamespace(model='test',provider='deepseek'))
        monkeypatch.setattr(page._theme_drafts(),'open_planning',lambda n:None)
        picture=tmp_path/'user.webp'
        Image.new('RGB',(64,40),'orange').save(picture)
        refs=page.ai_vision_refs
        assert refs.add([picture])
        wait_checked(refs)
        refs.purpose.setCurrentIndex(1)
        for n in (1,2):
            if n == 2:
                refs.judge.click()
            page._request_ai_suggestion()
            for _ in range(150):
                QTest.qWait(10)
                if len(observed)>=n and not page._ai_request_active:
                    break
            assert len(observed)==n and not page._ai_request_active
            assert 'ai_design_reference_images' not in page._theme_drafts().settings['models']
            assert not refs.paths()
        assert observed[0]['ai_design_reference_images']==[str(picture)]
        assert observed[1]['ai_design_reference_images']==[]
        assert observed[0]['ai_design_reference_hashes']==[hashlib.sha256(picture.read_bytes()).hexdigest()]
        assert observed[1]['ai_design_reference_hashes']==[]
        assert observed[0]['ai_design_vision_target']=='a'*64
        assert observed[0]['ai_design_reference_purpose']=='palette'
        assert observed[1]['ai_design_vision_mode']=='off'
        assert observed[1]['ai_design_reference_mode']=='auto'
        assert observed[1]['ai_design_reference_target']=='a'*64
        assert page._theme_drafts().settings['models']['ai_design_vision_mode']=='off'
        assert not any(k in page._theme_drafts().settings['models'] for k in
                       ('ai_design_reference_images','ai_design_reference_hashes','ai_design_vision_target'))
    finally:
        _finish(page)


def test_hash_is_bound_to_file_at_selection_and_endpoint_change_clears(app,tmp_path,monkeypatch):
    from PIL import Image
    from twobyteasr.studio import vision_reference_ui as ui
    from twobyteasr.app import vision_settings_ui
    route=ready(sample())
    from twobyteasr.caption_design import vision_review
    monkeypatch.setattr(vision_review,'reference_status',lambda _:dict(route))
    monkeypatch.setattr(vision_settings_ui,'status',lambda _:dict(route))
    refs=ui.VisionReferences()
    refs.refresh(sample())
    paths=[tmp_path/'a.png',tmp_path/'b.png']
    for path,color in zip(paths,('cyan','red')):
        Image.new('RGB',(150,80),color).save(path)
    hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    assert refs.add(paths[:1])
    wait_checked(refs)
    Image.new('RGB',(150,80),'orange').save(paths[0])
    assert refs.add(paths[1:])
    wait_checked(refs)
    assert refs.snapshot()['ai_design_reference_hashes']==hashes
    route['target']='b'*64
    refs.refresh(sample())
    assert refs.paths()==[] and refs.snapshot()['ai_design_reference_hashes']==[]
    assert '3 轮' in refs.status.text() and '1 次' in refs.status.text()


def test_cancel_pending_file_reader_and_cannot_start_with_partial_selection(app,tmp_path,monkeypatch):
    from threading import Event
    from twobyteasr.studio import vision_reference_ui as ui
    from twobyteasr.app import vision_settings_ui
    from twobyteasr.caption_design import vision_review
    monkeypatch.setattr(vision_review,'reference_status',ready)
    monkeypatch.setattr(vision_settings_ui,'status',ready)
    started,release,done=Event(),Event(),Event()
    def worker(path):
        started.set()
        release.wait(1)
        done.set()
        return str(path),'a'*64
    monkeypatch.setattr(ui,'checked_path',worker)
    refs=ui.VisionReferences()
    refs.refresh(sample())
    assert refs.add([tmp_path/'photo.png'])
    assert started.wait(1) and not done.is_set() and refs.pending
    with pytest.raises(ValueError):
        refs.snapshot()
    refs.clear()
    release.set()
    assert done.wait(1)
    QTest.qWait(50)
    assert not refs.paths() and not refs.pending
