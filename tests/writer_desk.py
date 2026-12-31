"""One project on two desks: the plain editor, and the editor with the Rust writer.

The same keys go to both. ``meaning`` is what a user can see or export; ids that each side makes
up are numbered in timeline order. Everything but the window is real: commands, history, writer, files.
"""
import copy
import json
import pickle
import os
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from scripts.verify_document_matched import fixture
from twobyteasr.projects import caption_reclaim, project_fields
from twobyteasr.projects.save_ownership import access, bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.unified_document import attached, bind, release
from twobyteasr.studio import native_intent
from twobyteasr.studio.history_drawer_ui import FIELDS, HistoryStack, _plain, journal
from twobyteasr.studio.timeline_selection import TimelineSelectionMixin
from twobyteasr.timeline.studio_selection import ClipSelection


def needs_writer():
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox with Rust worker')


def spoken(movie, cues, *, count=3, **state):
    """The fixture film with these captions; each word measured, as recognition writes them.

    ``cues``: ``(id, start, end, [(word, start, end), ...])``; no words: a caption typed by hand."""
    data = fixture(movie, 3, count)
    data['cues'], instances, evidence = [], {}, {}
    for key, start, end, parts, *speaker in cues:
        text = ''.join(part[0] for part in parts) or f'没有词的{key}'
        refs = ['e' + key] if parts else []
        data['cues'].append(dict(id=key, speaker_id=speaker[0] if speaker else 'S00', start_ms=start, end_ms=end,
                                 text=text, evidence_refs=refs))
        rows, at = [], 0
        for word, a, b in parts:
            rows.append(dict(text=word, char_start=at, char_end=at + len(word), start_ms=a, end_ms=b, evidence_ref='e' + key))
            at += len(word)
        basis = 'exact_token_text' if parts else 'missing_word_timestamps'
        if parts:
            evidence['e' + key] = dict(words=[dict(text=w, start_ms=a, end_ms=b) for w, a, b in parts])
        instances[key] = dict(source_cue_id=key, source_start_ms=start, source_end_ms=end, evidence_refs=refs,
                              text=text, words=rows, word_alignment=basis, word_base_interval=[start, end],
                              word_base_words=copy.deepcopy(rows), word_base_alignment=basis,
                              word_clock_offset_ms=0, evidence_clock_offset_ms=0)
    data['speakers'] = [dict(id=s, name=s) for s in dict.fromkeys(c['speaker_id'] for c in data['cues'])]
    data['asr_evidence'] = evidence
    data['studio_state'].update(caption_timeline=dict(version=1, instances=instances,
                                                      source_archive=copy.deepcopy(data['cues'])), **state)
    return data


class Page(QWidget):
    pass


class Desk:
    def __init__(self, data, path, *, rust):
        self.path, self.rust, self.page, self.rests = Path(path), rust, None, Counter()
        self._sit(SubtitleProject.from_dict(copy.deepcopy(data)))

    def _sit(self, project):
        QApplication.instance() or QApplication([])
        if '_formal_owner' not in vars(project):                # a loaded project has its owner
            own_loaded_project(project)
        bind_studio_reader(project)
        page = self.page = Page()
        page.project = project
        page.timeline = SimpleNamespace(
            playhead_ms=0, clip_selection=ClipSelection, locked_speakers=set(), selected_segment_ids=set(),
            selected_segment_id='', selected_video_clip_id='', selected_audio_clip_ids=set(), selected_track_header=None,
            selected_video_track_id='', selected_audio_track_id='', selected_transition_id='',
            refresh_media_graph=lambda: None, set_playhead=lambda at: None, project=None)
        page.timeline.drop_gone_clips = lambda project: TimelineSelectionMixin.drop_gone_clips(page.timeline, project)
        page._seek = lambda at: None
        page._sync_multitrack_preview_at = lambda at: None
        page.save_state = SimpleNamespace(setText=lambda text: None, setToolTip=lambda text: None)
        page.undo_stack = HistoryStack(page)
        self.session = bind(project) if self.rust else None
        self.store = StudioRevisionStore(project)
        state_for(project).subscribe(self.store.consume)

    def rest(self):
        """A second without a key: the window takes back captions that a command had borrowed."""
        project = self.project
        if not self.rust or not vars(project)['_formal_owner'].legacy:
            return
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(caption_reclaim, 'SMALLEST', 1)
            ready = caption_reclaim.prepare(project, state_for(project).revision)
            assert ready is not None
            self.rests[caption_reclaim.take(project, ready, self.store, lambda runtime: None)] += 1

    @property
    def project(self):
        return self.page.project

    @property
    def stack(self):
        return self.page.undo_stack

    @property
    def head(self):
        return journal(self.project)['head']

    def key(self, action, at):
        from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
        self.page.timeline.playhead_ms = at
        push_playhead_edit(self.stack, self.project, action, at, page=self.page)

    def cut(self, start, end):
        from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        sounds = [clip for track in self.project.audio_tracks for clip in track.clips]
        if start >= max(part.timeline_out_ms for part in (*sequence_of(self.project).segments, *sounds)):
            raise ValueError('after the end of the film')
        if not native_intent.ripple(self.page, [(start, end)]):
            self.stack.push(ripple_ranges_command(self.project, [(start, end)], page=self.page, include_independent_audio=True))

    def push(self, make):
        with access(self.project):
            command = make(self.project)
        self.stack.push(command)

    def type(self, make, find, text):
        """A new wording, by the way the caption box takes where it can."""
        from twobyteasr.studio.native_text import submit
        controller = SimpleNamespace(page=self.page, session=SimpleNamespace(project=self.project, undo_stack=self.stack))
        with access(self.project):
            cue = find(self.project)
        done = submit(controller, cue, text, '编辑字幕')
        self.rests[f'typed natively: {done}'] += 1
        if done is None:
            self.push(make)

    def save(self, *, generation=1):
        """Ctrl+S: the check against the writer, then the file. With the writer, the way of the window's queue."""
        from twobyteasr.projects.studio_save import capture_manual_save
        checked = capture_manual_save(self.page, self.project, generation)
        if not self.rust:
            save_project_revision(checked, self.path, compact=True)
            return
        from twobyteasr.projects.project_disk import writing
        from twobyteasr.projects.unified_background import capture_background
        from twobyteasr.projects.unified_storage import save
        background = capture_background(self.page, self.project, generation, storage=True)
        request = SimpleNamespace(kind='formal', revision=background.resolve(), path=self.path, session_id='desk')
        with writing(self.path, getattr(self.project, '_studio_disk_version', None)) as ticket:
            save(background, request, ticket)
            self.project._studio_disk_version = ticket.receipt()

    def reopen(self):
        self.close()
        self._sit(load_project(self.path))

    def close(self):
        if self.page is not None:
            release(self.project)
            self.page.close()
            self.page = None

    def fields(self):
        with access(self.project):
            return json.loads(json.dumps({name: _plain(self.project, name) for name in FIELDS if name != 'asr_evidence'},
                                         default=_plain_value, ensure_ascii=False))

    def meaning(self):
        return meaning(self.fields())

    def copies_agree(self, note=''):
        """The helper process packs the history and writes files from a copy of the captions: it must hold what this one holds."""
        from twobyteasr.timeline.caption_revision import current
        root = current(self.project)
        if root is None:
            return
        copy_ = pickle.loads(pickle.dumps(root, 5))
        held, sent = ([[row.id, row.start_ms, row.end_ms, row.text, *map(_plain_value_or_none, one.row_state(row.id))] for row in one.tree]
                      for one in (root, copy_))
        same(held, sent, f'{note}: the captions here -> the copy in another process')
        # A save and the history read the word times of the whole document, the screen those of one caption (2026-12-25).
        whole = (root.field('studio_state', history=False).get('caption_timeline') or {}).get('instances') or {}
        alone = {row.id: root.row_state(row.id)[0] for row in root.tree}
        same({key: _plain_value_or_none(whole.get(key)) for key in alone}, {key: _plain_value_or_none(row) for key, row in alone.items()},
             f'{note}: the word times of the whole document -> of each caption')

    def writer(self):
        """What the writer holds, in the same words."""
        names = [name for name in FIELDS if name != 'asr_evidence']
        return meaning(json.loads(json.dumps(self.session.client.request('studio_subset', fields=names), default=_plain_value)))


def _plain_value_or_none(value):
    return None if value is None else json.loads(json.dumps(value, default=_plain_value, ensure_ascii=False))


def _plain_value(value):
    if hasattr(value, 'to_dict'):
        return value.to_dict()
    if hasattr(value, 'keys'):
        return dict(value)
    return list(value) if hasattr(value, '__iter__') else vars(value)


# Notes and clocks that differ between two runs of the same edit, or say the same in two ways.
_RUN = frozenset(('updated_at', 'appearance_generation', 'segment_lineage', 'history', 'editor_branch_journal_v1',
                  *project_fields.record_notes()))
# Left out by a writer that has nothing to say, written out by the other.
_EMPTY = (None, [], {}, '', False, 0)


# A caption or clip that is gone but still named, or a generated file, under an id each side made up.
_MADE_UP = re.compile(r'-(?:part|split|r)-?[0-9a-f]{8,32}$|(?<=^transition)-[0-9a-f]{12}$|(?<=^gen)-[0-9a-f]{32}$')


def _tidy(value):
    if isinstance(value, dict):
        return {key: _tidy(item) for key, item in value.items() if key not in _RUN and item not in _EMPTY}
    return [_tidy(item) for item in value] if isinstance(value, list) else value


def meaning(data):
    state = data['studio_state']
    instances = (state.get('caption_timeline') or {}).get('instances', {})
    cues = sorted(data['cues'], key=lambda row: (row['start_ms'], row['end_ms'], row['text']))
    order = [clip['id'] for tracks in ('video_tracks', 'audio_tracks') for track in data[tracks] for clip in track['clips']]
    order += [cue['id'] for cue in cues]
    names = {key: f'#{number}' for number, key in enumerate(order)}

    def words(cue):
        receipt = instances.get(cue['id'], {})
        # A caption typed by hand has no words of its own to begin with, or has lost them: the same thing to whoever reads it.
        review = str(receipt.get('needs_review') or '').replace('structural_edit_requires', 'independent_caption_requires')
        if receipt.get('text', cue['text']) != cue['text']:         # words of an older text: none
            receipt = {}
        return dict(words=[[word['text'], word['char_start'], word['char_end'], word['start_ms'], word['end_ms']]
                           for word in receipt.get('words') or ()], review=review)

    formal = {group: {key: value for key, value in data[group].items() if project_fields.formal(group, key)
                      and key != 'caption_timeline'} for group in project_fields.GROUPS}
    for bank in ('cue_statuses', 'manual_caption_text'):    # a caption that is gone may leave these behind
        if formal['studio_state'].get(bank):
            formal['studio_state'][bank] = {key: value for key, value in formal['studio_state'][bank].items() if key in names}
    records = formal['generation_metadata'].get('translation_records')
    if records:                                             # one made from an old text says nothing the text does not
        kept = {key: row for key, row in records['records'].items() if not row.get('legacy')}
        formal['generation_metadata']['translation_records'] = dict(records, records=kept) if kept else None
    others = [name for name in FIELDS if name not in ('cues', 'edit_sequence', 'asr_evidence', *project_fields.GROUPS)]
    result = _tidy(dict({name: data[name] for name in others},
                        media_pool=[project_fields.formal_media(row) for row in data['media_pool']],
                        cues=[dict(cue, **words(cue)) for cue in cues], sequence=data['edit_sequence'], **formal))

    def rename(value):
        if isinstance(value, dict):
            return {rename(key): rename(item) for key, item in value.items()}
        if isinstance(value, list):
            return [rename(item) for item in value]
        return names.get(value) or _MADE_UP.sub('-new', value) if isinstance(value, str) else value
    return rename({'cues': [], **result})


def alike(plain, seen):
    """``plain`` as the writer may show it: the plain program looks for lost word times again whenever a caption
    without them moves; with the writer that happens at the next cut through it, or at the next opening. A caption
    with no whole word left may show either."""
    if len(plain['cues']) != len(seen['cues']):
        return plain
    rows = []
    for row, other in zip(plain['cues'], seen['cues']):
        found = other.get('words')
        if not found or 'words' not in row and str(row.get('review', '')).endswith('no_complete_surviving_token'):
            row = {key: value for key, value in row.items() if key != 'words'} | ({'words': found} if found else {})
        rows.append(row)
    return dict(plain, cues=rows)


def differences(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [row for key in sorted(a.keys() | b.keys()) for row in differences(a.get(key), b.get(key), f'{path}.{key}')]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [row for i, pair in enumerate(zip(a, b)) for row in differences(*pair, f'{path}[{i}]')]
    return [] if a == b else [f'{path}: {json.dumps(a, ensure_ascii=False)[:200]} -> {json.dumps(b, ensure_ascii=False)[:200]}']


def same(a, b, note=''):
    found = differences(a, b)
    assert not found, '\n'.join([str(note), *found[:12]])
