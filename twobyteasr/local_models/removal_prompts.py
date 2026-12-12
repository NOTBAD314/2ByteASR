"""Rounded questions and notices before and after files are deleted (2026-12-10).

User (2026-12-10, after the storage window's draft A): a beginner pressing 「卸载」 got a plain
system message box with 「模型文件总逻辑大小」「硬链接的实际空间由其他引用决定」 and a raw file
list, and could not read it. The model workshop's uninstall flow (from its cards and from
存储管理), and the storage window's MFA runtime deletion, now ask and report in the app's
candy windows: a heading, one or two plain sentences, 「看清单」 for the folder and the exact
files (everything the old box showed inline), an optional tick, and one rounded tile per
answer. Only the presentation changed: the callers keep their plans, re-checks, busy checks
and deletions, and every fact the old boxes gave is in a sentence or behind 「看清单」.

``RemovalPrompt`` is the window; the ``*_prompt`` functions turn a plan or a result into its words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout

from ..i18n import current_language, tr
from .storage_cleanup_dialog import CandyListPrompt, listing_box
from .storage_leftovers import capped, size_text

PROMPT_NAME = 'removalPrompt'
_LISTED_FILES = 400        # 看清单 shows this many files of one folder, then the count of the rest
# Where a line may break: after a Latin word or number, or after one CJK character (U+2E80 and up);
# an opening bracket stays with what follows it, closing punctuation with what it follows.
_CJK = f'{chr(0x2E80)}-{chr(0xFFEF)}'
_PIECES = re.compile(rf'[（「『【《]*(?:[^\s{_CJK}]+|[{_CJK}])[、。，．）」』】》！？：；]*\s*|\s+')


@dataclass(frozen=True)
class Choice:
    value: str
    title: str                  # already translated
    tone: str = 'back'          # 'drop' (soft red, deletes) / 'save' (accent) / 'back' (plain)
    icon: str = 'fa5s.undo-alt'


@dataclass(frozen=True)
class Tick:
    text: str
    checked: bool
    enabled: bool
    tooltip: str = ''


@dataclass
class Words:
    """What one window says. ``details``: the lines behind 「看清单」 (none: no 「看清单」)."""
    title: str
    heading: str
    sentences: list = field(default_factory=list)
    warning: str = ''
    details: list = field(default_factory=list)
    tick: Tick | None = None
    choices: list = field(default_factory=list)
    default: str = 'cancel'
    cancel_value: str = 'cancel'
    icon: str = 'fa5s.trash-alt'


@dataclass(frozen=True)
class Answer:
    choice: str
    ticked: bool = False        # the tick was there, on and enabled


def _cancel() -> Choice:
    return Choice('cancel', tr('取消'), 'back', 'fa5s.undo-alt')


def _ok() -> Choice:
    return Choice('ok', tr('知道了'), 'save', 'fa5s.check')


def _notice(**fields) -> Words:
    """A window that tells: 「知道了」 (unless ``choices`` adds more) is the default, and Esc / ✕ mean it too."""
    fields.setdefault('choices', [_ok()])
    return Words(default='ok', cancel_value='ok', **fields)


class RemovalPrompt:
    """The window. ``exec()`` returns the value of the tile pressed (Esc / ✕: ``cancel_value``)."""

    WIDTH = 560          # wherever the answers fit (in Chinese: every window but the three-answer one)
    MAX_WIDTH = 720      # never wider: past it the tile titles wrap onto more lines

    def __init__(self, parent, words: Words):
        self.words = words
        self.choice = words.cancel_value
        self._prompt = prompt = CandyListPrompt(parent, words.title, self.WIDTH, name=PROMPT_NAME, icon=words.icon)
        self.dialog = prompt.dialog
        label = self.dialog.label
        self.heading = label(str(words.heading), 'candyHeading', wrap=True)
        prompt.body.addWidget(self.heading)
        # The first sentence says what happens (files, space); the others are the fine print.
        self.sentences = [label(str(text), 'candySub' if index == 0 else 'candyMuted', wrap=True)
                          for index, text in enumerate(text for text in words.sentences if text)]
        for sentence in self.sentences:
            prompt.body.addWidget(sentence)
        self.tick = None
        if words.tick is not None:
            self.tick = QCheckBox(str(words.tick.text))
            self.tick.setObjectName('cleanupCheck')
            self.tick.setChecked(words.tick.checked)
            self.tick.setEnabled(words.tick.enabled)
            self.tick.setToolTip(str(words.tick.tooltip))
            prompt.body.addWidget(self.tick)
        self.list_button = None
        self.listing = listing_box([str(line) for line in words.details])
        if words.details:
            self.list_button = prompt.list_button(self.listing)    # never the default: Enter stays 取消
            prompt.body.addWidget(self.list_button, 0, Qt.AlignmentFlag.AlignLeft)
        prompt.body.addWidget(self.listing)
        self.warning = None
        if words.warning:
            self.warning = label(str(words.warning), 'candyError', wrap=True)
            prompt.body.addWidget(self.warning)
        prompt.body.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.tiles = {}
        for choice in words.choices:
            tile = prompt.tile(choice.tone, choice.icon, str(choice.title))
            tile.clicked.connect(lambda _checked=False, value=choice.value: self._choose(value))
            row.addWidget(tile, 1)
            self.tiles[choice.value] = tile
        prompt.body.addLayout(row)
        self._row = row
        focus = self.tiles.get(words.default)
        if focus is not None:          # deleting is never the default: Enter is 取消 / 知道了
            focus.setDefault(True)
            focus.setFocus()
        self._tall = {}                # tile -> (the style sheet's minimum height, ours for a wrapped title)
        self.dialog.fit_width = self._fit
        prompt.refit()

    def _fit(self) -> int:
        """The frame's width in px: as wide as the tiles and the tick need (review 2026-12-10: in
        English and Japanese the delete tile was cut before its verb, and the MFA tick ran out of the
        window).

        The window calls this at every fit: when built, after the zoom pass at Show (review round 4:
        measured only while building, the needs were 100 % ones, and the style sheet the pass re-sets
        took the tiles' minimum widths away again) and when 「看清单」 opens or closes. So the needs are
        what the polished widgets measure now, in the language, the font and the zoom they have.
        ``WIDTH`` when everything fits; else wider with equal tiles; else each tile as wide as its own
        title; past ``MAX_WIDTH`` or the screen the titles, then the tick, go onto more lines. Nothing
        is ever cut short."""
        from ..app.ui_zoom import px
        dialog = self.dialog
        limit = min(px(self.MAX_WIDTH), dialog.room_on_screen())
        floor = min(px(self.WIDTH), limit)
        tiles = list(self.tiles.values())
        if not tiles:
            return floor
        dialog.ensurePolished()                    # the titles' own font (style sheet) before measuring
        self._unwrap(tiles)
        dialog.remeasure()
        column = dialog.chrome.root.layout()
        edges = [dialog.chrome.body.layout().contentsMargins(), column.contentsMargins()]
        room = limit - sum(margins.left() + margins.right() for margins in edges)    # the body's, at the widest
        row = room - self._row.spacing() * (len(tiles) - 1)                          # the tiles' share of it
        # A little air either side of each title (the Chinese three-answer window stays about 640).
        own = [tile.layout().totalMinimumSize().width() + px(12) for tile in tiles]
        if max(own) * len(tiles) <= row:
            widths = [max(own)] * len(tiles)
        elif sum(own) <= row:
            widths = own
        else:
            widths = self._wrap(tiles, own, row)
        for tile, width in zip(tiles, widths):     # by hand: a button does not ask its layout
            tile.setMinimumWidth(width)
        if self.tick is not None and self.tick.sizeHint().width() > room:
            self._wrap_tick(room)
        dialog.remeasure()
        return max(floor, min(limit, column.totalMinimumSize().width()))

    def _unwrap(self, tiles):
        """Back to one line each, as built: the next fit may have more room (another zoom)."""
        for tile in tiles:
            base, ours = self._tall.pop(tile, (None, None))
            tile.title.setWordWrap(False)
            if base is not None and tile.minimumHeight() == ours:       # else the style sheet was set again
                tile.setMinimumHeight(base)
        if self.tick is not None and self.tick.text() != str(self.words.tick.text):
            self.tick.setText(str(self.words.tick.text))

    def _wrap(self, tiles, own, row: int) -> list[int]:
        """Titles on more lines. A tile that fits its fair share of the row keeps its width; the others
        share what is left, and the whole row grows by the lines the longest title needs there."""
        widths = {}
        left = row
        for count, (need, index) in enumerate(sorted((need, index) for index, need in enumerate(own))):
            widths[index] = max(1, min(need, left // (len(tiles) - count)))
            left -= widths[index]
        narrow = [index for index in range(len(tiles)) if widths[index] < own[index]]
        for index in narrow:
            tiles[index].title.setWordWrap(True)
        self.dialog.remeasure()                    # the tiles' layouts still hold the one-line heights
        extra = max((tiles[index].layout().totalHeightForWidth(widths[index]) - tiles[index].minimumHeight()
                     for index in narrow), default=0)
        for tile in tiles if extra > 0 else ():
            base = tile.minimumHeight()
            tile.setMinimumHeight(base + extra)
            self._tall[tile] = (base, base + extra)
        return [widths[index] for index in range(len(tiles))]

    def _wrap_tick(self, room: int):
        """The tick's words on more lines: a tick box does not wrap by itself. Latin words and numbers
        stay whole; Chinese and Japanese break between any two characters."""
        tick = self.tick
        text = str(self.words.tick.text)
        metrics = tick.fontMetrics()
        room -= tick.sizeHint().width() - metrics.horizontalAdvance(text)      # the box and its gap
        lines, line = [], ''
        for piece in _PIECES.findall(text):
            if line and metrics.horizontalAdvance((line + piece).rstrip()) > room:
                lines.append(line.rstrip())
                line = piece
            else:
                line += piece
        tick.setText('\n'.join([*lines, line.rstrip()]))

    def text(self) -> str:
        """Everything the window says, 「看清单」 included (for tests and the real-window script)."""
        parts = [self.heading.text(), *(label.text() for label in self.sentences)]
        if self.tick is not None:
            parts.append(str(self.words.tick.text))        # as written: the box may show it on more lines
        if self.warning is not None:
            parts.append(self.warning.text())
        parts.append(self.listing.toPlainText())
        return '\n'.join(part for part in parts if part)

    def _choose(self, value: str):
        self.choice = value
        if value == self.words.cancel_value:
            self.dialog.reject()
        else:
            self.dialog.accept()

    def exec(self) -> str:
        self.choice = self.words.cancel_value
        self.dialog.exec()
        return self.choice

    def ticked(self) -> bool:
        return bool(self.tick is not None and self.tick.isEnabled() and self.tick.isChecked())


def ask(parent, words: Words) -> Answer:
    """Blocking. The choice and whether the tick was on."""
    prompt = RemovalPrompt(parent, words)
    try:
        choice = prompt.exec()
        return Answer(choice, prompt.ticked())
    finally:
        prompt.dialog.deleteLater()


# ---------------------------------------------------------------- the words

def _relative(path: Path, root: Path) -> str:
    if path == root:
        return str(tr('模型目录链接自身'))
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _file_lines(paths: Sequence, root: Path, limit: int = _LISTED_FILES) -> list[str]:
    return capped(list(paths), limit, lambda path: f'    {_relative(Path(path), root)}')


def _joined(first: str, second: str) -> str:
    """Two sentences in one line: Chinese (simplified and traditional) and Japanese put no space between them."""
    return str(first) + ('' if current_language().startswith(('zh', 'ja')) else ' ') + str(second)


def _space_sentence(count: int, logical: int, exclusive: int) -> str:
    """How much goes; the shared caveat only when the plan shows that some files are shared."""
    if exclusive < logical:
        return tr('会删掉 {count} 个文件，共 {size}。其中有些文件和别的模型共用，实际能腾出约 {freed}。',
                  count=count, size=size_text(logical), freed=size_text(exclusive))
    return tr('会删掉 {count} 个文件，腾出 {size}。', count=count, size=size_text(logical))


def _plan_sentence(plan) -> str:
    """How much a model's plan deletes, and how many of its files stay."""
    sentence = _space_sentence(len(plan.paths), plan.logical_bytes, plan.exclusive_bytes)
    if plan.retained:
        sentence = _joined(sentence, tr('{count} 个和别的模型共用、或不是应用下载的文件会留下。', count=len(plan.retained)))
    return sentence


def _plan_details(plan, *, folder_line: str, totals: bool = False) -> list[str]:
    """``totals``: also the size of the whole folder and of what only this model uses."""
    lines = [folder_line,
             str(tr('要删掉的 {count} 个文件（共 {size}）：', count=len(plan.paths), size=size_text(plan.logical_bytes))),
             *_file_lines(plan.paths, plan.root)]
    if plan.retained:
        lines.append(str(tr('会留下的 {count} 个文件（和别的模型共用，或不是应用下载的）：', count=len(plan.retained))))
        lines.extend(_file_lines(plan.retained, plan.root))
    if totals:
        lines.append(str(tr('这个模型的文件夹一共 {size}，其中只属于它的 {own}。',
                            size=size_text(plan.installed_bytes), own=size_text(plan.exclusive_bytes))))
    return lines


def model_question(name: str, plan, *, extra_models=(), runtime_plan=None) -> Words:
    """Before uninstalling a model. ``plan.mode``: delete / detach (a folder the user linked) / unlink
    (the model folder is a link). The MFA card also removes its Japanese model (``extra_models``) and
    offers its own runtime (``runtime_plan``) with a tick."""
    if plan.mode == 'detach':
        return Words(
            title=tr('卸载模型'), heading=tr('解除 {name} 的关联？', name=name), icon='fa5s.unlink',
            sentences=[tr('这个模型在你自己指定的文件夹里（{size}）。默认只解除关联：文件都留着，不会腾出空间。',
                          size=size_text(plan.installed_bytes)),
                       tr('要连文件一起删，点「删除这些文件…」，还会再问你一次。')],
            details=[tr('文件夹：{path}', path=str(plan.root))],
            choices=[Choice('confirm', tr('解除关联'), 'save', 'fa5s.unlink'),
                     Choice('external', tr('删除这些文件…'), 'drop', 'fa5s.trash-alt'), _cancel()])
    if plan.mode == 'unlink':
        return Words(
            title=tr('卸载模型'), heading=tr('解除 {name} 的关联？', name=name), icon='fa5s.unlink',
            sentences=[tr('这个模型的文件夹是一个链接。只去掉这个链接，它指向的文件都留着，不会腾出空间；共用的运行环境也不动。')],
            details=[tr('文件夹：{path}', path=str(plan.root))],
            choices=[Choice('confirm', tr('解除关联'), 'save', 'fa5s.unlink'), _cancel()])
    sentences = [_plan_sentence(plan)]
    details = _plan_details(plan, folder_line=tr('文件夹：{path}', path=str(plan.root)), totals=True)
    for extra in extra_models:
        sentences.append(tr('它的日语模型也一起删掉：{count} 个文件，{size}。', count=len(extra.paths),
                            size=size_text(extra.logical_bytes)))
        details.extend(['', *_plan_details(extra, folder_line=tr('日语模型的文件夹：{path}', path=str(extra.root)))])
    tick = None
    if runtime_plan is not None:
        tick = Tick(tr('同时永久删除 MFA 运行环境（{size}，只有这张卡使用）', size=size_text(runtime_plan.total_bytes)),
                    checked=not runtime_plan.protected_reason,
                    enabled=not runtime_plan.protected_reason and bool(runtime_plan.removals),
                    tooltip=str(runtime_plan.root))
        details.extend(['', str(tr('MFA 运行环境：{path}', path=str(runtime_plan.root)))])
        if runtime_plan.protected_reason:
            sentences.append(tr(runtime_plan.protected_reason))
            details.append('    ' + str(tr(runtime_plan.protected_reason)))
    sentences.append(tr('文件直接删掉，不进回收站，也不留备份。字幕工程、个人词库、设置、别的模型和共用的运行环境都不会动；'
                        '以后要用，可以在模型工坊重新下载。'))
    return Words(title=tr('卸载模型'), heading=tr('卸载 {name}？', name=name), sentences=sentences,
                 details=details, tick=tick,
                 choices=[Choice('confirm', tr('卸载'), 'drop', 'fa5s.trash-alt'), _cancel()])


def external_question(name: str, plan) -> Words:
    """The second question before the files of a folder the user linked are deleted."""
    return Words(
        title=tr('卸载模型'), heading=tr('删除你指定的文件夹里的 {name}？', name=name),
        sentences=[_plan_sentence(plan),
                   tr('文件直接删掉，不进回收站，也不留备份，删了要重新下载。字幕工程、个人词库、设置和共用的运行环境都不会动。')],
        details=_plan_details(plan, folder_line=tr('文件夹：{path}', path=str(plan.root)), totals=True),
        choices=[Choice('confirm', tr('删除这些文件'), 'drop', 'fa5s.trash-alt'), _cancel()])


def _signed_size(delta) -> str:
    if delta is None:
        return str(tr('没有量到'))
    return ('+' if delta >= 0 else '−') + size_text(abs(int(delta)))


def model_result(name: str, result, runtime=None) -> Words:
    """After the uninstall: what went, what stayed and why, what failed (then 「重试」)."""
    if result.detached:
        return _notice(title=tr('卸载模型'), heading=tr('{name} 的关联已解除', name=name), icon='fa5s.unlink',
                       sentences=[tr('文件都留着，没有腾出空间。')],
                       details=[tr('文件夹：{path}', path=path) for path in result.detached])
    completed = result.completed and (runtime is None or runtime.completed)
    # Something not deleted (the model's files or MFA's runtime) is said first; files left on purpose
    # (shared, not the app's) are not a failure.
    if result.failures or (runtime is not None and runtime.failures):
        heading = tr('{name} 没有全部删掉', name=name)
    elif completed and not result.retained:
        heading = tr('{name} 卸载好了', name=name)
    else:
        heading = tr('{name} 卸载好了，有些文件留下了', name=name)
    if result.exclusive_bytes < result.logical_bytes:
        first = tr('删掉了 {count} 个文件，共 {size}；有些文件和别的模型共用，实际腾出约 {freed}。',
                   count=len(result.removed), size=size_text(result.logical_bytes), freed=size_text(result.exclusive_bytes))
    else:
        first = tr('删掉了 {count} 个文件，腾出 {size}。', count=len(result.removed), size=size_text(result.logical_bytes))
    sentences = [first]
    details = [str(tr('只属于这个模型的文件：{size}（压缩、稀疏或和别的模型共用的文件，实际腾出的会少一些）',
                      size=size_text(result.exclusive_bytes))),
               str(tr('磁盘可用空间变化：{delta}（同时有别的程序读写这块磁盘时不准）', delta=_signed_size(result.disk_free_delta)))]
    if result.failures:
        sentences.append(tr('有 {count} 个文件没删掉，可能正被别的程序用着。可以点「重试」再删一次。', count=len(result.failures)))
        details.extend(['', str(tr('没删掉的：')), *(f'    {path}：{why}' for path, why in result.failures.items())])
    if result.retained:
        sentences.append(tr('{count} 个和别的模型共用、或不是应用下载的文件留下了。', count=len(result.retained)))
        details.extend(['', str(tr('留下的：')), *capped(result.retained, 15, lambda path: f'    {path}')])
    if runtime is not None:
        if not runtime.failures:
            sentences.append(tr('MFA 运行环境也删掉了：{count} 个文件，{size}。', count=len(runtime.removed),
                                size=size_text(runtime.logical_bytes)))
        elif runtime.removed:
            sentences.append(tr('MFA 运行环境删掉了一部分：{count} 个文件，{size}。', count=len(runtime.removed),
                                size=size_text(runtime.logical_bytes)))
        if runtime.failures:
            # 「重试」 below retries the model's own files only (as before): the runtime is redone in 存储管理.
            sentences.append(tr('MFA 运行环境有 {count} 处没删掉，可以到「存储管理」再删。', count=len(runtime.failures)))
            details.extend(['', str(tr('MFA 运行环境没删掉的：')),
                            *capped(list(runtime.failures.items()), 8, lambda failure: f'    {failure[0]}：{failure[1]}')])
    choices = [_ok()]
    if result.failures:
        choices.append(Choice('retry', tr('重试'), 'back', 'fa5s.redo'))
    return _notice(title=tr('卸载模型'), heading=heading, sentences=sentences, details=details, choices=choices,
                   icon='fa5s.check' if completed else 'fa5s.exclamation')


def failure_notice(title: str, heading: str, reason: str) -> Words:
    """One plain notice when nothing could be done (the reason as the program gave it)."""
    return _notice(title=title, heading=heading, sentences=[reason], icon='fa5s.exclamation')


def mfa_runtime_question(plan) -> Words:
    from .model_runtime_cleanup import mfa_installer
    tool = mfa_installer(plan)
    details = [tr('文件夹：{path}', path=str(plan.root)),
               tr('运行环境 {size}（{count} 个文件）；安装工具 {tool}', size=size_text(plan.logical_bytes),
                  count=f'{plan.files:,}', tool=size_text(tool.logical_bytes) if tool else '—')]
    if tool is not None:
        details.append(tr('安装工具的文件夹：{path}', path=str(tool.root)))
    return Words(
        title=tr('卸载运行环境'), heading=tr('卸载 MFA 运行环境？'), icon='fa5s.cubes',
        # 「共」, not 「腾出」: a conda env shares many files with its package cache (hard links), so
        # deleting it frees less than the files' own sizes add up to.
        sentences=[tr('会删掉 {count} 个文件，共 {size}。只有 MFA（实验）用这个运行环境。',
                      count=f'{plan.files:,}', size=size_text(plan.total_bytes)),
                   tr('文件直接删掉，不进回收站。模型文件、别的运行环境和设置都不会动；以后要用 MFA，'
                      '到模型工坊点「安装 / 修复独立环境」重新准备（约 340 MB 下载）。')],
        details=details, choices=[Choice('confirm', tr('卸载'), 'drop', 'fa5s.trash-alt'), _cancel()])


def runtime_result(results) -> Words:
    """After MFA's runtime was deleted (results: RemovalResult per part)."""
    failures = {path: why for result in results for path, why in result.failures.items()}
    retained = [path for result in results for path in result.retained]
    count = sum(len(result.removed) for result in results)
    size = size_text(sum(result.logical_bytes for result in results))
    heading = (tr('MFA 运行环境没有全部删掉') if failures else
               tr('MFA 运行环境卸载好了，有些文件留下了') if retained else tr('MFA 运行环境卸载好了'))
    sentences = [tr('删掉了 {count} 个文件，共 {size}。', count=count, size=size)]
    deltas = [result.disk_free_delta for result in results]
    delta = None if None in deltas else sum(deltas)
    details = [str(tr('磁盘可用空间变化：{delta}（同时有别的程序读写这块磁盘时不准）', delta=_signed_size(delta)))]
    if failures:
        sentences.append(tr('有 {count} 个文件没删掉，可能正被别的程序用着。可以再点一次「卸载」。', count=len(failures)))
        details.extend([str(tr('没删掉的：')), *(f'    {path}：{why}' for path, why in failures.items())])
    if retained:
        sentences.append(tr('{count} 个不是应用装的文件留下了。', count=len(retained)))
        details.extend([str(tr('留下的：')), *capped(retained, 20, lambda path: f'    {path}')])
    return _notice(title=tr('卸载运行环境'), heading=heading, sentences=sentences, details=details,
                   icon='fa5s.check' if not failures else 'fa5s.exclamation')


__all__ = ['Answer', 'Choice', 'PROMPT_NAME', 'RemovalPrompt', 'Tick', 'Words', 'ask', 'external_question',
           'failure_notice', 'mfa_runtime_question', 'model_question', 'model_result', 'runtime_result']
