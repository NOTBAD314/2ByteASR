"""Recovery of a singing syllable needs more than proximity to a song."""
from types import SimpleNamespace as NS
import numpy as np
import pytest

from twobyteasr.recognition.music_continuity import companions
from twobyteasr.recognition.recording_foreground import delivery_lines


def sample(word="星",basis="firered_ctc_measured",score=.8):
    bed={"peak_db":-38,"layered":.96,"flatness":.04,"contrast_db":22}
    common=dict(action="lyrics_lane",kind="background_candidate",acoustic=bed)
    rows=[dict(start=1.,end=2.,text="夜空",speaker="RECOVERY_api"),
          dict(start=2.,end=3.,text="微光",speaker="S00"),
          dict(start=3.2,end=3.55,text=word,speaker="S00"),
          dict(start=3.8,end=5.,text="月色如水",speaker="RECOVERY_api")]
    parts=[dict(origin=origin,**row) for origin,row in zip(("api_gap","primary"),rows)]
    findings=[dict(**common,**part,firered_text=part["text"]) for part in parts]
    for item in findings:item["action"]="review"
    findings.extend([dict(**common,origin="music_run",sources=parts,start=1.,end=3.,text="夜空微光",evidence_end=5.),
                     dict(**common,origin="api_gap",**rows[-1],firered_text="月色如水")])
    tokens=[dict(r,timing_basis=basis,confidence=score) for r in rows]
    pcm=np.full(16000*6,.01,dtype="float32")
    return findings,list(companions(rows,findings,tokens,pcm))


@pytest.mark.parametrize("word,basis,confidence",[
    ("奶","firered_ctc_measured",.8),("盾","firered_ctc_measured",.87),("补","firered_ctc_measured",.8),
    ("啊","firered_ctc_measured",.87),("冲","firered_ctc_measured",.9),
    ("停","firered_ctc_measured",.75),("星","interpolated",.98),
    ("星","firered_ctc_measured",.01),("星","firered_ctc_measured",float("nan"))])
def test_never_assign_standalone_game_commands_or_unsupported_words(word,basis,confidence):
    _,extra=sample(word,basis,confidence)
    assert not extra


def test_both_anchors_must_still_be_accepted_at_delivery():
    findings,extra=sample()
    assert len(extra)==1
    inputs=[NS(**item) for item in [findings[2],extra[0],findings[3]]]
    coverage=dict(foreground_evidence=findings+extra)
    assert [r["start_ms"] for r in delivery_lines(inputs,coverage)]==[1000,3200,3800]
    inputs[0].text="人工改写"
    assert [r["start_ms"] for r in delivery_lines(inputs,coverage)]==[3800]
