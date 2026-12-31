"""Long exterior silence and repeated words, with clocks from the actual model shapes."""
import numpy as np
import pytest

import subtitle_core
from twobyteasr.recognition import asr
from twobyteasr.recognition import paraformer_pause as pause

RATE = 16000


def fixture(duration, spans):
    audio = np.zeros(duration * RATE, dtype=np.float32)
    for start, end in spans:
        audio[round(start*RATE):round(end*RATE)] = .1
    return audio


def grid(text, start=.1, step=.2):
    return [dict(text=c, source="paraformer", start=start+i*step, end=start+(i+1)*step)
            for i, c in enumerate(text)]


def heard(text):
    return dict(text=text, timestamp=[[120+i*200, 320+i*200] for i in range(len(text))])


def recheck(monkeypatch, old, windows, current):
    notes = []
    monkeypatch.setattr(asr, "add_review_item", lambda *a, **kw: notes.append(a))
    monkeypatch.setattr(pause, "recheck", lambda *_: list(map(heard, current)))
    rows = pause.primary_rows(fixture(32, windows), old, RATE, [], sample_offset=16000*10800)
    assert "".join(r["text"] for r in rows) == "".join(t["text"] for t in old)
    return rows, notes


def test_one_active_phrase_with_a_different_ending_has_bounds_but_no_substituted_words(monkeypatch):
    original = grid("现在开始建基")
    rows, notes = recheck(monkeypatch, original, [(8., 9.3)], ["现在开始剪辑"])
    row, = rows
    assert (row["start"], row["end"]) == (10808., 10809.3)
    assert not row["tokens"] and notes
    assert row["paraformer_pause"]["original_cif"][0]["start"] == 10800.1
    assert row["paraformer_pause"]["local_text"] == "现在开始剪辑"


def test_new_language_in_an_internal_gap_cannot_drop_the_two_good_neighbours(monkeypatch):
    spans = [(1.,2.), (5.,6.), (9.,10.), (17.,18.)]
    original = grid("快点开门啊切换到地图快点开门啊")
    rows, notes = recheck(monkeypatch, original, spans, ["快点开门啊", "Open the map", "切换到地图", "快点开门啊"])
    assert [(r["text"], r["start"]) for r in rows] == [
        ("快点开门啊", 10801.), ("切换到地图", 10809.), ("快点开门啊", 10817.)]
    assert all(r["paraformer_pause"]["words_usable"] for r in rows)
    assert any(abs(n[0]-10805.) < .01 for n in notes)
    assert any(p["local_text"] == "Open the map" for r in rows
               for p in r["paraformer_pause"].get("unmatched_windows", []))


def test_repeated_language_is_not_assignable_to_an_arbitrary_copy(monkeypatch):
    spans = [(1.,2.), (5.,6.), (9.,10.), (17.,18.)]
    rows, notes = recheck(monkeypatch, grid("反复做这句切换到地图反复做这句"),
                          spans, ["反复做这句","反复做这句","切换到地图","反复做这句"])
    assert notes and not any(r.get("paraformer_pause", {}).get("words_usable") for r in rows)


def test_one_missed_reading_among_four_cannot_erase_three_good_intervals(monkeypatch):
    spans = [(1.,2.), (5.,6.), (9.,10.), (17.,18.)]
    text = "一二三四五六七八九十一二三九五一二三四五"
    rows, notes = recheck(monkeypatch, grid(text), spans, ["一二三四五","六七八九十"]*2)
    assert [r["start"] for r in rows] == [10801.,10805.,10809.,10817.]
    assert [bool(r["tokens"]) for r in rows] == [True, True, False, False]
    assert rows[-1]["text"] == "一二三四五" and len(notes) == 2


def test_silent_padding_does_not_cut_a_single_word_at_the_decoder_limit():
    spans = [(23.8, 26.4)]
    pcm = fixture(32, spans)
    chunks = asr.build_qwen_asr_chunks(pcm, [dict(start=0.,end=32.)], RATE, local_pause_split=True)
    assert len(chunks) == 1
    chunk, = chunks
    assert 23.68 <= chunk["speech_start"] <= 23.8
    assert 26.4 <= chunk["speech_end"] <= 26.52
    assert chunk["start"] <= chunk["speech_start"] <= chunk["speech_end"] <= chunk["end"]
    assert len(chunk["audio"][0]) <= round(25.4 * RATE)
    assert np.count_nonzero(chunk["audio"][0]) == np.count_nonzero(pcm)


def test_cloud_upload_chunks_do_not_use_the_local_window_policy():
    pcm = fixture(32, [(23.8, 26.4)])
    chunks = asr.build_qwen_asr_chunks(pcm, [dict(start=0.,end=32.)], RATE, chunk_seconds=10)
    assert [(c["start"], c["end"]) for c in chunks] == [(0,10),(10,20),(20,30),(30,32)]


def test_many_good_words_do_not_move_an_unrelated_sentence(monkeypatch):
    notes=[]
    monkeypatch.setattr(asr,'add_review_item',lambda *a,**kw:notes.append(a))
    windows=[(1.,1.8),(5.,5.8),(9.,9.8),(17.,17.8)]
    raw=[*grid("打开地图",.1),*grid("往右转弯",5.),*grid("拿好药水",9.),*grid("准备回家",9.)]
    monkeypatch.setattr(pause,"recheck",lambda *_:[heard(t) for t in ("打开地图","往右转弯","拿好药水","敌人来了")])
    assert not pause.recover(fixture(20,windows),raw,RATE)
    assert notes
