"""Shared data objects used across recognition, timing, and export stages.

Times here are float seconds of the source audio.  Studio stores cues as
integer milliseconds (projects/studio_project.StudioCue); the conversion is in
studio_project.project_from_runtime_cues.  Formerly ``twobyteasr/models.py``
(these are transcript records, not ML models).
"""

import copy
from dataclasses import asdict, dataclass, field


@dataclass
class SubtitleCue:
    cue_id: int
    start: float
    end: float
    text: str
    timing_locked: bool = False
    speaker: str = "S00"


@dataclass
class WordUnit:
    start: float
    end: float
    text: str
    probability: float


@dataclass
class SpeechSegment:
    segment_id: int
    start: float
    end: float
    text: str
    confidence: float
    words: list
    speaker: str = "S00"
    moss_text: str = ""
    moss_context: str = ""
    firered_llm_text: str = ""
    firered_llm_context: str = ""
    alternate_text: str = ""
    alternate_context: str = ""
    qwen_asr_text: str = ""
    qwen_asr_context: str = ""
    overlapping_speaker_conflict: bool = False
    timing_locked: bool = False
    firered_text: str = ""
    moss_start: float = 0.0
    moss_end: float = 0.0
    firered_start: float = 0.0
    firered_end: float = 0.0
    firered_alignment_confidence: float = 0.0
    qwen_text: str = ""
    qwen_confidence: float = 0.0
    final_text: str = ""
    final_start: float = 0.0
    final_end: float = 0.0
    final_text_owner: str = "MOSS"
    final_timing_owner: str = "MOSS"
    primary_source: str = "moss-host"
    reference_consensus: float = 0.0
    caption_arbitration: dict = field(default_factory=dict)


def serialize_segments(segments):
    return [asdict(segment) for segment in segments]


def deserialize_segments(items):
    result = []
    for item in items or []:
        words = [WordUnit(**word) for word in item.get("words", [])]
        result.append(
            SpeechSegment(
                segment_id=int(item["segment_id"]),
                start=float(item["start"]),
                end=float(item["end"]),
                text=str(item["text"]),
                confidence=float(item.get("confidence", 0.0)),
                words=words,
                speaker=str(item.get("speaker", "S00")),
                moss_text=str(item.get("moss_text", "")),
                moss_context=str(item.get("moss_context", "")),
                firered_llm_text=str(item.get("firered_llm_text", "")),
                firered_llm_context=str(item.get("firered_llm_context", "")),
                alternate_text=str(item.get("alternate_text", "")),
                alternate_context=str(item.get("alternate_context", "")),
                qwen_asr_text=str(item.get("qwen_asr_text", "")),
                qwen_asr_context=str(item.get("qwen_asr_context", "")),
                overlapping_speaker_conflict=bool(
                    item.get("overlapping_speaker_conflict", False)
                ),
                timing_locked=bool(item.get("timing_locked", False)),
                firered_text=str(item.get("firered_text", "")),
                moss_start=float(item.get("moss_start", item.get("start", 0.0)) or 0.0),
                moss_end=float(item.get("moss_end", item.get("end", 0.0)) or 0.0),
                firered_start=float(item.get("firered_start", 0.0) or 0.0),
                firered_end=float(item.get("firered_end", 0.0) or 0.0),
                firered_alignment_confidence=float(item.get("firered_alignment_confidence", 0.0) or 0.0),
                qwen_text=str(item.get("qwen_text", item.get("qwen_asr_text", "")) or ""),
                qwen_confidence=float(item.get("qwen_confidence", 0.0) or 0.0),
                final_text=str(item.get("final_text", item.get("text", "")) or ""),
                final_start=float(item.get("final_start", item.get("start", 0.0)) or 0.0),
                final_end=float(item.get("final_end", item.get("end", 0.0)) or 0.0),
                final_text_owner=str(item.get("final_text_owner", "MOSS") or "MOSS"),
                final_timing_owner=str(item.get("final_timing_owner", "MOSS") or "MOSS"),
                primary_source=str(item.get("primary_source", "moss-host")),
                reference_consensus=float(item.get("reference_consensus", 0.0)),
            )
        )
        if 'caption_arbitration' in item:
            result[-1].caption_arbitration = copy.deepcopy(item['caption_arbitration'])
    return result


_CUE_RECEIPT_FIELDS = (
    'source_spans', 'timing_basis', 'start_timing_basis', 'end_timing_basis',
    'segmentation_language', 'forced_alignment', 'display_handoff', 'display_timing_receipt',
    'grouping_origin', 'grouping_boundary_receipt', 'acoustic_word_spans',
)


def serialize_cues(cues):
    rows=[]
    for cue in cues:
        row=asdict(cue)
        for key in _CUE_RECEIPT_FIELDS:
            if hasattr(cue,key):row[key]=copy.deepcopy(getattr(cue,key))
        rows.append(row)
    return rows


def deserialize_cues(items):
    result=[]
    for item in (items or []):
        cue=SubtitleCue(
            cue_id=int(item["cue_id"]),
            start=float(item["start"]),
            end=float(item["end"]),
            text=str(item["text"]),
            timing_locked=bool(item.get("timing_locked", False)),
            speaker=str(item.get("speaker", "S00")),
        )
        for key in _CUE_RECEIPT_FIELDS:
            if key in item:setattr(cue,key,copy.deepcopy(item[key]))
        result.append(cue)
    return result
