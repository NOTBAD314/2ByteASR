"""MCP puppet tools (2026-12-12): the main path through the real dispatch, with the real engine.

A picture comes in as a puppet (preview, look, apply), is read, looked at, changed by a transaction: the preview changes
nothing, the apply is one undo step, an old revision is refused. The tools are called as the stdio process declares
them, so an answer with a picture is what a client gets.
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr import runtime_paths  # noqa: E402
from twobyteasr.local_mcp.mcp_bridge import BridgeError  # noqa: E402
from twobyteasr.local_models import optional_components as oc  # noqa: E402

from .studio_layers import studio  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
SIZE = 400, 600
RED, BLUE = (220, 60, 40), (40, 80, 200)


@pytest.fixture(scope='module')
def core_pack(tmp_path_factory):
    """The core pack built from this tree, installed into a model folder of this file's own."""
    from twobyteasr.puppet import engine_process, picture
    if engine_process.node_binary() is None:
        pytest.skip('the app-owned Node (tools/node) is not in this tree: no engine can be started')
    QApplication.instance() or QApplication([])
    out = tmp_path_factory.mktemp('pack')
    done = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT/'scripts'/'build_puppet_pack.py'), '--out', str(out)], cwd=out,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stdout+done.stderr
    patch = pytest.MonkeyPatch()
    patch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path_factory.mktemp('models')))
    patch.setenv(oc.LOCK_OVERRIDE_ENV, str(out/'optional_components.local.json'))
    runtime_paths.reset_runtime_paths()
    picture.reset()
    try:
        oc.install('puppet-core-pack')
        yield
    finally:
        picture.reset()
        patch.undo()
        runtime_paths.reset_runtime_paths()


class Tools:
    """The declared tools by name, answered by the bridge of this process; ``picture`` keeps the last image."""

    def __init__(self, page, bridge):
        from twobyteasr.local_mcp.puppet_tools import register_puppet_tools
        self._page, self._bridge, self._tools, self.picture = page, bridge, {}, None
        register_puppet_tools(self, self._asked)

    def tool(self, annotations):
        return lambda function: self._tools.setdefault(function.__name__, function)

    def _asked(self, method, ctx=None, **params):
        QApplication.processEvents()
        return self._bridge._production_call(method, params)

    def __call__(self, name, **args):
        if name.startswith(('puppet_import', 'puppet_dec', 'puppet_auto', 'puppet_apply', 'puppet_setup', 'puppet_bind', 'puppet_edit')):
            args = dict(dict(project_id=self._page.project.project_id, revision=self._bridge.revision), **args)
        answer = self._tools[name](None, **args)
        if isinstance(answer, dict):
            return answer
        assert [block.type for block in answer.content] in (['text'], ['text', 'image'])
        self.picture = base64.b64decode(answer.content[1].data) if len(answer.content) > 1 else None
        return json.loads(answer.content[0].text)

    def finished(self, job, within=60):
        until = time.monotonic()+within
        while job['status'] in ('queued', 'running', 'cancelling'):
            assert time.monotonic() < until, job
            QApplication.processEvents()
            time.sleep(.01)
            job = self._bridge._production_call('get_job', dict(job_id=job['job_id']))
        assert job['status'] == 'completed', job.get('error')
        return job

    def shown(self):
        from PIL import Image
        return Image.open(io.BytesIO(self.picture)).convert('RGB')


@pytest.fixture
def tools(core_pack, tmp_path, monkeypatch):
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    with studio(tmp_path, monkeypatch) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()
        yield Tools(page, bridge)
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')


@pytest.fixture
def figure(tmp_path):
    """A red head over a blue body, on nothing."""
    from PIL import Image, ImageDraw
    image = Image.new('RGBA', SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((110, 260, 290, 580), fill=(*BLUE, 255))
    draw.ellipse((100, 30, 300, 270), fill=(*RED, 255))
    path = tmp_path/'小人.png'
    image.save(path)
    return path


def imported(tools, figure):
    """The puppet's entry in the list, after a preview that is looked at and then applied."""
    job = tools.finished(tools('puppet_import_asset', path=str(figure), at_s=0))
    assert job['result']['applied'] is False and job['result']['name'] == '小人'
    listed = tools('puppet_list_layers')
    assert listed['puppets'] == [] and listed['components']['puppet-core-pack'] in ('unavailable', 'missing', 'partial', 'outdated', 'ready')
    tools('puppet_observe_snapshot', job_id=job['job_id'], max_side=300)
    assert tools.picture.startswith(b'\x89PNG')
    stack = tools._page.undo_stack
    before = stack.count()
    applied = tools('puppet_import_asset', job_id=job['job_id'], action='apply')
    assert applied['applied'] and stack.count() == before+1 and stack.undoText().startswith('AI 木偶')
    found, = tools('puppet_list_layers')['puppets']
    assert (found['puppet_id'], found['puppet_revision']) == (applied['puppet_id'], applied['puppet_revision']) and found['editable']
    return found


def near(colour, wanted):
    return all(abs(a-b) < 30 for a, b in zip(colour, wanted))


def test_a_puppet_is_brought_in_looked_at_and_changed_in_one_undo_step(tools, figure):
    found = imported(tools, figure)
    puppet, revision = found['puppet_id'], found['puppet_revision']
    document = tools('puppet_get_structure', puppet_id=puppet)
    assert document['canvas'] == dict(width=SIZE[0], height=SIZE[1]) and [part['id'] for part in document['parts']] == ['part:p0']
    seen = tools('puppet_observe_snapshot', puppet_id=puppet, at_s=0, overlays=['names'], max_side=512)

    def at(x, y):
        place = seen['picture']['canvas_at']
        return tools.shown().getpixel((round((x-place['x'])*place['pixels_per_canvas_pixel']),
                                       round((y-place['y'])*place['pixels_per_canvas_pixel'])))
    assert near(at(200, 150), RED) and near(at(200, 500), BLUE) and not near(at(30, 560), BLUE)

    # a preview changes nothing
    steps = [dict(op='add_pin', kind='fixed', at=[200, 560], name='脚'), dict(op='add_pin', kind='bend', at=[200, 230], name='头'),
             dict(op='set_keys', channel='pin:q1.rotation', keys=[[0, 0], [.5, 35, 'ease-in-out']]),
             dict(op='add_bone', head=[200, 560], tail=[200, 260], name='身体'),
             dict(op='add_parameter', param='wave', name='挥手', min=0, max=1),
             dict(op='set_expression', name='开心', params={'wave': 1})]
    stack = tools._page.undo_stack
    count = stack.count()
    asked = dict(puppet_id=puppet, puppet_revision=revision, steps=steps, label='摆头')
    plan = tools('puppet_edit_transaction', observe=dict(at_s=.5, overlays=['pins', 'bones']), **asked)
    assert plan['applied'] is False and [step.get('id') for step in plan['steps']] == ['pin:q0', 'pin:q1', None, 'bone:b0', 'param:wave', 'expression:e0']
    assert plan['counts']['after']['pins'] == 2 and tools.picture is not None
    assert stack.count() == count and tools('puppet_get_structure', puppet_id=puppet)['pins'] == []

    # applying is one undo step, and the head goes to the side
    done = tools('puppet_edit_transaction', action='apply', **asked)
    assert done['applied'] and stack.count() == count+1 and stack.undoText() == 'AI 木偶：摆头'
    changed = tools('puppet_get_structure', puppet_id=puppet, sections=['pins', 'bones', 'parameters', 'keys'])
    assert changed['puppet_revision'] == done['puppet_revision'] != revision
    assert [pin['name'] for pin in changed['pins']] == ['脚', '头'] and changed['bones'][0]['name'] == '身体'
    assert [row[1] for row in changed['keys']['pin:q1.rotation']] == [0, 35]
    seen = tools('puppet_observe_snapshot', puppet_id=puppet, at_s=.5, max_side=512)
    assert near(at(255, 60), RED) and near(at(200, 500), BLUE)                  # the top of the head is over to the right
    strip = tools('puppet_render_preview_strip', puppet_id=puppet, start_s=0, end_s=.6, frames=4)
    assert len(strip['picture']['cells']) == 4 and tools.shown().size == (strip['picture']['width'], strip['picture']['height'])
    box, = tools('puppet_get_bounds', puppet_id=puppet, targets=['bone:b0'], at_s=0)['bounds']
    assert box['tail'] == [200, 260]

    # what was made for the puppet as it was is refused
    with pytest.raises(BridgeError) as stale:
        tools('puppet_edit_transaction', action='apply', **asked)
    assert stale.value.code == 'stale_puppet'
    with pytest.raises(BridgeError) as late:
        tools('puppet_edit_transaction', **dict(asked, puppet_revision=done['puppet_revision'], revision=1))
    assert late.value.code == 'stale_revision'
    # a step that does not go takes all of them with it, and is named
    with pytest.raises(BridgeError, match='第 2 步（attach_part）') as failed:
        tools('puppet_edit_transaction', action='apply', puppet_id=puppet, puppet_revision=done['puppet_revision'],
              steps=[dict(op='rename', target='part:p0', name='整个人'), dict(op='attach_part', part='part:p9', bone='bone:b0')])
    assert failed.value.code == 'plan_failed' and stack.count() == count+1
    stack.undo()
    assert tools('puppet_list_layers')['puppets'][0]['puppet_revision'] == revision

    # without the permission to edit only reading is left
    tools._bridge.settings['allow_edits'] = False
    with pytest.raises(BridgeError) as refused:
        tools('puppet_edit_transaction', **asked)
    assert refused.value.code == 'not_permitted' and tools('puppet_get_structure', puppet_id=puppet)['parts']


def test_a_picture_is_split_rigged_and_given_dials(tools, figure, monkeypatch):
    import numpy as np
    from twobyteasr.puppet import ai_layers
    found = imported(tools, figure)
    ask = dict(clip_id=found['clip_id'], layers=[dict(tag='head', name='头', box=[95, 25, 305, 275]),
                                                 dict(tag='body', name='身体', points=[[200, 500]], exclude=[[200, 100]])])
    monkeypatch.setattr(ai_layers, 'model_state', lambda: 'no-model')
    with pytest.raises(BridgeError, match='MCP 不会代为下载') as missing:
        tools('puppet_decompose_image', **ask)
    assert missing.value.code == 'configuration_required'

    def masks(rgb, size, piece, stopped):
        mask = np.zeros(size, np.uint8)
        mask[slice(0, 272) if piece['tag'] == 'head' else slice(255, None)] = 255
        return mask
    monkeypatch.setattr(ai_layers, 'model_state', lambda: 'ready')
    monkeypatch.setattr(ai_layers, '_asked', masks)
    job = tools.finished(tools('puppet_decompose_image', **ask))
    assert [(part['name'], part['tags']) for part in job['result']['parts']] == [('身体', ['body']), ('头', ['head'])]
    assert job['result']['counts']['bones'] and 'param:head_x' in job['result']['parameters']
    made = tools('puppet_decompose_image', job_id=job['job_id'], action='apply')
    assert tools._page.undo_stack.undoText() == 'AI 木偶：拆层导入'

    # bones where the agent saw the joints, then a dial of its own and an expression
    job = tools.finished(tools('puppet_auto_rig', puppet_id=made['puppet_id'], puppet_revision=made['puppet_revision'], mode='ai_pose_rig',
                               joints=dict(head_top=[200, 30], chin=[200, 250], neck=[200, 265], hip=[200, 500])))
    assert {'bone:head', 'bone:spine', 'bone:hip'} <= {bone['id'] for bone in job['result']['bones']}
    rigged = tools('puppet_auto_rig', job_id=job['job_id'], action='apply')
    done = tools('puppet_setup_parameter_rig', puppet_id=made['puppet_id'], puppet_revision=rigged['puppet_revision'], action='apply',
                 parameters=[dict(param='lean', name='侧身', min=-1, max=1)], keyforms=[dict(param='lean', target='bone:head', value=1, rotation=40)],
                 expressions=[dict(name='歪头', params=dict(lean=1))], observe=dict(params=dict(lean=1)))
    place = done['picture']['canvas_at']

    def red(x, y):          # out of the picture is where nothing is drawn
        shown = tools.shown()
        at = round((x-place['x'])*place['pixels_per_canvas_pixel']), round((y-place['y'])*place['pixels_per_canvas_pixel'])
        return 0 <= at[0] < shown.width and 0 <= at[1] < shown.height and near(shown.getpixel(at), RED)
    assert red(330, 110)                                # the head leans to where nothing was
    place = tools('puppet_observe_snapshot', puppet_id=made['puppet_id'])['picture']['canvas_at']    # framed anew
    assert not red(330, 110) and red(200, 60)

    # joints that say nothing are refused; a part sways along its middle
    with pytest.raises(BridgeError, match='neck 或 chin'):
        tools('puppet_auto_rig', puppet_id=made['puppet_id'], puppet_revision=done['puppet_revision'], mode='ai_pose_rig', joints=dict(hip=[1, 1]))
    swaying = tools('puppet_apply_physics_preset', puppet_id=made['puppet_id'], puppet_revision=done['puppet_revision'],
                    targets=[job['result']['parts'][0]['id']], preset='skirt', action='apply')
    assert swaying['counts']['after']['sway_chains'] == 1

    # a face with an end: she makes it and goes back, and it can be taken away
    acted = tools('puppet_edit_transaction', action='apply', puppet_id=made['puppet_id'], puppet_revision=swaying['puppet_revision'],
                  steps=[dict(op='apply_expression', expression='expression:e0', at_s=.4, until_s=1.2)])
    # an act is on the clip's record, not in the document: the revision tells it all the same (2026-12-13 trial)
    assert acted['puppet_revision'] != swaying['puppet_revision']
    with pytest.raises(BridgeError) as stale:
        tools('puppet_edit_transaction', puppet_id=made['puppet_id'], puppet_revision=swaying['puppet_revision'],
              steps=[dict(op='remove_keys', target='param:lean')])
    assert stale.value.code == 'stale_puppet'
    act, = tools('puppet_get_structure', puppet_id=made['puppet_id'])['acts']
    assert (act['name'], act['from_s'], act['to_s']) == ('歪头', .4, 1.2)
    with pytest.raises(BridgeError, match='已经有一段表演'):
        tools('puppet_edit_transaction', action='apply', puppet_id=made['puppet_id'], puppet_revision=acted['puppet_revision'],
              steps=[dict(op='apply_expression', expression='expression:e0', at_s=1., until_s=2.)])
    tools('puppet_edit_transaction', action='apply', puppet_id=made['puppet_id'], puppet_revision=acted['puppet_revision'],
          steps=[dict(op='remove_act', act=act['id'])])
    assert 'acts' not in tools('puppet_get_structure', puppet_id=made['puppet_id'])


def test_an_import_can_be_given_its_length(tools, figure):
    """2026-12-13 trial: every import was 5 seconds and nothing over MCP made it longer, so speech covered one subtitle."""
    found = imported(tools, figure)
    assert (found['start_s'], found['end_s']) == (0, 5), 'without end_s as before'
    job = tools.finished(tools('puppet_import_asset', path=str(figure), at_s=6, end_s=40.5))
    assert (job['result']['at_s'], job['result']['end_s']) == (6, 40.5)
    tools('puppet_import_asset', job_id=job['job_id'], action='apply')
    long, = [row for row in tools('puppet_list_layers')['puppets'] if row['puppet_id'] == job['result']['puppet_id']]
    assert (long['start_s'], long['end_s']) == (6, 40.5)
    tools('puppet_observe_snapshot', puppet_id=long['puppet_id'], at_s=40, max_side=128)       # drawn to its end
    for wrong in (dict(at_s=6, end_s=6), dict(at_s=6, end_s=2)):
        with pytest.raises(BridgeError, match='end_s') as refused:
            tools('puppet_import_asset', path=str(figure), **wrong)
        assert refused.value.code == 'bad_params'
    with pytest.raises(BridgeError, match='end_s'):
        tools('puppet_import_asset', job_id=job['job_id'], action='apply', end_s=50)


def test_a_puppet_stays_as_it_is_where_the_user_locked_the_film(tools, figure):
    """2026-12-23: a puppet is written without the list of edits, so it asks the locks by itself."""
    from twobyteasr.timeline.ai_review_commands import lock_command
    found, bridge, page = imported(tools, figure), tools._bridge, tools._page
    edit = bridge._production_call('add_effect', dict(project_id=page.project.project_id, revision=bridge.revision,
                                                      effect='saturation', start_s=1, end_s=2))['edit_id']
    page.undo_stack.push(lock_command(page.project, edit))
    before = page.undo_stack.count(), page.undo_stack.index()

    def bend():
        return tools('puppet_edit_transaction', action='apply', puppet_id=found['puppet_id'], puppet_revision=found['puppet_revision'],
                     steps=[dict(op='add_pin', kind='bend', at=[200, 230]),
                            dict(op='set_keys', channel='pin:q0.rotation', keys=[[0, 0], [.5, 35]])])

    def brought(at_s):
        job = tools.finished(tools('puppet_import_asset', path=str(figure), at_s=at_s))
        return tools('puppet_import_asset', job_id=job['job_id'], action='apply')
    for write in (bend, lambda: brought(1.5)):
        with pytest.raises(BridgeError, match='1.0–2.0 秒') as refused:
            write()
        assert refused.value.code == 'locked_by_user' and (page.undo_stack.count(), page.undo_stack.index()) == before
        still, = tools('puppet_list_layers')['puppets']
        assert (still['puppet_id'], still['puppet_revision']) == (found['puppet_id'], found['puppet_revision'])
    assert brought(6)['applied']                                                # away from the lock
    page.undo_stack.push(lock_command(page.project, edit, False))
    assert bend()['applied']


def test_pictures_are_framed_round_what_is_drawn(tools, figure):
    """2026-12-13 trial: a picture showed the whole stage, the character small in its middle. The figure is drawn over
    x 100-300, y 30-580 of a 400 x 600 canvas; the stage has a quarter of it free on every side."""
    found = imported(tools, figure)
    puppet = found['puppet_id']
    stage = tools('puppet_get_structure', puppet_id=puppet, sections=['canvas'])['stage']
    seen = tools('puppet_observe_snapshot', puppet_id=puppet, at_s=0, max_side=512)['picture']
    view, place, air = seen['view'], seen['canvas_at'], .06*550
    assert view['framing'] == 'drawn' and (place['x'], place['y']) == (view['x'], view['y'])
    for got, wanted in ((view['x'], 100-air), (view['y'], 30-air), (view['x']+view['width'], 300+air),
                        (view['y']+view['height'], 580+air)):
        assert abs(got-wanted) < 6, (view, got, wanted)
    assert abs(seen['height']-512) <= 1 and tools.shown().size == (seen['width'], seen['height'])

    def at(x, y):
        return tools.shown().getpixel((round((x-place['x'])*place['pixels_per_canvas_pixel']),
                                       round((y-place['y'])*place['pixels_per_canvas_pixel'])))
    assert near(at(200, 150), RED) and near(at(200, 500), BLUE) and not near(at(80, 500), BLUE)
    # the names' boxes are the part's, the whole canvas: the picture keeps them
    named = tools('puppet_observe_snapshot', puppet_id=puppet, at_s=0, overlays=['names'], max_side=512)['picture']['view']
    assert named['x'] < 0 < 400 < named['x']+named['width'] and named['y'] < 0 < 600 < named['y']+named['height']
    # every frame of a strip has the one crop; what is asked for is shown as asked
    strip = tools('puppet_render_preview_strip', puppet_id=puppet, start_s=0, end_s=1, frames=3)['picture']
    assert strip['view']['framing'] == 'drawn' and strip['view']['width'] < stage['width']/2
    asked = tools('puppet_observe_snapshot', puppet_id=puppet, roi=[stage['x'], stage['y'], stage['width'], stage['height']],
                  max_side=300)['picture']
    assert asked['view'] == dict(x=stage['x'], y=stage['y'], width=stage['width'], height=stage['height'], framing='roi')
    assert asked['canvas_at']['x'] == stage['x']


def test_listing_the_tools_imports_nothing_of_the_puppet():
    code = ('import asyncio, json, sys; sys.path.insert(0, sys.argv[1]); from twobyteasr.test_isolation import install; install(); '
            'from twobyteasr.local_mcp.mcp_stdio import build_server; import twobyteasr.local_mcp.production; '
            'names = [tool.name for tool in asyncio.run(build_server().list_tools())]; '
            'print(json.dumps([names, [name for name in sys.modules if name.startswith("twobyteasr.puppet")]]))')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ROOT)], cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                          errors='replace', timeout=120, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-3000:]
    names, loaded = json.loads(done.stdout.strip().splitlines()[-1])
    from twobyteasr.local_mcp.production_puppet import PUPPET_OPERATIONS
    assert PUPPET_OPERATIONS <= set(names) and loaded == []
