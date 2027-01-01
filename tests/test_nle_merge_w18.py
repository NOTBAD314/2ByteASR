"""Round trip through actual exchange serializers and W14 native edit samples."""
from copy import deepcopy
import json

import pytest

from tests.test_nle_exchange_w14 import FORMATS, _edit, example
from twobyteasr.exports.nle_exchange import dumps_nle
from twobyteasr.projects.nle_import import merge_nle
from twobyteasr.projects.semantic_merge import Manual, payload
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project
from twobyteasr.subtitle_rules import subtitle_translation as tr
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.mark.parametrize("fmt", FORMATS)
def test_external_cut_and_internal_translation_style_same_word_conflict(tmp_path, fmt):
    base = example()
    original = dumps_nle(base, fmt)
    current = SubtitleProject.from_dict(payload(base))
    current.styles[0].bold = True
    current.cues[0].text = "校对员的原文"
    current.cues[0].appearance_override = {"font_size": 87}
    tr.set_manual(current, "one", "Keep the new translation", target="en")
    tr.set_manual(current, "two", "", target="en")
    current.video_tracks[0].clips[0].transform.opacity = .7
    before = payload(current)
    incoming = tmp_path / f"edited.{fmt}"
    incoming.write_bytes(_edit(original, fmt))
    plan = merge_nle(base, current, incoming, exported=original)
    conflict, = plan.conflicts
    assert conflict.cue_id == 'one' and conflict.field == 'text'
    assert conflict.ours == '校对员的原文' and conflict.theirs == '剪辑师已修改'
    result = plan.resolve({conflict.key: Manual('最终原文')})
    assert payload(current) == before
    got = load_project(save_project(result, tmp_path / "accepted.2byteproj"))
    assert got.styles[0].bold and got.cues[0].appearance_override["font_size"] == 87
    assert got.cues[0].appearance_override["text_alignment"]["text"] == '最终原文'
    assert got.studio_state['manual_caption_text']['one'] == '最终原文'
    assert [s.id for s in sequence_of(got).segments] == ["c1", "c3"]
    assert [c.id for c in got.video_tracks[0].clips] == ["c1", "c3"]
    assert got.video_tracks[0].clips[0].transform.opacity == .7
    assert got.cues[0].text == '最终原文'
    assert tr.records_of(got)["one"]["text"] == "Keep the new translation"
    assert tr.records_of(got)["two"]["cleared"] and tr.records_of(got)["end"]["cleared"]
    assert got.asr_evidence == current.asr_evidence


@pytest.mark.parametrize("fmt", FORMATS)
def test_noop_exchange_cannot_clear_studio_fields(fmt):
    base = example()
    current = SubtitleProject.from_dict(payload(base))
    current.cues[0].text = '新原文'
    current.styles[0].italic = True
    tr.set_manual(current, 'one', '', target='en')
    got = merge_nle(base, current, dumps_nle(base, fmt)).resolve()
    assert payload(got) == payload(current)


def test_missing_identity_and_replaced_media_stop_merge():
    base = example()
    current = SubtitleProject.from_dict(payload(base))
    exported = json.loads(dumps_nle(base, 'otio'))
    for problem in ('identity', 'asset'):
        bad = deepcopy(exported)
        clip = bad['tracks']['children'][0]['children'][0]
        if problem == 'identity':
            clip['metadata'] = {}
        else:
            clip['media_references']['DEFAULT_MEDIA']['target_url'] = 'file:///D:/another.mp4'
        with pytest.raises(ValueError):
            merge_nle(base, current, json.dumps(bad).encode())


def test_deleting_external_translation_keeps_explicit_manual_clear():
    base = example()
    current = SubtitleProject.from_dict(payload(base))
    doc = json.loads(dumps_nle(base, 'otio'))
    layer = next(t for t in doc['tracks']['children'] if t['name'].startswith('译文'))
    first = layer['children'][0]
    first['OTIO_SCHEMA'] = 'Gap.1'
    first.pop('media_references')
    edited = json.dumps(doc).encode()
    p = merge_nle(base, current, edited).resolve()
    assert tr.records_of(p)['one']['cleared']
    assert 'one' not in p.generation_metadata['translations']
    assert p.cues[0].text == base.cues[0].text

@pytest.mark.parametrize('fmt', FORMATS)
def test_unrelated_rows_or_whole_omitted_layer_need_explicit_review(fmt):
    from twobyteasr.projects.nle_import import NleLayerRemoval
    p = example()
    q = SubtitleProject.from_dict(payload(p))
    for cue in q.cues:
        cue.id = 'foreign-' + cue.id
    q.generation_metadata.pop('translations', None)
    q.generation_metadata.pop('translation_records', None)
    with pytest.raises(ValueError):
        merge_nle(p, p, dumps_nle(q, fmt), exported=dumps_nle(p, fmt))
    q.cues.clear()
    with pytest.raises(NleLayerRemoval):
        merge_nle(p, p, dumps_nle(q, fmt))
    assert not merge_nle(p, p, dumps_nle(q, fmt), allow_layer_removal=True).resolve().cues

def test_dependent_ripple_is_decided_with_clip_and_source_segments():
    base = example()
    ours = SubtitleProject.from_dict(payload(base))
    ours.video_tracks[0].clips[1].transform.opacity = .4
    ours.video_tracks[0].clips[-1].transform.scale_x = .75
    ours.cues[1].text = '另一处改字'
    plan = merge_nle(base, ours, _edit(dumps_nle(base, 'otio'), 'otio'))
    item, = plan.conflicts
    for choice, ids in (('ours', ['c1', 'c2', 'c3']), ('theirs', ['c1', 'c3'])):
        merged = plan.resolve({item.key: choice})
        track = merged.video_tracks[0]
        assert [r.id for r in track.clips] == [s.id for s in sequence_of(merged).segments] == ids
        assert track.clips[-1].transform.scale_x == .75
        assert all(a.timeline_out_ms <= b.timeline_in_ms for a, b in zip(track.clips, track.clips[1:]))
        assert merged.cues[1].text == '另一处改字'
        assert merged.cues[0].text == '剪辑师已修改'


def test_move_between_tracks_preserves_parallel_transform_and_competing_trims():
    from twobyteasr.projects.semantic_merge import three_way_merge
    from twobyteasr.projects.studio_project import VideoTrack
    b = example()
    o, t = (SubtitleProject.from_dict(payload(b)) for _ in range(2))
    moved = t.video_tracks[1].clips.pop()
    o.video_tracks[1].clips[1].transform.opacity = .4
    t.video_tracks.append(VideoTrack('V3', 'third', [moved], z_index=2))
    merged = three_way_merge(b, o, t).resolve()
    assert [clip.id for lane in merged.video_tracks for clip in lane.clips].count('b2') == 1
    assert merged.video_tracks[-1].clips[0].transform.opacity == .4
    c, d = (side.video_tracks[1].clips[0] for side in (o, t))
    c.source_in_ms += 670
    c.timeline_in_ms += 670
    d.source_out_ms -= 560
    d.timeline_out_ms -= 560
    plan = three_way_merge(b, o, t)
    conflict, = plan.conflicts
    for choice in ('ours', 'theirs'):
        taken = plan.resolve({conflict.key: choice})
        assert all(c.source_in_ms < c.source_out_ms for lane in taken.video_tracks for c in lane.clips)


def test_original_audio_time_uses_rate_and_source_start():
    from twobyteasr.projects.semantic_merge import three_way_merge
    b = example()
    o, t = (SubtitleProject.from_dict(payload(b)) for _ in range(2))
    o.cues[2].text, t.cues[2].text = 'one', 'two'
    item, = three_way_merge(b, o, t).conflicts
    assert (item.start_ms, item.end_ms, item.source_path) == (2002, 6006, b.media.path)
