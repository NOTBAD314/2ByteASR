"""Studio: convert a project's Chinese subtitles between 简体 and 繁體 (2026-10-19, ADR 0132).

The home page choice 繁体中文 converts recognized subtitles once, at delivery.
This command does the same for an existing project, either way, as one undo
step: ``cue.text`` and ``original_text`` are rewritten with the local table
(``subtitle_rules/chinese_script.py``), and the project records
``generation_metadata.language.script``, which later glossary checks and
newly produced text follow.

Every character becomes exactly one character, so timings, speakers, cue ids,
clip mapping and word receipts stay valid: receipts and term word overrides
keep their measured times and only show the new characters; translations whose
source was the old text keep their status. Lines with kana or Hangul are left
alone.
"""
from __future__ import annotations
from collections.abc import Mapping

import copy
from dataclasses import dataclass

from ..i18n import tr
from ..projects.document_read import caption_list, read_cues, read_fields, read_records_only, read_value
from ..subtitle_rules import chinese_script
from ..subtitle_rules.chinese_script import SIMPLIFIED, TRADITIONAL
from ..timeline import set_aside_captions
from ..timeline.caption_locks import locked_ids
from ..timeline.studio_commands import MutationOrigin, ReplaceCuesCommand

SCRIPT_LABELS = {SIMPLIFIED: '简体中文', TRADITIONAL: '繁体中文'}
SHORT_LABELS = {SIMPLIFIED: '简体', TRADITIONAL: '繁体'}
_MISSING = object()


@dataclass(frozen=True)
class ScriptChange:
    cue_id: str
    before: str
    after: str
    original_before: str
    original_after: str
    held: bool = False


def is_chinese_project(project) -> bool:
    """Chinese subtitles: the recorded language is Chinese, or older projects without one."""
    from ..subtitle_rules.language_rules import project_language
    return project is not None and project_language(project) in ('', 'zh')


def _convertible(text: str) -> bool:
    return not any('぀' <= ch <= 'ヿ' or 'ㇰ' <= ch <= 'ㇿ' or '가' <= ch <= '힣'
                   for ch in text)


def _converted(text: str, script: str) -> str:
    if not text or not _convertible(text):
        return text
    value = chinese_script.convert_text(text, script)
    return value if len(value) == len(text) else text


def _held(project):
    for entry in set_aside_captions.left_out(project):
        yield entry['cue'], entry.get('translation'), entry
    if set_aside_captions.waiting(project):
        for cue in set_aside_captions.captions(project):
            yield dict(id=cue.id, text=cue.text, original_text=cue.original_text,
                       speaker_id=cue.speaker_id), None, {}


def _held_tracks(project):
    """Resolve the current speaker chain and live pieces once per pass over the stash."""
    from ..projects.document_read import read_lookup
    owner = live = None
    for row, _, entry in _held(project):
        speakers = {row['speaker_id']}
        parts = entry.get('parts') or ()
        if entry:
            if owner is None:
                owner = set_aside_captions.holders(project)
                live = read_lookup(project)
            speakers.add(owner(row['speaker_id']))
            speakers.update(live[key].speaker_id for key in parts if key in live)
        yield row['id'], speakers, parts


def _conversion_locks(project, page=None, ids=None, *, layer='original'):
    locked = locked_ids(project, page, ids, layer=layer)
    if ids is None:
        from ..timeline.caption_locks import _locks
        tracks, singles = _locks(project, page)
        if not tracks and not singles:
            return locked
        for key, speakers, parts in _held_tracks(project):
            if ((layer == 'translation' and 'translation' in tracks)
                    or key in singles or not tracks.isdisjoint(speakers)
                    or not locked.isdisjoint(parts)):
                locked.add(key)
    return locked


def _script_change(key, text, original, script, held=False):
    after, raw = _converted(text, script), _converted(original or '', script)
    if text != after or (original or '') != raw:
        return ScriptChange(key, text, after, original or '', raw, held)


def _translation_change(key, record, fallback, script, held=False):
    from ..subtitle_rules.subtitle_translation import record_target
    if record.get('cleared') or record_target(record.get('target')) not in (SIMPLIFIED, TRADITIONAL):
        return None
    return _script_change(key, str(record.get('text') or fallback or ''), '', script, held)


def plan_conversion(project, script: str, cue_ids=None, *, layer='original', page=None) -> list[ScriptChange]:
    """Selection edits only visible lines. Whole-film edits include held source rows."""
    if layer == 'original' and not is_chinese_project(project):
        return []
    ids = None if cue_ids is None else set(cue_ids)
    locked = _conversion_locks(project, page, ids, layer=layer)
    from ..subtitle_rules.subtitle_translation import read_records
    records = read_records(project) if layer == 'translation' else {}
    rendered = read_value(project, 'generation_metadata', 'translations') or {}
    changes = {}
    for cue in read_records_only(project):
        if cue.id in locked or (ids is not None and cue.id not in ids):
            continue
        change = (_translation_change(cue.id, records.get(cue.id) or {}, rendered.get(cue.id), script)
                  if layer == 'translation' else _script_change(cue.id, cue.text, cue.original_text, script))
        if change:
            changes[cue.id] = change
    if ids is None:
        for row, saved, _ in _held(project):
            key = row['id']
            if key in locked or key in changes:
                continue
            change = (_translation_change(key, saved or records.get(key) or {}, rendered.get(key), script, True)
                      if layer == 'translation' else _script_change(key, row['text'], row.get('original_text'), script, True))
            if change:
                changes[key] = change
    return list(changes.values())


def _word_text(word_text: str, before: str, after: str, script: str) -> str:
    """A word's text once the cue piece it covers changed from ``before`` to ``after`` (same length)."""
    from ..recognition.cue_word_alignment import normalized_content
    if normalized_content(before, fold=False) == word_text:
        return normalized_content(after, fold=False)
    return _converted(word_text, script)


def _receipt_after(receipt: dict, change: ScriptChange, script: str) -> dict:
    moved = copy.deepcopy(receipt)
    for key in ('words', 'word_base_words'):
        for word in moved.get(key) or ():
            try:
                start, end = int(word['char_start']), int(word['char_end'])
                word['text'] = _word_text(str(word.get('text', '')), change.before[start:end],
                                          change.after[start:end], script)
            except (KeyError, TypeError, ValueError):
                word['text'] = _converted(str(word.get('text', '')), script)
    moved['text'] = change.after
    return moved


def _override_after(override: dict, change: ScriptChange, script: str) -> dict:
    """Term word overrides carry no indexes: their words follow the cue's content characters in order."""
    from ..recognition.cue_word_alignment import content_positions, normalized_content
    moved = copy.deepcopy(override)
    positions = [index for index, _char in content_positions(change.before, fold=False)]
    offset = 0
    for word in moved.get('words') or ():
        text = str(word.get('text', ''))
        size = len(normalized_content(text, fold=False))
        covered = list(dict.fromkeys(positions[offset:offset + size]))
        before = ''.join(change.before[index] for index in covered)
        if covered and normalized_content(before, fold=False) == normalized_content(text, fold=False):
            word['text'] = ''.join(change.after[index] for index in covered)
        else:
            word['text'] = _converted(text, script)
        offset += size
    moved['text'] = change.after
    return moved


def _word_state(project, changes, script):
    from ..timeline.studio_caption_timeline import KEY
    receipts = (read_fields(project, 'studio_state').get(KEY) or {}).get('instances', {}) or {}
    overrides = read_fields(project, 'studio_state').get('term_word_overrides', {}) or {}
    before = {'instances': {}, 'overrides': {}}
    after = {'instances': {}, 'overrides': {}}
    for change in changes:
        receipt = receipts.get(change.cue_id)
        if isinstance(receipt, dict) and receipt.get('text') == change.before and change.after != change.before:
            before['instances'][change.cue_id] = copy.deepcopy(receipt)
            after['instances'][change.cue_id] = _receipt_after(receipt, change, script)
        override = overrides.get(change.cue_id)
        if isinstance(override, dict) and override.get('text') == change.before and change.after != change.before:
            before['overrides'][change.cue_id] = copy.deepcopy(override)
            after['overrides'][change.cue_id] = _override_after(override, change, script)
    return before, after


def _translation_state(project, changes):
    """Translations made from the old text stay current: only the script of their source changed."""
    from ..subtitle_rules.subtitle_translation import read_records, source_sha
    records = read_records(project)
    before, after = {}, {}
    for change in changes:
        record = records.get(change.cue_id)
        if (isinstance(record, dict) and change.after != change.before
                and str(record.get('source_sha') or '') == source_sha(change.before)):
            before[change.cue_id] = copy.deepcopy(record)
            after[change.cue_id] = {**copy.deepcopy(record), 'source_text': change.after,
                                    'source_sha': source_sha(change.after)}
    return before, after


def scripts_of(project) -> tuple:
    """The script the whole project, and its Chinese translations, were last converted into (None: never)."""
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY
    language, records = (read_value(project, 'generation_metadata', key) for key in ('language', RECORDS_KEY))
    return (language.get('script') if isinstance(language, Mapping) else None,
            records.get('display_script') if isinstance(records, Mapping) else None)


def follow_conversions(project, written, entry, locked=(), *, current=None) -> None:
    """A caption that was put aside takes the conversions the project went through without it, unless it is locked.

    ``written``: ``scripts_of(project)`` from when it was put aside; ``current``: those to follow, as the project
    has them now unless given. ``entry`` holds its ``cue``, ``receipt``,
    ``override`` and ``translation``, which change in the way the commands of this module change a project.
    ``locked``: the tracks whose translations stay as they are now; their text was noted when the project was
    converted (``_note_conversion``)."""
    from types import SimpleNamespace
    from ..projects.studio_project import StudioCue
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY
    from ..timeline.studio_caption_timeline import KEY
    script, shown = scripts_of(project) if current is None else current
    cue = StudioCue(**entry['cue'])
    held = {name: {cue.id: entry[name]} if entry.get(name) else {} for name in ('receipt', 'override', 'translation')}
    alone = SimpleNamespace(
        cues=[cue], studio_state={KEY: {'instances': held['receipt']}, 'term_word_overrides': held['override'],
                                  'locked_cue_ids': read_value(project, 'studio_state', 'locked_cue_ids')},
        generation_metadata={'language': read_value(project, 'generation_metadata', 'language'),
                             RECORDS_KEY: {'records': held['translation']}})
    changes = plan_conversion(alone, script) if script and script != written[0] else ()
    if changes:
        words = _word_state(alone, changes, script)[1]
        held['receipt'].update(words['instances'])
        held['override'].update(words['overrides'])
        held['translation'].update(_translation_state(alone, changes)[1])
        cue.text, cue.original_text = changes[0].after, changes[0].original_after
        entry['cue'].update(text=cue.text, original_text=cue.original_text)
    alone.studio_state['locked_speakers'] = locked
    if shown and shown != written[1]:
        held['translation'].update(_translations_after(
            alone, plan_conversion(alone, shown, layer='translation'), shown))
    entry.update((name, row[cue.id]) for name, row in held.items() if row)


def _note_conversion(project, script, page=None, *, recorded=True):
    """What the conversion of the project leaves for captions that are not on the timeline: the ``studio_state``
    entries it changes, as they were and as they will be.

    ``recorded``: the project itself is noted as written in ``script`` from here on. It is not while something on the
    timeline is locked; nobody would know of the conversion later, so captions left out of a cut take it at once."""
    from ..timeline.studio_caption_timeline import DISABLED_KEY, STASH_KEY
    from .studio_text_tools import locked_tracks
    note, people = set_aside_captions.KEY, set_aside_captions.waiting(project)
    stash, locked = read_value(project, 'studio_state', STASH_KEY), locked_tracks(project, getattr(page, 'timeline', None))
    fixed = set(read_value(project, 'studio_state', 'locked_cue_ids') or ())
    was, shown = scripts_of(project)
    before = {note: read_value(project, 'studio_state', note), STASH_KEY: stash}
    after = {note: before[note], STASH_KEY: stash, DISABLED_KEY: read_value(project, 'studio_state', DISABLED_KEY, ())}
    lazily = recorded and was != script
    if stash and (not lazily or locked or fixed):
        # What is locked stays as it is, whether or not it is still locked when it returns.
        track, entries = set_aside_captions.holders(project), []
        for entry in stash['entries']:
            stays = entry['cue']['id'] in fixed or track(entry['cue']['speaker_id']) in locked
            if stays and lazily:
                entry = dict(entry, scripts=[script, shown])
            elif not stays and not lazily:
                written, entry = entry.get('scripts') or stash.get('scripts') or (None, None), copy.deepcopy(entry)
                follow_conversions(project, (None, written[1]), entry, current=(script, written[1]))
            entries.append(entry)
        after[STASH_KEY] = dict(stash, entries=entries)
    kept = sorted(people & locked)
    set_aside_captions.note(after, people, 'script', script=script, was=was, **({'kept': kept} if kept else {}))
    changed = [key for key in before if before[key] != after[key]]
    return {key: before[key] for key in changed}, {key: after[key] for key in changed}


def _translations_after(project, changes, script) -> dict:
    from ..subtitle_rules import subtitle_translation as st
    records, texts = st.read_records(project), {cue.id: cue.text for cue in read_records_only(project)}
    after = {}
    for change in changes:
        previous = records[change.cue_id]
        record = after[change.cue_id] = copy.deepcopy(previous)
        record.setdefault('previous', []).append({**copy.deepcopy(previous), 'previous': []})
        record.update(text=change.after, origin='manual', status=st.MANUAL, source_text=texts[change.cue_id],
                      source_sha=st.source_sha(texts[change.cue_id]), display_script=script)
    return after


def _convert_record(record, change, source, script):
    from ..subtitle_rules import subtitle_translation as st
    record['previous'] = st._pushed_previous(record)
    record.update(text=change.after, origin='manual', status=st.MANUAL,
                  source_text=source, source_sha=st.source_sha(source), display_script=script)


class _StoredScript:
    """Track locks for a pending edit. Ignored speakers replay the edit from the film journal."""
    def __init__(self, project, changes, script, *, translation=False):
        from ..timeline.studio_caption_timeline import STASH_KEY
        self.translation = translation
        self.ids = {item.cue_id for item in changes if item.held}
        self.speakers = set()
        self.links = []
        if not self.ids:
            return
        for key, speakers, _ in _held_tracks(project):
            if key in self.ids:
                self.speakers.update(speakers)
        if not translation:
            return
        stash = read_value(project, 'studio_state', STASH_KEY)
        if stash:
            detached = copy.deepcopy(stash)
            for entry in detached['entries']:
                row, record = entry['cue'], entry.get('translation')
                if record and row['id'] in self.ids and (change := _translation_change(row['id'], record, '', script)):
                    _convert_record(record, change, row['text'], script)
            if detached != stash:
                self.links.append(('studio_state', STASH_KEY, copy.deepcopy(stash), detached))

    def apply(self, project, redo):
        for field, key, old, new in self.links:
            getattr(project, field)[key] = copy.deepcopy(new if redo else old)


class ConvertChineseScriptCommand(ReplaceCuesCommand):
    """The project's subtitles written in 简体 or 繁體: exactly one undo step."""

    def __init__(self, project, script: str, changes=None, changed=None, *, set_project_script=True, page=None):
        script = chinese_script.normalize_script(script)
        changes = plan_conversion(project, script, page=page) if changes is None else list(changes)
        by_id = {change.cue_id: change for change in changes if not change.held}
        cues = []
        for cue in caption_list(project):
            change = by_id.get(cue.id)
            if change is not None:
                cue = copy.deepcopy(cue)
                cue.text, cue.original_text = change.after, change.original_after
            cues.append(cue)
        super().__init__(project, cues, tr('字幕转为{value}（{count} 条）', value=tr(SCRIPT_LABELS[script]),
                                           count=len(changes)), changed, MutationOrigin.SYSTEM)
        self.script = script
        self.changes = tuple(changes)
        language = read_value(project, 'generation_metadata', 'language', _MISSING)
        self._language_before = language if language is _MISSING else copy.deepcopy(language)
        self._language_after = {**(language if isinstance(language, dict) else {}), 'script': script}
        recorded = set_project_script and not locked_ids(project, page)
        if not recorded:
            self._language_after = self._language_before
            if not changes:
                self.setObsolete(True)
        self._words_before, self._words_after = _word_state(project, by_id.values(), script)
        self._noted = copy.deepcopy(_note_conversion(project, script, page, recorded=recorded)) if (
            set_project_script) else ({}, {})
        manual = read_value(project, 'studio_state', 'manual_caption_text') or {}
        revised = {item.cue_id: item.after for item in changes if not item.held and manual.get(item.cue_id) == item.before}
        if revised:
            self._noted[0]['manual_caption_text'] = dict(manual)
            self._noted[1]['manual_caption_text'] = {**manual, **revised}
        from ..timeline.studio_caption_timeline import locked_caption_speakers
        translate = 'translation' not in locked_caption_speakers(project, page)
        self._records_before, self._records_after = _translation_state(project, by_id.values()) if translate else ({}, {})
        self._stored_script = _StoredScript(project, changes, script)
        # Same IDs, no cut or join. Do not migrate an unrelated locked legacy translation.
        self._translations.active = False

    def caption_writes(self):
        from ..timeline.caption_locks import CaptionWrites
        writes = super().caption_writes()
        return CaptionWrites(writes.original, self._records_after.keys(), writes.destinations)

    def _mutate(self, cues) -> None:
        super()._mutate(cues)
        redo = cues is self.after
        metadata = self.project.generation_metadata
        language = self._language_after if redo else self._language_before
        if language is _MISSING:
            metadata.pop('language', None)
        else:
            metadata['language'] = copy.deepcopy(language)
        from ..timeline.studio_commands import _restore_word_state
        _restore_word_state(self.project, self._words_after if redo else self._words_before)
        self._stored_script.apply(self.project, redo)
        records = self._records_after if redo else self._records_before
        if records:
            from ..subtitle_rules.subtitle_translation import records_of
            live = records_of(self.project)
            for cue_id, record in records.items():
                live[cue_id] = copy.deepcopy(record)
        for key, noted in self._noted[1 if redo else 0].items():
            if noted:
                self.project.studio_state[key] = copy.deepcopy(noted)
            else:
                self.project.studio_state.pop(key, None)


def convert_project(page, script: str, *, layer='original', cue_ids=None) -> bool:
    """Push the conversion for the open project (no dialog): True when something changed."""
    project = getattr(page, 'project', None)
    if project is None or not chinese_script.available(script):
        return False
    if cue_ids is not None:
        cue_ids = tuple(cue_ids)
    skipped = _conversion_locks(project, page, cue_ids, layer=layer)
    def show_skipped():
        if skipped:
            message = tr('跳过锁定的字幕 {count} 条', count=len(skipped))
            hint = getattr(page, '_show_studio_hint', None)
            if callable(hint):
                hint(message)
            elif getattr(page, 'save_state', None) is not None:
                page.save_state.setText(message)
    changes = plan_conversion(project, script, cue_ids, layer=layer, page=page)
    if not changes:
        show_skipped()
    if layer == 'translation':
        if not changes:
            return False
        from ..subtitle_rules import subtitle_translation as st
        from .studio_bilingual import ApplyTranslationSnapshotCommand
        before = st.snapshot(project)
        after = copy.deepcopy(before)
        if after[st.RECORDS_KEY] is None:
            after[st.RECORDS_KEY] = st._empty_container(st.container_target(project))
        records = after[st.RECORDS_KEY]['records']
        rendered = after[st.RENDER_KEY]
        by_id = {cue.id: cue for cue in read_records_only(project)}
        held = {row['id']: row['text'] for row, *_ in _held(project)} if cue_ids is None else {}
        for change in changes:
            key = change.cue_id
            if change.held and (key in by_id or (key not in records and key not in (rendered or {}))):
                continue
            source = held[key] if change.held else by_id[key].text
            record = records.get(key)
            if record is None:
                record = records[key] = st._record(change.before, source, origin=st.ORIGIN_MANUAL,
                                                   target=st.container_target(project), legacy=True)
            _convert_record(record, change, source, script)
            if key in by_id or key in (rendered or {}):
                if rendered is None:
                    rendered = after[st.RENDER_KEY] = {}
                rendered[key] = change.after
        if cue_ids is None and not skipped:
            after[st.RECORDS_KEY]['display_script'] = script
        command = ApplyTranslationSnapshotCommand(project, before, after,
            [change.cue_id for change in changes if not change.held], label='中文译文简繁转换',
            beside=[change.cue_id for change in changes if change.held])
        command._stored_script = _StoredScript(project, changes, script, translation=True)
        outcome = command.outcome
        page.undo_stack.push(command)
        if not outcome['applied']:
            return False
    else:
        if not is_chinese_project(project):
            return False
        whole = cue_ids is None and not skipped
        if not changes and (not whole or chinese_script.project_script(project) == script):
            return False
        page.undo_stack.push(ConvertChineseScriptCommand(project, script, changes, set_project_script=cue_ids is None, page=page))
    sync_controls(page)
    refresh = getattr(page, '_refresh_ass_preview', None)
    if callable(refresh):
        refresh()
    if changes:
        show_skipped()
    return True


# ---------------------------------------------------------------- UI

def build_menu(page, menu) -> None:
    from PySide6.QtGui import QAction, QActionGroup
    group = QActionGroup(menu)
    group.setExclusive(True)
    page.chinese_script_actions = {}
    # A hidden submenu does not need the two conversion tables on the
    # first cut. Resolve both actions before the menu can receive input.
    menu.aboutToShow.connect(lambda: sync_controls(page))
    for script in (SIMPLIFIED, TRADITIONAL):
        # The current script is ticked; choosing the other one previews the conversion.
        action = QAction(tr(SCRIPT_LABELS[script]), menu)
        action.setObjectName('studioChineseScript_' + script)
        action.setCheckable(True)
        action.triggered.connect(lambda _checked=False, value=script: open_convert_dialog(page, value))
        group.addAction(action)
        menu.addAction(action)
        page.chinese_script_actions[script] = action
    menu.addSeparator()
    note = QAction(tr('只换字形，不改用词；时间、说话人和字词时间不变'), menu)
    note.setEnabled(False)
    menu.addAction(note)
    stack = getattr(page, 'undo_stack', None)
    if stack is not None:
        # Undo/redo of a conversion (and project reloads) keep the label right.
        from .published_caption_edit import after_stack
        def sync_after_edit(_index):
            delta = getattr(getattr(page.project,'_studio_state_runtime',None),'last_delta',None)
            if getattr(delta,'action_id',None)!='speaker_edit':
                after_stack(page, 'script', lambda: sync_controls(
                    page, deferred_menu=menu))
        getattr(stack,'captionsIndexChanged',stack.indexChanged).connect(sync_after_edit)
    sync_controls(page)


def _has_chinese_translation(project):
    if project is None:
        return False
    from ..projects.document_read import read_records
    records = read_records(project)
    view = read_fields(project, 'generation_metadata').get('translations', {}) or {}
    for cue in read_cues(project):
        record = records.get(cue.id) or {}
        text = str(record.get('text') or view.get(cue.id) or '')
        target = str(record.get('target') or '')
        if (not target or target.startswith('zh')) and _convertible(text) and any('一' <= c <= '鿿' for c in text):
            return True
    for row, saved, _ in _held(project):
        record = saved or records.get(row['id']) or {}
        text = str(record.get('text') or view.get(row['id']) or '')
        if (not record.get('cleared') and (not record.get('target') or record['target'].startswith('zh'))
                and _convertible(text) and any('一' <= c <= '鿿' for c in text)):
            return True
    return False


def sync_controls(page, *, deferred_menu=None) -> None:
    from shiboken6 import isValid
    project = getattr(page, 'project', None)
    chinese = is_chinese_project(project)
    usable = bool(project and (chinese or _has_chinese_translation(project)))
    script = chinese_script.project_script(project) if chinese else SIMPLIFIED
    for value, action in (getattr(page, 'chinese_script_actions', None) or {}).items():
        if not isValid(action):
            continue
        action.setChecked(chinese and value == script)
        if (not usable or deferred_menu is None or deferred_menu.isVisible()
                or not action.shortcut().isEmpty()):
            action.setEnabled(usable and chinese_script.available(value))
    menu = getattr(page, 'chinese_script_menu', None)
    if menu is not None and isValid(menu):
        # The 双语 / 翻译 submenu (2026-10-22): reachable whenever a project is open.
        menu.menuAction().setEnabled(project is not None)
    button = getattr(page, 'chinese_script_button', None)
    if button is not None and isValid(button):
        # Keep the entry discoverable; an empty project explains why no content qualifies.
        button.setEnabled(project is not None)
        button.setText(tr('字幕简繁转换'))
        button.setToolTip(tr('选择中文原文或中文译文，以及选取字幕或整个工程；可撤销，时间不变') if usable
                          else tr('当前没有可转换的中文原文或中文译文'))


def open_convert_dialog(page, script: str) -> bool:
    """Preview the chosen text layer and scope before a single undoable command."""
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout, QWidget, QComboBox
    from ..projects.studio_runtime_state import state_for
    project = getattr(page, 'project', None)
    if project is None or not chinese_script.available(script):
        return False
    revision = state_for(project).revision
    window = page.window() if callable(getattr(page, 'window', None)) else None
    dialog = QDialog(window or (page if isinstance(page, QWidget) else None))
    dialog.setObjectName('chineseScriptDialog')
    dialog.setWindowTitle(tr('字幕简繁转换'))
    dialog.resize(700, 560)
    layout = QVBoxLayout(dialog)
    layer = QComboBox(dialog); layer.setObjectName('chineseScriptLayer')
    if is_chinese_project(project):
        layer.addItem(tr('中文原文'), 'original')
    if _has_chinese_translation(project):
        layer.addItem(tr('中文译文'), 'translation')
    layout.addWidget(layer)
    selection = list(page.selected_cue_ids()) if callable(getattr(page, 'selected_cue_ids', None)) else []
    scope = QComboBox(dialog); scope.setObjectName('chineseScriptScope')
    if selection:
        scope.addItem(tr('选取字幕（{count} 条）', count=len(selection)), 'selected')
    scope.addItem(tr('整个工程'), 'all')
    layout.addWidget(scope)
    summary = QLabel(); summary.setObjectName('chineseScriptSummary'); summary.setWordWrap(True)
    layout.addWidget(summary)
    listing = QPlainTextEdit(dialog); listing.setObjectName('chineseScriptPreview'); listing.setReadOnly(True)
    layout.addWidget(listing, 1)
    note = QLabel(tr('只换中文的字形，不改日文原文、用词和时间。按本机 OpenCC 词表转换，可用 Ctrl+Z 一步恢复。'))
    note.setWordWrap(True); layout.addWidget(note)
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dialog)
    box.button(QDialogButtonBox.Ok).setText(tr('转为{value}', value=tr(SCRIPT_LABELS[script])))
    box.accepted.connect(dialog.accept); box.rejected.connect(dialog.reject); layout.addWidget(box)
    def refresh():
        ids = selection if scope.currentData() == 'selected' else None
        locked = _conversion_locks(project, page, ids, layer=layer.currentData())
        changes = plan_conversion(project, script, ids, layer=layer.currentData(), page=page) if layer.count() else []
        summary.setText(tr('将转换 {count} 条{layer}为{value}；时间与说话人不变。', count=len(changes),
            layer=layer.currentText(), value=tr(SCRIPT_LABELS[script])) if layer.count()
            else tr('当前没有可转换的中文原文或中文译文。'))
        if locked:
            summary.setText(summary.text() + tr('跳过锁定的字幕 {count} 条。', count=len(locked)))
        listing.setPlainText('\n'.join(f'{c.before}\n→ {c.after}\n' for c in changes[:300]))
        box.button(QDialogButtonBox.Ok).setEnabled(bool(changes) or (layer.currentData() == 'original'
            and ids is None and not locked and chinese_script.project_script(project) != script))
    layer.currentIndexChanged.connect(refresh); scope.currentIndexChanged.connect(refresh); refresh()
    try:
        accepted = dialog.exec() == QDialog.Accepted
        if not accepted or page.project is not project or state_for(project).revision != revision:
            return False
        return convert_project(page, script, layer=layer.currentData(),
                               cue_ids=selection if scope.currentData() == 'selected' else None)
    finally:
        sync_controls(page)
        dialog.deleteLater()


__all__ = ['ConvertChineseScriptCommand', 'ScriptChange', 'build_menu', 'convert_project', 'is_chinese_project',
           'open_convert_dialog', 'plan_conversion', 'sync_controls']
