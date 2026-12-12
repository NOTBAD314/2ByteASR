"""The 3D demo scene: five cards fanned out in depth, a flat title over them, and a camera on a
turning null that goes round the scene while it zooms in.

``scene`` describes it once; ``build`` makes a project of it with the commands the workbench
itself uses (``scripts/make_layer3d_demo.py``), and the tests draw the same description through
every painter.
"""
from __future__ import annotations

from ..timeline import camera3d, layer3d

DURATION_MS = 12000
CARD_SIZE = 640, 360
# name, the two colours of its gradient, where it stands across the canvas, how deep, turned about Y
CARDS = (('左后', '#1F5FA8', '#6FB0F0', .16, .90, 40.),
         ('左', '#1F7F78', '#6FD0C4', .33, .45, 22.),
         ('中', '#B5651D', '#F0B060', .50, .00, 0.),
         ('右', '#7A3FB8', '#C09AF0', .67, .45, -22.),
         ('右后', '#A8324F', '#F08FA3', .84, .90, -40.))
ORBIT = 26.                 # degrees the camera's null turns to either side
ZOOM = 35., 50.             # the camera's focal length, mm, start and end
SCENE_DEPTH = .45           # the null stands this deep (canvas heights): the middle of the fan


def _keys(duration_ms, **curves):
    return {name: [[0., float(start), 'linear'], [float(duration_ms), float(end), 'linear']]
            for name, (start, end) in curves.items()}


def scene(aspect, duration_ms=DURATION_MS):
    """The layers from the bottom up: dict(name, kind, colours, transform, effects).

    ``kind``: 'card' (a 3D picture), 'title' (a flat picture that stays on the screen), 'null'
    (the control layer the camera hangs on) and 'camera'. The camera is bound to the null at the
    middle of the film, when the null faces straight ahead.
    """
    layers = []
    for name, first, second, across, depth, turned in CARDS:
        space = dict(enabled=True, position_z=depth, rotation_y=turned)
        if name == '中':                                    # the one in front spins once
            space['keys'] = _keys(duration_ms, rotation_y=(0., 360.))
        layers.append(dict(name=name, kind='card', colours=(first, second),
                           transform=dict(position_x=across, position_y=.52, scale_x=.26, scale_y=.26),
                           effects={layer3d.KEY: layer3d.cleaned(space)}))
    layers.append(dict(name='标题', kind='title', colours=('#F2F2F2', '#BFC6D0'),
                       transform=dict(position_x=.12, position_y=.1, scale_x=.14, scale_y=.05, opacity=.9), effects={}))
    layers.append(dict(name='支架', kind='null', colours=None, transform={},
                       effects={'fxLayer': 'adjustment', 'affectBelow': False,
                                layer3d.KEY: layer3d.cleaned(dict(enabled=True, position_z=SCENE_DEPTH,
                                                                  keys=_keys(duration_ms, rotation_y=(-ORBIT, ORBIT))))}))
    lens = camera3d.new_effects(aspect, ZOOM[0])
    lens[camera3d.KEY] = camera3d.cleaned(dict(lens[camera3d.KEY], keys=_keys(duration_ms, focal_length=ZOOM)))
    layers.append(dict(name='摄像机', kind='camera', colours=None, transform={}, effects=lens))
    return layers


def build(folder, main_video, duration_ms=DURATION_MS, size=(1920, 1080)):
    """Write the demo project into ``folder`` (its generated pictures beside it); the project's path.

    ``main_video``: the film on the main track, at least ``duration_ms`` long. Needs a Qt
    application (the commands are undo commands)."""
    from pathlib import Path
    from PySide6.QtGui import QUndoStack
    from ..projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from ..timeline import parenting, studio_media_pool as pool
    from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    folder = Path(folder)
    generated = folder / 'generated'
    project = SubtitleProject(StudioMedia(str(main_video), duration_ms=duration_ms, width=size[0], height=size[1]),
                              cues=[StudioCue('cue', 0, min(3000, duration_ms), '3D 演示：摄像机绕着五张卡片转')])
    project.validate()
    project.video_tracks[0].locked = False
    stack = QUndoStack()
    made = {}
    for layer in scene(size[0]/size[1], duration_ms):
        before = {clip.id for track in project.video_tracks for clip in track.clips}
        tracks = {track.id for track in project.video_tracks}
        if layer['kind'] in ('card', 'title'):
            spec = GeneratorSpec('matte', *layer['colours'], width=CARD_SIZE[0], height=CARD_SIZE[1], duration_ms=duration_ms)
        else:
            spec = GeneratorSpec('adjustment', width=size[0], height=size[1], duration_ms=duration_ms)
        stack.push(CreateGeneratorCommand(project, spec, 0, '', directory=generated))
        track, clip = next((track, clip) for track in project.video_tracks for clip in track.clips if clip.id not in before)
        if track.id not in tracks:
            track.name = layer['name']
        if layer['transform']:
            pool.update_video_clip_transform(project, track.id, clip.id, layer['transform'])
        if layer['effects']:
            pool.set_clip_effect_keys(project, track.id, clip.id, layer['effects'])
        made[layer['kind'] if layer['kind'] in ('null', 'camera') else layer['name']] = clip.id
    parenting.bind(project, made['camera'], made['null'], duration_ms//2)
    project.validate()
    path = folder / 'layer3d-demo.2byteproj'
    return save_project(project, path), made
