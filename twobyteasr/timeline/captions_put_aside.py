"""The captions a generated cut put aside, while they wait for the next cut or the full recording.

What is done to the whole project meanwhile does not reach them in ``studio_state[STASH_KEY]``.
``CaptionsPutAside`` opens the stash for one edit and brings them up to date:

* They are converted like the project was: text, word texts and Chinese translations (简体/繁體).
* They go to the speaker they were merged into. Those of an ignored speaker stay ignored. Those of
  a deleted track wait for the full recording and bring their speaker back: only the captions that
  were on the timeline were deleted with it.
* Each carries its own translation record. One made for a piece in a cut stays with that piece as
  long as it is shown, then among the older versions of the caption's own; one made for the whole
  text is the newer one.

The stash holds ``entries`` and, for all of them, the ``speakers`` they may name and the ``scripts``
they are written in. An entry keeps the speaker it had when it was put aside: that speaker may
still be taken out of a group again.
"""
from __future__ import annotations

import copy

from ..projects.speaker_organization import present_owner, rejoin_speakers
from ..projects.studio_project import StudioCue, speaker_record
from ..studio.studio_chinese_script import follow_conversions, scripts_of
from ..subtitle_rules import subtitle_translation as st
from .caption_translation_splice import stored_translations
from .studio_caption_timeline import STASH_KEY, stash_generated_edit_captions, take_stashed_captions


class CaptionsPutAside:
    """The stash of a draft (``project``), taken out of it until ``put_back``. Its metadata is its own."""

    def __init__(self, project, *, whole_recording=False):
        self.project = project
        stash = project.studio_state.get(STASH_KEY) or {}
        self.speakers = dict(stash.get('speakers') or {})
        # Older versions did not note the scripts: written before any conversion, or converted already.
        written = tuple(stash.get('scripts') or (None, None))
        self.entries = take_stashed_captions(project)
        self.previous = {}      # caption id: the speaker it was put aside with, where another has it now
        present = {speaker.id for speaker in project.speakers}
        for entry in self.entries:
            if written != scripts_of(project):
                follow_conversions(project, written, entry)
            cue = entry['cue']
            label = cue['speaker_id']
            if label not in present:
                cue['speaker_id'] = present_owner(project, cue['id'], label)
                if cue['speaker_id'] != label:
                    self.previous[cue['id']] = label
        self.awake = self._wake_ignored(present) if whole_recording else set()
        self.live = {cue.id: cue for cue in project.cues}

    def _wake_ignored(self, present):
        """Pieces of ignored speakers wait elsewhere. Put them on the draft: they were not deleted."""
        recovery = self.project.generation_metadata.get('speaker_recovery') or {}
        roles, cache = recovery.get('roles') or {}, recovery.get('cue_cache') or {}
        awake, there = [], {cue.id for cue in self.project.cues}
        for entry in self.entries:
            label = entry['cue']['speaker_id']
            if label in present or roles.get(label) != 'ignore' or not entry['parts']:
                continue
            awake += [StudioCue(**dict(copy.deepcopy(row), speaker_id=label)) for row in cache.get(label) or ()
                      if row['id'] in entry['parts'] and row['id'] not in there]
        self.project.cues = [*self.project.cues, *awake]
        return {cue.id for cue in awake}

    def share_out_translations(self, originals, entries):
        """Give the entries to put aside their translation; returns ``{caption id: record}`` for the timeline.

        ``originals``: what the edit started from, each with the captions it became (``rows``) and, if it was
        put aside before, that entry (``source``). None as a record: that caption has none any more.
        """
        now = {cue.id: cue for cue in self.project.cues}
        waiting = {entry['cue']['id']: entry for entry in entries}
        holders = [original for original in originals if original.source or original.cue.id in self.live]
        pieces = {original.cue.id: original.source['parts'] if original.source else [original.cue.id]
                  for original in holders}
        wanted = {key for parts in pieces.values() for key in parts} | waiting.keys()
        records = stored_translations(self.project, [cue for key, cue in self.live.items() if key in wanted])
        for key, entry in waiting.items():
            if key not in pieces and key in records:
                entry['translation'] = records[key]
        shown = dict.fromkeys(self.awake - now.keys())
        for original in holders:
            key = original.cue.id
            whole = original.source.get('translation') if original.source else records.get(key)
            # A translation made for the very text that is shown again belongs to that piece.
            kept = {part for part in pieces[key] if part in records and part in now
                    and now[part].text == self.live[part].text and _said(records[part]) != _said(whole)}
            for part in sorted(pieces[key], key=lambda part: part != key):
                if part in records and part not in kept:
                    whole = _newest(whole, records[part], original.cue.text)
            if key in waiting:
                waiting[key].pop('translation', None)
                if whole:
                    waiting[key]['translation'] = whole
            # Of several pieces one shows the translation of the whole caption, as after a first cut.
            rows = [row.id for row in original.rows]
            holder = key if key in rows else rows[0] if rows and not original.held else None
            for row in rows:
                record = whole if row == holder else None
                if row not in kept and records.get(row) != record:
                    shown[row] = record
        return shown

    def settle_speakers(self, originals):
        """Give every caption that came out of the stash a speaker the project knows."""
        self.previous.update((original.cue.id, original.previous) for original in originals if original.previous)
        rejoin_speakers(self.project, [
            (row, original.previous or row.speaker_id, original.source['parts'] if original.source else ())
            for original in originals if not original.unlisted for row in original.rows], self.speakers)

    def put_back(self, entries, fresh):
        """Leave ``entries`` in the stash; ``fresh`` are those of them that this edit put there."""
        present = {speaker.id: speaker_record(speaker) for speaker in self.project.speakers}
        for entry in fresh:
            entry.pop('speaker_unlisted', None)
            if entry['cue']['speaker_id'] not in present:
                entry['speaker_unlisted'] = True
        for entry in entries:
            previous = self.previous.get(entry['cue']['id'])
            if previous and entry['cue']['speaker_id'] == present_owner(self.project, entry['cue']['id'], previous):
                entry['cue']['speaker_id'] = previous
        stash_generated_edit_captions(self.project, entries)
        if entries:
            self.project.studio_state[STASH_KEY].update(
                speakers={**self.speakers, **present}, scripts=list(scripts_of(self.project)))


def _said(record):
    """What a translation says and for which text."""
    return tuple((record or {}).get(key) or '' for key in ('text', 'source_sha'))


def _newest(whole, piece, text):
    """The translation of a caption with ``text`` once a piece of it, with the record ``piece``, is gone."""
    if not (whole or {}).get('text') or st.status_of(piece, text) in {st.DONE, st.MANUAL}:
        return copy.deepcopy(piece)
    if not piece.get('text') or piece['text'] == whole['text']:
        return whole
    older = {}
    for record in (*st._pushed_previous(piece), *(whole.get('previous') or ())):
        older.setdefault(record.get('text'), record)
    return dict(whole, previous=list(older.values())[:st.MAX_PREVIOUS])
