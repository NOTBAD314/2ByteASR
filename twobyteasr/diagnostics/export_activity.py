"""Plain, bounded worker breadcrumbs. No QWidget, path, command line or caption."""
from collections import deque
from time import monotonic

_active = {}
_STAGES = frozenset(("prepare_project", "prepare_subtitles", "compose_video", "advanced_render",
                     "encode", "mux", "validate", "publish"))


class ExportActivity:
    def __init__(self, cue_count, duration_s, *, run=None):
        self.run = run
        self.cues = cue_count
        self.seconds = int(duration_s or 0)
        self.steps = deque(["start"], maxlen=8)
        self.stage = "prepare_project"
        self.last = monotonic()
        self.live = None                    # exports.export_steps.ExportSteps, when it has one
        _active[id(self)] = self

    def progress(self, data):
        stage = data.get("stage") if isinstance(data, dict) else None
        if isinstance(stage, str) and stage in _STAGES and self.stage != stage:
            self.stage = stage
            self.steps.append(stage)
        self.last = monotonic()

    def handoff(self):
        self.steps.append("adopt")

    def background(self):
        self.steps.append("background")

    def finish(self):
        _active.pop(id(self), None)


def stalled_exports():
    """Watchdog thread only, on a long stall. Never wait on render or UI locks."""
    runs = list(_active.values())[-4:]
    if not runs:
        return {}
    now = monotonic()
    state = {"exports": [dict(cues=r.cues, duration_s=r.seconds, recent=list(r.steps),
                              state=getattr(r.run, "state", None), step=getattr(r.live, "current", None),
                              stage=r.stage, progress_age_s=round(now-r.last, 3)) for r in runs]}
    try:
        import psutil
        parent = psutil.Process()
        state["rss"] = parent.memory_info().rss
        state["children"] = []
        for child in parent.children(recursive=True)[:32]:
            try:
                name = child.name().lower().removesuffix(".exe")
                if name in {"ffmpeg", "ffprobe", "mpv"}:
                    state["children"].append(dict(pid=child.pid, tool=name, status=child.status()))
            except psutil.Error:
                continue
    except Exception:
        state["counters_unavailable"] = True
    return state
