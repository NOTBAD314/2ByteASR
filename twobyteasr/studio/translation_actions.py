"""Explicit selected-cue translation actions and settings continuation."""
from __future__ import annotations

from dataclasses import dataclass

from twobyteasr.projects.document_read import lookup_for_runtime

from ..i18n import tr


def failure_hint(category):
    return tr({'auth_config':'当前文字翻译服务缺少 API Key，请前往设置。',
               'auth_error':'服务拒绝了凭据，请检查当前文字服务的 Key 与权限。',
               'quota_exhausted':'服务提示余额或额度不足，请检查该服务账户。',
               'rate_limited':'服务正在限流，请稍后重试。',
               'configuration_error':'请检查当前服务地址与模型是否存在、是否可用。',
               'model_not_supported':'服务没有找到当前模型，或账户没有该模型权限。请检查文字服务设置。',
               'request_rejected':'服务拒绝了参数或模型，请检查详细原因。',
               'transport_error':'网络连接失败，请检查当前文字服务的连接。',
               'connection_error':'网络连接失败，请检查当前文字服务地址与网络连接。',
               'tls_error':'无法验证服务的 TLS 证书，请检查系统时间与代理证书；不要关闭证书验证。',
               'connect_timeout':'连接文字服务超时，请检查网络后重试。',
               'read_idle_timeout':'文字服务长时间没有返回数据，请稍后重试。',
               'provider_total_timeout':'请求超时；已完成的合并与原文会保留。',
               'total_timeout':'请求超时；已完成的合并与原文会保留。',
               'request_too_large':'连一句字幕都放不下：请在本地服务里把模型的上下文长度调大（建议 8192 以上）。',
               'cancelled':'请求已停止；已完成的合并与原文会保留。'}.get(str(category), ''))


@dataclass(frozen=True)
class PresentState:
    """What the project holds now, each caption once: a failed attempt first, whatever text it still shows."""
    counts: dict
    failed: list
    review: list
    open: dict                      # the same counts without the captions on locked tracks: what a run can reach


def present_state(project, target, attempted=(), locked=()) -> PresentState:
    from ..subtitle_rules.subtitle_translation import DONE, FAILED, STATUSES, _source_cue_ids, read_records, statuses
    from ..subtitle_rules.translation_failures import failure_rows, review_rows
    # A failed retry leaves a translation that is still good in place and only notes the error. Without
    # these ids the caption would be 「已翻译」 as soon as the window is opened again.
    noted = {cue_id for cue_id, record in read_records(project).items() if record.get('last_error')}
    failed = failure_rows(project, target=target, attempted=noted | set(attempted))
    states = statuses(project, target=target)
    for row in failed:                          # its text is still good: 保留现在的译文 settles it without a request
        row['keepable'] = bool(row['kept']) and states.get(row['id']) == DONE
    counts = dict.fromkeys((*STATUSES, 'review'), 0)
    reachable = dict(counts)
    failing = {row['id'] for row in failed}
    review = [row for row in review_rows(project, target=target)
              if row['id'] not in failing and states.get(row['id']) == DONE]
    unsure = {row['id'] for row in review}
    for cue_id in _source_cue_ids(project):
        if cue_id in states:
            state = FAILED if cue_id in failing else 'review' if cue_id in unsure else states[cue_id]
            counts[state] += 1
            reachable[state] += cue_id not in locked
    return PresentState(counts, failed, review, reachable)


def project_ids(project, cue_ids) -> list[str]:
    """Project captions for ids that may be the timeline's own pieces of them."""
    from ..timeline.studio_edit_sequence import source_cue_id_of
    known = {cue.id for cue in project.cues}
    return list(dict.fromkeys(cue_id if cue_id in known else source_cue_id_of(cue_id) for cue_id in cue_ids))


def locked_captions(page, project, cue_ids=None, *, layer='translation') -> set:
    """Those of ``cue_ids`` (None: of all captions) whose caption track, or the translation track, is locked."""
    from ..subtitle_rules.subtitle_translation import locked_cue_ids
    locked = locked_cue_ids(project, getattr(getattr(page, 'timeline', None), 'locked_speakers', None) or (), layer=layer)
    return locked if cue_ids is None else locked & set(cue_ids)


def locate_caption(page, cue_id: str) -> str:
    """Select a caption in the list and on the timeline and move the playhead and the picture to it.

    Returns what had to be changed, or what keeps it out of sight; '' when it is simply there.
    """
    model, said = getattr(page, 'cue_model', None), []
    def listed():
        return model is None or model.row_for_cue_id(cue_id) >= 0
    video = getattr(page, 'video', None)
    if video is not None and not getattr(video, '_paused', True):
        video.set_paused(True)                  # else playback walks off the caption at once
    if not listed():
        if getattr(page, '_review_mode', False):
            if callable(getattr(page, '_set_review_mode', None)):
                page._set_review_mode(False)
                said.append(tr('已退出审核模式'))
        search = getattr(page, 'cue_search', None)
        if str(getattr(model, 'query', '') or '').strip():
            if search is not None:
                search.clear()
            if str(model.query or '').strip():
                model.set_query('')
            said.append(tr('已清空列表搜索'))
        if model.filter_status != 'all' and not listed() and callable(getattr(page, '_activate_filter', None)):
            page._activate_filter('all')
            said.append(tr('列表已改为显示全部'))
    index = (getattr(page, '_cue_jump_index', None) or {}).get(cue_id)
    order = getattr(page, '_cue_jump_order', None) or ()
    cue = order[index] if index is not None and index < len(order) else None
    if cue is not None and callable(getattr(page, '_go_to_listed_cue', None)):
        page._go_to_listed_cue(cue)
        _reveal_on_timeline(page, cue)
    else:
        if callable(getattr(page, 'select_cue', None)):
            page.select_cue(cue_id)
        said.append(tr('这条字幕不在当前时间轴上，可能已经被剪掉'))
    table = getattr(page, 'cue_table', None)
    row = model.row_for_cue_id(cue.id if cue is not None else cue_id) if model is not None else -1
    if table is not None and row >= 0:
        # The selection marks the row before the controller's scroll step runs, which then skips it.
        from PySide6.QtWidgets import QAbstractItemView
        table.scrollTo(model.index(row, 3), QAbstractItemView.ScrollHint.EnsureVisible)
    if cue is not None:
        hidden = set(getattr(getattr(page, 'timeline', None), 'hidden_speakers', None) or ())
        if cue.speaker_id in hidden:
            from .studio_cue_table import _speaker_name
            said.append(tr('它在隐藏的轨道「{name}」上，画面里看不到', name=_speaker_name(page.project, cue.speaker_id)))
    return str(tr('；')).join(str(part) for part in said)


def _reveal_on_timeline(page, cue) -> None:
    """The seek only follows the playhead sideways; with many tracks the caption's own row can be out of view."""
    timeline = getattr(page, 'timeline', None)
    if timeline is None or not hasattr(timeline, '_track_layout'):
        return
    timeline.reveal_playhead(int(cue.start_ms))
    tracks, _, _ = timeline._track_layout()
    lane, view = tracks.get(cue.speaker_id), timeline._track_viewport()
    if lane is not None and not (view.top() <= lane.top() and lane.bottom() <= view.bottom()):
        bar = timeline.vertical_scrollbar
        bar.setValue(bar.value() + round(lane.center().y() - view.center().y()))


def capture_intent(page, ids, target):
    from ..projects.studio_runtime_state import state_for
    project = page.project
    wanted = None if ids is None else set(ids)
    revisions = state_for(project).content_revisions
    return (project, str(target), tuple((cue.id, cue.text, revisions.get(cue.id, 0))
                                      for cue in project.cues if wanted is None or cue.id in wanted))


def intent_current(page, intent, target):
    project, language, rows = intent
    if page.project is not project or str(target) != language:
        return False
    from ..projects.studio_runtime_state import state_for
    state = state_for(project)
    return all((cue := lookup_for_runtime(state).get(cue_id)) is not None and cue.text == text
               and state.content_revisions.get(cue_id, 0) == revision
               for cue_id, text, revision in rows)


def _set_status(page, message: str) -> None:
    save_state = getattr(page, 'save_state', None)
    if save_state is not None and hasattr(save_state, 'setText'):
        save_state.setText(str(message))


def _refresh_cue_row(page, cue_id: str) -> None:
    model = getattr(page, 'cue_model', None)
    if model is not None and hasattr(model, 'refresh_cue'):
        model.refresh_cue(str(cue_id), (3, 4))


def _pending_retranslations(page) -> set[str]:
    # The page survives opening a different project or reopening the same file.
    # Each live relay already holds its project. Keep no extra project reference here.
    scope = (id(page.project), getattr(getattr(page, 'session', None), 'generation', None))
    if getattr(page, '_retranslation_scope', None) != scope:
        page._retranslation_scope = scope
        page._retranslating_cue_ids = set()
    return page._retranslating_cue_ids


def _set_cue_retranslating(page, cue_id: str, active: bool) -> None:
    inflight = _pending_retranslations(page)
    if active:
        inflight.add(str(cue_id))
    else:
        inflight.discard(str(cue_id))
    model = getattr(page, 'cue_model', None)
    if model is not None and hasattr(model, 'set_retranslating'):
        model.set_retranslating(str(cue_id), active)
    else:
        _refresh_cue_row(page, cue_id)


def _canonical_cue_id(project, cue_id: str) -> str:
    raw = str(cue_id or '').strip()
    if not raw or project is None:
        return ''
    if any(cue.id == raw for cue in project.cues):
        return raw
    from ..timeline.studio_edit_sequence import source_cue_id_of
    mapped = source_cue_id_of(raw)
    return mapped if any(cue.id == mapped for cue in project.cues) else ''


def _locked(page, project, cue_id: str) -> bool:
    """Whether this translation stays as it is because the caption or its track is locked; the page says so."""
    from .studio_text_tools import locked_reason, split_locked
    timeline = getattr(page, 'timeline', None)
    _free, locked = split_locked(project, [cue_id], timeline, translation=True)
    if locked:
        _set_status(page, locked_reason(project, locked, timeline, translation=True))
    return bool(locked)


def source_revision(project):
    """The writer's revision a request starts from; the window's own count without a writer."""
    from ..projects.unified_document import attached
    session = attached(project)
    return (session.client.revision if session is not None else
            getattr(getattr(project, '_studio_state_runtime', None), 'revision', None))


def refused_write(outcome) -> str:
    return str(outcome.get('error') or '') or str(tr('工程没有接受这次修改'))


def kept_note(job) -> str:
    """What the person can count on when an answer that was paid for did not reach the project."""
    count = len(set(job.good) - job.settled) if job is not None and not job.error else 0
    return str(tr('翻好的 {count} 条留在这台电脑上，设置没变时再翻译直接使用，不会重新付费。', count=count)) if count else ''


def _apply_single_retranslation(page, project, session_generation, cue_id: str, result, job=None) -> bool:
    try:
        return _write_single_retranslation(page, project, session_generation, cue_id, result, job)
    finally:
        if job is not None:
            job.finish()


def _write_single_retranslation(page, project, session_generation, cue_id: str, result, job) -> bool:
    def current():
        return (not getattr(page, '_close_requested', False)
                and getattr(page, 'project', None) is project
                and getattr(getattr(page, 'session', None), 'generation', None) == session_generation)

    if not current():
        return False
    _set_cue_retranslating(page, cue_id, False)
    if not current():  # Refreshing the row can synchronously notify other Qt slots.
        return False
    if job is not None and not job.owns(project):
        _set_status(page, tr('工程保存位置已更改，未写入旧请求的译文。请在原工程核对，暂勿重发。'))
        return False
    if isinstance(result, Exception):
        from ..providers.provider_diagnostics import redact_diagnostics
        hint = failure_hint(getattr(result, 'category', ''))
        detail = str(redact_diagnostics(str(result)))[:120]
        _set_status(page, hint or tr('重翻此句失败：{error}', error=detail))
        _refresh_cue_row(page, cue_id)
        return False
    if _locked(page, project, cue_id):                       # locked while the request was running
        _refresh_cue_row(page, cue_id)
        return False
    from ..subtitle_rules.subtitle_translation import apply_translation_result
    from .studio_bilingual import ApplyTranslationSnapshotCommand
    before, after = apply_translation_result(project, result, commit=False, locked=locked_captions(page, project))
    if cue_id in result.translations and before != after:
        command = ApplyTranslationSnapshotCommand(
            project,
            before,
            after,
            (cue_id,),
            label=tr('重翻此句'),
            refresh_text_ids=(cue_id,),
        )
        stack = getattr(page, 'undo_stack', None)
        if stack is None and hasattr(page, 'session'):
            stack = getattr(page.session, 'undo_stack', None)
        # Only an owned, successfully journalled answer is evidence of recovery.
        reply_recorded = bool(job is not None and job.owner and not job.error and cue_id in job.good)
        outcome = command.outcome
        try:
            if stack is not None:
                stack.push(command)
            else:
                command.redo()
        except (RuntimeError, ValueError) as error:     # a refused write must not end as an unhandled error
            outcome.update(applied=False, error=error)
        _refresh_cue_row(page, cue_id)
        if not outcome['applied']:
            _set_status(page, ' · '.join(filter(None, (str(tr('翻译结果未写入：{error}', error=refused_write(outcome))),
                                                     kept_note(job)))))
            return False
        if job is not None:
            job.written((cue_id,), source_revision(project))
        # Application and durable recovery are independent. A journal error
        # can also mean the primary failed but a rescue copy survived.
        if current():
            if job is None or not job.error:
                _set_status(page, tr('已重翻此句，可 Ctrl+Z 撤销'))
            elif reply_recorded:
                _set_status(page, tr('先保存，暂勿重发。译文已显示，回复已有记录，但应用状态写入失败。'
                                     '请保存工程，保存失败请另存，确认前不要关闭。'))
            else:
                _set_status(page, tr('先保存，暂勿重发。译文已显示，但恢复记录写入异常，重开后可能无法取回。'
                                     '请立即保存工程，保存失败请另存，确认前不要关闭。'))
        return True
    if job is not None:
        job.left(result.discarded)
    if cue_id in result.discarded:
        why = result.discarded[cue_id]
        _set_status(page, tr('这条字幕所在的轨道已锁定，没有改动；先解锁再试。') if why == 'locked'
                    else tr('这条译文刚刚改过，没有覆盖') if why.startswith('translation_')
                    else tr('原文已变化，未覆盖此次译文'))
        _refresh_cue_row(page, cue_id)
        return False
    if result.failed:
        from ..providers.provider_diagnostics import redact_diagnostics
        reason = str(redact_diagnostics(result.fatal_error or next(iter(result.failed.values()))))[:120]
        _set_status(page, tr('重翻未成功：{error}', error=reason))
        _refresh_cue_row(page, cue_id)
        return False
    _set_status(page, tr('译文未变化'))
    _refresh_cue_row(page, cue_id)
    return False


def _retranslate_single_cue(page, cue_id: str, *, provider=None, sync: bool = False) -> bool:
    """Retranslate a single cue in the background and commit through QUndoStack.

    Missing text AI credentials never pop a modal error dialog and never
    modify the original text; a calm status bar hint is shown instead.
    """
    project = getattr(page, 'project', None)
    canonical = _canonical_cue_id(project, cue_id)
    if project is None or not canonical:
        return False
    cue = next((item for item in project.cues if item.id == canonical), None)
    if cue is None or not str(cue.text or '').strip():
        _set_status(page, tr('当前字幕原文为空，无需重翻'))
        return False
    if _locked(page, project, canonical):
        return False
    if locked_captions(page, project, (canonical,)):
        _set_status(page, tr('这条字幕所在的轨道已锁定，没有改动；先解锁再试。'))
        return False
    if canonical in _pending_retranslations(page):
        return False

    from ..subtitle_rules.subtitle_translation import (
        container_target,
        same_language,
        translate,
        translation_source,
    )
    active_provider = provider
    if active_provider is None:
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..local_models import local_translation
        from ..providers.llm_config import text_ai_key_missing
        try:
            settings = GLOBAL_PROVIDER_REGISTRY.settings()
        except Exception:  # noqa: BLE001 - gentle status hint, no modal crash
            _set_status(page, tr('未配置文字 AI 服务，无法重翻此句；请先在 AI 设置中配置。'))
            return False
        try:
            if local_translation.chosen() is None:
                from ..providers.asr_provider_snapshot import resolve_provider_snapshot, snapshot_in_settings
                # Check and use the same role. Editing group can change the shared profile.
                if settings.get('models') and snapshot_in_settings(settings) is None:
                    role = resolve_provider_snapshot(settings, stage='polish')
                    if role.configuration_source != 'legacy-provider-profile':
                        settings = role.execution_settings()
                if text_ai_key_missing(settings, 'polish'):
                    _set_status(page, failure_hint('auth_config'))
                    return False
            active_provider = local_translation.translation_provider(settings)
        except Exception as exc:  # noqa: BLE001 - gentle status hint
            _set_status(page, failure_hint(getattr(exc, 'category', '')) or tr('当前文字翻译服务不可用，请检查 AI 设置。'))
            return False

    source = translation_source(project, locked_ids=locked_captions(page, project))
    if source.cue(canonical) is None:
        _set_status(page, tr('该句不属于源语言字幕轨，无法重翻'))
        return False
    target = container_target(project)
    if same_language(source.language, target):
        _set_status(page, tr('源语言与目标译文语言相同，无需重翻'))
        return False

    meta = getattr(project, 'generation_metadata', None) or {}
    game_context = str(meta.get('translation_context') or getattr(page, '_content_name', '') or '')
    glossary_pairs = meta.get('translation_glossary') or ()
    from ..subtitle_rules.translation_styles import project_style_prompt
    style_prompt = project_style_prompt(project, target)   # the same tone as the whole-project run
    session_generation = getattr(getattr(page, 'session', None), 'generation', None)

    from ..subtitle_rules.translation_jobs import TranslationJob
    job = TranslationJob(source.project_id, revision=source_revision(project), project=project)
    _set_cue_retranslating(page, canonical, True)
    _set_status(page, tr('正在重翻此句…'))

    def run_translation():
        try:
            return translate(
                source,
                [canonical],
                active_provider,
                target=target,
                game_context=game_context,
                glossary_pairs=glossary_pairs,
                overwrite_manual=True,
                overwrite_legacy=True,
                suggest_for_manual=False,
                max_items=1,
                entrypoint='studio_single_retranslate',
                style_prompt=style_prompt,
                job=job,
            )
        except Exception as exc:  # noqa: BLE001 - delivered back to UI status bar
            return exc
        finally:
            job.finish()

    if sync:
        result = run_translation()
        return _apply_single_retranslation(page, project, session_generation, canonical, result, job)

    from PySide6.QtCore import QObject
    from .background_job import BackgroundJob
    relays = getattr(page, '_single_retranslate_relays', None)
    if not isinstance(relays, list):
        relays = []
        page._single_retranslate_relays = relays

    def finish(kind, result):
        if relay in relays:
            relays.remove(relay)
        if kind == 'done':
            _apply_single_retranslation(page, project, session_generation, canonical, result, job)

    relay = BackgroundJob(page if isinstance(page, QObject) else None, lambda _cancelled, _report: run_translation(),
                          finish, name=f'retranslate-{canonical}', at_once=True)
    relays.append(relay)
    return True


def retranslate_cue(page, cue_id: str, *, provider=None, sync: bool = False) -> bool:
    """Explicit single-cue retranslation entry point."""
    return translate_selected(page, cue_id=cue_id, provider=provider, sync=sync)


def translate_selected(page, *, merge=False, cue_id=None, provider=None, sync: bool = False):
    if cue_id is not None and not merge:
        return _retranslate_single_cue(page, str(cue_id), provider=provider, sync=sync)
    if not page.project or not page.selected_cue_ids():
        return
    if merge:
        from ..app.settings_lifecycle import activate
        if activate(getattr(page, '_translation_dialog', None)):
            return
        from ..timeline.studio_commands import made_by, merge_cues_command
        ids = page.selected_cue_ids()
        if locked_captions(page, page.project, [_canonical_cue_id(page.project, cue_id) for cue_id in ids]):
            _set_status(page, tr('轨道已锁定，请先解锁'))
            return
        if len(ids) >= 2:
            if not page.cue_controller.merge_captions(ids):
                return
        else:
            before = tuple((cue.id, cue.text) for cue in page.project.cues)
            page.cue_controller.merge_next()
            if before == tuple((cue.id, cue.text) for cue in page.project.cues):
                return
        # The command's stable ID is the complete merged sentence, never the
        # old selection scope (which may still contain removed cue IDs).
        from ..projects.studio_runtime_state import state_for
        selected = state_for(page.project).selected_cue_id
        page.select_cue(selected)
    page._open_translation_dialog(scope='selected', auto_start=merge)


def add_actions(page, menu):
    action = menu.addAction(tr('翻译所选字幕 / 更新所选翻译…'))
    action.triggered.connect(lambda: translate_selected(page))
    merge = menu.addAction(tr('合并并更新翻译（发送翻译请求）'))
    merge.triggered.connect(lambda: translate_selected(page, merge=True))
    reason = menu.addAction('')
    reason.setEnabled(False)
    menu.setToolTipsVisible(True)
    def refresh():
        from shiboken6 import isValid
        if not isValid(action):                 # the menu was filled again; its new entries have their own refresh
            menu.aboutToShow.disconnect(refresh)
            return
        enabled = bool(page.project and page.selected_cue_ids())
        message = '' if enabled else tr('请先选取字幕' if page.project else '请先打开工程')
        if enabled:
            from ..subtitle_rules.subtitle_translation import read_records
            records = read_records(page.project)
            missing = sum(len((records.get(key) or {}).get('merge_missing') or ()) for key in page.selected_cue_ids())
            if missing:
                message = tr('合并字幕有 {count} 段缺译；已有译文已保留，可在此补译。', count=missing)
        for item in (action, merge):
            item.setEnabled(enabled)
            item.setToolTip(message or tr('打开翻译窗口；已有译文会保留，缺少 API Key 时可前往设置。'))
        reason.setText(message)
        reason.setVisible(bool(message))
    menu.aboutToShow.connect(refresh)
    refresh()
    return action, merge


def open_translation_settings(dialog):
    """Keep a modeless translation dialog and its immutable selected scope."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog
    from shiboken6 import isValid
    from ..providers.llm_config import text_ai_key_missing
    from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    owner = dialog.page.window()
    opener = getattr(owner, '_open_ai_settings_dialog', None)
    if not callable(opener):
        dialog.status.setText(tr('请在主窗口打开 AI 文字服务设置，填写“字幕校对”服务的 API Key。'))
        return
    intent = capture_intent(dialog.page, dialog._scope_ids(), dialog._target())
    dialog.hide()
    opener()
    settings = getattr(owner, '_ai_settings_dialog', None)
    if settings is None:
        dialog.show()
        return
    # The top form serves translation: the shared service, or 校对 when line
    # breaking has its own (2026-10-22, one-page AI settings).
    editor = owner.__dict__.get('_ai_main_editor') or getattr(owner, 'polish_editor', None)
    if editor is not None:
        editor.show()
        editor.key.setFocus()
        editor.key.selectAll()
        from PySide6.QtWidgets import QScrollArea
        scroll = settings.findChild(QScrollArea, 'aiDialogScroll')
        if scroll is not None:
            scroll.ensureWidgetVisible(editor.key)

    def finished(result):
        if not isValid(dialog):
            return
        dialog.show(); dialog.raise_(); dialog.activateWindow()
        dialog._show_engine()
        if result != int(QDialog.Accepted):
            dialog.status.setText(tr('已取消设置，字幕与选取保持不变。'))
        elif not intent_current(dialog.page, intent, dialog._target()):
            dialog.status.setText(tr('工程或原文已变化，未继续翻译。请重新选择字幕。'))
        elif not text_ai_key_missing(GLOBAL_PROVIDER_REGISTRY.settings(), 'polish'):
            QTimer.singleShot(0, dialog._start)
    settings.finished.connect(finished)
