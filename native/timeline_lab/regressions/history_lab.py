"""Rows of edits through the application's own history, against a small reference written here.

The reference (``World``) is plain values: who says what when, its translation and who wrote that,
which recording a caption came from, the people, their locks, the clips. It is told only which edit
was asked for, works the result out by itself and keeps it under the history step that was made.
Whatever a rule here does not fix exactly (how a translation is divided between two halves, how far a
caption reaches into a gap) is checked for loss and then taken over; from then on it has to come back
exactly. No code of the application is used to compare, only to edit, to save and to open.

After every edit the project is compared twice: as a save would write it, and as an independent
reading of a file that was really written. With ``--live`` also the snapshot the open page keeps for
the picture and for the recovery file, which only knows what the edits announce.

    python history_lab.py run --seeds 0:200 --steps 30          # random rows, each reproducible
    python history_lab.py run --seeds 0:200 --steps 30 --wide   # also copies, imports, names, actions of several edits
    python history_lab.py shrink --seed 17 --steps 30           # the shortest row that fails the same way

TIMELINE_LAB_SOURCE names another source tree to test, as for the other files here.
"""
import argparse
import copy
import json
import os
import random
import sys
import tempfile
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if __name__ == '__main__' or 'twobyteasr' not in sys.modules:
    sys.path.insert(0, os.environ.get('TIMELINE_LAB_SOURCE', str(ROOT)))
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    HOME = tempfile.mkdtemp(prefix='history-lab-')
    for _name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
        os.environ[_name] = HOME

# Names of new captions and clips come from the seed: the same row gives the same names, and with
# them the same order among clips that start together.
_NAMES = random.Random(0)
uuid.uuid4 = lambda: uuid.UUID(int=_NAMES.getrandbits(128), version=4)

from types import SimpleNamespace                                                          # noqa: E402

from PySide6.QtWidgets import QApplication, QWidget                                         # noqa: E402

APP = QApplication.instance() or QApplication([])

from twobyteasr.projects import studio_project as sp                                        # noqa: E402
from twobyteasr.projects.save_ownership import bind_studio_reader                           # noqa: E402
from twobyteasr.projects.speaker_organization import organization_command, speaker_edit_command  # noqa: E402
from twobyteasr.projects.studio_revisions import StudioRevisionStore, thaw_json              # noqa: E402
from twobyteasr.projects.studio_runtime_state import state_for                              # noqa: E402
from twobyteasr.projects.studio_save import capture_manual_save                             # noqa: E402
from twobyteasr.studio import history_drawer_ui as history                                  # noqa: E402
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand, set_manual_translation  # noqa: E402
from twobyteasr.studio.studio_cue_controller import StudioCueController                     # noqa: E402
from twobyteasr.studio.subtitle_text_targets import entry_lookup                            # noqa: E402
from twobyteasr.studio.text_edit_submission import submit_text_changes                      # noqa: E402
from twobyteasr.subtitle_rules import subtitle_translation as st                            # noqa: E402
from twobyteasr.timeline import studio_clip_edit as edit                                    # noqa: E402
from twobyteasr.timeline import studio_commands as commands                                 # noqa: E402
from twobyteasr.timeline import studio_media_pool as pool                                   # noqa: E402
from twobyteasr.projects.subtitle_import import prepare_import                              # noqa: E402
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand, plan_conversion  # noqa: E402
from twobyteasr.studio.studio_punctuation import WritePunctuationCommand                    # noqa: E402
from twobyteasr.studio.translation_sentence_refine import TranslationLayoutCommand          # noqa: E402
from twobyteasr.timeline.sentence_refine_command import RefineCuesCommand                   # noqa: E402
from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions  # noqa: E402
from twobyteasr.timeline.studio_caption_timeline import SetCaptionRippleCommand             # noqa: E402
from twobyteasr.timeline.studio_media_commands import media_graph_command                   # noqa: E402
from twobyteasr.timeline.studio_selection import (ClipSelection, copy_selection_command, delete_selection_command,  # noqa: E402
                                                  move_selection_command)
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand              # noqa: E402
from twobyteasr.timeline.studio_track_delete import (AddSubtitleTrackCommand, DeleteSubtitleTracksCommand,  # noqa: E402
                                                     DeleteTrackCommand)

try:
    from twobyteasr.timeline.history_steps import one_step                                  # noqa: E402
except ImportError:             # a tree from before it: the way most actions of several edits were written
    @contextmanager
    def one_step(stack, label):
        stack.beginMacro(label)
        try:
            yield
        finally:
            stack.endMacro()

LONG = 3_600_000
FILM = '/lab/film.mp4'


class Broken(AssertionError):
    """A promise that did not hold. ``kind`` is what two failures of the same sort have in common."""

    def __init__(self, kind, detail=''):
        super().__init__(f'{kind}: {detail}')
        self.kind, self.detail = kind, detail


# Which record of a step a jump stumbles over: names the sort of a refusal, and nothing else.
_AT = []


def _watch(module):
    inner = module._replay if hasattr(module, '_replay') else module.replay
    name = '_replay' if hasattr(module, '_replay') else 'replay'

    def replay(data, record, reverse):
        _AT[:] = [record[0]]
        return inner(data, record, reverse)
    setattr(module, name, replay)


try:
    from twobyteasr.projects import edit_journal_replay as _replaying                       # noqa: E402
except ImportError:
    _watch(history)
else:
    _watch(_replaying)


def place():
    known = {'cues': 1, 'records': 1, 'translations': 1, 'instances': 1, 'video_tracks': 1, 'audio_tracks': 1, 'clips': 1,
             'speakers': 1, 'av_track_groups': 1, 'cue_origins': 1, 'history': 1, 'words': 1, 'word_base_words': 1, 'media_pool': 1}
    parts, path = [], _AT[0] if _AT else []
    for number, part in enumerate(path):
        parts.append('*' if number and path[number-1] in known else str(part))
    return '.'.join(parts)


# ---------------------------------------------------------------- the reference

@dataclass(frozen=True)
class Caption:
    key: str
    start: int
    end: int
    text: str
    person: str
    translation: str = ''
    typed: bool = False         # a person wrote the translation
    origin: tuple = ()          # (recording, from, to) that the words were recognized in
    corrected: bool = False     # a person wrote the text


@dataclass(frozen=True)
class World:
    captions: tuple = ()
    people: tuple = ()          # (key, name)
    pictures: tuple = ()        # (track, ((clip, file, in, out, from, to), ...))
    sounds: tuple = ()

    def caption(self, key):
        return next(c for c in self.captions if c.key == key)

    def with_captions(self, *new, without=()):
        gone = {c.key for c in new} | set(without)
        rows = [c for c in self.captions if c.key not in gone] + list(new)
        return replace(self, captions=tuple(sorted(rows, key=lambda c: (c.start, c.end, c.key))))


def letters(*texts):
    return ''.join(''.join(texts).split())


def read(payload):
    """The world a saved project describes, read by the names of the file format alone."""
    meta, state = payload.get('generation_metadata') or {}, payload.get('studio_state') or {}
    records = ((meta.get('translation_records') or {}).get('records')) or {}
    shown, receipts = meta.get('translations') or {}, (state.get('caption_timeline') or {}).get('instances') or {}
    written = state.get('manual_caption_text') or {}
    captions = []
    for cue in payload['cues']:
        key, receipt = cue['id'], receipts.get(cue['id']) or {}
        text = str(shown.get(key) or '')
        captions.append(Caption(key, cue['start_ms'], cue['end_ms'], cue['text'], cue['speaker_id'], text,
                                bool(text) and (records.get(key) or {}).get('origin') == 'manual',
                                (receipt.get('source_path'), receipt.get('source_start_ms'), receipt.get('source_end_ms'),
                                 tuple(receipt.get('evidence_refs') or ())),
                                key in written))

    def lanes(rows):
        return tuple((t['id'], tuple((c['id'], c['asset_id'], c['timeline_in_ms'], c['timeline_out_ms'],
                                      c['source_in_ms'], c['source_out_ms']) for c in t['clips'])) for t in rows)
    return World(tuple(sorted(captions, key=lambda c: (c.start, c.end, c.key))),
                 tuple((s['id'], s['name']) for s in payload['speakers']),
                 lanes(payload['video_tracks']), lanes(payload['audio_tracks']))


def difference(wanted, found):
    rows = []
    for name in ('people', 'pictures', 'sounds'):
        if getattr(wanted, name) != getattr(found, name):
            rows.append(f'{name}: {getattr(wanted, name)} -> {getattr(found, name)}')
    a, b = {c.key: c for c in wanted.captions}, {c.key: c for c in found.captions}
    rows += [f'caption {key} went: {a[key]}' for key in a if key not in b]
    rows += [f'caption {key} came: {b[key]}' for key in b if key not in a]
    for key in a.keys() & b.keys():
        for part in a[key].__dataclass_fields__:
            if getattr(a[key], part) != getattr(b[key], part):
                rows.append(f'caption {key} {part}: {getattr(a[key], part)!r} -> {getattr(b[key], part)!r}')
    return rows


def parts_that_differ(wanted, found):
    """The names of what differs: the sort of a failure, without its values."""
    return ','.join(sorted({row.split(':')[0] if not row.startswith('caption') else
                            'caption ' + row.split(':')[0].split()[2] for row in difference(wanted, found)}))


# ---------------------------------------------------------------- the application

class Timeline:
    """What the track commands ask of the timeline widget, and the two things it writes by itself:
    the lock buttons and the order of the tracks go straight into the project, without a history step
    (studio/timeline_pointer_press.py, studio/timeline_caption_index.py)."""

    def __init__(self, page):
        self.page = page
        self.locked_speakers = set(page.project.studio_state.get('locked_speakers') or ())
        self.hidden_speakers, self.selected_track_header = set(), None
        self.selected_video_clip_id = self.selected_segment_id = ''
        self.selected_segment_ids, self.playhead_ms = set(), 0
        self.reindex_project()

    def reindex_project(self):
        project = self.page.project
        people = list(dict.fromkeys([*(s.id for s in project.speakers), *(c.speaker_id for c in project.cues)]))
        if not project.studio_state.get('speaker_track_order'):
            spoken = Counter()
            for cue in project.cues:
                spoken[cue.speaker_id] += cue.end_ms - cue.start_ms
            project.studio_state['speaker_track_order'] = sorted(people, key=spoken.__getitem__)

    def lock(self, person):
        self.locked_speakers.symmetric_difference_update({person})
        self.page.project.studio_state['locked_speakers'] = sorted(self.locked_speakers)

    def set_playhead(self, at):
        self.playhead_ms = at

    def setFocus(self): pass
    def update(self): pass


class Page(QWidget):
    def __init__(self, project, path=None):
        super().__init__()
        self.project, self.path = project, path
        self.undo_stack = history.HistoryStack(self)
        self.session = SimpleNamespace(project=project, undo_stack=self.undo_stack)
        self.timeline = Timeline(self)
        # As the Studio page: one snapshot for the picture and the recovery file, kept up to date by what
        # every edit announces. Only the window is left out of the page's own controller.
        kept = state_for(project)
        self._revision_store = StudioRevisionStore(project, revision=kept.revision)
        kept.subscribe(self._revision_store.consume)
        self.cue_controller = StudioCueController.__new__(StudioCueController)
        self.cue_controller.page, self.cue_controller.session = self, self.session
        self.recoveries, self.name = 0, uuid.uuid4().hex

    def _changed(self, *_a, **_k): self.cue_controller.changed()
    def _speaker_structure_changed(self): self.cue_controller.speaker_structure_changed()
    def _populate_speakers(self): pass
    def ensure_active_subtitle_renderer(self, **_k): pass
    def select_cue(self, _key): pass
    def _seek(self, _at): pass

    @property
    def head(self):
        return history.journal(self.project)['head']

    def payload(self):
        return json.loads(json.dumps(capture_manual_save(self, self.project, 0).to_payload(), ensure_ascii=False, default=dict))

    def write(self, path):
        sp.save_project_revision(capture_manual_save(self, self.project, 0), path)

    def recovery(self, folder):
        """The file a crash leaves behind: written from the kept snapshot, as the page's autosave does."""
        self.recoveries += 1
        return sp.save_autosave_revision(self._revision_store.refresh_persistence(self.recoveries), self.path,
                                         Path(folder), session_id=self.name)[0]

    def outdated(self, folder):
        """What the kept snapshot does not know of the project: first the picture, then the recovery file."""
        kept, fresh = self._revision_store.materialize_render(), StudioRevisionStore(self.project).render
        rows = [f'the picture has another {part}' for part in ('timeline_cues', 'speakers', 'styles', 'effects', 'style_recipes',
                'generation_metadata', 'word_animations') if plain(getattr(kept, part)) != plain(getattr(fresh, part))]
        wanted = self.payload()
        found = json.loads(json.dumps(sp.load_project(self.recovery(folder)).to_dict(), ensure_ascii=False, default=dict))
        return rows + [f'the recovery file has another {part}: {str(wanted.get(part))[:120]} -> {str(found.get(part))[:120]}'
                       for part in sorted(wanted.keys() | found.keys()) if part not in ('updated_at', 'autosave')
                       and wanted.get(part) != found.get(part)]


def plain(value):
    """A part of a frozen snapshot as ordinary values, however it is kept."""
    if hasattr(value, 'query_range'):
        value = value.query_range(float('-inf'), float('inf'))
    if isinstance(value, (tuple, list)) or hasattr(value, '__next__'):
        return [plain(item) for item in value]
    return value.to_dict() if hasattr(value, 'to_dict') else thaw_json(value)


TEXTS = ('今天我们先看第一关', '这里要小心陷阱', '队友已经到了', '等一下再过去', '宝箱在左边', '他说得没错',
         '下一波马上来', '我去拿补给', '你守住门口', '好这样就过了', '还差一点点', '回头看看录像')


def film(captions=6, sound=True, overlap=False):
    """Two people talk in turn over three clips of one recording; every character was measured."""
    media = sp.MediaAsset('m', FILM, duration_ms=LONG, video_metadata={'width': 100, 'height': 100},
                          audio_metadata={'has_audio': True, 'streams': [{'index': 0, 'codec_type': 'audio'}]})
    project = sp.SubtitleProject(media=sp.StudioMedia(FILM, duration_ms=LONG), media_pool=[media],
                                 render_settings={'_cue_domain': 'timeline'})
    span = max(12_000, 2000 * captions)
    cuts = [0, span // 3, 2 * span // 3, span]
    project.video_tracks = [sp.VideoTrack('V1', 'V1', [
        sp.VideoClip(f'v{k}', 'm', a, b, a, b, audio_enabled=sound) for k, (a, b) in enumerate(zip(cuts, cuts[1:]))])]
    rows, receipts = [], {}
    for k in range(captions):
        text, start = TEXTS[k % len(TEXTS)] + ('' if k < len(TEXTS) else str(k)), 2000 * k + 100
        end = start + (2400 if overlap and k % 3 == 1 else 1200)
        rows.append(sp.StudioCue(f'c{k}', start, end, text, speaker_id='AB'[k % 2], original_text=text, evidence_refs=[f'w{k}']))
        words = [dict(text=t, char_start=i, char_end=i+1, start_ms=start+100*i, end_ms=start+100*i+100, evidence_ref=f'w{k}')
                 for i, t in enumerate(text)]
        receipts[f'c{k}'] = dict(source_cue_id=f'c{k}', source_start_ms=start, source_end_ms=end, source_path=FILM,
                                 evidence_refs=[f'w{k}'], text=text, words=words, word_alignment='exact_token_text',
                                 word_base_words=[dict(word) for word in words], word_base_alignment='exact_token_text', word_base_interval=[start, end])
    project.cues, project.speakers = rows, [sp.StudioSpeaker('A', '甲'), sp.StudioSpeaker('B', '乙')]
    project.studio_state['caption_timeline'] = {'version': 1, 'source_archive': [], 'instances': receipts}
    project.asr_evidence = {f'w{k}': dict(text=cue.text, start_ms=cue.start_ms, end_ms=cue.end_ms, words=[
        dict(text=w['text'], start_ms=w['start_ms'], end_ms=w['end_ms']) for w in receipts[cue.id]['words']]) for k, cue in enumerate(rows)}
    project.validate()
    return project


def translate(page, key, text):
    """A translation arrives from the service (no service is asked: the answer is made up here)."""
    source = st.translation_source(page.project)
    original = next(c.text for c in page.project.cues if c.id == key)
    result = st.TranslationResult(source.target_at_start, 'lab', 'lab', project_instance=source.project_instance,
                                  project_id=source.project_id, content_revisions=dict(source.content_revisions),
                                  revisions=dict(source.revisions), baseline_records=dict(source.records),
                                  target_at_start=source.target_at_start, requested=(key,), sources={key: original},
                                  context_identities={key: st.context_identity(source, key, 3)}, context_cues=3)
    result.translations[key] = st.TranslatedItem(key, text, original, st.source_sha(original), '')
    before, after = st.apply_translation_result(page.project, result, commit=False)
    if before != after:
        page.undo_stack.push(ApplyTranslationSnapshotCommand(page.project, before, after, [key], label='AI 翻译字幕'))


# ---------------------------------------------------------------- the edits

EDITS = {}
WIDE = {}       # made only in rows with ``--wide``: the others stay what they were for the same seed


def edits(weight, group=EDITS):
    def keep(function):
        group[function.__name__] = function, weight
        return function
    return keep


def edit_named(name):
    return (EDITS.get(name) or WIDE[name])[0]


def pick(rows, number):
    return rows[number % len(rows)] if rows else None


class Lab:
    """One project, its page and the reference. ``step`` makes one edit and checks everything."""

    def __init__(self, folder, *, captions=6, saved=True, overlap=False, disk=True, undo_limit=0, live=False):
        self.folder, self.disk, self.files, self.undo_limit, self.live = Path(folder), disk, 0, undo_limit, live
        self.folder.mkdir(parents=True, exist_ok=True)
        project = film(captions, overlap=overlap)
        if saved:
            path = self.folder / 'lab.2byteproj'
            sp.save_project(project, path)
            project = self.load(path)
        self.page = self.opened(project, self.folder / 'lab.2byteproj')
        self.evidence = json.dumps(self.page.payload()['asr_evidence'], sort_keys=True)
        self.world = self.seen()
        self.worlds = {self.page.head: self.world}      # every step of the history ever made
        self.past, self.at = [self.page.head], 0        # what undo and redo walk
        self.locks = set()
        self.log, self.refused, self.clipboard = [], Counter(), None

    @staticmethod
    def load(path):
        project = sp.load_project(path)
        bind_studio_reader(project)
        return project

    def opened(self, project, path):
        page = Page(project, path)
        page.undo_stack.setUndoLimit(self.undo_limit)       # 0: none. The application keeps 500 steps
        return page

    def closed(self):
        """The page is done with. Its steps go first: Qt owns them, and Python's collector dies on them now and then."""
        self.page.undo_stack.clear()

    def seen(self):
        return read(self.page.payload())

    # -- one edit

    def step(self, name, a=0, b=0, c=0):
        before, head, index = self.world, self.page.head, self.page.undo_stack.index()
        self.log.append((name, a, b, c))
        self.expected, self.oldest = None, self.page.undo_stack.command(0)
        try:
            did = edit_named(name)(self, a, b, c)
        except Broken:
            raise
        except ValueError as error:             # a readable refusal: allowed, as long as nothing changed
            self.refused[f'{name}: {error}'] += 1
            self.same(before, 'refused ' + name + ' but changed')
            if self.undo_limit and self.page.undo_stack.index() == index - 1:
                # Qt let the oldest step go when the action closed, before it was taken back. The history has it still.
                self.past, self.at, index = self.past[1:self.at+1], self.at - 1, index - 1
            if self.page.head != head or self.page.undo_stack.index() != index:
                raise Broken(f'refused {name} but left a step', str(error)) from error
            return False
        except Exception as error:
            raise Broken(f'{name} crashed with {type(error).__name__}', repr(error)) from error
        if did is None:
            self.log.pop()
            return False
        if did == 'edit':
            self.settle(name, before, head, index)
        self.same(self.world, name)
        self.reachable()
        if self.disk:
            self.written(name)
        if self.live and (rows := self.page.outdated(self.folder / 'recovery')):
            raise Broken(f'{name}: ' + rows[0].split(':')[0], '; '.join(rows))
        return True

    def push(self, command):
        """As the application's own callers do: a command that can tell of its change is given the page's answer."""
        for part in (command, *vars(command).values()):
            if hasattr(part, 'redo') and getattr(part, 'changed', part) is None:
                part.changed = (self.page._speaker_structure_changed if isinstance(part, commands.SpeakerStateCommand)
                                else self.page._changed)
        self.page.undo_stack.push(command)
        return 'edit'

    def settle(self, name, before, head, index):
        """File the world the edit was to make under the step it made."""
        found = self.seen()
        if self.expected is not None:
            self.world = self.expected(before, found) if callable(self.expected) else self.expected
            if difference(self.world, found):
                raise Broken(f'{name} does something else: {parts_that_differ(self.world, found)}', '; '.join(difference(self.world, found)))
        else:
            self.world = found
        now, stack = self.page.head, self.page.undo_stack
        if now == head:
            if difference(before, self.world):
                raise Broken(f'{name} left no step in the history', '; '.join(difference(before, self.world)))
        self.moved_on(name, now, index)
        self.worlds[now] = self.world

    def moved_on(self, name, now, index):
        """Keep the list of what undo walks as Qt keeps it."""
        stack = self.page.undo_stack
        if stack.index() == index + 1:
            self.past[self.at+1:] = [now]
            self.at += 1
        elif stack.index() == index and self.undo_limit and stack.command(0) is not self.oldest:
            self.past = self.past[1:self.at+1] + [now]      # the oldest made room
        elif stack.index() == index:                        # it became one step with the one before
            self.past[self.at:] = [now]
        elif now != self.past[self.at]:
            raise Broken(f'{name} moved the undo list oddly', f'{index} -> {stack.index()}')

    # -- what has to hold after every edit

    def same(self, wanted, name):
        found = self.seen()
        if rows := difference(wanted, found):
            raise Broken(f'{name}: {parts_that_differ(wanted, found)}', '; '.join(rows))
        self.world = found
        if self.page.head != self.past[self.at]:
            raise Broken(f'{name}: the history stands on another step')
        # A lock is no step of the history: no undo and no jump may set or open one.
        locked, there = set(self.page.project.studio_state.get('locked_speakers') or ()), {p for p, _ in wanted.people}
        if locked - there - self.locks:
            raise Broken(f'{name}: a lock nobody set')
        if (self.locks & there) - locked:
            raise Broken(f'{name}: a lock is gone')

    def reachable(self):
        graph = history.journal(self.page.project)
        if missing := self.worlds.keys() - {'root'} - graph['nodes'].keys():
            raise Broken('steps went out of the history', str(missing))

    def written(self, name):
        """Really on the disk: a file is written and read by the plain reader, apart from the open project."""
        self.files += 1
        path = self.folder / f'check{self.files % 2}.2byteproj'
        try:
            self.page.write(path)
            found = read(sp.load_project(path).to_dict())
        except Exception as error:
            raise Broken(f'{name}, then a save fails with {type(error).__name__}', str(error)) from error
        if rows := difference(self.world, found):
            raise Broken(f'{name}, then the file differs: {parts_that_differ(self.world, found)}', '; '.join(rows))


# -- captions

def lockfree(lab):
    return [c for c in lab.world.captions if c.person not in lab.locks]


@edits(5)
def type_text(lab, a, b, _c):
    caption = pick(lockfree(lab), a)
    if caption is None: return None
    text = f'改{b % 97}' + caption.text[1 + b % 3:]
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(caption.key), text=text, corrected=True))
    commands.seal_undo_merge(lab.page.undo_stack)
    return lab.push(commands.SetCueFieldsCommand(lab.page.project, caption.key, {'text': text}, '编辑字幕'))


@edits(4)
def adopt_correction(lab, a, b, _c):
    """A correction confirmed in the proofreading window."""
    caption = pick(lockfree(lab), a)
    if caption is None: return None
    text = f'校{b % 97}' + caption.text[1:]
    seen = entry_lookup(lab.page.project, cue_ids={caption.key}, mode='original')
    key, = seen
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(caption.key), text=text, corrected=True))
    result = submit_text_changes(lab.page, {key: text}, seen, label='听校', review_receipt={'source': 'user_confirmed'})
    if result.error: raise ValueError(result.error)
    return 'edit'


@edits(6)
def type_translation(lab, a, b, _c):
    caption = pick(lockfree(lab), a)
    if caption is None: return None
    text = f'typed {b % 97} words here'
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(caption.key), translation=text, typed=True))
    return 'edit' if set_manual_translation(lab.page, caption.key, text) else None


@edits(2)
def receive_translation(lab, a, b, _c):
    caption = pick([c for c in lockfree(lab) if not c.typed], a)
    if caption is None: return None
    text = f'service {b % 97} says so'
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(caption.key), translation=text, typed=False))
    translate(lab.page, caption.key, text)
    return 'edit'


@edits(6)
def split_caption(lab, a, b, _c):
    caption = pick([c for c in lockfree(lab) if len(c.text) > 1 and c.end - c.start > 200], a)
    if caption is None: return None
    at = 1 + b % (len(caption.text) - 1)
    when = caption.start + (caption.end - caption.start) * at // len(caption.text)
    left, right = caption.text[:at], caption.text[at:]

    def expected(was, now):
        old = {c.key for c in was.captions}
        halves = [c for c in now.captions if c.key not in old or c.key == caption.key]
        if len(halves) != 2 or halves[0].key != caption.key:
            raise Broken('split_caption: not two halves', str(halves))
        if letters(*(h.translation for h in halves)) != letters(caption.translation) or any(
                h.translation and h.typed != caption.typed for h in halves):
            raise Broken('split_caption: the translation changed', str(halves))
        return was.with_captions(
            replace(halves[0], start=caption.start, end=when, text=left, person=caption.person, origin=caption.origin, corrected=caption.corrected),
            replace(halves[1], start=when, end=caption.end, text=right, person=caption.person, origin=caption.origin))
    lab.expected = expected
    return lab.push(commands.split_cue_command(lab.page.project, caption.key, when, left, right))


@edits(5)
def merge_captions(lab, a, _b, _c):
    rows = lab.world.captions
    pairs = [(x, y) for x in rows for y in rows if x.person == y.person and x.person not in lab.locks and x.end <= y.start
             and not any(z.person == x.person and x.end <= z.start and z.end <= y.start for z in rows)]
    pair = pick(pairs, a)
    if pair is None: return None
    x, y = pair

    def expected(was, now):
        joined = next((c for c in now.captions if c.key == x.key), None)
        if joined is None:
            raise Broken('merge_captions: the joined caption is not there')
        if letters(joined.translation) != letters(x.translation, y.translation) or (x.typed or y.typed) and not joined.typed:
            raise Broken('merge_captions: the translation changed', f'{x} + {y} = {joined}')
        return was.with_captions(replace(joined, start=x.start, end=y.end, text=x.text + y.text, person=x.person), without=[y.key])
    lab.expected = expected
    return lab.push(commands.merge_cues_command(lab.page.project, [x.key, y.key]))


@edits(2)
def delete_caption(lab, a, _b, _c):
    caption = pick(lockfree(lab), a)
    if caption is None or len(lab.world.captions) < 3: return None
    lab.expected = lambda was, now: was.with_captions(without=[caption.key])
    return lab.push(commands.delete_cues_command(lab.page.project, [caption.key]))


@edits(2)
def move_caption(lab, a, b, _c):
    caption = pick(lockfree(lab), a)
    if caption is None: return None
    by = [120, -60, 300, 20_000][b % 4]
    if caption.start + by < 0: return None

    def expected(was, now):
        start, end, found = caption.start+by, caption.end+by, now.caption(caption.key).end
        # Moved a little over the next one, a caption ends where that one begins. An edit's own rule, not the history's.
        if found < end and any(c.start == found for c in was.captions if c.key != caption.key): end = found
        return was.with_captions(replace(was.caption(caption.key), start=start, end=end))
    lab.expected = expected
    return lab.push(move_selection_command(lab.page.project, ClipSelection(cue_ids={caption.key}), by))


# -- people

def reaching(was, now, changed):
    """``changed`` with the ends of the project where only the end of a caption before a gap moved, at most to the next one."""
    ends = {c.key: c.end for c in now.captions}
    rows = []
    for k, c in enumerate(changed.captions):
        later = [d.start for d in changed.captions if d.start >= c.end]
        if c.key in ends and c.end < ends[c.key] <= min(later, default=c.end):
            c = replace(c, end=ends[c.key])
        rows.append(c)
    return replace(changed, captions=tuple(rows))


@edits(5)
def merge_people(lab, a, b, _c):
    people = [p for p, _ in lab.world.people if p not in lab.locks]
    if len(people) < 2: return None
    source = pick(people, a)
    target = pick([p for p in people if p != source], b)
    command = speaker_edit_command(lab.page.project, {source}, target=target)
    if command is None: return None

    def expected(was, now):
        rows = tuple(replace(c, person=target) if c.person == source else c for c in was.captions)
        return reaching(was, now, replace(was, captions=rows, people=tuple(p for p in was.people if p[0] != source)))
    lab.expected = expected
    return lab.push(command)


@edits(3)
def add_person(lab, _a, _b, _c):
    if len(lab.world.people) > 4: return None

    def expected(was, now):
        new = [p for p in now.people if p not in was.people]
        if len(new) != 1: raise Broken('add_person: not one new track', str(now.people))
        return replace(was, people=was.people + (new[0],))
    lab.expected = expected
    return lab.push(AddSubtitleTrackCommand(lab.page))


@edits(4)
def give_caption(lab, a, b, _c):
    caption = pick(lockfree(lab), a)
    target = pick([p for p, _ in lab.world.people if caption and p != caption.person and p not in lab.locks], b)
    if target is None: return None
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(caption.key), person=target))
    return lab.push(commands.AssignSpeakerCommand(lab.page.project, [caption.key], target))


@edits(3)
def delete_person(lab, a, _b, _c):
    people = [p for p, _ in lab.world.people if p not in lab.locks]
    person = pick(people, a)
    if person is None or len(lab.world.people) < 2 or all(c.person == person for c in lab.world.captions): return None

    def expected(was, now):
        return reaching(was, now, replace(was, captions=tuple(c for c in was.captions if c.person != person),
                                          people=tuple(p for p in was.people if p[0] != person)))
    lab.expected = expected
    return lab.push(DeleteSubtitleTracksCommand(lab.page.project, [person], lab.page))


@edits(2)
def toggle_lock(lab, a, _b, _c):
    """The lock button: written at once, no step in the history."""
    person = pick([p for p, _ in lab.world.people], a)
    lab.page.timeline.lock(person)
    lab.locks = set(lab.page.timeline.locked_speakers)
    return 'view'


# -- clips

def clips(world):
    return [(track, clip) for track, rows in world.pictures for clip in rows]


@edits(4)
def cut_clip(lab, a, b, _c):
    chosen = pick([(t, c) for t, c in clips(lab.world) if c[3] - c[2] > 400], a)
    if chosen is None: return None
    track, (key, _file, start, end, source, _out) = chosen
    at = start + 200 + b % (end - start - 399)

    def expected(was, now):
        rows = dict(now.pictures)[track]
        halves = [c for c in rows if start <= c[2] and c[3] <= end]
        if [(c[2], c[3], c[4]) for c in halves] != [(start, at, source), (at, end, source + at - start)]:
            raise Broken('cut_clip: not two halves', str(halves))
        return replace(was, pictures=now.pictures, sounds=now.sounds)
    lab.expected = expected
    return lab.push(edit.clip_edit_command(lab.page.project, track, 'split', clip_id=key, time_ms=at))


@edits(3)
def cut_out(lab, a, b, _c):
    """A stretch goes and everything after it closes up; it takes whole captions with it or none."""
    if lab.locks or lab.page.project.studio_state.get('caption_ripple_disabled_speakers'): return None
    rows = lab.world.captions
    edges = sorted({0, *(c.start for c in rows), *(c.end for c in rows)})
    edges = [x for x in edges if not any(c.start < x < c.end for c in rows)]
    lo = pick(edges, a)
    hi = lo + [150, 400][b % 2] if b % 3 else pick([x for x in edges if x > lo] or [lo + 200], b)
    if any(c.start < x < c.end for c in rows for x in (lo, hi)) or hi > max((c[3] for _t, c in clips(lab.world)), default=0): return None
    length = hi - lo

    def expected(was, now):
        moved = [replace(c, start=c.start-length, end=c.end-length) if c.start >= hi else c for c in was.captions
                 if not lo <= c.start < hi]
        return replace(was, captions=tuple(moved), pictures=now.pictures, sounds=now.sounds)
    lab.expected = expected
    return lab.push(edit.ripple_ranges_command(lab.page.project, [(lo, hi)], locked_speakers=set()))


@edits(3)
def add_picture_track(lab, a, b, _c):
    if len(lab.world.pictures) > 3: return None

    def place(working):
        track = pool.create_video_track(working)
        pool.add_video_clip(working, track.id, 'm', timeline_in_ms=(a % 8) * 500, source_in_ms=(b % 9) * 700,
                            source_out_ms=(b % 9) * 700 + 1500)

    def expected(was, now):
        if len(now.pictures) != len(was.pictures) + 1 or now.pictures[:len(was.pictures)] != was.pictures:
            raise Broken('add_picture_track: other tracks changed', f'{was.pictures} -> {now.pictures}')
        return replace(was, pictures=now.pictures, sounds=now.sounds)
    lab.expected = expected
    return lab.push(media_graph_command(lab.page.project, '新建视频轨', place))


@edits(3)
def delete_picture_track(lab, a, _b, _c):
    track = pick([t for t, _ in lab.world.pictures if t != 'V1'], a)
    if track is None: return None

    def expected(was, now):
        return replace(was, pictures=tuple(row for row in was.pictures if row[0] != track), sounds=now.sounds)
    lab.expected = expected
    return lab.push(DeleteTrackCommand(lab.page.project, 'video', track, lab.page))


@edits(2)
def move_clip(lab, a, b, _c):
    chosen = pick([(t, c) for t, c in clips(lab.world) if t != 'V1'], a)
    if chosen is None: return None
    by = [700, -300, 2500][b % 3]
    if chosen[1][2] + by < 0: return None
    lab.expected = lambda was, now: replace(was, pictures=now.pictures, sounds=now.sounds)
    return lab.push(move_selection_command(lab.page.project, ClipSelection(video_ids={chosen[1][0]}), by))


# -- wide rows: copies, imports, names and actions of several edits

def with_copies(was, now, sources, shift, people=()):
    """``was`` and a copy of each caption of ``sources``. The copy says what the original says, and names the same words."""
    old = {c.key for c in was.captions}
    new = sorted((c for c in now.captions if c.key not in old), key=lambda c: (c.start, c.text))
    if len(new) != len(sources):
        raise Broken('a copy: not as many captions as were copied', f'{len(sources)} -> {new}')
    renamed, rows = dict(people), []
    for made, source in zip(new, sorted(sources, key=lambda c: (c.start, c.text))):
        # Whether a copy of a corrected text stays protected is asked by test_studio_core ("stays protected").
        rows.append(replace(source, key=made.key, start=source.start+shift, end=source.end+shift,
                            person=renamed.get(source.person, source.person), corrected=made.corrected))
    return was.with_captions(*rows)


def the_end(lab):
    return max([c.end for c in lab.world.captions] + [c[3] for _t, c in clips(lab.world)] + [0])


@edits(3, WIDE)
def drag_a_copy(lab, a, b, _c):
    chosen = [c for c in (pick(lockfree(lab), a), pick(lockfree(lab), b)) if c]
    chosen = list({c.key: c for c in chosen}.values())
    if not chosen or len(lab.world.captions) > 90: return None
    by = the_end(lab) + 1000 - min(c.start for c in chosen)
    lab.expected = lambda was, now: with_copies(was, now, chosen, by)
    return lab.push(copy_selection_command(lab.page.project, ClipSelection(cue_ids={c.key for c in chosen}), by))


@edits(3, WIDE)
def copy_captions(lab, a, b, _c):
    chosen = {c.key: c for c in (pick(lab.world.captions, a), pick(lab.world.captions, b)) if c}
    if not chosen: return None
    lab.clipboard = capture_captions(lab.page.project, set(chosen)), list(chosen.values())
    return 'view'


@edits(5, WIDE)
def paste_captions(lab, _a, _b, _c):
    """What was copied at any time, also after its captions or its speaker have gone."""
    if lab.clipboard is None or len(lab.world.captions) > 90: return None
    payload, sources = lab.clipboard
    if len(lab.world.people) > 6 or {c.person for c in sources} & lab.locks: return None
    at = the_end(lab) + 1000

    def expected(was, now):
        gone = [p for p in dict.fromkeys(c.person for c in sources) if p not in dict(was.people)]
        added = [p for p in now.people if p not in was.people]
        if len(added) != len(gone): raise Broken('paste: other speakers than those that had gone', f'{gone} -> {added}')
        changed = with_copies(was, now, sources, at - min(c.start for c in sources), zip(gone, (key for key, _ in added)))
        return replace(changed, people=now.people if now.people[:len(was.people)] == was.people else was.people)
    lab.expected = expected
    return lab.push(PasteCaptionsCommand(lab.page.project, payload, at))


@edits(2, WIDE)
def import_subtitles(lab, a, _b, _c):
    if len(lab.world.people) > 6: return None
    path = lab.folder / f'import{a % 5}.srt'
    path.write_text('1\n00:01:00,000 --> 00:01:01,000\n外來一\n\n2\n00:01:02,000 --> 00:01:03,000\n外來二\n', encoding='utf-8')
    plan = prepare_import(lab.page.project, [path])

    def expected(was, now):
        added = [p for p in now.people if p not in was.people]
        new = [c for c in now.captions if c.key not in {c.key for c in was.captions}]
        if len(added) != 1 or [(c.start, c.end, c.text, c.person) for c in new] != [
                (60_000, 61_000, '外來一', added[0][0]), (62_000, 63_000, '外來二', added[0][0])]:
            raise Broken('import_subtitles: not what the file says', f'{added} {new}')
        return replace(was.with_captions(*new), people=was.people + tuple(added))
    lab.expected = expected
    return lab.push(ImportSubtitlesCommand(lab.page.project, plan))


@edits(3, WIDE)
def rename_person(lab, a, b, _c):
    key, _name = pick(lab.world.people, a)
    name = f'名{b % 97}'
    lab.expected = lambda was, now: replace(was, people=tuple((k, name if k == key else n) for k, n in was.people))
    return lab.push(commands.SetSpeakerCommand(lab.page.project, key, {'name': name}))


@edits(4, WIDE)
def organize_people(lab, a, b, _c):
    """The speaker window: put people together, to the background, or give their captions back."""
    people = [p for p, _ in lab.world.people if p not in lab.locks]
    if len(people) < 2: return None
    source, action = pick(people, a), ['merge', 'background', 'restore'][b % 3]
    target = next(p for p in people if p != source) if action == 'merge' else None

    def expected(was, now):
        rows = [replace(c, person=now.caption(c.key).person if c.person == source else c.person) for c in was.captions]
        if action == 'merge' and any(c.person == source for c in now.captions): raise Broken('organize_people: not merged')
        return reaching(was, now, replace(was, captions=tuple(rows), people=now.people))
    lab.expected = expected
    return lab.push(organization_command(lab.page.project, {source}, action, target,
                                         lab.page._speaker_structure_changed))


def machine_text(was, now, texts):
    """Texts a tool wrote. That a person had written the old one may be kept or not, and is taken over."""
    return was.with_captions(*(replace(c, text=texts[c.key], corrected=now.caption(c.key).corrected)
                               for c in was.captions if c.key in texts))


@edits(3, WIDE)
def replace_everywhere(lab, a, b, _c):
    """Find and replace in both languages at once."""
    needle, word = pick(['了', '我', '这', '你', '改'], a), f'換{b % 97}'
    texts = {c.key: c.text.replace(needle, word) for c in lockfree(lab) if needle in c.text}
    if not texts: return None
    said = {c.key: c.translation + ' ' + word for c in lockfree(lab) if c.key in texts and c.translation}
    lab.expected = lambda was, now: was.with_captions(*(
        replace(c, text=texts[c.key], corrected=now.caption(c.key).corrected, translation=said.get(c.key, c.translation), typed=c.typed or c.key in said)
        for c in was.captions if c.key in texts))
    commands.seal_undo_merge(lab.page.undo_stack)
    return lab.push(commands.BatchReplaceTextCommand(lab.page.project, texts, needle=needle, translation_values=said))


@edits(2, WIDE)
def shift_captions(lab, a, _b, _c):
    by = 10 + a % 60
    chosen = lockfree(lab)
    if not chosen: return None
    lab.expected = lambda was, now: reaching(was, now, was.with_captions(*(replace(c, start=c.start+by, end=c.end+by) for c in chosen)))
    return lab.push(commands.BatchTimingCommand(lab.page.project, {c.key: (c.start+by, c.end+by) for c in chosen}))


@edits(2, WIDE)
def other_script(lab, a, _b, _c):
    script = ['zh-Hant', 'zh-Hans'][a % 2]
    changes = plan_conversion(lab.page.project, script)
    if not changes: return None
    lab.expected = lambda was, now: machine_text(was, now, {change.cue_id: change.after for change in changes})
    return lab.push(ConvertChineseScriptCommand(lab.page.project, script, changes))


@edits(2, WIDE)
def write_punctuation(lab, a, _b, _c):
    texts = {c.key: c.text + '。' for c in lockfree(lab)[a % 3::3] if not c.text.endswith('。')}
    if not texts: return None
    lab.expected = lambda was, now: machine_text(was, now, texts)
    return lab.push(WritePunctuationCommand(lab.page.project, [(c.key, c.text, texts[c.key]) for c in lab.world.captions if c.key in texts]))


@edits(2, WIDE)
def wrap_translations(lab, a, _b, _c):
    said = {c.key: c.translation + '\nzweite Zeile' for c in lockfree(lab)[a % 2::2] if c.translation and '\n' not in c.translation}
    if not said: return None
    lab.expected = lambda was, now: was.with_captions(*(replace(was.caption(k), translation=v, typed=True) for k, v in said.items()))
    return lab.push(TranslationLayoutCommand(lab.page.project, said))


@edits(3, WIDE)
def divide_by_sense(lab, a, b, _c):
    """Two neighbours of one speaker, divided anew at another place, as the AI division writes it."""
    rows = lab.page.project.cues
    pairs = [i for i in range(len(rows)-1) if rows[i].speaker_id == rows[i+1].speaker_id and rows[i].speaker_id not in lab.locks
             and 0 <= rows[i+1].start_ms - rows[i].end_ms < 1500 and len(rows[i].text + rows[i+1].text) > 3]
    if not pairs: return None
    at = pick(pairs, a)
    left, right = copy.deepcopy(rows[at]), copy.deepcopy(rows[at+1])
    text, cut = left.text + right.text, 1 + b % (len(left.text + right.text) - 2)
    if cut == len(left.text): return None
    left.text, right.text = text[:cut], text[cut:]

    def expected(was, now):
        old, new = [was.caption(c.id) for c in (left, right)], [now.caption(c.id) for c in (left, right)]
        if any(new[0].translation + new[1].translation == '' and o.translation for o in old): raise Broken('divide_by_sense: a translation is gone')
        if any(o.typed for o in old) and not any(n.typed for n in new): raise Broken('divide_by_sense: nobody typed the translation any more')
        return was.with_captions(*(replace(o, text=c.text, translation=n.translation, typed=n.typed, corrected=n.corrected)
                                   for o, n, c in zip(old, new, (left, right))))
    lab.expected = expected
    return lab.push(RefineCuesCommand(lab.page.project, [(at, 2, [left, right])]))


@edits(2, WIDE)
def clear_translation(lab, a, _b, _c):
    caption = pick([c for c in lockfree(lab) if c.translation], a)
    if caption is None: return None
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(caption.key), translation='', typed=now.caption(caption.key).typed))
    return 'edit' if set_manual_translation(lab.page, caption.key, '') else None


@edits(2, WIDE)
def switch_ripple(lab, a, _b, _c):
    key, _name = pick(lab.world.people, a)
    on = key in (lab.page.project.studio_state.get('caption_ripple_disabled_speakers') or ())
    lab.expected = lambda was, now: was
    return lab.push(SetCaptionRippleCommand(lab.page.project, key, on))


@edits(4, WIDE)
def several_edits(lab, a, b, c):
    """One action of three edits. In one of three the last is refused, and nothing of the action may stay."""
    first, second = pick(lockfree(lab), a), pick(lockfree(lab), b)
    if first is None or first == second: return None
    words, project, stack = f'合{a % 97}', lab.page.project, lab.page.undo_stack
    lab.expected = lambda was, now: was.with_captions(replace(was.caption(first.key), text=words, corrected=True)).with_captions(
        replace(was.caption(second.key), text=words + '二', corrected=True))
    commands.seal_undo_merge(stack)
    del lab.past[lab.at+1:]         # Qt forgets what could be redone as such an action begins; the history keeps it
    with one_step(stack, '合併操作'):
        stack.push(commands.SetCueFieldsCommand(project, first.key, {'text': words}, '编辑字幕'))
        stack.push(commands.SetCueFieldsCommand(project, second.key, {'text': words + '二'}, '编辑字幕'))
        if c % 3 == 0:
            stack.push(commands.SetCueFieldsCommand(project, second.key, {'end_ms': second.start - 10}, '编辑字幕'))
    return 'edit'


@edits(2, WIDE)
def drag_a_copy_of_a_clip(lab, a, _b, _c):
    chosen = pick(clips(lab.world), a)
    if chosen is None or len(clips(lab.world)) > 12: return None
    lab.expected = lambda was, now: replace(was, pictures=now.pictures, sounds=now.sounds)
    return lab.push(copy_selection_command(lab.page.project, ClipSelection(video_ids={chosen[1][0]}), the_end(lab) - chosen[1][2]))


@edits(2, WIDE)
def delete_clip(lab, a, _b, _c):
    chosen = pick([(t, c) for t, c in clips(lab.world) if t != 'V1'], a)
    if chosen is None: return None
    lab.expected = lambda was, now: replace(was, pictures=now.pictures, sounds=now.sounds)
    return lab.push(delete_selection_command(lab.page.project, ClipSelection(video_ids={chosen[1][0]})))


@edits(6, WIDE)
def walk(lab, a, b, _c):
    """Several steps back and some of them forward again, each compared."""
    if not lab.at: return None
    for way, count in (('undo', 1 + a % 4), ('redo', 1 + b % 4)):
        for _ in range(count):
            if edit_named(way)(lab, 0, 0, 0) is None: break
            lab.same(lab.world, f'walk, {way}')
    return 'walk'


# -- the history

def moved_by(way):
    """One step along the undo list. Refusing an edit is allowed; refusing the way back from one is not."""
    try:
        way()
    except Exception as error:
        raise Broken(f'the history refuses a step with {type(error).__name__} at {place()}', str(error)) from error


@edits(10)
def undo(lab, _a, _b, _c):
    if not lab.at: return None
    moved_by(lab.page.undo_stack.undo)
    lab.at -= 1
    lab.world = lab.worlds[lab.past[lab.at]]
    return 'walk'


@edits(6)
def redo(lab, _a, _b, _c):
    if lab.at + 1 >= len(lab.past): return None
    moved_by(lab.page.undo_stack.redo)
    lab.at += 1
    lab.world = lab.worlds[lab.past[lab.at]]
    return 'walk'


@edits(8)
def jump(lab, a, _b, _c):
    """Any step ever made, on any branch."""
    target, index = pick(list(lab.worlds), a), lab.page.undo_stack.index()
    if target == lab.page.head: return None
    moved_by(lambda: lab.page.undo_stack.checkout(target))
    lab.moved_on('jump', target, index)
    lab.world = lab.worlds[target]
    return 'walk'


@edits(5)
def save_and_reopen(lab, a, _b, _c):
    page = lab.page
    # With ``live`` every other time the application is gone before a save, and the recovery file is opened.
    file = page.recovery(lab.folder / 'recovery') if lab.live and a % 2 else page.path
    if file == page.path:
        page.write(page.path)
    head = page.head
    lab.closed()
    lab.page = lab.opened(lab.load(file), page.path)
    if lab.page.head != head: raise Broken('reopening moved the history')
    if json.dumps(lab.page.payload()['asr_evidence'], sort_keys=True) != lab.evidence:
        raise Broken('the recognition evidence changed')
    lab.past, lab.at = [head], 0
    lab.locks = set(lab.page.timeline.locked_speakers)
    return 'walk'


# ---------------------------------------------------------------- rows of edits

@dataclass
class Row:
    seed: int
    steps: list = field(default_factory=list)
    options: dict = field(default_factory=dict)


def row(seed, length, only=None, wide=False, **more):
    """The edits of one seed. Numbers choose among what is there when the edit is made, so a shorter row still makes sense."""
    dice = random.Random(f'history-lab-{seed}')
    known = {**EDITS, **WIDE} if wide else EDITS
    names = [n for n in known if only is None or n in only]
    chosen = dice.choices(names, [known[n][1] for n in names], k=length)
    return Row(seed, [(name, *(dice.randrange(10_000) for _ in range(3))) for name in chosen],
               dict(captions=dice.choice([4, 6, 6, 9, 70]), saved=dice.random() < .8, **more))


def play(steps, options, seed=0, folder=None, disk=True):
    """None when every promise held, or the ``Broken`` and the edits made until then."""
    global LAST
    _NAMES.seed(seed)
    with tempfile.TemporaryDirectory(prefix='history-lab-row-', dir=folder, ignore_cleanup_errors=True) as home:
        lab = LAST = Lab(home, disk=disk, **options)
        try:
            for number, step in enumerate(steps):
                try:
                    lab.step(*step)
                except Broken as error:
                    error.steps = list(steps[:number+1])
                    return error
                except Exception as error:
                    broken = Broken(f'the lab itself: {step[0]} {type(error).__name__}', repr(error))
                    broken.steps, broken.__cause__ = list(steps[:number+1]), error
                    return broken
        finally:
            lab.closed()
    return None


def shrink(steps, options, seed, kind, disk=True, limit=400):
    """The shortest row found that still breaks the same promise."""
    tries = 0

    def fails(candidate, with_options=None):
        nonlocal tries
        tries += 1
        error = play(candidate, with_options or options, seed, disk=disk) if tries < limit else None
        return error if error is not None and error.kind == kind else None
    for captions in (3, 4, 6):
        if captions < options.get('captions', 6) and fails(steps, {**options, 'captions': captions}):
            options = {**options, 'captions': captions}
            break
    size = max(1, len(steps) // 2)
    while size:
        start = 0
        while start < len(steps):
            shorter = steps[:start] + steps[start+size:]
            error = fails(shorter) if shorter else None
            if error is not None:
                steps = error.steps
            else:
                start += size
        size //= 2
    for number, (name, *numbers) in enumerate(steps):       # small numbers read better
        for place in range(3):
            for value in range(3):
                if numbers[place] <= value: break
                trial = [*numbers[:place], value, *numbers[place+1:]]
                candidate = [*steps[:number], (name, *trial), *steps[number+1:]]
                if fails(candidate):
                    steps, numbers = candidate, trial
                    break
    return steps, options, fails(steps)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=['run', 'shrink'])
    parser.add_argument('--seeds', default='0:100')
    parser.add_argument('--seed', type=int)
    parser.add_argument('--steps', type=int, default=30)
    parser.add_argument('--only', default='')
    parser.add_argument('--wide', action='store_true', help='also copies, imports, names and actions of several edits')
    parser.add_argument('--undo-limit', type=int, default=0, help='steps the undo list keeps')
    parser.add_argument('--overlap', action='store_true', help='captions of two people that lie over each other')
    parser.add_argument('--live', action='store_true', help='also compare what the picture shows and the file a crash would leave')
    parser.add_argument('--no-disk', action='store_true', help='compare what a save would write only; three times as fast')
    parser.add_argument('--out', default='')
    asked = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')         # a Windows console may use another one
    only = set(asked.only.split(',')) - {''} or None
    more = {name: value for name, value in (('undo_limit', asked.undo_limit), ('overlap', asked.overlap), ('live', asked.live)) if value}
    if asked.command == 'shrink':
        made = row(asked.seed, asked.steps, only, asked.wide, **more)
        error = play(made.steps, made.options, asked.seed, disk=not asked.no_disk)
        if error is None:
            return print('holds')
        steps, options, error = shrink(error.steps, made.options, asked.seed, error.kind, disk=not asked.no_disk)
        return print(json.dumps(dict(seed=asked.seed, kind=error.kind, detail=error.detail[:600], options=options, steps=steps), ensure_ascii=False, indent=1))
    first, last = map(int, asked.seeds.split(':'))
    kinds, examples, done, made_of, refused = Counter(), {}, Counter(), Counter(), Counter()
    for seed in range(first, last):
        made = row(seed, asked.steps, only, asked.wide, **more)
        error = play(made.steps, made.options, seed, disk=not asked.no_disk)
        done['rows'] += 1
        done['edits'] += len(LAST.log)
        made_of.update(name for name, *_ in LAST.log)
        refused.update(LAST.refused)
        if error is not None:
            kinds[error.kind] += 1
            examples.setdefault(error.kind, []).append(dict(seed=seed, steps=len(error.steps), detail=error.detail[:300]))
    report = dict(done=dict(done), made=dict(made_of.most_common()), refused=dict(refused.most_common(12)), broken=sum(kinds.values()), kinds=kinds.most_common(), examples={k: v[:4] for k, v in examples.items()})
    if asked.out:
        Path(asked.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
