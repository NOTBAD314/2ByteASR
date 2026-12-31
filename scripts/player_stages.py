"""When each step between a key and the running film happens. Used by ``measure_editing.py --player``.

Wraps the methods the steps go through; a name one version does not have is left out, so that two versions of the
program can be compared with the same file. Nothing in the program knows about it.
"""
from collections import deque
import functools
import statistics
import time

clock = time.perf_counter


class Stages:
    def __init__(self):
        self.log = deque(maxlen=20000)
        self.missing = []

    def note(self, name, detail=''):
        self.log.append((clock(), name, detail))

    def since(self, at, until=None):
        return [(round((t-at)*1000, 1), name, detail) for t, name, detail in list(self.log)
                if t >= at-.0005 and (until is None or t <= until)]

    def halt(self, since, until):
        """The longest wait between two pictures of the running film; a jump or a paused picture is not running."""
        worst, at, place, paused = 0., None, None, False
        for t, name, detail in list(self.log):
            if t > until:
                break
            if name == 'mpv pause':
                paused = bool(detail)
            elif name == 'mpv time-pos':
                if detail is not None and place is not None and not paused and 0 < detail-place < .25:
                    if at is not None and t >= since:
                        worst = max(worst, t-max(at, since))
                    at = t
                place = detail
        return max(worst, until-max(at or since, since))*1000

    def wrap(self, owner, name, label=None, before=None, after=None):
        """Notes the call when it ends, with how long it took; ``before``/``after`` add a word."""
        kept = getattr(owner, name, None)
        if kept is None:
            self.missing.append(f'{getattr(owner, "__name__", owner)}.{name}')
            return
        label = label or name.strip('_')

        @functools.wraps(kept)
        def told(*args, **values):
            word = before(*args, **values) if before else ''
            if word is None:
                return kept(*args, **values)
            began = clock()
            self.log.append((began, label+' >', word))
            answer = None
            try:
                answer = kept(*args, **values)
                return answer
            finally:
                self.log.append((clock(), label+' <', f'{(clock()-began)*1000:.1f} ms'
                                 + (f' {after(answer)}' if after else '')))
        setattr(owner, name, told)

    def install(self):
        from twobyteasr.playback import audio_engine, audio_process, project_edl, studio_mpv
        from twobyteasr.studio import (canvas_media_binding, canvas_seek, canvas_transport, native_intent, studio_cut_preview,
                                       studio_ui)
        page, actor, player = studio_ui.SubtitleStudioPage, studio_mpv._MpvCommandActor, studio_mpv.MpvController
        for name in ('_toggle_playback', '_seek', '_seek_immediate', '_playback_state_changed', '_refresh_edit_playback_state',
                     '_sync_video_compositor', '_continue_live_edit'):
            self.wrap(page, name)
        for name in ('_completed', 'bind', 'abandon', '_bind_paused', 'wait_for_edit_list', 'refresh'):
            self.wrap(studio_cut_preview.StudioCutPreview, name, 'list '+name.strip('_'), after=str if name != 'refresh' else None)
        for name in ('describe', 'prepare'):
            self.wrap(project_edl, name, 'list '+name)
        self.wrap(native_intent, 'project_patch')
        self.wrap(native_intent, 'refresh', 'refresh after edit')
        canvas = canvas_transport.CanvasTransportMixin
        self.wrap(canvas, '_apply_requested_pause', 'want', before=lambda _s, paused, **_v: 'pause' if paused else 'play')
        self.wrap(canvas, '_wait_for_buffered_play', 'sound not ready')
        self.wrap(canvas_seek.CanvasSeekMixin, '_seek_now', 'canvas seek')
        self.wrap(canvas_media_binding.CanvasMediaBindingMixin, 'switch_media_at_async', 'canvas load')
        for name in ('post_load_at', 'post_seek', 'post_set_paused', 'post_unpark_at'):
            self.wrap(player, name, before=lambda _s, *args, **_v: ' '.join(str(a).rsplit('\\')[-1] for a in args[:2]))
        self.wrap(actor, 'exchange', 'mpv', before=lambda _s, command, *_a, **_v: None if command[0] in (
            'get_property', 'overlay-add', 'overlay-remove') else ' '.join(str(c).rsplit('\\')[-1] for c in list(command)[:4]))
        self.wrap(actor, '_capture_frame_witness', 'picture proof')
        engine = audio_engine.StudioAudioEngine
        self.wrap(audio_process.AudioProcessBridge, 'synchronize', 'sound sent',
                  before=lambda _s, p: f"{'pause' if p.get('paused') else 'play'} {p.get('source_ms')} {p.get('transport_generation')}")
        stages = self

        def events(kept):
            def handle(actor, payload):
                name = payload.get('event')
                if name in ('start-file', 'file-loaded', 'end-file', 'playback-restart', 'seek'):
                    stages.note('mpv says '+name)
                elif name == 'property-change' and payload.get('name') in ('pause', 'time-pos'):
                    stages.note('mpv '+payload['name'], payload.get('data'))
                return kept(actor, payload)
            return handle
        actor._handle_event = events(actor._handle_event)

        def heard(kept):
            def capture(engine, payload):
                before = engine._telemetry
                answer = kept(engine, payload)
                state = engine._telemetry
                key = state.get('state'), str(state.get('transport_generation')), (state.get('buffer_bytes') or 0) >= 7680
                if key != getattr(stages, 'sound', None) and state is not before:
                    stages.sound = key
                    stages.note('sound says '+str(state.get('state')), f"{state.get('buffer_bytes')} {state.get('transport_generation')}")
                return answer
            return capture
        engine._capture_telemetry = heard(engine._capture_telemetry)
        self.wrap(engine, '_synchronize_complete', 'sound ack')
        self.waits(page)
        return self

    def waits(self, page):
        """What a seek of the running film still waits for before it lets the film go: picture, caption or sound."""
        from twobyteasr.studio import caption_seek_preparation, studio_readiness
        owner, stages, asked = getattr(caption_seek_preparation, 'CaptionSeekPreparation', None), self, []

        def answers(holder, name, word):
            kept = getattr(holder, name, None)
            if kept is None:
                self.missing.append(name)
                return

            @functools.wraps(kept)
            def told(*args, **values):
                answer = kept(*args, **values)
                asked.append((word, bool(answer)))
                return answer
            setattr(holder, name, told)
        if owner is None or not hasattr(owner, 'tick'):
            self.missing.append('caption_seek_preparation.tick')
            return
        answers(studio_readiness, 'player_surface_ready', 'picture')
        answers(caption_seek_preparation, 'complete_scene_for_seek', 'caption')
        answers(page, '_playback_buffers_ready', 'sound')
        kept = owner.tick

        @functools.wraps(kept)
        def tick(preparation):
            request = preparation.pending
            asked.clear()
            kept(preparation)
            if request is not None:
                if preparation.pending is not request:
                    stages.note('seek lets go')
                elif asked:
                    word, there = asked[-1]
                    stages.note('seek waits', word if not there else word+' there, its ack not')
        owner.tick = tick


def milestones(kind, log):
    """The steps of one sample as {step: ms since the key}; a step that did not happen is left out."""
    found = {}

    def first(step, test, after=-1.):
        at = next((t for t, name, detail in log if t >= after and test(name, detail)), None)
        if at is not None:
            found[step] = at
        return at if at is not None else after
    if kind == 'edit':
        first('edit shown in the timeline', lambda n, d: n == 'project_patch <')
        first('player told to go there', lambda n, d: n == 'seek >')
        first('new list written', lambda n, d: n == 'list completed >')
    asked = first('film asked for', lambda n, d: n == 'post_load_at >')
    first('film sent to mpv', lambda n, d: n == 'mpv >' and str(d).startswith('loadfile'))
    first('mpv opens it', lambda n, d: n == 'mpv says start-file')
    first('mpv has opened it', lambda n, d: n == 'mpv says file-loaded')
    first('first picture', lambda n, d: n == 'mpv says playback-restart', asked)
    first('picture proved', lambda n, d: n == 'picture proof <', found.get('first picture', -1.))
    first('sound asked for', lambda n, d: n == 'sound sent >')
    generations = [str(d).split(' ', 1)[-1] for t, n, d in log if n.startswith('sound says') and int(str(d).split(' ')[0] or 0) >= 7680]
    if generations:
        first('sound decoded', lambda n, d: n.startswith('sound says') and str(d).endswith(generations[-1])
              and int(str(d).split(' ')[0]) >= 7680)
    for word in ('picture', 'caption', 'sound'):
        waited = [t for t, name, detail in log if name == 'seek waits' and str(detail).startswith(word)]
        if waited:
            found[f'seek still waits for the {word}'] = max(waited)
    first('seek lets go', lambda n, d: n == 'seek lets go')
    started = first('run sent to mpv', lambda n, d: n == 'mpv >' and str(d) == 'set_property pause False')
    first('mpv runs', lambda n, d: n == 'mpv pause' and d is False, started)
    base = next((d for t, n, d in log if n == 'mpv time-pos' and t >= started), None)
    first('position moves', lambda n, d: n == 'mpv time-pos' and d is not None and d != base, started)
    return found


def table(samples):
    """Median and worst time of every step of the samples of one kind."""
    lines = []
    for kind in dict.fromkeys(row['kind'] for row in samples):
        rows = [row['steps'] for row in samples if row['kind'] == kind]
        lines += ['', f'Steps of {kind} ({len(rows)}), ms since the key', '', '| step | seen | P50 | max |', '|---|---|---|---|']
        steps = {}
        for row in rows:
            for step, at in row.items():
                steps.setdefault(step, []).append(at)
        for step, values in sorted(steps.items(), key=lambda item: statistics.median(item[1])):
            lines.append(f'| {step} | {len(values)} | {round(statistics.median(values), 1)} | {round(max(values), 1)} |')
    return lines
