"""Where captions come from: an open project, a ``.2byteproj`` file, SRT, or JSON. Reads only."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path, PureWindowsPath
import re

from .contract import ContractError, Cue, Signal, Source, Term, Word, key_of

_CLOCK = re.compile(r'(\d+):(\d{2}):(\d{2})[,.](\d{1,3})')
_SPEAKER = re.compile(r'^(?:\[([^\]\n]{1,16})\]|([^\s:：，。！？,.!?]{1,12})[:：])\s*(?=\S)')


def content_ids(rows) -> list[str]:
    """Ids for captions that have none: their text and which repeat of it this is.

    A running number would rename every later caption when one line is inserted; the text does not.
    """
    seen: Counter = Counter()
    ids = []
    for text in rows:
        folded = ' '.join(text.split())
        seen[folded] += 1
        ids.append(f't-{key_of(folded, seen[folded])}')
    return ids


def from_srt(text: str, project_id: str, *, speakers: bool = True, **rest) -> Source:
    """``speakers``: read a leading ``名字：`` or ``[名字]`` as the speaker when at least two lines have it."""
    rows = []
    for block in re.split(r'\n\s*\n', text.lstrip('\ufeff').replace('\r\n', '\n').strip()):
        lines = block.split('\n')
        at = next((index for index, line in enumerate(lines) if '-->' in line), None)
        if at is None:
            continue
        times = _CLOCK.findall(lines[at])
        if len(times) < 2:
            raise ContractError(f'SRT 时间码无法读取：{lines[at][:60]}')
        start, end = (int(h) * 3_600_000 + int(m) * 60_000 + int(s) * 1000 + int(ms.ljust(3, '0'))
                      for h, m, s, ms in times[:2])
        body = ' '.join(re.sub(r'<[^>]+>|\{\\[^}]*\}', '', line).strip() for line in lines[at + 1:]).strip()
        if body and end > start:
            rows.append((start, end, body))
    names = Counter(match.group(1) or match.group(2) for _, _, body in rows if (match := _SPEAKER.match(body)))
    parsed = []
    for start, end, body in rows:
        match, name = _SPEAKER.match(body) if speakers else None, ''
        if match and names[match.group(1) or match.group(2)] >= 2:
            name, body = match.group(1) or match.group(2), body[match.end():]
        parsed.append((start, end, name, body))
    ids = content_ids([body for *_, body in parsed])
    return Source.build(project_id, [Cue(cue_id, start, end, body, name)
                                     for cue_id, (start, end, name, body) in zip(ids, parsed)], **rest)


def from_json(payload, project_id: str = '') -> Source:
    """``{"project_id", "title", "game", "duration_ms", "terms": [{text, category, aliases}],
    "signals": [{kind, start_ms, end_ms, value}], "cues": [{id, start_ms, end_ms, text, speaker, words}]}``"""
    if not isinstance(payload, dict) or not isinstance(payload.get('cues'), list):
        raise ContractError('JSON 里没有 cues 列表')
    try:
        cues = [Cue(str(row['id']), int(row['start_ms']), int(row['end_ms']), str(row['text']),
                    str(row.get('speaker') or ''), tuple(Word(str(word['text']), int(word['start_ms']), int(word['end_ms']))
                                                         for word in row.get('words') or ()))
                for row in payload['cues']]
        terms = [Term(str(row['text']), str(row.get('category') or 'other'), tuple(map(str, row.get('aliases') or ())))
                 for row in payload.get('terms') or ()]
        signals = [Signal(str(row['kind']), int(row['start_ms']), int(row['end_ms']), float(row.get('value') or 0))
                   for row in payload.get('signals') or ()]
    except (KeyError, TypeError, ValueError) as exc:
        raise ContractError(f'JSON 字幕的字段缺少或类型不对：{exc}') from None
    return Source.build(project_id or str(payload.get('project_id') or 'untitled'), cues,
                        duration_ms=payload.get('duration_ms') or 0, terms=terms, signals=signals,
                        title=str(payload.get('title') or ''), game=str(payload.get('game') or ''),
                        genre=str(payload.get('genre') or ''), clock=str(payload.get('clock') or 'timeline'))


def from_project(project, *, game: str = '', terms=(), signals=(), words: bool = True, cues=None) -> Source:
    """The captions of an open Studio project as they stand on its timeline. The project is not changed.

    Call it on the thread that owns the project; the returned ``Source`` is frozen and safe to hand to a
    worker. Word times are taken only when the project has measured ones, and only for captions that contain
    one of ``terms``: nothing else in the result uses them, and aligning thousands of captions is slow.
    ``cues``: the project's timeline captions, from a caller that already has them.
    """
    from ...timeline.studio_edit_sequence import projected_cues, timeline_duration_ms
    names = {speaker.id: speaker.name for speaker in project.speakers}
    measured = _measured_words(project, terms) if words and terms else lambda cue: ()
    rows = [Cue(str(cue.id), int(cue.start_ms), int(cue.end_ms), str(cue.text),
                str(names.get(cue.speaker_id) or cue.speaker_id or ''), measured(cue))
            for cue in (projected_cues(project, domain='timeline') if cues is None else cues) if int(cue.end_ms) > int(cue.start_ms)]
    return Source.build(project.project_id, rows, duration_ms=int(timeline_duration_ms(project) or 0),
                        # A project can be opened on another system than the one that wrote its path. The name goes to a
                        # model, its folders must not; this kind of path splits at both slashes.
                        title=PureWindowsPath(project.media.path).stem, game=game,
                        terms=terms, signals=signals)


def _measured_words(project, terms):
    from ...recognition.cue_word_alignment import MEASURED_ALIGNMENTS, cue_words
    from ...timeline.studio_edit_sequence import source_cue_id_of
    names = tuple(name for term in terms for name in (term.text, *term.aliases) if name)
    originals = {cue.id: cue for cue in project.cues}

    def words(cue):
        if not any(name in cue.text for name in names):
            return ()
        rows, reason = cue_words(project, cue, source_cue=originals.get(source_cue_id_of(cue.id), cue))
        if reason and reason not in MEASURED_ALIGNMENTS:
            return ()
        return tuple(Word(row.text, int(row.start_ms), int(row.end_ms)) for row in rows or ()
                     if int(row.end_ms) > int(row.start_ms))
    return words


def load(path, *, project_id: str = '', game: str = '', terms=()) -> Source:
    path = Path(path)
    suffix = path.suffix.casefold()
    if suffix == '.srt':
        return from_srt(path.read_text(encoding='utf-8-sig'), project_id or path.stem, title=path.stem,
                        game=game, terms=terms)
    if suffix == '.json':
        try:
            return from_json(json.loads(path.read_text(encoding='utf-8-sig')), project_id)
        except json.JSONDecodeError as exc:
            raise ContractError(f'{path.name} 不是有效的 JSON：{exc}') from None
    if suffix == '.2byteproj':
        from ...projects.studio_project import load_project
        return from_project(load_project(path), game=game, terms=terms)
    raise ContractError(f'不支持 {suffix or path.name}，请用 .srt、.json 或 .2byteproj')
