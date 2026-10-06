# SPDX-License-Identifier: GPL-3.0-only
"""Acoustic words retain streaming text; unaligned text keeps chunk ranges."""
def content(text):
    return ''.join(c for c in str(text) if c.isalnum())

def exact_tokens(row,tokens):
    tokens=tokens or []
    selected=[token for token in tokens if token['start']>=row['start']-.05 and token['end']<=row['end']+.05]
    return selected if content(''.join(token.get('text','') for token in selected))==content(row['text']) else []

def grouping(segments,tokens,legacy,**kwargs):
    aligned=[s for s in segments if s.words];coarse=[s for s in segments if not s.words]
    cues=legacy.group_subtitles(aligned,firered_tokens=tokens,**kwargs) if aligned else []
    for s in coarse:
        cues.append(legacy.SubtitleCue(0,s.start,s.end,s.text,timing_locked=True,speaker=s.speaker))
        legacy.add_review_item(s.start,'VibeVoice 块级时间待对齐','无可靠字词对齐，保留官方流式块范围；不生成均分字戳。',priority=2)
    cues.sort(key=lambda c:(c.start,c.end))
    for index,cue in enumerate(cues):cue.cue_id=index+1
    return cues
