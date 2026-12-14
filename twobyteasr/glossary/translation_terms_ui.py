"""Which libraries a project or the defaults use for translated names."""
from __future__ import annotations

import copy

from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QWidget

from .translation_terms import KEY, SOURCE_ENABLED, language, normalize, policy_of
from .translation_terms_import import direction_libraries, own_policy, settle_direction_libraries
from ..i18n import tr


class TerminologySettingsCommand(QUndoCommand):
    def __init__(self, project, *, policy=None, source_ids=None, source_enabled=None, changed=None):
        super().__init__(tr('修改原文／翻译术语库'))
        self.project, self.changed = project, changed
        owned = {key: copy.deepcopy(project.generation_metadata[key]) for key in (KEY, SOURCE_ENABLED)
                 if key in project.generation_metadata}
        self.before = (owned, list(project.glossary_ids))
        meta = copy.deepcopy(owned)
        if policy is not None:
            meta[KEY] = normalize(policy)
        if source_enabled is not None:
            meta[SOURCE_ENABLED] = bool(source_enabled)
        self.after = (meta, list(project.glossary_ids if source_ids is None else source_ids))

    def _apply(self, state, previous):
        from ..timeline.studio_commands import _commit_mutation
        from ..projects.studio_runtime_state import DirtyDomain
        # Only these settings belong to this command; concurrent translations
        # and unrelated metadata must survive undo/redo.
        keys = (KEY, SOURCE_ENABLED)
        def mutate():
            for key in keys:
                if state[0].get(key) != previous[0].get(key) or (key in state[0]) != (key in previous[0]):
                    if key in state[0]:
                        self.project.generation_metadata[key] = copy.deepcopy(state[0][key])
                    else:
                        self.project.generation_metadata.pop(key, None)
            if state[1] != previous[1]:
                self.project.glossary_ids = list(state[1])
            if state[0].get(KEY) != previous[0].get(KEY):
                from .translation_terms import _index
                _index.cache_clear()
        _commit_mutation(self.project, action_id=self.text(),
            dirty=DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE | DirtyDomain.QC,
            cue_ids=(), mutate=mutate, changed=self.changed)

    def redo(self):
        self._apply(self.after, self.before)

    def undo(self):
        self._apply(self.before, self.after)


def settle_default_libraries(legacy, choice, ids):
    """The saved defaults seed every new project, so the same libraries must leave there too."""
    glossary = (getattr(legacy, 'RUNTIME_SETTINGS', None) or {}).get('glossary') or {}
    value = normalize(glossary.get(KEY))
    if not any(lib['id'] in ids for lib in direction_libraries(value)):
        return
    from ..storage.settings import save_runtime_settings
    glossary[KEY] = settle_direction_libraries(legacy, value, choice, ids)
    save_runtime_settings(legacy.RUNTIME_SETTINGS)


class TranslationTermsWidget(QWidget):
    """What translates here, in one line, and the button that opens 这次用哪些词库.

    ``context()`` gives the window its languages, captions and proofreading choice;
    ``commit(policy, source_ids)`` stores the answer, with None when the choice was not offered.
    """
    def __init__(self, read, commit, parent=None, *, compact=False, context=dict):
        super().__init__(parent)
        self.read, self.commit, self.context = read, commit, context
        self.compact = compact
        layout = QHBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.summary = QLabel(); self.summary.setWordWrap(True); layout.addWidget(self.summary, 1)
        self.manage = QPushButton(tr('选择／编辑词库…' if compact else '选择／编辑翻译词库…')); self.manage.clicked.connect(self.edit)
        layout.addWidget(self.manage); self.refresh()

    def refresh(self):
        value = normalize(self.read())
        from ..projects.subtitle_import import language_label
        chosen = [lib for lib in value['libraries'] if lib['id'] in value['selected_ids']]
        detail = '、'.join(f"{lib['name']}（多语言）" if lib.get('shared_concepts') else f"{lib['name']}（{language_label(lib['source_language'])} → {language_label(lib['target_language'])}）" for lib in chosen)
        if not detail and value.get('concept_library_ids'):
            import subtitle_core as legacy
            detail = '、'.join(legacy.glossary_display_name(i) + '（多语言）' for i in value['concept_library_ids'])
        self.summary.setText(tr('译文词库' if self.compact else '翻译／译文术语库') + '：' + (detail if value['enabled'] and detail else tr('已关闭／未选择')))
        self.summary.setToolTip(self.summary.text())

    def edit(self):
        from .term_window import TermWindow
        window = TermWindow(self.read(), parent=self, **self.context())
        accepted = window.exec() == QDialog.DialogCode.Accepted
        window.deleteLater()
        if not accepted:
            return
        if self.commit(window.result_policy, window.result_source_ids) is False:
            self.summary.setText(tr('工程已切换，词库选择没有写入。'))
            return
        from .translation_terms import _index
        _index.cache_clear()
        if window.settled[0]:
            settle_default_libraries(window.legacy, *window.settled)
        self.refresh()


def captions_of(project, *, source='', target='', games=()):
    """The languages and captions ``TermWindow`` looks through; ``source`` may be empty or auto."""
    from ..subtitle_rules.chinese_script import project_script
    from ..subtitle_rules.segmentation_profiles import project_language_tag
    from ..subtitle_rules.subtitle_translation import same_language, targets_for
    spoken = project_language_tag(project)
    if language(spoken) in ('', 'und'): spoken = ''
    if source and source != 'auto' and language(source) != language(spoken): spoken = source
    if language(spoken) == 'zh': spoken = project_script(project)
    meta = project.generation_metadata
    target = (target or (meta.get('translation_records') or {}).get('target')
              or (meta.get('subtitle_output') or {}).get('translation_script') or 'zh-Hans')
    if spoken and same_language(language(spoken), target):
        target = targets_for(language(spoken))[0]
    return dict(direction=(spoken, target), games=[name for name in games if name],
                lines=[(cue.id, cue.start_ms, cue.text) for cue in project.cues])


def project_widget(page, parent=None, *, choices=dict, source_ids=None, store_source=None):
    """``choices()`` may name the source and target the caller shows. A caller that keeps its own
    proofreading choice (the recognition dialog) passes ``source_ids`` and ``store_source``."""
    def current():
        return getattr(getattr(page, 'session', None), 'project', None) or getattr(page, 'project', None)
    owner = current()

    def proofreading():
        if not owner.generation_metadata.get(SOURCE_ENABLED, True): return []
        return list(source_ids() if source_ids is not None else owner.glossary_ids)

    def context():
        return dict(captions_of(owner, games=(getattr(page, '_content_name', ''),), **choices()), source_ids=proofreading())

    def commit(value, chosen):
        if current() is not owner:
            return False
        changes = {}
        if own_policy(policy_of(owner)) != normalize(value) or KEY not in owner.generation_metadata:
            changes['policy'] = value
        if chosen is not None and chosen != proofreading():
            if chosen and not owner.generation_metadata.get(SOURCE_ENABLED, True): changes['source_enabled'] = True
            if store_source is not None: store_source(chosen)
            else: changes['source_ids'] = chosen
        if not changes:
            return True
        stack = getattr(getattr(page, 'session', None), 'undo_stack', None) or getattr(page, 'undo_stack', None)
        if stack is None:
            return False
        stack.push(TerminologySettingsCommand(owner, changed=getattr(page, '_changed', None), **changes))
        return True
    return TranslationTermsWidget(lambda: policy_of(owner), commit, parent, context=context)
