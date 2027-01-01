"""Two offline, fixed phases for the actual Windows daily bundle. Only a marked private profile."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback
from types import SimpleNamespace

from . import blank_project_audit
from .n15_product_audit import Session as WindowSession
from .studio_acceptance_audit import audit_directory, audit_tmp_root, require


def _scope(out):
    require(out is not None and out == audit_directory() and out.parent == audit_tmp_root() / 'rust7')
    require(re.fullmatch(r'w19-daily-[0-9a-f]{12}', out.name))
    require(os.environ.get('TWOBYTEASR_ACCEPTANCE_SCENARIO') == 'w19-daily')
    require(os.environ.get('TWOBYTEASR_DISABLE_UPDATE_CHECK') == '1')
    require(os.environ.get('TWOBYTEASR_W19_PHASE') in ('edit', 'reopen'))
    for key in ('TWOBYTEASR_RC1_AUDIT_ROOT', 'TWOBYTE_UNIFIED_HOME', 'TWOBYTEASR_TEST_ROOT'):
        require(Path(os.environ[key]) == out, key)
    require(Path(os.environ['2BYTEASR_USER_DATA_ROOT']).resolve() == out / 'local')
    require(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']) == out / 'case.2byteproj')
    for name in ('.rc1-verification', '.synthetic-w19', 'case.2byteproj', 'pulse.mp4', 'original.2byteproj'):
        file = out / name
        require(file.is_file() and file.resolve() == file and file.stat().st_nlink == 1, name)
    require((out / '.rc1-verification').read_bytes() == b'isolated')
    require((out / '.synthetic-w19').read_bytes() == b'52774e3 private copy')
    from ..test_isolation import require_isolated_paths
    require(all(p.resolve().is_relative_to(out) for p in require_isolated_paths('W19', emit=lambda *_: None).values()))


def prepare(output):
    _scope(output)
    blank_project_audit.install_offline_guards()


class Session(WindowSession):
    def __init__(self, window, out):
        from PySide6.QtCore import QSettings, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication

        _scope(out)
        self.app, self.w, self.out = QApplication.instance(), window, out
        self.qt, self.test = Qt, QTest
        self.phase = os.environ['TWOBYTEASR_W19_PHASE']
        self.started = time.perf_counter()
        self.result = out / self.phase
        self.result.mkdir()
        require(self.app.platformName() == 'windows' and window.isVisible(), 'Windows desktop required')
        require(Path(QSettings('2ByteASR', 'studio').fileName()).resolve().is_relative_to(out))
        self.log('launch', exe=sys.executable, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                 title=window.windowTitle(), qt=self.app.platformName(), dpi=window.devicePixelRatioF())

    def work(self):
        src = self.out / 'original.2byteproj'
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        if self.phase == 'edit':
            require(src.read_bytes() == (self.out / 'case.2byteproj').read_bytes())
        self.shot('01-home')
        self.preview_failures = []
        case = self.out / 'case.2byteproj'
        self.w.open_studio_project(str(case), mode='edit', source='startup_audit')
        self.wait(lambda: self.w.built_page('studio') is not None, 'Studio page', 50)
        p = self.p = self.w.studio_page
        p.ass_failed_signal.connect(lambda _, message: self.preview_failures.append(str(message)))
        require(self.project() == case, 'wrong project')
        self.wait(lambda: p.video.controller and p.video.controller.running
                  and p.video.controller.observed_property('video-frame-info'), 'online player', 25)
        require(Path(p.video.controller.observed_property('path')).resolve() == self.out / 'pulse.mp4')
        self.settle(470)
        self.shot('03-workbench')
        if self.phase == 'edit':
            initial = self.signature(p.project)
            require(initial['cues'][0][0] == 'a' and initial['cues'][0][3] == '向天空出发')
            p.select_cue('a')
            p.cue_controller.set_text('a', '向蓝天出发')
            self.wait(lambda: p.project.cues[0].text == '向蓝天出发', 'edit')
            changed = self.signature(p.project)
            self.settle(200)
            self.shot('04-edit')
            p.undo_stack.undo()
            self.wait(lambda: self.signature(p.project) == initial, 'undo')
            self.settle(180)
            self.shot('05-undo')
            p.undo_stack.redo()
            self.wait(lambda: self.signature(p.project) == changed, 'redo')
            saved = self.save()
            require(self.signature(saved) == changed, 'saved content')
            self.shot('06-saved')
            (self.out / 'saved.json').write_text(json.dumps(dict(signature=changed, id=saved.project_id,
                original=digest), ensure_ascii=False), 'utf8')
        else:
            expected = json.loads((self.out / 'saved.json').read_bytes())
            require(self.signature(p.project) == expected['signature'] and p.project.project_id == expected['id'])
            require(expected['original'] == digest, 'original modified')
            self.shot('04-reopened')
            self.dialogs()
            self.art()
            require(self.signature(p.project) == expected['signature'], 'unexpected change')
        require(hashlib.sha256(src.read_bytes()).hexdigest() == digest)
        require(not self.preview_failures, str(self.preview_failures))
        require(not blank_project_audit._provider_calls and not blank_project_audit._blocked_external_connections)
        self.log('verified', original=digest, phase=self.phase)

    def dialogs(self):
        from ..studio.handoff_merge_ui import HandoffMergeDialog
        p = self.p
        menu = p.media_pool_panel.build_context_menu()
        action, = [a for a in menu.actions() if a.objectName() == 'teamHandoffAction']
        require(action.isEnabled())
        action.trigger()
        menu.deleteLater()
        self.wait(lambda: isinstance(self.app.activeModalWidget(), HandoffMergeDialog), 'handoff')
        box = self.app.activeModalWidget()
        self.settle(350)
        self.shot('05-handoff', box)
        box.close()
        self.wait(lambda: self.app.activeModalWidget() is None, 'handoff close')
        self.click(p.cue_ai_button)
        actions = p.ai_actions_page
        self.wait(actions.isVisible, 'AI actions')
        row = actions.rows['story_drafts']
        actions.scroll.ensureWidgetVisible(row)
        self.settle(300)
        self.shot('06-director-entry')
        self.click(row)
        self.wait(lambda: getattr(p, '_story_drafts_dialog', None) is not None, 'review dialog')
        box = p._story_drafts_dialog
        self.wait(lambda: box.isVisible() and box.job is None, 'review ready')
        self.settle(400)
        self.shot('07-director-review', box)
        self.log('review', title=box.windowTitle(), tabs=box.tabs.count(), status=box.empty.text())
        box.close()
        self.settle(300)

    def art(self):
        from ..caption_design import design_effort
        from ..caption_design.authored_preview import render_candidate_preview
        from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY as registry
        from ..rendering.renderer_service import GLOBAL_RENDERER_SERVICE

        p = self.p
        p.select_cue('a')
        old, red = ledger_for(self.result / 'red-ledger')
        p.ai_prompt.setPlainText(old.value['raw_user_prompt'])
        ctrl = p._theme_drafts()
        select, real_client = registry.selection, design_effort.client
        client = Provider()
        client.source['motionSpec']['tracks'][0]['from']['opacity'] = -1
        try:
            receipt = render_candidate_preview(red, self.result / 'red', p.project.cues[0].text)
            red.update(vision_note='旧稿已通过红盘自检', motion_preview=receipt['motion'],
                       preview_picture=receipt['picture'], full_frame_preview=receipt['full_frame'], preview_receipt=receipt)
            p._ai_request_generation += 1
            ctrl.begin(p._ai_request_generation, 'a', request_id='task')
            ctrl.generation_running = False
            ctrl.design = dict(schema_version=4, brief={}, concepts=[red], selected_concept_id='')
            ctrl._concepts_ready(ctrl.operation, {'A': receipt['picture']})
            dialog = ctrl._concept_dialog
            dialog.resize(1300, 810)
            dialog.show()
            registry.selection = lambda *a, **k: (SimpleNamespace(provider='fixture', model='local')
                if a and a[0] is ctrl.settings else select(*a, **k))
            design_effort.client = lambda settings: client

            def shot(name):
                self.settle(250)
                dialog.seek_frame(55)
                self.settle(150)
                self.shot(name, dialog)

            def send(budget):
                ctrl.settings = {'models': {'ai_design_max_repair_calls': budget, 'ai_design_look_up': False}}
                change = dialog.rail.change
                if not change.redo:
                    dialog.menu_items['redo'].trigger()
                change.text.setPlainText('蓝色天马风格')
                self.settle(120)
                require(change.redo)
                self.click(change.send_button)
                self.wait(lambda: not ctrl.generation_running, 'art generation', 155)
                self.settle(300)
                self.log('design', phase=ctrl.phase, detail=ctrl.detail, feedback=dialog.action_feedback.text())

            shot('08-red')
            send(0)
            shot('09-rejected')
            detail = dialog.action_feedback.text()
            require('motionSpec.tracks[0]' in detail and '红盘自检' not in detail, detail)
            require(ctrl.design['concepts'][0]['authored_theme'] == red['authored_theme'] and dialog.primary.isEnabled())
            send(1)
            shot('10-blue')
            new = ctrl.design['concepts'][0]
            require('class="wings"' in new['authored_theme']['cueHtml'], ctrl.detail)
            require(dialog.request.text() == '蓝色天马风格' and new['authored_theme']['palette']['primary'] == '#188AFB')
            require(new['preview_integrity_verified'] and new['motion_preview']['status'] == 'motion_ready')
            require(all('red-disc' not in prompt and '红底圆盘' not in prompt for prompt, _ in client.requests))
            operations = [row['operation_kind'] for _, row in client.requests]
            require(operations == ['generate', 'generate', 'numeric_patch'])
            require(dialog.primary.isEnabled() and ctrl.current.theme_json == '')
            require(ctrl._state_writer.flush(5))
            saved = json.loads((ctrl.root / 'request.json').read_bytes())
            require(not saved['error'] and not saved['failure_diagnostics'])
            require('wings' in saved['design']['concepts'][0]['authored_theme']['cueHtml'])
            self.log('art-saved', operations=operations, frames=new['motion_preview']['frame_count'], root=ctrl.root)
        finally:
            registry.selection, design_effort.client = select, real_client
            ctrl.invalidate()
            ctrl._state_writer.flush(5)
            GLOBAL_RENDERER_SERVICE.shutdown()


def start(window, output):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    session = Session(window, output)
    errors = []

    def monitor():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox) and box.isVisible():
            errors.append(box.text())
            box.reject()

    timer = QTimer(window)
    timer.timeout.connect(monitor)
    timer.start(400)
    passed = False
    try:
        session.work()
        require(not errors, str(errors))
        passed = True
    except Exception:
        session.log('failed', error=traceback.format_exc(), modals=errors)
        session.shot('failed')
    finally:
        timer.stop()
        session.log('close', passed=passed)
        window.result_exit_code = 0 if passed else 2
        window.close()


def artwork(blue=False):
    emblem = (
        '<svg class="wings" aria-hidden="true" viewBox="0 0 152 110">'
        '<path fill="#82D7FF" d="M87 91 Q38 94 13 45 L43 54 Q15 36 3 4 Q71 18 87 62 L63 38 L89 53 Z"/>'
        '<path fill="#F2FCFF" d="M64 102 Q108 46 83 39 L67 42 Q89 16 107 22 L115 5 L119 26 '
        'L143 49 L135 58 L110 50 Q120 77 97 100 Z"/>'
        '<path fill="#2388EC" d="M114 33 L124 35 L119 38 Z M43 50 L77 64 L65 66 Z"/>'
        '</svg>' if blue else '<i class="red-disc" aria-hidden="true"></i>')
    accent = '#188AFB' if blue else '#C11721'
    html = ('<div class="place"><div class="flight">' + emblem +
            '<span class="words" data-semantic-text="true">{{text}}</span></div></div>')
    css = ('.place{position:absolute;left:8%;right:8%;bottom:10%;display:flex;justify-content:center}'
           '.flight{position:relative;display:flex;align-items:center;padding:0.4em 0.8em;max-width:88%}'
           '.words{position:relative;font-family:var(--wt-font);font-size:var(--wt-size);'
           'font-weight:900;line-height:1.3;color:#FFFFFF;-webkit-text-stroke:0.22vh #081E46;'
           'paint-order:stroke fill;text-shadow:0 0.25vh 0.4vh #081E46;text-align:center}')
    if blue:
        css += ('.flight{background:linear-gradient(110deg,#0E459E,#188AFB,transparent);border-radius:1.4vh}'
                '.wings{width:14vh;height:10vh;margin-right:1.2vh;flex-shrink:0}')
    else:
        css += '.red-disc{position:absolute;left:28%;width:19vh;height:19vh;border-radius:50%;background:#C11721}'
    tracks = [
        dict(selector='.flight', phase='build', start=0, end=1, ease='power2.out',
             **{'from': {'opacity': 0, 'x': -100}, 'to': {'opacity': 1, 'x': 0}}),
        dict(selector='.wings' if blue else '.red-disc', phase='breathe', start=0, end=1, ease='sine.inOut',
             **{'from': {'y': 3}, 'to': {'y': -4}}),
        dict(selector='.flight', phase='resolve', start=0, end=1, ease='power2.in',
             **{'from': {'opacity': 1, 'x': 0}, 'to': {'opacity': 0, 'x': 95}}),
    ]
    return dict(name='蓝色天马' if blue else '红底圆盘', palette=dict(primary=accent, text='#FFFFFF'),
                appearance=dict(fontSize=74 if blue else 68, fontWeight=900),
                cueHtml=html, cueCss=css, stageCss='', stageHtml='',
                motionSpec=dict(version=1, runtime='gsap', buildMs=340, resolveMs=310, tracks=tracks))


def ledger_for(folder):
    from ..caption_design.caption_creative_pipeline import ThemeLedger, accept_authored_set, canonical
    from ..caption_design.authored_generation import normalize_directions
    prior = ThemeLedger(folder, '旧意象红底圆盘')
    prior.value.update(creative_context=dict(subtitle_text='向天空出发', current_feedback='沿用红底圆盘',
        project_context=dict(width=1920, height=1080, previous='旧意象'), subject_look={'notes': '红盘参考图'},
        visual_brief={'notes': '红盘参考图'}, references=[dict(role='原来的红盘')]),
        reference_files=[],
        style_reference={'manifest': {'observations': ['旧意象']}}, reference_search={'notes': '旧意象'})
    row = normalize_directions(dict(candidates=[dict(name='红底圆盘', design='红底圆盘伴随字体慢慢升起')]))['candidates'][0]
    row['generated_source'] = artwork()
    prior.raw_response(canonical({'candidates': [row]}), 'fixture', 'local')
    original = accept_authored_set({'candidates': [row]}, prior, 'fixture', 'local')
    return prior, original.concepts[0]


class Provider:
    def __init__(self):
        self.source = artwork(True)
        self.requests = []
        self.cancelled = False

    def complete(self, messages, **options):
        from ..caption_design.source_artifact import from_theme
        self.requests.append((messages[0]['content'], options))
        if options['operation_kind'] == 'generate':
            return from_theme(self.source, 'task/A/redo')
        path, = options['input_scope']['allowed_paths']
        require(path.endswith('tracks[0].from.opacity'))
        return json.dumps(dict(patches=[dict(candidate_index=0, path=path, value=0)]))

    def invocation_trace(self):
        return {'request_id': 'offline-revision'}
