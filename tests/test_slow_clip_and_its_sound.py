"""Q beside a slowed clip: validation puts the picture back on its own speed by a few ms, and its linked sound must go along.

Otherwise the step tells the writer one end for the sound, the window shows another, and nothing saves any more."""
import pytest
from tests.writer_desk import Desk, needs_writer, spoken
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, push_playhead_edit


def lane(name, sound, key, source, at, rate, movie):
    times = dict(source_in_ms=source[0], source_out_ms=source[1], timeline_in_ms=at[0], timeline_out_ms=at[1], playback_rate=rate)
    return (dict(id=name, name=name, locked=False, clips=[dict(id=key, asset_id='src', **times)]),
            dict(id=sound, name=sound, linked_video_track_id=name, locked=False,
                 clips=[dict(id='s-' + key, asset_id='src', linked_video_clip_id=key, link_group_id=f'av-{name}', **times)]),
            dict(id=f'av-{name}', video_track_id=name, audio_track_id=sound, linked=True), times)


def test_the_file_still_saves(tmp_path):
    needs_writer()
    movie = tmp_path / 'film.mp4'
    movie.write_bytes(b'film')
    data = spoken(movie, [])
    made = [lane('V1', 'A1', 'one', (29317, 39383), (0, 8053), 1.25, movie), lane('V2', 'A2', 'slow', (50000, 68011), (46, 54133), 0.333, movie)]
    data.update(video_tracks=[m[0] for m in made], audio_tracks=[m[1] for m in made], av_track_groups=[m[2] for m in made])
    times = {k: v for k, v in made[0][3].items() if k != 'playback_rate'}
    data['edit_sequence']['segments'] = [dict(id='one', source_path=str(movie), **times)]
    desk = Desk(data, tmp_path / 'film.2byteproj', rust=True)
    try:
        desk.push(lambda project: clip_edit_command(project, 'V1', 'trim', clip_id='one', start=0, end=5000))
        for action, at, chosen in (('ripple_end', 40, ''), ('split', 44000, ''), ('ripple_start', 5030, 'V1')):
            push_playhead_edit(desk.stack, desk.project, action, at, page=desk.page, target_track_id=chosen)
            desk.save()
        desk.stack.undo()
        desk.save()
        desk.reopen()
    finally:
        desk.close()
