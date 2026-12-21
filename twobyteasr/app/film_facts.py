"""新手教学: what a film is like right now, read without changing it (2026-12-21).

``read_page`` reads the project open in the workbench on the GUI thread (frozen rows only; nothing here borrows the
captions, so saving stays as light as before). ``read_file`` reads a project file and belongs on a worker thread.
From the facts: which steps of a recipe are done, and what is worth telling (``things``). No Qt here.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import mmap
from pathlib import Path
import re

from .film_recipes import Kind

LONG_GAP_MS, BIG_WORDS, SECTION_FROM_MS = 2000, 10, 8 * 60_000
OTHERS = frozenset({'GAME_BACKGROUND', 'SUBTITLES'})        # captions that belong to nobody who speaks
_LOUD = re.compile(r'哈哈|笑死|救命|卧槽|我靠|天哪|天啊|不是吧|差一点|差点|完了|太强|离谱|绝了|牛啊|好家伙|赢了|输了|'
                   r'やばい|すごい|まじ|うそ|omg|wow|no way', re.I)
_ENDS_LOUD = re.compile(r'[！!]\s*$')


@dataclass(frozen=True)
class Row:
    id: str
    start_ms: int
    end_ms: int
    text: str
    speaker: str
    effect: str = 'none'
    look: str = ''               # the colour its letters have
    marked: bool = False         # some of its words were made to stand out


@dataclass(frozen=True)
class Wrong:
    wrong: str
    right: str
    rows: tuple[Row, ...]
    known: bool = False          # the library already knows it (else: the user corrected it by hand before)

    @property
    def count(self) -> int:
        return sum(row.text.count(self.wrong) for row in self.rows)


@dataclass
class Facts:
    path: str = ''
    project_id: str = ''
    name: str = ''
    live: bool = False                                   # read from the workbench, not from the file
    duration_ms: int = 0
    rows: tuple[Row, ...] = ()
    names: dict = field(default_factory=dict)            # speaker id -> name, those who speak
    nameless: tuple[str, ...] = ()                       # speaker ids still called S00 / 说话人 1
    wrong: tuple[Wrong, ...] = ()
    doubtful: tuple[Row, ...] = ()
    glossaries: int = 0
    text_layers: int = 0
    cut: bool = False
    music: int = 0
    ducking: bool = False
    stems: bool = False
    chapters: int = 0
    translated: int = 0
    timed_words: int = 0
    karaoke: bool = False
    exported: bool = False

    @property
    def speakers(self) -> list[str]:
        """Who speaks at least a little, the busiest first."""
        counted = Counter(row.speaker for row in self.rows if row.speaker in self.names)
        least = max(3, sum(counted.values()) // 50)
        return [key for key, count in counted.most_common() if count >= least] or list(counted)[:1]

    def look(self, speaker: str) -> str:
        """The colour most of ``speaker``'s captions have."""
        looks = Counter(row.look for row in self.rows if row.speaker == speaker)
        return looks.most_common(1)[0][0] if looks else ''


# ---------------------------------------------------------------- the rows
def _get(value, name):
    if value is None:
        return None
    if hasattr(value, 'thaw'):
        value = value.thaw()
    if hasattr(value, 'get'):
        return value.get(name)
    pairs = getattr(value, 'items', None)
    if isinstance(pairs, tuple):                 # a frozen caption keeps its dictionaries as pairs
        return next((item for key, item in pairs if key == name), None)
    return getattr(value, name, None)


def _colour(cue, styles: dict, speakers: dict) -> str:
    """The colour of a caption's letters: its own, else its style's, else its speaker's style."""
    own = _get(cue, 'appearance_override')
    if own:
        for part in (own, _get(own, 'original')):
            value = _get(part, 'primary_color')
            if value:
                return str(value).lower()
    for key in (_get(cue, 'base_preset_id'), _get(cue, 'style_id'), speakers.get(_get(cue, 'speaker_id'))):
        if key and key != 'default' and key in styles:
            return styles[key]
    return styles.get('default', '')


def _rows(cues, styles, speakers) -> tuple[Row, ...]:
    return tuple(Row(str(_get(cue, 'id') or ''), int(_get(cue, 'start_ms') or 0), int(_get(cue, 'end_ms') or 0),
                     str(_get(cue, 'text') or ''), str(_get(cue, 'speaker_id') or ''),
                     str(_get(cue, 'effect_id') or 'none'), _colour(cue, styles, speakers),
                     bool(_get(_get(cue, 'appearance_override'), 'text_marks'))) for cue in cues)


def _people(speakers, rows) -> tuple[dict, tuple[str, ...]]:
    from ..studio.studio_finish_flow import is_anonymous_speaker_name
    here = {row.speaker for row in rows}
    names, nameless, listed = {}, [], set(OTHERS)
    for item in speakers or ():
        key = str(_get(item, 'id') or '')
        listed.add(key)
        if key in OTHERS or key not in here or _get(item, 'hidden'):
            continue
        names[key] = str(_get(item, 'name') or key)
        if is_anonymous_speaker_name(names[key], key):
            nameless.append(key)
    for key, count in Counter(row.speaker for row in rows if row.speaker and row.speaker not in listed).items():
        if count > 2:                       # captions of a voice the list of speakers does not have
            names[key] = key
            nameless.append(key)
    return names, tuple(nameless)


def wrong_names(rows, learned=(), terms=()) -> tuple[Wrong, ...]:
    """Spellings that are still wrong in this film. ``learned``: (wrong, right) the user corrected by hand before;
    ``terms``: library rows (``term``, ``aliases``). A wrong form that is part of the right one is not counted."""
    pairs = [(wrong, right, False) for wrong, right in learned]
    pairs += [(alias, row['term'], True) for row in terms for alias in row.get('aliases') or () if len(alias) >= 2]
    found, seen = [], set()
    everything = '\n'.join(row.text for row in rows)
    for wrong, right, known in pairs:
        if not wrong or not right or wrong in right or wrong in seen or wrong not in everything:
            continue
        seen.add(wrong)
        found.append(Wrong(wrong, right, tuple(row for row in rows if wrong in row.text), known))
    return tuple(sorted(found, key=lambda item: -item.count))


def _learned(store) -> list[tuple[str, str]]:
    try:
        rows = (store._load() if hasattr(store, '_load') else store.load()).get('candidates') or []
    except Exception:  # noqa: BLE001 - no evidence file yet, or it is being written
        return []
    rows = [row for row in rows if row.get('status') in ('pending', 'collecting') and int(row.get('occurrence_count') or 0) >= 2]
    rows.sort(key=lambda row: -int(row.get('occurrence_count') or 0))
    return [(str(row.get('original_term') or ''), str(row.get('corrected_term') or '')) for row in rows]


def own_terms(ids) -> list[dict]:
    """The words the user wrote into these libraries (the built-in thousands are for recognition)."""
    from ..glossary.scheme_glossary import library_rows
    rows = []
    for key in list(ids)[:6]:
        rows.extend(row for row in library_rows(key) if not row.get('builtin'))
    return rows[:2000]


# ---------------------------------------------------------------- reading
def read_page(page, *, exported: bool = False, terms=None) -> Facts | None:
    """The project open in the workbench. ``exported`` and ``terms`` (the user's own library words) come from
    outside, because both read other files."""
    from ..playback.chapter_progress_bar import normalized
    from ..projects.document_read import read_records, read_records_only, read_value
    from ..subtitle_rules.current_issues import published_issue_view
    from ..subtitle_rules.karaoke_timing import status as timing
    from ..timeline.audio_keyframes import lane_record
    from ..timeline.content_text import has_text
    from ..timeline.studio_edit_sequence import sequence_of
    project = getattr(page, 'project', None)
    if project is None:
        return None
    tree = read_records_only(project)
    styles = {style.id: str(style.primary_color).lower() for style in project.styles}
    rows = _rows(tree, styles, {item.id: item.style_id for item in project.speakers})
    names, nameless = _people(project.speakers, rows)
    ids = library_ids(page)
    levels = published_issue_view(project).levels
    metadata = {asset.asset_id: getattr(asset, 'audio_metadata', None) or {} for asset in project.media_pool}
    effects = {row.effect for row in rows} - {'none', ''}
    return Facts(
        path=str(getattr(page, 'project_path', '') or ''), project_id=str(project.project_id), name=project_name(page),
        live=True, duration_ms=int(project.media.duration_ms or 0), rows=rows, names=names, nameless=nameless,
        wrong=wrong_names(rows, _learned(getattr(page, '_learning_store', None)), own_terms(ids) if terms is None else terms),
        doubtful=tuple(row for row in rows if levels.get(row.id) in ('high', 'suggested')), glossaries=len(ids),
        text_layers=sum(has_text(clip.effects or {}) for track in project.video_tracks for clip in track.clips),
        cut=not sequence_of(project).is_identity(),
        music=sum(1 for track in project.audio_tracks if any(_music(clip, metadata) for clip in track.clips)),
        ducking=any(bool((lane_record(project, track.id) or {}).get('duck')) for track in project.audio_tracks),
        stems=any(item.get('stem_role') for item in metadata.values())
        or bool(read_value(project, 'studio_state', 'audio_stem_replacements')),
        chapters=len((normalized(read_value(project, 'studio_state', 'chapter_bar')) or {}).get('chapters') or ()),
        translated=sum(1 for record in read_records(project).values() if str(_get(record, 'text') or '').strip()),
        timed_words=sum(1 for row in tree if timing(row) == 'ok'),
        karaoke=any('karaoke' in _word_type(project, key) for key in effects), exported=exported)


def library_ids(page) -> list[str]:
    """The libraries this film uses: its own, else those chosen on the home page."""
    from ..studio.studio_finish_flow import project_glossaries
    return project_glossaries(page)[0]


def _music(clip, metadata: dict) -> bool:
    """A sound of its own: not the sound of a film clip, not an AI voice."""
    return not _get(clip, 'linked_video_clip_id') and not metadata.get(_get(clip, 'asset_id'), {}).get('dub_role')


def _word_type(project, key: str) -> str:
    try:
        from ..caption_style.word_animation import word_part
        return str((word_part(project.effects.get(key)) or {}).get('type') or '')
    except Exception:  # noqa: BLE001 - an effect of a newer version
        return ''


def project_name(page) -> str:
    from ..projects.document_read import read_value
    path = str(getattr(page, 'project_path', '') or '')
    return str(read_value(page.project, 'studio_state', 'project_name') or '') or Path(path).stem


_SCHEMA = {'project_id': True, 'media': True, 'cues': True, 'speakers': True, 'styles': True, 'glossary_ids': True,
           'edit_sequence': True, 'audio_tracks': True, 'video_tracks': True, 'media_pool': True,
           'studio_state': {'project_name': True, 'chapter_bar': True, 'audio_keyframes': True, 'audio_stem_replacements': True},
           'generation_metadata': {'translation_records': True}}


def read_file(path, name: str = '', *, store=None, library_ids=()) -> Facts:
    """A project file, on a worker thread. What only the open project knows (doubtful lines) is left out."""
    from ..playback.chapter_progress_bar import normalized
    from ..projects.project_summary import JsonProjection
    from ..timeline.content_text import has_text
    with Path(path).open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        reader = JsonProjection(data)
        saved, _end = reader.project(reader.space(3 if data[:3] == b'\xef\xbb\xbf' else 0), _SCHEMA)
    state, media = saved.get('studio_state') or {}, saved.get('media') or {}
    speakers = [item for item in saved.get('speakers') or () if isinstance(item, dict)]
    styles = {str(item.get('id')): str(item.get('primary_color') or '').lower() for item in saved.get('styles') or ()}
    rows = _rows(saved.get('cues') or (), styles, {item.get('id'): item.get('style_id') for item in speakers})
    names, nameless = _people(speakers, rows)
    ids = [str(key) for key in saved.get('glossary_ids') or () if key] or [str(key) for key in library_ids]
    parts = [part for part in (saved.get('edit_sequence') or {}).get('segments') or () if isinstance(part, dict)]
    length = int(media.get('duration_ms') or 0)
    kept = sum(max(0, int(part.get('timeline_out_ms') or 0) - int(part.get('timeline_in_ms') or 0)) for part in parts)
    metadata = {item.get('asset_id'): item.get('audio_metadata') or {} for item in saved.get('media_pool') or ()}
    records = ((saved.get('generation_metadata') or {}).get('translation_records') or {}).get('records') or {}
    return Facts(
        path=str(path), project_id=str(saved.get('project_id') or ''),
        name=name or str(state.get('project_name') or '') or Path(path).stem, duration_ms=length, rows=rows,
        names=names, nameless=nameless, wrong=wrong_names(rows, _learned(store), own_terms(ids)), glossaries=len(ids),
        text_layers=sum(has_text(clip.get('effects') or {}) for track in saved.get('video_tracks') or ()
                        for clip in track.get('clips') or ()),
        cut=len(parts) > 1 or bool(parts) and abs(kept - length) > 200,
        music=sum(1 for track in saved.get('audio_tracks') or () if any(_music(clip, metadata) for clip in track.get('clips') or ())),
        ducking=any(bool(lane.get('duck')) for lane in _dicts(state.get('audio_keyframes'))),
        stems=any(item.get('stem_role') for item in metadata.values()) or bool(state.get('audio_stem_replacements')),
        chapters=len((normalized(state.get('chapter_bar')) or {}).get('chapters') or ()),
        translated=sum(1 for record in records.values() if str(_get(record, 'text') or '').strip()))


def _dicts(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _dicts(item)


def was_exported(rows) -> bool:
    """From ``project_stage_history.recent_stages``: a film or its subtitles were written, not by recognition itself."""
    return any(row.get('stage') == 'export' and row.get('outcome') == 'completed' and row.get('source') != 'recognition_pipeline'
               and any(int(value or 0) for value in (row.get('counts') or {}).values()) for row in rows or ())


# ---------------------------------------------------------------- which steps are done
def is_done(step: str, facts: Facts) -> bool:
    """Only what can be seen in the project; the rest (a cover, a name nobody wrote down) the user ticks."""
    if step == 'captions':
        return bool(facts.rows)
    if not facts.rows:
        return False
    speakers = facts.speakers
    if step == 'colours':
        return len(speakers) < 2 or len({facts.look(key) for key in speakers[:4]}) == len(speakers[:4])
    if step == 'people':
        return not facts.nameless or len(speakers) < 2
    if step == 'big':
        return facts.text_layers > 0 or any(row.marked for row in facts.rows)
    if step in ('highlights', 'trim'):
        return facts.cut
    if step == 'pauses':
        return not gaps(facts)
    if step == 'duck':
        return facts.ducking
    if step == 'stems':
        return facts.stems
    if step == 'sections':
        return facts.chapters > 0
    if step == 'terms':
        return facts.glossaries > 0 and not facts.wrong
    if step == 'translate':
        return facts.translated > 0
    if step == 'hop':
        return sum(row.effect not in ('none', '') for row in facts.rows) * 2 > len(facts.rows)
    if step == 'lyrics':
        return facts.timed_words > 0
    if step == 'karaoke':
        return facts.karaoke
    return step in ('export', 'cover', 'tall') and facts.exported


def progress(kind: Kind, facts: Facts, ticked=()) -> tuple[list[bool], int]:
    """([done] per step, the step to do now); -1 when there is nothing left to do.

    A film that was exported is finished: a step nobody ticked (the names, a cover) no longer holds it up, only a
    step something is really still missing in."""
    done = [step.id in ticked or is_done(step.id, facts) for step in kind.steps]
    if facts.exported:
        told = {item.step for item in things(facts)}
        done = [ready or step.id not in told for ready, step in zip(done, kind.steps)]
    return done, next((index for index, ready in enumerate(done) if not ready), -1)


def gaps(facts: Facts) -> list[tuple[int, int]]:
    """Where nobody says anything for two seconds or more, between two captions."""
    if facts.cut:
        return []                     # the rows stand in the time of the source; what was cut is not a pause
    found, end = [], None
    for row in sorted(facts.rows, key=lambda row: row.start_ms):
        if end is not None and row.start_ms - end >= LONG_GAP_MS:
            found.append((end, row.start_ms))
        end = max(end or 0, row.end_ms)
    return found


def loud_lines(facts: Facts, most: int = 4) -> list[Row]:
    """Short, loud lines, some distance apart: the ones worth big letters."""
    def weight(row):
        if not 1 < len(re.sub(r'\W', '', row.text)) <= BIG_WORDS:
            return 0
        return 2 * bool(_LOUD.search(row.text)) + bool(_ENDS_LOUD.search(row.text))
    picked: list[Row] = []
    for row in sorted((row for row in facts.rows if weight(row)), key=lambda row: (-weight(row), row.start_ms)):
        if all(abs(row.start_ms - other.start_ms) >= 20_000 for other in picked):
            picked.append(row)
        if len(picked) >= most:
            break
    return sorted(picked, key=lambda row: row.start_ms)


# ---------------------------------------------------------------- what is worth telling
@dataclass(frozen=True)
class Thing:
    """One finding about this film. The texts are source text; ``values`` go into all of them (``tr(text, **values)``)."""
    key: str
    step: str                                 # the step it belongs to
    title: str
    note: str
    values: dict = field(default_factory=dict)
    rows: tuple[Row, ...] = ()
    swap: tuple[str, str] = ('', '')          # shown struck out and replaced in the rows
    act: str = ''                             # the button that does it, or goes where it is done
    learn: str = ''                           # the button that only shows where, when ``act`` does it at once
    say: str = ''


def _clock(ms: int) -> str:
    seconds = max(0, round(ms / 1000))
    return f'{seconds // 60}:{seconds % 60:02d}'


def things(facts: Facts) -> list[Thing]:
    if not facts.rows:
        return []
    found = []
    for item in facts.wrong[:3]:
        found.append(Thing('wrong:' + item.wrong, 'names', '「{right}」有 {count} 处写成了「{wrong}」',
                           '改一次全片都对，顺手记进术语库，下一期也不会错。',
                           dict(right=item.right, wrong=item.wrong, count=item.count), item.rows, (item.wrong, item.right),
                           '把 {count} 处一次改完', '教我自己改', '先改这个最省事。后面校对时，就不会一直被它打断。'))
    if facts.doubtful:
        found.append(Thing('doubtful', 'names', '有 {count} 句我拿不准', '听一遍，对了就按 Enter，下一句会自己过来。',
                           dict(count=len(facts.doubtful)), facts.doubtful[:6], act='带我听这 {count} 句',
                           say='不用从头看到尾，只听这几句就够了。'))
    speakers = facts.speakers
    if len(speakers) > 1 and facts.nameless:
        found.append(Thing('nameless', 'people', '有 {count} 个人还没有名字', '改好名字点「记住名字」，下一期直接套用。',
                           dict(count=len(facts.nameless)), _first_lines(facts, facts.nameless), act='去改名字',
                           say='听一句就知道是谁了。'))
    if len(speakers) > 1 and not is_done('colours', facts):
        same = same_look(facts)
        found.append(Thing('colours', 'colours', '「{first}」和「{second}」的字是同一种颜色', '一人一种颜色，看的人不用猜是谁在说。',
                           dict(first=facts.names[same[0]], second=facts.names[same[1]]), _first_lines(facts, same),
                           act='帮我分开颜色', learn='教我自己改', say='不喜欢换上的颜色，按 Ctrl+Z 就回来了。'))
    loud = loud_lines(facts)
    if loud and not is_done('big', facts):
        found.append(Thing('loud', 'big', '这几句适合放大', '挑一句就好，全都放大反而看不出重点。', {}, tuple(loud),
                           act='给第一句做大字', say='你觉得哪一句最好笑？点那一句，我带你过去。'))
    quiet = gaps(facts)
    if quiet:
        found.append(Thing('gaps', 'pauses', '有 {count} 段没人说话', '一共 {length}，剪短一点会更紧凑。',
                           dict(count=len(quiet), length=_clock(sum(end - start for start, end in quiet))), act='看看哪些能剪',
                           say='先试听再剪，剪错了也能退回来。'))
    if facts.music and not facts.ducking and not facts.stems:
        found.append(Thing('music', 'duck', '有人说话时，音乐没有变小', '打开自动闪避，说话时音乐会自己让开。',
                           act='去打开自动闪避'))
    if facts.duration_ms >= SECTION_FROM_MS and not facts.chapters:
        found.append(Thing('sections', 'sections', '这支片有 {length}，还没有分段', '分好段，看的人能直接跳到想看的地方。',
                           dict(length=_clock(facts.duration_ms)), act='打开章节向导'))
    missing = len(facts.rows) - facts.translated
    if facts.translated and missing > 0:
        found.append(Thing('untranslated', 'translate', '有 {count} 句还没有翻译', '只补这几句，翻好的不会动。',
                           dict(count=missing), act='去补翻译'))
    if not facts.glossaries:
        found.append(Thing('library', 'terms', '还没告诉它这是什么内容', '选好游戏、番剧或课程，下次识别名字会照着写。', act='去选内容'))
    return found


def same_look(facts: Facts) -> tuple[str, str]:
    """Two people whose captions look alike, the busiest first."""
    speakers = facts.speakers[:4]
    return next((one, other) for at, one in enumerate(speakers) for other in speakers[at + 1:] if facts.look(one) == facts.look(other))


def _first_lines(facts: Facts, speakers) -> tuple[Row, ...]:
    rows, wanted = [], {key: max(2, 6 // max(1, len(speakers))) for key in speakers}
    for row in facts.rows:
        if wanted.get(row.speaker, 0) > 0 and len(row.text) > 2:
            wanted[row.speaker] -= 1
            rows.append(row)
    return tuple(sorted(rows, key=lambda row: row.start_ms)[:6])


def arrange(kind: Kind, facts: Facts, now: int) -> tuple[Thing | None, list[Thing]]:
    """(what the big card shows: a finding of the step to do now, else None; up to two smaller ones).

    A finding whose step comes much later waits for it, so the page never asks for everything at once."""
    order = {step.id: index for index, step in enumerate(kind.steps)}
    found = things(facts)
    step = kind.steps[now].id if now >= 0 else ''
    main = next((item for item in found if item.step == step), None)
    # Names come up in every kind of film, whether or not it has a step for them.
    rest = [item for item in found if item is not main and (item.step in order or item.step in ('names', 'terms'))]
    rest.sort(key=lambda item: order.get(item.step, 2.5))
    late = now + 2 if now >= 0 else 99
    return main, [item for item in rest if order.get(item.step, 0) <= late][:2]


def guess_kind(facts: Facts) -> str:
    """'' when nothing in the film says so: then the user's last choice is used."""
    if facts.translated:
        return 'movie'
    return 'song' if facts.karaoke or facts.timed_words else ''


__all__ = ['Facts', 'Row', 'Thing', 'Wrong', 'arrange', 'gaps', 'guess_kind', 'is_done', 'library_ids', 'loud_lines', 'own_terms',
           'progress', 'read_file', 'read_page', 'things', 'was_exported', 'wrong_names']
