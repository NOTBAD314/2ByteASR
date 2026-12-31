"""Opt-in walk through the changes of 2026-12-24: a sound track's lock, marks in find and replace, the translation window
on a long film, save and reopen, the words at sentence edges heard by the packaged model worker, and a film of many cuts.

Called by ``rc_studio`` on its disposable copy (case ``words-tracks``). ``words-tracks.json`` in the output folder names the
installed recognition runtime and model (an isolated profile has none), the short recording and the expected decisions.
No service is asked: the translation service is a stand-in that answers here.
"""
from __future__ import annotations

import importlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

from .studio_acceptance_audit import require

CHANGED = ('recognition.sound_evidence', 'recognition.tail_evidence', 'recognition.recording_foreground',
           'recognition.speech_coverage', 'recognition.overlap_fill', 'recognition.model_lease',
           'subtitle_rules.grouping', 'subtitle_rules.grouping_quality', 'subtitle_rules.number_fidelity',
           'subtitle_rules.translation_fidelity', 'subtitle_rules.translation_failures', 'subtitle_rules.translation_language',
           'subtitle_rules.amounts', 'subtitle_rules.caption_sentence_ends', 'subtitle_rules.punctuation_style',
           'studio.translation_issue_panel', 'studio.studio_translation_dialog', 'studio.translation_actions', 'studio.find_marks', 'studio.studio_find_replace',
           'glossary.adaptive_acoustics', 'glossary.adaptive_memory', 'studio.adaptive_capture', 'studio.text_edit_submission',
           'exports.studio_render', 'exports.export_filtergraph', 'exports.audio_export', 'exports.export_media')


class Answers:
    """Stands in for the paid service; records what was asked."""
    provider_id = model = 'walk'

    def __init__(self, texts):
        self.texts, self.asked = texts, []

    def structured_complete(self, messages, _schema=None, **_options):
        body = json.loads(messages[-1]['content'])
        self.asked += body['output_ids']
        heads = {row['id']: str(row.get('text', ''))[:8] for row in body['lines']}
        return {'items': [dict(id=key, source_head=heads[key], translation=self.texts.get(key, '这一句是中文'))
                          for key in body['output_ids']]}


def exercise(window, p, out, app, wait, pump, log, step, shot):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from ..projects.studio_project import load_project
    from ..studio.timeline_geometry import button_rect
    from ..subtitle_rules import subtitle_translation as st, translation_failures as failures
    task = json.loads((out/'words-tracks.json').read_text('utf8'))
    parts = task.get('parts')
    stack, tl = p.undo_stack, p.timeline
    now = time.perf_counter

    def part(name):
        return not parts or name in parts

    def answer(service):
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY as registry
        from ..providers import ai_providers, llm_config
        ai_providers.provider_for_stage = lambda *_a, **_k: service
        llm_config.text_ai_key_missing = lambda *_a, **_k: False
        registry.selection = lambda *_a, **_k: SimpleNamespace(service='Walk', provider='walk', model='walk', transport='fixture',
                                                               credential_ready=True, credential_source='fixture')
        registry.credential = lambda *_a, **_k: (True, 'fixture')

    def settle(dialog):
        wait(lambda: dialog._thread is None and not dialog._stale.isActive(), 40)
        pump(.3)

    with step('imports'):
        for name in CHANGED:
            importlib.import_module('twobyteasr.'+name)

    if part('lock'):
        with step('sound-track-lock'):
            sound = p.project.audio_tracks[-1]

            def press(action):
                point = button_rect('audio', action, tl._audio_track_rects()[sound.id]).center().toPoint()
                QTest.mouseMove(tl, point)
                pump(.1)
                QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, point)
                pump(.25)

            def lane():
                track = next(t for t in p.project.audio_tracks if t.id == sound.id)
                return track.locked, [(c.timeline_in_ms, c.timeline_out_ms) for c in track.clips]
            tl.set_track_heights({'audio': 44})
            pump(.2)
            free = lane()
            require(not free[0] and free[1], 'a free sound track with a clip')
            press('locked')
            require(lane() == (True, free[1]), 'locked')
            shot('lock')
            clip = tl._audio_track_rects()[sound.id].center()
            start = QPoint(round(tl._time_to_x(min(free[1][0][1], tl.visible_duration_ms)//3)), round(clip.y()))
            QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(tl, start+QPoint(140, 0))
            QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, start+QPoint(140, 0))
            press('delete')
            require(lane() == (True, free[1]), 'a locked track moved')
            stack.undo()
            pump()
            require(lane() == free, 'undo')
            stack.redo()
            pump()
            require(lane()[0], 'redo')

    if part('marks'):
        with step('marks-found-and-replaced'):
            from ..studio.studio_punctuation import apply_style
            before = stack.index()
            require(apply_style(p, 'add'), 'marks on')
            pump(.4)
            p._open_find_replace_with('。')
            wait(lambda: getattr(p, '_find_dialog', None) is not None and p._find_dialog.isVisible(), 20)
            dialog = p._find_dialog
            from ..studio.text_preview_list import TextPreviewList
            wait(lambda: any(rows.count() for rows in dialog.findChildren(TextPreviewList)), 30)
            shown = next(rows for rows in dialog.findChildren(TextPreviewList) if rows.count())
            wait(lambda: shown.item(0) is not None and shown.visualItemRect(shown.item(0)).height() > 0, 20)
            pump(1.5)
            dialog.grab().save(str(out/'find.png'))
            log('marks', rows=shown.count(), first=shown.item(0).text()[:80], place=str(shown.visualItemRect(shown.item(0))),
                scroll=shown.verticalScrollBar().value(), size=str(shown.size()))
            dialog.close()
            pump()
            while stack.index() > before:
                stack.undo()

    if part('translation'):
        kept = {c.id: st.records_of(p.project).get(c.id, {}).get('text') for c in p.project.cues}
        service = Answers(task['answers'])
        answer(service)
        with step('translation-window'):
            at = now()
            p._open_translation_dialog(scope='pending')
            dialog = p._translation_dialog
            pump(.4)
            opened = now()-at
            panel = dialog.failed_box
            require(sorted(panel.ids) == sorted(task['failed']), f'listed {panel.ids}')
            dialog.grab().save(str(out/'translation.png'))
            seen = []
            for _ in range(len(panel.ids)+1):
                (dialog.locate_failed_button if panel.next_button.isHidden() else panel.next_button).click()
                pump(.25)
                cue = next(c for c in p.project.cues if c.id == panel.opened)
                # The made-up film has 4 pictures a second: the player answers with the time of the nearest one.
                require(p.selected_cue_id == tl.selected_id == cue.id and abs(tl.playhead_ms-cue.start_ms) <= 260,
                        f'at {cue.id} {cue.start_ms}: {p.selected_cue_id} {tl.selected_id} {tl.playhead_ms}')
                require(p.cue_table.currentIndex().row() == p.cue_model.row_for_cue_id(cue.id) >= 0, f'row of {cue.id}')
                seen.append(cue.id)
            require(seen[0] == seen[-1] and set(seen) == set(task['failed']), str(seen))
            dialog.grab().save(str(out/'translation-detail.png'))
            shot('translation-located')
            log('translation-open', seconds=round(opened, 3), captions=len(kept))
        with step('translation-repair'):
            chosen = task['adopt']
            while panel.opened != chosen:
                panel.next_button.click()
                pump(.05)
            panel.adopt_button.click()
            settle(dialog)
            require(chosen not in panel.ids and st.records_of(p.project)[chosen]['origin'] == 'manual', 'adopted')
            dialog.start_button.click()
            settle(dialog)
            dialog.grab().save(str(out/'translation-after.png'))
            left = [row['id'] for row in failures.failure_rows(p.project, target='zh-Hans')]
            log('translation-asked', asked=sorted(set(service.asked)), left=left)
            require(len(set(service.asked)) <= len(task['failed'])+16, 'finished captions were sent again')
            require(sorted(left) == sorted(task['still_failed']), str(left))
            records = st.records_of(p.project)
            require(all(records[key]['text'] == text for key, text in kept.items()
                        if text and key not in task['failed'] and key not in service.asked), 'a finished translation changed')
            dialog.close()
            pump()

    if part('caption-lock'):
        with step('caption-track-lock'):
            caption_lock(p, tl, answer, settle, log, shot, pump, out)

    if part('save'):
        with step('save-and-reopen'):
            saved = []
            p.save(on_finished=lambda target, error: saved.append((target, error)))
            wait(lambda: bool(saved), 60)
            require(saved[0][0] and not saved[0][1], str(saved))
            again = load_project(out/'case.2byteproj')
            require([t.locked for t in again.audio_tracks] == [t.locked for t in p.project.audio_tracks], 'locks')
            ours, theirs = st.records_of(p.project), st.records_of(again)
            require({k: v.get('text') for k, v in ours.items()} == {k: v.get('text') for k, v in theirs.items()}, 'translations')
            require([(c.id, c.text, c.start_ms, c.end_ms) for c in again.cues]
                    == [(c.id, c.text, c.start_ms, c.end_ms) for c in p.project.cues], 'captions')

    if part('listen'):
        with step('edge-words-heard'):
            listen(task, log)

    if part('film'):
        with step('film-of-many-cuts'):
            film(task, out, log)


def caption_lock(p, tl, answer, settle, log, shot, pump, out):
    """Lock a caption track by its header, translate the whole film again: that track is neither sent nor changed."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ..studio.timeline_geometry import button_rect
    from ..subtitle_rules import subtitle_translation as st
    lane = p.project.cues[0].speaker_id
    shut = {cue.id for cue in p.project.cues if cue.speaker_id == lane}

    def press():
        point = button_rect('subtitle', 'lock', tl._track_layout()[0][lane]).center().toPoint()
        QTest.mouseMove(tl, point)
        pump(.1)
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, point)
        pump(.3)

    def kept(ids):
        records, view = st.records_of(p.project), p.project.generation_metadata.get('translations') or {}
        return json.dumps([(key, records.get(key), view.get(key)) for key in sorted(ids)], ensure_ascii=False, sort_keys=True)
    before, everything = kept(shut), len(p.project.cues)
    service = Answers({cue.id: '整部重新翻译的一句' for cue in p.project.cues})
    answer(service)
    press()
    require(p.project.studio_state.get('locked_speakers') == [lane], 'caption track locked')
    p._open_translation_dialog(scope='all')
    dialog = p._translation_dialog
    pump(.4)
    require(dialog.scope_buttons['all'].count() == everything-len(shut), f"offered {dialog.scope_buttons['all'].count()}")
    dialog.grab().save(str(out/'caption-lock-before.png'))
    steps = p.undo_stack.index()
    dialog.start_button.click()
    settle(dialog)
    dialog.grab().save(str(out/'caption-lock-after.png'))
    shot('caption-lock')
    asked = set(service.asked)
    done = {key for key, text in p.project.generation_metadata['translations'].items() if text == '整部重新翻译的一句'}
    log('caption-lock', captions=everything, locked=len(shut), asked=len(asked), written=len(done), said=dialog.status.text())
    require(not asked & shut and not done & shut and kept(shut) == before, 'a locked caption was sent or changed')
    require(len(done) > .9*(everything-len(shut)), 'the other tracks were translated')
    p.undo_stack.setIndex(steps)
    pump()
    require(kept(shut) == before, 'undo touched the locked track')
    p.undo_stack.setIndex(p.undo_stack.count())
    pump()
    press()
    pump(.4)
    require(not p.project.studio_state.get('locked_speakers') and dialog.scope_buttons['all'].count() == everything, 'unlocked')
    press()
    dialog.close()
    pump()


def listen(task, log):
    """The packaged worker hears a short recording; the packaged judge must decide as the tested source did."""
    import wave
    import numpy as np
    from ..recognition import asr, recording_foreground, speech_coverage
    from ..recognition.asr_schema import flatten_segment_tokens
    asr._main_worker_python = lambda: task['runtime']
    with wave.open(task['recording']) as file:
        pcm = np.frombuffer(file.readframes(file.getnframes()), np.int16).astype(np.float32)/32768
    at = time.perf_counter()
    result = asr._transcribe_firered_worker(pcm, len(pcm)/16000, task['model'])
    heard = time.perf_counter()-at
    tokens = flatten_segment_tokens(result)
    payload = json.loads(json.dumps(dict(segments=task['rows'], references=task['rows'])))
    notes = []
    legacy = SimpleNamespace(FIRERED_ASR_BACKEND='local', USE_FIRERED_BOUNDARY_REFINEMENT=True,
                             add_review_item=lambda *a, **k: notes.append(a[1]), record_run_event=lambda *a, **k: None)
    voice = [dict(start=a, end=b, detector='firered_vad') for a, b in task['voice']]
    context = SimpleNamespace(speech_coverage=speech_coverage.make_state(voice, payload['segments'], duration=len(pcm)/16000),
                              recognition_purpose='final')
    at = time.perf_counter()
    recording_foreground.audit_recording(payload, tokens, pcm, context, legacy, single_lane=True, cancel=lambda: None, sound=result)
    judged = time.perf_counter()-at
    texts = [row['text'] for row in payload['segments']]
    log('edge-words', words=len(tokens), model_seconds=round(heard, 2), judge_seconds=round(judged, 2), notes=len(notes),
        sound_bytes=sum(len(x['data']) for x in result['metadata'].get('sound_frames', ())))
    require(texts == task['expected'], str([(a, b) for a, b in zip(texts, task['expected']) if a != b][:6]))


def film(task, out, log):
    """More cuts than one Windows command line can name; the length and the picture count must come out."""
    from fractions import Fraction
    from ..exports.export_progress import ExportProgress
    from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
    import av
    graph = task['graph']
    target = out/'many-cuts.mp4'
    seen = []

    total = ExportProgress(graph['duration_ms']/1000)

    def progress(row):
        seen.append(round(total.update(row)[0], 1))
    settings = RenderSettings(encoder='libx264', quality_mode='crf', quality=28, width=640, height=360, fps=30, preset='ultrafast', audio_codec='aac')
    at = time.perf_counter()
    run_render_job(task['ffmpeg'], RenderJob('', '', str(target), settings, duration_seconds=graph['duration_ms']/1000,
                                             direct_video_graph=graph), progress=progress)
    with av.open(str(target)) as file:
        frames = sum(1 for _ in file.decode(video=0))
        sound = float(file.streams.audio[0].duration*file.streams.audio[0].time_base)
    expected = round(Fraction(graph['duration_ms'], 1000)*30)
    log('many-cuts', clips=len(graph['video_tracks'][0]['clips']), seconds=round(time.perf_counter()-at, 1), frames=frames,
        expected=expected, sound=round(sound, 3), steps=len(set(seen)))
    require(seen == sorted(seen) and len(set(seen)) >= 5, f'progress {seen[:40]}')
    require(abs(frames-expected) <= 1 and abs(sound-graph['duration_ms']/1000) < .05, f'{frames} of {expected}, {sound}')
