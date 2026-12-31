"""Headless replay of H's real click scheduler and panel admission methods."""
import ast
import json
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1] / 'twobyteasr'
queue = []


class Timer:
    def __init__(self, parent):
        self.parent = lambda: parent
        self.timeout = NS(connect=lambda fn: setattr(self, 'callback', fn))
        self.delay = None

    def start(self, delay):
        self.delay = delay

    def interval(self):
        return self.delay

    def isActive(self):
        return self.delay is not None

    def stop(self):
        self.delay = None

    def setSingleShot(self, enabled):
        assert enabled

    def deleteLater(self):
        self.parent().removeEventFilter(self)


class Event:
    class Type(int):
        Paint = 1

    @staticmethod
    def registerEventType():
        return 10

    def __init__(self, kind):
        self.type = lambda: kind


class Index:
    def __init__(self, model, key):
        self.model = lambda: model
        self.data = lambda role: key
        self.valid = True

    def isValid(self):
        return self.valid


class View:
    def __init__(self, events):
        self.filters = []
        self.events = events
        self.occluded = False

    def installEventFilter(self, item):
        self.filters.append(item)

    def removeEventFilter(self, item):
        if item in self.filters:
            self.filters.remove(item)

    def update(self, rect):
        self.events.append(('update', rect.key))

    def repaint(self, rect):
        self.events.append(('repaint', rect.key))
        if not self.occluded:
            self.paint(rect.key)

    def paint(self, key):
        event = Event(1)
        event.region = lambda: NS(intersects=lambda rect: rect.key == key)
        for obj in tuple(self.filters):
            obj.eventFilter(self, event)


def methods():
    ns = dict(QTimer=Timer, QEvent=Event, QObject=Timer,
              QCoreApplication=NS(postEvent=lambda obj, ev, _: queue.append(lambda: obj.event(ev))),
              Qt=NS(HighEventPriority=NS(value=1), ItemDataRole=NS(UserRole=1)),
              QModelIndex=Index, QPersistentModelIndex=Index,
              lookup_for_runtime=lambda rt: rt.lookup,
              os=NS(getenv=lambda key, default=None: '1' if key=='TWOBYTE_TABLE_ACTIVATION' else default))
    # The persistent index in these tests is the same mutable row token.
    ns['QPersistentModelIndex'] = type('Persistent', (Index,), {'__new__': lambda cls, ix: ix})
    for path, names in [('studio/studio_cue_controller.py', ['_AfterSelectionPaint','StudioCueController']),
                        ('caption_style/studio_style_controller.py', ['_VisibleRefresh'])]:
        f = ROOT / path
        tree = ast.parse(f.read_bytes())
        tree.body = [n for n in tree.body if getattr(n, 'name', '') in names]
        assert len(tree.body)==len(names)
        for n in tree.body:
            if n.name=='StudioCueController':
                n.body=[fn for fn in n.body if getattr(fn,'name','') in ('table_activated','flush_table_activation','_table_request_live')]
                assert {'table_activated','flush_table_activation'} <= {fn.name for fn in n.body}
        exec(compile(tree,str(f),'exec'),ns)
    return ns['StudioCueController'], ns['_VisibleRefresh']


Controller, Panel = methods()


class Selection(unittest.TestCase):
    def setUp(self):
        queue.clear()
        self.events=[]
        self.view=View(self.events)
        self.model=object()
        self.ctrl=c=Controller()
        c._table_refresh_serial=0
        c._pending_table_activation=None
        c._first_in_shifted_view=lambda _:self.shifted
        self.shifted=False
        self.index = lambda k: Index(self.model,k)
        table=NS(isVisible=lambda:True,viewport=lambda:self.view,
                 visualRect=lambda ix:NS(key=ix.data(1),isEmpty=lambda:False))
        self.prep=NS(pending={'phase':'seek'})
        c.session=NS(generation=0, project=object(), selected_cue_id='c2',
                     runtime=NS(lookup={'c2':NS(start_ms=2100),'c3':NS(start_ms=3100)}))
        c._read_runtime=lambda _:c.session.runtime
        self.panel=Panel(NS(installEventFilter=lambda x:None,isVisible=lambda:True),
                         lambda:self.events.append(('panel',c.session.selected_cue_id)))
        c.page=NS(cue_model=self.model,cue_table=table,video=NS(_paused=True,playback_intended=False),
                  _caption_seek_preparation=self.prep,_style_selection_refresh=self.panel,
                  _seek=lambda pos:self.events.append(('seek',pos)), _close_requested=False)
        def select(k,**kw):
            self.events.append(('bind',k))
            self.panel.request()
        c.select_cue=select

    def tearDown(self):
        print(json.dumps([self._testMethodName,self.events]))

    def send(self,key='c2'):
        self.ctrl.session.selected_cue_id=key
        ix=self.index(key)
        self.ctrl.table_activated(ix)
        return ix

    def drain(self):
        while queue:
            queue.pop(0)()
        for obj in tuple(self.view.filters):
            if obj.isActive():
                obj.callback()

    def test_same_project_generation_changed(self):
        self.send()
        self.ctrl.session.generation+=1
        self.drain()
        self.assertEqual(self.events,[('update','c2')])

    def test_close_between_post_and_delivery(self):
        self.send()
        self.ctrl.page._close_requested=True
        self.drain()
        self.assertEqual(self.events,[('update','c2')])

    def test_unchanged_priority_seek(self):
        self.send()
        self.drain()
        self.assertEqual(self.events,[('update','c2'),('repaint','c2'),('bind','c2'),('seek',2.1)])
        self.assertEqual(self.panel.timer.delay,16)

    def test_four_activation_entries_one_binding(self):
        self.ctrl.flush_table_activation()
        self.ctrl.flush_table_activation()
        self.send()
        self.drain()
        self.ctrl.flush_table_activation()
        self.assertEqual(sum(label=='bind' for label,_ in self.events),1)

    def test_unrelated_paint_does_not_unlock(self):
        self.send()
        self.view.paint('c3')
        self.assertEqual(self.view.filters[0].interval(),16)
        self.drain()
        self.assertEqual(self.events[-2:],[('bind','c2'),('seek',2.1)])

    def test_switch_during_binding_does_not_seek(self):
        self.send()
        self.ctrl.select_cue=lambda *_a,**_k:setattr(self.ctrl.session,'generation',1)
        self.drain()
        self.assertNotIn(('seek',2.1),self.events)

    def test_rapid_latest_only(self):
        self.send()
        self.send('c3')
        self.drain()
        self.assertEqual([r for r in self.events if r[0]=='repaint'], [('repaint','c3')])
        self.assertEqual(self.events[-2:],[('bind','c3'),('seek',3.1)])

    def test_no_priority_repaint_after_switch(self):
        self.send()
        self.ctrl.session.project=object()
        self.ctrl.session.generation+=1
        self.drain()
        self.assertEqual(self.events,[('update','c2')])
        self.assertIsNone(self.ctrl._pending_table_activation)

    def test_reset_same_id(self):
        self.send().valid=False
        self.drain()
        self.assertEqual(self.events,[('update','c2')])

    def test_manual_flush_retires_priority_repaint(self):
        self.send()
        self.ctrl.flush_table_activation()
        self.drain()
        self.assertEqual(self.events,[('update','c2'),('bind','c2'),('seek',2.1)])

    def test_shifted_row_defers_panel(self):
        self.prep.pending=None
        self.shifted=True
        self.send()
        self.drain()
        self.assertEqual(self.panel.timer.delay,16)
        self.panel.flush()
        self.assertEqual(self.events[-3:],[('bind','c2'),('seek',2.1),('panel','c2')])

    def test_decode_defers_panel_without_priority(self):
        self.prep.pending={'phase':'decode'}
        self.send()
        self.drain()
        self.assertEqual(self.events,[('update','c2'),('bind','c2'),('seek',2.1)])
        self.assertEqual(self.panel.timer.delay,16)

    def test_ordinary_click_settles_once(self):
        self.prep.pending=None
        self.send()
        self.drain()
        self.panel.flush()
        self.assertEqual(self.events,[('update','c2'),('bind','c2'),('seek',2.1),('panel','c2')])

    def test_priority_fallback(self):
        self.view.occluded=True
        self.send()
        queue.pop(0)()
        self.assertEqual(self.view.filters[0].interval(),16)
        self.drain()
        self.assertEqual(self.events[-2:],[('bind','c2'),('seek',2.1)])

    def test_early_paint_before_urgent_event(self):
        self.send()
        self.view.paint('c2')
        self.drain()
        self.assertEqual(self.events,[('update','c2'),('bind','c2'),('seek',2.1)])


if __name__ == '__main__':
    unittest.main()
