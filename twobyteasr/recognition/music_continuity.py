"""Conservative satellite cues of an already supported background music run."""
from difflib import SequenceMatcher
from bisect import bisect_left
import math

from .speech_coverage import _content

# Quiet, short commands can be surrounded by music too.
_CALLS = frozenset("跑冲衝走退停闪閃躲撤救打殺杀等快慢别別防攻开開关關跳蹲拉推追守换換放进進左右前后後奶盾补補挡擋救躲趴捡撿射瞄炸丢丟拆封放技能顶頂快慢撤逃转轉抢搶")


def _syllables_match(row):
    from ..subtitle_rules.text_similarity import phonetic_text
    a,b=_content(row["text"]),_content(row["firered_text"])
    return (6<=len(a)==len(b) and SequenceMatcher(None,a,b).ratio()>=.4
            and SequenceMatcher(None,phonetic_text(a),phonetic_text(b)).ratio()>=.7)


def _grid(independent):
    """Keep the original timing basis. A low segment score can veto a
    promotion, but cannot serve as another vote for a particular word."""
    ordered=sorted(((float(t["start"])+float(t["end"]))/2,i,t)
                   for i,t in enumerate(independent)
                   if t.get("start") is not None and t.get("end") is not None)
    times=[point for point,_,_ in ordered]
    def measured(row):
        from .asr_schema import firered_text
        left=bisect_left(times,row["start"]-.1)
        right=bisect_left(times,row["end"]+.1)
        tokens=[t for _,_,t in ordered[left:right]]
        for t in tokens:
            value=t.get("confidence")
            if (t.get("timing_basis")!="firered_ctc_measured"
                    or value is not None and (not math.isfinite(value) or value<.2)):
                return []
        if _content("".join(firered_text(t.get("text")) for t in tokens))!=_content(
                row.get("firered_text",row["text"])):
            return []
        return tokens
    return measured


def _bridge(rows,run,anchor,measured,pcm):
    """A short primary must have its own measured word, not just two neighbours."""
    from ..glossary.adaptive_intent import PARTICLE
    from .recording_corrections import _PARTICLES
    from .recording_foreground import _frames,_levels
    import numpy as np

    mid=[r for r in rows if run["end"]<=r["start"]<anchor["start"]]
    if len(mid)!=1:
        return
    row=mid[0]
    a,b=row["start"],row["end"]
    text=_content(row["text"])
    if (not .25<=b-a<=.5 or b>anchor["start"] or len(text)!=1 or not "\u4e00"<=text<="\u9fff"
            or text in _PARTICLES or text in _CALLS or PARTICLE.search(text) or row.get("overlapping_speaker_conflict")
            or str(row.get("speaker","")).startswith("RECOVERY_")):
        return
    tokens=measured(row)
    if len(tokens)!=1:
        return
    word=tokens[0]
    if (word.get("timing_basis")!="firered_ctc_measured" or _content(word.get("text"))!=text
            or abs(a-word["start"])>.08 or abs(b-word["end"])>.08):
        return
    levels=_levels(_frames(pcm,a,b))
    if len(levels)<5 or not np.isfinite(levels).all():
        return
    peak=float(levels.max())
    if (not -5<=peak-run["acoustic"]["peak_db"]<=0
            or np.percentile(levels,95)-np.percentile(levels,5)>3):
        return
    return dict(kind="background_candidate",origin="music_run",action="lyrics_lane",start=a,end=b,
                text=row["text"],sources=[dict(start=a,end=b,text=row["text"],origin="primary")],
                evidence_end=anchor["end"],acoustic=dict(run["acoustic"],peak_db=peak))


def companions(rows,findings,independent,pcm):
    """No companion survives if either original anchor fails final attribution."""
    anchors={f["end"]:f for f in findings if f["action"]=="lyrics_lane" and f["origin"]=="api_gap"}
    measured=None
    evidence={f["start"]:f for f in findings if f["origin"]!="music_run"}
    seen=set()
    for run in findings:
        if run["origin"]!="music_run" or run["action"]!="lyrics_lane":
            continue
        anchor=anchors.get(run["evidence_end"])
        bed=run["acoustic"]
        if (not anchor or bed["layered"]<.95 or bed["flatness"]>.05 or bed["contrast_db"]<18
                or _content(anchor["text"])!=_content(anchor["firered_text"])):
            continue
        if measured is None:
            measured=_grid(independent)
        if not measured(anchor) or not all(part["start"] in evidence and measured(evidence[part["start"]])
                                           for part in run["sources"]):
            continue
        dependencies=[run["start"],anchor["start"]]
        bridge=_bridge(rows,run,anchor,measured,pcm)
        if bridge and bridge["start"] not in seen:
            seen.add(bridge["start"])
            yield dict(bridge,requires=dependencies)
        for candidate in findings:
            if (candidate["origin"]!="api_gap" or candidate["action"]!="review"
                    or candidate["start"] in seen or candidate.get("overlap")
                    or not 0<=run["start"]-candidate["end"]<=8):
                continue
            sound=candidate["acoustic"]
            if (sound["layered"]<.95 or sound["flatness"]>.06 or sound["contrast_db"]<20
                    or abs(sound["peak_db"]-bed["peak_db"])>2 or not _syllables_match(candidate)
                    or not measured(candidate)):
                continue
            if any(r.get("overlapping_speaker_conflict") for r in rows
                   if candidate["start"]<=r["start"]<candidate["end"]):
                continue
            seen.add(candidate["start"])
            yield dict(candidate,action="lyrics_lane",requires=dependencies,evidence_end=candidate["end"],
                       sources=[dict(start=candidate["start"],end=candidate["end"],
                                     text=candidate["text"],origin="api_gap")])
