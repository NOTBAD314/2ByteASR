from copy import deepcopy
import pytest
from tests.test_unified_native_lifecycle import shell
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.unified_document import verify_export
from twobyteasr.caption_style.paint_patch import paint_command
from twobyteasr.caption_style.caption_group_transform import GroupTransformCommand
from twobyteasr.caption_style.caption_layer_transform import presentation_command
from twobyteasr.timeline.studio_commands import SetCuePresentationCommand
from twobyteasr.projects.save_ownership import access


def color(p):
    return paint_command(p,['c1','c5'],{'primary_color':'#A332BB'})

def shared(p):
    return GroupTransformCommand(p,dict(dx=8.,dy=9.,sx=1.,sy=1.),transforms={'c2':{'position_x':230}})

def layer(p):
    return presentation_command(p,[read_cue_by_id(p,'c4')],{'c4':{'position_x':350}})

def definitions(p):
    styles=deepcopy(p.styles)
    styles[0].font_size+=1
    return SetCuePresentationCommand(p,'c3',cue_changes=dict(appearance_override={'font_size':45}),
                                      styles=styles,text='edit style')


@pytest.mark.parametrize('factory',[color,shared,layer,definitions])
def test_render_fields_are_committed_together(shell,factory,monkeypatch):
    page,core=shell
    p=page.project
    with access(p):cmd=factory(p)
    before=core.client.request('studio_snapshot')
    monkeypatch.setattr(cmd,'redo',lambda:pytest.fail('temporary edit'))
    page.undo_stack.push(cmd)
    after=core.client.request('studio_snapshot')
    assert after!=before
    verify_export(p)
    page.undo_stack.undo()
    assert core.client.request('studio_snapshot')==before
    verify_export(p)
    page.undo_stack.redo()
    assert core.client.request('studio_snapshot')==after
    verify_export(p)


def test_old_color_cannot_overwrite_new_gesture(shell):
    page,c=shell
    p=page.project
    with access(p):
        stale=color(p)
        cmd=paint_command(p,['c1'],{'primary_color':'#DD5522'})
    page.undo_stack.push(cmd)
    head=c.head
    with pytest.raises(ValueError):
        page.undo_stack.push(stale)
    assert c.head==head
    verify_export(p)
