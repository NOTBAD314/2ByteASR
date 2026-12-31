"""Fixed, opt-in N15 human decisions and review. The real launcher supplies the window.
No external code, endpoint, path list or command is accepted by this hook.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

from twobyteasr.acceptance.studio_acceptance_audit import audit_directory, require
from twobyteasr.acceptance.n15_product_audit import Session as WindowSession

_FAULT = None
_STEPS = ('human', 'reviewed')


def _scope(output):
    from twobyteasr.test_isolation import require_isolated_paths
    path = Path(output)
    require(os.environ.get('TWOBYTEASR_ACCEPTANCE_SCENARIO') == 'n15-review')
    require(os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1')
    require(path.is_absolute() and path == path.resolve() == audit_directory())
    require(path.parent.name == 'rust7' and path.parent.parent.name == 'tmp')
    require(path == Path(os.environ['TWOBYTE_UNIFIED_HOME']))
    require(path == Path(os.environ['TWOBYTEASR_RC1_AUDIT_ROOT']))
    require(os.environ.get('TWOBYTEASR_DISABLE_UPDATE_CHECK') == '1')
    require(os.environ.get('TWOBYTEASR_N15_PHASE') in _STEPS)
    require(re.fullmatch(r'n15[a-z0-9-]{1,40}', path.name), 'Unexpected audit profile')
    require(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']) == path / 'case.2byteproj')
    for name in ('.rc1-verification', 'case.2byteproj', 'pulse.mp4', '.synthetic-n15'):
        target = path / name
        require(target.is_file() and target.resolve() == target and target.stat().st_nlink == 1, name)
    require((path / '.rc1-verification').read_bytes() == b'isolated')
    require((path / '.synthetic-n15').read_bytes() == b'fixed synthetic Studio acceptance')
    require(hashlib.sha256((path / 'pulse.mp4').read_bytes()).hexdigest()
            == '1e2452d4d6ddc378241dbcb6d7acb51748dd15f13b19d755c1a4f679fc57863f')
    require(all(p.resolve().is_relative_to(path)
                for p in require_isolated_paths('N15', emit=lambda *_: None).values()))
    user = ctypes.windll.user32
    user.GetThreadDesktop.restype = wintypes.HANDLE
    user.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, wintypes.INT, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD]
    current = ctypes.create_unicode_buffer(160)
    h = user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
    require(user.GetUserObjectInformationW(h, 2, current, ctypes.sizeof(current), None), 'desktop')
    require(current.value == os.environ['DESK_NAME'] and re.fullmatch('N15C-[0-9]+-[a-z0-9-]+', current.value))
    return path


def prepare(output):
    """Keep the actual isolated settings, recent files, backups and recovery state across launches."""
    global _FAULT
    path = _scope(output)
    if os.environ['TWOBYTEASR_N15_PHASE'] == 'human':
        from twobyteasr.acceptance.translation_requests_audit import install_guards
        install_guards()
    else:
        from twobyteasr.acceptance.blank_project_audit import install_offline_guards
        install_offline_guards()
    _FAULT = (path / ('fault-%d.log' % os.getpid())).open('xb')
    faulthandler.enable(file=_FAULT, all_threads=True)


class Session(WindowSession):
    def __init__(self, window, out):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        self.app, self.w = QApplication.instance(), window
        self.qt, self.test = Qt, QTest
        self.out = _scope(out)
        self.phase = os.environ['TWOBYTEASR_N15_PHASE']
        self.started = time.perf_counter()
        self.result = self.out / ('observed-%s-%d' % (self.phase, os.getpid()))
        self.result.mkdir()
        require(self.app.platformName() == 'windows' and window.isVisible(), 'real window required')
        require(Path(QSettings('2ByteASR', 'studio').fileName()).resolve().is_relative_to(self.out))
        self.log('launch', exe=sys.executable, pid=os.getpid(), title=window.windowTitle(),
                 frozen=bool(getattr(sys, 'frozen', False)), desktop=os.environ['DESK_NAME'],
                 qt=self.app.platformName(), dpi=window.devicePixelRatioF(),
                 to_home_ms=round((time.time() - float(os.environ['TWOBYTEASR_RC_START'])) * 1000, 2))

    def open_case(self, name='case.2byteproj'):
        path = self.out / name
        start = time.perf_counter()
        self.select_file(self.p.project_import_button, path)
        require(self.project() == path, 'opened the wrong project')
        if self.phase == 'reviewed':
            require(name == 'consent.2byteproj' and self.p.cue_model.rowCount()==6,'six reviewed cues')
        else:
            require(self.phase=='human' and name=='consent.2byteproj' and self.p.cue_model.rowCount()==5, 'caption contents')
        def availability():
            project = self.p.project
            assets = [dict(name=a.display_name, offline=a.offline, state=a.relink_state,
                           captured=a.fingerprint) for a in project.media_pool]
            statuses = getattr(project, '_media_availability', {})
            self.log('media_gate', assets=assets, status=self.p.save_state.text(), probes=[
                {k: v.get(k) for k in ('status', 'reason', 'verified_available', 'source_size', 'source_mtime_ns')}
                for v in statuses.values()], video_ready=getattr(self.p.video, '_startup_state', ''))
        availability()
        try:
            self.wait(lambda: self.p.video.controller and self.p.video.controller.running
                      and self.p.video.controller.observed_property('video-frame-info'), 'online player', 16)
        except Exception:
            availability()
            self.shot('online-check-failed')
            raise
        sources = self.p.project.media_pool
        require(sources and not any(a.offline for a in sources), 'offline recording')
        require(Path(self.p.project.media.path).resolve() == self.out / 'pulse.mp4'
                and Path(self.p.video.controller.observed_property('path')).resolve() == self.out / 'pulse.mp4',
                'source in the player must match the project')
        self.log('online_recording', source=self.p.project.media.path, fingerprints=[a.fingerprint for a in sources],
                 status=self.p.save_state.text(), cues=self.p.cue_model.rowCount())
        self.log('imported', ms_to_ready=round(1000*(time.perf_counter()-start), 2))
        self.settle(400)
        self.shot('03-workbench')
        self.log('workbench_status', label=self.p.save_state.text(),
                 qc=getattr(self.p, '_qc_failed', None))
        return path

    def human_review(self):
        """Real Studio AI-page actions. Only synthetic settings and the transport boundary are supplied."""
        import copy
        import threading
        from unittest.mock import patch
        import subtitle_core as legacy
        from twobyteasr.storage import settings as settings_io
        from twobyteasr.providers import network_policy
        from twobyteasr.providers.llm_config import text_ai_key_missing
        from twobyteasr.projects.studio_project import load_project
        p = self.p
        # A single synthetic canonical name. No alias or replacement has been authorized.
        source = self.out / 'case.2byteproj'
        doc = json.loads(source.read_bytes())
        require(not doc.get('glossary_ids') and doc['cues'][0]['text']=='欢迎来到兔白字慕。')
        legacy.add_learned_mapping('N15人工验收','兔白字幕','兔白字幕',category='软件',origin='手动')
        catalog = [str(r['id']) for r in legacy.glossary_catalog() if r['name']=='N15人工验收']
        require(len(catalog)==1, 'single private dictionary')
        doc['glossary_ids']=catalog
        with (self.out / 'consent.2byteproj').open('x',encoding='utf8') as f:
            json.dump(doc,f,ensure_ascii=False)
        path = self.open_case('consent.2byteproj')
        before = self.signature(p.project)
        original = [i[3] for i in before['cues']]
        require(len(original) == 5 and original[0] == '欢迎来到兔白字慕。' and original[2] == '你把门带上干嘛，吓死我了！')
        require(p.project.asr_evidence['fixture:m2']['words'][1]['start_ms'] == 10100)
        base = 'http://127.0.0.1:18000/v1'
        settings = copy.deepcopy(legacy.RUNTIME_SETTINGS)
        flags = settings.setdefault('switches', {})
        flags.update(use_ai_grouping=True, enable_ai_polish=True, unified_glm_processing=True)
        models = settings.setdefault('models', {})
        models.update(ai_service='custom', provider_profiles={'custom': {
            'base_url': base, 'model': 'fixture', 'provider': 'custom'}})
        for role in ('group', 'polish'):
            for name, value in dict(provider='custom', transport='openai_compatible', protocol='auto',
                                    model='fixture', base_url=base, api_key='', enable_thinking=False,
                                    structured_output=True, json_mode=True).items():
                models[role+'_'+name] = value
        require(not any(text_ai_key_missing(settings, role) for role in ('polish', 'group')), 'local endpoint setup')
        calls, lock = [], threading.Lock()

        class HTTP:
            def __init__(self, obj, streamed):
                self.closed = False
                self.status_code = 200
                self.headers = {'Content-Type':'text/event-stream' if streamed else 'application/json'}
                answer = json.dumps(obj, ensure_ascii=False)
                self.payload = {'choices':[{'index':0,'message':{'role':'assistant','content':answer},'finish_reason':'stop'}],
                                'usage':{'prompt_tokens':355, 'completion_tokens':122, 'total_tokens':477}}
                if streamed:
                    stream = [{'choices':[{'index':0,'delta':{'content':answer},'finish_reason':None}]},
                              {'choices':[{'index':0,'delta':{},'finish_reason':'stop'}],'usage':self.payload['usage']}]
                    self.text = ''.join('data: '+json.dumps(e)+'\n\n' for e in stream)+'data: [DONE]\n\n'
                else:
                    self.text = json.dumps(self.payload)
                self.content = self.text.encode('utf8')
            def close(self):
                self.closed = True
            def json(self):
                return self.payload
            def iter_content(self, chunk_size=1):
                for i in range(0,len(self.content),chunk_size):
                    if not self.closed:
                        yield self.content[i:i+chunk_size]
            def raise_for_status(self):
                return None

        def reply(url, **kwargs):
            data = kwargs.get('json') or {}
            require(url == base+'/chat/completions' and data.get('model') == 'fixture', 'unknown synthetic destination')
            text = next(z['content'] for z in reversed(data['messages']) if z['role'] == 'user')
            try:
                body = json.loads(text)
            except ValueError:
                body = {}
            lines = body.get('cues') or []
            if lines and 'cue_id' in lines[0]:
                kind = 'workbench-refine'
                answers = []
                for row in lines:
                    out = dict(cue_id=row['cue_id'], action='keep', reason='合成時碼驗證')
                    if row['cue_id'] == 'm2' or 'm2' in row.get('source_cue_ids', []):
                        out['action'] = 'split'
                        if row.get('boundary_candidates'):
                            acc = ''
                            out['break_after'] = []
                            for part in row['boundary_candidates']:
                                acc += part['text']
                                if part['id'] and acc.endswith('你把门带上干嘛，'):
                                    out['break_after'].append(part['id'])
                        else:
                            out['split_after_chars'] = [7]
                    answers.append(out)
                obj = dict(results=answers)
            elif lines and 'id' in lines[0]:
                kind = 'proofread-terms'
                obj = {'checked_ids':[c['id'] for c in lines], 'cues':[], 'suspect_results':[]}
                for c in lines:
                    phrase = c.get('primary_text', c.get('text',''))
                    edits = []
                    if phrase == original[0]:
                        pos = phrase.index('兔白字慕')
                        edits = [{'from':'兔白字慕','to':'兔白字幕','start':pos,'end':pos+4,
                                  'type':'asr_correction','basis':'同音错字','evidence':'字幕软件中的字幕'}]
                    obj['cues'].append({'id':c['id'], 'edits':edits})
            elif '|' in text and '说话人' in text:
                kind = 'proofread-sentences'
                obj = {'moves':[]}
            else:
                self.log('unrecognized_synthetic_request', shape=list(body), excerpt=text[:120])
                raise ValueError('no matching synthetic answer')
            with lock:
                require(len(calls) < 12, 'unexpected repeat')
                calls.append(kind)
                self.log('offline_ai_exchange', kind=kind, stream=bool(data.get('stream')), rows=lines[:7],
                         reply=obj, repair=body.get("repair"), external_requests=0)
            time.sleep(.12)
            return HTTP(obj, data.get('stream'))

        def click_tool(name):
            panel = p.ai_actions_page
            if not panel.isVisible():
                self.reveal(p.cue_ai_button)
                self.click(p.cue_ai_button)
            else:
                require(name == 'proofread', 'AI panel open at first entry')
            self.wait(panel.isVisible, 'AI actions page')
            if panel.scope() != 'project':
                self.click(panel.scope_segments.buttons[panel.scope_combo.findData('project')])
                self.settle(200)
            require(panel.scope() == 'project')
            row = panel.rows[name]
            self.reveal(row)
            self.shot('04-'+name+'-entry')
            self.click(row)
            self.settle(330)

        with patch.object(legacy, 'RUNTIME_SETTINGS', settings), \
                patch.object(settings_io, 'load_runtime_settings', side_effect=lambda:copy.deepcopy(settings)), \
                patch.object(network_policy, 'post', side_effect=reply):
            from twobyteasr.recognition.cue_word_alignment import cue_words, boundary_words
            words, why = cue_words(p.project,p.project.cues[2])
            self.log('timing_input', words=str(words)[:546], why=why, legal=str(boundary_words(words,8))[:500])
            index = p.undo_stack.index()
            click_tool('refine')
            self.wait(lambda: getattr(p, '_refine_worker', None) is None and
                      ('断句' in p.save_state.text() or len(p.project.cues)!=5), 'AI split result', 20)
            self.settle(280)
            split = self.signature(p.project)
            self.log('refine_result', label=p.save_state.text(), rows=split['cues'], calls=calls,
                     before_index=index, current_index=p.undo_stack.index())
            self.log('refine_outcome', state=p.project.studio_state.get('ai_sentence_refine'))
            self.shot('05-after-split')
            require('workbench-refine' in calls and len(split['cues'])==6, 'expected a visible split')
            require([c[3] for c in split['cues']] == original[:2]+['你把门带上干嘛，','吓死我了！']+original[3:],
                    'only the split may change')
            require(split['cues'][2][1:3]==[8500,10000], 'first timestamp')
            require(split['cues'][3][1:3] == [10100,11550], 'second timestamp')
            self.roundtrip(before,split,index,'requested split in AI tools',retain=True)
            require(self.signature(self.save()) == split)
            click_tool('proofread')
            self.wait(lambda: self.w.pages.currentWidget() is self.w.glossary_proofread_page, 'proofreading opens')
            page = self.w.glossary_proofread_page
            self.wait(lambda:not page.checks_running() and page.ai_button.isVisible(), 'local review', 20)
            require(page.ai_stand_in is None and page._live_project()[0] is p.project)
            require(self.signature(p.project) == split)
            self.log('pre_review', chosen=page._selected_ids(), terms=list(page._snapshot.canonical_terms) if page._snapshot else [],
                     counts=page.proposal_counts())
            require(page._selected_ids() and '兔白字幕' in page._snapshot.canonical_terms,'dictionary not selected')
            self.reveal(page.ai_button)
            self.click(page.ai_button)
            self.settle(600)
            self.wait(lambda:not page.checks_running() and page._worker is None,'AI suggestions',35)
            self.settle(430)
            counts = page.proposal_counts()
            self.shot('06-suggestion')
            self.log('proofread_before_consent', label=page.status_label.text(), counts=counts,
                     calls=calls, outcome=str(page.ai_review_outcome), proposed=page._filter_counts,
                     rows=self.signature(p.project)['cues'])
            require('proofread-terms' in calls and counts['proposals']==1 and counts['remaining']==1,
                    'one pending correction was expected')
            require(self.signature(p.project)==split and self.signature(load_project(path))==split,
                    'proposal changed text without approval')
            reports = [json.loads(f.read_bytes()) for f in self.out.glob('**/logs/glossary-review/*.json')
                       if f.resolve() == f and f.is_relative_to(self.out)]
            proposals = [change for r in reports if r.get('ai_requested') and r.get('run_state')=='completed'
                         for seg in r['segments'] if seg.get('cue_id')=='m0' for change in seg['final_diff']]
            self.log('proposal_source', incoming=proposals, methods=[(u.get('mode'),u.get('run_state')) for u in reports])
            require(len(proposals)==1 and proposals[0]['source']=='ai_review' and
                    proposals[0]['from']=='兔白字慕' and proposals[0]['to']=='兔白字幕',
                    'no model suggestion in the current review receipt')
            def hit(kind):
                page.list.repaint()
                self.settle(125)
                boxes = [(rect,key,i) for rect,t,key,i in page.list._hit_boxes if t==kind and
                         page._by_id[key]['target'].cue_id=='m0' and page._by_id[key]['target'].layer=='original'
                         and page.list.rect().contains(rect.center().toPoint()) and
                         isinstance(i,int) and i>=0]
                require(boxes,'not visible in the first row: '+kind)
                rect,key,i=boxes[0]
                self.log('review_click', kind=kind, cue=key, issue=i)
                self.test.mouseClick(page.list,self.qt.LeftButton,pos=rect.center().toPoint())
                self.settle(260)
                return key
            from PySide6.QtCore import QPointF
            selected = next(k for k,r in page._by_id.items() if r['target'].cue_id=='m0'
                            and r['target'].layer=='original')
            block = page.list.rect_of(selected)
            point = block.center().toPoint()
            action = page.list._target_at(QPointF(point))
            require(page.list.rect().contains(point) and action and action[1]==selected and
                    action[0] in ('block','text','mark'), 'visible original text')
            self.test.mouseClick(page.list, self.qt.LeftButton, self.qt.ControlModifier, point)
            self.settle(270)
            self.log('selected_block', chosen=sorted(page._batch_selected), flags=action,
                     buttons=[str((k,q)) for _,k,t,q in page.list._hit_boxes if t==selected])
            require(selected in page._batch_selected,'row selection')
            require(self.signature(p.project)==split and self.signature(load_project(path))==split,
                    'checkbox is not consent')
            self.shot('07-selected-only')
            author = p.undo_stack.index()
            require(hit('check') == selected, 'current inline suggestion')
            accepted = copy.deepcopy(split)
            accepted['cues'][0][3]='欢迎来到兔白字幕。'
            self.wait(lambda:self.signature(p.project)==accepted, 'explicit adoption')
            require(p.undo_stack.index()==author+1)
            self.shot('08-approved')
            self.click(page.undo_button)
            self.wait(lambda:self.signature(p.project)==split and p.undo_stack.index()==author, 'undo adoption')
            self.shot('09-undone')
            self.click(page.redo_button)
            self.wait(lambda:self.signature(p.project)==accepted and p.undo_stack.index()==author+1, 'redo adoption')
            self.shot('10-redone')
            self.click(page.back_button)
            self.wait(lambda:self.w.pages.currentWidget() is p,'return to Studio',12)
            require(self.signature(self.save())==accepted and self.signature(load_project(path))==accepted)
            self.log('review_result', source=before['cues'], unapproved=split['cues'], accepted=accepted['cues'],
                     split_history=index, adoption_history=author, exchanges=calls)
            with (self.out/'approved-sample.json').open('x',encoding='utf8') as f:
                json.dump(dict(data=accepted, project=p.project.project_id, sha256=hashlib.sha256(path.read_bytes()).hexdigest()), f)

    def reviewed(self):
        record=json.loads((self.out/'approved-sample.json').read_bytes())
        fresh=self.out/'consent.2byteproj'
        require(hashlib.sha256(fresh.read_bytes()).hexdigest()==record['sha256'], 'post-exit change')
        self.open_case(fresh.name)
        require(self.p.project.project_id==record['project'] and self.signature(self.p.project)==record['data'])
        self.shot('04-reviewed-after-relaunch')
        self.log('reopened_review', accepted=record['data']['cues'], same_movie=True)

    def work(self):
        self.preview_failures = []
        self.hub()
        self.p._set_volume(0)
        self.p.audio_engine.set_output_suppressed(True)
        if self.phase == 'human':
            self.human_review()
        elif self.phase == 'reviewed':
            self.reviewed()
        else:
            raise ValueError('Unknown review phase')


def start(window, output):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    session = Session(window, output)
    dialogs = []
    def monitor():
        widget = QApplication.activeModalWidget()
        if not isinstance(widget, QDialog) or not widget.isVisible() or widget in dialogs:
            return
        if type(widget).__name__ == getattr(session, 'allowed_dialog', None):
            return
        dialogs.append(widget)
        session.log('unexpected_modal', title=widget.windowTitle(), kind=type(widget).__name__,
                    text=widget.text()[:380] if isinstance(widget, QMessageBox) else '')
        widget.grab().save(str(session.result / ('modal-%d.png' % len(dialogs))))
        widget.reject()
    timer = QTimer(window)
    timer.timeout.connect(monitor)
    timer.start(400)
    ok = False
    try:
        session.work()
        require(not dialogs, 'unexpected modal during operation')
        require(not session.preview_failures, 'ASS update failed: ' + str(session.preview_failures))
        session.log('preview_checked', errors=0)
        ok = True
    except Exception:
        session.log('failure', detail=traceback.format_exc()[-2500:])
        if session.phase == 'human':
            try:
                page = getattr(session.w,'glossary_proofread_page',None)
                if page and page.isVisible() and not page.checks_running():
                    page.back_button.click()
                    session.settle(410)
                p = session.p
                if p.isVisible() and p.project and not p.undo_stack.isClean():
                    session.save()
            except Exception:
                session.log('failed_fixture_cleanup', error=traceback.format_exc()[-360:])
        if window.isVisible():
            try:
                session.shot('failed')
            except Exception:
                session.log('capture_failed', detail=traceback.format_exc()[-550:])
    finally:
        timer.stop()
        session.log('close_requested', passed=ok)
        window.result_exit_code = 0 if ok else 2
        window.close()

