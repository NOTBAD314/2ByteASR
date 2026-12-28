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

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import read_cues

import copy
from dataclasses import dataclass

from ..i18n import tr
from ..subtitle_rules import chinese_script
from ..subtitle_rules.chinese_script import SIMPLIFIED, TRADITIONAL
from ..timeline import set_aside_captions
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


def plan_conversion(project, script: str, cue_ids=None, *, layer='original', timeline=None) -> list[ScriptChange]:
    """Every cue whose text or 原文 changes when written in ``script``; locked captions stay as they are."""
    return _plan(project, script, cue_ids, layer, timeline)[0]


def _plan(project, script, cue_ids, layer, timeline=None, ignored=()):
    """(the changes to make, the locked captions that would have changed)

    ``ignored``: captions of ignored speakers, which are not on the timeline and change with the others."""
    from .studio_text_tools import split_locked
    changes = _changes(project, script, cue_ids, layer, ignored)
    free, locked = split_locked(project, [change.cue_id for change in changes], timeline,
                                lookup={cue.id: cue for cue in (*project.cues, *ignored)}, translation=layer == 'translation')
    if locked:
        free = set(free)
        changes = [change for change in changes if change.cue_id in free]
    return changes, locked


def _changes(project, script, cue_ids, layer, ignored=()) -> list[ScriptChange]:
    changes = []
    ids = None if cue_ids is None else set(cue_ids)
    if layer == 'translation':
        from ..subtitle_rules.subtitle_translation import records_of
        records = records_of(project)
        rendered = project.generation_metadata.get('translations', {})
        for cue in (*project.cues, *ignored):
            if ids is not None and cue.id not in ids:
                continue
            record = records.get(cue.id) or {}
            text = str(record.get('text') or rendered.get(cue.id) or '')
            target = str(record.get('target') or '')
            if target and not target.startswith('zh'):
                continue
            after = _converted(text, script)
            if text != after:
                changes.append(ScriptChange(cue.id, text, after, '', ''))
        return changes
    if not is_chinese_project(project):
        return changes
    for cue in project.cues:
        if ids is not None and cue.id not in ids:
            continue
        after = _converted(cue.text, script)
        original = str(cue.original_text or '')
        original_after = _converted(original, script)
        if after != cue.text or original_after != original:
            changes.append(ScriptChange(cue.id, cue.text, after, original, original_after))
    return changes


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
    receipts = (project.studio_state.get(KEY) or {}).get('instances', {}) or {}
    overrides = project.studio_state.get('term_word_overrides', {}) or {}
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
    from ..subtitle_rules.subtitle_translation import records_of, source_sha
    records = records_of(project)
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
    metadata = project.generation_metadata
    language, records = metadata.get('language'), metadata.get(RECORDS_KEY)
    return (language.get('script') if isinstance(language, dict) else None,
            records.get('display_script') if isinstance(records, dict) else None)


def follow_conversions(project, written, entry, locked=()) -> None:
    """A caption that was put aside takes the conversions the project went through without it, unless it is locked.

    ``written``: ``scripts_of(project)`` from when it was put aside. ``entry`` holds its ``cue``, ``receipt``,
    ``override`` and ``translation``, which change in the way the commands of this module change a project.
    ``locked``: the tracks whose translations stay as they are now; their text was noted when the project was
    converted (``_note_conversion``)."""
    from types import SimpleNamespace
    from ..projects.studio_project import StudioCue
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY
    from ..timeline.studio_caption_timeline import KEY
    script, shown = scripts_of(project)
    cue = StudioCue(**entry['cue'])
    held = {name: {cue.id: entry[name]} if entry.get(name) else {} for name in ('receipt', 'override', 'translation')}
    alone = SimpleNamespace(
        cues=[cue], studio_state={KEY: {'instances': held['receipt']}, 'term_word_overrides': held['override'],
                                  'locked_cue_ids': project.studio_state.get('locked_cue_ids')},
        generation_metadata={'language': project.generation_metadata.get('language'),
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


def _note_conversion(project, script):
    """What the conversion of the project leaves for captions that are not on the timeline: the ``studio_state``
    entries it changes, as they were and as they will be."""
    from ..timeline.studio_caption_timeline import STASH_KEY
    from .studio_text_tools import locked_tracks
    note, people = set_aside_captions.KEY, set_aside_captions.waiting(project)
    stash, locked = project.studio_state.get(STASH_KEY), locked_tracks(project)
    fixed = set(project.studio_state.get('locked_cue_ids') or ())
    before = {note: project.studio_state.get(note), STASH_KEY: stash}
    after = dict(before)
    if (locked or fixed) and stash:
        # What is locked stays as it is, whether or not it is still locked when it returns.
        track, now = set_aside_captions.holders(project), [script, scripts_of(project)[1]]
        after[STASH_KEY] = dict(stash, entries=[
            dict(entry, scripts=now) if entry['cue']['id'] in fixed or track(entry['cue']['speaker_id']) in locked else entry
            for entry in stash['entries']])
    kept = sorted(people & locked)
    set_aside_captions.note(after, people, 'script', script=script, was=scripts_of(project)[0], **({'kept': kept} if kept else {}))
    changed = [key for key in before if before[key] != after[key]]
    return {key: before[key] for key in changed}, {key: after[key] for key in changed}


def _translations_after(project, changes, script) -> dict:
    from ..subtitle_rules import subtitle_translation as st
    records, texts = st.records_of(project), {cue.id: cue.text for cue in project.cues}
    after = {}
    for change in changes:
        previous = records[change.cue_id]
        record = after[change.cue_id] = copy.deepcopy(previous)
        record.setdefault('previous', []).append({**copy.deepcopy(previous), 'previous': []})
        record.update(text=change.after, origin='manual', status=st.MANUAL, source_text=texts[change.cue_id],
                      source_sha=st.source_sha(texts[change.cue_id]), display_script=script)
    return after


class ConvertChineseScriptCommand(ReplaceCuesCommand):
    """The project's subtitles written in 简体 or 繁體: exactly one undo step."""

    def __init__(self, project, script: str, changes=None, changed=None, *, set_project_script=True):
        script = chinese_script.normalize_script(script)
        changes = plan_conversion(project, script) if changes is None else list(changes)
        by_id = {change.cue_id: change for change in changes}
        cues = []
        for cue in project.cues:
            change = by_id.get(cue.id)
            if change is not None:
                cue = copy.deepcopy(cue)
                cue.text, cue.original_text = change.after, change.original_after
            cues.append(cue)
        super().__init__(project, cues, tr('字幕转为{value}（{count} 条）', value=tr(SCRIPT_LABELS[script]),
                                           count=len(changes)), changed, MutationOrigin.SYSTEM)
        self.script = script
        self.changes = tuple(changes)
        metadata = project.generation_metadata
        language = metadata.get('language', _MISSING) if isinstance(metadata, dict) else _MISSING
        self._language_before = language if language is _MISSING else copy.deepcopy(language)
        self._language_after = {**(language if isinstance(language, dict) else {}), 'script': script}
        if not set_project_script:
            self._language_after = self._language_before
        self._words_before, self._words_after = _word_state(project, changes, script)
        self._records_before, self._records_after = _translation_state(project, changes)
        self._noted = copy.deepcopy(_note_conversion(project, script)) if set_project_script else ({}, {})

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
    timeline, hint = getattr(page, 'timeline', None), getattr(page, '_show_studio_hint', None)
    # The whole project includes whoever is ignored: their translations stay in the same records.
    ignored = set_aside_captions.captions(project) if layer == 'translation' and cue_ids is None else []
    changes, locked = _plan(project, script, cue_ids, layer, timeline, ignored)
    if locked and not changes:
        if callable(hint):
            from .studio_text_tools import locked_reason
            hint(locked_reason(project, locked, timeline, translation=layer == 'translation'))
        return False
    if layer == 'translation':
        if not changes:
            return False
        from types import SimpleNamespace
        from ..subtitle_rules import subtitle_translation as st
        from .studio_bilingual import ApplyTranslationSnapshotCommand
        before = st.snapshot(project)
        shadow = SimpleNamespace(generation_metadata=copy.deepcopy(before), cues=[*project.cues, *ignored])
        st.migrate(shadow)
        st.records_of(shadow).update(_translations_after(shadow, changes, script))
        if cue_ids is None:
            shadow.generation_metadata[st.RECORDS_KEY]['display_script'] = script
        st._rebuild_view(shadow)
        shown = {cue.id for cue in project.cues}
        page.undo_stack.push(ApplyTranslationSnapshotCommand(project, before, st.snapshot(shadow),
            [change.cue_id for change in changes if change.cue_id in shown], label='中文译文简繁转换'))
    else:
        if not is_chinese_project(project):
            return False
        if not changes and (cue_ids is not None or chinese_script.project_script(project) == script):
            return False
        page.undo_stack.push(ConvertChineseScriptCommand(project, script, changes, set_project_script=cue_ids is None))
    sync_controls(page)
    refresh = getattr(page, '_refresh_ass_preview', None)
    if callable(refresh):
        refresh()
    if locked and callable(hint):
        hint(tr('跳过锁定的字幕 {count} 条', count=len(locked)))
    return True


# ---------------------------------------------------------------- UI

def build_menu(page, menu) -> None:
    from PySide6.QtGui import QAction, QActionGroup
    group = QActionGroup(menu)
    group.setExclusive(True)
    page.chinese_script_actions = {}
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
                after_stack(page,'script',lambda:sync_controls(page))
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
    return False


def sync_controls(page) -> None:
    from shiboken6 import isValid
    project = getattr(page, 'project', None)
    chinese = is_chinese_project(project)
    usable = bool(project and (chinese or _has_chinese_translation(project)))
    script = chinese_script.project_script(project) if chinese else SIMPLIFIED
    for value, action in (getattr(page, 'chinese_script_actions', None) or {}).items():
        if not isValid(action):
            continue
        action.setChecked(chinese and value == script)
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
        changes, locked = (_plan(project, script, ids, layer.currentData(), getattr(page, 'timeline', None))
                           if layer.count() else ([], []))
        summary.setText(tr('将转换 {count} 条{layer}为{value}；时间与说话人不变。', count=len(changes),
            layer=layer.currentText(), value=tr(SCRIPT_LABELS[script])) if layer.count()
            else tr('当前没有可转换的中文原文或中文译文。'))
        if locked:
            summary.setText(summary.text() + '\n' + tr('跳过锁定的字幕 {count} 条', count=len(locked)))
        listing.setPlainText('\n'.join(f'{c.before}\n→ {c.after}\n' for c in changes[:300]))
        box.button(QDialogButtonBox.Ok).setEnabled(bool(changes) or (not locked and layer.currentData() == 'original'
            and ids is None and chinese_script.project_script(project) != script))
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
