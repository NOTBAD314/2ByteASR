"""Line breaks the AI has already answered, kept until the captions have them.

A run asks in batches and hands everything over at its end, but each answer is paid for when it arrives. It is
noted here at once, so after a crash, a closed window or a cancel the next run of the same captions asks only for
the rest. Nothing starts by itself, and a kept answer passes the same checks as a new one. Only break positions
are stored, no caption text; a caption that was edited since is a new question.

``KeptReplies`` does the same for recognition itself, in languages that are written with spaces."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

KEPT_PROJECTS = 200
LARGEST = 4_000_000                 # bytes in one project's file before leftovers of old runs are dropped
FIELDS = ('action', 'break_after', 'split_after_chars', 'space_after_chars', 'waits')
_here = {}                          # question -> answer this program got and has not used yet; None once it is used


class LineBreakAnswers:
    def __init__(self, project_id, *, waits_for_words=False):
        """``waits_for_words``: this caller measures missing word times itself and then uses the answer after all."""
        from ..recognition.task_journal import digest
        from ..runtime_paths import user_data_root
        self.owner = str(project_id)
        self.path = user_data_root() / 'cache' / 'text-ai' / f'line-breaks-{digest(self.owner)}.jsonl'
        self.waits_for_words = waits_for_words
        self.address = ''                   # of the service: two of the user's own often have one model name
        self.asked_again = frozenset()      # captions whose saved project already has an answer: another is wanted
        self.questions = {}                 # range id -> question

    def recall(self, ranges, *question):
        """The answers for ``ranges``; ``question`` is everything else that decides what the AI is asked."""
        from ..recognition.task_journal import digest
        kept, rows = self._read(), {}
        for unit in ranges:
            key = digest([1, self.owner, self.address, *question, unit.candidates, unit.char_start, len(unit.cue.text),
                          [(cue.text, cue.start_ms, cue.end_ms, cue.speaker_id) for cue in unit.originals]])
            self.questions[unit.cue.id] = key
            if key in _here:
                row = _here[key]
            else:
                row = None if {cue.id for cue in unit.originals} <= self.asked_again else kept.get(key)
            if row and (self.waits_for_words or not row.get('waits')):
                rows[unit.cue.id] = {**row, 'cue_id': unit.cue.id}
        try:
            if self.path.stat().st_size > LARGEST:
                self.path.unlink()
                self.keep(rows)
        except OSError:
            pass
        return rows

    def keep(self, rows, **note):
        """Note ``{range id: answer}``, in memory as well: a full disk must not cost what a cancelled run was told."""
        entries = {self.questions[key]: {name: value for name, value in {**row, **note}.items() if name in FIELDS}
                   for key, row in rows.items()}
        _here.update(entries)
        self._append(entries)

    def used(self, range_ids):
        """In the captions now, so asking again is a new question. The file still has them, should the program end
        before the project is saved."""
        _here.update((self.questions[key], None) for key in range_ids if key in self.questions)

    def forget(self, range_ids):
        entries = {self.questions[key]: None for key in range_ids if key in self.questions}
        _here.update(entries)
        self._append(entries)

    def _read(self):
        kept = {}
        for _ in range(5):
            try:
                lines = self.path.read_bytes().splitlines()
                break
            except FileNotFoundError:
                return kept
            except OSError:             # held by a scanner for a moment
                time.sleep(.05)
        else:
            return kept
        for line in lines:
            try:
                key, row = json.loads(line)
            except (ValueError, TypeError):
                continue            # the line that was being written when the program ended
            if isinstance(key, str) and (row is None or isinstance(row, dict)):
                kept[key] = row
        return kept

    def _append(self, entries):
        if not entries:
            return
        try:
            new = not self.path.exists()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open('ab') as file:
                file.write(('\n' + ''.join(json.dumps(entry) + '\n' for entry in entries.items())).encode('utf-8'))
                file.flush()
                os.fsync(file.fileno())
            if new:
                old = sorted(self.path.parent.glob('line-breaks-*.jsonl'), key=lambda path: path.stat().st_mtime)
                for path in old[:-KEPT_PROJECTS]:
                    path.unlink(missing_ok=True)
        except OSError:
            pass


class KeptReplies:
    """Recognition's own line breaking in languages with spaces between words. Each whole reply is noted next to the
    batches of the other languages, under the exact request: the same film then replays them up to the first request
    that was not answered yet."""

    def __init__(self, cache_context, provider_snapshot):
        from ..recognition.cache import api_stage_force_refresh
        self.folder = Path(cache_context['cache_dir']) / 'api_batches' / 'grouped'
        self.identity = [cache_context['identity'], provider_snapshot.fingerprint]
        self.fresh = api_stage_force_refresh('grouped')
        self.asked = {}                         # note -> the utterances of that request

    def asking(self, ask):
        """``ask(messages)`` that looks at the notes first."""
        from ..recognition.cache import atomic_write_json, stable_digest
        from .english_segmentation import parse_ai_breaks

        def complete(messages):
            path = self.folder / f'words-{stable_digest([self.identity, messages])}.json'
            again = path in self.asked          # the same request twice in one run: its first reply was no use
            self.asked[path] = {str(row['id']).split('~')[0] for row in json.loads(messages[-1]['content'])['utterances']}
            if not self.fresh and not again:
                try:
                    return str(json.loads(path.read_text(encoding='utf-8'))['reply'])
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            reply = ask(messages)
            if not parse_ai_breaks(reply).partial:
                try:
                    self.folder.mkdir(parents=True, exist_ok=True)
                    atomic_write_json(path, {'reply': reply})
                except (OSError, TypeError):
                    pass
            return reply
        return complete

    def finished(self, cues):
        """An utterance whose breaks had to come from the local rules is asked for again next time, with its batch, as
        in the other languages."""
        local = {str(part['source_id']) for cue in cues for part in cue.source_spans
                 if cue.grouping_origin not in ('ai_accepted', 'local_orphan_join', 'source_unchanged_short')}
        for path, utterances in self.asked.items():
            if not utterances.isdisjoint(local):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
