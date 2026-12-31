"""Opt-in walk through the editing changes of 2026-12-24 on a disposable copy (case ``smooth-edits`` of ``rc_studio``).

``smooth-edits.json`` in the output folder names the parts to walk and, for a film with a long history, what the film
looked like before its first edit. Keys and clicks go through the window; no service is asked.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .studio_acceptance_audit import require

ALL = dict(level='auto', read_subtitles=True, read_diagnostics=True, remember=False, allow_paid=False, keep_chat=False)


def captions(project):
    from ..projects.document_read import read_records_only
    return [(c.id, c.start_ms, c.end_ms, c.text, c.speaker_id) for c in read_records_only(project)]


def lanes(project):
    return [[(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in track.clips]
            for track in [*project.video_tracks, *project.audio_tracks]]


def fingerprint(project):
    """Captions and clips, without names a history may give a clip again."""
    return hashlib.sha256(json.dumps([captions(project), lanes(project)], ensure_ascii=False).encode()).hexdigest()


def exercise(window, p, out, app, wait, pump, log, step, shot):
    task = json.loads((out / 'smooth-edits.json').read_text('utf8'))
    parts = task['parts']
    walk = Walk(window, p, out, app, wait, pump, log, shot, task)
    for name in parts:
        with step(name):
            getattr(walk, name.replace('-', '_'))()


class Walk:
    def __init__(self, window, p, out, app, wait, pump, log, shot, task):
        self.window, self.p, self.out, self.app, self.task = window, p, out, app, task
        self.wait, self.pump, self.log, self.shot = wait, pump, log, shot
        self.tl, self.stack = p.timeline, p.undo_stack

    # -- hands
    def key(self, key, modifiers=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.keyClick(self.tl, key, modifiers or Qt.NoModifier)
        self.pump(.35)

    def click(self, x, y):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        point = QPoint(round(x), round(y))
        QTest.mouseMove(self.tl, point)
        self.pump(.1)
        QTest.mouseClick(self.tl, Qt.LeftButton, Qt.NoModifier, point)
        self.pump(.35)

    def to(self, ms):
        self.tl.set_visible_window(max(0, ms - 6000), 14_000)
        self.tl.set_playhead(int(ms))
        self.p._seek(ms / 1000)
        self.pump(.3)

    def main(self):
        """V1 with the sound that belongs to each of its clips."""
        from ..timeline.studio_media_pool import linked_audio_clip
        track = self.p.project.video_tracks[0]
        return [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms,
                 (lambda s: s and (s.timeline_in_ms, s.timeline_out_ms, s.source_in_ms, s.source_out_ms))(
                     linked_audio_clip(self.p.project, track.id, c.id))) for c in track.clips]

    def together(self):
        require(all(row[4] == row[:4] for row in self.main()), 'a picture and its sound came apart')

    def she(self, name, **args):
        from ..app.bunny_tools import run_turn
        return run_turn(self.window, [(name, args)], ALL, confirmed=True).receipts[0]

    # -- parts
    def q_w(self):
        """With an old caption and the small picture chosen, Q and W still trim the film where the playhead is."""
        from PySide6.QtCore import Qt
        p, far = self.p, captions(self.p.project)[5]
        second = p.project.video_tracks[1]
        for picked in ('caption', 'clip'):
            for key, edge in ((Qt.Key_Q, 'start'), (Qt.Key_W, 'end')):
                at, kept = self.task['small_picture'][0] + 9000, captions(p.project)
                self.to(at)
                self.key(Qt.Key_K, Qt.ControlModifier)
                require(any(row[0] == at for row in self.main()), f'not cut at {at}: {self.main()[:4]} {self.tl.playhead_ms} {p.save_state.text()}')
                self.together()
                if picked == 'caption':
                    p.select_cue(far[0])
                else:
                    p._video_clip_selected(second.id, second.clips[0].id)
                self.pump(.3)
                self.to(at + (900 if edge == 'start' else -900))
                before, steps, chosen = self.main(), self.stack.index(), p.session.selected_cue_id
                small = lanes(p.project)[1]
                self.key(key)
                after = self.main()
                require(self.stack.index() == steps + 1, f'{edge}: {p.save_state.text()}')
                require(before[-1][1] - after[-1][1] == 900, f'{edge}: {before[-1][1]} -> {after[-1][1]}')
                self.together()
                require(next(row for row in captions(p.project) if row[0] == far[0]) == far, 'the chosen caption was edited')
                require(p.session.selected_cue_id == chosen, 'the choice changed')
                # What is left of the small picture still lies over the same moments of the film.
                beside = lambda rows, film: {(b[2] - b[0]) - next((f[2] - f[0]) for f in film if f[0] <= b[0] < f[1]) for b in rows}
                require(beside(lanes(p.project)[1], after) == beside(small, before),
                        f'the small picture slipped: {small} -> {lanes(p.project)[1]}')
                self.log('trim', picked=picked, edge=edge, removed=before[-1][1] - after[-1][1], small=[small, lanes(p.project)[1]])
                self.stack.undo()
                self.stack.undo()
                self.pump(.3)
                require(captions(p.project) == kept, 'undo did not bring the captions back')
        self.shot('q-w')

    def linked(self):
        """Choosing, deleting and restoring a piece takes its sound along; an unlinked sound stays by itself."""
        from PySide6.QtCore import Qt
        p, before = self.p, (self.main(), captions(self.p.project))
        at, steps = 95_000, self.stack.index()
        for ms in (at, at + 4000):
            self.to(ms)
            self.key(Qt.Key_K, Qt.ControlModifier)
        self.together()
        self.to(at + 5000)
        track = p.project.video_tracks[0]
        box = self.tl._video_track_rect(track.id)
        self.click(self.tl._time_to_x(at + 2000), box.center().y())
        chosen = self.tl.clip_selection()
        self.shot('linked')
        picture = next((c for c in track.clips if c.timeline_in_ms == at), None)
        require(picture is not None, f'not cut at {at}: {self.main()[:4]} {p.save_state.text()}')
        require(self.tl.selected_video_clip_id == picture.id, f'chosen: {self.tl.selected_video_clip_id}')
        self.key(Qt.Key_Delete)
        require(not any(row[0] == at for row in self.main()), 'the piece is still there')
        sound = p.project.audio_tracks[0]
        require(not any(c.timeline_in_ms < at + 4000 and at < c.timeline_out_ms for c in sound.clips), 'its sound stayed')
        self.together()
        self.log('linked', chosen=repr(chosen)[:200])
        self.stack.setIndex(steps)
        self.pump(.4)
        require((self.main(), captions(p.project)) == before, 'undo')

    CLIP_PAGES = (6,)                   # 蒙版 belongs to a clip: opening it lets go of the caption

    def follow(self):
        """Playing across captions chooses nothing, opens nothing and leaves no undo step."""
        p, rows = self.p, captions(self.p.project)
        chosen = rows[12]
        drawer = p.context_drawer
        for page in range(drawer.count()):
            if not drawer.isTabVisible(page):
                continue
            p.select_cue(chosen[0])
            self.pump(.3)
            drawer.setCurrentIndex(page)
            self.to(rows[30][1] + 20)
            state = lambda: (p.session.selected_cue_id, repr(p.selection_model.scope), drawer.currentIndex(), self.stack.index())
            before, heard = state(), set()
            require(before[0] == chosen[0] or page in self.CLIP_PAGES, f'choosing the caption on page {page}: {before}')
            p._toggle_playback()
            self.wait(lambda: not p.video._paused)
            end = time.monotonic() + 3.2
            while time.monotonic() < end:
                self.app.processEvents()
                heard |= set(p.session.active_cue_ids)
                time.sleep(.004)
            require(state() == before, f'while playing on page {page}: {state()}')
            p._toggle_playback()
            self.wait(lambda: p.video._paused)
            self.pump(.5)
            require(state() == before, f'after pausing on page {page}: {state()}')
            require(len(heard) >= 2 and chosen[0] not in heard, f'captions passed: {sorted(heard)}')
            self.log('follow', page=drawer.tabText(page), passed=len(heard))
        self.shot('follow')

    def speakers(self):
        """The small labels of a recording cut into too many: ignored in one go, brought back in one step."""
        from PySide6.QtWidgets import QMessageBox
        from ..studio import studio_speaker_manager as manager
        asked, manager.studio_message_box = manager.studio_message_box, lambda *a, **k: QMessageBox.StandardButton.Yes
        p = self.p
        dialog = manager.SpeakerManagerDialog(p, defer_board=True)
        try:
            dialog.resize(1100, 860)
            dialog.show()
            self.wait(lambda: dialog._data, 60)
            dialog._organize(None)
            self.pump(1)
            small = dialog._box_keys('secondary')
            roles = lambda: json.dumps(p.project.generation_metadata['speaker_recovery']['roles'], sort_keys=True)
            first, steps = (captions(p.project), roles()), self.stack.index()
            dialog.grab().save(str(self.out / 'speakers.png'))
            began = time.perf_counter()
            dialog.group_ignore_button.click()
            clicked = time.perf_counter() - began
            self.pump(1.5)
            dialog.grab().save(str(self.out / 'speakers-ignored.png'))
            require(len(small) > 60 and not dialog._box_keys('secondary') and len(dialog._box_keys('ignore')) >= len(small),
                    f"{len(small)} small, {len(dialog._box_keys('secondary'))} left")
            require(self.stack.index() == steps + 1, 'one step')
            self.log('ignored', labels=len(small), click_ms=round(clicked * 1000), captions=len(captions(p.project)))
            self.stack.undo()
            self.pump(1)
            require((captions(p.project), roles()) == first, 'undo')
        finally:
            dialog.close()
            manager.studio_message_box = asked
            self.pump(.3)

    def locks(self):
        """A caption track locked at its header: 兔白's bulk edits, 简繁 and 查找替换 leave it alone."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from ..studio.studio_chinese_script import convert_project
        from ..studio.studio_find_replace import replace_all
        from ..studio.timeline_geometry import button_rect
        p, word = self.p, self.task['word']
        lane = captions(p.project)[0][4]
        shut = {row[0] for row in captions(p.project) if row[4] == lane}

        def press():
            self.tl.set_visible_window(0, 14_000)
            point = button_rect('subtitle', 'lock', self.tl._track_layout()[0][lane]).center().toPoint()
            QTest.mouseMove(self.tl, point)
            self.pump(.1)
            QTest.mouseClick(self.tl, Qt.LeftButton, Qt.NoModifier, point)
            self.pump(.3)
        press()
        require(p.project.studio_state.get('locked_speakers') == [lane], 'the track is not locked')
        self.shot('locks')
        steps, before = self.stack.index(), {row[0]: row for row in captions(p.project)}

        def changed():
            rows = {row[0]: row for row in captions(p.project)}
            ids = {key for key in before if rows.get(key) != before[key]}
            require(not ids & shut, f'{len(ids & shut)} locked captions changed')
            self.stack.setIndex(steps)
            self.pump(.2)
            require({row[0]: row for row in captions(p.project)} == before, 'undo')
            return len(ids)
        told = self.she('replace_text', find=word, replace='精靈球', scope='all')
        done = dict(replace=changed(), said=told[-40:])
        require(done['replace'] and '锁住的' in told, told)
        rows = captions(p.project)
        pair = next(i for i in range(len(rows) - 1) if rows[i][4] == rows[i + 1][4] == lane)
        told = self.she('merge_cues', **{'from': pair + 1, 'to': pair + 2})
        require('锁定' in told and changed() == 0, told)
        require(convert_project(p, 'zh-Hant'), 'nothing was converted')
        done['script'] = changed()
        require(done['script'] > 0, 'the other tracks were not converted')
        replace_all(p, needle=word, replacement='精灵球', scope='all')
        done['find'] = changed()
        told = self.she('shift_timing', ms=40, scope='all')
        done['shift'] = changed()
        require(done['shift'] == len(before) - len(shut), told)
        press()
        require(not p.project.studio_state.get('locked_speakers'), 'unlocked')
        self.log('locks', captions=len(before), locked=len(shut), **done)

    def nodes(self):
        from ..studio.history_drawer_ui import journal
        return journal(self.p.project)

    def jump(self, places):
        """Through 操作历史, as a person does: choose a row, go there. Answers what the window said."""
        from ..studio.history_drawer_ui import open_history
        dialog = open_history(self.p)
        dialog.setProperty('walked', True)
        self.wait(lambda: dialog.rows.count() > 0, 60)
        said = []
        for place in places:
            row = next(i for i, (key, _delta) in enumerate(dialog.entries) if key == place)
            dialog.rows.setCurrentRow(row)
            self.pump(.2)
            began = time.perf_counter()
            dialog.jump()
            took = round((time.perf_counter() - began) * 1000)
            self.pump(.3)
            now = self.nodes()['head'] == place
            said.append((now, fingerprint(self.p.project), took, '' if now else dialog.info.toPlainText()[:120]))
            if place == places[0]:
                dialog.grab().save(str(self.out / 'history-list.png'))
        dialog.close()
        self.pump(.2)
        return said

    def there_and_back(self):
        """To the film before its first edit, to the middle, and to where it was."""
        from ..studio.history_drawer_ui import ROOT
        graph, chain = self.nodes(), []
        node = graph['head']
        while node != ROOT:
            chain.append(node)
            node = graph['nodes'][node]['parent']
        return chain, self.jump([ROOT, chain[len(chain) // 2], chain[0]])

    def old_history(self):
        """A film saved with every step in full: it shrinks behind the edits, and every old step can still be walked back."""
        p, path, task = self.p, Path(self.p.project_path), self.task
        before = path.stat().st_size
        require(fingerprint(p.project) == task['last'], 'the film did not open as it was saved')
        require(len(self.nodes()['nodes']) >= task['steps'], f"{len(self.nodes()['nodes'])} steps in the history")
        sizes, end = [before], time.monotonic() + 100
        while path.stat().st_size > before / 8 and time.monotonic() < end:
            self.touch()
            self.save()
            self.stack.undo()
            sizes.append(path.stat().st_size)
            self.pump(3)
        self.log('shrunk', bytes=sizes)
        require(sizes[-1] < before / 8, f'still {sizes[-1]} bytes')
        chain, said = self.there_and_back()
        self.log('walked', steps=len(chain), said=said)
        require(len(chain) >= task['steps'] and all(row[0] for row in said), 'a step was refused')
        require(said[0][1] == task['first'], 'walking back did not give the film before its first edit')
        require(said[-1][1] == task['last'], 'walking forward again')
        self.save()
        self.log('saved', bytes=path.stat().st_size)

    def reopened_history(self):
        """The same film opened from its short form: every step is still there."""
        task = self.task
        require(fingerprint(self.p.project) == task['last'], 'the film did not open as it was saved')
        chain, said = self.there_and_back()
        self.log('reopened', steps=len(chain), said=said)
        require(len(chain) >= task['steps'] and all(row[0] for row in said), 'a step was refused')
        require(said[0][1] == task['first'] and said[-1][1] == task['last'], 'the first or the last state differs')

    def before_short_steps(self):
        """Run by a program from before the short form: the film opens whole, an edit and a cut are kept; the old steps
        stay in the file and are not walked."""
        from PySide6.QtCore import Qt
        from ..studio.history_drawer_ui import ROOT
        p, last = self.p, self.task['last']
        require(fingerprint(p.project) == last, 'the film did not open as it was saved')
        steps = len(self.nodes()['nodes'])
        said = self.jump([ROOT])
        self.log('older version', steps=steps, said=said, unchanged=fingerprint(p.project) == last)
        require(not said[0][0] and said[0][1] == last and said[0][3], 'it should refuse, and say so')
        self.touch()
        self.to(5000)
        self.key(Qt.Key_K, Qt.ControlModifier)
        edited = fingerprint(p.project)
        require(edited != last, 'nothing was edited')
        self.stack.undo()
        self.stack.undo()
        self.pump(.3)
        require(fingerprint(p.project) == last, 'undo of its own edits')
        self.stack.redo()
        self.stack.redo()
        self.pump(.3)
        require(fingerprint(p.project) == edited, 'redo of its own edits')
        self.save_and_read()

    def after_older_version(self):
        """An older version edited and saved the film in between: every step can be walked again here."""
        now = fingerprint(self.p.project)
        chain, said = self.there_and_back()
        self.log('after the older version', steps=len(chain), said=said)
        require(len(chain) >= self.task['steps'] + 2 and all(row[0] for row in said), 'a step was refused')
        require(said[0][1] == self.task['first'] and said[-1][1] == now, 'the first or the last state differs')

    def touch(self):
        row = captions(self.p.project)[3]
        self.p.cue_controller.set_text(row[0], row[3] + '。')
        self.pump(.1)

    def save(self):
        saved = []
        self.p.save(on_finished=lambda target, error: saved.append((target, error)))
        self.wait(lambda: saved, 60)
        require(saved[0][0] and not saved[0][1], str(saved[0][1]))

    def save_and_read(self):
        from ..projects.studio_project import load_project
        self.touch()
        self.save()
        require(fingerprint(load_project(self.p.project_path)) == fingerprint(self.p.project), 'the saved file differs')
        self.log('saved', bytes=Path(self.p.project_path).stat().st_size, last=fingerprint(self.p.project))
