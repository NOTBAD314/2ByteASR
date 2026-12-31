"""Repeated reads during a GC hold must not manufacture reference cycles."""
import ctypes
import gc
import sys

import pytest
from twobyteasr.system import memory_budget
from twobyteasr.playback import playback_gc_budget as policy


@pytest.mark.skipif(sys.platform!='win32', reason='Windows counters')
def test_repeated_memory_reads_reuse_types():
    memory_budget.memory_status()
    active=gc.isenabled()
    gc.disable()
    try:
        before=set(ctypes.Structure.__subclasses__())
        for _ in range(64):
            data=memory_budget.memory_status()
            assert data['total']>=data['available']>0 and data['rss']>0
        new=[c for c in ctypes.Structure.__subclasses__() if c not in before and c.__module__==memory_budget.__name__]
        assert len(new)==0
    finally:
        if active:
            gc.enable()


def test_idle_threshold_skips_memory_queries_without_skipping_cleanup(monkeypatch):
    visits=[]
    collector=policy.GuiThreadCollector(memory_reader=lambda:visits.append('private') or 1,
                                        pointer_down=lambda:False)
    collector.active=True
    monkeypatch.setattr(policy.gc,'isenabled',lambda:False)
    monkeypatch.setattr(policy.gc,'get_count',lambda:(20,2,2))
    monkeypatch.setattr(policy.gc,'get_threshold',lambda:(700,10,10))
    monkeypatch.setattr(policy.project_read_cache,'trim',lambda:visits.append('trim'))
    monkeypatch.setattr(memory_budget,'memory_status',lambda:visits.append('system') or {'available':2**32})
    monkeypatch.setattr(policy,'_holders',set())
    collector.note_interaction()
    collector._next_cache_pressure=float('inf')
    visits.clear()
    collector.tick()
    assert not visits
    collector._next_cache_pressure=0
    collector._input_until=0
    collector.tick()
    assert visits==['trim']
