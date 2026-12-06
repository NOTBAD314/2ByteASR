from twobyteasr.playback.audio_playback_graph import AudioPlaybackGraph
from twobyteasr.playback.cut_preview import CutRun, PrimaryCutPreview
from twobyteasr.playback.rolling_output import SampleQueue
from twobyteasr.playback.rolling_prefetch import Graph, Schedule


def schedule(rev, start=0):
    s = PrimaryCutPreview("V", (CutRun("source", start, start+500, 0, 0.),), 500)
    return Schedule(Graph("p", rev, s, ("asset",)))


def test_irrevocable_samples_keep_one_clock_and_old_buffers_do_not_cross():
    queue = SampleQueue(schedule(1), 0)
    first = bytes(range(8))*100
    assert queue.offer(1, 0, first)
    queue.playing = True
    assert queue.pull(46) == (0, first[:368])
    queue.fence(schedule(2, 100), 46)
    assert queue.total == 46 and queue.available() == 0 and queue.discarded == 54
    assert not queue.offer(1, 46, first)
    assert queue.pull(10) == (46, b"")
    new = bytes(reversed(range(8)))*20
    assert queue.offer(2, 46, new)
    queue.playing = True
    assert queue.pull(20) == (46, new) and queue.total == 66


def test_proven_equivalent_remote_revision_retains_already_queued_audio():
    queue = SampleQueue(schedule(4), 0)
    queue.playing = True
    assert queue.offer(4, 0, b"A"*80)
    queue.fence(schedule(5))
    assert queue.playing and queue.offer(4, 10, b"B"*80)
    assert queue.pull(20) == (0, b"A"*80+b"B"*80)
    graph = AudioPlaybackGraph()
    assert graph.rolling_owner("V", "local", audible=True, dedicated=True).reason == "rolling-pcm"
    assert not graph.last_decision.mpv_output_enabled
    assert graph.rolling_owner("V", "local", audible=True, dedicated=False).mpv_output_enabled
    assert not graph.rolling_owner("V", "local", audible=False, dedicated=True).has_owner
