"""Opt-in walk through the changes of 2026-12-24 (evening): a damaged glossary comes back at the start, a paid
translation survives an edit made while it runs, and a finished film is kept when its name is in use.

Called by ``rc_studio`` on its disposable copy (case ``nothing-lost``). ``nothing-lost.json`` in the output folder says
how the launcher damaged the glossary and what it held. No service is asked: the translation service answers here.
"""
from __future__ import annotations

import ctypes
import json
import threading
import time
from pathlib import Path

from .studio_acceptance_audit import require
from .words_and_tracks import Answers


class Waiting(Answers):
    """A service that is still working while the user goes on editing."""
    def __init__(self, texts):
        super().__init__(texts)
        self.gate = threading.Event()

    def structured_complete(self, messages, _schema=None, **options):
        self.gate.wait(60)
        return super().structured_complete(messages, _schema, **options)


def exercise(window, p, out, app, wait, pump, log, step, shot):
    task = json.loads((out/'nothing-lost.json').read_text('utf8'))
    with step('edit-while-translating'):
        translate(window, p, out, app, wait, pump, log, shot)
    with step('film-name-in-use'):
        film(p, out, log)
    with step('damaged-glossary'):               # last: the other page puts the project away
        glossary(window, out, task, pump, log, shot)


def glossary(window, out, task, pump, log, shot):
    import subtitle_core as core
    path = Path(core.LEARNED_TERMS_PATH)
    require(path.is_relative_to(out), 'glossary escaped')
    said = getattr(getattr(window, '_startup_notice_toast', None), 'text', lambda: '')()
    window._manage_terms()                       # the page that used to save the empty glossary
    pump(3)
    shot('glossary')
    raw = path.read_text('utf-8', errors='replace') if path.exists() else ''
    aside = sorted(path.parent.glob(path.name+'.damaged-*'))
    words = sum(word in raw for word in task['words'])
    log('glossary', words=words, of=len(task['words']), aside=[f.name for f in aside], said=said)
    require(len(aside) == 1 and aside[0].read_text('utf-8') == task['damaged'], 'the damaged file is kept')
    require(words == (len(task['words']) if task['spare'] else 0), f'{words} words')
    require('我的词库' in said and aside[0].name in said, 'the window says so')
    require(core.add_learned_mapping(task['library'], '新错字', '新词'), 'the glossary can be written again')


def translate(window, p, out, app, wait, pump, log, shot):
    from types import SimpleNamespace
    from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY as registry
    from ..providers import ai_providers, llm_config
    from ..studio.studio_speaker_manager import SpeakerManagerDialog
    from ..subtitle_rules import subtitle_translation as st
    service = Waiting({cue.id: '这一句已经付过钱' for cue in p.project.cues})
    ai_providers.provider_for_stage = lambda *_a, **_k: service
    llm_config.text_ai_key_missing = lambda *_a, **_k: False
    registry.selection = lambda *_a, **_k: SimpleNamespace(service='Walk', provider='walk', model='walk', transport='fixture',
                                                           credential_ready=True, credential_source='fixture')
    registry.credential = lambda *_a, **_k: (True, 'fixture')
    before = [(cue.id, cue.start_ms) for cue in p.project.cues]
    p._open_translation_dialog(scope='all')
    dialog = p._translation_dialog
    pump(.4)
    dialog.start_button.click()
    wait(lambda: dialog._thread is not None, 10)
    pump(.5)
    board = SpeakerManagerDialog(p)
    board.show()
    key = p.project.speakers[0].id
    wait(lambda: board.cards.get(key) is not None, 15)
    board.cards[key].name_edit.setText('小美')
    require(board._card_commit_name(board.cards[key]), 'named')
    board.close()
    p.timeline.set_playhead(1000)
    p._commit_playhead_edit('ripple_start')      # Q: every caption after it moves
    pump(.5)
    moved = sum(dict(before).get(cue.id) != cue.start_ms for cue in p.project.cues)
    changed = p.project.cues[-1].id
    p.cue_controller.set_text(changed, '用户在翻译途中改过这一句')
    pump(.3)
    require(dialog._thread is not None, 'the service is still working')
    service.gate.set()
    wait(lambda: dialog._thread is None and not dialog._stale.isActive(), 40)
    pump(.5)
    result = dialog._result
    done = [cue.id for cue in p.project.cues if st.records_of(p.project).get(cue.id, {}).get('text') == '这一句已经付过钱']
    dialog.grab().save(str(out/'translated.png'))
    shot('translated')
    log('translated', captions=len(p.project.cues), asked=len(set(service.asked)), moved=moved, written=len(done),
        dropped=result.discarded, name=p.project.speakers[0].name, said=dialog.status.text())
    dialog.close()
    require(moved > len(before)//2 and p.project.speakers[0].name == '小美', 'the edits were made')
    require(result.discarded == {changed: 'source_changed'} and len(done) == len(p.project.cues)-1, 'paid answers were dropped')


def film(p, out, log):
    from ..exports.export_failure import ExportFailure
    from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
    from ..system.platform_media import ffmpeg_tool
    target = out/'final.mp4'
    settings = RenderSettings(encoder='libx264', quality_mode='crf', quality=28, preset='ultrafast', audio_codec='aac', fps=30)

    def render(**more):
        at = time.perf_counter()
        try:
            run_render_job(str(ffmpeg_tool()), RenderJob(p.project.media.path, '', str(target), settings, duration_seconds=3., **more))
            return round(time.perf_counter()-at, 1), None
        except ExportFailure as error:
            return round(time.perf_counter()-at, 1), error
    seconds, error = render()
    require(error is None and target.stat().st_size, str(error))
    old = target.read_bytes()
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateFileW.restype = ctypes.c_void_p
    player = api.CreateFileW(str(target), 0x80000000, 3, None, 3, 0, None)     # shows the old film: no rename, no delete
    require(player not in (None, ctypes.c_void_p(-1).value), 'opened')
    try:
        held, error = render(overwrite_existing=True)
    finally:
        api.CloseHandle(ctypes.c_void_p(player))
    kept = out/'final (2).mp4'
    log('film', seconds=seconds, held_seconds=held, said=str(error), kept=kept.exists() and kept.stat().st_size,
        left=sorted(f.name for f in out.glob('.final*')))
    require(target.read_bytes() == old and kept.stat().st_size > 1000 and kept.name in str(error), 'the finished film is kept')
    require(not list(out.glob('.final*')), 'something was left behind')
