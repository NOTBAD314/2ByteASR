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


def test_save_and_reload_allow_empty_model_never_reference_paths(tmp_path, monkeypatch):
    from twobyteasr.storage import settings
    from twobyteasr.app import ui
    import subtitle_core as legacy
    monkeypatch.setattr(settings,'stable_settings_root',lambda:tmp_path)
    monkeypatch.setattr(ui,'read_api_key',lambda *args:('','未设置'))
    monkeypatch.setattr(legacy,'get_dashscope_api_key',lambda:'')
    monkeypatch.setattr(legacy,'RUNTIME_SETTINGS',copy.deepcopy(settings.DEFAULT_SETTINGS))
    endpoint=dict(service='deepseek',transport='openai_compatible',provider='deepseek',
                  model='deepseek-flash',base_url='https://api.deepseek.com/v1',protocol='auto',key='')
    assert settings.DEFAULT_SETTINGS['models']['ai_design_vision_mode']=='auto'
    for mode,service,model in [('on','openai','test-visual'),('off','auto','')]:
        values=dict(ai_design_vision_mode=mode,ai_design_vision_service=service,ai_design_vision_model=model)
        ui.persist_ai_configuration(legacy,endpoint,endpoint,unified=True,share_key=False,require_ready=False,
                                    vision=dict(values,ai_design_reference_images=['NOT_SAVED'],api_key='NO'))
        saved,path,_=settings.load_runtime_settings()
        assert all(saved['models'][k]==v for k,v in values.items())
        assert 'ai_design_reference_images' not in saved['models']
        assert 'NOT_SAVED' not in Path(path).read_text('utf8')
        assert saved['models']['polish_model']=='deepseek-flash'


def test_independent_service_selection_and_restore(app,monkeypatch):
    from twobyteasr.app import vision_settings_ui as ui
    monkeypatch.setattr(ui,'status',ready)
    saved=sample()
    editor=ui.VisionSettings()
    editor.load(saved)
    assert editor.mode.currentData()=='auto' and editor.service.currentData()=='auto'
    editor.mode.setCurrentIndex(editor.mode.findData('on'))
    editor.service.setCurrentIndex(editor.service.findData('openai'))
    editor.model.setEditText('own-vision')
    assert editor.values()['ai_design_vision_model']=='own-vision'
    assert saved==sample()
    editor.service.setCurrentIndex(editor.service.findData('deepseek'))
    assert editor.model.currentText()!='own-vision'
    editor.mode.setCurrentIndex(editor.mode.findData('off'))
    assert not editor.model.isEnabled()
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
