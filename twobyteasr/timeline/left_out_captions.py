"""The captions a generated cut put aside, while they wait for the next cut or the full recording.

What is done to the whole project meanwhile does not reach them in ``studio_state[STASH_KEY]``.
``LeftOutCaptions`` opens the stash for one edit and brings them up to date:

* They are converted like the project was: text, word texts and Chinese translations (简体/繁體). A locked
  caption is not.
* They go to the speaker who has their speaker's captions now (``set_aside_captions.holders``). Those
  of a deleted track wait for the full recording and bring their speaker back: only the captions
  that were on the timeline were deleted with it.
* Those of an ignored speaker stay as they are. ``set_aside_captions`` puts them through the cuts
  they missed when the speaker returns.
* Each carries its own translation record. One made for a piece in a cut stays with that piece as
  long as it is shown, then among the older versions of the caption's own; one made for the whole
  text is the newer one.

The stash holds ``entries`` and, for all of them, the ``speakers`` they may name and the ``scripts``
they are written in; an entry that is behind the others has ``scripts`` of its own. An entry keeps the
speaker it had when it was put aside: that speaker may still be taken out of a group again.
"""
from __future__ import annotations

import copy

from ..projects.speaker_organization import rejoin_speakers
from ..projects.studio_project import speaker_record
from ..subtitle_rules import subtitle_translation as st
from .caption_translation_splice import stored_translations
from .set_aside_captions import holders, on_the_timeline, pieces_away
from .studio_caption_timeline import STASH_KEY, stash_generated_edit_captions, take_stashed_captions


class LeftOutCaptions:
    """The stash of a draft (``project``), taken out of it until ``put_back``. Its metadata is its own."""

    def __init__(self, project, locked=()):
        from ..studio.studio_chinese_script import follow_conversions, scripts_of
        self.project, self.scripts = project, list(scripts_of(project))
        stash = project.studio_state.get(STASH_KEY) or {}
        self.speakers = dict(stash.get('speakers') or {})
        self.live = {cue.id: cue for cue in project.cues}
        self.away = pieces_away(project)
        self.entries, self.ignored = [], []
        self.previous = {}      # caption id: the speaker it was put aside with, where another has it now
        for entry, track in on_the_timeline(project, take_stashed_captions(project)):
            # Older versions did not note the scripts: written before any conversion, or converted already.
            written = tuple(entry.pop('scripts', None) or stash.get('scripts') or (None, None))
            if track is None and self.live.keys().isdisjoint(entry['parts']):
                self.ignored.append(dict(entry, scripts=list(written)))
                continue
            cue = entry['cue']
            if track not in {None, cue['speaker_id']}:
                self.previous[cue['id']] = cue['speaker_id']
                cue['speaker_id'] = track
            if list(written) != self.scripts:
                follow_conversions(project, written, entry, locked)
            self.entries.append(entry)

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
        shown = {}
        for original in holders:
            key = original.cue.id
            whole = original.source.get('translation') if original.source else records.get(key)
            # A translation made for the very text that is shown again belongs to that piece.
            kept = {part for part in pieces[key] if part in records and part in now
                    and now[part].text == self.live[part].text and _said(records[part]) != _said(whole)}
            # An explicit clear also applies on return. A single manual edit to a child
            # replaces the shared parent's record, as does a revision after rewriting
            # the source. Independent translations of several parts stay in history.
            changed = [part for part in pieces[key] if part in records and part not in kept
                       and _said(records[part]) != _said(whole)]
            clear = next((part for part in changed if records[part].get('cleared')), None)
            if len(changed) > 1 and clear is not None:
                # A joined caption must not republish text the editor cleared.
                history = {}
                for record in (records[clear], *(records[part] for part in changed if part != clear), whole):
                    for previous in st._pushed_previous(record):
                        history.setdefault((previous.get('text'), previous.get('source_text')), previous)
                whole = dict(copy.deepcopy(records[clear]), previous=list(history.values())[:st.MAX_PREVIOUS])
            elif len(changed) == 1 and records[changed[0]].get('origin') == st.ORIGIN_MANUAL and (
                    changed[0] != key or records[changed[0]].get('cleared')
                    or (whole or {}).get('source_sha') != st.source_sha(original.cue.text)):
                whole = copy.deepcopy(records[changed[0]])
            else:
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
        rejoin_speakers(self.project, [(row, original.previous or row.speaker_id)
                                       for original in originals if not original.unlisted for row in original.rows],
                        self.speakers)

    def put_back(self, entries, fresh):
        """Leave ``entries`` in the stash; ``fresh`` are those of them that this edit put there."""
        present = {speaker.id: speaker_record(speaker) for speaker in self.project.speakers}
        for entry in fresh:
            entry.pop('speaker_unlisted', None)
            if entry['cue']['speaker_id'] not in present:
                entry['speaker_unlisted'] = True
        holder = holders(self.project)
        for entry in entries:
            previous = self.previous.get(entry['cue']['id'])
            if previous and entry['cue']['speaker_id'] == holder(previous):
                entry['cue']['speaker_id'] = previous
        stash_generated_edit_captions(self.project, self.ignored + entries)
        if self.ignored or entries:
            self.project.studio_state[STASH_KEY].update(
                speakers={**self.speakers, **present}, scripts=list(self.scripts))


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
