"""Cost and pixel invariants of the primary timeline and offline card."""
from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtGui import QImage
from scripts.verify_document_matched import fixture
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects import unified_document
from twobyteasr.playback import playback_plan,video_effects_engine
from twobyteasr.studio.studio_media_availability import StudioMediaAvailability


def test_inert_linked_effects_need_no_catalog_but_effect_changes_do(tmp_path,monkeypatch):
    p=SubtitleProject.from_dict(fixture(tmp_path/'a.mp4',180,80))
    p.media_pool[0].offline=False
    monkeypatch.setattr(unified_document,'attached',lambda p:True)
    plan=playback_plan.PlaybackPlan(p,1)
    assert plan.linked_preview.plain
    page=SimpleNamespace(project=p,_video_transform_preview_overrides={},_video_effects_preview_overrides={})
    monkeypatch.setattr(playback_plan,'playback_plan',lambda project:plan)
    layers=[dict(track_id='V1',clip_id='v0',effects={},transform={},source_path='a',source_ms=0,fps=25)]
    assert video_effects_engine.decorate_preview(page,layers,0) is layers
    assert not hasattr(plan,'_catalog_index')
    p.video_tracks[0].clips[3].effects['custom']={'amount':.3}
    assert not playback_plan.PlaybackPlan(p,2).linked_preview.plain
    page._video_transform_preview_overrides['v0']={'scale_x':1.2}
    video_effects_engine.decorate_preview(page,layers,0)
    assert hasattr(plan,'_catalog_index')


def test_placeholder_reuses_only_identical_pixels(tmp_path,monkeypatch):
    app=QApplication.instance() or QApplication([])
    card=QWidget()
    card._clock_only=True
    images=[]
    card.publish_compositor_overlay=lambda oid,image,*a,**kw:images.append(QImage(image))
    p=SubtitleProject.from_dict(fixture(tmp_path/'a.mp4',50,3))
    p.media_pool[0].offline=False
    view=SimpleNamespace(page=SimpleNamespace(video=card,project=p))
    render=StudioMediaAvailability.show_gap
    render(view,100)
    render(view,200)
    assert images[0]==images[1] and images[0].cacheKey()==images[1].cacheKey()
    from twobyteasr.studio import nested_sequence_ui
    monkeypatch.setattr(nested_sequence_ui,'nested_pictures',lambda page:SimpleNamespace(drawing=lambda project:set()))
    p.media_pool[0].offline=True
    render(view,100)
    assert images[0]!=images[-1]
    p.media_pool[0].display_name='renamed source'
    render(view,100)
    assert images[-1]!=images[-2]
    card.close()
