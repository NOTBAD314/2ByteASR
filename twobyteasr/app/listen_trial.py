"""智能听校的隔离试用入口：``--listen-trial <文件夹>``。

这个文件夹自带一切：``label-set``（标注集工程和录音）、``labels``（自动存的人工标注）、``data``
（设置、日志、缓存、学习样本）。双击里面的批处理文件，它先把程序写用户资料的地方都指到 ``data``，
再带这个参数启动程序；程序直接打开标注集、进智能听校，停在第一处没标的地方。

没有这个参数时，这里什么都不做（``folder()`` 是 None）。有参数但资料没有指到文件夹里时拒绝启动：
试用不能碰日常的设置和记忆。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ARGUMENT = '--listen-trial'
ENV = 'TWOBYTEASR_LISTEN_TRIAL'
PROJECT_FOLDER, LABELS_FOLDER, DATA_FOLDER = 'label-set', 'labels', 'data'
LABELS_NAME = 'listen-labels.json'


class TrialError(RuntimeError):
    """The trial cannot start; ``str()`` is what the user is told."""


def folder():
    """The trial's folder in this process, or None in every ordinary start."""
    value = os.environ.get(ENV, '').strip()
    return Path(value) if value else None


def labels_path():
    found = folder()
    return found / LABELS_FOLDER / LABELS_NAME if found is not None else None


def _inside(path, parent):
    try:
        path, parent = (os.path.normcase(os.path.realpath(str(p))) for p in (path, parent))
        return os.path.commonpath([path, parent]) == parent
    except ValueError:
        return False


def _isolated(root):
    from ..runtime_paths import user_data_root
    data = root / DATA_FOLDER
    places = [user_data_root(), *(os.environ.get(name) or '' for name in ('LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP'))]
    return all(str(place) and _inside(place, data) for place in places)


def _write_once(path, payload):
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')


def seed_profile():
    """The first start of a trial: 繁體中文, no guided setup and no hint cards. Later choices are kept."""
    from ..runtime_paths import user_data_root
    from .teach_hints import KNOWN_HINTS, SCHEMA_VERSION, teach_hints_path
    _write_once(user_data_root() / '2byteasr_settings.json', {'ui': {'language': 'zh-Hant'}})
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    _write_once(teach_hints_path(), dict(schema_version=SCHEMA_VERSION, seen={key: now for key in sorted(KNOWN_HINTS)}))


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(4 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def settle_media(project_path):
    """Point the label set at the recording beside it, wherever the folder is now.

    Only the very file the set was made from counts (size and SHA-256). Returns True when the project
    file was rewritten; an unmoved folder is left alone."""
    from ..projects.studio_project import load_project, save_project
    from ..subtitle_rules import listen_label_set as label_set
    project = load_project(project_path)
    found = label_set.info(project)
    if found is None:
        raise TrialError('试用文件夹里的工程不是标注集，没有打开。请重新复制一份完整的试用文件夹。')
    media = Path(project_path).parent / str(found.get('media_name') or '')
    identity = dict(project.generation_metadata.get('media_identity') or {})
    try:
        stat = media.stat()
    except OSError:
        stat = None
    if stat is None or not media.is_file() or stat.st_size != identity.get('size'):
        raise TrialError(f'标注集的录音不在工程旁边，或者没有复制完整：{media}\n请重新复制一份完整的试用文件夹。')
    here = os.path.normcase(str(media))
    if (os.path.normcase(str(identity.get('path') or '')) == here and identity.get('mtime_ns') == stat.st_mtime_ns
            and os.path.normcase(str(project.media.path)) == here):
        return False
    if _sha256(media) != identity.get('sha256'):
        raise TrialError(f'标注集的录音和制作时不是同一个文件：{media}\n请重新复制一份完整的试用文件夹。')
    # The same file is named in several places (media, media pool, clips, identity); a caption whose clip
    # still names the old place would not be shown.
    old = {os.path.normcase(str(value)) for value in (project.media.path, identity.get('path')) if value}

    def moved(value):
        if isinstance(value, dict):
            return {key: moved(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [moved(item) for item in value]
        return str(media) if isinstance(value, str) and os.path.normcase(value) in old else value
    project = type(project).from_dict(moved(project.to_dict()))
    project.generation_metadata['media_identity']['mtime_ns'] = stat.st_mtime_ns
    for asset in project.media_pool:
        if os.path.normcase(str(asset.canonical_source)) == here:
            asset.offline, asset.relink_state = False, 'linked'
    project.validate()
    save_project(project, project_path)
    return True


def prepare(value):
    """Everything before the window: isolation, first settings, the recording's place. Returns the project."""
    root = Path(os.path.abspath(str(value).strip().strip('"')))
    if not _isolated(root):
        raise TrialError('这是智能听校的隔离试用，资料没有指到试用文件夹里，所以没有启动。\n请双击试用文件夹里的批处理文件打开。')
    projects = sorted((root / PROJECT_FOLDER).glob('*.2byteproj')) if (root / PROJECT_FOLDER).is_dir() else []
    if len(projects) != 1:
        raise TrialError(f'试用文件夹里应该正好有一个标注集工程：{root / PROJECT_FOLDER}')
    seed_profile()
    settle_media(projects[0])
    os.environ[ENV] = str(root)
    return projects[0]


# ---------------------------------------------------------------- in the window

def title():
    from ..i18n import tr
    return str(tr('兔白字幕 · 智能听校试用（资料独立，不影响日常使用）'))


def start(window):
    """Enter listen check as soon as the project has opened, and close without a save question."""
    if folder() is None:
        return None
    window._listen_trial = found = _Window(window)
    return found


def _window_class():
    from PySide6.QtCore import QEvent, QObject, QTimer

    class Window(QObject):
        """Small on purpose: waits for the workbench, opens the mode, saves before closing."""

        def __init__(self, window):
            super().__init__(window)
            self.window, self.entered, self._closing, self._tries = window, False, False, 0
            self._timer = QTimer(self)
            self._timer.setInterval(120)
            self._timer.timeout.connect(self._look)
            self._timer.start()
            window.installEventFilter(self)
            self.name_window()
            from PySide6.QtCore import QSettings
            if QSettings('2ByteASR', '2ByteASR').value('mainWindow/geometry') is None:
                window.showMaximized()                     # the first start; later the size the user left

        def name_window(self):
            text = title()
            if self.window.windowTitle() != text:
                self.window.setWindowTitle(text)
            bar = getattr(self.window, 'window_title_bar', None)
            if bar is not None:
                bar.set_title(text)

        def page(self):
            built = getattr(self.window, 'built_page', None)
            return built('studio') if callable(built) else None

        def _look(self):
            self._tries += 1
            page = self.page()
            readiness = getattr(page, '_readiness', None)
            if page is not None and page.project is not None and readiness is not None and readiness.ready:
                self._timer.stop()
                self.entered = bool(page._set_listen_mode(True))
                self.name_window()
            elif self._tries > 2500:                       # five minutes: the project did not open
                self._timer.stop()

        def eventFilter(self, watched, event):
            if watched is self.window:
                if event.type() == QEvent.Type.WindowTitleChange and self.window.windowTitle() != title():
                    QTimer.singleShot(0, self, self.name_window)
                elif event.type() == QEvent.Type.Close and self._save_first():
                    event.ignore()
                    return True
            return False

        def _save_first(self):
            """The last answers go into the project file before the window closes: nothing to ask about."""
            page, again = self.page(), self._closing
            self._closing = False
            if again or page is None or page.project is None:
                return False                               # saved, or it failed: closing goes its ordinary way
            labels = getattr(getattr(page, '_listen_controller', None), 'labels', None)
            if labels is not None:
                labels.save_now()
            if page.undo_stack.isClean():
                return False

            def finished(_path, _error):
                self._closing = True
                QTimer.singleShot(0, self.window, self.window.close)
            return page.save(on_finished=finished) is not None     # not started: the ordinary question is asked
    return Window


def _Window(window):
    return _window_class()(window)


__all__ = ['ARGUMENT', 'ENV', 'TrialError', 'folder', 'labels_path', 'prepare', 'seed_profile', 'settle_media', 'start', 'title']
