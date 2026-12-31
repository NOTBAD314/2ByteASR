"""代理交接：外部做好的画面和字幕外观直接进工程，进去照样能改（2026-12-14）。

``timeline.agent_handoff`` 是 ``--ai-cut new / style / overlay / lottie`` 和 MCP 的
``create_media_project / set_caption_style / add_overlay_clip / import_lottie`` 共用的实现。
"""
import asyncio
import json
import subprocess
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.timeline import agent_handoff as ah

LOTTIE = Path(__file__).parent / 'fixtures' / 'lottie' / 'shapes.json'
CSS = ('.wt-cue { position: absolute; inset: 0; width: 100%; height: 100%; }\n'
       '.bar { position: absolute; left: 50%; bottom: 6%; transform: translateX(-50%); '
       'animation: bar-in .3s ease-out both, bar-out .3s ease-in both; animation-delay: 0s, calc(var(--wt-dur) - .3s); }\n'
       '.txt { font-family: var(--wt-font); font-size: var(--wt-size); color: #FFFFFF; }\n'
       '@keyframes bar-in { from { opacity: 0; } to { opacity: 1; } }\n'
       '@keyframes bar-out { from { opacity: 1; } to { opacity: 0; } }')
THEME = {'schema': '2byte.web-visual-theme', 'version': 1, 'name': '测试字幕条',
         'palette': {'primary': '#36E2FF', 'text': '#FFFFFF'},
         'cueHtml': '<div class="bar"><span class="txt">{{words}}</span></div>', 'cueCss': CSS}
MOVED = dict(THEME, cueCss=CSS.replace('.wt-cue { position: absolute; inset: 0; width: 100%; height: 100%; }',
                                       '.wt-cue { position: absolute; left: 50%; bottom: 7%; }'))


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def files(tmp_path_factory):
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    ffmpeg, folder = str(studio_ffmpeg_path()), tmp_path_factory.mktemp('handoff')
    run = lambda *args: subprocess.run([ffmpeg, '-v', 'error', '-y', *args], check=True, timeout=60)
    run('-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30:duration=6', '-f', 'lavfi', '-i',
        'sine=frequency=440:duration=6', '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
        '-b:a', '256k', str(folder / 'clip.mp4'))
    run('-f', 'lavfi', '-i', 'color=c=red@0.5:size=160x90:rate=30:duration=2,format=rgba', '-c:v', 'ffv1',
        '-pix_fmt', 'bgra', str(folder / 'ring.mkv'))
    try:        # not every FFmpeg build has libvpx
        run('-f', 'lavfi', '-i', 'color=c=red@0.5:size=160x90:rate=30:duration=2,format=yuva420p', '-c:v',
            'libvpx-vp9', '-pix_fmt', 'yuva420p', str(folder / 'ring.webm'))
    except subprocess.CalledProcessError:
        pass
    (folder / 'clip.srt').write_text('1\n00:00:00,500 --> 00:00:02,000\n第一句\n\n2\n00:00:02,500 --> 00:00:04,000\n'
                                     '第二句\n\n3\n00:00:04,500 --> 00:00:05,800\n第三句\n', encoding='utf-8')
    (folder / 'theme.json').write_text(json.dumps(THEME, ensure_ascii=False), encoding='utf-8')
    return folder


def made(files, **changes):
    project, report = ah.new_project(files / 'clip.mp4', subtitles=[files / 'clip.srt'], **changes)
    return project, report


def test_style_values_list_every_problem_and_change_nothing():
    with pytest.raises(ah.HandoffError) as caught:
        ah.style_values({'font_size': 900, 'primary_color': 'red', 'alignment': 12, 'position_x': 5000, 'nope': 1},
                        (1280, 720))
    text = '\n'.join(caught.value.problems)
    assert len(caught.value.problems) == 5
    assert 'nope' in text and 'font_size' in text and '#RRGGBB' in text and 'alignment' in text and 'position_x' in text
    assert ah.style_values({'font_size': 54, 'primary_color': '#f4f1ea', 'bold': True}, (1280, 720)) == {
        'font_size': 54.0, 'primary_color': '#F4F1EA', 'bold': True}


def test_a_new_project_has_the_captions_and_the_web_theme_and_keeps_them(app, files, tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project, report = made(files, style={'font_size': 40, 'margin_v': 30}, theme=THEME)
    assert (report['width'], report['height'], report['duration_s']) == (320, 180, 6.0)
    assert report['subtitles']['cues'] == 3 and report['look']['web_theme'] == '测试字幕条'
    assert not report['look']['warnings']
    assert [cue.text for cue in project.cues] == ['第一句', '第二句', '第三句']
    assert {cue.style_id for cue in project.cues} == {'default'}
    recipe = project.style_recipes['default']
    assert recipe['engine'] == 'remotion' and recipe['webTheme']['name'] == '测试字幕条'
    style = next(item for item in project.styles if item.id == 'default')
    assert (style.font_size, style.margin_v) == (40, 30)
    again = load_project(save_project(project, tmp_path / 'p.2byteproj'))
    assert again.style_recipes['default']['webTheme']['cueHtml'] == THEME['cueHtml']
    assert [cue.text for cue in again.cues] == ['第一句', '第二句', '第三句']


def test_a_theme_that_moves_the_host_box_is_taken_with_a_warning_and_none_takes_it_off(app, files):
    project, _report = made(files)
    look = ah.look_change(project, theme=MOVED)
    assert 'webTheme' in look.changed
    assert any('.wt-cue' in warning and 'bottom' in warning for warning in look.warnings)
    ah.apply_look(project, look)
    assert 'webTheme' in project.style_recipes['default']
    off = ah.look_change(project, theme=None)
    assert off.changed == ['webTheme'] and 'default' not in off.style_recipes


def test_a_look_is_one_undo_step(app, files):
    from PySide6.QtGui import QUndoStack
    project, _report = made(files)
    before = next(item for item in project.styles if item.id == 'default').font_size
    stack = QUndoStack()
    stack.push(ah.look_command(project, ah.look_change(project, style={'font_size': 77}, theme=THEME)))
    assert next(item for item in project.styles if item.id == 'default').font_size == 77
    assert project.style_recipes['default']['webTheme']['name'] == '测试字幕条'
    stack.undo()
    assert next(item for item in project.styles if item.id == 'default').font_size == before
    assert 'default' not in project.style_recipes


def test_media_probing_records_the_alpha_channel(files):
    from twobyteasr.media.media_ingest import alpha_notice
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    ring = GLOBAL_MEDIA_SERVICE.metadata(files / 'ring.mkv')
    assert (ring.alpha, ring.pixel_format) == ('yes', 'bgra')
    assert GLOBAL_MEDIA_SERVICE.metadata(files / 'clip.mp4').alpha == ''
    if (files / 'ring.webm').is_file():
        assert GLOBAL_MEDIA_SERVICE.metadata(files / 'ring.webm').alpha == 'lost'
    assert 'WebM' in alpha_notice('ring.webm', 'lost') and alpha_notice('ring.mkv', 'yes') == ''


def test_an_overlay_is_one_undo_step_on_its_own_track(app, files):
    project, _report = made(files)
    command, info = ah.overlay_command(project, files / 'ring.mkv', start_s=1, position=(0.25, 0.5), scale=0.5,
                                       opacity=0.8)
    command.redo()
    assert (info['track'], info['alpha'], info['pixel_format'], info['warnings']) == ('叠加', 'yes', 'bgra', [])
    assert (info['start_s'], info['in_s']) == (1.0, 0.0) and abs(info['end_s'] - 3.0) < 0.05
    track = next(item for item in project.video_tracks if item.id == info['track_id'])
    clip = next(item for item in track.clips if item.id == info['clip_id'])
    assert (clip.transform.position_x, clip.transform.scale_x, clip.transform.opacity) == (0.25, 0.5, 0.8)
    assert project.video_tracks.index(track) > 0 and not clip.audio_enabled
    second, info2 = ah.overlay_command(project, files / 'ring.mkv', start_s=2)
    second.redo()
    assert info2['track'] == '叠加 2'                       # the first one is busy from 1 to 3 s
    second.undo()
    command.undo()
    assert not any(item.clips for item in project.video_tracks if item.name.startswith('叠加'))
    with pytest.raises(ah.HandoffError, match='in_s'):
        ah.overlay_command(project, files / 'ring.mkv', in_s=20)
    with pytest.raises(ah.HandoffError) as caught:
        ah.overlay_command(project, files / 'ring.mkv', scale=0, fit='zoom', opacity=2)
    assert len(caught.value.problems) == 3


def test_webm_alpha_is_placed_with_a_plain_warning(app, files):
    if not (files / 'ring.webm').is_file():
        pytest.skip('这个 FFmpeg 没有 libvpx')
    project, _report = made(files)
    _command, info = ah.overlay_command(project, files / 'ring.webm')
    assert info['alpha'] == 'lost' and any('WebM' in warning for warning in info['warnings'])


def test_lottie_comes_in_as_layers(app, files):
    project, _report = made(files)
    command, info = ah.lottie_command(project, LOTTIE, start_s=2)
    command.redo()
    assert info['layers'] >= 1 and info['clips'] and info['start_s'] == 2.0
    clip_ids = {row['clip_id'] for row in info['clips']}
    assert clip_ids <= {clip.id for track in project.video_tracks for clip in track.clips}
    command.undo()
    assert not clip_ids & {clip.id for track in project.video_tracks for clip in track.clips}


def test_the_command_line_builds_styles_and_overlays_and_refuses_bad_values(app, files, tmp_path, capsys):
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.timeline.cut_cli import main
    project = tmp_path / 'cli' / 'cli.2byteproj'
    assert main(['new', str(files / 'clip.mp4'), '--out', str(project), '--subtitles', str(files / 'clip.srt'),
                 '--size', '44', '--color', '#F4F1EA']) == 0
    assert main(['new', str(files / 'clip.mp4'), '--out', str(project)]) != 0       # never overwrites
    assert main(['style', '--project', str(project), '--theme', str(files / 'theme.json')]) == 0
    assert main(['overlay', str(files / 'ring.mkv'), '--project', str(project), '--at', '1', '--pos', '0.7,0.3',
                 '--scale', '0.5']) == 0
    capsys.readouterr()
    refused = tmp_path / 'cli' / 'refused.2byteproj'
    assert main(['style', '--project', str(project), '--out', str(refused), '--size', '900', '--color', 'red']) == 2
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert said['ok'] is False and len(said['problems']) == 2 and not refused.exists()
    saved = load_project(project)
    assert saved.style_recipes['default']['webTheme']['name'] == '测试字幕条'
    assert next(item for item in saved.styles if item.id == 'default').font_size == 44
    overlay = next(track for track in saved.video_tracks if track.name == '叠加')
    assert overlay.clips[0].transform.position_x == 0.7 and len(saved.cues) == 3


def test_sound_split_by_other_tracks_is_one_sound_again():
    from twobyteasr.timeline.cut_cli import _joined_sound
    piece = dict(source_path='a.mp4', stream_index=0, stream_start_ms=0., gain_db=0., playback_rate=1.)
    mix = [dict(piece, timeline_in_ms=a, timeline_out_ms=b, source_in_ms=a, source_out_ms=b)
           for a, b in ((3000, 7000), (0, 3000), (7000, 12000))]
    assert [(m['timeline_in_ms'], m['timeline_out_ms'], m['source_in_ms']) for m in _joined_sound(mix)] == [(0, 12000, 0)]
    moved = mix + [dict(piece, timeline_in_ms=12000, timeline_out_ms=13000, source_in_ms=20000, source_out_ms=21000)]
    assert len(_joined_sound(moved)) == 2                    # a jump in the source is a cut
    louder = [dict(mix[0], gain_db=3.)] + mix[1:]
    assert len(_joined_sound(louder)) == 3
    assert _joined_sound([dict(mix[1], track_muted=True)]) == []


# ---------------------------------------------------------------- MCP

@pytest.fixture
def mcp(tmp_path, monkeypatch):
    from PySide6.QtCore import QObject
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    from .studio_layers import studio
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path / 'settings')
    with studio(tmp_path, monkeypatch) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()

        def call(method, **params):
            return bridge._production_call(method, dict(params, project_id=page.project.project_id,
                                                        revision=bridge.revision))
        yield page, bridge, call
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')


def test_the_handoff_tools_are_listed():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production_handoff import HANDOFF_OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert HANDOFF_OPERATIONS == {'set_caption_style', 'add_overlay_clip', 'import_lottie',
                                  'generate_caption_theme', 'import_caption_theme', 'export_caption_theme'} and HANDOFF_OPERATIONS <= set(tools)
    assert {'subtitles', 'style', 'theme', 'style_id'} <= set(tools['create_media_project'].input_schema['properties'])
    assert not tools['add_overlay_clip'].annotations.read_only_hint


def test_mcp_style_overlay_and_lottie_are_undoable_and_checked(mcp, files):
    from twobyteasr.local_mcp.mcp_bridge import BridgeError
    from twobyteasr.timeline import edit_ledger
    page, _bridge, call = mcp
    stack = page.undo_stack.count()
    done = call('set_caption_style', style={'font_size': 30}, theme=THEME)
    assert done['undoable'] and done['web_theme'] == '测试字幕条' and page.undo_stack.count() == stack + 1
    assert page.project.style_recipes['default']['webTheme']['name'] == '测试字幕条'
    page.undo_stack.undo()
    assert 'default' not in page.project.style_recipes
    with pytest.raises(BridgeError) as caught:
        call('set_caption_style', style={'font_size': 9000, 'primary_color': 'red'})
    assert caught.value.code == 'bad_params' and 'font_size' in str(caught.value)
    assert page.undo_stack.count() == stack + 1 and page.undo_stack.index() == stack
    with pytest.raises(BridgeError) as caught:
        call('add_overlay_clip', media_path='ring.mkv')
    assert caught.value.code == 'out_of_scope'
    placed = call('add_overlay_clip', media_path=str(files / 'ring.mkv'), start_s=0.1, position=[0.3, 0.6], scale=0.4)
    assert placed['alpha'] == 'yes' and placed['track'] == '叠加'
    clip = next(c for t in page.project.video_tracks for c in t.clips if c.id == placed['clip_id'])
    assert (clip.transform.position_x, clip.transform.scale_x) == (0.3, 0.4)
    assert page.undo_stack.count() == stack + 1
    row, = edit_ledger.rows(page.project)
    assert (row['id'], row['what'], row['clips']) == (placed['edit_id'], '叠加画面：ring', [placed['clip_id']])
    page.undo_stack.undo()
    assert not any(c.id == placed['clip_id'] for t in page.project.video_tracks for c in t.clips)
    assert call('list_edits')['edits'] == []
    lottie = call('import_lottie', path=str(LOTTIE), start_s=0)
    assert lottie['layers'] >= 1 and lottie['undoable'] and page.undo_stack.count() == stack + 1
    row, = edit_ledger.rows(page.project)
    assert row['id'] == lottie['edit_id'] and set(row['clips']) == {item['clip_id'] for item in lottie['clips']}
    assert call('withdraw_edits', ids=[row['id']])['withdrawn'] == [row['id']]
    assert not {item['clip_id'] for item in lottie['clips']} & {c.id for t in page.project.video_tracks for c in t.clips}
    page.undo_stack.undo()
    page.undo_stack.undo()
