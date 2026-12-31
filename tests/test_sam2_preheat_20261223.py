"""2026-12-23 (user): ten minutes in the workbench, and the first box still waited ten seconds for SAM 2.1
under the words 「暂缓预热」. The schedule is driven by a clock handed in; nothing here waits."""
import pytest

from twobyteasr.media import sam2_engine, sam2_preheat
from twobyteasr.media.sam2_preheat import DEMAND, ENTER, LIMIT, PATIENCE, SMALL, SMART, Schedule

GB = 1024**3
QUIET = dict(free_vram_bytes=9*GB, gpu_percent=12, encoder_percent=0, decoder_percent=0)
# A real NVML reading on the development workstation with ordinary things running (2026-12-23). The decoder
# at 6 % was enough for "not now", five gigabytes of free video memory notwithstanding.
WORKSTATION = dict(free_vram_bytes=5315813376, gpu_percent=25, encoder_percent=0, decoder_percent=6)


@pytest.fixture
def machine(monkeypatch):
    from twobyteasr.system import memory_budget, vram_scheduler
    state = dict(gpu=dict(QUIET), memory=dict(available=12*GB, commit_available=20*GB))
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'ready')
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: False)
    monkeypatch.setattr(memory_budget, 'memory_status', lambda: state['memory'])
    monkeypatch.setattr(vram_scheduler, 'shared_scheduler', lambda: vram_scheduler.VramScheduler(12000))
    return state


class Workbench:
    """The window's five-second timer over a pretended clock."""

    def __init__(self, machine, policy=SMART):
        self.now, self.machine, self.policy = 1000., machine, policy
        self.plan = Schedule(lambda: self.now)
        self.sample, self.asked, self.loaded_at = 0, [], None
        self.plan.enter('film')

    def run(self, seconds, **state):
        end = self.now + seconds
        editing = state.pop('editing', False)
        while self.now < end and self.loaded_at is None:
            self.now += 5
            self.sample += editing
            stage = self.plan.stage(self.policy, self.sample, **state)
            if stage is None:
                continue
            self.asked.append(stage)
            reason = sam2_engine.preheat_block(lambda: self.machine['gpu'], stage)
            if reason[0]:
                self.plan.refused(*reason)
            else:
                self.loaded_at = self.now
        return self.loaded_at is not None


def test_a_workstation_that_is_never_quite_idle_still_gets_the_model(machine):
    machine['gpu'] = WORKSTATION
    assert not sam2_engine.can_prewarm(lambda: WORKSTATION)           # the old and only answer
    bench = Workbench(machine)
    assert not bench.run(PATIENCE - 5) and bench.plan.reason == 'busy' and '显卡正忙' in bench.plan.words()
    assert bench.run(40)                                               # and then it is loaded all the same
    assert bench.loaded_at - 1000 <= PATIENCE + 30


def test_an_editor_who_never_stops_and_a_recording_in_the_background(machine):
    machine['gpu'] = dict(QUIET, gpu_percent=80, encoder_percent=30, decoder_percent=40)
    bench = Workbench(machine)
    assert bench.run(PATIENCE + 15, editing=True)
    playing = Workbench(machine)
    assert not playing.run(LIMIT - 10, playing=True) and '播放' in playing.plan.words()
    assert playing.run(20, playing=True)                               # even a film that never stops playing


def test_a_real_shortage_keeps_waiting_says_the_numbers_and_ends_by_itself(machine):
    machine['gpu'] = dict(QUIET, free_vram_bytes=1*GB)
    bench = Workbench(machine)
    assert not bench.run(600)
    assert bench.plan.reason == 'video' and '1.0 GB' in bench.plan.words() and '显存' in bench.plan.short()
    asked = len(bench.asked)
    assert 15 < asked < 60                                             # asked again and again, not every tick
    machine['gpu'] = dict(QUIET)
    assert bench.run(35)
    machine['memory'] = dict(available=2*GB)
    assert sam2_engine.preheat_block(lambda: QUIET, 'patient')[0] == 'memory'


def test_the_mask_tool_goes_ahead_of_everything_but_missing_room(machine):
    machine['gpu'] = dict(WORKSTATION, gpu_percent=97, free_vram_bytes=int(2.2*GB))
    bench = Workbench(machine)
    bench.run(10, editing=True)
    assert bench.loaded_at is None
    bench.plan.hurry()                                                 # the pointer reaches the tool
    assert bench.run(5, editing=True, held=True) and bench.asked[-1] == 'urgent'
    # Without NVIDIA's own figures a request is tried all the same; a guess behind the user's back is not.
    assert sam2_engine.preheat_block(lambda: {}, 'urgent') == ('', '')
    assert sam2_engine.preheat_block(lambda: {}, 'still')[0] == 'unknown'


def test_recognition_and_exports_are_left_alone_until_they_end(machine):
    bench = Workbench(machine)
    assert not bench.run(900, working=True) and bench.asked == [] and '识别或导出' in bench.plan.words()
    assert bench.run(5)


def test_the_four_choices(machine):
    assert not Workbench(machine, DEMAND).run(600) and not Workbench(machine, SMALL).run(600)
    machine['gpu'] = WORKSTATION
    assert Workbench(machine, ENTER).run(5, editing=True)              # at once, quiet or not
    assert sam2_preheat.policy_of('keep') == ENTER and sam2_preheat.policy_of('nonsense') == SMART
    bench = Workbench(machine)
    bench.plan.refused('failed')
    assert bench.plan.next - bench.now == 60                           # a load that fails is not hammered


def test_the_model_stays_for_the_whole_session_and_leaves_early_in_low_memory_mode(monkeypatch):
    import time
    engine = sam2_engine.Engine(['none'])
    closed = []
    engine.ready, engine.process = True, type('P', (), dict(poll=lambda self: None))()
    monkeypatch.setattr(engine, 'close', lambda: closed.append(True))
    monkeypatch.setattr(sam2_engine, '_engine', engine)
    monkeypatch.setattr(sam2_engine, '_small', False)
    try:
        engine.used = time.monotonic() - 3000                          # fifty quiet minutes in an open film
        sam2_engine.keep()
        engine._idle()
        assert not closed and engine._reaper is not None               # still there, and still counted
        engine.used = time.monotonic() - 3000                          # the same after going home
        engine._idle()
        assert closed == [True]
        sam2_engine.set_small(True)
        assert engine.small and engine.idle_seconds() == 120
        engine.used = time.monotonic() - 200
        sam2_engine.keep()
        engine._idle()
        assert closed == [True, True]
    finally:
        if engine._reaper is not None:
            engine._reaper.cancel()


def test_the_worker_says_ready_before_the_tracking_model_and_loads_it_in_quiet_moments(monkeypatch):
    """The first box used to wait for a model it does not use."""
    import importlib.util, sys, types
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / 'scripts' / 'sam2_mask_worker.py'
    spec = importlib.util.spec_from_file_location('sam2_worker_under_test', path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    monkeypatch.setitem(sys.modules, 'torch', types.SimpleNamespace(cuda=types.SimpleNamespace(empty_cache=lambda: None)))
    done = []
    monkeypatch.setattr(worker, 'Masks', lambda file, config: types.SimpleNamespace(
        warm_up=lambda: done.append('warm'), file=done.append(file)))
    tracker = worker.Tracker('light.pt')
    assert done == [] and len(tracker.steps) == 2
    tracker.step()
    assert done == ['light.pt'] and tracker.wanted('light.pt') is tracker.model and done == ['light.pt', 'warm']
    assert worker.Tracker('light.pt', soon=False).steps == []          # low memory: only when tracking asks
    # Encoded pictures: found by their own pixels, a few of them, never one frame's for another.
    masks = worker.Masks.__new__(worker.Masks) if isinstance(worker.Masks, type) else None
    assert masks is None
    spec.loader.exec_module(worker)
    masks = worker.Masks.__new__(worker.Masks)
    masks.kept, masks.keep_stills, masks.still = worker.OrderedDict(), worker.KEEP_STILLS, None
    for name in 'abcd':
        masks._remember((1920, 1080, name), 'features ' + name, 'picture ' + name)
    assert not masks._recall((1920, 1080, 'a')) and masks._recall((1920, 1080, 'b')) and masks.still[1] == 'features b'
    assert not masks._recall((1280, 1080, 'b')) and masks.still[1] == 'features b'


# ---------------------------------------------------------------- after the review of the same day

@pytest.fixture
def room(monkeypatch):
    """``gpu_room`` as at the start of the program."""
    from twobyteasr.system import gpu_room
    monkeypatch.setattr(gpu_room, '_jobs', {})
    monkeypatch.setattr(gpu_room, '_givers', [])
    monkeypatch.setattr(gpu_room, '_ended', None)
    return gpu_room


def on_a_thread(run):
    import threading
    answer = []
    thread = threading.Thread(target=lambda: answer.append(run()))
    thread.start()
    thread.join(10)
    assert answer, 'the job did not end'
    return answer[0]


def running_engine(monkeypatch, ends=True):
    """An engine whose process only pretends; ``ends`` False: nothing can end it."""
    from types import SimpleNamespace
    engine = sam2_engine.Engine(['none'])
    closed, process = [], SimpleNamespace(ended=False)
    process.poll = lambda: 1 if process.ended else None
    engine.ready, engine.process = True, process
    monkeypatch.setattr(engine, '_kill', lambda deadline=None: setattr(process, 'ended', ends))
    monkeypatch.setattr(engine, 'close', lambda: closed.append(True))
    monkeypatch.setattr(sam2_engine, '_engine', engine)
    monkeypatch.setattr(sam2_engine, '_uses', 0)
    return engine, closed


def test_recognition_gets_the_video_memory_before_it_loads_its_model(machine, room, monkeypatch):
    """1.5 GB stayed taken while Qwen3-ASR wanted 6.2 GB of an 8 GB card."""
    engine, closed = running_engine(monkeypatch)
    room.on_wanted(sam2_engine.make_way)

    def recognition():
        with room.wanted('recognition'):
            return (list(closed), sam2_engine._engine, sam2_engine.preheat_block(lambda: QUIET, 'urgent'),
                    sam2_engine.preheat_block(lambda: QUIET, 'patient'))
    assert on_a_thread(recognition) == ([True], None, ('room', ''), ('room', ''))
    assert engine.retired                                              # a load under way cannot bring it back
    assert engine.process.ended                                        # and nobody waited for a polite goodbye
    # One caption after another: not loaded again in between, but soon after the last one.
    assert room.busy() and not room.busy(lambda: room._ended + room.SETTLE + 1)
    monkeypatch.setattr(room, 'SETTLE', 0)
    assert sam2_engine.preheat_block(lambda: QUIET, 'patient') == ('', '')


def test_a_selection_that_is_running_keeps_the_model_until_it_is_done(room, monkeypatch):
    engine, closed = running_engine(monkeypatch)
    room.on_wanted(sam2_engine.make_way)

    def recognition():
        with room.wanted('recognition'):
            return list(closed)
    with sam2_engine.using():
        assert on_a_thread(recognition) == [] and sam2_engine._engine is engine
        assert not sam2_engine.make_way()
    assert sam2_engine.make_way() and closed == [True] and not sam2_engine.make_way()


def test_a_second_job_waits_until_the_memory_is_free_too(room, monkeypatch):
    """It found no worker any more and loaded its model while the first job was still closing SAM 2.1."""
    import threading
    engine, closed = running_engine(monkeypatch)
    closing, finish, answers = threading.Event(), threading.Event(), []

    def close():
        closing.set()
        finish.wait(10)
        closed.append(True)
    monkeypatch.setattr(engine, 'close', close)
    room.on_wanted(sam2_engine.make_way)

    def job(name):
        with room.wanted(name):
            answers.append((name, list(closed)))
    first, second = (threading.Thread(target=job, args=(name,)) for name in ('first', 'second'))
    first.start()
    assert closing.wait(10)
    second.start()
    second.join(.2)
    assert second.is_alive() and answers == []
    finish.set()
    first.join(10)
    second.join(10)
    assert sorted(answers) == [('first', [True]), ('second', [True])]


def test_a_worker_that_hangs_does_not_hold_recognition_up(room, monkeypatch):
    import threading
    monkeypatch.setattr(sam2_engine, 'LEAVE_SECONDS', .1)
    engine, closed = running_engine(monkeypatch)
    held, let_go = threading.Event(), threading.Event()

    def request():
        with engine.busy:
            held.set()
            let_go.wait(10)
    stuck = threading.Thread(target=request)
    stuck.start()
    assert held.wait(10)
    try:
        assert on_a_thread(sam2_engine.make_way) and closed == []      # on_a_thread gives up after ten seconds
        assert sam2_engine._engine is None and not let_go.is_set()
    finally:
        let_go.set()
        stuck.join(10)
    _engine, closed = running_engine(monkeypatch, ends=False)
    assert on_a_thread(sam2_engine.make_way) and closed == []          # a process Windows cannot end
    assert sam2_engine._leaving.acquire(blocking=False)                # and the next job is not blocked by it
    sam2_engine._leaving.release()


def test_a_picture_that_is_being_split_keeps_the_model_until_its_last_piece(room, monkeypatch):
    """A job that began between asking for the worker and using it closed the worker under the puppet window."""
    import contextlib
    import numpy as np
    from twobyteasr.puppet import ai_layers
    engine, _closed = running_engine(monkeypatch)
    taken = []

    def shared():
        taken.append(sam2_engine.make_way())
        return engine

    def segment(rgb, points=(), box=None, *, candidates=False):
        mask = np.zeros(rgb.shape[:2], np.uint8)
        left, top, right, bottom = map(int, box)
        mask[top:bottom, left:right] = 255
        return mask
    monkeypatch.setattr(engine, 'segment', segment, raising=False)
    monkeypatch.setattr(sam2_engine, 'shared', shared)
    monkeypatch.setattr(sam2_engine, 'lease', lambda **_named: contextlib.nullcontext())
    picture = np.full((120, 200, 4), 255, np.uint8)
    pieces = [dict(name='left', box=[0, 0, 100, 120]), dict(name='right', box=[100, 0, 200, 120])]
    ai_layers.decompose(picture, pieces, seams=False,
                        progress=lambda share, _words: taken.append(sam2_engine.make_way()) if share < .5 else None)
    assert taken == [False]*4                                          # before each piece, and as each asks
    ai_layers.piece_mask(picture, pieces[0])
    assert taken == [False]*5 and sam2_engine.make_way()


def test_the_tool_waits_out_a_job_that_needs_the_card_and_loads_afterwards():
    now = [1000.]
    plan = Schedule(lambda: now[0])
    plan.enter('film')
    plan.hurry()                                                       # the tool is open
    assert plan.stage(SMART, 0, room=True) is None and plan.reason == 'room' and plan.words()
    now[0] += 5
    assert plan.stage(SMART, 0) == 'urgent'


def test_every_start_of_a_large_model_asks_for_room(room, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.app.pipeline_worker import PipelineWorker
    from twobyteasr.local_models.local_translation import LocalTranslator
    from twobyteasr.puppet import see_through
    from twobyteasr.recognition import asr, haas_backend
    from twobyteasr.recognition.resident_aligner import ResidentAligner
    monkeypatch.setattr(room, 'SETTLE', 0)
    seen = []
    PipelineWorker.run(SimpleNamespace(_recognize=lambda: seen.append(room.busy())))
    assert seen == [True] and not room.busy()                          # Home, Studio and a resumed task alike
    launch = room.for_models(lambda *args, model_id: room.busy())
    assert launch('command', model_id='QWEN') and not launch('command', model_id='PRIMARY_API')
    assert not launch('command', model_id='firered_vad')
    for start in (asr._run_isolated_asr_worker, asr._run_firered_llm_worker, ResidentAligner.run, haas_backend._decode_batch,
                  LocalTranslator.start, LocalTranslator.complete, see_through.split):
        assert hasattr(start, '__wrapped__'), start


def test_the_lyrics_model_asks_for_room_and_the_song_finder_does_not(room, monkeypatch, tmp_path):
    import threading
    from pathlib import Path
    from types import SimpleNamespace
    from twobyteasr import runtime_paths
    from twobyteasr.media import vocal_enhancement
    from twobyteasr.recognition import lyric_scene
    from twobyteasr.studio import studio_lyrics_alignment as lyrics
    from twobyteasr.system import runtime_registry
    seen = []

    def run(command, *_words, **_options):
        seen.append(room.busy())
        Path(command[command.index('--output')+1]).write_text('{"lines": [], "scene": []}', encoding='utf-8')
    monkeypatch.setattr(room, 'SETTLE', 0)
    monkeypatch.setattr(vocal_enhancement, '_run', run)
    monkeypatch.setattr(runtime_paths, 'get_runtime_paths', lambda: SimpleNamespace(temp_root=tmp_path, install_root=tmp_path))
    monkeypatch.setattr(runtime_registry, 'resolve_runtime_python', lambda _name: 'python')
    monkeypatch.setattr(lyric_scene, 'managed_runtime_directory', lambda _paths: tmp_path)
    monkeypatch.setattr(lyrics, '_render_region', lambda *_what: tmp_path / 'voice.wav')
    monkeypatch.setattr(lyrics, '_model_dir', lambda: tmp_path)
    monkeypatch.setattr(lyrics, '_scene_model_dir', lambda: tmp_path)
    for scene in (False, True):
        request = SimpleNamespace(points=[], lines=['la la'], enhance_voice=False, scene_probe=scene, draft_language='ja')
        assert lyrics._run_job(request, [], 'ffmpeg', threading.Event()) == []
    assert seen == [True, False] and not room.busy()


def test_a_job_that_fails_ends_its_claim_and_a_giver_that_fails_does_not_stop_it(room, monkeypatch):
    monkeypatch.setattr(room, 'SETTLE', 0)
    room.on_wanted(lambda: 1/0)

    def recognition():
        try:
            with room.wanted('recognition'):
                raise RuntimeError('no speech')
        except RuntimeError as error:
            return str(error)
    assert on_a_thread(recognition) == 'no speech' and not room.busy()


class Controller:
    """``MaskController``'s own methods over plain values: no window, no model."""

    def __init__(self, monkeypatch, **values):
        from types import SimpleNamespace
        from twobyteasr.studio import object_mask_ui
        self.ui, self.works, self.waits, self.reflected = object_mask_ui, [], [], 0
        self.opened = self.paused = True
        self.tool, self.warm_policy, self._saved_policy = 'box', SMART, SMART
        self.frame, self.target_token = SimpleNamespace(rgb='pixels'), 'clip at 1000'
        self.tracking = self.seg_job = self._preparing = self._prepared_frame = None
        self._warming = self._released = self._asked = self._cleared = False
        self._idle_timer = SimpleNamespace(interval=lambda: 5000, setInterval=lambda ms: None)
        self._reach = object()
        self.now = 1000.
        self.preheat = Schedule(lambda: self.now)
        self._frame_tries = sam2_preheat.FrameTries(lambda: self.now)
        self.timer_started = False
        self._prepare_timer = SimpleNamespace(start=lambda: setattr(self, 'timer_started', True), stop=lambda: None)
        self.panel = SimpleNamespace(reflect_engine=self._reflected)
        self.__dict__.update(values)
        monkeypatch.setattr(sam2_preheat, 'load_policy', lambda: SMART)
        monkeypatch.setattr(object_mask_ui, 'QTimer', SimpleNamespace(
            singleShot=lambda ms, owner, call: self.waits.append(ms/1000)))

    def _reflected(self):
        self.reflected += 1

    def _quiet(self):
        return True

    def engine_loaded(self):
        return True

    def _engine_status(self):
        return 'ready'

    def model_selects(self):
        return True

    def _film(self):
        return 'film'

    def _work(self, kind, token, run):
        self.works.append((kind, token, run))

    def __getattr__(self, name):
        from types import MethodType
        if name in ('ui',):
            raise AttributeError(name)
        return MethodType(getattr(self.ui.MaskController, name), self)

    def second(self, seconds=5):
        """The five-second timer looks at the frame, and the short one behind it fires."""
        self.now += seconds
        self._schedule_prepare()
        if self.timer_started:
            self.timer_started = False
            self._prepare_frame()


def queue_with(monkeypatch, unfinished):
    from types import SimpleNamespace
    from twobyteasr.exports import studio_render_queue
    monkeypatch.setattr(studio_render_queue, 'existing_render_queue',
                        lambda: SimpleNamespace(unfinished_count=lambda: unfinished[0]))


def test_an_export_in_the_background_leaves_the_frame_and_the_badge_alone(monkeypatch):
    """A new thread and two badge changes every 1.2 seconds, for as long as the export took."""
    unfinished = [1]
    queue_with(monkeypatch, unfinished)
    control = Controller(monkeypatch)
    for _ in range(100):
        control.second()
    # 「GPU」 became 「已就绪」 with round two: the user asked for the state itself, in six fixed words.
    assert control.works == [] and control.reflected == 0 and control.engine_label() == 'SAM 2.1 · 已就绪'
    unfinished[0] = 0
    control.second()                                                   # it is over: the frame is prepared
    assert [work[0] for work in control.works] == ['prepare'] and '正在准备当前帧' in control.engine_label()


def test_a_frame_that_cannot_be_prepared_is_tried_a_few_times_then_left_alone(monkeypatch):
    queue_with(monkeypatch, [0])
    control = Controller(monkeypatch)
    labels = []

    def fail():
        labels.append(control.engine_label())
        control._receive('prepare', control._preparing, False, '')
    for _ in range(600):
        before = len(control.works)
        control.second(1)
        if len(control.works) > before:
            fail()
    assert len(control.works) == 4 and control.waits == [1, 5, 15]
    assert '正在准备当前帧' in labels[0] and set(labels[1:]) == {'SAM 2.1 · 已就绪'}      # the badge does not flicker
    control.frame = type('Frame', (), dict(rgb='other pixels'))()      # another frame: a new start
    control.second()
    assert len(control.works) == 5


@pytest.mark.parametrize('opened', (False, True))
def test_the_model_gives_way_once_no_selection_needs_it_whether_or_not_the_tool_is_open(room, monkeypatch, opened):
    """Changed on purpose the same day: an open tool used to keep the model for the whole recognition, and
    preparing the frame on screen counted as using it."""
    kept, unused = [], [3.]
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: True)
    monkeypatch.setattr(sam2_engine, 'keep', lambda: kept.append(True))
    monkeypatch.setattr(sam2_engine, 'unused_for', lambda: unused[0])
    queue_with(monkeypatch, [0])
    room._jobs['running'] = 'recognition'
    control = Controller(monkeypatch, opened=opened)
    control._idle_warm()                                               # a box three seconds ago: the next may follow
    unused[0] = 60.
    control.seg_job = object()
    control._idle_warm()
    control.seg_job, control.tracking = None, True
    control._idle_warm()
    control.tracking = None
    control._prepare_frame()
    assert control.works == [] and kept == [] and not control.timer_started
    control._idle_warm()
    assert [(kind, run) for kind, _token, run in control.works] == [('yield', sam2_engine.make_way)] and kept == []


def test_a_tool_left_open_loads_nothing_during_an_export_but_opening_it_does(room, monkeypatch):
    from types import SimpleNamespace
    queue_with(monkeypatch, [1])
    asked, exporting = [], [True]
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: False)
    monkeypatch.setattr(sam2_engine, 'preheat_block', lambda observe, stage: asked.append(stage) or ('video', 'test'))
    control = Controller(monkeypatch, _app_working=lambda: exporting[0], _playing=lambda: False, page=SimpleNamespace(
        undo_stack=SimpleNamespace(index=lambda: 0), timeline=SimpleNamespace(playhead_ms=0)))
    monkeypatch.setattr(control.ui, 'QApplication', SimpleNamespace(activeModalWidget=lambda: None, mouseButtons=lambda: 0))
    for _ in range(100):
        control.now += 5
        control._idle_warm()
    assert control.works == [] and control.preheat.reason == 'working'
    exporting[0] = False                                               # the export page is closed, its queue goes on
    control._idle_warm()
    kind, _film, load = control.works.pop()
    assert kind == 'warm' and load() == ('working', '') and asked == []
    control._warming, exporting[0] = False, True
    control._idle_warm(requested=True)                                 # the user opens the tool
    _kind, _film, load = control.works.pop()
    assert load() == ('video', 'test') and asked == ['urgent']
    control._warming = control.opened = False                          # the pointer on the button only
    control._idle_warm(requested=True)
    assert control.works == []


def test_a_pointer_that_only_crosses_the_mask_button_loads_nothing():
    from types import SimpleNamespace
    from PySide6.QtCore import QEvent
    from twobyteasr.studio import object_mask_tool, object_mask_ui
    plan, asked, dwell = Schedule(lambda: 1000.), [], []
    control = SimpleNamespace(preheat=plan, opened=False, _released=False,
                              warm_engine=lambda: (asked.append(True), plan.hurry()))
    control.reached_for_tool = lambda: object_mask_ui.MaskController.reached_for_tool(control)
    control.left_tool = lambda: object_mask_ui.MaskController.left_tool(control)
    reach = SimpleNamespace(parent=lambda: control, dwell=SimpleNamespace(
        start=lambda: dwell.append('start'), stop=lambda: dwell.append('stop')))

    def pointer(kind):
        object_mask_tool.ReachForTool.eventFilter(reach, None, QEvent(kind))
    pointer(QEvent.Type.Enter)
    pointer(QEvent.Type.Leave)
    assert asked == [] and dwell == ['start', 'stop'] and 150 <= object_mask_tool.DWELL_MS <= 500
    pointer(QEvent.Type.Enter)
    control.reached_for_tool()                                         # it rests there: the timer's answer
    assert asked == [True] and plan.urgent
    pointer(QEvent.Type.Leave)
    assert not plan.urgent                                             # and went on without opening the tool
    control._released = True                                           # 「释放显存」
    control.reached_for_tool()
    assert asked == [True]
    control.opened, plan.urgent = True, True
    pointer(QEvent.Type.Leave)
    assert plan.urgent                                                 # the tool is open: leaving its button is nothing


def test_a_window_that_is_deactivated_is_not_asked_for_a_key():
    """312 AttributeErrors in one run: every widget is told, and only the page's window was looked for."""
    from types import SimpleNamespace
    from PySide6.QtCore import QEvent
    from twobyteasr.studio.object_mask_tool import AltTap
    window, resets = object(), []
    tap = SimpleNamespace(controller=SimpleNamespace(canvas=None, page=SimpleNamespace(window=lambda: window)),
                          pressed=None, keys=set(), reset=lambda: resets.append(True))
    assert AltTap.eventFilter(tap, object(), QEvent(QEvent.Type.WindowDeactivate)) is False and resets == []
    assert AltTap.eventFilter(tap, window, QEvent(QEvent.Type.WindowDeactivate)) is False and resets == [True]
    assert AltTap.eventFilter(tap, object(), QEvent(QEvent.Type.ApplicationDeactivate)) is False and len(resets) == 2


@pytest.mark.parametrize('language', ('en', 'ja', 'zh-Hant'))
def test_the_badge_speaks_the_interface_language(monkeypatch, language):
    from twobyteasr import i18n
    table = i18n.language_table(language)
    words = [*sam2_preheat.POLICIES.values(), *sam2_preheat.POLICY_HINTS.values(), *sam2_preheat.SHORT.values(),
             *filter(None, sam2_preheat.REASONS.values()), *sam2_preheat.STATES.values(), '载入', '正在准备当前帧', '基础颜色分割',
             '直接在画面上框选也行，会马上载入。', '{reason}（{detail}）']
    assert [word for word in words if language != 'zh-Hant' and word not in table] == []
    monkeypatch.setattr(i18n, 'current_language', lambda: language)
    plan = Schedule(lambda: 1000.)
    plan.refused('video', '1.0 GB / 2.2 GB')
    reason = i18n.translate(sam2_preheat.REASONS['video'], language)
    assert reason != sam2_preheat.REASONS['video'] and reason in plan.words() and '1.0 GB / 2.2 GB' in plan.words()
    assert plan.short() == i18n.translate(sam2_preheat.SHORT['video'], language) != sam2_preheat.SHORT['video']


def test_a_kept_settings_window_is_rebuilt_once_the_mask_panel_changed_the_choice(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.app import application_settings
    monkeypatch.setattr(application_settings, 'existing_page', lambda *a: None, raising=False)
    owner = SimpleNamespace(legacy=SimpleNamespace(RUNTIME_SETTINGS={}))
    choice = [SMART]
    monkeypatch.setattr(sam2_preheat, 'load_policy', lambda: choice[0])
    stamp = lambda: application_settings._dialog_cache_stamp(owner, {}, (), None)
    before = stamp()
    assert stamp() == before
    choice[0] = SMALL
    assert stamp() != before


# ---- round two: four choices, six states, the driver's compiled kernels
def test_speed_first_loads_while_the_film_plays_and_looks_again_every_few_seconds(machine):
    machine['gpu'] = WORKSTATION
    assert Workbench(machine, ENTER).run(5, playing=True, editing=True, held=True)
    assert not Workbench(machine, SMART).run(PATIENCE, playing=True)
    plan = Schedule(lambda: 1000.)
    for _ in range(6):
        plan.refused('video', policy=ENTER)
    assert plan.next == 1005.                                          # not half a minute after the room came back
    assert not Workbench(machine, ENTER).run(300, working=True)        # recognition and exports still go first
    assert not Workbench(machine, ENTER).run(300, room=True)


def test_the_state_is_what_the_model_really_does():
    say = lambda **known: sam2_preheat.state_of(**dict(dict(loaded=False, loading=False, released=False, reason=''), **known))
    assert say() == 'none' and say(reason='moving') == 'none'          # waiting for a quiet moment is no shortage
    assert say(loading=True, reason='video') == 'loading'
    assert say(loaded=True, released=True, reason='failed') == 'ready'
    assert {say(reason=reason) for reason in ('video', 'memory', 'room', 'working')} == {'held'}
    assert say(released=True) == 'released' and say(reason='failed') == 'failed'
    assert set(sam2_preheat.STATES) == {'none', 'loading', 'ready', 'held', 'released', 'failed'}


def test_looking_for_room_is_not_called_loading(monkeypatch):
    """Real window, 2026-12-23: with too little memory the badge jumped to 准备中 and back at every try."""
    queue_with(monkeypatch, [0])
    control = Controller(monkeypatch, engine_loaded=lambda: False, _warming=True)
    control.preheat.refused('memory', '2.1 GB / 4.0 GB')
    assert control.engine_state() == 'held' and '因资源不足暂缓' in control.engine_label()
    control._cleared = True
    assert control.engine_state() == 'loading' and '准备中' in control.engine_label()


def test_the_load_button_is_obeyed_under_every_choice_and_tried_again():
    now = [1000.]
    plan = Schedule(lambda: now[0])
    assert plan.stage(DEMAND, 0) is None and plan.by_hand() == 'urgent'
    plan.refused('video', '1.0 GB / 1.6 GB')
    assert plan.by_hand() is None and plan.reason == 'video'
    now[0] += 5
    assert plan.by_hand() == 'urgent'
    assert plan.by_hand(room=True) is None and plan.reason == 'room'   # recognition has the card


def test_the_compiled_kernels_are_kept_in_a_folder_of_their_own(tmp_path):
    environment = {}
    sam2_engine._own_kernel_cache(environment, tmp_path)
    assert environment['CUDA_CACHE_PATH'] == str(tmp_path/'sam2-gpu-kernels') and (tmp_path/'sam2-gpu-kernels').is_dir()
    assert int(environment['CUDA_CACHE_MAXSIZE']) >= 512*1024**2
    chosen = dict(CUDA_CACHE_PATH='D:/mine')                           # what the user set for himself stays
    sam2_engine._own_kernel_cache(chosen, tmp_path)
    assert chosen['CUDA_CACHE_PATH'] == 'D:/mine'
    (tmp_path/'file').write_text('')
    blocked = {}
    sam2_engine._own_kernel_cache(blocked, tmp_path/'file')            # no folder: the driver's own is used
    assert blocked == {}


def test_the_driver_prepares_the_kernels_on_several_cores(monkeypatch, tmp_path):
    from types import SimpleNamespace
    name = 'CUDA_BINARY_LOADER_THREAD_COUNT'
    for cores, threads in ((32, '8'), (6, '4'), (2, '1'), (None, '1')):    # some are left to the window
        environment = {}
        monkeypatch.setattr(sam2_engine.os, 'cpu_count', lambda: cores)
        sam2_engine._kernel_threads(environment)
        assert environment == {name: threads}
    chosen = {name: '3'}                                                # what the user set for himself stays
    sam2_engine._kernel_threads(chosen)
    assert chosen == {name: '3'}
    # The worker the app starts gets it, together with the folder.
    for item in (name, 'CUDA_CACHE_PATH'):
        monkeypatch.delenv(item, raising=False)
    monkeypatch.setattr(sam2_engine, '_engine', None)
    monkeypatch.setattr(sam2_engine, '_exit_hooked', True)
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'ready')
    monkeypatch.setattr(sam2_engine, 'runtime_python', lambda: 'python')
    monkeypatch.setattr(sam2_engine, '_paths', lambda: SimpleNamespace(
        cache_root=tmp_path, install_root=tmp_path, model_root=tmp_path))
    monkeypatch.setattr(sam2_engine.os, 'cpu_count', lambda: 10)
    given = sam2_engine.shared().environment
    assert given[name] == '8' and given['CUDA_CACHE_PATH'] == str(tmp_path/'sam2-gpu-kernels')
