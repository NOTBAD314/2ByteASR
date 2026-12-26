"""「先别剪」 of the 文稿粗剪: marked captions that belong to something the cut keeps, worked out on this computer.

The AI pass reads a few minutes at a time, so it cannot know that a dull line at minute 5 is the dare the shout at
minute 95 answers. ``media/understanding`` reads the whole film; this module hands it the captions on the timeline and
turns ``rough_cut.reminders`` into what the panel lists. It only reminds: nothing here changes a mark or a cut.

Plain data in and out, no Qt: ``Captions`` belongs on the thread that owns the project, ``read`` may run off it.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..media.understanding import rough_cut
from ..media.understanding.contract import Understanding
from . import chapter_content as content
from .ai_rough_cut import BACKGROUND_SPEAKER_IDS, _lookup_mark, _project_timeline_cues, get_rough_cut_marks

# Why each kind of ``rough_cut.REMINDERS`` is listed. ``{time}``: where the other half is.
WHY = {
    'goal': '这句说了目标，不留的话 {time} 的结果会看不懂',
    'result': '这是目标的结果，剪掉就不知道后来怎么样了',
    'story': '目标和达成的那一刻都会剪掉',
    'change': '先有这里的准备，才有 {time} 那一段',
    'set_up': '{time} 的笑点靠这里铺垫',
    'punch': '和 {time} 是同一个笑点，拆开就不好笑了',
    'old_joke': '{time} 又提到这个梗，这里是它的出处',
    'question': '{time} 的回答会留下，问题却剪掉了',
    'answer': '{time} 的问题会留下，回答却剪掉了',
}


@dataclass(frozen=True)
class Reminder:
    ms: int
    cue_ids: tuple[str, ...]        # the marked captions it is about
    lines: tuple[str, ...]          # their words
    kind: str                       # a key of ``WHY``
    because_ms: int = -1            # where the other half is


class Captions:
    """The captions on the timeline as they stand, without the game's own voices: the story is the streamer's."""

    def __init__(self, project):
        self.cues = [cue for cue in _project_timeline_cues(project)
                     if cue.speaker_id not in BACKGROUND_SPEAKER_IDS and str(cue.text).strip() and cue.end_ms > cue.start_ms]
        self.key = tuple((cue.id, cue.start_ms, cue.end_ms, cue.speaker_id, cue.text) for cue in self.cues)

    def source(self, project):
        return content.source_of(project, self.cues)

    def marked(self, project) -> list[str]:
        marks = get_rough_cut_marks(project)
        return [cue.id for cue in self.cues if (_lookup_mark(marks, cue.id) or {}).get('keep') is False]


def read(source) -> Understanding:
    return content.analyze(source)


def readable(result: Understanding) -> bool:
    """False when the rules cannot tell anything about these captions, so that silence means nothing."""
    return content.in_chinese(result)


def poorly_read(result: Understanding) -> bool:
    return content.poorly_read(result)


def reminders(result: Understanding, marked) -> list[Reminder]:
    cues = {cue.id: cue for cue in result.cues}
    return [Reminder(cues[row.cue_ids[0]].start_ms, tuple(row.cue_ids), tuple(' '.join(cues[cue_id].text.split()) for cue_id in row.cue_ids),
                     row.kind, cues[row.because].start_ms if row.because else -1)
            for row in rough_cut.reminders(result, marked)]
