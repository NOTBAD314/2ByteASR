"""Long stretches without a caption, the locked track, and the ways to cut one (2026-12-23).

The user's film: over an hour, 23 places found, not one of them the 20 seconds of music at 33:32, and nothing
could be applied. Sound here is made up (chords with a beat, a sung line, room noise, laughter-like bursts) except
the sentence, which is the spoken sample the program ships with."""
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import cut_list as cuts, cut_stretches as long_ones, studio_speech_cut
from twobyteasr.studio.ai_rough_cut import plan_project_rough_cut
from twobyteasr.studio.rough_cut_timeline import INTERVALS

RATE = 16000
SPOKEN = Path(__file__).parents[1] / "assets/diagnostics/speech_en.wav"


def spoken(seconds, gain=1.0):
    with wave.open(str(SPOKEN)) as f:
        rate = f.getframerate()
        x = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("float32") / 32768
        x = x[:len(x) // f.getnchannels() * f.getnchannels()].reshape(-1, f.getnchannels()).mean(axis=1)
    x = np.interp(np.arange(0, len(x), rate / RATE), np.arange(len(x)), x)
    x = x[np.flatnonzero(np.abs(x) > .02)[0]:np.flatnonzero(np.abs(x) > .02)[-1]]
    return (np.resize(x, seconds * RATE) * gain / np.sqrt(np.mean(x ** 2)) * .12).astype("float32")


def notes(seconds, freqs=((262, 330, 392), (220, 262, 330), (175, 220, 262), (196, 247, 294)), beat=True):
    t = np.arange(seconds * RATE) / RATE
    x = np.zeros(len(t))
    for bar in range(seconds):
        here = slice(bar * RATE, (bar + 1) * RATE)
        for f in freqs[bar // 2 % len(freqs)]:
            x[here] += np.sin(2 * np.pi * f * t[here]) + .3 * np.sin(4 * np.pi * f * t[here])
    if beat:
        x *= .75 + .25 * np.exp(-6 * (t * 2 % 1))
    return (x / np.sqrt(np.mean(x ** 2)) * .03).astype("float32")


def sung(seconds):
    t = np.arange(seconds * RATE) / RATE
    tone = np.repeat([220, 247, 262, 330, 294, 262], RATE)
    f = np.resize(tone, len(t)) * (1 + .004 * np.sin(2 * np.pi * 5.5 * t))
    phase = 2 * np.pi * np.cumsum(f) / RATE
    x = sum(np.sin(k * phase) / k for k in (1, 2, 3))
    return notes(seconds) * .6 + (x / np.sqrt(np.mean(x ** 2)) * .025).astype("float32")


def room(seconds):
    return np.random.default_rng(3).normal(0, .006, seconds * RATE).astype("float32")


def laughing(seconds):
    x = notes(seconds)
    burst = np.random.default_rng(5).normal(0, .3, RATE // 4) * np.hanning(RATE // 4)
    voice = np.sin(2 * np.pi * 480 * np.arange(RATE // 4) / RATE) * np.hanning(RATE // 4) * .5
    for at in (8.0, 8.4, 8.8):
        i = int(at * RATE)
        x[i:i + RATE // 4] += (burst * .3 + voice).astype("float32")
    return x


# A line of four seconds, then a stretch without a caption, over and over.
SCENES = (("tune", notes, 16), ("sung", sung, 21), ("room", room, 14), ("laugh", laughing, 18),
          ("missed", spoken, 12), ("over", lambda n: spoken(n) + notes(n), 12))


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    path = tmp_path_factory.mktemp("film") / "timeline.wav"
    parts, cues, spans, at = [], [], {}, 0
    for i, (name, make, length) in enumerate(SCENES):
        parts += [spoken(4), make(length)]
        cues.append(StudioCue(f"c{i}", at * 1000, (at + 4) * 1000, f"第{i}句正常的讲解内容"))
        spans[name] = ((at + 4) * 1000, (at + 4 + length) * 1000)
        at += 4 + length
    parts.append(spoken(4))
    cues.append(StudioCue("end", at * 1000, (at + 4) * 1000, "最后一句也正常"))
    x = np.concatenate(parts)
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    # What the voice check gets wrong: the sung line is a voice to it, and one missed sentence is none.
    voices = [(c.start_ms, c.end_ms) for c in cues] + [spans["sung"], spans["over"]]
    return SimpleNamespace(path=path, cues=cues, spans=spans, voices=sorted(voices), duration=(at + 4) * 1000)


def looked(film, level="even", voices=True, **more):
    found = long_ones.find(film.cues, film.voices if voices else None, film.duration, film.path,
                           [(0, film.duration)], level=level, **more)
    names = {span: name for name, span in film.spans.items()}
    return {names[s["start_ms"], s["end_ms"]]: s for s in found}


def test_music_is_offered_and_talk_or_laughter_is_never_ticked(film):
    even = looked(film)
    assert (even["tune"]["kind"], even["tune"]["ticked"]) == ("music", True)
    # The voice check alone neither hides the sung stretch nor is it overruled in silence: offered, not ticked.
    assert (even["sung"]["kind"], even["sung"]["ticked"]) == ("music", False)
    assert (even["room"]["kind"], even["room"]["ticked"]) == ("empty", True)
    assert (even["laugh"]["kind"], even["laugh"]["ticked"]) == ("ask", False)
    # Nobody recognised these two; one of them the voice check did not hear either.
    assert even["missed"]["talk"] and even["over"]["talk"]
    a, b = film.spans["tune"]
    assert even["tune"]["cuts"] == [[a + 1200, b - 1200]]
    laugh = film.spans["laugh"][0] + 8000
    assert all(end <= laugh or start >= laugh + 1000 for start, end in even["laugh"]["cuts"])


def test_the_three_strengths_decide_differently(film):
    less, even, more = (looked(film, level) for level in ("less", "even", "more"))
    assert not less["laugh"]["kind"] and even["laugh"]["kind"] == more["laugh"]["kind"] == "ask"
    # The voice check against everything else is a disagreement, and that waits for a person at every strength: being
    # quieter than the streamer proves nothing (until 12-23 多剪点 ticked it for that). A separated voice that sounds
    # in the lines around it and is quiet here does; one that is empty there as well proves nothing either.
    assert [found["sung"].get("ticked") for found in (less, even, more)] == [False, False, False]
    assert [looked(film, level, stem=separated(film))["sung"].get("ticked") for level in ("less", "even", "more")] == [False, False, True]
    sizes = [sum(b - a for a, b in found["tune"]["cuts"]) for found in (less, even, more)]
    assert sizes[0] < sizes[1] < sizes[2]
    assert not any(found[name].get("ticked") for found in (less, even, more) for name in ("laugh", "missed", "over"))


def test_no_voice_check_a_separated_voice_and_a_jumping_picture(film):
    without = looked(film, voices=False)
    assert without["tune"]["kind"] == without["sung"]["kind"] == "music" and without["missed"]["talk"]
    a, _b = film.spans["tune"]
    stem = lambda lo, hi, check: np.full((hi - lo) // 1000, 1. if lo == a else 0.)
    assert looked(film, stem=stem)["tune"]["talk"]              # somebody is there, quietly
    seen = looked(film, picture=lambda lo, hi, check: lo > a and lo < a + 5000)
    assert not seen["tune"]["ticked"] and seen["room"]["ticked"]


def separated(film, heard=lambda at: True):
    """The separated voice: it sounds in every line for which ``heard`` holds, and nowhere else."""
    def levels(lo, hi, check):
        return np.array([1. if any(c.start_ms <= at < c.end_ms and heard(at) for c in film.cues) else 0.
                         for at in range(lo, hi - 999, 1000)])
    return levels


def test_an_empty_separated_voice_is_no_proof_that_nobody_talks(film):
    """12-23: a separation that failed leaves a track with nothing in it. It ticked the sung tune at 多剪点, and it hid
    a sentence nobody had recognised: that one was cut unasked at 刚刚好 and 多剪点."""
    empty = lambda lo, hi, check: np.zeros((hi - lo) // 1000)
    for level in ("less", "even", "more"):
        alone, found = looked(film, level), looked(film, level, stem=empty)
        for name in film.spans:                             # it counts as much as none at all
            assert (found[name]["kind"], found[name].get("ticked")) == (alone[name]["kind"], alone[name].get("ticked")), name
        for name in ("tune", "room"):                       # ticked for what the others hear, and the row says so
            assert found[name]["why"] == "没听到人，人声轨是空的" and "人声轨" not in alone[name]["why"]
        assert found["missed"]["talk"] and not found["sung"].get("ticked")
    assert found["sung"]["stem"] == "empty" and "人声轨前后也是空的" in found["sung"]["why"]
    assert cuts.safety.limit(dict(stretch=found["sung"])) == cuts.safety.CONFIRM
    # Nothing read here (the track is shorter, the file does not open, no time left): said, and proves nothing.
    missing = looked(film, "more", stem=lambda lo, hi, check: None)
    assert missing["tune"]["why"] == missing["room"]["why"] == "没听到人，没读到人声轨"
    unread = missing["sung"]
    assert not unread["ticked"] and unread["stem"] == "unread" and "没有读到人声轨" in unread["why"]
    # It stopped half way: the lines after the stretch are missing from it.
    a = film.spans["sung"][0]
    broken = looked(film, "more", stem=separated(film, lambda at: at < a))["sung"]
    assert not broken["ticked"] and broken["stem"] == "empty"
    # One that works still says so, and what it hears in a tune stays: a chuckle, a word under the breath.
    works = looked(film, "more", stem=separated(film))
    assert works["sung"]["ticked"] and works["sung"]["stem"] == "quiet" and works["tune"]["ticked"] and works["room"]["ticked"]
    assert (works["tune"]["why"], works["room"]["why"]) == ("只有配乐，没人说话", "只有环境声，没人说话")
    at = a + 9000
    chuckle = lambda lo, hi, check: np.where(np.arange(lo, hi - 999, 1000) == at, .4, separated(film)(lo, hi, check))
    pieces = looked(film, "more", stem=chuckle)["sung"]["cuts"]
    assert pieces and all(y <= at - 500 or x >= at + 1500 for x, y in pieces)


def test_a_voice_that_the_lines_beside_it_do_not_vouch_for_is_kept(film):
    """2026-12-23: what one ear did hear was thrown away with the doubt about that ear."""
    a, b = film.spans["room"]
    word = [(a + 6000, a + 6900)]                           # the only voice it hears in the whole film
    room = cut_sound_of(film, a, b)
    for level in ("less", "even", "more"):
        found = long_ones.judge(a, b, *room, voices=word, deaf=True, near_db=-20, level=level)
        assert all(y <= word[0][0] or x >= word[0][1] for x, y in found["cuts"]), level
    # One word is no proof that it hears: a sentence it missed further on, which the sound itself tells, stays as well.
    talk = np.zeros((b - a) // 1000)
    talk[10:12] = .9
    for level in ("even", "more"):
        found = long_ones.judge(a, b, *room, voices=word, deaf=True, near_db=-20, level=level, talk=talk)
        assert all(y <= a + 10000 or x >= a + 12000 for x, y in found.get("cuts", ())), level
    alone = long_ones.judge(a, a + 4000, *cut_sound_of(film, a, a + 4000), voices=[], deaf=True, near_db=-20, level="more",
                            talk=np.array([0, 0, .6, 0]))
    assert alone.get("doubtful") or not alone.get("ticked")
    # Four seconds of a tune with a chuckle in the separated voice: too short to cut around it, and no plain pause either.
    a, b = film.spans["tune"][0], film.spans["tune"][0] + 4000
    short = long_ones.judge(a, b, *cut_sound_of(film, a, b), voices=[], stem=np.array([0, .4, 0, 0]), works=True, level="more")
    assert not short["kind"] and short["doubtful"]
    # The track has a voice in every line, but lies in pieces there and could not be read: it is not called empty.
    lines = [(c.start_ms, c.end_ms) for c in film.cues]
    split = looked(film, "more", stem=lambda lo, hi, check: None if any(lo < y and x < hi for x, y in lines) else np.zeros((hi - lo) // 1000))
    assert split["tune"]["ticked"] and split["tune"]["why"] == "没听到人，没读到人声轨" and split["sung"]["stem"] == "unread"


def cut_sound_of(film, a, b):
    with wave.open(str(film.path), "rb") as stream:
        return long_ones.cut_sound.read(stream, a, b, lambda: None)


def test_a_voice_check_that_hears_no_line_proves_nothing(film):
    """No voice in the whole film, with lines all over it: the check did not work. That is no empty film."""
    for level in ("less", "even", "more"):
        found = long_ones.find(film.cues, [], film.duration, film.path, [(0, film.duration)], level=level)
        assert found and not any(s.get("ticked") for s in found)
    tune = next(s for s in found if s["start_ms"] == film.spans["tune"][0])
    assert tune["kind"] == "music" and "人声检测" in tune["why"]
    assert cuts.safety.limit(dict(stretch=tune)) == cuts.safety.CONFIRM


def test_silence_in_a_film_whose_lines_are_silent_too_proves_nothing(silent, tmp_path):
    """The track is muted or was not read: then the stretch is as silent as everything else."""
    path = tmp_path / "mute.wav"
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes(bytes(2 * RATE * 25))
    for voices in (silent.voices, None, []):
        found, = long_ones.find(silent.cues, voices, 25000, path, [(0, 25000)])
        assert not found["ticked"] and "字幕那里也没有声音" in found["why"]
        assert cuts.safety.limit(dict(stretch=found)) == cuts.safety.CONFIRM
    assert silent.pauses(voices=[])["stretches"][0]["ticked"]       # real silence needs no voice check


def test_looking_can_be_stopped(film):
    def stop():
        raise RuntimeError("stopped")
    with pytest.raises(RuntimeError, match="stopped"):
        looked(film, check=stop)


def film_project(film):
    project = SubtitleProject(StudioMedia("film.mp4", duration_ms=film.duration), cues=[
        StudioCue(c.id, c.start_ms, c.end_ms, c.text) for c in film.cues])
    project.validate()
    return project


def listen_to(film, monkeypatch, tmp_path):
    """The real pass over the edited programme, without FFmpeg."""
    monkeypatch.setattr(studio_speech_cut, "_render_audio", lambda *a: film.path)
    monkeypatch.setattr("twobyteasr.playback.audio_graph.capture_audio_graph",
                        lambda project: dict(segments=[dict(audio_track_id="A1")]))
    monkeypatch.setattr("twobyteasr.recognition.recognition_input._graph_sources", lambda graph: [])
    return lambda project, _work, **options: studio_speech_cut.analyze_speech_pauses(project, tmp_path / "work", **options)


def test_a_locked_film_still_shows_what_is_worth_cutting(film, monkeypatch, tmp_path):
    """With the main track locked every pause and every long stretch was thrown away."""
    project = film_project(film)
    for lane in (*project.video_tracks, *project.audio_tracks):
        lane.locked = True
    wanted = cuts.Wanted(kinds=frozenset({"pause"}), mode="silence")
    found = cuts.search(cuts.capture(project, wanted), project, wanted, "work", sound_options=dict(locked_auditions=True),
                        listen=listen_to(film, monkeypatch, tmp_path))
    cuts.take_in(project, found.result, wanted)
    rows = {(row.start_ms, row.end_ms): row for row in cuts.rows_of(project)}
    assert rows[film.spans["tune"]].kind == "music" and rows[film.spans["sung"]].kind == "music"
    assert film.spans["missed"] not in rows
    assert all(lane.locked for lane in (*project.video_tracks, *project.audio_tracks))


def sound(film, level="even"):
    return dict(mode="smart", duration_ms=film.duration, voices=[list(v) for v in film.voices], candidates=[
        dict(start_ms=film.spans["room"][0] + 200, end_ms=film.spans["room"][1] - 200, pause_ms=14000, review=True,
             audio_type="混合声音未知", reason="没有持续人声")],
        stretches=list(looked(film, level).values()))


def searched(film, level="even"):
    project = film_project(film)
    wanted = cuts.Wanted(kinds=frozenset({"pause"}), level=level)
    found = cuts.search(cuts.capture(project, wanted), project, wanted, "work", listen=lambda *a, **k: sound(film, level))
    cuts.take_in(project, found.result, wanted)
    return project


def test_one_row_per_stretch_and_the_plan_cuts_just_that(film):
    project = searched(film)
    rows = cuts.rows_of(project)
    assert [(r.kind, r.cut, r.unsure) for r in rows] == [
        ("music", True, False), ("music", False, False), ("empty", True, False), ("ask", False, True)]
    a, b = film.spans["tune"]
    plan = plan_project_rough_cut(project)
    assert plan.cut_ranges[0] == (a + 1200, b - 1200) and len(plan.cut_ranges) == 2
    # A whole kind at once leaves out the one where the voice check disagrees (until 12-23 it was ticked along).
    cuts.set_kind(project, "music", True)
    assert plan_project_rough_cut(project).cut_ranges == plan.cut_ranges
    cuts.decide(project, dict.fromkeys(rows[1].members, True))
    a, b = film.spans["sung"]
    assert (a + 1200, b - 1200) in plan_project_rough_cut(project).cut_ranges
    json.dumps(project.studio_state[INTERVALS])


def test_a_stretch_can_be_cut_four_ways(film):
    project = searched(film)
    key, (a, b) = cuts.rows_of(project)[1].key, film.spans["sung"]
    for shape, seconds, left in (("whole", None, 300), ("ends", None, 2400), ("middle", None, 8400), ("keep", 5, 5000)):
        cuts.reshape(project, key, shape, seconds)
        row = next(r for r in cuts.rows_of(project) if r.key == key)
        assert row.cut and row.shape == shape and row.left_ms == left
        taken = [span for span in plan_project_rough_cut(project).cut_ranges if a <= span[0] < b]
        assert taken == [(a + left // 2, b - left // 2)]
    cuts.decide(project, {key: False})
    assert not [span for span in plan_project_rough_cut(project).cut_ranges if a <= span[0] < b]
    assert cuts.reshape(project, key, "keep", 60) is False      # longer than it is: nothing changes
    # Asking the AI once more about its sentences leaves the choice made here alone.
    cuts.reshape(project, key, "keep", 4)
    before = [(r.key, r.cut, r.cuts) for r in cuts.rows_of(project)]
    wanted, data = cuts.Wanted(), project.studio_state[INTERVALS]
    found = cuts.search(cuts.capture(project, wanted), None, wanted, "work", retry=data, ask=lambda snapshot, **o:
                        cuts._without_ai(snapshot, wanted, (), False, long_ones.lift(sound(film))))
    cuts.take_in(project, found.result, wanted, again=True)
    assert [(r.key, r.cut, r.cuts) for r in cuts.rows_of(project)] == before


def test_an_introduction_given_twice_waits_for_a_person():
    lines = ["欢迎大家来到今天的直播间", "今天我们要打的是最后一个关卡", "先看一下这个地图的结构", "哈哈哈哈哈哈太好笑了",
             "那么刚才进来的朋友欢迎", "欢迎大家来到今天的直播间啊", "今天我们要打的是最后一个关卡", "哈哈哈哈哈哈太好笑了", "这里先往左边走"]
    cues = [(i * 12000, i * 12000 + 3000, f"c{i}", text, "") for i, text in enumerate(lines)]
    assert long_ones.repeats(cues) == {"c5": 0, "c6": 12000}
    project = SubtitleProject(StudioMedia("talk.mp4", duration_ms=120000), cues=[
        StudioCue(cid, a, b, text) for a, b, cid, text, _s in cues])
    project.validate()
    wanted = cuts.Wanted(kinds=frozenset({"redo"}))
    found = cuts.search(cuts.capture(project, wanted), project, wanted, "work", has_key=False)
    cuts.take_in(project, found.result, wanted)
    assert [(r.kind, r.key, r.cut, r.unsure, r.said_ms) for r in cuts.rows_of(project)] == [
        ("repeat", "c5", False, True, 0), ("repeat", "c6", False, True, 12000)]


# ---------------------------------------------------------------- what an independent review found the same day
@pytest.fixture(scope="module")
def silent(tmp_path_factory):
    """A line, fifteen seconds in which only the breath after it is heard for 120 ms, another line."""
    folder = tmp_path_factory.mktemp("silent")
    x = np.concatenate([spoken(5), np.zeros(15 * RATE, "float32"), spoken(5)])
    x[5 * RATE:5 * RATE + RATE * 120 // 1000] = .01
    with wave.open(str(folder / "timeline.wav"), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    np.repeat(np.abs(x).reshape(-1, RATE // 50).max(axis=1), 2).astype("float32").tofile(folder / "lod0.f32")
    cues = [StudioCue("a", 0, 5000, "第一句正常的讲解内容"), StudioCue("b", 20000, 25000, "第二句也很正常")]
    film = SimpleNamespace(path=folder / "timeline.wav", cues=cues, duration=25000, voices=[(0, 5000), (20000, 25000)])
    level = SimpleNamespace(file="lod0.f32", milliseconds_per_frame=20., frames=25 * 50)
    film.wave = SimpleNamespace(root=folder, metadata=SimpleNamespace(
        source_path="film.mp4", audio_stream=0, incomplete=False, sample_timeline_origin_ms=0., levels=[level]))
    film.pauses = lambda level="even", voices=film.voices: dict(
        mode="smart", duration_ms=25000, voices=film.voices,
        candidates=[dict(start_ms=5200, end_ms=19800, pause_ms=15000, review=False, audio_type="近静音")],
        stretches=long_ones.find(cues, voices, 25000, film.path, [(0, 25000)], level=level))
    return film


def rows_in(film, sound, *, caches=(), markers=(), wanted=cuts.Wanted(kinds=frozenset({"pause"}))):
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
    project = film_project(film)
    sequence_of(project).markers.extend(TimelineMarker(f"m{ms}", ms) for ms in markers)
    snapshot = cuts.capture(project, wanted, caches)
    assert not caches or snapshot.audio and all(clip[-1] is not None for clip in snapshot.audio)     # really read
    found = cuts.search(snapshot, project, wanted, "work", listen=lambda *a, **k: sound)
    cuts.take_in(project, found.result, wanted)
    return project, cuts.rows_of(project)


def test_loaded_waveforms_and_markers_do_not_make_a_long_silence_vanish(silent):
    """The waveform's silence begins 120 ms after the line: two pieces, neither of them the stretch, none listed."""
    for caches in ((), (silent.wave,)):
        project, rows = rows_in(silent, silent.pauses(), caches=caches)
        assert [(r.kind, r.cut, r.start_ms, r.end_ms, r.cuts) for r in rows] == [
            ("empty", True, 5000, 20000, ((5200, 19800),))]
        assert plan_project_rough_cut(project).cut_ranges == [(5200, 19800)]
    # A marker inside: its three seconds stay, both sides go, and the row says just what the plan does.
    project, rows = rows_in(silent, silent.pauses(), caches=(silent.wave,), markers=(12000,))
    assert [(r.kind, r.cut, r.cuts) for r in rows] == [("empty", True, ((5200, 10500), (13500, 19800)))]
    assert plan_project_rough_cut(project).cut_ranges == [(5200, 10500), (13500, 19800)]
    assert cuts.reshape(project, rows[0].key, "whole")
    assert cuts.rows_of(project)[0].cuts == ((5150, 10500), (13500, 19850))


def test_a_stretch_that_matches_nothing_leaves_the_ordinary_pause_in_the_list(silent):
    """Whatever the reason it finds no place (here: the sound says it was another film), the pause is not lost."""
    _project, rows = rows_in(silent, dict(silent.pauses(), duration_ms=1), markers=(12000,))
    assert [(r.kind, r.cut, r.start_ms, r.end_ms) for r in rows] == [("pause", True, 5200, 10500), ("pause", True, 13500, 19800)]


def seconds(level_db, **odd):
    """Twelve seconds as ``cut_sound.read`` tells them, and how much each sounds like talk."""
    rows = np.zeros((12, 7), "float32")
    rows[:, 0] = level_db
    talk = np.zeros(12)
    for at, (db, share) in odd.items():
        rows[int(at[1:]), 0], talk[int(at[1:])] = db, share
    return rows, talk


def test_one_second_of_somebody_calling_out_is_never_cut():
    rows, talk = seconds(-45, s5=(-36, .99))
    for voices, level, ticked in (([(105000, 106000)], "even", True), ([(105000, 106000)], "less", False), (None, "even", True)):
        found = long_ones.judge(100000, 112000, rows, [], voices=voices, near_db=-25., talk=talk, level=level)
        assert found["ticked"] is ticked and found["cuts"]
        assert all(b <= 104500 or a >= 106500 for a, b in found["cuts"])
        assert found["why"] == "中间有一声像在说话，那里不剪"


def test_a_voice_heard_in_the_stretch_is_never_cut_unasked():
    """Faint and far away: nearly silent to the ear of the meter, and still the voice check hears a third of it."""
    rows, talk = seconds(-54, s4=(-48, .2), s5=(-48, .2))
    found = long_ones.judge(100000, 112000, rows, [], voices=[(104000, 108000)], near_db=-25., talk=talk)
    assert not found["ticked"]
    rows, talk = seconds(-45)
    found = long_ones.judge(100000, 112000, rows, [], voices=[(100000, 112000)], near_db=-25., talk=talk + .2, level="more")
    assert not found["ticked"] and found["why"] == "听不准有没有人"


def test_a_short_voice_over_a_tune_is_cut_around():
    """Three seconds of twenty: too little to hold the row back, and never inside what goes."""
    rows = np.zeros((20, 7), "float32")
    rows[:, 0], rows[:, 4], rows[:, 5] = -45, .9, .8
    found = long_ones.judge(100000, 120000, rows, [], voices=[(108000, 111000)], near_db=-25., talk=np.full(20, .2))
    assert found["kind"] == "music" and found["cuts"] == [[101200, 107500], [111500, 118800]]
    # In a short tune nothing is left beside the voice: the row stays, and waits for a person.
    found = long_ones.judge(100000, 105000, rows[:5], [], voices=[(102100, 102900)], near_db=-25., talk=np.full(5, .2))
    assert found["kind"] == "music" and found["cuts"] and not found["ticked"]


def test_a_stretch_handed_back_unticked_does_not_come_back_as_ticked_pauses():
    held = dict(start_ms=5000, end_ms=20000, kind="empty", talk=False, ticked=False, why="画面变化很大", cuts=[[5200, 19800]])
    pauses = dict(candidates=[dict(start_ms=5200, end_ms=19800)], stretches=[held])
    given = long_ones.leave_whole(pauses, [(10500, 13500)], passages=True)
    assert given["stretches"][0]["kind"] == "" and given["stretches"][0]["doubtful"]
    assert (5000, 20000, "混音待复核") in long_ones.lift(given)["host_evidence"]


def test_what_the_fewest_cuts_leave_out_as_unsure_is_not_ticked_as_a_pause():
    long_one = long_ones.judge(5000, 245000, np.full((240, 7), -90, "float32") * [1, 0, 0, 0, 0, 0, 0], [],
                               near_db=-25., talk=np.zeros(240), level="less")
    assert long_one["kind"] == "" and long_one["doubtful"]
    evidence = dict(candidates=[dict(start_ms=5200, end_ms=244800)], stretches=[long_one])
    assert (5000, 245000, "混音待复核") in long_ones.lift(evidence)["host_evidence"]


def test_a_stretch_with_no_room_between_its_markers_hands_its_pauses_back(silent):
    project, rows = rows_in(silent, silent.pauses(), markers=(7500, 11000, 14500, 18000))
    assert rows and all(r.kind == "pause" and not r.cuts for r in rows)
    ask = dict(silent.pauses()["stretches"][0], kind="ask")
    for found, passages, guards, kind in ((ask, True, [(9000, 9500)], ""), (ask, True, [], "ask"), (ask, False, [(9000, 9500)], "ask")):
        left = long_ones.leave_whole(dict(stretches=[found]), guards, passages=passages)["stretches"][0]
        assert left["kind"] == kind and bool(left.get("doubtful")) is (not kind)


def test_a_yes_to_the_pieces_is_not_a_yes_to_the_whole(silent):
    project, rows = rows_in(silent, silent.pauses())
    assert rows[0].cut and rows[0].cuts
    data = json.loads(json.dumps(project.studio_state[INTERVALS]))
    for gap in data["gaps"]:            # asked again, the answer now takes the silence along with its passage
        for key in ("cuts", "shape", "seconds"):
            gap.pop(key)
        gap["decision"] = "review"
    data["paragraphs"] = []
    again = SimpleNamespace(intervals=data, suggestions={})
    cuts.take_in(project, again, cuts.Wanted(), again=True)
    assert [g["decision"] for g in project.studio_state[INTERVALS]["gaps"]] == ["review"]


def test_few_cuts_without_a_voice_check_still_take_plain_silence():
    for db, ticked in ((-70, True), (-45, False)):
        rows, talk = seconds(db)
        found = long_ones.judge(100000, 112000, rows, [], near_db=-25., talk=talk, level="less")
        assert (found["kind"], found["ticked"]) == ("empty", ticked)


def test_by_volume_alone_nothing_that_can_be_heard_is_ticked(film, silent):
    wanted = cuts.Wanted(kinds=frozenset({"pause"}), mode="silence")
    _project, rows = rows_in(film, sound(film), wanted=wanted)
    assert {r.kind for r in rows} >= {"music", "empty"} and not any(r.cut for r in rows)
    assert "只看音量" in next(r.why for r in rows if r.start_ms == film.spans["tune"][0])
    _project, rows = rows_in(silent, silent.pauses(voices=None), wanted=wanted)
    assert [r.cut for r in rows] == [True]


def test_a_sped_up_clip_is_read_at_its_own_place(monkeypatch):
    """Twice as fast: a second of the timeline is two of the file, for the separated voice and for the picture."""
    asked, answer = [], []

    def run(command, **_options):
        asked.append([float(command[command.index(name) + 1]) for name in ("-ss", "-t")])
        return SimpleNamespace(stdout=answer.pop(0), returncode=0)
    monkeypatch.setattr("twobyteasr.system.processes.run_hidden_subprocess", run)
    clip = dict(source_in_ms=10000, playback_rate=2., enabled=True)
    project = SimpleNamespace(
        media_pool=[SimpleNamespace(asset_id="v", canonical_source="film.mp4", video_metadata={}, audio_metadata={}),
                    SimpleNamespace(asset_id="s", canonical_source="voice.wav", audio_metadata={"stem_role": "vocal"})],
        audio_tracks=[SimpleNamespace(clips=[SimpleNamespace(asset_id="s", timeline_in_ms=0, timeline_out_ms=200000, **clip)])],
        video_tracks=[SimpleNamespace(enabled=True, clips=[
            SimpleNamespace(asset_id="v", timeline_in_ms=0, timeline_out_ms=104000, **clip),
            SimpleNamespace(asset_id="v", timeline_in_ms=104000, timeline_out_ms=200000, **dict(clip, source_in_ms=500000))])])
    # The voice is there in the file's seconds 6 to 8, which is the fourth second of the stretch.
    voice = np.zeros(20 * 8000, "<i2")
    voice[6 * 8000:8 * 8000] = 9000
    answer.append(voice.tobytes())
    heard = long_ones.separated_voice(project, "ffmpeg")(100000, 110000, lambda: None)
    assert asked.pop() == [210., 20.] and list(np.flatnonzero(heard)) == [3]
    # The picture: each clip at its own place, and the second one jumps.
    calm, jump = bytes(576 * 3), bytes(576) + b"\xff" * 576
    answer += [calm, jump]
    assert long_ones.picture_jump(project, "ffmpeg")(100000, 110000, lambda: None) is True
    assert [start for start, _length in asked] == [210., 500.]
    # Nobody looked: no time left, or a file that gives nothing.
    assert long_ones.picture_jump(project, "ffmpeg", budget_s=0)(100000, 110000, lambda: None) is None
    answer += [b"", b"", calm]
    assert long_ones.picture_jump(project, "ffmpeg")(100000, 110000, lambda: None) is None


def test_a_picture_nobody_looked_at_is_not_ticked(film):
    found = looked(film, picture=lambda a, b, check: None)
    assert (found["tune"]["kind"], found["tune"]["ticked"], found["tune"]["why"]) == ("music", False, "画面没看过，先不勾")


def test_what_was_kept_by_hand_stays_kept_after_asking_the_ai_again(film):
    project, wanted = searched(film), cuts.Wanted(kinds=frozenset({"pause"}))
    key = cuts.rows_of(project)[0].key
    cuts.decide(project, {key: False})
    data = project.studio_state[INTERVALS]
    found = cuts.search(cuts.capture(project, wanted), None, wanted, "work", retry=data, ask=lambda snapshot, **o:
                        cuts._without_ai(snapshot, wanted, (), False, long_ones.lift(sound(film))))
    cuts.take_in(project, found.result, wanted, again=True)
    found = cuts.search(cuts.capture(project, wanted), project, wanted, "work", listen=lambda *a, **k: sound(film))
    cuts.take_in(project, found.result, wanted)
    assert [r.cut for r in cuts.rows_of(project) if r.key == key] == [False]


def test_repeats_and_retakes_are_held_back_apart():
    project = SubtitleProject(StudioMedia("talk.mp4", duration_ms=9000), cues=[
        StudioCue(cid, at, at + 1000, "一句话") for cid, at in (("a", 0), ("b", 2000), ("c", 4000))])
    project.validate()
    record = lambda cid, at, **more: dict(id=cid, cue_id=cid, start_ms=at, end_ms=at + 1000, text="一句话", protected=False, **more)
    project.studio_state[INTERVALS] = dict(gaps=[], records=[
        record("a", 0, decision="remove", status="remove", reason="重录废稿"),
        record("b", 2000, decision="remove", status="remove", reason="重录废稿"),
        record("c", 4000, decision="review", status="review", reason="前面说过几乎一样的话", said_before=0)])
    cut = lambda: [r.key for r in cuts.rows_of(project) if r.cut]
    cuts.decide(project, {"cue:a": True, "cue:b": False, "cue:c": True})        # b is kept by hand
    cuts.set_kind(project, "redo", False)
    cuts.set_kind(project, "repeat", False)
    assert not cut()
    cuts.set_kind(project, "redo", True)
    assert cut() == ["a"]
    # Nothing a whole kind at once may tick here.
    assert {row.kind for row in cuts.rows_of(project)} - {row.kind for row in cuts.rows_of(project) if not row.waits} == {"repeat"}
