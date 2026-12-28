"""最終字級對齊：停頓在哪裡要量得準，新結果不好時不能丟掉先前量好的字時間，取消後遲到的結果不能寫回字幕。"""
import copy
import random
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.recognition import asr, cue_forced_alignment as alignment
from twobyteasr.recognition.cue_forced_alignment import _SpeechIntervals, alignment_jobs, attach_results, longest_silence_ms
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.service import CancelledError
from twobyteasr.recognition.transcript_data import SubtitleCue


@pytest.mark.parametrize("seed", range(60))
def test_the_longest_silence_is_the_one_a_plain_count_finds(seed):
    pick = random.Random(seed)
    regions = []
    for _ in range(pick.randrange(0, 9)):
        start = pick.randrange(0, 400)
        regions.append(dict(start=start / 1000, end=(start + pick.choice([0, 1, 7, 40, 150])) / 1000))
    pick.shuffle(regions)
    voiced = {ms for r in regions for ms in range(round(r["start"] * 1000), round(r["end"] * 1000))}
    index = _SpeechIntervals(regions)
    for _ in range(40):
        start = pick.randrange(0, 420)
        end = start + pick.randrange(1, 260)
        longest = run = 0
        for ms in range(start, end):
            run = 0 if ms in voiced else run + 1
            longest = max(longest, run)
        assert index.longest_silence(start, end) == longest == longest_silence_ms(regions, start, end), (start, end)


def one_parent(cues):
    """同一段辨識結果切出來的連續字幕：可以一起對齊。"""
    whole, at = [cues[0].start, cues[-1].end], 0
    for cue in cues:
        cue.source_spans = [dict(source_id="p", char_start=at, char_end=at + len(cue.text), raw_text=cue.text, source_time=whole)]
        at += len(cue.text)
    return cues


@pytest.mark.parametrize("pause,runs", [(0, 1), (300, 1), (alignment.RUN_PAUSE_BREAK_MS - 1, 1), (alignment.RUN_PAUSE_BREAK_MS, 2), (2500, 2)])
def test_only_a_long_enough_pause_separates_two_lines(pause, runs):
    """字幕顯示時間相連，中間的停頓只看得到人聲的地方才知道。"""
    speech_again = 4.0
    cues = one_parent([SubtitleCue(1, 0., 3.9, "第一句", speaker="S01"), SubtitleCue(2, 3.9, 6., "第二句", speaker="S01")])
    regions = [dict(start=0., end=speech_again - pause / 1000), dict(start=speech_again, end=6.)]
    jobs, found = alignment_jobs(cues, language="Chinese", speech_regions=regions)
    assert [len(r["members"]) for r in found] == ([2] if runs == 1 else [1, 1]) and len(jobs) == runs
    assert [j["text"] for j in jobs] == (["第一句 第二句"] if runs == 1 else ["第一句", "第二句"])
    assert all(j["language"] == "Chinese" for j in jobs) and [j["id"] for j in jobs] == [f"run-{n}" for n in range(1, runs + 1)]


def words(text, start, step=200, **more):
    pieces, at = [], 0
    for n, word in enumerate(text.split(" ")):
        pieces.append(dict(char_start=at, char_end=at + len(word), start_ms=start + n * step, end_ms=start + n * step + step - 20,
                           granularity="word", start_basis="model", end_basis="model", **more))
        at += len(word) + 1
    return pieces


def answer(job, status="aligned", **more):
    return dict(dict(id=job["id"], text=job["text"], status=status, language="English", window_start_ms=job["window_start_ms"],
                     window_end_ms=job["window_end_ms"], segments=words(job["text"], job["window_start_ms"] + 100), word_units=[], stats={}), **more)


def three():
    return [SubtitleCue(n, n * 5., n * 5. + 2, text, speaker="S01") for n, text in enumerate(("good morning all", "see you soon", "thank you"), 1)]


def times(cue):
    return [(cue.text[p["char_start"]:p["char_end"]], p["start_ms"], p["end_ms"]) for p in cue.forced_alignment["segments"]]


def test_each_line_gets_its_own_words():
    cues = three()
    jobs, runs = alignment_jobs(cues, language="English")
    payload = dict(model="m", protocol="qwen-aligner-units-v1", results=[answer(job) for job in reversed(jobs)])
    assert attach_results(cues, runs, payload) == 3
    for cue, job in zip(cues, jobs):
        begin = job["window_start_ms"] + 100
        assert times(cue) == [(w, begin + n * 200, begin + n * 200 + 180) for n, w in enumerate(cue.text.split(" "))]
        assert (cue.forced_alignment["status"], cue.forced_alignment["text"], cue.forced_alignment["model"]) == ("aligned", cue.text, "m")


@pytest.mark.parametrize("bad", ["failed", "nothing measured", "no answer", "another text"])
def test_a_bad_answer_keeps_the_times_measured_before(bad):
    cues = three()
    jobs, runs = alignment_jobs(cues, language="English")
    attach_results(cues, runs, dict(model="m", results=[answer(job) for job in jobs]))
    before = copy.deepcopy([c.forced_alignment for c in cues])
    rows = [answer(job) for job in jobs]
    rows[1] = {"failed": answer(jobs[1], "failed", failure_reason="window_too_short"), "nothing measured": answer(jobs[1], segments=[]),
               "no answer": None, "another text": answer(jobs[1], text="see you later")}[bad]
    assert attach_results(cues, runs, dict(model="newer", results=[r for r in rows if r])) == 2
    kept = cues[1].forced_alignment
    assert kept["segments"] == before[1]["segments"] and kept["model"] == "m" and kept["text"] == "see you soon"
    if bad in ("failed", "nothing measured"):
        assert kept["degraded"] is True, "要看得出這次沒有量好"
        assert kept["last_alignment_attempt"]["reason"] == ("window_too_short" if bad == "failed" else "no_usable_measured_cue_span")
        assert kept["last_alignment_attempt"]["status"] == ("failed" if bad == "failed" else "unaligned") and kept["last_alignment_attempt"]["model"] == "newer"
    assert cues[0].forced_alignment["model"] == cues[2].forced_alignment["model"] == "newer"


def test_a_line_never_measured_says_so_and_offers_no_times():
    cues = three()
    jobs, runs = alignment_jobs(cues, language="English")
    cues[1].forced_alignment = dict(text="old words", segments=words("old words", 0))
    rows = [answer(jobs[0], "failed", failure_reason="noise"), answer(jobs[1], segments=[]), answer(jobs[2])]
    assert attach_results(cues, runs, dict(model="m", results=rows)) == 1
    assert [(c.forced_alignment["segments"], c.forced_alignment["status"], c.forced_alignment["degraded"], c.forced_alignment["text"]) for c in cues[:2]] == [
        ([], "failed", True, "good morning all"), ([], "unaligned", True, "see you soon")], "別的文字量到的時間不能拿來用"


def test_only_the_asked_lines_are_replaced():
    cues = three()
    jobs, runs = alignment_jobs(cues, language="English")
    cues[0].forced_alignment = mark = dict(text="good morning all", segments=words("good morning all", 9000))
    assert attach_results(cues, runs, dict(model="m", results=[answer(job) for job in jobs]), target_keys={2, 3}) == 2
    assert cues[0].forced_alignment is mark


@pytest.fixture
def run(monkeypatch):
    """整個最終對齊步驟；只有對齊模型本身用固定答案代替。"""
    monkeypatch.setattr(alignment, "_predicted_second_engine", lambda jobs: "")
    monkeypatch.setattr(alignment, "_second_attempt", lambda engine, audio, jobs: ("not_installed", None))
    review = []
    legacy = SimpleNamespace(add_review_item=lambda at, kind, text, **more: review.append((kind, text)), record_run_event=lambda *a, **k: None)

    def go(cues, worker, context=None):
        monkeypatch.setattr(asr, "run_qwen_aligner_worker", worker)
        with activate_runtime_context(context or RuntimeContext()):
            return alignment._align_final_cues(cues, np.zeros(16000 * 20, dtype=np.float32), legacy, language="English")
    go.review = review
    return go


def test_every_line_is_measured_and_graded(run):
    cues = three()
    assert run(cues, lambda audio, jobs: dict(model="m", protocol="qwen-aligner-units-v1", results=[answer(j) for j in jobs])) == 3
    assert [[w for w, _a, _b in times(c)] for c in cues] == [c.text.split(" ") for c in cues]
    assert all(c.forced_alignment["boundaries"] for c in cues) and run.review == []


@pytest.mark.parametrize("error,kind", [(RuntimeError("model crashed"), "字级对齐失败"), (asr.AlignerUnavailableError("not installed"), "缺少对齐模型")])
def test_a_broken_aligner_keeps_the_captions_and_tells_the_user(run, error, kind):
    cues = three()
    before = [(c.text, c.start, c.end) for c in cues]

    def worker(audio, jobs):
        raise error
    assert run(cues, worker) == 0
    assert [(c.text, c.start, c.end) for c in cues] == before and not any(getattr(c, "forced_alignment", None) for c in cues)
    assert run.review == [(kind, str(error))]


def test_a_result_that_arrives_after_cancelling_is_thrown_away(run):
    from twobyteasr.recognition.service import CancellationToken
    context, cues = RuntimeContext(), three()
    context.cancellation_token = CancellationToken()

    def worker(audio, jobs):
        context.cancellation_token.cancel()
        return dict(model="m", results=[answer(j) for j in jobs])
    with pytest.raises(CancelledError):
        run(cues, worker, context)
    assert not any(getattr(c, "forced_alignment", None) for c in cues)
    asked = []
    with pytest.raises(CancelledError):
        run(cues, lambda audio, jobs: asked.append(1), context)
    assert asked == [], "已經取消的任務不再叫起模型"
