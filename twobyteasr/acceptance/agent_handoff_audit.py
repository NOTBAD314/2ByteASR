"""Real-window check of agent handoff (2026-12-14): a project built only with ``--ai-cut new / style / overlay`` opens
in the Studio, and the overlay clips and the themed captions are still edited with the Studio's own controls.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=agent-handoff`` (isolated data, offline, from
``scripts/verify_agent_handoff_headed.py``). The user's pointer and keyboard are never used.

* O: the overlay track sits above V1 with both transparent clips; selecting one fills the transform card, a new
  position typed into it is one undo step, undo puts it back.
* C: the caption style keeps its web theme; a caption selected shows the style's size in the style card, a new
  size is one undo step and the web theme stays on the style.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, opened_studio = sys.excepthook, []
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def opened():
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        page = window.studio_page
        window.open_studio_project(str(path))
        ready = wait(120000, lambda: page.project is not None and page.isVisible()
                     and not window._studio_loading_session.active and page._readiness.ready)
        check('工程在工作台里打开', ready)
        if ready:
            opened_studio.append(page)
            page.volume_slider.setValue(0)
        return page if ready else None

    def overlay(page):
        tracks = page.project.video_tracks
        lane = next((track for track in tracks if track.name == '叠加'), None)
        check('O: 「叠加」轨在 V1 上面，两段透明素材都在',
              lane is not None and tracks.index(lane) > 0 and len(lane.clips) == 2,
              [(track.name, len(track.clips)) for track in tracks])
        if lane is None or not lane.clips:
            return
        clip = lane.clips[0]
        page._seek(clip.timeline_in_ms / 1000 + 1.5)
        page._video_clip_selected(lane.id, clip.id)
        wait(1500)
        track, chosen = page._selected_video_clip()
        shown = page.video_position_x.value()
        check('O: 选中叠加片段，变换卡片显示它的位置', chosen is not None and chosen.id == clip.id
              and page.video_position_x.isEnabled() and abs(shown - clip.transform.position_x * 100) < 0.6,
              dict(shown=shown, stored=clip.transform.position_x))
        shot('o-selected')
        steps = page.undo_stack.index()
        page.video_position_x.setValue(30.0)
        page._video_transform_control_committed()
        wait(800)
        moved = next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id)
        check('O: 在变换卡片里改位置 X 是一步撤销', page.undo_stack.index() == steps + 1
              and abs(moved.transform.position_x - 0.30) < 0.001,
              dict(steps=(steps, page.undo_stack.index()), position_x=moved.transform.position_x))
        shot('o-moved')
        page.undo_stack.undo()
        wait(400)
        back = next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id)
        check('O: 撤销后回到原来的位置', abs(back.transform.position_x - clip.transform.position_x) < 0.001,
              back.transform.position_x)

    def captions(page):
        recipe = page.project.style_recipes.get('default') or {}
        name = (recipe.get('webTheme') or {}).get('name')
        check('C: 字幕样式带着 Web 主题', bool(name) and recipe.get('engine') == 'remotion', name)
        cue = sorted(page.project.cues, key=lambda item: item.start_ms)[1]
        page._seek((cue.start_ms + cue.end_ms) / 2000)
        page.select_cue(cue.id)
        wait(1500)
        style = next(item for item in page.project.styles if item.id == cue.style_id)
        before = style.font_size
        check('C: 选中字幕，样式卡片显示样式的字号', abs(page.style_font_size.value() - style.font_size) < 0.6,
              dict(shown=page.style_font_size.value(), stored=style.font_size))
        from ..rendering.advanced_renderer import AdvancedRendererBackend
        status = AdvancedRendererBackend().status()
        result['metrics']['preview'] = dict(state=page.save_state.text(), why=page.save_state.toolTip()[:600],
                                            renderer=status.available, renderer_reason=status.reason[:300])
        shot('c-selected')
        steps = page.undo_stack.index()
        page.style_font_size.setValue(int(style.font_size) + 8)
        page._commit_style_now()
        wait(1200)
        style = next(item for item in page.project.styles if item.id == cue.style_id)
        after = page.project.style_recipes.get(cue.style_id) or {}
        own = (next(c for c in page.project.cues if c.id == cue.id).appearance_override or {}).get('font_size')
        check('C: 在样式卡片里改字号是一步撤销，Web 主题还在',
              page.undo_stack.index() == steps + 1 and (after.get('webTheme') or {}).get('name') == name
              and int(style.font_size if own is None else own) == int(page.style_font_size.value()),
              dict(steps=(steps, page.undo_stack.index()), style=style.font_size, cue_own=own,
                   theme=(after.get('webTheme') or {}).get('name')))
        shot('c-resized')
        page.undo_stack.undo()
        wait(400)
        own = (next(c for c in page.project.cues if c.id == cue.id).appearance_override or {}).get('font_size')
        check('C: 撤销后字号回到原样', own is None or int(own) == int(before), dict(cue_own=own, before=before))

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(2000)
            page = opened()
            for step in (overlay, captions):
                if page is None:
                    break
                began = time.monotonic()
                try:
                    step(page)
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        page = opened_studio[-1] if opened_studio else None
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
