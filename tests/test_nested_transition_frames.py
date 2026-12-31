"""A transition window already carries the containing lane's ID."""
from twobyteasr.exports import effect_frames, nested_render
from twobyteasr.timeline import nested_sequences, studio_media_pool as pool, studio_transitions
from .test_nested_instances import renderer, scene


def test_internal_seam_enters_frame_plan_once_with_both_envelopes(tmp_path, monkeypatch):
    project, ids = scene(tmp_path)
    lane = project.video_tracks[1]
    right = pool.add_video_clip(project, lane.id, lane.clips[0].asset_id, timeline_in_ms=2200,
                                source_in_ms=400, source_out_ms=1400, audio_enabled=False)
    seam = studio_transitions.set_transition(project, 'video', lane.id, ids[0], right.id, duration_ms=160)
    command, info = nested_sequences.nest_command(project, [*ids, right.id], render=renderer(tmp_path))
    command.redo()
    record = nested_sequences.record_of(project, info['sequence_id'])
    graph = nested_render.nest_graph(project, record)
    plans = []

    def collect(plan, *_args):
        plans.append(plan)
        yield 'one', None

    monkeypatch.setattr(effect_frames, 'keyed_frames', collect)
    assert list(nested_render._frames(graph, 1, None)) == ['one']
    layers = {c['id']: c for c in plans[0]['clips']}
    for uid in (ids[0], right.id):
        assert layers[uid]['track_id'] == lane.id
        assert len(layers[uid]['envelopes']) == 1
    assert record['clip_transitions'][0]['id'] == seam['id']
