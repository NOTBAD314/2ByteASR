"""What a caption's word times need to know of the recognition evidence, without its rows.

A caption keeps its measured words in its own receipt. Of the evidence rows the reader
(``cue_word_alignment._independent_words``) only asks whether a word's source still exists, whether
it was measured or merely spread over the line for display, and whether it is the caption's own
alignment. A render revision leaves the rows out (tens of MB on a long recording) and carries this
one answer for each, so frames prepared for playback show the words the export writes, and none
where the export writes none.
"""
from .cue_forced_alignment import is_cue_alignment_row
from .word_timing_provenance import estimate_without_acoustic_words

MEASURED = ""
ESTIMATED = "estimated"
ALIGNED = "aligned"
# The least row the reader answers the same way for. Read-only, shared by every reference.
_STAND_INS = {
    MEASURED: {},
    ESTIMATED: {"caption_arbitration": {"word_timing": {"basis": "uniform_display_estimate"}}},
    ALIGNED: {"cue_alignment": {}},
}


def source_kind(row) -> str:
    if is_cue_alignment_row(row):
        return ALIGNED
    try:
        return ESTIMATED if estimate_without_acoustic_words(row) else MEASURED
    except (AttributeError, TypeError, ValueError):
        return ESTIMATED        # a damaged row proves no word time, and must not stop an edit


def stand_in_evidence(kinds) -> dict:
    """``asr_evidence`` for a project built from ``(reference, kind)`` pairs."""
    return {reference: _STAND_INS[kind] for reference, kind in kinds}
