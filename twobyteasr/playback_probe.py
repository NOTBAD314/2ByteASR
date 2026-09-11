"""Opt-in bounded in-memory timeline evidence. No file I/O on playback threads."""
from collections import deque
from functools import wraps
import os
from time import perf_counter

ENABLED = os.environ.get('TWOBYTEASR_PLAYBACK_PROBE') == '1'
EVENTS = deque(maxlen=100000)


def mark(stage, **values):
    if ENABLED:
        EVENTS.append({'at': perf_counter(), 'stage': stage, **values})


def measured(stage):
    def decorate(function):
        if not ENABLED:
            return function
        @wraps(function)
        def call(self, *args, **kwargs):
            started = perf_counter()
            try:
                return function(self, *args, **kwargs)
            finally:
                row = {'at': started, 'stage': stage, 'ms': (perf_counter()-started)*1000}
                timeline = getattr(self, 'timeline', self)
                if hasattr(timeline, 'playhead_ms'):row['project_ms'] = timeline.playhead_ms
                if stage == 'clock_observe':
                    row.update(media_ms=self._observed_media_ms, generation=self.generation)
                if stage == 'clock_sample':
                    row.update(media_ms=self._snapshot.presentation_media_ms, generation=self.generation,source=kwargs.get('source'))
                EVENTS.append(row)
        return call
    return decorate


def take():
    return list(EVENTS)
