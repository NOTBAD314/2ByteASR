"""What 「清理用不到的文件」 in storage management can remove, and removing it (2026-12-10).

User (2026-12-10, draft A of the storage window): the three cleanup buttons at the top of
存储管理 (扫描残留文件 / 永久清理历史模型残留 / 清理不再使用的模型运行环境) were three decisions a
beginner could not make. The window now finds out in the background what each of the three
would remove and offers them in one checklist. This module is the part without Qt:

- the read-only scans, through the same scan and plan functions the three buttons used;
- the lists shown under 「看清单」;
- the removal of what was ticked, through the same removal code with its own re-checks right
  before each file goes (busy, ownership, file identity, links), one kind after another;
- what the summary says went and what stayed.

Sizes are the files' sizes as these scans add them up (a hard-linked file counts in each place).
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..i18n import tr

DOWNLOADS, HISTORY, RUNTIMES = 'downloads', 'history', 'runtimes'
KINDS = (DOWNLOADS, HISTORY, RUNTIMES)
_RUNTIME_PATHS_SHOWN = 300     # an environment lists tens of thousands of files
_KEPT_PATHS_SHOWN = 20

_log = logging.getLogger(__name__)


def size_text(size_bytes: int) -> str:
    """'1.7 GB' / '40 KB', in 1024s as Windows Explorer counts; whole GB from 100 GB, then TB."""
    value = max(0, int(size_bytes))
    if value >= 1 << 40:
        return f'{value / (1 << 40):.1f} TB'
    if value >= 100 << 30:
        return f'{value / (1 << 30):.0f} GB'
    if value >= 1 << 30:
        return f'{value / (1 << 30):.1f} GB'
    if value >= 1 << 20:
        return f'{value / (1 << 20):.1f} MB'
    return f'{math.ceil(value / 1024)} KB'


def capped(items, limit: int, line=None, *, indent: str = '    ') -> list:
    """A long list behind 「看清单」 cut after ``limit`` items (each as ``line(item)`` when given),
    then 「…还有 N 个文件」 after ``indent``: a cut list always says so. ``items``: a list or tuple."""
    shown = [item if line is None else line(item) for item in items[:limit]]
    if len(items) > limit:
        shown.append(indent + tr('…还有 {count} 个文件', count=len(items) - limit))
    return shown


@dataclass(frozen=True)
class Leftovers:
    """What one kind of cleanup would remove now.

    ``items``: DownloadTransaction (downloads), RemovalPlan (history) or RuntimeRemovalPlan
    (runtimes) exactly as the old buttons' scans made them. ``kept``: runtimes the scan found but
    protects (in use, the rollback, unknown ownership); they are listed, never offered.
    """
    kind: str
    items: tuple = ()
    size_bytes: int = 0
    kept: tuple = ()
    resume_days: int = 14
    error: str = ''

    @property
    def offered(self) -> bool:
        """Something would go (a link with no bytes counts)."""
        return not self.error and any(_paths(self.kind, item) for item in self.items)


def _paths(kind: str, item) -> tuple:
    return item.removal.paths if kind == RUNTIMES else item.paths


def download_resume_days() -> int:
    """How long an unfinished download is kept for resuming (存储维护's setting), as the residual cleanup reads it."""
    from ..storage.storage_service import StorageService
    return max(1, int(StorageService().policy()['resume_days']))


def scan_downloads(staging_root: Path, *, resume_days: int, now: float | None = None, cancel=None) -> Leftovers:
    """The download receipts 「扫描残留文件」 listed, limited to what its cleanup deletes: what a
    finished download left behind, and unfinished downloads untouched for ``resume_days``."""
    from .model_download_cache import scan_download_transactions
    now = time.time() if now is None else now
    days = max(1, int(resume_days))
    items = tuple(item for item in scan_download_transactions(staging_root, cancel=cancel)
                  if item.state in {'published', 'cleanup_failed'} or now - item.updated_at >= days * 86400)
    return Leftovers(DOWNLOADS, items, sum(item.logical_bytes for item in items), resume_days=days)


def scan_history(install_root: Path) -> Leftovers:
    """Old model versions in this app's former trash folders (「永久清理历史模型残留」's scan)."""
    from .model_removal import historical_model_removals
    plans = tuple(historical_model_removals(install_root))
    return Leftovers(HISTORY, plans, sum(plan.logical_bytes for plan in plans))


def scan_runtimes() -> Leftovers:
    """Superseded runtimes with a full ownership inventory (「清理不再使用的模型运行环境」's scan).

    Without the app's runtime registry nothing is registered, so nothing could be removed (that
    scan would stop on the missing file; the folder also holds MFA's runtime and uv's cache)."""
    from ..runtime_paths import managed_runtime_root
    from .model_runtime_cleanup import scan_unused_model_runtimes
    if not (managed_runtime_root() / 'registry.json').is_file():
        return Leftovers(RUNTIMES)
    plans = scan_unused_model_runtimes()
    offered = tuple(plan for plan in plans if not plan.protected_reason and plan.removal is not None)
    kept = tuple(plan for plan in plans if plan.protected_reason or plan.removal is None)
    return Leftovers(RUNTIMES, offered, sum(plan.removal.logical_bytes for plan in offered), kept=kept)


def scan_all(install_root: Path, *, stop=None) -> dict[str, Leftovers]:
    """All three, each on its own: one that fails is reported with its error, the others still count.

    ``stop()`` true (the window closed, the program is ending) ends the scan between the kinds (and
    inside the download scan); a kind not looked at to the end says so instead of counting as empty."""
    from ..runtime_paths import get_runtime_paths
    stopped = stop or (lambda: False)
    scans = ((DOWNLOADS, lambda: scan_downloads(get_runtime_paths().model_root / '.downloads',
                                                resume_days=download_resume_days(), cancel=stopped)),
             (HISTORY, lambda: scan_history(install_root)),
             (RUNTIMES, scan_runtimes))
    found = {}
    for kind, scan in scans:
        if not stopped():
            try:
                found[kind] = scan()
            except Exception as exc:  # noqa: BLE001 - shown as "not checked", never raised into the window
                _log.warning('Storage leftovers (%s) were not checked: %s', kind, exc, exc_info=True)
                found[kind] = Leftovers(kind, error=str(exc) or type(exc).__name__)
        if stopped() and not (kind in found and found[kind].error):
            found[kind] = Leftovers(kind, error=str(tr('没有查完')))
    return found


# ---------------------------------------------------------------- 看清单

def preview_lines(leftovers: Leftovers) -> list[str]:
    """Exactly which files would go (a runtime's long list is cut, with the count of the rest)."""
    lines: list[str] = []
    if leftovers.kind == DOWNLOADS and leftovers.items:
        # The cleanup reads each download's receipt again and deletes what it lists then.
        lines.append(tr('下面是现在找到的。清理时会再查一遍，以那时实际找到的为准。'))
    for item in leftovers.items:
        if leftovers.kind != RUNTIMES:
            # A download receipt (DownloadTransaction) has no unknown files; an old version may.
            lines.append(tr('{name}：{path}（{count} 个文件，{size}）', name=item.model_key, path=str(item.root),
                            count=len(item.paths), size=size_text(item.logical_bytes)))
            lines.extend(f'    {path}' for path in item.paths)
            if getattr(item, 'retained', ()):
                lines.append('    ' + tr('留下 {count} 个不认识的文件', count=len(item.retained)))
        else:
            removal = item.removal
            lines.append(tr('{path}（{count} 个文件，{size}）', path=str(item.root), count=len(removal.paths),
                            size=size_text(removal.logical_bytes)))
            lines.extend(capped(removal.paths, _RUNTIME_PATHS_SHOWN, lambda path: f'    {path}'))
            if removal.retained:
                lines.append('    ' + tr('留下 {count} 个不认识的文件', count=len(removal.retained)))
    if leftovers.kept:
        lines.append('')
        lines.append(tr('这些会留下：'))
        lines.extend(f'    {plan.root}：{tr(plan.protected_reason or "归属未确认")}' for plan in leftovers.kept)
    return lines


# ---------------------------------------------------------------- removing

def remove(leftovers: Leftovers, *, install_root: Path, busy) -> list:
    """Remove one kind with the code its old button ran (same order, same re-checks).

    Raises BlockingIOError when a model task is running, as the old buttons did.
    """
    if leftovers.kind == DOWNLOADS:
        from ..runtime_paths import get_runtime_paths
        from .model_download_cache import cleanup_download_transaction
        days = download_resume_days()
        staging = get_runtime_paths().model_root / '.downloads'
        if busy():
            raise BlockingIOError(str(tr('请等待模型推理、下载、安装或修复结束。')))
        # busy: a task that starts meanwhile leaves the downloads not yet removed alone, as in the other two kinds.
        return [cleanup_download_transaction(item, staging_root=staging, expired_only=True, resume_days=days, busy=busy)
                for item in leftovers.items]
    if leftovers.kind == HISTORY:
        from .model_removal import execute_removal
        if busy():
            raise BlockingIOError(str(tr('请等待模型推理、下载、安装或修复结束。')))
        from ..recognition.asr import end_local_asr_session
        end_local_asr_session(force=True)
        return [execute_removal(plan, busy_check=busy) for plan in leftovers.items]
    from .model_runtime_cleanup import remove_unused_model_runtime
    return [remove_unused_model_runtime(plan, install_root=install_root, busy=busy) for plan in leftovers.items]


@dataclass
class Outcome:
    """What one kind's cleanup did, for the summary."""
    kind: str
    removed: int = 0
    freed_bytes: int = 0
    failures: dict = field(default_factory=dict)      # path -> why it is still there
    skipped: list = field(default_factory=list)       # why a download was left alone
    retained: list = field(default_factory=list)      # unknown or shared files that were never on the list
    error: str = ''

    @property
    def clean(self) -> bool:
        return not (self.error or self.failures or self.skipped or self.retained)


def outcome(kind: str, results: list) -> Outcome:
    if kind == DOWNLOADS:
        return Outcome(kind, removed=sum(len(item['removed']) for item in results),
                       freed_bytes=sum(item['logical_bytes'] for item in results),
                       failures={path: why for item in results for path, why in item['failures'].items()},
                       skipped=[why for item in results for why in item['skipped']])
    return Outcome(kind, removed=sum(len(item.removed) for item in results),
                   freed_bytes=sum(item.logical_bytes for item in results),
                   failures={path: why for item in results for path, why in item.failures.items()},
                   retained=[path for item in results for path in item.retained])


def remove_ticked(chosen: list[Leftovers], *, install_root: Path, busy) -> list[Outcome]:
    """Each ticked kind in turn; one that fails (a task started) does not stop the next, which checks again."""
    outcomes = []
    for leftovers in chosen:
        try:
            outcomes.append(outcome(leftovers.kind, remove(leftovers, install_root=install_root, busy=busy)))
        except Exception as exc:  # noqa: BLE001 - reported in the summary
            _log.warning('Storage cleanup (%s) stopped: %s', leftovers.kind, exc, exc_info=True)
            outcomes.append(Outcome(leftovers.kind, error=str(exc) or type(exc).__name__))
    return outcomes


def kept_lines(item: Outcome) -> list[str]:
    """The summary's 「看清单」: every file that stayed and why."""
    lines = [f'{path}：{why}' for path, why in item.failures.items()]
    lines.extend(dict.fromkeys(item.skipped))
    lines.extend(capped(item.retained, _KEPT_PATHS_SHOWN, indent=''))    # the summary indents every line
    return lines


__all__ = ['DOWNLOADS', 'HISTORY', 'KINDS', 'Leftovers', 'Outcome', 'RUNTIMES', 'capped', 'download_resume_days',
           'kept_lines', 'outcome', 'preview_lines', 'remove', 'remove_ticked', 'scan_all', 'scan_downloads',
           'scan_history', 'scan_runtimes', 'size_text']
