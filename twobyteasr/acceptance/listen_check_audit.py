"""Real-window walk of 智能听校 (the listen-check mode of the workbench).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=listen-check`` (isolated data, started by
``scripts/verify_listen_check_headed.py``). The project holds a real recording's sound and its
recognised words; the walk enters the mode, plays an item and reads what the player was asked for,
takes each kind of decision, undoes one, locks the caption track, fills a stretch without a caption,
saves and reads the project back, then opens a project with ten thousand items and times the list.
With ``projects`` in the case file only those already recognised projects are opened, and only times
and memory are measured (``measure_projects``).

The pointer is not moved: keys and clicks are Qt events sent to the program's own widgets. The
workbench volume is zero, so the sound device runs but nothing is heard - except around the one
decision that must become a learning sample: a decision counts as made by ear only when the clip
played past the doubtful part with the volume above zero, so the volume is 2 % there.
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
import traceback
from collections import Counter
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots=[], measures={})
    page = None

    def write():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def note(name, ok, **facts):
        result['steps'].append(dict(name=name, ok=bool(ok), **facts))
        write()

    def shot(name, widget=None):
        settle(350)
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(name)

    def studio():
        return window.built_page('studio')

    def open_project(path, wait=120000):
        window.open_studio_project(str(path))
        return settle(wait, until=lambda: studio() is not None and studio().project is not None
                      and str(getattr(studio().project, 'project_path', '') or path) and studio().isVisible()
                      and not window._studio_loading_session.active and studio()._readiness.ready
                      and Path(str(studio().project_path or '')).name == Path(str(path)).name)

    def text_of(cue_id):
        return next((cue.text for cue in page.project.cues if cue.id == cue_id), None)

    def saved():
        return page.project.studio_state.get('current_issue_decisions', {})

    def control():
        return page._listen_check()

    def view():
        return control().panel.view

    def focus_list():
        window.activateWindow()
        view().setFocus()
        settle(60)

    def click_row(row):
        """A left click in the middle of this row (Qt events on the list's own viewport)."""
        index = control().panel.model.index(row)
        view().scrollTo(index)
        settle(40)
        QTest.mouseClick(view().viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         view().visualRect(index).center())

    def rows_where(test):
        model = control().panel.model
        return [row for row in range(model.rowCount()) if test(model.item(row))]

    def row_of_cue(cue_id, kind=None):
        found = rows_where(lambda item: item['cue_id'] == cue_id and (kind is None or item['kind'] == kind))
        return found[0] if found else -1

    def first_allowed(decision, test=lambda item: True):
        for row in rows_where(lambda item: item['state'] == 'open' and item.get('cue_id') and test(item)):
            if control().allowed(control().panel.model.item(row))[decision] == '':
                return row
        return -1

    def go(row):
        """Click this row like a user (its sound starts); the item now shown."""
        if row < 0:
            raise RuntimeError('the list has no item for this step')
        own = control()
        if view().currentIndex().row() != row:
            click_row(row)
        settle(120)
        return own.current_item()

    def ahead():
        """Is the next open item's sound already decoded?"""
        own = control()
        item = own._after_current()
        if item is None:
            return None
        try:
            plan = own.player._prepare(page.project, item, None)[1]
            return dict(item=item['id'], decoded=own.player.player.cached(plan) is not None)
        except Exception as exc:  # noqa: BLE001
            return dict(item=item['id'], error=str(exc)[:200])

    def key(which, modifier=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(view(), which, modifier)

    def wait_playing(item_id, ms=6000):
        own = control()
        return settle(ms, until=lambda: own.player.item_id == item_id and own.player.state == 'playing')

    def timed_key(which, modifier=Qt.KeyboardModifier.NoModifier):
        """(ms until the list shows the result, ms until the next item's sound plays or None)."""
        own = control()
        begun = time.perf_counter()
        key(which, modifier)
        view().viewport().repaint()
        shown = (time.perf_counter()-begun)*1000
        item = own.current_item()
        sound = None
        if item is not None and own.options['auto_play'] and wait_playing(item['id'], 5000):
            sound = (time.perf_counter()-begun)*1000
        return round(shown, 1), (round(sound, 1) if sound is not None else None)

    def walk():
        nonlocal page
        from ..design.theme_manager import apply_theme
        from ..projects.studio_project import load_project
        from ..subtitle_rules import listen_candidates as candidates
        window.showNormal()
        window.resize(*spec.get('window', (1600, 900)))
        window.raise_()
        settle(1500)
        if not open_project(spec['project']):
            raise RuntimeError('the project did not open')
        page = studio()
        page.volume_slider.setValue(0)
        apply_theme(spec.get('theme', 'plum'), app)
        settle(2500)
        media = Path(spec['media'])
        # ---------------------------------------------------------------- entering
        chip = page.listen_entry_chip
        note('the entry is a fourth button beside the caption filters',
             chip.isVisible() and chip.text() == '听校' and chip.geometry().right() <= chip.parentWidget().width()
             and all(button.isVisible() for button in page.cue_filter_buttons.values()),
             filters=[button.text() for button in page.cue_filter_buttons.values()], entry=chip.text())
        shot('00-entry')
        begun = time.perf_counter()
        page.listen_entry_chip.click()
        view().viewport().repaint()
        opened = (time.perf_counter()-begun)*1000
        own = control()
        focus_list()
        counts = own.items.counts()
        kinds = Counter(item['kind'] for item in own.items.items)
        note('the mode takes the caption list\'s place and lists the real recording\'s doubtful spots',
             page._listen_mode and page.cue_list_stack.currentWidget() is own.panel and own.frame.isVisible()
             and own.panel.model.rowCount() >= 6 and len(kinds) >= 4 and QApplication.focusWidget() is view(),
             open_ms=round(opened, 1), build_ms=round(own.timings.get('build_ms', 0), 1), counts=counts, kinds=dict(kinds),
             captions=len(page.project.cues))
        result['measures']['real_project'] = dict(captions=len(page.project.cues), items=len(own.items.items),
                                                 open_ms=round(opened, 1), build_ms=round(own.timings.get('build_ms', 0), 1))
        note('nothing sounds before the user asks', own.player.state == '' and own.player.last_request is None)
        whole = [row for row in range(own.panel.model.rowCount())
                 if view().viewport().rect().contains(view().visualRect(own.panel.model.index(row)))]
        result['measures']['layout'] = dict(
            window=[window.width(), window.height()], list=[view().width(), view().height()], whole_rows=len(whole),
            strip_height=own.frame.height(), picture=[page.video.width(), page.video.height()],
            chips_fit=all(button.isVisible() and button.geometry().right() <= button.parentWidget().width()
                          for button in (*own.panel.chips.values(), own.panel.more)),
            entry_chip=[page.listen_entry_chip.isVisible(), page.listen_entry_chip.text()])
        note('the list shows at least two whole items and the picture keeps its place',
             len(whole) >= 2 and page.video.height() >= 180 and result['measures']['layout']['chips_fit'],
             **result['measures']['layout'])
        shot('01-list')
        # ---------------------------------------------------------------- hearing
        cases = spec['cases']
        target = cases['head_word']
        row = row_of_cue(target['cue'])
        begun = time.perf_counter()
        click_row(row)
        item = own.current_item()
        played = wait_playing(item['id'])
        first_sound = (time.perf_counter()-begun)*1000
        request = dict(own.player.last_request or {})
        low, high = target['start'], target['end']
        wanted = [round(max(0., low-own.options['before']), 3), round(high+own.options['after'], 3)]
        note('clicking an item plays the original sound of that place in the recognised file',
             played and Path(str(request.get('path'))) == media
             and abs(request['suspect'][0]-low) < .011 and abs(request['suspect'][1]-high) < .011
             and abs(request['source_range'][0]-wanted[0]) < .03 and abs(request['source_range'][1]-wanted[1]) < .03
             and request.get('scope') == 'suspect' and float(request.get('rate')) == 1.0,
             item=item['id'], asked=dict(path=str(request.get('path')), source_range=request.get('source_range'),
                                         suspect=request.get('suspect'), stream_index=request.get('stream_index'),
                                         scope=request.get('scope'), rate=request.get('rate'), cache_hit=request.get('cache_hit')),
             expected=dict(suspect=[low, high], source_range=wanted), click_to_sound_ms=round(first_sound, 1))
        settle(2500, until=lambda: own._wave is not None)
        own.player.loop = True
        shot('02-playing')
        note('the strip shows the clip\'s waveform with the doubtful stretch marked',
             own._wave is not None and len(own._wave.get('peaks') or ()) > 50 and own.strip.sound_note.text() == '',
             suspect_fraction=[round(v, 3) for v in (own._wave or {}).get('suspect') or ()])
        own.player.loop = bool(own.options['loop'])
        key(Qt.Key.Key_Space)
        stopped = settle(1500, until=lambda: own.player.state in ('', 'paused'))
        begun = time.perf_counter()
        key(Qt.Key.Key_Space)
        again = settle(4000, until=lambda: own.player.state == 'playing')
        replay = (time.perf_counter()-begun)*1000
        note('Space stops the clip and plays it again', stopped and again, key_to_sound_ms=round(replay, 1),
             cache_hit=(own.player.last_request or {}).get('cache_hit'))
        # the other scopes ask for longer stretches of the same file
        own.strip.scope_group.buttons['line'].click()
        settle(3000, until=lambda: own.player.state == 'playing' and (own.player.last_request or {}).get('scope') == 'line')
        line = dict(own.player.last_request or {})
        own.strip.scope_group.buttons['neighbours'].click()
        settle(3000, until=lambda: own.player.state == 'playing' and (own.player.last_request or {}).get('scope') == 'neighbours')
        near = dict(own.player.last_request or {})
        own.strip.rate_group.buttons[0.5].click()
        settle(3000, until=lambda: own.player.state == 'playing' and float((own.player.last_request or {}).get('rate') or 0) == .5)
        slow = dict(own.player.last_request or {})
        note('整句 and 前后句 widen the stretch around the same suspect; 0.5× keeps the stretch',
             line.get('scope') == 'line' and near.get('scope') == 'neighbours'
             and line['source_range'][0] <= low and line['source_range'][1] >= high
             and near['source_range'][0] <= line['source_range'][0] and near['source_range'][1] >= line['source_range'][1]
             and slow.get('source_range') == near.get('source_range') and QApplication.focusWidget() is view(),
             line=line.get('source_range'), neighbours=near.get('source_range'), slow_rate=slow.get('rate'))
        own.strip.rate_group.buttons[1.0].click()
        own.strip.scope_group.buttons['suspect'].click()
        settle(300)
        own.strip.details_button.click()
        settle(300)
        shown = own.strip.details.text()
        note('the fold opens with what exists for this item and no percentage',
             own.strip.details_scroll.isVisible() and '主识别原文' in shown and '词级时间' in shown and '本地声音数值' in shown
             and '%' not in shown and '％' not in shown)
        shot('03-details')
        own.strip.details_button.click()
        own.player.stop()
        settle(200)
        # Everything so far played with the volume at zero: nobody could have heard it, so this item
        # does not count as heard yet. The volume goes to 2 % for the decision that must be learned.
        silent = bool(own._heard.get(item['id']))
        page.volume_slider.setValue(2)
        key(Qt.Key.Key_Space)
        sounding = settle(4000, until=lambda: own.player.state == 'playing')
        early = bool(own._heard.get(item['id']))
        went_by = settle(8000, until=lambda: bool(own._heard.get(item['id'])))
        note('a play counts as heard only with the volume up, once the doubtful part has gone by',
             not silent and sounding and went_by, heard_at_volume_zero=silent, heard_right_after_the_start=early,
             volume=page.volume_slider.value(), vocals=(own.player.last_request or {}).get('vocals'))
        # ---------------------------------------------------------------- decisions
        latencies, sounds = [], []
        kept = {case['cue'] for case in cases.values() if case.get('cue')}      # captions other steps need untouched
        steps = page.undo_stack.count()
        before = text_of(target['cue'])
        next_ready = ahead()
        shown_ms, sound_ms = timed_key(Qt.Key.Key_A)
        latencies.append(shown_ms)
        sounds.append(sound_ms)
        entry = saved().get(item['id']) or {}
        from ..timeline import listen_commands as decisions
        has_learning = decisions._learning() is not None
        note('A removes the doubtful first word, saves the decision as one undo step and moves on',
             text_of(target['cue']) == before[len(target['word']):] and entry.get('decision') == 'confirm_extra'
             and 'unverified' not in entry and (entry.get('learned') is True or not has_learning)   # it was heard
             and entry.get('edit_intent') == 'ASR_INSERTION' and page.undo_stack.count() == steps+1
             and own.current_item()['id'] != item['id'] and own.current_item()['state'] == 'open',
             before=before, after=text_of(target['cue']), key_to_next_ms=shown_ms, key_to_sound_ms=sound_ms,
             next_ahead=next_ready, next_cache_hit=(own.player.last_request or {}).get('cache_hit'),
             next_item=(own.player.last_request or {}).get('item_id'))
        page.volume_slider.setValue(0)
        # S: a word the program had removed is put back
        gone = cases['removed']
        item = go(row_of_cue(gone['cue']))
        before = text_of(gone['cue'])
        shown_ms, sound_ms = timed_key(Qt.Key.Key_S)
        latencies.append(shown_ms)
        sounds.append(sound_ms)
        note('S puts back a word the program had removed', text_of(gone['cue']) == gone['full'] and before == gone['cut']
             and saved()[item['id']]['decision'] == 'keep_spoken' and saved()[item['id']]['edit_intent'] == 'ASR_CORRECT_KEEP',
             before=before, after=text_of(gone['cue']))
        # F: a word the program moved to the next caption goes back, every character kept
        moved = cases['moved']
        item = go(row_of_cue(moved['cue']))
        joined = text_of(moved['cue'])+text_of(moved['next'])
        shown_ms, sound_ms = timed_key(Qt.Key.Key_F)
        latencies.append(shown_ms)
        sounds.append(sound_ms)
        note('F moves the word back to the previous caption and keeps every character',
             text_of(moved['cue'])+text_of(moved['next']) == joined and text_of(moved['cue']).endswith(moved['word'])
             and saved()[item['id']]['decision'] == 'move_prev',
             first=text_of(moved['cue']), second=text_of(moved['next']), intent=saved()[item['id']]['edit_intent'])
        # Shift+F on the first item where it applies (a doubtful last word with a caption after it)
        row = first_allowed('move_next', lambda item: not (item.get('evidence') or {}).get('program'))
        if row >= 0:
            item = go(row)
            pair = (item['cue_id'], item['next_cue_id'])
            joined = text_of(pair[0])+text_of(pair[1])
            shown_ms, sound_ms = timed_key(Qt.Key.Key_F, Qt.KeyboardModifier.ShiftModifier)
            latencies.append(shown_ms)
            note('Shift+F moves the last word to the next caption and keeps every character',
                 text_of(pair[0])+text_of(pair[1]) == joined and saved()[item['id']]['decision'] == 'move_next',
                 kind=item['kind'], first=text_of(pair[0]), second=text_of(pair[1]), intent=saved()[item['id']]['edit_intent'])
        else:
            note('Shift+F: no item of this recording has a doubtful last word that can move', True, skipped=True)
        # X, U, K change no text and are never learned
        for which, name, intent in ((Qt.Key.Key_X, 'editing_choice', 'CREATIVE_EDIT'), (Qt.Key.Key_U, 'unsure', 'UNKNOWN'),
                                    (Qt.Key.Key_K, 'skip', 'SKIPPED')):
            item = go(first_allowed(name, lambda item: item['cue_id'] not in kept))
            was = text_of(item['cue_id'])
            next_ready = ahead()
            shown_ms, sound_ms = timed_key(which)
            latencies.append(shown_ms)
            sounds.append(sound_ms)
            entry = saved().get(item['id']) or {}
            note(f'{name}: the text stays and the decision is saved as not learned',
                 text_of(item['cue_id']) == was and entry.get('decision') == name and entry.get('edit_intent') == intent
                 and entry.get('learned') is False, kind=item['kind'], status=entry.get('status'),
                 key_to_next_ms=shown_ms, key_to_sound_ms=sound_ms, next_ahead=next_ready,
                 next_cache_hit=(own.player.last_request or {}).get('cache_hit'))
        # D: the editor in the strip, the kind of edit shown before saving
        fix = cases['correct']
        item = go(row_of_cue(fix['cue']))
        steps = page.undo_stack.count()
        key(Qt.Key.Key_D)
        editor = own.strip.editor
        opened_editor = settle(1000, until=lambda: editor.isVisible() and QApplication.focusWidget() is editor.input)
        selected = editor.input.selectedText()
        settle(400)                                     # the picture follows the item a moment later: the keys must stay
        opened_editor = opened_editor and QApplication.focusWidget() is editor.input and editor.input.selectedText() == selected
        key(Qt.Key.Key_A)                               # a decision key while the text box is open does nothing
        QTest.keyClicks(editor.input, 'ak')             # and typed letters are text
        typed_latin = editor.input.text()
        editor.input.selectAll()
        composing = QInputMethodEvent(fix['compose'], [])
        app.sendEvent(editor.input, composing)
        settle(80)
        mid_composition = dict(text=text_of(fix['cue']), saved=item['id'] in saved())
        commit = QInputMethodEvent()
        commit.setCommitString(fix['typed'])
        app.sendEvent(editor.input, commit)
        settle(150)
        shown_intent = editor.intent()
        note('D opens the editor in the strip; decision keys are plain typing there, also during IME composition',
             opened_editor and selected == fix['word'] and 'ak' in typed_latin and mid_composition['text'] == fix['before']
             and not mid_composition['saved'] and editor.input.text() == fix['typed'] and text_of(fix['cue']) == fix['before'],
             selected=selected, typed_latin=typed_latin, text=editor.input.text(), intent=shown_intent, hint=editor.hint.text())
        shot('04-correct-editor')
        if shown_intent is None:
            editor.intents['ASR_INSERTION'].click()
            settle(100)
        chosen = editor.intent()
        QTest.keyClick(editor.input, Qt.Key.Key_Return)
        settle(200)
        entry = saved().get(item['id']) or {}
        note('Enter saves the correction with the shown kind of edit as one undo step',
             text_of(fix['cue']) == fix['typed'] and entry.get('decision') == 'correct' and entry.get('edit_intent') == chosen
             and page.undo_stack.count() == steps+1 and not editor.isVisible() and QApplication.focusWidget() is view(),
             intent=chosen, classified=shown_intent)
        own.player.stop()
        # Ctrl+Z undoes that decision and stands on its item again
        key(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        settle(700)
        chosen_cue = getattr(page, 'selected_cue_id', None)
        note('Ctrl+Z undoes the last decision and returns to its item, the timeline with it',
             text_of(fix['cue']) == fix['before'] and item['id'] not in saved() and own.current_item()['id'] == item['id']
             and own.current_item()['state'] == 'open' and chosen_cue == fix['cue']
             and QApplication.focusWidget() is view(), said=own.strip.message.text(), selected_cue=chosen_cue)
        # a locked caption track refuses, with a sentence
        row = first_allowed('confirm_extra', lambda item: item.get('span') and item['span'][1] > item['span'][0])
        item = go(row)
        was, steps = text_of(item['cue_id']), page.undo_stack.count()
        speaker = next(cue.speaker_id for cue in page.project.cues if cue.id == item['cue_id'])
        page.timeline.locked_speakers.add(speaker)
        key(Qt.Key.Key_A)
        settle(150)
        note('a locked caption track refuses the change and says so',
             text_of(item['cue_id']) == was and item['id'] not in saved() and page.undo_stack.count() == steps
             and '锁定' in own.strip.message.text(), said=own.strip.message.text())
        shot('05-locked')
        page.timeline.locked_speakers.discard(speaker)
        # a stretch without a caption: 疑似漏字, the editor proposes what the other model heard
        own.panel.chips['missing'].click()
        settle(200)
        gap_rows = rows_where(lambda item: item['kind'] == 'speech_gap' and item['state'] == 'open')
        if gap_rows:
            wanted_gap = cases.get('gap') or {}
            pick = next((row for row in gap_rows
                         if wanted_gap and abs(own.panel.model.item(row)['source_range'][0]-wanted_gap['start']) < 1.5), gap_rows[0])
            click_row(pick)
            item = own.current_item()
            wait_playing(item['id'], 5000)
            gap_request = dict(own.player.last_request or {})
            shot('06-missing-filter')
            own.player.stop()
            count = len(page.project.cues)
            key(Qt.Key.Key_D)
            settle(300)
            proposed = editor.input.text()
            shot('07-gap-editor')
            if not proposed:
                editor.input.setText(wanted_gap.get('text') or '补上的字幕')
            QTest.keyClick(editor.input, Qt.Key.Key_Return)
            settle(400)
            added = [cue for cue in page.project.cues if cue.id.startswith('listen-')]
            note('修改 on a stretch without a caption adds a caption there with the confirmed text',
                 len(page.project.cues) == count+1 and len(added) == 1 and added[0].text == (proposed or wanted_gap.get('text'))
                 and abs(added[0].start_ms/1000-item['source_range'][0]) < .05,
                 proposed=proposed, added=[added[0].start_ms, added[0].end_ms, added[0].text] if added else None,
                 asked=gap_request.get('source_range'), clock=item.get('clock'))
            own.player.stop()
        else:
            note('this recording has no stretch of speech without a caption', True, skipped=True)
        menu = own.panel.more_menu()
        menu.popup(own.panel.more.mapToGlobal(QPoint(0, own.panel.more.height()+4)))
        settle(400)
        menu.grab().save(str(output / '08-more-menu.png'))
        said = [action.text() for action in menu.actions()]
        next(action for action in menu.actions() if action.data() == 'done').trigger()
        menu.close()
        settle(300)
        note('「更多」 holds the decided, open, skipped and learned lists with their counts',
             len(said) == 5 and said[0].startswith('已处理 ') and own.panel.more.isChecked()
             and own.panel.more.text().startswith('已处理 '), lines=said, button=own.panel.more.text())
        done_rows = own.panel.model.rowCount()
        note('已处理 lists what was decided', done_rows >= 6 and done_rows == own.items.counts()['done'], rows=done_rows,
             counts=own.items.counts())
        shot('08-done')
        result['measures']['decisions'] = dict(
            key_to_next_item_ms=dict(values=latencies, median=round(statistics.median(latencies), 1), max=max(latencies)),
            key_to_sound_next_ms=[value for value in sounds if value is not None],
            click_to_sound_first_ms=round(first_sound, 1), replay_key_to_sound_ms=round(replay, 1))
        # a file that is not the one recognition heard is never played in its place
        own.panel.chips['top'].click()
        settle(300)
        own.player.stop()
        recorded = page.project.generation_metadata['media_identity']
        true_size = recorded['size']
        recorded['size'] = true_size+1                  # as if the file on disk were another one
        try:
            asked_before = dict(own.player.last_request or {})
            target_row = next(row for row in rows_where(lambda item: item['state'] == 'open' and item.get('cue_id'))
                              if row != view().currentIndex().row())
            item = go(target_row)
            settle(900)
            asked_after = own.player.last_request
            refused = (own.player.state != 'playing' and (asked_after is None or asked_after.get('item_id') != item['id'])
                       and own.strip.sound_note.isVisible() and own.strip.sound_note.text() != '')
            said = own.strip.sound_note.text()
            shot('15-other-file')
            # decided without the recognised sound: the decision is saved, and it is no sample
            key(Qt.Key.Key_S)
            settle(250)
            unheard = dict(saved().get(item['id']) or {})
            own.undo()
            settle(400)
        finally:
            recorded['size'] = true_size
        key(Qt.Key.Key_Space)
        back = wait_playing(item['id'], 5000)
        note('a file that is not the recognised one is not played, and the strip says why; the right file plays again',
             refused and back and (own.player.last_request or {}).get('item_id') == item['id']
             and unheard.get('decision') == 'keep_spoken' and unheard.get('learned') is False
             and unheard.get('unverified') is True and item['id'] not in saved(), said=said, unheard=unheard,
             asked_before=asked_before.get('item_id'), asked_after=(asked_after or {}).get('item_id'))
        own.player.stop()
        # the options, and the keys in the key settings
        menu = own.options_menu()
        menu.popup(own.strip.options_button.mapToGlobal(QPoint(0, own.strip.options_button.height()+2)))
        settle(400)
        menu.grab().save(str(output / '12-options-menu.png'))
        lines = [action.text() for action in menu.actions() if action.text()]
        menu.close()
        # six settings, then the two label-file actions the label bar also offers
        note('选项 holds the six settings of the mode', len(lines) == 8 and lines[0] == '决定后自动到下一处'
             and lines[1] == '到了就自动播放' and lines[6:] == ['导出人工标注…', '载入人工标注…'], lines=lines)
        from PySide6.QtWidgets import QLabel, QScrollArea
        from ..studio.studio_shortcuts import ShortcutSettingsPanel
        from ..studio import shortcut_registry as registry
        keys_panel = ShortcutSettingsPanel(page._shortcut_values, None)
        keys_panel.resize(620, 780)
        keys_panel.show()
        wanted = [action.label for action in registry.ACTIONS if action.scope == 'studio.listen']
        listed = lambda: {label.text() for label in keys_panel.findChildren(QLabel)}  # noqa: E731
        settle(8000, until=lambda: all(any(name in text for text in listed()) for name in wanted))
        first = next((label for label in keys_panel.findChildren(QLabel) if wanted[0] in label.text()), None)
        area = keys_panel.findChild(QScrollArea)
        if first is not None and area is not None:
            area.verticalScrollBar().setValue(max(0, first.mapTo(area.widget(), QPoint(0, 0)).y()-70))
        settle(500)
        keys_panel.grab().save(str(output / '13-key-settings.png'))
        note('the key settings list the thirteen 听校 commands, each with its key',
             len(wanted) == 13 and all(any(name in text for text in listed()) for name in wanted), commands=wanted)
        keys_panel.close()
        keys_panel.deleteLater()
        focus_list()
        # a light theme
        own.panel.chips['top'].click()
        apply_theme(spec.get('light_theme', 'warm'), app)
        settle(1500)
        focus_list()
        shot('09-light')
        apply_theme(spec.get('theme', 'plum'), app)
        settle(1200)
        # ---------------------------------------------------------------- saving and reading back
        decided = dict(saved())
        texts = {cue.id: cue.text for cue in page.project.cues}
        key(Qt.Key.Key_Escape)
        settle(300)
        segments = [*page.cue_filter_buttons.values(), page.listen_entry_chip]
        places = [(button.text(), button.geometry().x(), button.width()) for button in segments]
        apart = all(segments[index].geometry().right() < segments[index+1].geometry().x() for index in range(len(segments)-1))
        note('Esc leaves the mode: the caption list is back and the entry shows what is still open',
             not page._listen_mode and page.cue_list_stack.currentIndex() == 0 and not own.frame.isVisible()
             and page.listen_entry_chip.text().startswith('听校 ') and apart
             and segments[-1].geometry().right() <= page.cue_filter_track.width()
             and max(width for _text, _x, width in places)-min(width for _text, _x, width in places) <= 2,
             entry=page.listen_entry_chip.text(), segments=places, track=page.cue_filter_track.width())
        # an ordinary edit teaches nothing; 「标记为识别修正…」 makes it a decision, the caption untouched
        from ..studio.listen_check_ui import RecognitionFixDialog, add_recognition_fix_menu
        busy = {value for entry in own.items.items for value in (entry.get('cue_id'), entry.get('prev_cue_id'), entry.get('next_cue_id'))}
        plain = next(cue for cue in page.project.cues if cue.id not in busy and len(cue.text) >= 5)
        old, new = plain.text, plain.text[:-1]
        before_count, steps = len(saved()), page.undo_stack.index()      # index: an undone step may wait above it
        page.cue_controller.set_text(plain.id, new, command_text='编辑原文')
        settle(200)
        ordinary = len(saved()) == before_count and text_of(plain.id) == new
        from ..design.studio_theme import create_studio_menu
        caption_menu = create_studio_menu(page)
        entry_action = add_recognition_fix_menu(page, caption_menu, plain.id)
        dialog = RecognitionFixDialog(page, plain.id)
        dialog.show()
        settle(700)
        guessed, kind = dialog.original.text(), dialog.intent()
        if kind is None:
            dialog.intents['ASR_INSERTION'].click()
            settle(200)
        dialog.grab().save(str(output / '14-recognition-fix.png'))
        picture = dialog.intents[dialog.intent()].grab().toImage()
        other = next(button for name, button in dialog.intents.items() if name != dialog.intent()).grab().toImage()
        told_apart = picture.pixelColor(6, picture.height()//2) != other.pixelColor(6, other.height()//2)
        chosen_kind = dialog.intent()
        dialog.accept()
        settle(300)
        marked = [entry for name, entry in saved().items() if name.startswith(f'listen:suspect_word:{plain.id}:')]
        note('an ordinary edit is no sample; 「标记为识别修正…」 saves it as a decision and leaves the caption alone',
             ordinary and entry_action.text() == '标记为识别修正…' and guessed == old and dialog.result_of_mark is not None
             and told_apart
             and len(marked) == 1 and marked[0]['decision'] == 'correct' and marked[0]['edit_intent'] == chosen_kind
             and text_of(plain.id) == new and page.undo_stack.index() == steps+2,
             before=old, after=new, guessed=guessed, classified=kind, saved_as=chosen_kind,
             learned=marked[0].get('learned') if marked else None)
        decided = dict(saved())
        texts = {cue.id: cue.text for cue in page.project.cues}
        shot('10-caption-list')
        page.save()
        settle(15000, until=lambda: not page.project_controller.dirty_guard.is_dirty())
        again = load_project(spec['project'])
        back = again.studio_state.get('current_issue_decisions', {})
        rebuilt = candidates.build(again)
        note('the saved project holds every decision and the edited texts, and rebuilds the same states',
             set(back) == set(decided) and all(back[key_]['decision'] == decided[key_]['decision'] for key_ in decided)
             and {cue.id: cue.text for cue in again.cues} == texts
             and rebuilt.counts()['done'] >= own.items.counts()['done'] and rebuilt.counts()['skipped'] == 1,
             decisions=len(back), by_decision=dict(Counter(entry['decision'] for entry in back.values())),
             counts=rebuilt.counts())
        page.listen_entry_chip.click()
        settle(300)
        own = control()
        note('entering again shows the decided items as decided', own.items.counts()['done'] == rebuilt.counts()['done']
             and own.panel.model.rowCount() == own.items.counts()['top'], counts=own.items.counts())
        key(Qt.Key.Key_Escape)
        settle(200)
        page.undo_stack.setClean()
        # ---------------------------------------------------------------- ten thousand items
        if spec.get('big') and open_project(spec['big'], 300000):
            page = studio()
            settle(1500)
            begun = time.perf_counter()
            page.listen_entry_chip.click()
            view().viewport().repaint()
            opened = (time.perf_counter()-begun)*1000
            own = control()
            focus_list()
            total = own.panel.model.rowCount()
            bar = view().verticalScrollBar()
            frames = []
            for step in range(240):
                bar.setValue(min(bar.maximum(), bar.value()+77))
                begun = time.perf_counter()
                view().viewport().repaint()
                frames.append((time.perf_counter()-begun)*1000)
            jumps = []
            for step in range(0, total, max(1, total//40)):
                begun = time.perf_counter()
                view().scrollTo(own.panel.model.index(step))
                view().viewport().repaint()
                jumps.append((time.perf_counter()-begun)*1000)
            bar.setValue(0)
            own.set_option('auto_play', False)
            go(1)
            go(0)
            keys = []
            for which in [Qt.Key.Key_A]*20+[Qt.Key.Key_U]*20:
                begun = time.perf_counter()
                key(which)
                view().viewport().repaint()
                keys.append((time.perf_counter()-begun)*1000)
            own.set_option('auto_play', True)
            frames.sort()
            measure = dict(
                captions=len(page.project.cues), items=total, open_ms=round(opened, 1),
                build_ms=round(own.timings.get('build_ms', 0), 1),
                scroll_frame_ms=dict(median=round(statistics.median(frames), 2), p95=round(frames[int(len(frames)*.95)], 2),
                                     max=round(frames[-1], 2)),
                jump_frame_ms=dict(median=round(statistics.median(jumps), 2), max=round(max(jumps), 2)),
                key_to_next_item_ms=dict(median=round(statistics.median(keys), 1), max=round(max(keys), 1),
                                         text_change_median=round(statistics.median(keys[:20]), 1),
                                         no_text_median=round(statistics.median(keys[20:]), 1)),
                row_widgets=len(view().viewport().children()))
            result['measures']['ten_thousand'] = measure
            note('ten thousand items: the list opens, scrolls and takes decisions without a widget per row',
                 total == 10_000 and len(saved()) == 40 and measure['row_widgets'] <= 2
                 and measure['scroll_frame_ms']['p95'] < 16.7 and measure['key_to_next_item_ms']['median'] < 100, **measure)
            shot('11-ten-thousand')
            key(Qt.Key.Key_Escape)
            page.undo_stack.setClean()
        else:
            window.grab().save(str(output / 'failure-big.png'))
            seen = studio()
            note('the ten-thousand-item project opened', not spec.get('big'), skipped=not spec.get('big'),
                 project=seen.project is not None, path=str(getattr(seen, 'project_path', '')),
                 loading=bool(window._studio_loading_session.active), ready=bool(seen._readiness.ready),
                 visible=seen.isVisible(), dirty=bool(seen.project_controller.dirty_guard.is_dirty()))

    def memory_mb():
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD), ('peak', ctypes.c_size_t), ('now', ctypes.c_size_t),
                        *((f'q{n}', ctypes.c_size_t) for n in range(6)), ('private', ctypes.c_size_t)]
        counters = Counters(cb=ctypes.sizeof(Counters))
        call = ctypes.windll.psapi.GetProcessMemoryInfo
        call.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        call(wintypes.HANDLE(-1), ctypes.byref(counters), counters.cb)
        return round(counters.private/1048576)

    def spread(values):
        values = sorted(value for value in values if value is not None)
        return dict(n=len(values), median=round(statistics.median(values), 1), p95=round(values[int(len(values)*.95)], 1),
                    max=round(values[-1], 1)) if values else dict(n=0)

    def measure_projects():
        """Long recordings: ms to enter, from a key to the next item, from a key to the first sample taken by
        the sound device - with the next item decoded ahead, and for a jump to a far row (nothing decoded)."""
        nonlocal page
        window.showNormal()
        window.resize(*spec.get('window', (1600, 900)))
        window.raise_()
        settle(1500)

        def first_sound(begun, item_id, ms=30000):
            own = control()
            heard = settle(ms, until=lambda: own.player.item_id == item_id and (
                own.player.state == 'failed' or (own.player.player.position_ms() or 0) > 0))
            return (time.perf_counter()-begun)*1000 if heard and own.player.state != 'failed' else None

        for name, path in spec['projects'].items():
            begun = time.perf_counter()
            if not open_project(path, 300000):
                raise RuntimeError('the project did not open: '+name)
            page = studio()
            opened = (time.perf_counter()-begun)*1000
            page.volume_slider.setValue(0)
            settle(4000)
            before = memory_mb()
            begun = time.perf_counter()
            page.listen_entry_chip.click()
            view().viewport().repaint()
            enter = (time.perf_counter()-begun)*1000
            own = control()
            entered = memory_mb()
            total = own.panel.model.rowCount()
            own.set_option('auto_play', True)
            focus_list()
            # The very first sound of the file, then its neighbours in order, each after a moment of listening.
            begun = time.perf_counter()
            click_row(0)
            if own.player.state == '':
                key(Qt.Key.Key_Space)
            very_first = first_sound(begun, own.current_item()['id'])
            shown, sounds, failed = [], [], []
            for _step in range(min(30, total-1)):
                settle(500)
                begun = time.perf_counter()
                key(Qt.Key.Key_Tab)
                view().viewport().repaint()
                shown.append((time.perf_counter()-begun)*1000)
                item = own.current_item()
                sounds.append(first_sound(begun, item['id']))
                if sounds[-1] is None:
                    failed.append(dict(item=item['id'], state=own.player.state, message=str(own.strip.sound_note.text())
                                       if hasattr(own.strip, 'sound_note') else ''))
            far, places = [], []
            for part in (.5, .97, .03, .75, .25, .9, .4, .6):
                row = int((total-1)*part)
                settle(300)
                begun = time.perf_counter()
                click_row(row)
                item = own.current_item()
                far.append(first_sound(begun, item['id']))
                places.append(round((item.get('source_range') or [0])[0]))
            settle(500)
            shot(f'{name}-listening')
            decide = []
            own.set_option('auto_play', False)
            for which in [Qt.Key.Key_U]*10+[Qt.Key.Key_A]*10:
                settle(30)
                begun = time.perf_counter()
                key(which)
                view().viewport().repaint()
                decide.append((time.perf_counter()-begun)*1000)
            own.set_option('auto_play', True)
            measure = dict(captions=len(page.project.cues), items=total, project_open_ms=round(opened), enter_ms=round(enter, 1),
                           build_ms=round(own.timings.get('build_ms', 0), 1), very_first_sound_ms=round(very_first or -1),
                           key_to_next_item_ms=spread(shown), key_to_first_sound_ms=spread(sounds),
                           far_row_to_first_sound_ms=spread(far), far_rows_at_s=places,
                           decision_ms=dict(no_text=spread(decide[:10]), text=spread(decide[10:])),
                           memory_mb=dict(project_open=before, entered=entered, after=memory_mb()), no_sound=failed)
            result['measures'][name] = measure
            note(f'{name}: opened, listened and decided', total > 0 and not failed and very_first is not None
                 and None not in far, **measure)
            key(Qt.Key.Key_Escape)
            page.undo_stack.setClean()

    def run_all():
        try:
            measure_projects() if spec.get('projects') else walk()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
            try:
                window.grab().save(str(output / 'failure.png'))
            except Exception:  # noqa: BLE001
                pass
        if page is not None:
            try:
                page.undo_stack.setClean()              # generated projects: nothing to keep
            except Exception:  # noqa: BLE001
                pass
        result['passed'] = bool(result['steps']) and not result['errors'] and all(step['ok'] for step in result['steps'])
        write()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        write()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
