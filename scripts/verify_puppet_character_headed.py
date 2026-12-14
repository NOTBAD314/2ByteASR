"""Real-window walk through a layered character: imported, rigged by itself, posed, speaking, saved, exported.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_puppet_character_headed.py --out Z:/2ByteASR/tmp/puppet-rig/walk

The window, its pictures, the private desktop, the isolated data folders and the local core pack are those of
scripts/verify_puppet_tools_headed.py; the user's desktop, mouse and keyboard are never touched and nothing is downloaded.
The samples (the app's own mascot as a layered PSD, a Spine and a DragonBones project) are written by
scripts/puppet_samples/ into tmp/puppet-samples of the checkout, or PUPPET_SAMPLES names a folder of one's own; they go
over a generated 1080p film with a voice-like sound and five subtitles.

  1  「导入分层角色…」: the PSD on V2, with bones, parameters, expressions and sway.
  2  It breathes and blinks without a key.
  3  The card: a place clicked in her portrait, its slider dragged, a face clicked; 「骨骼与图层」, the head's bone turned on the
     picture, 「操控与关键帧」. One step each.
  4  「跟着说话」 on, off and on again: one step each; the mouth is open on a word and shut in the pause.
  5  Three seconds of playback.
  6  Saved with the button, opened in a new page: the same record, the same picture.
  7  Exported with the export page's own button; the paused preview against the decoded film at three times.
  8  A Spine and a DragonBones project brought in: their first animation plays.
  9  The character written as a transparent video, a PNG sequence and a Spine project; the Spine project brought in again.

Prints ``PASS|FAIL <check>`` per check and ``INFO`` lines, saves ``walk-*.png`` into --out and exits 0 only when every check
passed. ``--until N`` stops after the Nth step; step 7 comes last, as it leaves the export page open.
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import verify_puppet_tools_headed as tools  # noqa: E402

base = tools.base
SAMPLES = Path(os.environ.get('PUPPET_SAMPLES') or tools.CHECKOUT / 'tmp' / 'puppet-samples')
LONG = 5000                             # ms an imported character lasts
CUES = [(400, 1300, '大家好啊'), (1500, 2300, '我是兔白'), (2500, 3300, '今天一起看'), (3500, 4600, '木偶动画')]
PAUSE, WORD = 1420, 1000                # ms: between two subtitles, inside the first
tools.LONG, tools.LOOKED_AT, tools.LAST = LONG, (900, 2600, 4300), 9


def film(folder, seconds):
    """A 1080p film with a sound that swells four times a second."""
    from twobyteasr.system.platform_media import ffmpeg_tool
    path = folder / 'film.mp4'
    subprocess.run([str(ffmpeg_tool()), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    f'gradients=s=1920x1080:r={base.FPS}:d={seconds}:c0=0x16324f:c1=0x2f6f73:c2=0x5b4b8a:n=3:seed=7:speed=0.008',
                    '-f', 'lavfi', '-i', f'sine=frequency=220:duration={seconds}', '-af', 'tremolo=f=4:d=0.9',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '30', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(path)],
                   check=True, capture_output=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


def subtitled(project, _clips):
    from twobyteasr.projects.studio_project import StudioCue
    project.cues[:] = [StudioCue(f'cue{number}', start, end, text) for number, (start, end, text) in enumerate(CUES)]
    project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=44100, channels=1)


def wait(self, predicate, seconds):
    """In the application's own loop: asking for events over and over from here holds up the threads that import and make."""
    from PySide6.QtCore import QEventLoop, QTimer
    if predicate():
        return True
    loop, timer, deadline = QEventLoop(), QTimer(), time.monotonic()+seconds
    timer.setInterval(15)
    timer.timeout.connect(lambda: (predicate() or time.monotonic() > deadline) and loop.quit())
    timer.start()
    loop.exec()
    timer.stop()
    return bool(predicate())


tools.Walk.wait = wait


def far(first, second):
    return base.mean(first, second)


def choose(walk, clip_id):
    from twobyteasr.timeline.studio_selection import ClipSelection
    page = walk.page
    track = next(track for track in page.project.video_tracks if any(clip.id == clip_id for clip in track.clips))
    page.timeline._publish_clip_selection(ClipSelection(video_ids={clip_id}))
    page._video_clip_selected(track.id, clip_id)
    card = page.puppet_card
    walk.wait(lambda: card.ready and (card.stage.widget.isVisible() or card.rig_card.above.isVisible()), 20)
    walk.rest(.5)


def brought_in(walk, path, seconds=90):
    """The id of the clip 「导入分层角色…」 makes of the file, or None; a notice is photographed and closed."""
    from twobyteasr.studio import puppet_entry, puppet_import
    placed, notes = [], walk.expect_notice()
    if not puppet_import.import_file(walk.page, path, done=placed.append):
        return None
    walk.wait(lambda: placed or notes.get('button') and not getattr(walk.page, puppet_entry.RUNNING, False), seconds)
    walk.rest(1)
    notes.pop('poll').stop()
    walk.info.setdefault('notices', []).append({key: notes[key] for key in ('heading', 'detail') if key in notes})
    return placed[0] if placed else None


def imported(walk):
    """1"""
    page, before = walk.page, walk.step()
    walk.seek(0)
    began = time.monotonic()
    clip_id = brought_in(walk, SAMPLES / 'bunny.psd')
    walk.info['import_s'] = round(time.monotonic()-began, 1)
    if not walk.check('1 the PSD comes in', clip_id is not None, walk.info.get('notices')):
        raise RuntimeError('nothing was brought in')
    walk.check('1 on V2, as two steps (the clip, the rig)', [clip.id for clip in walk.clips()] == [clip_id] and walk.step()-before <= 2,
               dict(clips=walk.spans(), steps=walk.step()-before, said=page.save_state.text()))
    choose(walk, clip_id)
    document = walk.document()
    walk.info['character'] = dict(parts=len(document['parts']), bones=[bone['name'] for bone in document.get('bones', [])],
                                  parameters=[item['id'] for item in document.get('parameters', [])],
                                  expressions=[item['name'] for item in document.get('expressions', [])], chains=len(document.get('chains', [])))
    walk.check('1 with bones, parameters, expressions and sway',
               all(document.get(name) for name in ('bones', 'parameters', 'keyforms', 'expressions', 'chains')), walk.info['character'])
    walk.recompose()
    walk.shot('01-imported', 'the PSD as it came in')


def alive(walk):
    """2"""
    from twobyteasr.puppet import parameters
    document, record = walk.document(), walk.record()
    lids = [(parameters.value_at(document, record, 'eye_open', ms), ms) for ms in range(200, LONG-200, 33)]
    shut = min(lids)[1]
    walk.seek(shut)
    blink = walk.canvas()
    at = next((ms for value, ms in lids if value == 1. and ms > 300), 300)
    walk.seek(at)
    awake = walk.canvas()
    walk.seek(shut)
    walk.shot('02-blink', f'the blink at {shut} ms')
    walk.check('2 without a key: awake and blinking are different pictures', not record.get('keys') and far(blink, awake) > .05,
               dict(shut=min(lids), awake_ms=at, difference=far(blink, awake)))


def daily(walk):
    """The page of daily use, its small pictures drawn."""
    stage = walk.page.puppet_card.stage
    walk.wait(lambda: stage.widget.isVisible() and stage.portrait.picture is not None
              and all(tile.image is not None for tile in stage.tiles if tile.isVisible()), 20)
    walk.rest(.5)
    return stage


def posed(walk):
    """3"""
    from PySide6.QtCore import QPointF
    from twobyteasr.puppet import skeleton
    page, session, card = walk.page, walk.session, walk.page.puppet_card
    walk.seek(0)
    choose(walk, walk.clip().id)
    stage, plain = daily(walk), walk.canvas()
    size = card.card.sizeHint()
    walk.info['card'] = dict(width=card.card.width(), height=card.card.height(), wanted=[size.width(), size.height()])
    walk.check('3 the page of daily use needs no more than 446 x 480', card.card.minimumSizeHint().width() <= 446 and size.height() <= 480,
               walk.info['card'])

    def names(kind):
        walk.click(stage.portrait, next(spot for spot in stage.portrait.spots if spot.kind == kind).box.center())
        return [line.row.name for line in stage.lines if line.isVisible()]
    eyes, head = names('eyes'), names('head')
    walk.check('3 a place clicked in her portrait has its own sliders', eyes[:1] == ['睁眼'] and head == ['转头', '点头', '歪头'], [eyes, head])
    before, bar = walk.step(), stage.lines[0].bar
    ends = bar._ends()
    marks = []

    def spot(share):
        marks.append(time.monotonic())
        return QPointF(ends[0]+(ends[1]-ends[0])*share, bar.height()/2)
    walk.drag(bar, [lambda share=share: spot(share) for share in [.5+.4*k/25 for k in range(26)]],
              before_release=lambda: walk.shot('03-slider', '转头 dragged'))
    gaps = sorted(round((b-a)*1000) for a, b in zip(marks, marks[1:]))
    walk.info['slider_ms'] = dict(middle=gaps[len(gaps)//2], worst=gaps[-1])
    walk.recompose()
    turned = walk.canvas()
    walk.check('3 a slider dragged is one step, a key and another picture',
               walk.step() == before+1 and 'param:head_x' in walk.record()['keys'] and not session.acts() and far(plain, turned) > .1,
               dict(steps=walk.step()-before, keys=walk.record().get('keys'), difference=far(plain, turned)))
    walk.seek(2500)
    plain, before = walk.canvas(), walk.step()
    walk.press_button(stage.tiles[1])
    walk.recompose()
    stage = daily(walk)
    walk.shot('04-face', 'a face clicked')
    walk.shot_of(card.holder, '04-card', 'the card while she makes a face')
    walk.check('3 a face clicked is one step and keys the preset at the playhead',
               walk.step() == before+1 and session.keyed_expression() == stage.tiles[1].expression and not session.acts()
               and far(plain, walk.canvas()) > .03 and stage.tiles[1].lit,
               dict(keys=walk.record().get('keys'), difference=far(plain, walk.canvas())))
    walk.press_button(card.tabs.button(1))
    turned_over = walk.wait(lambda: card.rig_card.above.isVisible() and walk.editor.tools.column.isVisible(), 10)
    walk.rest(.5)
    walk.shot_of(card.holder, '05-rig-card', '「骨架和图层」')
    walk.check('3 「骨骼与图层」 turns the card over and brings the tools', turned_over and not stage.widget.isVisible())
    walk.seek(0)
    walk.tool('select')
    editor, scene = walk.editor, page.video_compositor
    head = next(bone for bone in session.document()['bones'] if 'head' in bone.get('tags', []))

    def at(share):
        one = skeleton.bone_handles(session.document(), session.shown(), session.source_ms())[head['id']]
        return editor._space().point(*(a+(b-a)*share for a, b in zip(one['head'], one['tail'])))
    centre, start = at(0), at(.93)
    ray = start-centre

    def round_by(degrees):
        marks.append(time.monotonic())
        a = math.radians(degrees)
        return centre+QPointF(math.cos(a)*ray.x()-math.sin(a)*ray.y(), math.sin(a)*ray.x()+math.cos(a)*ray.y())
    walk.click(scene, start)
    walk.rest(.3)
    before = walk.step()
    marks.clear()
    walk.drag(scene, [lambda turn=turn: round_by(turn) for turn in [-14*k/25 for k in range(26)]],
              before_release=lambda: walk.shot('05-bone', 'the head turned by its bone'))
    gaps = sorted(round((b-a)*1000) for a, b in zip(marks, marks[1:]))
    walk.info['bone_ms'] = dict(middle=gaps[len(gaps)//2], worst=gaps[-1])
    channel = f'bone:{head["id"]}.rotation'

    def said():
        record = walk.record()
        return channel in record.get('keys', {}) or any(channel in (act.get('values') or {}) for act in record.get('acts', ()))
    walk.check('3 a bone turned on the picture is one step', walk.step() == before+1 and said(),
               dict(steps=walk.step()-before, record=walk.record()))
    record = walk.record()
    walk.undo()
    undone = not said()
    page.undo_stack.redo()
    walk.rest(.3)
    walk.check('3 undone and done again', undone and walk.record() == record, undone)
    from PySide6.QtWidgets import QAbstractButton
    toolbar = page.findChild(QAbstractButton, 'puppet_pin_tool')
    if toolbar is not None:
        toolbar.click()
        walk.rest(.25)
    walk.check('3 toolbar activates pins', toolbar is not None and card.editor.tool == 'position')
    sections = card.rig_card
    if '图层' in sections.folded:
        sections.heads['图层'].click()
    walk.wait(lambda: bool(sections.layers.images), 5)
    if sections.layers.rows:
        sections.layers.picked.emit(sections.layers.rows[0].id)
        card.into_view(sections.layers)
        walk.rest(.25)
        walk.shot('05-layers', 'chosen layer, thumbnails and outline')
    walk.check('3 selected layer has thumbnail, solo and split', bool(sections.layers.images) and sections.solo.isEnabled()
               and sections.split.isEnabled())
    walk.press_button(card.tabs.button(0))
    back = walk.wait(lambda: stage.widget.isVisible() and not walk.editor.tools.column.isVisible(), 5)
    walk.check('3 「操控与关键帧」 turns it back', back and not card.rig_card.above.isVisible())


def speaking(walk):
    """4"""
    from twobyteasr.puppet import parameters
    page = walk.page
    choose(walk, walk.clip().id)
    line = daily(walk).speech
    before = walk.step()
    others = {name: rows for name, rows in walk.record().get('keys', {}).items() if name.startswith('bone:')}
    acts = walk.record().get('acts')

    def switched(on):
        steps = walk.step()
        walk.press_button(line.switch)
        done = walk.wait(lambda: walk.step() > steps and line.switch.isEnabled() and (walk.record().get('speech') is not None) == on, 60)
        return done and walk.step() == steps+1 and line.switch.isChecked() == on
    walk.check('4 「跟着说话」 on, off, on: one step each', [switched(on) for on in (True, False, True)] == [True]*3, page.save_state.text())
    walk.undo(), walk.undo()                # the rest counts one step
    walk.rest(.5)
    record, document = walk.record(), walk.document()
    mouth = record.get('keys', {}).get('param:mouth_open', [])
    opened = max((parameters.value_at(document, record, 'mouth_open', ms), ms) for ms in range(CUES[0][0], CUES[0][1], 20))
    shut = parameters.value_at(document, record, 'mouth_open', PAUSE)
    walk.info['speech'] = dict(keys={name: len(rows) for name, rows in record['keys'].items()}, widest=opened, in_the_pause=shut,
                               record={key: value for key, value in record.get('speech', {}).items() if key != 'cues'})
    walk.check('4 the acts stay as they were', walk.record().get('acts') == acts)
    walk.check('4 one step; the mouth is open on a word and shut in the pause; the bone keeps its key',
               walk.step() == before+1 and len(mouth) >= 6 and opened[0] > .25 and shut < .1
               and all(record['keys'].get(name) == rows for name, rows in others.items()), walk.info['speech'])
    walk.seek(PAUSE)
    quiet = walk.canvas()
    walk.seek(opened[1])
    walk.shot('06-speaking', f'a word at {opened[1]} ms')
    walk.check('4 and so in the picture', far(quiet, walk.canvas()) > .05, far(quiet, walk.canvas()))
    choose(walk, walk.clip().id)
    walk.shot_of(page.puppet_card.holder, '07-card', 'the whole card')


def reopened(walk, path):
    """6: with the clip's rows on the timeline shut, as a project opens; open ones leave the canvas less room."""
    if walk.rows.rows('V2'):
        walk.click(walk.page.timeline, walk.rows.arrow(walk.track, walk.clip()).center())
        walk.still()
    tools.reopened(walk, path)


def others(walk):
    """8"""
    page = walk.page
    for number, (kind, pattern) in enumerate((('Spine', 'spine/*.json'), ('DragonBones', 'dragonbones/*_ske.json'))):
        path = next(iter(sorted(SAMPLES.glob(pattern))), None)
        if not walk.check(f'8 a {kind} sample is there', path is not None, str(SAMPLES)):
            continue
        walk.seek(0)
        clip_id = brought_in(walk, path)
        if not walk.check(f'8 the {kind} project comes in', clip_id is not None, walk.info.get('notices')):
            continue
        choose(walk, clip_id)
        record, document = walk.session.record(), walk.session.document()
        names = [item['name'] for item in document.get('animations', [])]
        plays = []
        for ms in (0, 300, 700):
            walk.seek(ms)
            plays.append(walk.canvas())
        walk.shot(f'{20+number}-{kind.lower()}', f'the {kind} project on the timeline')
        walk.info[kind] = dict(animations=names, playing=record.get('animation'), parts=len(document['parts']), bones=len(document['bones']),
                               differences=[far(plays[0], other) for other in plays[1:]])
        walk.check(f'8 {kind}: its animation plays', bool(record.get('animation')) and max(walk.info[kind]['differences']) > .05, walk.info[kind])
        for _again in range(6):                         # leave the project as it was for the next
            if not any(clip.id == clip_id for track in page.project.video_tracks for clip in track.clips):
                break
            page.undo_stack.undo()
            walk.rest(.3)


def written(walk):
    """9"""
    import copy
    from fractions import Fraction
    import av
    from PIL import Image
    from twobyteasr.puppet import clip_binding, spine_import
    from twobyteasr.studio import puppet_export
    clip = walk.clip()
    record = copy.deepcopy(clip_binding.binding(clip.effects))
    document, folder, seen = walk.document(), walk.work / 'written', {}
    folder.mkdir()
    size = puppet_export.frame_size(document['stage'], 540, True)
    for kind, name in (('mov', 'bunny.mov'), ('webm', 'bunny.webm'), ('png', 'bunny-png'), ('spine', 'bunny-spine')):
        began = time.monotonic()
        job = puppet_export.Job(kind, folder / name, 'bunny', copy.deepcopy(record), float(clip.source_in_ms), 1000.,
                                float(clip.playback_rate or 1.), Fraction(30), size)
        try:
            notes = puppet_export.write(job)
        except Exception as error:
            walk.check(f'9 {kind} is written', False, f'{type(error).__name__}: {error}')
            continue
        target = folder / name
        seen[kind] = dict(seconds=round(time.monotonic()-began, 1), notes=notes,
                          files=sorted(path.name for path in target.iterdir())[:8] if target.is_dir() else target.stat().st_size)
        walk.check(f'9 {kind} is written', target.exists(), seen[kind])
    if 'mov' in seen:
        with av.open(str(folder / 'bunny.mov')) as container:
            frame = next(container.decode(video=0)).to_ndarray(format='rgba')
        share = [round(float((frame[..., 3] < 8).mean()), 3), round(float((frame[..., 3] > 247).mean()), 3)]
        Image.fromarray(frame).save(walk.out / 'walk-30-transparent.png')
        walk.result['screenshots'].append(dict(path=str(walk.out / 'walk-30-transparent.png'), note='the first frame of the transparent video'))
        walk.check('9 the video is transparent round a solid character', share[0] > .2 and share[1] > .05, share)
    if 'png' in seen:
        pictures = sorted((folder / 'bunny-png').glob('*.png'))
        mode = Image.open(pictures[0]).mode if pictures else ''
        walk.check('9 thirty pictures with alpha', len(pictures) == 30 and mode == 'RGBA', [len(pictures), mode])
    if 'spine' in seen:
        path = next((folder / 'bunny-spine').rglob('*.json'))
        back = spine_import.load(path)
        walk.check('9 the Spine project can be read again', len(back.document['parts']) >= 10 and bool(back.document['bones'])
                   and bool(back.document['animations']), dict(parts=len(back.document['parts']), bones=len(back.document['bones']), notes=back.notes))
    walk.info['written'] = seen


def walk_through(walk, until):
    folder = walk.work / 'project'
    folder.mkdir()
    base.film = film
    path = Path(base.build_project(folder, 'character', film_s=LONG/1000+1, arrange=subtitled))
    if not walk.check('the project opens', walk.open(path, silent=True)):
        return
    walk.shown_ms = LONG+1000
    hint = walk.page._show_studio_hint
    walk.page._show_studio_hint = lambda words, *rest, **named: (walk.said.append(str(words)), hint(words, *rest, **named))[1]
    walk.page.activateWindow()
    steps = (imported, alive, posed, speaking, tools.played, lambda walk: reopened(walk, path), others, written, tools.exported)
    for number, step in enumerate(steps, 1):
        if number > until:
            break
        began = time.monotonic()
        try:
            step(walk)
        except Exception:
            import traceback
            walk.check(f'{number} runs to its end', False, traceback.format_exc()[-1500:])
            walk.shot(f'9{number}-stopped', 'where the step stopped')
            if number == 1:
                break
        walk.info[f'step_{number}_s'] = round(time.monotonic()-began)
    walk.info['hints'] = walk.said


tools.__file__ = str(Path(__file__).resolve())
tools.__doc__ = __doc__
tools.walk_through = walk_through


def samples():
    """The sample characters, written once."""
    if 'PUPPET_SAMPLES' in os.environ or '--child' in sys.argv:
        return
    SAMPLES.mkdir(parents=True, exist_ok=True)
    for script, made in (('bunny_psd.py', 'bunny.psd'), ('mascot_skeletons.py', 'dragonbones/bunny_ske.json')):
        if not (SAMPLES / made).is_file():
            subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__).resolve().parent / 'puppet_samples' / script), str(SAMPLES)],
                           check=True, timeout=120)


if __name__ == '__main__':
    samples()
    raise SystemExit(tools.main())
