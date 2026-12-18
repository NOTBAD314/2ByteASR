"""Exercise production dispatch against a real Studio page and a generated one-second film."""
import asyncio
import os

import pytest

from .test_agent_handoff import mcp
from twobyteasr.local_mcp.mcp_bridge import BridgeError


def test_chapter_tools_listed():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production_chapters import CHAPTER_OPERATIONS
    tools = {t.name: t for t in asyncio.run(build_server().list_tools())}
    for name in CHAPTER_OPERATIONS:
        assert tools[name].annotations.read_only_hint == (name in {'get_chapter_bar', 'design_chapter_bar_look'})


def test_chapter_mcp(mcp):
    page, bridge, call = mcp
    before = call('get_chapter_bar')
    assert call('propose_chapters')['chapters'][0]['title'] == '图层测试'
    assert call('design_chapter_bar_look')['look']['played'] == before['caption_color']
    for patch in ({'height': 900}, {'enabled': 1}, {'track_image': 'C:/private.png'},
                  {'position': 'left'}, {'played': 'oops'}, {'chapters': []}):
        with pytest.raises(BridgeError, match='look'):
            call('design_chapter_bar_look', look=patch)
    for rows in ([{'start_ref': 'made-up'}], [{'start_ms': 0, 'color': 'oops'}],
                 [{'start_ms': 0, 'end_ms': 510}, {'start_ms': 500}]):
        with pytest.raises(BridgeError, match='chapters'):
            call('apply_chapters', chapters=rows)
    chapters = call('propose_chapters', chapters=[dict(start_ref='cue', title='开场'),
                                                 dict(start_ms=500, title='尾声', color='#ffaa88')])['chapters']
    look = call('design_chapter_bar_look', look=dict(playhead='bunny', position='top', edge=80,
                                                       height=30, title_size=44, played='#df6776'))['look']
    assert page.undo_stack.index() == 0
    done = call('apply_chapters', chapters=chapters, look=look)
    assert done['applied'] and done['undoable'] and page.undo_stack.index() == 1
    assert done['setting']['playhead_image'] == 'builtin:bunny'
    assert done['setting']['chapters'][0]['end_ms'] == 500
    assert done['setting']['position'] == 'top'
    assert done['revision'] > before['revision']
    with pytest.raises(BridgeError) as exc:
        bridge._production_call('apply_chapters', dict(project_id=before['project_id'],
                                                        revision=before['revision'], chapters=chapters))
    assert exc.value.code == 'stale_revision'
    if os.getenv('CHAPTER_WINDOW_PNG'):
        from PySide6.QtTest import QTest
        from twobyteasr.studio.chapter_wizard import ChapterWizard
        wizard = ChapterWizard(page)
        wizard.show()
        wizard.go(2)
        QTest.qWait(950)
        assert wizard.isVisible() and wizard.windowHandle().isExposed()
        assert wizard.grab().scaledToWidth(880).save(os.environ['CHAPTER_WINDOW_PNG'])
        wizard.finish()
    result = call('apply_chapter_bar_look', look=dict(enabled=False), colors={chapters[0]['id']: '#112233'})
    assert not result['setting']['enabled'] and result['setting']['chapters'][0]['color'] == '#112233'
    page.undo_stack.undo()
    assert call('get_chapter_bar')['setting'] == done['setting']
    page.undo_stack.undo()
    assert call('get_chapter_bar')['setting'] == before['setting']
    bridge.settings['allow_edits'] = False
    with pytest.raises(BridgeError) as exc:
        call('apply_chapters', chapters=chapters)
    assert exc.value.code == 'not_permitted'


def test_chapter_ai_job(mcp, monkeypatch):
    from .test_w2e_object_mask_and_tracking import await_gui
    from twobyteasr.local_mcp import production_text
    from twobyteasr.providers import ai_providers
    page, bridge, call = mcp

    class Model:
        def structured_complete(self, messages, schema, **kwargs):
            assert 'start_ref' in schema['properties']['chapters']['items']['properties']
            assert kwargs['stage'] == 'studio_chapter_plan'
            return dict(chapters=[dict(start_ref='nonsense', title='无效', summary=''),
                                  dict(start_ref='cue', title='开场', summary='')])

    monkeypatch.setattr(production_text, '_settings', lambda stage: {})
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda settings, stage: Model())
    # The generated film opens with a placeholder fingerprint. Let the
    # background relink finish before asking for a stable job snapshot.
    await_gui(lambda: page.project.media.fingerprint not in ('', 'layers'),
              lambda: page.project.media.fingerprint, seconds=8)
    job = call('propose_chapters', use_ai=True, instruction='简短标题')

    def receipt():
        return bridge._production_call('get_job', dict(job_id=job['job_id']))

    await_gui(lambda: receipt()['status'] != 'running', receipt)
    done = receipt()
    assert done['status'] == 'completed', done
    assert [c['title'] for c in done['result']['chapters']] == ['开场']
    assert page.undo_stack.index() == 0
