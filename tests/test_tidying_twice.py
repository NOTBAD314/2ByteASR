"""What a project makes of a value when it is read must be what it makes of its own answer.

The window tidies its project often (``validate`` before an export, a check, a look), the native writer holds what the
edit wrote. A rule that changes its own answer, even in the last place of a number, makes the two differ, and a project
that differs from the writer's is not saved."""
import json
import random

import pytest

from twobyteasr.projects.studio_project import AudioClip, StudioCue, StudioMedia, SubtitleProject, VideoClip

ROUNDS = 1500


def boxes(rnd):
    def rect():
        return dict(x=rnd.uniform(-.2, 1.1), y=rnd.uniform(-.2, 1.1), w=rnd.uniform(0, 1.2), h=rnd.uniform(0, 1.2))
    start = rnd.randrange(0, 5000)
    return [dict(id=f'b{n}', type=rnd.choice(('mosaic', 'blur', 'solid')), start_ms=start, end_ms=start+rnd.randrange(1, 9000),
                 strength=rnd.uniform(-1, 2), feather=rnd.uniform(-1, 2), keyframes=[dict(rect(), t=rnd.uniform(0, 9000)) for _ in range(rnd.randrange(1, 4))])
            for n in range(rnd.randrange(0, 3))]


def curve(rnd, low, high):
    return [[rnd.uniform(0, 5000), rnd.uniform(low, high), rnd.choice(('linear', 'ease_in', 'ease_in_out'))] for _ in range(rnd.randrange(0, 4))]


def turn(rnd):
    return [rnd.uniform(-1, 1) for _ in range(4)]


def effects(rnd):
    return dict(
        blendMode=rnd.choice(('normal', 'multiply', 'nobody knows')), redactions=boxes(rnd),
        chromaKey=dict(enabled=True, color='#0f0', similarity=rnd.uniform(-1, 2), smoothness=rnd.uniform(-1, 2)),
        layer3d=dict(enabled=True, position_z=rnd.uniform(-200, 200), rotation_x=rnd.uniform(-9999, 9999), orientation=turn(rnd),
                     keys=dict(rotation_y=curve(rnd, -900, 900), orientation=[[row[0], turn(rnd), row[2]] for row in curve(rnd, 0, 1)])),
        camera3d=dict(enabled=True, focal_length=rnd.uniform(-1, 3000), point_of_interest=[rnd.uniform(-200, 200) for _ in range(3)],
                      near=rnd.uniform(-1, 9), dof=dict(enabled=True, aperture=rnd.uniform(-1, 99)),
                      keys=dict(focal_length=curve(rnd, -10, 3000), poi_x=curve(rnd, -200, 200))))


def film(rnd):
    start, length = rnd.randrange(0, 90000), rnd.randrange(1, 90000)
    return VideoClip('v', 'a', start, start+length, rnd.randrange(0, 90000), rnd.randrange(0, 200000), rnd.uniform(.005, 9),
                     transform=dict(position_x=rnd.uniform(-9, 9), scale_x=rnd.uniform(-1, 30), rotation=rnd.uniform(-9999, 9999),
                                    opacity=rnd.uniform(-1, 2), anchor_x=rnd.uniform(-1, 2)), effects=effects(rnd))


def sound(rnd):
    start, length = rnd.randrange(0, 90000), rnd.randrange(1, 90000)
    return AudioClip('s', 'a', start, start+length, rnd.randrange(0, 90000), rnd.randrange(0, 200000),
                     playback_rate=rnd.uniform(.005, 9), gain_db=rnd.uniform(-99, 99))


def caption(rnd):
    start = rnd.uniform(0, 90000)
    place = dict(position_x=rnd.uniform(-9, 9), position_y=rnd.uniform(-9, 9), scale_x=rnd.uniform(-1, 30),
                 rotation=rnd.uniform(-9999, 9999), opacity=rnd.uniform(-1, 2), anchor_x=rnd.uniform(-1, 2), locked=1)
    return StudioCue('c', start, start+rnd.uniform(2, 9000), rnd.choice(('words', '  words ', 'a\r\nb', 'a\n\n', '词\u200b')),
                     transform={name: value for name, value in place.items() if rnd.random() < .7},
                     appearance_override=dict(font_size=rnd.uniform(1, 300), primary_color='#ff0000'), appearance_generation=3)


@pytest.mark.parametrize('made', (film, sound, caption))
def test_a_second_tidying_changes_nothing(made):
    from dataclasses import asdict
    rnd = random.Random(20261225)
    for _ in range(ROUNDS):
        thing = made(rnd)
        thing.validate()
        once = json.dumps(asdict(thing), ensure_ascii=False)
        thing.validate()
        assert json.dumps(asdict(thing), ensure_ascii=False) == once


def test_a_project_read_from_its_own_words_is_the_same():
    rnd = random.Random(7)
    for _ in range(60):
        cues = []
        for n in range(6):
            cue = caption(rnd)
            cue.id = f'c{n}'
            cues.append(cue)
        project = SubtitleProject(media=StudioMedia('film.mkv', 'film.mkv', 200000), cues=cues)
        project.validate()
        project.video_tracks[0].clips[0].effects = effects(rnd)
        once = project.to_dict()
        again = SubtitleProject.from_dict(json.loads(json.dumps(once))).to_dict()
        for name in once:
            if name not in ('updated_at', 'created_at'):
                assert json.dumps(again[name], sort_keys=True) == json.dumps(once[name], sort_keys=True), name
