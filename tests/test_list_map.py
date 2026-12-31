"""A loaded edit list keeps playing the parts of the film an edit left alone."""
import random
import time
from dataclasses import replace

from twobyteasr.playback.cut_preview import CutRun
from twobyteasr.playback.list_map import ListMap, find, moved_ass, serve
from twobyteasr.playback.project_edl import EditList


def film(*ranges, db=0., fades=None, bed=None, sound=True):
    """Ranges of one recording in order; None as the file is a hole of that length."""
    runs, rows, at = [], [], 0
    for index, (path, begin, end) in enumerate(ranges):
        runs.append(CutRun(path, begin, end, None, 0.))
        stop = at + end - begin
        if path:
            rows.append((at, stop, begin, 'A1', path, 0, db, 0., (fades or {}).get(index, [])))
        at = stop
    if bed:
        rows.append((0, at, 0, 'A2', bed, 0, 0., 0., []))
    return EditList('V1', tuple(runs), at, tuple(rows) if sound else None)


LOADED = film(('a', 0, 1000), ('a', 2000, 3000), ('a', 5000, 6000))


def test_a_cut_behind_the_playhead_only_moves_the_time():
    wanted = film(('a', 0, 1000), ('a', 2400, 3000), ('a', 5000, 6000))
    assert serve(LOADED, wanted, 1050, 400) == ListMap(400, 1000, 2600)
    assert serve(LOADED, wanted, 1050, 0) is None


def test_after_the_rest_of_a_clip_is_cut_the_next_clip_is_found():
    wanted = film(('a', 0, 1000), ('a', 2000, 2400), ('a', 5000, 6000))
    assert find(LOADED, wanted, 1400, keep=0) == ListMap(600, 1400, 2400)


def test_an_edit_further_on_is_served_up_to_that_edit():
    wanted = film(('a', 0, 1000), ('a', 2000, 3000), ('a', 5500, 6000))
    assert find(LOADED, wanted, 300, keep=0) == ListMap(0, 0, 2000)
    assert find(LOADED, wanted, 2000, keep=0) == ListMap(500, 2000, 2500)


def test_captions_move_together_as_they_do_line_by_line():
    from twobyteasr.playback import list_map
    dice = random.Random(12)

    def stamp(ms):
        return list_map._ass_text(ms)
    odd = ('字幕', 'a, b,, c', '{\\pos(10,20)}x\\Ny', '', 'Dialogue: 0,0:00:01.00,0:00:02.00', '\u2028兔', '\r')
    for turn in range(300):
        head = '[Script Info]\nPlayResX: 1920\n\n[Events]\nFormat: Layer, Start, End\nComment: 0,0:00:01.00,0:00:02.00,x\n'
        rows = []
        for _ in range(dice.randrange(0, 40)):
            begin = dice.choice((dice.randrange(0, 9_000), dice.randrange(0, 35_000_000)))
            rows.append(f'Dialogue: {dice.randrange(12)},{stamp(begin)},{stamp(begin + dice.randrange(10, 9_000))},'
                        f'默认,,0,0,0,,{dice.choice(odd)}\n')
        text = head + ''.join(rows)
        shift = dice.choice((-1, 1, 4, 5, -5, -2_000, 3_333, 60_000, dice.randrange(-40_000_000, 40_000_000)))
        assert moved_ass(text, shift) == list_map._moved_by_line(text, shift), (turn, shift)
        assert moved_ass(text, 0) == text
    # Times that are written differently go line by line; so does a film of more than ten hours.
    assert list_map._moved_at_once('Dialogue: 0,10:00:00.00,10:00:01.00,x\n', 10) is None
    assert list_map._moved_at_once('Dialogue: 0,9:59:59.00,9:59:59.90,x\n', 1000) is None
    assert list_map._moved_at_once('Dialogue: 0,0:00:01.0,0:00:02.0,x\n', 10) is None
    assert moved_ass('Dialogue: 0,9:59:59.00,9:59:59.90,x\n', 1000) == 'Dialogue: 0,10:00:00.00,10:00:00.90,x\n'
    assert moved_ass('', 5) == '' and moved_ass('Dialogue: 0,0:00:01.00,0:00:02.00,no newline', 10).startswith('Dialogue: 0,0:00:01.01')


def test_one_edit_lays_the_two_films_out_once(monkeypatch):
    from twobyteasr.playback import list_map
    laid, real = [], list_map._Pair
    monkeypatch.setattr(list_map, '_Pair', lambda *films: laid.append(films) or real(*films))
    wanted = film(('a', 0, 1000), ('a', 2400, 3000), ('a', 5000, 6000))
    assert serve(LOADED, wanted, 1050, 0) is None
    assert find(LOADED, wanted, 1050, keep=0) == serve(LOADED, wanted, 1050, 400) == ListMap(400, 1000, 2600)
    assert len(laid) == 1
    # The next edit is another film, also one that is alike.
    again = film(('a', 0, 1000), ('a', 2400, 3000), ('a', 5000, 6000))
    assert serve(LOADED, again, 1050, 400) == ListMap(400, 1000, 2600) and len(laid) == 2


def test_undo_returns_to_the_loaded_film():
    assert find(LOADED, LOADED, 1450, keep=400) == ListMap(0, 0, 3000)


def test_sound_that_differs_is_not_served():
    louder = film(('a', 0, 1000), ('a', 2000, 3000), ('a', 5000, 6000), db=-3.)
    assert serve(LOADED, louder, 500, 0) is None
    with_bed = film(('a', 0, 1000), ('a', 2000, 3000), bed='song')
    moved = film(('a', 0, 1000), ('a', 2400, 3000), bed='song')
    assert serve(with_bed, moved, 1050, 400) is None


def test_a_mix_the_loaded_list_does_not_have_is_not_served():
    silent = film(('a', 0, 1000), ('a', 2000, 3000), sound=False)
    assert serve(silent, film(('a', 0, 1000), ('a', 2000, 3000)), 10, 0) is None


def test_a_fade_counts_only_where_it_changes_the_sound():
    fade = dict(role='in', curve='linear', start_ms=1000, end_ms=1200)
    faded = film(('a', 0, 1000), ('a', 2000, 3000), fades={1: [fade]})
    plain = film(('a', 0, 1000), ('a', 2000, 3000))
    assert serve(faded, plain, 1100, 0) is None
    assert serve(faded, plain, 1300, 0) == ListMap(0, 1200, 2000)
    assert serve(faded, plain, 100, 0) == ListMap(0, 0, 1000)


def test_a_hole_is_followed_by_its_end():
    loaded = film(('a', 0, 1000), ('', 0, 800), ('a', 2000, 3000))
    wanted = film(('a', 0, 1000), ('', 0, 300), ('a', 2000, 3000))
    assert find(loaded, wanted, 1100, keep=0) == ListMap(500, 1000, 2300)


def test_the_same_shot_used_twice_is_told_apart_by_what_follows():
    loaded = film(('a', 0, 500), ('b', 0, 500), ('a', 0, 500), ('b', 900, 1500))
    wanted = film(('b', 0, 500), ('a', 0, 500), ('b', 900, 1500))
    assert find(loaded, wanted, 600, keep=0) == ListMap(500, 0, 1600)


def test_captions_move_with_the_list_and_none_is_invented_before_its_start():
    text = ('[Events]\nDialogue: 0,0:00:00.10,0:00:00.30,Default,,0,0,0,,gone, with a comma\n'
            'Dialogue: 0,0:00:00.40,0:00:02.00,Default,,0,0,0,,kept, too\n')
    assert moved_ass(text, 0) == text
    assert moved_ass(text, -500) == '[Events]\nDialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,kept, too\n'
    assert '0,1:00:00.40,1:00:02.00,' in moved_ass(text, 3_600_000)


def test_the_same_recording_on_two_lanes_is_twice_as_loud():
    # Two copies counted as one: after muting one of them the loaded list stayed at double loudness for good.
    voice = ('A', 0, 0., 0.)

    def with_copies(*spans):
        spec = film(('A', 0, 10_000))
        return replace(spec, sound=tuple((a, b, a, f'A{n}', *voice, []) for n, (a, b) in enumerate(spans)))
    twice, once = with_copies((0, 10_000), (0, 10_000)), with_copies((0, 10_000))
    assert serve(twice, once, 4000, 0) is None and serve(once, twice, 4000, 0) is None
    assert serve(twice, with_copies((0, 10_000), (0, 10_000)), 4000, 0) == ListMap(0, 0, 10_000)
    # One copy over a part of it: right up to where that part begins, and again after it.
    part = with_copies((0, 10_000), (3000, 6000))
    assert serve(part, once, 1000, 0) == ListMap(0, 0, 3000)
    assert serve(part, once, 4000, 0) is None
    assert serve(part, once, 7000, 0) == ListMap(0, 6000, 10_000)
    # The same recording cut into pieces is still one copy.
    assert serve(with_copies((0, 4000), (4000, 10_000)), once, 4000, 0) == ListMap(0, 0, 10_000)


def test_random_edits_are_served_exactly_as_far_as_both_films_are_alike():
    """Moment by moment against the films themselves: inside the map everything is the same, and one step
    outside it something is not."""
    def alike(loaded, wanted, t, shift):
        if not 0 <= t < wanted.duration_ms or not 0 <= t + shift:
            return False
        def at(spec, t):
            begin, picture = 0, None
            for run in spec.runs:
                end = begin + run.end_ms - run.start_ms
                if begin <= t < end:
                    picture = (run.path, run.start_ms + t - begin) if run.path else 'black'
                begin = end
            return picture, sorted((row[4], row[2] + t - row[0], row[6]) for row in spec.sound if row[0] <= t < row[1])
        return at(loaded, t + shift) == at(wanted, t)

    def film_of(clips, songs):
        runs, sound, begin = [], [], 0
        for path, first, last in clips:
            runs.append(CutRun(path, first, last, None, 0.))
            if path:
                sound.append((begin, begin + last - first, first, 'A1', path, 0, 0., 0., []))
            begin += last - first
        sound += [(a, min(b, begin), src, lane, 'song', 0, 0., 0., []) for a, b, src, lane in songs if a < begin]
        return EditList('V1', tuple(runs), begin, tuple(sorted(sound, key=lambda row: row[0])))

    rand, served = random.Random(20261225), 0
    for _ in range(250):
        clips = [(rand.choice(('a', 'a', 'b', '')), at := rand.randrange(40), at + rand.randint(3, 20))
                 for _ in range(rand.randint(2, 8))]
        songs = [(at := rand.randrange(60), at + rand.randint(5, 80), rand.randrange(30), lane)
                 for lane in ('A2', 'A3')[:rand.randrange(3)]]
        if songs and rand.random() < .4:
            songs.append((*songs[0][:3], 'A4'))                 # the same song twice, twice as loud
        loaded = film_of(clips, songs)
        for _ in range(rand.randint(1, 3)):
            i = rand.randrange(len(clips))
            path, first, last = clips[i]
            clips[i] = rand.choice(((path, first + 1, last), (path, first, last - 1), (path, first, first + 2)))
            if len(clips) > 2 and rand.random() < .3:
                del clips[i]
            if songs and rand.random() < .3:
                del songs[-1]
        wanted = film_of(clips, songs)
        for at in (0, rand.randrange(wanted.duration_ms), wanted.duration_ms - 1):
            for shift in (0, rand.randint(-6, 6)):
                kept = serve(loaded, wanted, at, shift)
                assert (kept is not None) == alike(loaded, wanted, at, shift)
                if kept is not None:
                    served += 1
                    assert kept.since <= at < kept.until <= wanted.duration_ms
                    assert all(alike(loaded, wanted, t, shift) for t in range(kept.since, kept.until))
                    assert kept.until == wanted.duration_ms or not alike(loaded, wanted, kept.until, shift)
                    assert kept.since == 0 or not alike(loaded, wanted, kept.since - 1, shift)
    assert served > 300


def test_a_shot_used_two_thousand_times_is_found_without_comparing_whole_films():
    """Each place of the shot meant one comparison of the whole film: 78 s of standstill for one cut (2026-12-25)."""
    clips = [('A', 0, 1000 + 40 * (n % 25)) for n in range(5000)]
    loaded = film(*clips)
    wanted = film(*clips[:2500], ('A', 400, clips[2500][2]), *clips[2501:])
    at = sum(last - first for _path, first, last in clips[:2500])
    began = time.perf_counter()
    assert find(loaded, wanted, at, keep=0) == ListMap(400, at, wanted.duration_ms)
    assert time.perf_counter() - began < 2


def test_winning_suffix_is_proved_once_per_search(monkeypatch):
    from twobyteasr.playback.list_map import _Pair
    check = _Pair.until
    calls = []
    def record(pair, at, shift):
        calls.append(shift)
        return check(pair, at, shift)
    monkeypatch.setattr(_Pair, 'until', record)
    wanted = film(('a', 0, 1000), ('a', 2000, 2400), ('a', 5000, 6000))
    assert find(LOADED, wanted, 1400, keep=0) == ListMap(600, 1400, 2400)
    assert calls.count(600) == 1 and len(calls) == len(set(calls))
