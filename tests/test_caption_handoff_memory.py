"""Executable without Qt. Exercise the source methods, never import the application."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'twobyteasr/studio/published_caption_edit.py'


class Timer:
    posted = []
    def __init__(self, *_):
        self.timeout = NS(connect=lambda fn: None)
        self.setSingleShot = lambda *_: None
        self.start = lambda delay: setattr(self, 'delay', delay)
        self.stop = lambda: setattr(self, 'delay', None)

    @staticmethod
    def singleShot(delay, fn):
        assert delay == 0
        Timer.posted.append(fn)


class Object:
    def __init__(self, *_):
        pass


def methods():
    tree = ast.parse(SRC.read_bytes())
    tree.body = [n for n in tree.body if getattr(n, 'name', '') in ('AfterCaptionPaint', 'after_stack')]
    assert len(tree.body) == 2
    ns = dict(QObject=Object, QTimer=Timer, QEvent=NS(Type=NS(Paint='paint')))
    exec(compile(tree, str(SRC), 'exec'), ns)
    return ns['AfterCaptionPaint'], ns['after_stack']


Owner, register = methods()


class Widget:
    def isVisible(self):
        return True

    def installEventFilter(self, *_):
        pass


class Replay(unittest.TestCase):
    def setUp(self):
        Timer.posted.clear()
        self.events = []
        self.hooks = {}
        timeline = Widget()
        timeline.seek_requested = NS(connect=lambda fn: setattr(self, 'move', fn))
        timeline.playhead_ms = 4200
        timeline.visible_start_ms = 100
        timeline.visible_duration_ms = 8000
        timeline.set_visible_window = lambda *_: self.step('restore-window')
        view = Widget()
        session = NS(generation=1, runtime=NS(revision=1, view_cue=lambda _: True), selected_cue_id='same')
        self.page = NS(
            session=session, project=NS(), timeline=timeline, cue_table=NS(viewport=lambda: view),
            _close_requested=False, _qc_full_scan_pending=True,
            _refresh_edit_playback_state=lambda: self.step('state'),
            _refresh_video_transform_panel=lambda: self.step('transform'),
            media_pool_panel=NS(refresh=lambda doc: self.step('pool-old' if doc is not self.page.project else 'pool')),
            _seek=lambda *_: self.step('seek'), video=NS(set_paused=lambda *_: self.step('resume')),
            _schedule_render_refresh=lambda *_: self.step('render'),
            _queue_review_publication=lambda: self.step('qc'))
        self.owner = self.page._after_caption_paint = Owner(self.page)
        self.publish(1)

    def tearDown(self):
        print(json.dumps([self._testMethodName, self.events]))

    def step(self, label):
        s = self.page.session
        self.events.append([s.generation, s.runtime.revision, label])
        fn = self.hooks.pop(label, None)
        if fn:
            fn()

    def publish(self, rev, media=True, pool=True):
        self.page.session.runtime.revision = rev
        self.owner.schedule(self.page.project, rev, media=media, pool=pool)

    def switch(self):
        self.owner.cancel()
        self.page.session.generation += 1
        self.page.project = NS()
        self.page.session.runtime.revision = 1

    def seek(self, resume=True):
        p = self.page
        p._published_seek = (id(p.project), p.session.runtime.revision, 4200, resume)

    def labels(self):
        return [r[-1] for r in self.events]

    def test_same_position_gesture_during_seek(self):
        self.seek()
        self.hooks['seek'] = self.move
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform','pool','seek','render','qc'])

    def test_changed_clock_keeps_current_review(self):
        self.seek()
        self.hooks['seek'] = lambda: setattr(self.page.timeline, 'playhead_ms', 100)
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform','pool','seek','render','qc'])

    def test_cut_then_immediate_undo_same_revision_number(self):
        def replace():
            self.publish(2)
            self.publish(1)
            register(self.page,'script',lambda: self.step('latest'))
        self.hooks['state'] = replace
        self.owner.finish()
        self.assertEqual(self.labels(), ['state'])
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','latest','state','transform','pool','render','qc'])

    def test_queue_and_finish_within_refresh(self):
        self.hooks['transform'] = lambda: self.publish(2)
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform'])
        self.owner.finish()
        self.assertEqual(self.labels().count('pool'),1)

    def test_advance_during_bind(self):
        def advance():
            self.page.session.runtime.revision = 2
            self.owner.advance(self.page.project, 2)
        register(self.page,'language',advance)
        self.seek()
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform','pool','seek','resume','render','qc'])

    def test_cancel_during_first_control(self):
        register(self.page,'first',self.owner.cancel)
        register(self.page,'second',lambda:self.step('orphan'))
        self.owner.finish()
        self.assertIsNone(self.owner.pending)
        self.assertFalse(self.events)

    def test_new_generation_does_not_inherit_old_controls(self):
        register(self.page,'first',lambda:self.step('orphan'))
        self.page.session.generation += 1
        self.publish(2,media=False)
        self.owner.finish()
        self.assertEqual(self.labels(),['render','qc'])

    def test_nested_finish_same_fence(self):
        self.hooks['state'] = self.owner.finish
        self.owner.finish()
        self.assertEqual(self.labels(),['state','transform','pool','render','qc'])

    def test_late_paint_completion_never_releases_new_fence(self):
        for w in self.owner.widgets:
            self.owner.eventFilter(w, NS(type=lambda: 'paint'))
        old = self.owner.painted
        self.publish(2)
        Timer.posted.pop(0)()
        self.assertTrue(old.is_set())
        self.assertFalse(self.owner.painted.is_set())
        self.assertEqual(self.owner.timer.delay,64)
        self.owner.finish()
        self.assertTrue(self.owner.painted.is_set())

    def test_advance_then_ruler_change(self):
        self.seek()
        self.page.timeline.playhead_ms += 99
        self.page.session.runtime.revision = 2
        self.owner.advance(self.page.project, 2)
        self.page.timeline.playhead_ms = 4200
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform','pool','render','qc'])

    def test_undo_queued_control_replaces_old_key(self):
        def undo():
            self.publish(2)
            register(self.page,'script',lambda:self.step('replacement'))
        register(self.page,'first',undo)
        register(self.page,'script',lambda:self.step('old'))
        self.owner.finish()
        self.owner.finish()
        self.assertEqual(self.labels(), ['replacement','state','transform','pool','render','qc'])

    def test_media_only_waits_for_timeline(self):
        self.owner.cancel()
        self.owner.schedule(self.page.project,1,media=True,captions=False,pool=False)
        self.assertEqual(self.owner.waiting,{self.page.timeline})
        self.owner.eventFilter(self.page.timeline, NS(type=lambda:'paint'))
        self.assertEqual(self.owner.timer.delay,16)
        self.owner.finish()
        self.assertEqual(self.labels(),['state','transform','render','qc'])

    def test_earlier_seek_cannot_override_replacement(self):
        self.seek()
        def replace():
            self.publish(2)
            self.seek(False)
        self.hooks['state'] = replace
        self.owner.finish()
        self.assertEqual(self.page._published_seek[1],2)
        self.owner.finish()
        self.assertEqual(self.labels().count('seek'),1)
        self.assertNotIn('resume',self.labels())

    def test_nested_control_error_can_recover(self):
        def error():
            raise ValueError('synthetic')
        register(self.page,'error',error)
        with self.assertRaises(ValueError):
            self.owner.finish()
        self.assertIsNone(self.owner.pending)
        self.publish(2)
        self.owner.finish()
        self.assertEqual(self.labels(),['state','transform','pool','render','qc'])

    def test_old_project_retired_inside_control(self):
        register(self.page,'bilingual',self.switch)
        register(self.page,'script',lambda: self.step('orphan'))
        self.owner.finish()
        self.assertEqual(self.events, [])

    def test_switch_in_state_never_projects_old_pool(self):
        self.hooks['state'] = self.switch
        self.owner.finish()
        self.assertEqual(self.labels(), ['state'])

    def test_undo_during_state_projects_once(self):
        self.hooks['state'] = lambda: self.publish(2)
        self.owner.finish()
        self.assertEqual(self.owner.pending[1], 2)
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','state','transform','pool','render','qc'])

    def test_nested_finish_never_resumes_superseded_batch(self):
        def nested():
            self.publish(2)
            self.owner.finish()
        self.hooks['state'] = nested
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','state','transform','pool','render','qc'])

    def test_new_fields_inherit_unfinished_media(self):
        register(self.page,'a',lambda: self.publish(2,media=False))
        register(self.page,'b',lambda: self.step('remaining'))
        self.owner.finish()
        self.assertEqual(self.events, [])
        self.owner.finish()
        self.assertEqual(self.labels(), ['remaining','state','transform','pool','render','qc'])

    def test_generation_change_same_project(self):
        self.page.session.generation += 1
        self.owner.finish()
        self.assertEqual(self.events, [])

    def test_close_prevents_late_controls(self):
        self.page._close_requested = True
        self.owner.finish()
        self.assertEqual(self.events, [])

    def test_seek_reentry_never_resumes_new_project(self):
        self.seek()
        self.hooks['seek'] = self.switch
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform','pool','seek'])

    def test_seek_reentry_never_restores_new_view(self):
        self.seek(False)
        def replace():
            self.switch()
            self.page.timeline.visible_start_ms += 500
        self.hooks['seek'] = replace
        self.owner.finish()
        self.assertEqual(self.labels(), ['state','transform','pool','seek'])

    def test_close_during_render(self):
        self.hooks['render'] = lambda: setattr(self.page,'_close_requested',True)
        self.owner.finish()
        self.assertNotIn('qc',self.labels())

    def test_playhead_intent_same_position(self):
        self.seek()
        self.move()
        self.owner.finish()
        self.assertNotIn('seek',self.labels())

    def test_advance_same_owner(self):
        self.seek()
        self.page.session.runtime.revision = 2
        self.owner.advance(self.page.project,2)
        self.owner.finish()
        self.assertEqual(self.labels(),['state','transform','pool','seek','resume','render','qc'])

    def test_rapid_cut_undo_and_fence(self):
        first = self.owner.painted
        self.seek()
        register(self.page,'script',lambda: self.step('old'))
        for i in range(2,9):
            self.publish(i)
        register(self.page,'script',lambda: self.step('latest'))
        self.assertTrue(first.is_set())
        self.assertEqual(self.owner.timer.delay,64)
        for widget in self.owner.widgets:
            self.owner.eventFilter(widget, NS(type=lambda: 'paint'))
        self.assertEqual(self.owner.timer.delay,16)
        self.assertFalse(self.owner.painted.is_set())
        Timer.posted.pop(0)()
        self.assertTrue(self.owner.painted.is_set())
        self.owner.finish()
        self.owner.finish()
        self.assertEqual(self.labels(),['latest','state','transform','pool','render','qc'])

    def test_playhead_moved_before_finish(self):
        self.seek()
        self.page.timeline.playhead_ms += 1
        self.owner.finish()
        self.assertNotIn('resume',self.labels())
        self.assertNotIn('seek',self.labels())

    def test_pending_frame_does_not_retime_wait(self):
        self.page._caption_seek_preparation = NS(pending={'phase':'decode'})
        self.owner.eventFilter(self.page.timeline,NS(type=lambda:'paint'))
        self.assertEqual(self.owner.timer.delay,64)
        self.owner.finish()
        self.assertEqual(self.page._caption_seek_preparation.pending,{'phase':'decode'})
        self.assertTrue(self.owner.painted.is_set())


if __name__ == '__main__':
    unittest.main()
