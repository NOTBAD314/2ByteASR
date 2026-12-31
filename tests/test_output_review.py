"""Independent, hand-counted half-open film times. No input from a user project."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import os

import pytest

from twobyteasr.exports.output_collection import Collection
from twobyteasr.projects.studio_project import (
    AudioClip, AudioTrack, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
)
from twobyteasr.exports import output_review as review


# Frozen before writing the mapper. These are film times, not computed projections.
FILMS = [{"name": "A", "before": [[100000,115000],[150000,165000],[500000,515000]],
     "after": [[100000,115400],[150400,165000],[500000,515000]],
     "raw": [["字幕",3500,4500],["剪点",15000,15400],["字幕",22000,23000],["字幕",35000,36000],["音效",35500,38000],["字幕",43000,44000]],
     "windows": [[2000,6000],[13500,16900],[20500,24500],[33500,39500],[41500,45000]]},
    {"name": "B", "before": [[500000,520000],[100000,110000],[500000,510000]],
     "after": [[500000,519700],[99700,110000],[500000,510000]],
     "raw": [["字幕",5000,6000],["音效",5500,8000],["字幕",13000,14000],["剪点",19700,20000],["字幕",23500,24500],["字幕",35000,36000],["音效",35500,38000]],
     "windows": [[3500,9500],[11500,15500],[18200,21500],[22000,26000],[33500,39500]]},
    {"name": "C", "before": [[10000000,10030000],[10060000,10090000]],
     "after": [[10000000,10030700],[10060700,10090000]],
     "raw": [["剪点",30000,30700],["字幕",40000,41500]],
     "windows": [[28500,32200],[38500,43000]]}]
CUES = [[103500,104500],[157000,158000],[505000,506000],[513000,514000],[10070000,10071500]]
MUSIC = (505500, 508000)


def recording(tmp_path, *, count=1):
    path = tmp_path / "synthetic.raw"
    path.write_bytes(b"synthetic-source-1")
    project = SubtitleProject(
        StudioMedia(str(path), duration_ms=10_800_000, width=640, height=360),
        speakers=[StudioSpeaker("S00", "Narrator")],
        cues=[StudioCue(f"line{i}", a, b, f"old{i}") for i, (a, b) in enumerate(CUES)]
        + [StudioCue(f"other{i}", 2000000+i*1800, 2001000+i*1800, "Unrelated")
           for i in range(count)])
    project.validate()
    asset = project.video_tracks[0].clips[0].asset_id
    bgm = AudioClip("music", asset, 0, 2500, *MUSIC, gain_db=-9)
    project.audio_tracks.append(AudioTrack("music-lane", "Music", [bgm]))
    project.validate()
    return project


def make_book(tmp_path, p):
    book = Collection(p, tmp_path / "three.outputs.json", follow_revision=True)
    for film in FILMS:
        book.add(film["name"], initial=film["before"][0], more=film["before"][1:])
    return book


def adjust(book, key, ranges):
    book.switch(key)
    book.edit(start=ranges[0][0], end=ranges[0][1], more=ranges[1:])


def publish(book, key, folder, token="1"):
    """A synthetic receipt at the boundary, never claimed to be a decoded movie."""
    target = folder / (key + "-" + token) / "film.mp4"
    target.parent.mkdir()
    target.write_bytes(b"synthetic film" + key.encode() + token.encode())
    view = review.capture(book, key)
    proof = review.published(book, key, target, token, "sha256:" + "f"*64, view)
    book._record(key, "done", [], job_id=token, target=str(target), output=str(target),
                 review=proof, review_marks={})
    return target


def spans(plan):
    return [(w.start, w.end) for w in plan.windows]


def test_three_films_hand_oracle(tmp_path):
    p = recording(tmp_path, count=3000)
    book = make_book(tmp_path, p)
    for key in book.ids:
        publish(book, key, tmp_path)
    before = {key: book.review_plan(key) for key in book.ids}
    assert all(plan.trusted and plan.windows == () for plan in before.values())
    for cue in p.cues:
        if cue.id.startswith("line"):
            cue.text += "-edited"
    p.audio_tracks[-1].clips[0].gain_db = -4
    book = Collection(p, book.path, follow_revision=True)
    facts = []
    for spec, key in zip(FILMS, book.ids):
        adjust(book, key, spec["after"])
        plan = book.review_plan(key)
        assert plan.trusted and plan.mode == "project"
        got = sorted([reason.kind, reason.start, reason.end] for w in plan.windows for reason in w.reasons)
        wanted = sorted(spec["raw"])
        assert got == wanted
        assert spans(plan) == list(map(tuple, spec["windows"]))
        facts.append(dict(film=spec["name"], actual=got, expected=wanted, windows=spans(plan),
                          missed=[x for x in wanted if x not in got],
                          false_positives=[x for x in got if x not in wanted],
                          duration=plan.duration, watch=plan.watch_ms))
    assert sum(row["duration"] for row in facts) == 145000
    assert sum(row["watch"] for row in facts) == 52400
    print(json.dumps(facts, ensure_ascii=False))
    if os.getenv("N13_ROOT"):
        (Path(os.environ["N13_ROOT"]) / "facts.json").write_text(
            json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")


def test_acknowledgement_scopes_reopen_and_delivery(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    a, b, _ = book.ids
    publish(book, a, tmp_path)
    publish(book, b, tmp_path)
    book.switch(a)
    book.correct("line0", "first")
    book.correct("line1", "second")
    plan = book.review_plan(a)
    assert len(plan.windows) == 2
    for window in plan.windows:
        book.review_mark(plan, window.token, True)
    assert len(book.review_plan(a).confirmed) == 2
    assert not book.review_plan(b).confirmed
    assert not book.review_plan(a, "film").confirmed
    book = Collection(p, book.path, follow_revision=True)
    assert len(book.review_plan(a).confirmed) == 2
    book.correct("line1", "third")
    updated = book.review_plan(a)
    assert updated.confirmed == {plan.windows[0].token}
    assert updated.pending == (updated.windows[1],)
    with pytest.raises((ValueError, RuntimeError)):
        book.review_mark(plan, plan.windows[1].token, True)
    book._record(a, "cancelled", [])
    assert book.review_plan(a).confirmed == updated.confirmed
    publish(book, a, tmp_path, "2")
    assert book.review_plan(a).windows == ()
    film = book.review_plan(a, "film")
    assert spans(film) == spans(updated)
    assert not film.confirmed
    book.review_mark(film, film.windows[0].token, True)
    book.correct("line0", "another")
    assert not book.review_plan(a).confirmed
    assert len(book.review_plan(a, "film").confirmed) == 1
    assert len(book.review_plan(a).windows) == 1
    book.review_mark(book.review_plan(a, "film"), film.windows[0].token, False)
    assert not book.review_plan(a, "film").confirmed


@pytest.mark.parametrize("failure", ["absent", "missing", "same-stat", "truncated", "other", "broken"])
def test_unknown_never_green(tmp_path, failure):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    a, b, _ = book.ids
    if failure != "absent":
        path = publish(book, a, tmp_path)
        if failure == "missing":
            path.unlink()
        elif failure == "same-stat":
            s = path.stat()
            path.write_bytes(b"x"*s.st_size)
            os.utime(path, ns=(s.st_atime_ns, s.st_mtime_ns))
        elif failure == "truncated":
            path.write_bytes(b"")
        elif failure == "broken":
            book._data["films"][a]["review"]["view"] = {}
        else:
            publish(book, b, tmp_path)
            book._data["films"][a]["review"] = book._data["films"][b]["review"]
    plan = book.review_plan(a)
    assert not plan.trusted and not plan.confirmed and plan.pending == plan.windows
    assert spans(plan) == [(0, 45000)] and "全量" in plan.notice
    assert not book.review_plan(a, "film").path
    with pytest.raises((ValueError, RuntimeError)):
        book.review_mark(plan, plan.windows[0].token, True)


def test_scope_switch_and_stale_sidecar(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    b = book.active
    publish(book, b, tmp_path)
    next(cue for cue in p.cues if cue.id == "line4").text = "different"
    original = book.path.read_bytes()
    with pytest.raises(ValueError):
        Collection(p, book.path)  # No blanket change to the existing constructor.
    current = Collection(p, book.path, follow_revision=True)
    assert book.path.read_bytes() == original
    plan = current.review_plan(b)
    foreign = deepcopy(p)
    foreign.project_id = "other"
    with pytest.raises(ValueError):
        Collection(foreign, book.path, follow_revision=True)
    book.edit(name="stale")
    with pytest.raises(RuntimeError):
        current.review_mark(plan, plan.windows[0].token, True)
    assert not current.review_plan(b).confirmed


def test_global_style_canvas_and_prior_ripple(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    a = book.ids[0]
    publish(book, a, tmp_path)
    p.styles[0].primary_color = "#23AFEF"
    other = Collection(p, book.path, follow_revision=True)
    assert spans(other.review_plan(a)) == [(0, 45000)]
    assert "样式" in {x.kind for x in other.review_plan(a).windows[0].reasons}
    book.switch(a)
    book.edit(width=360, height=640)
    assert "画幅" in {x.kind for x in book.review_plan(a).windows[0].reasons}
    book.undo()
    adjust(book, a, [[100000, 114000], [150000, 165000], [500000, 515000]])
    plan = book.review_plan(a)
    assert spans(plan) == [(12500, 44000)]
    assert "波纹" in {x.kind for x in plan.windows[0].reasons}


def test_mask_transition_track_move_delete_and_unused(tmp_path):
    from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
    from twobyteasr.timeline.studio_transitions import set_transition
    from twobyteasr.projects.studio_project import VideoClip, VideoTrack
    p = recording(tmp_path)
    asset = p.video_tracks[0].clips[0].asset_id
    p.video_tracks.append(VideoTrack("overlay", "V2", [VideoClip("title", asset, 0, 5000, 155000, 160000)]))
    p.validate()
    book = make_book(tmp_path, p)
    a = book.ids[0]
    publish(book, a, tmp_path)
    c = p.video_tracks[0].clips[0]
    mask = ObjectMask("m", (Key(106000, Shape.box("rect", (.1, .2, .4, .7))),),
                      use="mosaic", start_ms=106000, end_ms=107000)
    c.effects["object_masks"] = [mask.to_dict()]
    set_transition(p, "video", "overlay", right_clip_id="title", edge="in", duration_ms=500)
    p.cues[0].start_ms, p.cues[0].end_ms = 110000, 111000
    p.cues = [q for q in p.cues if q.id != "line3"]
    next(cue for cue in p.cues if cue.id.startswith("other")).text += " outside movie"
    newer = Collection(p, book.path, follow_revision=True)
    found = {(x.kind, x.start, x.end) for w in newer.review_plan(a).windows for x in w.reasons}
    assert found == {("蒙版", 6000, 7000), ("转场", 20000, 20500),
                     ("字幕", 3500, 4500), ("字幕", 10000, 11000), ("字幕", 43000, 44000)}


def test_cancel_and_version_failure(tmp_path, monkeypatch):
    from twobyteasr.projects import version_vault
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    a = book.ids[0]
    publish(book, a, tmp_path)
    book.switch(a)
    book.correct("line0", "edited")
    with pytest.raises(InterruptedError):
        book.review_plan(a, cancelled=lambda: True)
    monkeypatch.setattr(version_vault, "compare", lambda *args: (_ for _ in ()).throw(OSError("worker")))
    failed = book.review_plan(a)
    assert not failed.trusted and spans(failed) == [(0, 45000)]
    monkeypatch.setattr(version_vault, "compare", lambda *args: [])
    assert not book.review_plan(a).trusted


def test_mixed_rate_repeated_source_cue_and_half_open_joins(tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence
    from twobyteasr.exports.output_review_map import pieces
    path = tmp_path / "two.raw"
    path.write_bytes(b"two")
    p = SubtitleProject(StudioMedia(str(path), duration_ms=30000, width=640, height=360),
                        speakers=[StudioSpeaker("S00", "N")], cues=[
                            StudioCue("hit", 3000, 4000, "source"),
                            StudioCue("edge", 6000, 6200, "outside")])
    p.validate()
    seq = EditSequence(source_path=p.media.path, source_duration_ms=30000)
    seq.segments = [
        VideoSegment("fast", p.media.path, 2000, 6000, 0, 2000),
        VideoSegment("slow", p.media.path, 2000, 6000, 2000, 10000),
        VideoSegment("tail", p.media.path, 12000, 20000, 10000, 18000)]
    store_sequence(p, seq)
    sync_primary_video_track_from_sequence(p, seq)
    p.validate()
    book = Collection(p, tmp_path / "two.outputs.json", follow_revision=True)
    k = book.accept_ranges([(0, 10000), (0, 2000)])
    publish(book, k, tmp_path)
    p.cues[0].text = "changed"
    p.cues[1].text = "excluded"
    book = Collection(p, book.path, follow_revision=True)
    plan = book.review_plan(k)
    assert plan.trusted
    assert [(r.kind, r.start, r.end) for w in plan.windows for r in w.reasons] == [
        ("字幕", 500, 1000), ("字幕", 4000, 6000), ("字幕", 10500, 11000)]
    assert list(pieces(plan.cuts, 9250, 11250)) == [(9250, 10000), (0, 1250)]
    assert list(pieces(plan.cuts, 10000, 11000)) == [(0, 1000)]


def test_release_only_from_matching_queue_snapshot(tmp_path):
    from threading import Event
    from types import SimpleNamespace
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue, RenderSnapshot
    from twobyteasr.exports.studio_render import RenderJob
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    key = book.active
    target = tmp_path / (key + "-test") / "film.mp4"
    target.parent.mkdir()
    release, completed = Event(), Event()
    def runner(_ff, job, **_):
        assert release.wait(5)
        Path(job.output_path).write_bytes(b"synthetic")
    queue = StudioRenderQueue("ffmpeg", store=RenderQueueStore(tmp_path / "queue.json"), runner=runner)
    delivery = SimpleNamespace(queue=queue, project_path=str(tmp_path / "source.2byteproj"))
    try:
        data = dict(project_id=p.project_id, cues=[])
        snap = RenderSnapshot(data)
        context = dict(output_collection_id=key, project_path=delivery.project_path,
                       project_revision="sha256:" + sha256(snap.encoded).hexdigest())
        job = RenderJob(p.media.path, "", str(target), export_context=context, export_project_data=data)
        job._render_snapshot = snap
        review.freeze_review(book, key, job)
        job_id = queue.enqueue_id(job, on_success=lambda: completed.set())
        book._record(key, "running", [], job_id=job_id)
        assert queue.completed_output_snapshot(job_id) is None
        release.set()
        assert completed.wait(5), queue.summaries()
        proof = review.delivery_proof(book, key, delivery, target)
        assert proof["revision"] == context["project_revision"]
        assert proof["job"] == job_id
        assert review.delivery_proof(book, key, delivery, target.with_suffix(".mov")) is None
        book._record(key, "failed", [])
        book.edit(size=95)
        book._record(key, "running", [], job_id=job_id)
        assert review.delivery_proof(book, key, delivery, target) is None
    finally:
        release.set()
        queue.stop(cancel_current=True)


def test_unrelated_project_edit_and_muted_audio_do_not_pollute(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    key = book.ids[0]
    book.switch(key)
    book.edit(audio=False)
    publish(book, key, tmp_path)
    p.audio_tracks[-1].clips[0].gain_db += 2
    p.studio_state["playhead_ms"] = 507123
    next(c for c in p.cues if c.id == "line4").text = "other movie"
    updated = Collection(p, book.path, follow_revision=True)
    result = updated.review_plan(key)
    assert result.trusted and not result.windows


def test_upstream_ripple_covers_later_takes_not_untouched_prefix(tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    a = book.ids[0]
    publish(book, a, tmp_path)
    # Delete [125 s, 127 s) in the gap between takes, before two disjoint later references.
    seq = EditSequence(source_path=p.media.path, source_duration_ms=p.media.duration_ms)
    seq.segments = [VideoSegment("head", p.media.path, 0, 125000, 0, 125000),
                    VideoSegment("tail", p.media.path, 127000, p.media.duration_ms, 125000, p.media.duration_ms-2000)]
    store_sequence(p, seq)
    sync_primary_video_track_from_sequence(p, seq)
    newer = Collection(p, book.path, follow_revision=True)
    result = newer.review_plan(a)
    assert result.trusted and spans(result) == [(13500, 45000)], result.windows
    assert any(r.kind == "波纹" for w in result.windows for r in w.reasons)


def test_disabled_film_proof_and_job_state_independent(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    k = book.active
    output = publish(book, k, tmp_path)
    book.correct("line4", "new cue")
    prev = book.review_plan(k)
    assert prev.path == str(output)
    book._record(k, "cancelled", [], output="", job_id="different")
    again = Collection(p, book.path, follow_revision=True)
    assert again.review_plan(k).windows == prev.windows
    assert again.review_plan(k, "film").path == str(output)
    output.write_bytes(b"new bytes")
    with pytest.raises(ValueError):
        again.review_mark(prev, prev.windows[0].token, True)
    assert not again.review_plan(k).trusted


def test_deleted_corrected_cue_is_reviewed_without_reviving_manual_text(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    k = book.active
    book.correct("line4", "approved")
    publish(book, k, tmp_path)
    p.cues = [c for c in p.cues if c.id != "line4"]
    newer = Collection(p, book.path, follow_revision=True)
    plan = newer.review_plan(k)
    assert plan.trusted and spans(plan) == [(38500, 43000)]
    assert plan.windows[0].reasons[0].detail == "已移除"
    assert newer.settings(k)["corrections"]["line4"] == "approved"
    assert all(c.text != "approved" for c in newer.project(k).cues)
    with pytest.raises(ValueError):
        newer.correct("line4", "not approved")


def test_overlapping_new_edit_cancels_only_the_joined_window(tmp_path):
    p = recording(tmp_path)
    book = make_book(tmp_path, p)
    a = book.ids[0]
    book.switch(a)
    publish(book, a, tmp_path)
    book.correct("line0", "changed outside music")
    book.correct("line2", "changed under music")
    initial = book.review_plan(a)
    for w in initial.windows:
        book.review_mark(initial, w.token, True)
    p.audio_tracks[-1].clips[0].gain_db = -3
    newer = Collection(p, book.path, follow_revision=True)
    result = newer.review_plan(a)
    assert result.trusted and result.confirmed == {initial.windows[0].token}
    assert len(result.pending) == 1 and {r.kind for r in result.pending[0].reasons} == {"字幕", "音效"}


def test_single_cue_appearance_is_not_a_text_edit(tmp_path):
    p = recording(tmp_path)
    b = make_book(tmp_path, p)
    k = b.ids[0]
    publish(b, k, tmp_path)
    p.cues[0].appearance_override = {"primary_color": "#F3AE00"}
    current = Collection(p, b.path, follow_revision=True)
    plan = current.review_plan(k)
    assert plan.trusted
    assert [(r.kind, r.start, r.end) for w in plan.windows for r in w.reasons] == [("样式", 3500, 4500)]
