"""AI editing inside the Studio (2026-12-13): the「AI 剪辑」window and the cut-sheet MCP tools.

Both preview a sheet without touching the project and apply it as one undo step that cuts the narration
and lays the picture; the sheet is saved next to the project and read back the next time.
"""
import asyncio
import json

import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.timeline import cut_ai, cut_compile as cc, cut_sheet as cs

from .studio_layers import studio

CUES = (StudioCue('a', 0, 380, '第一句'), StudioCue('b', 520, 900, '第二句'))


def sheet_for(page):
    film = page.project.media.path
    return {'format': cs.FORMAT, 'title': '测试', 'fps': 25, 'size': [480, 270],
            'media': {'film': {'path': film, 'note': '测试片'}},
            'narration': {'drop': [{'vo_from': 0.4, 'vo_to': 0.5, 'why': '停顿'}]},
            'shots': [{'id': 's1', 'picture': [{'media': 'film', 'in': 0, 'audio': 'off'}], 'reason': '开头'},
                      {'id': 's2', 'at': {'cue': 'b'}, 'picture': [{'media': 'film', 'in': 0.2, 'audio': 'off'}],
                       'layers': [{'kind': 'title', 'text': '字卡', 'at': 0, 'dur': 'shot'}],
                       'reason': '第二句', 'quote': '第二句'}],
            'end': {'cue': 'b', 'edge': 'end', 'offset': 0.2}}


def tracks(page):
    return sorted(track.name for track in page.project.video_tracks)


@pytest.fixture
def mcp(tmp_path, monkeypatch):
    from PySide6.QtCore import QObject
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path / 'settings')
    with studio(tmp_path, monkeypatch, cues=CUES) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()

        def call(method, **params):
            params.setdefault('project_id', page.project.project_id)
            params.setdefault('revision', bridge.revision)
            return bridge._production_call(method, params)
        yield page, bridge, call
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')


def test_the_cut_tools_are_listed():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production_cut import CUT_OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert CUT_OPERATIONS <= set(tools)
    assert tools['get_cut_context'].annotations.read_only_hint
    assert not tools['apply_cut_sheet'].annotations.read_only_hint
    assert {'project_id', 'revision', 'sheet', 'action'} <= set(tools['apply_cut_sheet'].input_schema['properties'])


def test_mcp_previews_then_applies_as_one_undo_step(mcp):
    page, bridge, call = mcp
    context = call('get_cut_context')
    assert context['sheet'] is None and '第二句' in context['transcript'] and '2byteasr-cut/1' in context['format_guide']
    before, steps = tracks(page), page.undo_stack.count()
    shown = call('apply_cut_sheet', sheet=sheet_for(page), action='preview')
    assert not shown['applied'] and 's2' in shown['preview'] and '「第二句」' in shown['preview']
    assert page.undo_stack.count() == steps and tracks(page) == before
    with pytest.raises(BridgeError) as stale:
        call('apply_cut_sheet', sheet=sheet_for(page), action='apply', revision=bridge.revision - 1)
    assert stale.value.code == 'stale_revision'
    done = call('apply_cut_sheet', sheet=sheet_for(page), action='apply')
    assert done['applied'] and done['shots'] == 2 and done['dropped_s'] == pytest.approx(0.1, abs=0.02)
    assert page.undo_stack.count() == steps + 1
    assert {'画面', '字卡'} <= set(tracks(page))
    cue_b = next(cue for cue in page.project.cues if cue.id == 'b')
    assert cue_b.start_ms == pytest.approx(420, abs=20)                  # moved up by the cut pause
    saved = json.loads(cc.sidecar_path(page.project_path).read_text(encoding='utf-8'))
    assert saved['compiled']['shots']['s2'][0] == pytest.approx(cue_b.start_ms, abs=40)
    again = call('get_cut_context')
    assert again['sheet']['shots'][1]['id'] == 's2' and '字卡' in again['timeline']
    page.undo_stack.undo()
    assert tracks(page) == before
    assert next(cue for cue in page.project.cues if cue.id == 'b').start_ms == 520


def test_a_bad_sheet_changes_nothing_even_after_the_narration_was_cut(mcp):
    page, _bridge, call = mcp
    steps, before = page.undo_stack.count(), tracks(page)
    unknown = sheet_for(page)
    unknown['shots'][1]['picture'][0]['media'] = 'nowhere'
    with pytest.raises(BridgeError) as error:
        call('apply_cut_sheet', sheet=unknown, action='apply')
    assert error.value.code == 'bad_sheet' and 'nowhere' in str(error.value)
    lost = sheet_for(page)                  # passes the format check; the anchor fails once the narration is cut
    lost['shots'].append({'id': 's3', 'at': {'cue': 'zzz'}})
    with pytest.raises(BridgeError) as error:
        call('apply_cut_sheet', sheet=lost, action='apply')
    assert error.value.code == 'bad_sheet' and 'zzz' in str(error.value)
    assert page.undo_stack.count() == steps and tracks(page) == before
    assert next(cue for cue in page.project.cues if cue.id == 'b').start_ms == 520
    assert not cc.sidecar_path(page.project_path).exists()


def cut_only(*stretches):
    return {'format': cs.FORMAT, 'narration': {'drop': [{'vo_from': a, 'vo_to': b, 'why': '停顿'} for a, b in stretches]}}


def test_a_recording_is_cut_and_the_answers_say_where_and_how_long(mcp):
    """The film itself is the material: no shots. A cut does not come back by leaving it out of the sheet."""
    page, _bridge, call = mcp
    guide = call('get_cut_context')['format_guide']
    assert 'transcript 第三列' in guide and '不用写 shots' in guide and 'Ctrl+Z' in guide
    shown = call('apply_cut_sheet', sheet=cut_only((.5, .9)))
    assert shown['warnings'] == [] and shown['length_s'] == pytest.approx(.6, abs=.05)
    assert '00:00.5–00:00.9（录像 00:00.5–00:00.9）' in shown['preview'] and 'b「第二句」' in shown['preview']
    done = call('apply_cut_sheet', sheet=cut_only((.5, .9)), action='apply')
    assert done['shots'] == 0 and done['warnings'] == [] and done['length_s'] == shown['length_s']
    sheet = call('get_cut_context')['sheet']
    sheet['narration'] = {'drop': []}
    sheet['shots'] = [{'reason': '想把那段放回来'}]
    for action in ('preview', 'apply'):
        line, = call('apply_cut_sheet', sheet=sheet, action=action)['warnings']
        assert '00:00.5–00:00.9' in line and 'Ctrl+Z' in line and '用户' in line


def test_the_context_tells_what_the_person_did_to_the_other_tools_edits(mcp):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    page, _bridge, call = mcp
    film = page.project.video_tracks[0].clips[0].id
    faded, made = call('set_clip_transform', clip_id=film, opacity=.5), call('create_adjustment_layer', start_s=.1, end_s=.5)
    assert call('get_cut_context')['hand_changes'] == {}

    def by_hand(working):
        working.video_tracks = [track for track in working.video_tracks if track.id != made['track_id']]
        next(clip for track in working.video_tracks for clip in track.clips if clip.id == film).transform.opacity = .8
    page.undo_stack.push(media_graph_command(page.project, '手改', by_hand))
    assert call('get_cut_context')['hand_changes'] == {
        faded['edit_id']: '调整位置和大小：用户后来动过它（透明度）', made['edit_id']: '加调整图层：用户后来把它删掉了'}


class FakeProvider:
    def __init__(self, replies):
        self.replies, self.asked = list(replies), []

    def complete(self, messages, **kwargs):
        self.asked.append((messages, kwargs))
        return self.replies.pop(0)


def test_the_window_indexes_asks_previews_and_applies(tmp_path, monkeypatch):
    from twobyteasr.studio.ai_cut_ui import AiCutDialog
    from twobyteasr.studio import ai_actions
    from .test_w2e_object_mask_and_tracking import await_gui
    assert ai_actions.BY_ID['ai_cut'].title == 'AI 剪辑…'
    with studio(tmp_path, monkeypatch, cues=CUES) as page:
        good = sheet_for(page)
        broken = dict(good, shots=[dict(good['shots'][0], picture=[{'media': 'gone', 'in': 0}])])
        revised = json.loads(json.dumps(good))
        revised['shots'][1]['layers'][0]['text'] = '新字卡'
        revised['note'] = '只把 s2 的字卡改成「新字卡」'
        provider = FakeProvider(['好的：\n```json\n' + json.dumps(broken, ensure_ascii=False) + '\n```',
                                 json.dumps(good, ensure_ascii=False), json.dumps(revised, ensure_ascii=False)])
        dialog = AiCutDialog(page, page.project_path, provider_factory=lambda: provider)
        dialog._add_item(page.project.media.path)
        dialog.ocr.setChecked(False)
        dialog.brief.setPlainText('第二句配字卡')
        dialog.start()
        await_gui(lambda: dialog._job is None and dialog.apply_button.isEnabled(), lambda: dialog.status.text(),
                  seconds=60)
        assert len(provider.asked) == 2                                  # the first sheet went back with its problems
        first, kwargs = provider.asked[0]
        assert kwargs['operation_kind'] == cut_ai.OPERATION and '第二句配字卡' in first[-1]['content']
        assert '镜头切点' in first[-1]['content']                         # the footage index went along
        assert 'gone' in provider.asked[1][0][-1]['content']
        assert (cut_ai.footage_dir(page.project_path) / 'film' / 'index.json').is_file()
        cards = dialog.board.cards
        assert [card.id for card in cards] == ['s1', 's2'] and cards[1].titles == ['字卡']
        assert not any(card.changed for card in cards)                  # a first sheet has nothing to compare with
        await_gui(lambda: len(dialog.board.pictures) == 2, lambda: str(dialog.board.pictures), seconds=30)
        steps = page.undo_stack.count()
        dialog.apply()
        assert page.undo_stack.count() == steps + 1 and '画面' in tracks(page)
        sidecar = cc.sidecar_path(page.project_path)
        applied = sidecar.read_bytes()
        saved = json.loads(applied.decode('utf-8'))
        assert saved['brief'] == '第二句配字卡' and 'compiled' in saved
        assert [turn['who'] for turn in saved['conversation']] == ['user', 'ai']

        dialog.brief.setPlainText('s2：字卡改成「新字卡」')               # the next round builds on the timeline
        dialog.start()
        await_gui(lambda: dialog._job is None and dialog.apply_button.isEnabled(), lambda: dialog.status.text(),
                  seconds=60)
        asked = provider.asked[2][0][-1]['content']
        assert '之前几轮' in asked and '第二句配字卡' in asked and '"字卡"' in asked
        assert '"conversation"' not in asked and '"compiled"' not in asked
        assert [card.id for card in dialog.board.cards if card.changed] == ['s2']
        assert dialog.filter_buttons['changed'].text() == 'AI 改了 1'
        assert '只把 s2 的字卡' in dialog.conversation[-1]['text']
        dialog.apply()
        assert json.loads(sidecar.read_text(encoding='utf-8'))['shots'][1]['layers'][0]['text'] == '新字卡'
        page.undo_stack.undo()                                          # the sheet file goes back with the timeline
        assert sidecar.read_bytes() == applied
        page.undo_stack.undo()
        assert not sidecar.exists()
        page.undo_stack.redo()
        assert sidecar.read_bytes() == applied
        dialog.close()


def test_a_sheet_is_not_put_on_another_project_opened_meanwhile(tmp_path, monkeypatch):
    """2026-12-23: the window stays open when the workbench opens another project; its sheet is about the first film."""
    from copy import deepcopy
    from types import SimpleNamespace
    from twobyteasr.studio.ai_cut_ui import AiCutDialog
    with studio(tmp_path, monkeypatch, cues=CUES) as page:
        dialog = AiCutDialog(page, page.project_path, provider_factory=lambda: pytest.fail('asked the AI about another film'))
        assert dialog.show_sheet(sheet_for(page))
        other, steps = deepcopy(page.project), page.undo_stack.count()
        dialog.page = SimpleNamespace(project=other, project_path=tmp_path/'另一个.2byteproj', undo_stack=page.undo_stack)
        dialog.apply()
        dialog.brief.setPlainText('换个开头')
        dialog.start()
        assert dialog.status.text() == '工作台已经换了工程' and dialog._job is None and dialog.sheet is not None
        assert page.undo_stack.count() == steps and not cc.sidecar_path(page.project_path).exists()
        assert [len(track.clips) for track in other.video_tracks] == [len(track.clips) for track in page.project.video_tracks]
        dialog.page = page                              # it is open again
        dialog.apply()
        assert page.undo_stack.count() == steps + 1 and cc.sidecar_path(page.project_path).is_file()
        dialog.close()
