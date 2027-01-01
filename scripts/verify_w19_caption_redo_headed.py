"""Click redo twice on a private desktop. Offline provider, real artwork renderer and Studio controller."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(out):
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    from pytest import MonkeyPatch
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from tests.test_studio_style_controller import _page, _finish
    from tests.test_w19_caption_redo import Provider, ledger_for, artwork
    from twobyteasr.caption_design import design_effort
    from twobyteasr.caption_design.authored_preview import render_candidate_preview
    from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.rendering.renderer_service import GLOBAL_RENDERER_SERVICE
    from types import SimpleNamespace

    with MonkeyPatch.context() as patch:
        app, page = _page(out, patch)
        assert app.platformName() == 'windows'
        page.resize(1450, 885)
        page.show()
        QTest.qWait(300)
        old, red = ledger_for(out/'original')
        old.value['reference_files'] = []
        old.save()
        page.ai_prompt.setPlainText(old.value['raw_user_prompt'])
        text = page.project.cues[0].text
        ctrl = page._theme_drafts()
        try:
            receipt = render_candidate_preview(red, out/'red', text, progress=lambda label: print(label, flush=True))
            red.update(vision_note='旧稿已通过红盘自检', motion_preview=receipt['motion'],
                       preview_picture=receipt['picture'], full_frame_preview=receipt['full_frame'], preview_receipt=receipt)
            page._ai_request_generation += 1
            ctrl.begin(page._ai_request_generation, 'a', request_id='task')
            ctrl.generation_running = False
            ctrl.design = dict(schema_version=4, brief={}, concepts=[red], selected_concept_id='')
            ctrl._concepts_ready(ctrl.operation, {'A': receipt['picture']})
            dialog = ctrl._concept_dialog
            dialog.resize(1300, 810)
            dialog.show()
            client = Provider()
            client.source['motionSpec']['tracks'][0]['from']['opacity'] = -1
            select = GLOBAL_PROVIDER_REGISTRY.selection
            patch.setattr(GLOBAL_PROVIDER_REGISTRY, 'selection',
                          lambda *a, **k: SimpleNamespace(provider='fixture', model='local')
                          if a and a[0] is ctrl.settings else select(*a, **k))
            patch.setattr(design_effort, 'client', lambda settings: client)

            def shot(name):
                QTest.qWait(250)
                dialog.seek_frame(55)
                QTest.qWait(100)
                assert dialog.isVisible() and dialog.windowHandle().isExposed()
                pixmap = dialog.grab()
                bitmap = pixmap.toImage()
                assert len({bitmap.pixel(x, y) for x in range(0, bitmap.width(), 17)
                            for y in range(0, bitmap.height(), 19)}) > 24
                assert pixmap.save(str(out/f'{name}.png'))
                assert pixmap.scaledToWidth(1200, Qt.SmoothTransformation).save(str(out/f'{name}-view.png'))

            def send(budget):
                ctrl.settings = {'models': {'ai_design_max_repair_calls': budget, 'ai_design_look_up': False}}
                change = dialog.rail.change
                if not change.redo:
                    dialog.menu_items['redo'].trigger()
                change.text.setPlainText('蓝色天马风格')
                QTest.qWait(120)
                assert change.redo and change.send_button.isEnabled()
                QTest.mouseClick(change.send_button, Qt.LeftButton)
                started = time.monotonic()
                while ctrl.generation_running and time.monotonic() - started < 210:
                    app.processEvents()
                    time.sleep(.006)
                assert not ctrl.generation_running, ctrl.detail
                QTest.qWait(300)
                print(ctrl.phase, ctrl.detail, dialog.action_feedback.text(), flush=True)

            shot('red')
            send(0)
            shot('failure')
            detail = dialog.action_feedback.text()
            assert 'motionSpec.tracks[0]' in detail and '红盘自检' not in detail
            assert ctrl.design['concepts'][0]['authored_theme'] == red['authored_theme']
            assert dialog.primary.isEnabled()
            send(1)
            shot('blue')
            new = ctrl.design['concepts'][0]
            assert 'class="wings"' in new['authored_theme']['cueHtml'], ctrl.detail
            assert new['authored_theme']['palette']['primary'] == artwork(True)['palette']['primary']
            assert dialog.request.text() == '蓝色天马风格'
            assert new['preview_integrity_verified'] and new['motion_preview']['status'] == 'motion_ready'
            assert all('red-disc' not in prompt and '红底圆盘' not in prompt for prompt, _ in client.requests)
            assert [row['operation_kind'] for _, row in client.requests] == ['generate', 'generate', 'numeric_patch']
            assert dialog.primary.isEnabled() and ctrl.current.theme_json == ''
            assert ctrl._state_writer.flush(5)
            saved = json.loads((ctrl.root/'request.json').read_bytes())
            assert not saved['error'] and not saved['failure_diagnostics']
            assert 'wings' in saved['design']['concepts'][0]['authored_theme']['cueHtml']
            (out/'verified.json').write_text(json.dumps(dict(failure=detail, phase=ctrl.phase,
                frames=new['motion_preview']['frame_count'], validated=new['preview_integrity_verified'],
                button=dialog.primary.text(), operations=[r['operation_kind'] for _, r in client.requests]),
                ensure_ascii=False, indent=2), 'utf8')
        finally:
            ctrl.invalidate()
            ctrl._state_writer.flush(5)
            GLOBAL_RENDERER_SERVICE.shutdown()
            _finish(page)


if __name__ == '__main__':
    output = Path(sys.argv[1]).resolve()
    if '--child' in sys.argv:
        verify(output)
    else:
        from isolated_windows_desktop import run_on_desktop
        env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(output/'data'), QT_QPA_PLATFORM='windows',
                   LOCALAPPDATA=str(output/'local'), APPDATA=str(output/'roaming'))
        env['2BYTEASR_USER_DATA_ROOT'] = str(output/'user')
        raise SystemExit(run_on_desktop([sys.executable, '-X', 'utf8', __file__, output, '--child'],
                                        cwd=ROOT, output=output, env=env, timeout=420))
