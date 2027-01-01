"""What the workbench does for 「剪掉多余的」: look, listen, decide, cut, put back (2026-12-22).

``CutPanel`` only shows and asks. Every choice is one undo step (``edit_marks``) and the cut itself is one more
(``rough_cut_apply_command``), so Ctrl+Z always goes back the way the person came.
"""
from __future__ import annotations

import copy
import shutil
import tempfile
from contextlib import nullcontext
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..timeline.ai_review import Locked
from ..timeline.studio_edit_sequence import timeline_duration_ms
from . import cut_list as cuts
from .rough_cut_timeline import INTERVALS
from .studio_analysis_request import (
    begin_request, cancel_request, connect_result, current_request, highlight_surface, retain_worker,
)
from .studio_rough_cut_marks import edit_marks

EDITED = "找的时候时间轴改过了，再找一次吧"
OLD_LIST = "时间轴改过了，上次的清单对不上，再找一次吧"


def panel_of(page):
    return getattr(highlight_surface(page), "cut_panel", None)


def connect(page, surface) -> None:
    panel = surface.cut_panel
    panel.refresh_from_page = lambda: refresh(page)
    panel.reminders.use_ai(lambda: _settings(page))
    panel.reminders.keep_requested.connect(lambda ids: _context_action(page, panel, ids, keep=True))
    panel.reminders.jump_requested.connect(lambda cue: _context_action(page, panel, [cue], keep=False))
    panel.find.connect(lambda wanted: find(page, wanted))
    panel.cancel.connect(lambda: cancel(page))
    panel.ask_again.connect(lambda: ask_again(page))
    panel.decided.connect(lambda changes: _decide(page, cuts.decide, changes))
    panel.decided_many.connect(lambda changes: _decide(page, cuts.decide, changes, by="bulk"))
    panel.decided_all.connect(lambda changes: _decide(page, cuts.decide, changes, by=cuts.safety.EVERY))
    panel.only_lines.connect(lambda: only_lines(page))
    panel.kind_set.connect(lambda kind, cut: _decide(page, cuts.set_kind, kind, cut))
    panel.listen.connect(lambda row, mode: listen(page, row, mode))
    panel.stop.connect(lambda: stop_listening(page))
    panel.looked_at.connect(lambda row: look_at(page, row))
    panel.apply.connect(lambda: apply(page))
    panel.put_back.connect(lambda: put_back(page))
    panel.drop.connect(lambda: drop(page))
    panel.reshaped.connect(lambda key, shape, seconds: _decide(page, cuts.reshape, key, shape, seconds))
    panel.unlock.connect(lambda: unlock(page))
    panel.linked_toggled.connect(page._on_rough_cut_linked_toggled)
    panel.key_wanted.connect(page._open_ai_provider_settings)
    panel.host_wanted.connect(surface._choose_host_reference)
    page.undo_stack.indexChanged.connect(lambda _index: _history_moved(page))


# ---------------------------------------------------------------- showing what the project has
def display_plan(project):
    """An empty overlay needs no word alignment. Never shortcut apply checks."""
    from .ai_rough_cut import RoughCutPlan, ROUGH_CUT_MARKS_KEY, plan_project_rough_cut
    state = project.studio_state if project is not None else {}
    if not state.get(INTERVALS) and not state.get(ROUGH_CUT_MARKS_KEY):
        return RoughCutPlan()
    return plan_project_rough_cut(project)


def refresh(page, plan=None) -> None:
    """Called after every change of the marks or the film; does the work only while the panel is seen.

    ``plan``: what will be cut, when the caller has worked it out already."""
    panel = panel_of(page)
    if panel is None or getattr(page, "_pushing_rough_cut", False):
        return
    if not panel.isVisible():
        panel.behind = True
        return
    panel.behind = False
    from .ai_rough_cut import has_text_ai_key, is_linked_video_cut_enabled, plan_project_rough_cut
    project, settings = page.project, _settings(page)
    panel.has_key = has_text_ai_key(settings)
    fresh = panel.set_project(project)
    # Clearing the old history can notify a still-visible panel between
    # removal of the old project and binding of the next document.
    if project is None:
        return
    panel.offer(has_highlights=cuts.has_highlights(project), models=_model_can_change(settings), fresh=fresh,
                linked=is_linked_video_cut_enabled(project))
    if _searching(page):
        return
    page._cut_locks = _locks(page)
    done = _done_here(page)
    if done and not panel.asking:
        panel.show_done(*done["lengths"])
        return
    data = (project.studio_state.get(INTERVALS) or {}) if project is not None else {}
    plan = plan or display_plan(project)
    _offer_only_lines(page, panel, plan.total_cut_ms)
    if plan.stale:
        panel.show_rows((), cut_ms=0)
        panel.warn(OLD_LIST)
        return
    rows = cuts.rows_of(project, also=panel.also)
    blocked, locked = plan.blocked, ()
    if plan.cut_ranges and not blocked:
        from .studio_autocut import check_rough_cut
        try:
            check_rough_cut(project, plan.cut_ranges, page)
        except ValueError as exc:
            blocked, locked = str(exc), locked_lanes(project, plan.cut_ranges[0][0])
    page._cut_in_the_way = (project, frozenset(lane.id for lane in locked))     # what 「解锁再剪」 names, and may open
    panel.show_rows(rows, cut_ms=plan.total_cut_ms, blocked=blocked, failed=data.get("failed", 0),
                    locked=[lane.name or lane.id for lane in locked], length_ms=timeline_duration_ms(project))


def _offer_only_lines(page, panel, cut_ms=0):
    project = page.project
    shot = cuts.capture(project, cuts.Wanted())
    left, people = cuts.only_lines_left(shot, cuts.get_rough_cut_marks(project), project.studio_state.get(INTERVALS))
    panel.offer_only_lines(left, shot.duration, people, cut_ms=cut_ms, chosen=cuts.shows_only_lines(project))


def only_lines(page) -> None:
    """只留主播说话: everything between the captions that are left is ticked, in one step; nothing is cut yet."""
    project, panel = page.project, panel_of(page)
    if project is None or panel is None or _searching(page):
        return
    stop_listening(page)
    found = cuts.only_lines(cuts.capture(project, cuts.Wanted()), cuts.get_rough_cut_marks(project),
                            project.studio_state.get(INTERVALS))
    if found is None:
        refresh(page)
        panel.list_notice.say("字幕之间没有能剪的地方")
        return
    page._cut_done = None
    panel.also, panel.notes, panel.asking = set(), (), False
    edit_marks(page, project, cuts.take_only_lines, found)
    refresh(page)
    panel.tell("字幕以外的都勾上了，每句前后各留一点。剪之前可以连着听一遍")


def _locks(page):
    project = page.project
    return project and tuple((lane.id, bool(lane.locked)) for lane in (*project.video_tracks, *project.audio_tracks))


def locked_lanes(project, first_ms) -> list:
    """The locked tracks that a cut at ``first_ms`` would have to move: everything after a cut slides forward."""
    from ..timeline.studio_clip_edit import video_track_locked
    return [lane for lane in (*project.video_tracks, *project.audio_tracks)
            if video_track_locked(project, lane) and any(c.timeline_out_ms > first_ms for c in lane.clips)]


def unlock(page) -> None:
    """Pressed below the list: the tracks that are in the way, in one undo step, and nothing else is changed."""
    project = page.project
    plan = display_plan(project) if project is not None else None
    lanes = locked_lanes(project, plan.cut_ranges[0][0]) if plan and plan.cut_ranges and not plan.stale else ()
    if not lanes:
        refresh(page)
        return
    named = getattr(page, "_cut_in_the_way", None)
    if named is None or named[0] is not project or not {lane.id for lane in lanes} <= named[1]:
        refresh(page)           # the list moved on since the notice was written: name them first, ask again
        return
    ids = {lane.id for lane in lanes}

    def mutate(working):
        for lane in (*working.video_tracks, *working.audio_tracks):
            if lane.id in ids:
                lane.locked = False

    from ..timeline.studio_media_commands import TrackStateCommand
    page.undo_stack.push(TrackStateCommand(project, "解锁轨道", mutate))
    page.timeline.update()
    refresh(page)
    panel = panel_of(page)
    if panel.can_apply:
        panel.list_notice.say("解锁好了，可以剪了。撤销一次就锁回去")


def _settings(page) -> dict:
    return dict(getattr(page, "runtime_settings", None) or {})


def _model_can_change(settings) -> bool:
    from .rough_paragraphs import model_settings
    try:
        return bool(model_settings(settings, "deepseek-flash"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def _searching(page) -> bool:
    return getattr(page, "_rough_cut_request", None) is not None


# ---------------------------------------------------------------- looking
class _Search(QThread):
    found = Signal(object)
    failed = Signal(str)
    said = Signal(str, float)

    def __init__(self, request, run):
        super().__init__()
        self.request, self._run = request, run

    def run(self):
        work = None
        try:
            work = Path(tempfile.mkdtemp(prefix="2byte-cut-"))
            found = self._run(work, self.said.emit)
            if not self.request.is_cancelled:
                self.found.emit(found)
        except Exception as exc:  # noqa: BLE001 - a worker has to say what went wrong
            if not self.request.is_cancelled:
                self.failed.emit(" ".join(str(exc).split())[:160])
        finally:
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)


def find(page, wanted, retry=None) -> None:
    project, panel = page.project, panel_of(page)
    if project is None or panel is None:
        return
    stop_listening(page)
    from .ai_rough_cut import compute_speaker_cut_marks, has_text_ai_key
    from .rough_paragraphs import model_settings
    settings = _settings(page)
    try:
        settings = model_settings(settings, panel.tune.model.currentData())
    except ValueError as exc:
        panel.warn(str(exc))
        return
    if not timeline_duration_ms(project):
        panel.warn("时间轴还是空的，先放一段视频进来")
        return
    caches = getattr(page.timeline, "waveform_caches", {}).values()
    snapshot = cuts.capture(project, wanted, caches)
    listens = retry is None and bool(wanted.kinds & {cuts.PAUSE, cuts.VOICE})
    from ..projects.project_snapshot import pin_edit
    try:
        detached = pin_edit(project) if listens else None
    except (ValueError, TypeError, RuntimeError) as exc:
        panel.warn(str(exc))
        return
    background = ()
    if cuts.VOICE in wanted.kinds:
        background = tuple(compute_speaker_cut_marks(project, [wanted.speaker_id] if wanted.speaker_id else None))
    has_key, host = has_text_ai_key(settings), dict(panel.tune.host)
    if has_key and wanted.needs_ai(cuts.has_highlights(project)):
        from ..projects.version_service import snapshot as remember_version
        remember_version(page, "AI 粗剪前")
    request = begin_request(page, "rough_cut")
    panel.searched_for = wanted
    panel.show_finding()

    def run(work, say):
        return cuts.search(snapshot, detached() if detached else None, wanted, work, background_ids=background, settings=settings,
                           has_key=has_key, request=request, say=say, retry=retry,
                           sound_options=dict(host_reference=host, locked_auditions=True))

    worker = _Search(request, run)

    def finish() -> bool:
        """Whether this is still the search the page waits for, and the film is the one it looked at."""
        if getattr(page, "_rough_cut_request", None) is not request:
            return False
        good = current_request(page, "rough_cut", request)
        page._rough_cut_request = None
        if not good:
            _back(page, EDITED)
        return good

    def found(result):
        if finish():
            _take(page, project, result, wanted, bool(retry))

    def failed(why):
        if finish():
            _back(page, "没找完：{why}", why=why)

    connect_result(page, worker, worker.found, found, owner=panel)
    connect_result(page, worker, worker.failed, failed, owner=panel)
    connect_result(page, worker, worker.said,
                   lambda stage, share: panel.show_finding(stage, share)
                   if current_request(page, "rough_cut", request) else None, owner=panel)
    page._rough_cut_worker = worker
    retain_worker(page, worker)
    worker.start()


def _take(page, project, found, wanted, again) -> None:
    panel = panel_of(page)
    if found.result is None or not found.result.ok:
        _back(page, "没找完：{why}", why=found.why or getattr(found.result, "message", "") or "AI 没有回答")
        return
    page._cut_done = None
    if again:                                       # this time the AI answered, or says anew that it did not
        panel.notes = tuple(note for note in panel.notes if note not in ("ai_failed", "no_key")) + tuple(found.notes)
    else:
        panel.also = set()
        panel.notes = tuple(found.notes)
    panel.asking = False
    panel.leave_finding()
    edit_marks(page, project, cuts.take_in, found.result, wanted, again=again)
    refresh(page)
    if not panel.list.rows and panel.isVisible():
        panel.show_nothing()


def _back(page, text, **words) -> None:
    """The search ended without a list: the page it was started from, with the reason."""
    panel = panel_of(page)
    panel.asking = True
    panel.leave_finding()
    refresh(page)
    panel.warn(text, **words)


def cancel(page) -> None:
    cancel_request(page, "rough_cut")
    panel = panel_of(page)
    if panel is not None:
        panel.leave_finding()
        refresh(page)


def ask_again(page) -> None:
    """The sentences without an answer once more; with no answer at all, the whole search."""
    panel, project = panel_of(page), page.project
    data = (project.studio_state.get(INTERVALS) or {}) if project is not None else {}
    wanted = panel.searched_for or panel.wanted()
    find(page, wanted, copy.deepcopy(data) if data.get("failed") else None)


# ---------------------------------------------------------------- deciding
def _context_action(page, panel, ids, *, keep):
    project = page.project
    widget = panel.reminders
    if (project is None or project is not panel.project or project is not widget._project
            or _searching(page) or not widget.isVisible() or widget._resting):
        return
    from .rough_cut_guard import Captions
    captions = Captions(project)
    if widget._key != (project.project_id, captions.key):
        refresh(page)
        return
    marked = set(captions.marked(project))
    if not ids or not marked.issuperset(ids):
        return
    if keep:
        _decide(page, cuts.decide, {"cue:" + cid: False for cid in ids}, by="bulk")
    else:
        page._show_rough_cut_cue(ids[0])


def _decide(page, operation, *args, **how) -> None:
    if page.project is None:
        return
    stack = page.undo_stack
    def top():
        return stack.index(), stack.command(stack.index() - 1) if stack.index() else None
    before = top()
    edit_marks(page, page.project, operation, *args, **how,
               refresh_ids=[key[4:] for key in args[0] if key.startswith("cue:")] if isinstance(args[0], dict) else ())
    if top() == before:             # nothing came of it: a row must not go on showing what the project does not have
        refresh(page)


def look_at(page, row) -> None:
    """The picture and the timeline go to the row; nothing plays yet."""
    stop_listening(page)
    page._seek(row.start_ms / 1000)
    page.timeline._rough_audition = (row.start_ms, row.end_ms)
    page.timeline.update()


# ---------------------------------------------------------------- listening
def listen(page, row, mode) -> None:
    """``row`` with the cut made (or as it was); without one, every cut after the other."""
    project, panel = page.project, panel_of(page)
    if project is None or panel is None:
        return
    from .ai_rough_cut import build_seam_preview_steps, plan_project_rough_cut
    plan = plan_project_rough_cut(project)
    if plan.stale:
        refresh(page)
        return
    ranges = [] if row is not None and mode in ("before","content") else list(plan.cut_ranges)
    if row is not None and mode == "content" and row.cuts:
        ranges = list(row.cuts)
    elif row is not None and mode=="content" and row.cut:
        ranges = [(max(a,row.start_ms),min(b,row.end_ms)) for a,b in plan.cut_ranges
                  if a < row.end_ms and b > row.start_ms]
        if not ranges:
            panel.list_notice.say("该区间已被剪口安全规则保护。")
            return
    if row is not None and not any(a < row.end_ms and b > row.start_ms for a, b in ranges):
        ranges.extend(row.spans)
    # With all the cuts known, what is played before and after never runs into the next one.
    steps = build_seam_preview_steps(sorted(ranges), window_ms=round(panel.tune.listen.value * 1000),
                                     timeline_duration_ms=timeline_duration_ms(project))
    if row is not None:
        steps = [step for step in steps if step.cut_start_ms < row.end_ms and step.cut_end_ms > row.start_ms]
    if not steps:
        stop_listening(page)
        return

    def tell(step):
        if step is None:
            panel.set_playing()
        elif row is not None:
            panel.set_playing(row.start_ms, row.end_ms)
        else:
            panel.set_playing(step.cut_start_ms, step.cut_end_ms, everything=True)

    old = getattr(page, "_rough_cut_seam_session", None)
    if old and old["project"] is not project:
        old = None
    page._rough_cut_seam_session = dict(
        steps=steps, project=project, mode={"before":2,"content":1}.get(mode,0), gap=False, tell=tell,
        origin=old["origin"] if old else page.timeline.playhead_ms, paused=old["paused"] if old else page.video._paused)
    page._start_rough_step(0)


def stop_listening(page) -> None:
    if getattr(page, "_rough_cut_seam_session", None):
        page._stop_rough_cut_seam_preview()


# ---------------------------------------------------------------- cutting and putting back
def apply(page) -> None:
    project, panel = page.project, panel_of(page)
    if project is None or panel is None:
        return
    stop_listening(page)
    from .ai_rough_cut import plan_project_rough_cut
    from .studio_autocut import check_rough_cut, rough_cut_apply_command
    plan = plan_project_rough_cut(project)
    if plan.stale or not plan.cut_ranges:
        refresh(page, plan)
        return
    panel.show_cutting()
    try:
        check_rough_cut(project, plan.cut_ranges, page)
        # HistoryStack protects the RoughCutApplyCommand once, at commit.
        from ..projects.document_read import read_records_only
        if project.video_tracks and (len(plan.cut_ranges) >= 8 or
                                     (len(plan.cut_ranges)>1 and len(read_records_only(project))>=400)):
            _prepare_cut(page, panel, plan)
            return
        command = rough_cut_apply_command(project, plan.cut_ranges, cue_ids=plan.marked_cue_ids, page=page,
                                          changed=getattr(page, "_sequence_changed", None))
        _commit_cut(page, panel, command)
    except Exception as exc:  # noqa: BLE001 - whatever stopped it, the button must come back and say so
        _not_cut(page, panel, exc, plan)


def _not_cut(page, panel, why, plan=None) -> None:
    """The cut was not made: the list again, as the project is now, with the reason."""
    panel.leave_finding()
    if _done_here(page):                # it was made, and only showing it went wrong
        refresh(page)
        return
    page._cut_done = None
    refresh(page, plan)
    if panel.list_notice.action != "unlock":            # that one says what to do about it
        said = LOCKED if isinstance(why, Locked) else " ".join(str(why).strip("'\"").split())[:200]
        panel.list_notice.say(said or "这次没有剪成，工程没有改动。再按一次试试")


def _pin_captions(project):
    """Return only an existing, current and sealed GUI-owned snapshot."""
    from ..projects.document_read import published_root
    from ..timeline.caption_revision import available
    root = published_root(project)
    if (root is not None and getattr(root, "_sealed", False)
            and not getattr(project, "_caption_preview_active", False)
            and available(project) is root):
        return root
    return None


LOCKED = "兔白这次剪辑会动到你锁住的地方，没有剪。先在「AI 剪辑」窗口的「改了什么」里解锁"


def _prepare_cut(page, panel, plan):
    """Freeze on the GUI thread. Hand over only detached records and scalar controls."""
    from types import SimpleNamespace
    from .studio_autocut import check_rough_cut, rough_cut_apply_command
    from .ai_rough_cut import plan_project_rough_cut
    from ..projects.project_snapshot import pin_edit

    project = page.project
    ranges = tuple(plan.cut_ranges)
    ids = tuple(plan.marked_cue_ids)
    timeline = page.timeline
    def lock_snapshot():
        return tuple((lane.id, bool(lane.locked)) for lane in (*project.video_tracks,*project.audio_tracks))

    locks = lock_snapshot()
    pinned = _pin_captions(project)
    draft = pin_edit(project)
    view = SimpleNamespace(timeline=SimpleNamespace(
        playhead_ms=int(timeline.playhead_ms),
        locked_speakers=frozenset(getattr(timeline, "locked_speakers", ()))))
    write = getattr(page, "_as_ai", None) or nullcontext     # 兔白 pressed it: what the user locked holds for her
    playing = not page.video._paused
    if playing:                         # the cut is made for one playhead: hold it still, and go on afterwards
        page.video.set_paused(True)
    request = begin_request(page, "rough_cut")
    panel.show_finding("prepare_cut", places=len(ranges))
    asked = [0]

    def run(_work, say):
        def check():
            if request.is_cancelled:
                raise InterruptedError("剪辑已取消")
            asked[0] += 1               # once per place for the captions, once more for the picture and the sound
            share = min(1., asked[0] / (2 * len(ranges)))
            if int(share * 40) != int((asked[0] - 1) / (2 * len(ranges)) * 40):
                say("prepare_cut", share)
        # No access to widgets, the live project or the undo stack.
        return rough_cut_apply_command(draft(), ranges, cue_ids=ids, page=view, detached_check=check,
                                       pinned_captions=pinned)

    worker = _Search(request, run)

    def finish(command=None, error=None):
        if getattr(page, "_rough_cut_request", None) is not request:
            return
        current = (current_request(page, "rough_cut", request) and lock_snapshot() == locks
                   and (pinned is None or _pin_captions(project) is pinned))
        page._rough_cut_request = None
        try:
            if current and not error:
                latest = plan_project_rough_cut(project)
                current = (not latest.stale and tuple(latest.cut_ranges)==ranges
                           and tuple(latest.marked_cue_ids)==ids)
            if not current or error:
                raise ValueError(error or "工程或选择已改变，旧剪口未应用。")
            check_rough_cut(project, ranges, page)
            write_down(command)
        except Exception as exc:  # noqa: BLE001 - whatever stopped it, the button must come back and say so
            _not_cut(page, panel, exc)

    def write_down(command):
        # The playhead may have gone on since: a player stops a moment after it is asked to, and the person may look
        # elsewhere meanwhile. It stays on the picture it is on now (until 2026-12-31 the whole cut was refused, so
        # nothing could be cut while the film played).
        now = int(timeline.playhead_ms)
        if now != view.timeline.playhead_ms and getattr(command, "playhead_before", None) is not None:
            command.playhead_before = now
            command.playhead_after = now - sum(max(0, min(now, b) - a) for a, b in ranges)
        panel.show_finding("write_cut", 1)
        command.project, command.page = project, page
        command.changed = getattr(page, "_sequence_changed", None)
        command.selection = {name:copy.deepcopy(getattr(timeline,name)) for name in (
            "selected_video_track_id","selected_video_clip_id","selected_segment_id","selected_segment_ids",
            "selected_audio_track_id","selected_audio_clip_ids","_unified_selection") if hasattr(timeline,name)}
        with write():
            _commit_cut(page,panel,command)

    def go_on():
        if playing and page.video._paused:
            page.video.set_paused(False)

    connect_result(page,worker,worker.found,finish,owner=panel)
    connect_result(page,worker,worker.failed,lambda message:finish(error=message),owner=panel)
    connect_result(page,worker,worker.said,
                   lambda stage, share: panel.show_finding(stage, share, places=len(ranges))
                   if current_request(page, "rough_cut", request) else None, owner=panel)
    connect_result(page,worker,worker.finished,go_on,owner=panel)       # cut, refused or cancelled: it plays on
    page._rough_cut_worker=worker
    retain_worker(page,worker)
    worker.start()


def _commit_cut(page, panel, command):
    project=page.project
    before = timeline_duration_ms(project)
    # The stack emits synchronously before _cut_done exists. Do not rebuild
    # a transient candidate list between the mutation and its final summary.
    page._pushing_rough_cut = True
    try:
        page.undo_stack.push(command)
    finally:
        page._pushing_rough_cut = False
    panel.also = set()
    stack = page.undo_stack
    page._cut_done = dict(project=project, command=stack.command(stack.index() - 1) if stack.index() else command,
                          lengths=(before, timeline_duration_ms(project)))
    panel.asking = False
    page._refresh_rough_cut_ui()
    panel.leave_finding()               # hidden meanwhile: it shows what was done once it is seen again


def _done_here(page):
    """The last cut, as long as nothing was changed after it."""
    done, stack = getattr(page, "_cut_done", None), page.undo_stack
    if done and done["project"] is page.project and stack.index() and stack.command(stack.index() - 1) is done["command"]:
        return done
    return None


def drop(page) -> None:
    """The list and every mark go away, nothing is cut; Ctrl+Z brings them back."""
    if page.project is None:
        return
    from .ai_rough_cut import clear_rough_cut_marks
    stop_listening(page)
    panel_of(page).asking = False
    edit_marks(page, page.project, clear_rough_cut_marks)


def put_back(page) -> None:
    if _done_here(page):
        page.undo_stack.undo()


def _history_moved(page) -> None:
    from shiboken6 import isValid
    panel = panel_of(page) if isValid(page) else None
    if panel is None or not isValid(panel):
        return
    # A track locked or unlocked, here or on the timeline, changes what can be cut and nothing that was found.
    if (panel.shows_done() != bool(_done_here(page)) or _locks(page) != getattr(page, "_cut_locks", None)) and not _searching(page):
        refresh(page)
