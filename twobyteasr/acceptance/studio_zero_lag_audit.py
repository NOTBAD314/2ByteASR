"""Real-window check: cut, undo, gap, ripple, text edits and save in the full app (2026-12-07).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=studio-zero-lag`` (isolated data, from
``scripts/verify_studio_zero_lag_headed.py``; source or frozen). It opens a bilingual project whose
V1 is hidden and whose V2 starts at 9 s, the shape of the reported cut loop, and then:

* cuts and undoes while playing: the playhead never goes back and playback goes on;
* looks at the player's own picture around the cut, after undo and after a gap: never the grey card;
* plays with the in-process audio decoder and starts no ffmpeg;
* ripples, edits a caption and a translation, each with undo and redo;
* saves and reads the file back: captions and translations are the ones on screen.

Times are reported, not judged.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

GREY_CARD = 60                                      # the card is about 39, the test picture about 109


def start(window, output: Path):
    import psutil
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  executable=os.path.realpath(__import__('sys').executable),
                  frozen=bool(getattr(__import__('sys'), 'frozen', False)))
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    ffmpegs = {}

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(0.005)
        return until() if until is not None else True

    opened_at = [0.]

    def count_ffmpeg():
        for child in psutil.Process().children(recursive=True):
            try:
                if child.name().lower() == 'ffmpeg.exe':
                    ffmpegs.setdefault(child.pid, ' '.join(child.cmdline())[-300:])
            except psutil.Error:
                pass

    def play(page, seconds):
        samples, looked = [], 0.
        began = time.monotonic()
        while time.monotonic() - began < seconds:
            app.processEvents()
            samples.append(page.timeline.playhead_ms)
            if time.monotonic() - looked > .25:
                looked = time.monotonic()
                count_ffmpeg()
            time.sleep(0.01)
        back = [round(b - a) for a, b in zip(samples, samples[1:]) if b < a - 1]
        moved = samples[-1] - samples[0]
        return dict(from_ms=round(samples[0]), to_ms=round(samples[-1]), back=back[:5], paused=bool(page.video._paused),
                    ok=not back and not page.video._paused and seconds * 600 < moved < seconds * 1400)

    def level(page, name):
        path = output / f'{name}.png'
        page.video.controller._send(['screenshot-to-file', str(path), 'window'], timeout=5)
        image = QImage(str(path))
        if image.isNull():
            return 0
        points = [image.pixelColor(x, y) for x in range(image.width() // 3, image.width() * 2 // 3, 17)
                  for y in range(image.height() // 8, image.height() // 2, 17)]
        return round(sum((c.red() + c.green() + c.blue()) / 3 for c in points) / max(1, len(points)))

    def levels(page, name, times):
        found = {}
        for ms in times:
            page._seek(ms / 1000)
            settle(800)
            found[ms] = level(page, f'{name}-{ms}')
        return found

    def content(project):
        from ..projects.document_read import read_cues
        from ..subtitle_rules.subtitle_translation import translation_view
        return dict(cues=[(c.id, c.start_ms, c.end_ms, c.text) for c in read_cues(project)],
                    translations=json.loads(json.dumps(translation_view(project, include_status=False), default=str)))

    def playback(page):
        page.volume_slider.setValue(0)
        quiet = time.monotonic()                        # a new file gets its waveform and encoder checks once
        while time.monotonic() - quiet < 3 and time.monotonic() - opened_at[0] < 40:
            ffmpegs.clear()
            count_ffmpeg()
            if ffmpegs:
                quiet = time.monotonic()
            settle(200)
        page._seek(10.0)
        settle(1200)
        page._toggle_playback()
        check('playback starts', settle(5000, until=lambda: not page.video._paused))
        ffmpegs.clear()
        for name, action in (('playing', None), ('after a cut', page._split_video_at_playhead),
                             ('after undoing the cut', page.undo_stack.undo)):
            if action is not None:
                action()
            seen = play(page, 3)
            check(f'{name}: the playhead only goes forward', seen['ok'], seen)
        heard = getattr(page.audio_engine, '_telemetry', None) or {}
        check('audio is decoded in process', heard.get('decoder_backend') == 'pyav',
              {key: heard.get(key) for key in ('decoder_backend', 'decoder_error', 'state', 'underruns')})
        others = [line for line in ffmpegs.values() if '-ar 16000 -f s16le' not in line]
        check('no ffmpeg was started for playback (one waveform per new file is fine)', not others, list(ffmpegs.values()))
        window.grab().save(str(output / 'playing.png'))
        page._toggle_playback()
        settle(500)
        cut = 12_345
        page._seek(cut / 1000)
        settle(800)
        page._split_video_at_playhead()
        seen = levels(page, 'cut', (cut - 34, cut - 1, cut, cut + 34))
        check('there is a picture on both sides of the cut', min(seen.values()) > GREY_CARD, seen)
        page.undo_stack.undo()
        seen = levels(page, 'undone', (cut - 34, cut, cut + 34))
        check('there is a picture after undoing the cut', min(seen.values()) > GREY_CARD, seen)
        page._seek(8.2)
        settle(800)
        page._toggle_playback()
        settle(5000, until=lambda: not page.video._paused)
        seen = play(page, 2.5)
        check('playing out of a gap goes on into the clip', seen['ok'], seen)
        page._toggle_playback()
        settle(500)
        shown = level(page, 'after-gap')
        check('there is a picture after the gap', shown > GREY_CARD, shown)

    def edit(page, name, action, changed):
        """One edit, then undo and redo: one step, back to the same content, forward to the same content."""
        before, index = content(page.project), page.undo_stack.index()
        began = time.perf_counter()
        action()
        spent = (time.perf_counter() - began) * 1000
        settle(500)
        after = content(page.project)
        check(f'{name}: one undo step with the change in it', page.undo_stack.index() == index + 1
              and changed(before, after), page.undo_stack.index() - index)
        page.undo_stack.undo()
        settle(500)
        check(f'{name}: undo gives the content back', content(page.project) == before)
        page.undo_stack.redo()
        settle(500)
        check(f'{name}: redo makes the same change', content(page.project) == after)
        result['metrics'][name] = round(spent, 1)

    def editing(page):
        from ..timeline.studio_clip_edit import ripple_ranges_command
        page._set_bilingual_mode(True)
        page._seek(14.0)
        settle(800)
        first = content(page.project)['cues']
        target = next(row[0] for row in first if row[1] >= 14_000)
        edit(page, 'caption text', lambda: page.timeline.text_edit_committed.emit(target, False, '改过的字幕'),
             lambda old, new: dict((c[0], c[3]) for c in new['cues'])[target] == '改过的字幕')
        page.timeline.select_translation(target)
        settle(400)
        edit(page, 'translation', lambda: page.timeline.text_edit_committed.emit(target, True, 'Edited translation'),
             lambda old, new: 'Edited translation' in json.dumps(new['translations'][target]))
        from ..projects.document_read import read_cue_by_id
        card = page.cue_model.translation_text(read_cue_by_id(page.project, target))
        check('the card in the list shows the edited translation', card == 'Edited translation', card)
        last = first[-1]
        edit(page, 'ripple', lambda: page.undo_stack.push(
            ripple_ranges_command(page.project, [(20_000, 20_700)], page=page)),
            lambda old, new: new['cues'][-1][1] == last[1] - 700)
        settle(600)
        window.grab().save(str(output / 'edited.png'))

    def saving(page):
        from ..projects.studio_project import load_project
        shown, done = content(page.project), []
        page.save(on_finished=lambda *args: done.append(args))
        check('the project is saved', settle(20000, until=lambda: bool(done)) and page.undo_stack.isClean(), str(done)[:200])
        stored = content(load_project(project_path))
        check('the file has the captions on screen', stored['cues'] == shown['cues'],
              [pair for pair in zip(stored['cues'], shown['cues']) if pair[0] != pair[1]][:3])
        check('the file has the translations on screen', stored['translations'] == shown['translations'])

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page, opened_at[0] = studio(), time.monotonic()
                settle(2500)
                playback(page)
                editing(page)
                saving(page)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
