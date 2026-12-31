"""Named local drafts for the existing shortcut editor, scoped to its visible actions."""
from __future__ import annotations

import json
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ..i18n import tr
from ..storage.studio_settings import update_settings
from . import shortcut_registry as registry


def _path():
    return registry.settings_path().with_name('shortcut-profiles.json')


def _read():
    try:
        data = json.loads(_path().read_text('utf8'))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get('named', {}), dict):
        raise ValueError(tr('无法读取快捷键方案。'))
    return data


def _payload(values):
    # Export normally includes every known ID. A drawer must never clear other scopes.
    payload = json.loads(registry.export_payload(values))
    payload['bindings'] = {k: v for k, v in payload['bindings'].items() if k in values}
    return payload


def _merge(current, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('bindings'), dict):
        raise ValueError(tr('快捷键方案已损坏。'))
    for key, value in payload['bindings'].items():
        if key not in current:
            continue
        if not isinstance(value, str):
            raise ValueError(tr('无效的快捷键。'))
        if value:
            sequence = QKeySequence(value)
            if sequence.count() != 1 or not sequence.toString() or registry.reserved_reason(value):
                raise ValueError(tr('无法使用按键「{key}」。', key=value))
    proposed = dict(current)
    bindings = registry.import_payload(json.dumps(payload))
    proposed.update({k: v for k, v in bindings.items() if k in current})
    conflicts = registry.blocking_conflicts({**registry.current_values(), **proposed})
    if conflicts:
        raise ValueError(tr('按键「{key}」重复，未切换方案。', key=conflicts[0].key))
    return proposed


class ProfileBar(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.before = None
        self.previous = None
        self.saved = None
        self.choice = QComboBox(self)
        self.choice.setMinimumWidth(80)
        self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setAccessibleName(tr('快捷键方案'))
        self.apply = QPushButton(tr('切换'), self)
        self.save_as = QPushButton(tr('另存为…'), self)
        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setFixedHeight(72)
        self.preview.setAccessibleName(tr('方案差异'))
        self.preview.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        line.addWidget(self.choice, 1)
        line.addWidget(self.apply)
        line.addWidget(self.save_as)
        layout.addLayout(line)
        layout.addWidget(self.preview)
        self.choice.currentIndexChanged.connect(self.refresh)
        self.apply.clicked.connect(self.switch)
        self.save_as.clicked.connect(self.prompt)
        self.reload()

    def reload(self):
        self.choice.blockSignals(True)
        self.choice.clear()
        self.choice.addItem(tr('选择方案以预览'), None)
        try:
            data = _read()
            if self.previous is not None or data.get('previous'):
                self.choice.addItem(tr('恢复上次设置'), ('previous', ''))
            for name in sorted(data.get('named', {})):
                self.choice.addItem(name, ('named', name))
        except (OSError, ValueError) as exc:
            self.editor.show_message(str(exc), 'error')
        finally:
            self.choice.blockSignals(False)
        self.refresh()

    def prompt(self):
        name, ok = QInputDialog.getText(self, tr('另存快捷键方案'), tr('方案名称'))
        if ok:
            self.store(name)

    def store(self, name):
        name = name.strip()
        try:
            if not 1 <= len(name) <= 48 or not name.isprintable():
                raise ValueError(tr('请填写 1 到 48 个字符的方案名称。'))
            values = self.editor.values()
            payload = _payload(values)
            _merge(values, payload)
            _read()

            def add(data):
                named = data.setdefault('named', {})
                if any(key.casefold() == name.casefold() for key in named):
                    raise ValueError(tr('已有同名方案，请换一个名称。'))
                named[name] = payload

            update_settings(_path(), add)
            self.reload()
            self.editor.show_message(tr('方案「{name}」已另存。', name=name))
            return True
        except (OSError, ValueError) as exc:
            self.editor.show_message(str(exc), 'error')
            return False

    def refresh(self):
        item = self.choice.currentData()
        self.apply.setEnabled(False)
        self.preview.setVisible(bool(item))
        self.saved = None
        if not item:
            return
        try:
            kind, name = item
            if kind == 'previous':
                payload = self.previous or _read().get('previous')
            else:
                payload = _read().get('named', {}).get(name)
            current = self.editor.values()
            proposed = _merge(current, payload)
            lines = [f"{tr(registry.BY_ID[key].label)}   {registry.display(current[key]) or '—'} → "
                     f"{registry.display(value) or '—'}" for key, value in proposed.items() if value != current[key]]
            self.preview.setPlainText('\n'.join(lines) if lines else tr('与当前按键相同'))
            self.apply.setEnabled(bool(lines))
            self.saved = current, proposed
        except (OSError, ValueError) as exc:
            self.preview.setPlainText(str(exc))

    def switch(self):
        reviewed = self.saved
        self.refresh()
        if not reviewed or self.saved != reviewed:
            self.editor.show_message(tr('按键或方案有变化，请重新核对差异。'))
            return
        current, proposed = reviewed
        if self.before is None:
            self.before = _payload(current)
        self.previous = _payload(current)
        self.editor._apply_bindings(proposed)
        self.reload()
        self.editor.show_message(tr('已切换预览，保存后生效。'))

    def before_save(self):
        if self.before is not None:
            update_settings(_path(), lambda data: data.update(previous=self.before))
