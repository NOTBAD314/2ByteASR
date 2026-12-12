"""The 「官方辞典」 window: install packs, bind them to games, search, promote."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from . import official_dictionary as od

LANGUAGE_LABELS = {'zh-Hans': '简', 'zh-Hant': '繁', 'ja': '日', 'en': 'EN', 'ko': '韩'}


class _Job(QThread):
    done = Signal(object, object)     # result, error

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self._work = work

    def run(self):
        try:
            self.done.emit(self._work(), None)
        except Exception as exc:     # shown to the user, nothing is half-written
            self.done.emit(None, exc)


def _forms_text(names: dict, limit: int = 3) -> str:
    parts = []
    for lang in ('zh-Hans', 'zh-Hant', 'ja', 'en', 'ko'):
        forms = names.get(lang) or []
        if not forms:
            continue
        shown = ' / '.join(f'{text} ×{count}' if count > 1 else text for text, count in forms[:limit])
        parts.append(f'{LANGUAGE_LABELS.get(lang, lang)} {shown}')
    for lang, forms in names.items():
        if lang not in LANGUAGE_LABELS and forms:
            parts.append(f'{lang} {forms[0][0]}')
    return '　'.join(parts)


class OfficialDictionaryDialog(QDialog):
    """``legacy`` / ``library_id`` / ``library_name`` enable 「加入当前词库」."""

    library_changed = Signal()

    def __init__(self, parent=None, *, legacy=None, library_id: str = '', library_name: str = ''):
        super().__init__(parent)
        self.setObjectName('officialDictionaryDialog')
        self.setWindowTitle(tr('官方辞典'))
        self.resize(980, 640)
        self.legacy, self.library_id, self.library_name = legacy, library_id, library_name
        self._job = None
        self._results: list[dict] = []
        layout = QVBoxLayout(self)
        intro = QLabel(tr('官方辞典是只读的外挂资料：不并入你的词库，AI 校对和翻译时每批只取字幕里出现或读音相近的'
                          '少量名称作参考。常用的名称可以一键加入当前词库。'))
        intro.setWordWrap(True)
        intro.setObjectName('muted')
        layout.addWidget(intro)
        body = QHBoxLayout()
        layout.addLayout(body, 1)

        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(280)
        left.addWidget(self.list, 1)
        self.import_button = QPushButton(tr('导入语料包…'))
        self.import_button.setToolTip(tr('gtd-bundle/1 格式的 .zip（内含 terms_* / pronouns_* / quests_* 表）'))
        self.minecraft_button = QPushButton(tr('获取 Minecraft 官方名称'))
        self.minecraft_button.setToolTip(tr('从 Mojang 公开资源读取简中、繁中、日文、英文名称，按注册键对齐；'
                                            '数量骤减或格式变化时不覆盖现有辞典'))
        self.remove_button = QPushButton(tr('删除辞典'))
        for button in (self.import_button, self.minecraft_button, self.remove_button):
            left.addWidget(button)
        body.addLayout(left)

        right = QVBoxLayout()
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right.addWidget(self.info)
        binding = QHBoxLayout()
        self.enabled = QCheckBox(tr('在 AI 校对与翻译中使用'))
        self.bind = QComboBox()
        self.bind.addItem(tr('只用于匹配的游戏'), 'game')
        self.bind.addItem(tr('用于所有工程'), 'always')
        binding.addWidget(self.enabled)
        binding.addWidget(self.bind)
        binding.addStretch(1)
        right.addLayout(binding)
        games = QHBoxLayout()
        games.addWidget(QLabel(tr('也用于这些游戏：')))
        self.extra_games = QLineEdit()
        self.extra_games.setPlaceholderText(tr('词库名或游戏名，用逗号分隔'))
        games.addWidget(self.extra_games, 1)
        right.addLayout(games)
        search_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr('搜索名称（任一语言，前缀优先）'))
        self.top_button = QPushButton(tr('AI 常用'))
        self.top_button.setToolTip(tr('按 AI 校对与翻译时用到的次数列出'))
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.top_button)
        right.addLayout(search_row)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr('名称（各语言 · 出现次数）'), tr('分类'), tr('AI 用到')])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        right.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName('muted')
        self.status.setWordWrap(True)
        self.promote_button = QPushButton()
        self.close_button = QPushButton(tr('关闭'))
        actions.addWidget(self.status, 1)
        actions.addWidget(self.promote_button)
        actions.addWidget(self.close_button)
        right.addLayout(actions)
        body.addLayout(right, 1)

        self.list.currentRowChanged.connect(self._select)
        self.import_button.clicked.connect(self.import_bundle)
        self.minecraft_button.clicked.connect(self.fetch_minecraft)
        self.remove_button.clicked.connect(self.remove_current)
        self.enabled.toggled.connect(self._save_binding)
        self.bind.currentIndexChanged.connect(self._save_binding)
        self.extra_games.editingFinished.connect(self._save_binding)
        self.search.textChanged.connect(self.run_search)
        self.top_button.clicked.connect(self.show_top)
        self.table.itemSelectionChanged.connect(self._sync_promote)
        self.promote_button.clicked.connect(self.promote_selected)
        self.close_button.clicked.connect(self.accept)
        self.reload()

    # ------------------------------------------------------------ list
    def current(self) -> od.DictionaryInfo | None:
        item = self.list.currentItem()
        return od.get(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def reload(self, select: str = '') -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for info in od.installed():
            counts = info.counts
            item = QListWidgetItem(f'{info.title}\n{counts.get("concepts", 0)} {tr("条")} · '
                                   f'{counts.get("quests", 0)} {tr("个剧情")}' + ('' if info.enabled else f' · {tr("未启用")}'))
            item.setData(Qt.ItemDataRole.UserRole, info.id)
            self.list.addItem(item)
            if info.id == select:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)
        self._select()

    def _select(self, *_):
        info = self.current()
        has = info is not None
        for widget in (self.enabled, self.bind, self.extra_games, self.search, self.top_button, self.remove_button,
                       self.table):
            widget.setEnabled(has)
        self.table.setRowCount(0)
        self._results = []
        if not has:
            self.info.setText(tr('还没有官方辞典。导入语料包，或获取 Minecraft 官方名称。'))
            self._sync_promote()
            return
        for widget in (self.enabled, self.bind, self.extra_games):
            widget.blockSignals(True)
        self.enabled.setChecked(info.enabled)
        self.bind.setCurrentIndex(max(0, self.bind.findData(info.bind)))
        self.extra_games.setText(', '.join(info.extra_games))
        for widget in (self.enabled, self.bind, self.extra_games):
            widget.blockSignals(False)
        langs = '、'.join(info.languages) or tr('未知')
        games = '、'.join(info.game_names) or tr('（清单没写游戏名）')
        details = [f'<b>{info.title}</b>', tr('游戏：') + games, tr('语言：') + langs,
                   tr('条目 {concepts} · 名称 {names} · 剧情 {quests} · 对话 {dialogue}').format(
                       concepts=info.counts.get('concepts', 0), names=info.counts.get('names', 0),
                       quests=info.counts.get('quests', 0), dialogue=info.counts.get('dialogue', 0))]
        if info.version:
            details.append(tr('版本：') + info.version)
        if info.source:
            details.append(tr('来源：') + info.source)
        if info.license:
            details.append(tr('许可：') + info.license)
        self.info.setText('<br>'.join(details))
        self.show_top()

    def _save_binding(self, *_):
        info = self.current()
        if info is None:
            return
        od.set_enabled(info.id, self.enabled.isChecked())
        names = [part.strip() for part in self.extra_games.text().replace('，', ',').split(',') if part.strip()]
        od.set_binding(info.id, self.bind.currentData(), names)
        self.status.setText(tr('已保存'))

    # ------------------------------------------------------------ jobs
    def _start(self, work, finished, busy: str) -> None:
        if self._job is not None:
            return
        for button in (self.import_button, self.minecraft_button, self.remove_button):
            button.setEnabled(False)
        self.status.setText(busy)
        self._job = _Job(work, self)

        def done(result, error):
            self._job = None
            for button in (self.import_button, self.minecraft_button):
                button.setEnabled(True)
            self.remove_button.setEnabled(self.current() is not None)
            finished(result, error)
        self._job.done.connect(done)
        self._job.start()

    def import_bundle(self, path: str = '', *, force: bool = False) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr('选择语料包'), '', tr('语料包 (*.zip);;所有文件 (*)'))
        if not path:
            return

        def finished(result, error):
            if error is not None:
                self.status.setText(tr('导入失败：') + str(error))
                return
            if result.refused and result.info is not None and not force:
                answer = QMessageBox.question(self, tr('新语料包可能不完整'),
                                              tr('{message}\n\n仍要用它覆盖现有辞典吗？').format(message=result.message))
                if answer == QMessageBox.StandardButton.Yes:
                    self.import_bundle(path, force=True)
                else:
                    self.status.setText(tr('已保留原有辞典：') + result.message)
                return
            if result.refused:
                self.status.setText(tr('没有导入：') + result.message)
                return
            self.status.setText('；'.join([result.message, *result.warnings]))
            self.reload(result.info.id)
        self._start(lambda: od.install_bundle(path, force=force), finished, tr('正在读取语料包…'))

    def fetch_minecraft(self) -> None:
        from .term_sources import ADAPTERS, run_source
        from .glossary_sources import HealthBoard

        def finished(result, error):
            if error is not None:
                self.status.setText(tr('获取失败：') + str(error))
                return
            self.status.setText(result.message)
            if result.installed is not None and getattr(result.installed, 'info', None) is not None:
                self.reload(result.installed.info.id)
        self._start(lambda: run_source(ADAPTERS['minecraft-java'], HealthBoard()), finished,
                    tr('正在读取 Mojang 公开语言资源…'))

    def remove_current(self) -> None:
        info = self.current()
        if info is None:
            return
        answer = QMessageBox.question(self, tr('删除辞典'),
                                      tr('删除「{title}」？已加入词库的名称不受影响，语料包文件也不会被删除。').format(title=info.title))
        if answer != QMessageBox.StandardButton.Yes:
            return
        od.remove(info.id)
        self.status.setText(tr('已删除'))
        self.reload()

    # ------------------------------------------------------------ search and promotion
    def _dictionary(self) -> od.OfficialDictionary | None:
        info = self.current()
        return od.OfficialDictionary.open(info) if info is not None else None

    def _fill(self, rows: list[dict], hits: dict[str, int]) -> None:
        self._results = rows
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            self.table.setItem(index, 0, QTableWidgetItem(_forms_text(row['names'])))
            self.table.setItem(index, 1, QTableWidgetItem(row.get('category') or ''))
            self.table.setItem(index, 2, QTableWidgetItem(str(hits.get(row['key'], '')) if hits.get(row['key']) else ''))
        self._sync_promote()

    def run_search(self, *_):
        dictionary = self._dictionary()
        text = self.search.text().strip()
        if dictionary is None:
            return
        if not text:
            self.show_top()
            return
        hits = dict(od.top_hits(dictionary.info.id, 10000))
        rows = dictionary.search(text, limit=200)
        self._fill(rows, hits)
        self.status.setText('' if rows else tr('没有找到'))

    def show_top(self, *_):
        dictionary = self._dictionary()
        if dictionary is None:
            return
        top = od.top_hits(dictionary.info.id, 100)
        ids = dictionary.concept_ids_for_keys([key for key, _ in top])
        order = {key: i for i, (key, _) in enumerate(top)}
        rows = sorted(dictionary.describe(ids), key=lambda r: order.get(r['key'], 1 << 30))
        self._fill(rows, dict(top))
        self.status.setText('' if rows else tr('AI 还没有用到这本辞典；可以先搜索名称。'))

    def selected_rows(self) -> list[dict]:
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        return [self._results[r] for r in rows if r < len(self._results)]

    def _sync_promote(self):
        count = len(self.selected_rows()) if self.table.selectionModel() is not None else 0
        can = bool(self.legacy is not None and self.library_id)
        target = self.library_name or tr('当前词库')
        self.promote_button.setText(tr('加入「{name}」（{count}）').format(name=target, count=count))
        self.promote_button.setEnabled(can and count > 0)
        if not can:
            self.promote_button.setToolTip(tr('从术语库页面打开本窗口时可以加入当前词库'))

    def promote_selected(self):
        dictionary = self._dictionary()
        rows = self.selected_rows()
        if dictionary is None or not rows or self.legacy is None or not self.library_id:
            return
        try:
            stats = od.promote(self.legacy, self.library_id, dictionary, [row['id'] for row in rows])
        except (ValueError, OSError) as exc:
            self.status.setText(tr('没有加入：') + str(exc))
            return
        summary = stats[0] if isinstance(stats, tuple) else stats
        if isinstance(summary, dict):
            self.status.setText(tr('已加入：新增 {added}，补充 {supplemented}，冲突 {conflicts}').format(
                added=summary.get('added', 0), supplemented=summary.get('supplemented', 0),
                conflicts=summary.get('conflicts', 0)))
        else:
            self.status.setText(tr('已加入当前词库'))
        self.library_changed.emit()


def open_official_dictionary(parent=None, *, legacy=None, library_id: str = '', library_name: str = '',
                             on_change=None) -> OfficialDictionaryDialog:
    dialog = OfficialDictionaryDialog(parent, legacy=legacy, library_id=library_id, library_name=library_name)
    if on_change is not None:
        dialog.library_changed.connect(on_change)
    dialog.show()
    return dialog


def dialogue_sources(language: str) -> list[tuple[od.OfficialDictionary, str, str, int, str]]:
    """(dictionary, quest, title, line count, language) for every installed quest table."""
    from .corpus_bundle import language_code
    wanted = language_code(language) or language
    found = []
    for info in od.installed():
        if not info.counts.get('dialogue'):
            continue
        dictionary = od.OfficialDictionary.open(info)
        langs = dictionary.dialogue_languages()
        chosen = [wanted] if wanted in langs else langs
        for lang in chosen:
            for quest, title, count in dictionary.quests(lang):
                found.append((dictionary, quest, title or quest, count, lang))
    return found


def pick_dialogue_script(parent: QWidget, language: str) -> str | None:
    """Ask for one quest; return its lines (one caption per line), or None."""
    sources = dialogue_sources(language)
    if not sources:
        QMessageBox.information(parent, tr('官方剧情对话'),
                                tr('已安装的官方辞典里没有剧情对话表（quests_*）。'))
        return None
    labels = [f'{d.info.title} · {title}（{count} {tr("句")} · {lang}）' for d, _q, title, count, lang in sources]
    label, ok = QInputDialog.getItem(parent, tr('官方剧情对话'), tr('选择要作为文稿的剧情：'), labels, 0, False)
    if not ok or label not in labels:
        return None
    dictionary, quest, _title, _count, lang = sources[labels.index(label)]
    return '\n'.join(text for _seq, _speaker, text in dictionary.dialogue(quest, lang) if text.strip())
