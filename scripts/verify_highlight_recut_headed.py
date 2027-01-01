"""Real-window check: a recording comes back complete after highlight cuts (2027-01-01).

Starts the real app from this source tree, in daily mode, on a private desktop with a data folder of its own, and
presses the buttons of the window: cut the highlights, change a caption and its translation, ignore a speaker,
convert to traditional characters, cut other highlights, bring the speaker back, return to the whole recording,
undo and redo everything, save, close and open again. The film is a one-minute test picture made here; no network,
no key, no paid call. The tree needs ``native/`` and ``tools/`` beside its sources, as in a package.

    python -X utf8 scripts/verify_highlight_recut_headed.py --output <tree>/tmp/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
GUARD = '''import os, sys
from pathlib import Path
if os.environ.get('TWOBYTEASR_DAILY_SOURCE'):
    sys.path.insert(0, os.environ['TWOBYTEASR_DAILY_SOURCE'])
    from twobyteasr.system.studio_mode import activate_daily
    activate_daily(Path(os.environ['TWOBYTEASR_DAILY_SOURCE']))
    import twobyteasr.acceptance.studio_acceptance_audit as audit
    def start_acceptance(window):
        import importlib.util
        spec = importlib.util.spec_from_file_location('highlight_recut_walk', os.environ['TWOBYTEASR_RECUT_SCRIPT'])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.walk(window, audit.audit_directory())
    audit.start_acceptance = start_acceptance
'''
LINES = [('host1', 1000, '大家好', 'HOST'), ('pass1', 5000, '看这边', 'PASSER'), ('host2', 12_000, '我们开始', 'HOST'),
         ('pass2', 20_000, '等一下说话', 'PASSER'), ('guest1', 30_000, '没问题', 'GUEST'), ('pass3', 44_000, '走了再见', 'PASSER')]
FIRST, SECOND = (20_500, 48_000), (500, 31_000)      # the first cuts into pass2; the second leaves pass3 out
NEW_TEXT, NEW_TRANSLATION, NEW_NAME = '没问题呀', 'no problem at all', '来宾小夏'


def walk(window, output):
    """Runs inside the app, in its own window."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.recognition.cue_word_alignment import cue_words
    from twobyteasr.system.studio_mode import daily
    from twobyteasr.timeline.studio_edit_sequence import sequence_of, timeline_duration_ms
    app = QApplication.instance()
    result = dict(checks=[], rows={}, errors=[], passed=False, daily=daily())

    def keep():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=None if ok else detail))
        keep()

    def settle(ms=400):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)

    def wait(test, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if test():
                return True
            time.sleep(.02)
        return False

    def page():
        return window.built_page('studio')

    def rows():
        project = page().project
        shown = project.generation_metadata.get('translations', {})
        return [[cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id, shown.get(cue.id),
                 [[word.text, word.start_ms, word.end_ms] for word in cue_words(project, cue)[0]]]
                for cue in project.cues]

    def people():
        return sorted((speaker.id, speaker.name, speaker.color) for speaker in page().project.speakers)

    def look(name):
        settle(700)
        window.grab().save(str(output / f'{name}.png'))
        result['rows'][name] = dict(rows=rows(), people=people(), length=timeline_duration_ms(page().project))
        keep()
        return rows()

    def picture(name, at, seconds=12):
        """What the player itself draws, captions included."""
        studio, target = page(), output / f'{name}-player.png'
        studio._seek(at / 1000)
        settle(1200)
        try:
            studio.video.controller.screenshot_to_file(str(target), mode='window')
        except Exception:
            result['errors'].append(traceback.format_exc())
        check(f'the player shows {name}', wait(target.is_file, seconds))

    def expect(name, wanted):
        got = look(name)
        check(name, got == wanted, dict(got=got, wanted=wanted))

    def moved(row, by, *, start=None):
        """A caption of the whole recording as it stands in a cut that begins ``by`` later."""
        name, begin, end, text, who, other, words = row
        words = [[w, a - by, b - by] for w, a, b in words if start is None or a >= start]
        return [name, max(begin, start or 0) - by, end - by, text[-len(words):] if start else text, who, other, words]

    def dialog_opened(act, opener):
        """``opener`` waits inside exec(); ``act`` runs in that loop and the dialog is closed afterwards."""
        state = dict(tries=0)

        def drive():
            dialog = next((w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()), None)
            if dialog is None:
                state['tries'] += 1
                if state['tries'] < 150:
                    QTimer.singleShot(100, drive)
                return
            try:
                settle(600)
                act(dialog)
            except Exception:
                result['errors'].append(traceback.format_exc())
            finally:
                if dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(200, drive)
        opener()
        settle(500)

    def panel():
        page().panel_layout.use('highlights')
        settle(700)
        page().highlight_panel.clips_tab_button.click()
        settle(300)
        return page().highlight_panel

    def choose(*names):
        """「加入待生成」 and 「移出」 on the cards, then the button that makes the cut."""
        from twobyteasr.studio.studio_highlight_ui import HighlightCandidateCard
        side = panel()
        for candidate in list(sequence_of(page().project).clip_candidates):
            if (candidate.status == 'accepted') != (candidate.id in names):
                card = next((c for c in side.findChildren(HighlightCandidateCard) if c.candidate_id == candidate.id), None)
                if candidate.id in names and card is not None:
                    card.accept_button.click()
                else:
                    page()._set_candidate_status(candidate.id, 'accepted' if candidate.id in names else 'suggested')
                settle(300)
        before = page().undo_stack.index()
        check(f'the button for the cut can be pressed {names}', side.generate_button.isEnabled())
        side.generate_button.click()
        settle(900)
        check(f'the cut is one step {names}', page().undo_stack.index() == before + 1, side.edit_result.text())

    def write(name, layer, text):
        studio = page()
        studio.select_cue(name)
        if layer == 'translation':
            from twobyteasr.studio.studio_translation_edit import edit_translation
            edit_translation(studio, name)
        else:
            studio._open_caption_editor(name, 'original')
        check(f'the caption editor opens {name} {layer}', wait(lambda: studio._caption_draft is not None, 10))
        studio.subtitle_edit_input.setPlainText(text)
        settle(300)
        studio.caption_confirm_button.click()
        settle(600)
        check(f'the caption editor is closed {name} {layer}', studio._caption_draft is None)

    def role(name, button):
        def act(dialog):
            wait(lambda: name in dialog.tiles, 20)
            dialog.grab().save(str(output / f'speakers-before-{button}.png'))
            dialog._set_selection([name]) if hasattr(dialog, '_set_selection') else None
            dialog._apply_move([name], button)
            settle(700)
            dialog.grab().save(str(output / f'speakers-after-{button}.png'))
        dialog_opened(act, page()._open_speaker_manager)

    def traditional():
        def act(dialog):
            scope = dialog.findChild(QComboBox, 'chineseScriptScope')
            scope.setCurrentIndex(scope.findData('all'))
            dialog.grab().save(str(output / 'script-dialog.png'))
            box = dialog.findChild(QDialogButtonBox)
            box.button(QDialogButtonBox.StandardButton.Ok).click()
        dialog_opened(act, page().chinese_script_actions['zh-Hant'].trigger)

    def open_again():
        path, ready = str(page().project_path), []
        window.open_studio_project(path, mode='edit', source='startup_audit', on_ready=lambda *a, **k: ready.append(1))
        check('the project opens again', wait(lambda: ready, 90))
        settle(1500)

    def save():
        done = []
        page().project_controller.save(on_finished=lambda path, error: done.append((str(path), error)))
        check('saved', wait(lambda: done, 60) and done[0][1] is None, done)

    def run():
        window._switch_page(window.pages.indexOf(window.studio_page))
        ready = []
        window.open_studio_project(os.environ['TWOBYTEASR_RECUT_PROJECT'], mode='edit', source='startup_audit',
                                   on_ready=lambda *a, **k: ready.append(1))
        check('the project opens', wait(lambda: ready and page() and page().project and len(page().project.cues) == 6, 120))
        settle(2500)
        check('the writer owns the project', attached(page().project) is not None)
        whole, everybody = look('01-whole'), people()
        by = {row[0]: row for row in whole}

        choose('first')
        cut = [moved(by['pass2'], FIRST[0], start=FIRST[0]), moved(by['guest1'], FIRST[0]), moved(by['pass3'], FIRST[0])]
        expect('02-first-highlight', cut)

        write('guest1', 'original', NEW_TEXT)
        write('guest1', 'translation', NEW_TRANSLATION)
        changed = look('03-changed-in-the-cut')
        mine = next(row for row in changed if row[0] == 'guest1')
        check('the words typed in the window are in the project', mine[3] == NEW_TEXT and mine[5] == NEW_TRANSLATION, mine)

        role('PASSER', 'ignore')
        check('the ignored speaker is out of the film', {row[4] for row in look('04-passer-ignored')} == {'GUEST'}, rows())

        traditional()
        check('the cut is in traditional characters', [row[3] for row in look('05-traditional')] == ['沒問題呀'], rows())

        choose('second')
        second = look('06-second-highlight')
        check('the second cut has the right captions', [row[0] for row in second] == ['host1', 'host2', 'guest1'], second)
        check('the second cut is in traditional characters', [row[3] for row in second] == ['大家好', '我們開始', '沒問題呀'], second)
        check('the second cut keeps the translations', [row[5] for row in second] ==
              ['line host1', 'line host2', NEW_TRANSLATION], second)

        role('PASSER', 'secondary')
        back = look('07-passer-is-back')
        check('the speaker is back in the cut, in place', [(row[0], row[1], row[2], row[3], row[5]) for row in back if row[4] == 'PASSER'] ==
              [(name, by[name][1] - SECOND[0], by[name][2] - SECOND[0], text, f'line {name}')
               for name, text in (('pass1', '看這邊'), ('pass2', '等一下說話'))], back)

        panel().restore_button.click()
        settle(900)
        wanted = [[name, by[name][1], by[name][2], text, by[name][4], other, None] for name, text, other in (
            ('host1', '大家好', 'line host1'), ('pass1', '看這邊', 'line pass1'), ('host2', '我們開始', 'line host2'),
            ('pass2', '等一下說話', 'line pass2'), ('guest1', '沒問題呀', NEW_TRANSLATION), ('pass3', '走了再見', 'line pass3'))]
        last = look('08-whole-again')
        picture('08-guest', by['guest1'][1] + 300)
        picture('08-passer', by['pass3'][1] + 300)
        check('the whole recording is complete again', [row[:6] + [None] for row in last] == wanted, dict(got=last, wanted=wanted))
        check('the words keep their times', all([word[1:] for word in row[6]] == [word[1:] for word in by[row[0]][6]]
              for row in last if row[0] != 'guest1'), last)
        check('everybody is there with name and colour', people() == everybody, people())

        stack, steps = page().undo_stack, page().undo_stack.index()
        result['steps'] = steps
        for _ in range(steps):
            stack.undo()
            settle(150)
        expect('09-everything-undone', whole)
        for _ in range(steps):
            stack.redo()
            settle(150)
        expect('10-everything-redone', last)

        save()
        check('the project on disk is a 2.0 one', Path(page().project_path).read_bytes()[:8] == b'2BYTES01')
        open_again()
        expect('11-opened-again', last)
        check('everybody is there after opening', people() == everybody, people())

        choose('first')
        check('another cut after opening again', [row[:6] for row in look('12-third-highlight')] ==
              [moved(wanted[3][:6] + [[['x', a, b] for _, a, b in by['pass2'][6]]], FIRST[0], start=FIRST[0])[:6]]
              + [[row[0], row[1] - FIRST[0], row[2] - FIRST[0], *row[3:6]] for row in wanted[4:]], rows())
        save()
        open_again()
        panel().restore_button.click()
        expect('13-whole-after-saving-a-cut', last)
        save()

    def run_all():
        try:
            for dialog in [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]:
                dialog.done(0)
            window.resize(1600, 950)
            window.showNormal()
            settle(500)
            run()
        except Exception:
            result['errors'].append(traceback.format_exc())
            window.grab().save(str(output / 'error.png'))
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        keep()

        def stopped():
            result['gui_shutdown'] = True
            keep()
        app.aboutToQuit.connect(stopped)
        window.close()
        QTimer.singleShot(15_000, app.quit)
    QTimer.singleShot(200, run_all)


def film(out):
    """One minute: a test picture with its own clock, a tone that changes every second."""
    path = out / 'film.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=640x360:rate=30:duration=60', '-f', 'lavfi', '-i',
                    'aevalsrc=0.1*sin(2*PI*(300+40*floor(t))*t):s=48000:d=60', '-c:v', 'libx264', '-g', '30',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', str(path)], check=True, timeout=300)
    return path


def recording(media, path):
    """Six captions of three speakers, each with a translation, measured words and the evidence of its recognition."""
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot
    from twobyteasr.subtitle_rules import subtitle_translation
    from twobyteasr.timeline.studio_caption_timeline import KEY
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of, store_sequence
    seen = GLOBAL_MEDIA_SERVICE.metadata(str(media)).to_dict()
    cues = [StudioCue(key, start, start + 250 * len(text), text, who, original_text=text) for key, start, text, who in LINES]
    project = SubtitleProject(StudioMedia(str(media), media.name, 60_000, seen['fingerprint'], width=640, height=360),
                              cues=cues, speakers=[StudioSpeaker('HOST', '主播'), StudioSpeaker('GUEST', NEW_NAME, color='#33AAFF'),
                                                   StudioSpeaker('PASSER', '路人', color='#FFAA33')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=640, height=360, fps=30)
    project.render_settings['_cue_domain'] = 'timeline'
    project.generation_metadata['language'] = {'code': 'zh'}
    project.studio_state[KEY] = {'version': 1, 'instances': {cue.id: dict(text=cue.text, word_alignment='exact_token_text', words=[
        dict(text=letter, char_start=i, char_end=i + 1, start_ms=cue.start_ms + 250 * i,
             end_ms=cue.start_ms + 250 * (i + 1), evidence_ref='e') for i, letter in enumerate(cue.text)])
        for cue in cues}}
    project.asr_evidence = {'e': dict(text=''.join(cue.text for cue in cues), start_ms=0, end_ms=60_000)}
    project.generation_metadata['speaker_recovery'] = {**candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in cues],
        source='filetrans'), 'allow_raw_recovery': False}
    for cue in cues:
        subtitle_translation.set_manual(project, cue.id, f'line {cue.id}')
    sequence = sequence_of(project)
    sequence.video_track_locked = False
    for track in project.video_tracks:
        track.locked = False
    sequence.clip_candidates = [HighlightCandidate('first', '第一段精华', *FIRST), HighlightCandidate('second', '第二段精华', *SECOND)]
    store_sequence(project, sequence)
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=580)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'tmp'):
        raise ValueError('A fresh output directory under the tree\'s tmp/ is required')
    for name in ('guard', 'local', 'roaming', 'temp', 'config'):
        (out / name).mkdir(parents=True)
    (out / 'guard/sitecustomize.py').write_text(GUARD, 'utf-8')
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
    first = out / 'projects/first/first.2byteproj'          # an audited window opens with a project of its own
    first.parent.mkdir(parents=True)
    save_project(SubtitleProject(media=StudioMedia(path='', display_name='first', duration_ms=0)), first)
    project = recording(film(out), out / 'projects/recording/recording.2byteproj')
    (out / 'config/2byteasr_settings.json').write_text(json.dumps(dict(schema_version=1, models={})), 'utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTE', 'TUBAI', '2BYTEASR'))}
    env.update(LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'), TEMP=str(out / 'temp'), TMP=str(out / 'temp'),
               **{'2BYTEASR_USER_DATA_ROOT': str(out / 'local')}, TWOBYTEASR_TEST_ROOT=str(out / 'profile'),
               TWOBYTEASR_DAILY_SOURCE=str(ROOT), TWOBYTEASR_RECUT_SCRIPT=str(Path(__file__).resolve()),
               TWOBYTEASR_RECUT_PROJECT=str(project), PYTHONPATH=os.pathsep.join((str(out / 'guard'), str(ROOT))),
               PYTHONUTF8='1', PYTHONFAULTHANDLER='1', PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='highlight-recut',
               TWOBYTEASR_STARTUP_PROJECT=str(first), TWOBYTEASR_INVOKER_CWD=str(ROOT),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    from isolated_windows_desktop import run_on_desktop
    started = time.monotonic()
    try:
        code = run_on_desktop([sys.executable, '-B', str(ROOT / 'quick_start.py')], cwd=ROOT, env=env,
                              output=out / 'process', timeout=args.timeout)
    except TimeoutError as error:
        code = str(error)
    path = out / 'result.json'
    result = json.loads(path.read_text('utf-8')) if path.exists() else {}
    summary = dict(passed=bool(result.get('passed') and result.get('daily') and result.get('gui_shutdown')), exit=code,
                   seconds=round(time.monotonic() - started), daily=result.get('daily'), steps=result.get('steps'),
                   checked=len(result.get('checks', [])), failed=[c for c in result.get('checks', []) if not c['passed']],
                   errors=[e[-1500:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
