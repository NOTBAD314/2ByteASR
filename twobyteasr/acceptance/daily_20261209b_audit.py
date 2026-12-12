"""Real-window check of the second 2026-12-09 daily: what it adds on top of the daily of 02:36.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261209b`` (isolated data, offline, from
``scripts/verify_daily_20261209b_headed.py``; source or frozen). A generated project of 60 captions on
a two-minute 720p clip, with a test pack of an invented game beside it (``pack.zip``).

* 字幕列表双击直改: the row opens an editor in place, Enter writes one undo step.
* Looks 工作室: the frame and the strip's pictures arrive, a card changes the picture, the window
  has its own frame (the top bar is the title area with the window buttons, no 九宫格), 确定 as one
  undo step.
* 图层 (as an outside AI asks through MCP): a control layer, the clip and a caption following it,
  crop and wiggle, as one undo step; playback goes on with them.
* 嵌套序列: two colour blocks become one nest and its picture file is written.
* 官方辞典: the pack is read (zstd in pure Python, SQLite) and searched.

Picture effects, transitions, caption motions and the 章节进度条 are checked by the
``effect-playback`` scenario, 后台导出 by ``background-export``.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    hook = sys.excepthook

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def shot(widget, name):
        widget.grab().save(str(output / name))

    def main_clip(page):
        track = page.project.video_tracks[0]
        return track, track.clips[0]

    def clip_now(page, clip_id):
        return next(clip for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)

    # ------------------------------------------------------------------ 字幕列表双击直改
    def inline_edit(page):
        page._set_cue_list_view('reading', remember=False)
        page.timeline.set_subtitle_layer('original')
        cue = page.project.cues[4]
        index = page.cue_model.index(page.cue_model.row_for_cue_id(cue.id), 3)
        page.cue_table.scrollTo(index)
        settle(300)
        point = page.cue_table.visualRect(index).center()
        steps = page.undo_stack.index()
        QTest.mouseClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseDClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        settle(300)
        editor = getattr(page, '_list_inline_editor', None)
        opened = editor is not None and editor.is_open and editor.cue_id == cue.id
        check('list: a double-click edits the caption in its row, no card on the picture',
              opened and getattr(page, '_caption_draft', None) is None)
        if not opened:
            return
        field = editor.fields['original']
        field.selectAll()
        field.insertPlainText('第 5 句在列表里直接改好了')   # QTest.keyClicks takes ASCII only (Qt asserts on others)
        shot(window, 'inline-edit.png')
        QTest.keyClick(field, Qt.Key.Key_Return)
        settle(300)
        now = next(c for c in page.project.cues if c.id == cue.id).text
        check('list: Enter writes the text as one undo step', now == '第 5 句在列表里直接改好了'
              and page.undo_stack.index() == steps + 1 and not editor.is_open, dict(text=now))

    # ------------------------------------------------------------------ Looks 工作室
    def looks_studio(page):
        from ..playback import looks_engine as looks
        from ..studio import looks_studio_dialog
        track, clip = main_clip(page)
        page._video_clip_selected(track.id, clip.id)
        page.timeline.playhead_ms = 20_000
        settle(300)
        steps = page.undo_stack.index()
        began = time.monotonic()
        dialog = looks_studio_dialog.open_looks_studio(page)
        check('looks: the studio opens on the selected clip', dialog is not None)
        if dialog is None:
            return
        try:
            ready = settle(30000, until=lambda: dialog.picture is not None and dialog.canvas.after is not None
                           and len(dialog.grid.thumbs) >= len(dialog.library.looks()))
            result['metrics']['looks_ready_s'] = round(time.monotonic() - began, 2)
            check('looks: the frame is read and every card of the strip has its picture', ready,
                  dict(cards=len(dialog.grid.thumbs), looks=len(dialog.library.looks())))
            grid = dialog.grid
            grid.scrollTo(grid.index_of('teal-orange'))
            settle(200)
            before = dialog.canvas.after
            QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=grid.visualRect(grid.index_of('teal-orange')).center())
            changed = settle(15000, until=lambda: dialog.draft.spec.get('preset') == 'teal-orange'
                             and dialog.canvas.after is not None and dialog.canvas.after is not before)
            check('looks: a card changes the look and the big picture', changed, dialog.title.text())
            shot(dialog, 'looks-studio.png')
            bar, buttons = dialog.top_bar, dialog.window_buttons
            check('looks: its own frame, the top bar is the title area with minimise, maximise and close, no 九宫格',
                  bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint) and dialog.chrome.title_areas == [bar]
                  and buttons.parent() is bar and all(button.isVisible() for button in
                                                      (buttons.minimize_button, buttons.maximize_button, buttons.close_button))
                  and not hasattr(dialog, 'mode') and not hasattr(dialog, 'wall'))
            QTest.mouseClick(dialog.ok_button, Qt.MouseButton.LeftButton)
            settle(500)
            written = clip_now(page, clip.id).effects.get(looks.KEY) or {}
            check('looks: 确定 writes the look as one undo step', written.get('preset') == 'teal-orange'
                  and page.undo_stack.index() == steps + 1, dict(preset=written.get('preset'), tools=sorted(written.get('tools', {}))))
        finally:
            if getattr(page, '_looks_studio', None) is not None:
                page._looks_studio.reject()
                settle(300)

    # ------------------------------------------------------------------ 图层（MCP 编排）
    def layers(page):
        from ..local_mcp import mcp_common as common
        from ..local_mcp.mcp_bridge import McpBridge
        from ..timeline import parenting
        track, clip = main_clip(page)
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()
        steps = page.undo_stack.index()
        cue = page.project.cues[1]
        try:
            done = bridge._production_call('run_edit_plan', dict(
                project_id=page.project.project_id, revision=bridge.revision, label='AI 编排', steps=[
                    {'tool': 'create_adjustment_layer', 'args': {'start_s': 0, 'end_s': 30, 'affect_below': False}},
                    {'tool': 'set_parent', 'args': {'track_id': track.id, 'clip_id': clip.id, 'parent_clip_id': '@1'}},
                    {'tool': 'set_parent', 'args': {'cue_ids': [cue.id], 'parent_clip_id': '@1'}},
                    {'tool': 'set_clip_transform', 'args': {'track_id': '@1', 'clip_id': '@1', 'rotation': 8}},
                    {'tool': 'set_clip_crop', 'args': {'track_id': track.id, 'clip_id': clip.id, 'left': 10, 'bottom': 6}},
                    {'tool': 'set_motion_modifier', 'args': {'track_id': track.id, 'clip_id': clip.id,
                                                             'group': 'position', 'kind': 'wiggle'}}]))
        finally:
            if getattr(bridge, '_production', None) is not None:
                bridge._production.stop('acceptance')
        settle(500)
        control_id = done['steps'][0]['clip_id']
        moved = clip_now(page, clip.id)
        check('layers: an outside AI plan of six steps is one undo step',
              page.undo_stack.index() == steps + 1 and page.undo_stack.undoText() == 'AI 编排', page.undo_stack.undoText())
        check('layers: the clip follows the control layer, cropped, with wiggle',
              (moved.effects.get(parenting.KEY) or {}).get('clip_id') == control_id
              and (moved.effects.get('crop') or {}).get('left') == 10.,
              dict(keys=sorted(moved.effects)))
        page.volume_slider.setValue(0)
        page._seek(2.0)
        settle(1500)
        page._toggle_playback()
        playing = settle(10000, until=lambda: not page.video._paused)
        first = page.timeline.playhead_ms
        settle(3000)
        check('layers: playback goes on with the control layer, crop and wiggle',
              playing and page.timeline.playhead_ms > first + 1500, (first, page.timeline.playhead_ms))
        shot(window, 'layers-playing.png')
        page._toggle_playback()
        settle(800)

    # ------------------------------------------------------------------ 嵌套序列
    def nest(page):
        from ..studio.nested_sequence_ui import nest_selection
        from ..timeline import nested_sequences as nests
        from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import update_video_clip_transform

        def clips():
            return {clip.id: track.id for track in page.project.video_tracks for clip in track.clips}

        def matte(colour, **transform):
            before = set(clips())
            page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('matte', first=colour, width=1280, height=720,
                                                                                    duration_ms=4000), 40_000, ''))
            made = next(identity for identity in clips() if identity not in before)
            page.undo_stack.push(media_graph_command(page.project, 'place', lambda working: update_video_clip_transform(
                working, clips()[made], made, transform)))
            return made

        red = matte('#e03030', position_x=.3, position_y=.4, scale_x=.4, scale_y=.4)
        green = matte('#30c050', position_x=.55, position_y=.55, scale_x=.3, scale_y=.3, opacity=.7)
        page.timeline.playhead_ms = 41_000
        began = time.monotonic()
        info = nest_selection(page, {red, green})
        record = nests.record_of(page.project, info['sequence_id']) if info else None
        picture = Path((record or {}).get('render', {}).get('path') or '')
        written = settle(60000, until=lambda: picture.is_file() and picture.stat().st_size > 0)
        result['metrics']['nest_s'] = round(time.monotonic() - began, 2)
        check('nest: two colour blocks become one nest and its picture file is written', record is not None and written,
              dict(path=str(picture), bytes=picture.stat().st_size if picture.is_file() else 0))
        page._seek(41.5)
        settle(1500)
        shot(window, 'nest.png')

    # ------------------------------------------------------------------ 官方辞典
    def dictionary(_page):
        from ..glossary.official_dictionary_ui import OfficialDictionaryDialog
        pack = project_path.parent / 'pack.zip'
        dialog = OfficialDictionaryDialog(window, library_name='星槎物语')
        dialog.show()
        try:
            settle(500)
            began = time.monotonic()
            dialog.import_bundle(str(pack))
            imported = settle(60000, until=lambda: dialog._job is None and dialog.list.count() == 1)
            result['metrics']['dictionary_import_s'] = round(time.monotonic() - began, 2)
            check('dictionary: the test pack is read into the list', imported and '307' in dialog.list.item(0).text(),
                  dialog.list.item(0).text() if dialog.list.count() else None)
            dialog.search.setText('云')
            settle(600)
            first = dialog.table.item(0, 0).text() if dialog.table.rowCount() else ''
            check('dictionary: a search finds the name with its forms', '云雀' in first and 'ヒバリ' in first, first)
            shot(dialog, 'dictionary.png')
        finally:
            dialog.close()
            settle(300)

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page = studio()
                settle(4000)
                for step in (inline_edit, looks_studio, layers, nest, dictionary):
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    save()
                shot(window, 'studio.png')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
