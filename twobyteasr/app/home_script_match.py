"""首页「匹配文稿」 (2026-10-14; 2026-11-25 reference mode & inline glossary capture).

Two modes selectable from the top segmented bar:
  1. ``整稿替换`` (default, 100% compatible):
     The user already has a complete line-broken script. Only the timestamp
     model runs (FireRed for Chinese, Qwen3-ASR + ForcedAligner for other
     languages), ``script_match`` aligns the lines, and Studio opens.
  2. ``参考纠错``:
     The user pastes an outline, character bio, or reference material, picks
     or extracts key terms and commits them directly into an active glossary
     library (so the recognition stage uses them immediately), then launches
     normal recognition with the reference context preserved.
"""
from __future__ import annotations

from pathlib import Path
import re
from types import SimpleNamespace
import uuid

from PySide6.QtCore import QThread, Signal

from ..i18n import tr
from ..recognition.script_match import ScriptMatch, ScriptMatchError, Token, match_script, parse_script

TIMESTAMP_MODEL = 'FireRedASR2-AED'
MODEL_KEY = 'firered_aed'
QWEN_ASR_MODEL = 'Qwen3-ASR 1.7B'
QWEN_ALIGNER_MODEL = 'Qwen3-ForcedAligner 0.6B'
# Recognition languages other than Chinese go the Qwen route.


def uses_qwen(language: str) -> bool:
    return str(language or 'zh') not in ('', 'zh')


def script_language(lines, chosen: str = '') -> str:
    """The chosen language, else the one the script is written in (zh when unsure)."""
    if chosen:
        return chosen
    from ..subtitle_rules.language_rules import detect_language
    try:
        return detect_language(list(lines))[0] or 'zh'
    except Exception:
        return 'zh'


def qwen_aligner_installed() -> bool:
    """Is the aligner the app actually runs installed (2026-11-26)?

    The user: 匹配文稿 refused Qwen3 Ultra and asked for the old model. The
    check looked for the physical ``qwen_aligner`` folder (official 0.6B),
    which ``official_aligner_retirement`` deletes once Ultra is verified, so an
    Ultra-only install always read "not installed" here although the worker
    (``resolve_qwen_aligner_local_source``) runs Ultra. Ask the same resolver.
    """
    from ..recognition.asr import resolve_qwen_aligner_local_source
    return bool(resolve_qwen_aligner_local_source())


def qwen_aligner_label() -> str:
    """The name of the aligner this run uses, e.g. 「Qwen3 对齐 · Ultra」."""
    try:
        from ..local_models.alignment_readiness import QWEN_LABELS
        from ..recognition.asr import selected_qwen_aligner_backend
        return QWEN_LABELS.get(selected_qwen_aligner_backend(), QWEN_ALIGNER_MODEL)
    except Exception:
        return QWEN_ALIGNER_MODEL


def timestamp_model_ready(language: str = 'zh') -> tuple[bool, str]:
    """Are the timestamp models for this language installed with their runtime?"""
    try:
        from ..local_models.model_registry import installed_model_keys
        from ..runtime_paths import get_runtime_paths
        installed = installed_model_keys(get_runtime_paths().install_root)
        if uses_qwen(language):
            missing = [QWEN_ASR_MODEL] if 'qwen_asr' not in installed else []
            if not qwen_aligner_installed():
                missing.append(qwen_aligner_label())
            if missing:
                return False, tr('需要先在模型工坊安装 {model}（日语、英语文稿用它听写并生成字词时间）',
                                 model='、'.join(missing))
            model = QWEN_ASR_MODEL
        else:
            if MODEL_KEY not in installed:
                return False, tr('需要先在模型工坊安装 {model}（提供字级时间）', model=TIMESTAMP_MODEL)
            model = TIMESTAMP_MODEL
        from ..recognition.asr import _main_worker_python
        runtime = _main_worker_python()
        if not runtime or not Path(runtime).is_file():
            return False, tr('模型运行环境还没准备好，请在模型工坊准备 {model}', model=model)
    except Exception as exc:  # any probe failure reads as "not ready", with the reason
        return False, str(exc)
    return True, ''


def _speech_regions(audio):
    """Energy-VAD regions (seconds) and the same in milliseconds."""
    try:
        import moss_firered_pipeline
        regions = moss_firered_pipeline.detect_lightweight_vad(audio, SimpleNamespace(AUDIO_SAMPLE_RATE=16000))
    except Exception:  # no usable regions: lines keep the model's own edges
        return [], []
    return regions, [(round(r['start'] * 1000), round(r['end'] * 1000)) for r in regions]


def _qwen_heard_tokens(audio, regions, language: str, progress=None):
    """Qwen3-ASR's text per speech window, timed by Qwen3-ForcedAligner."""
    from ..recognition.asr import (_transcribe_qwen_worker, build_qwen_asr_chunks, resolve_qwen_asr_local_source,
                                   transcribe_qwen_aligner_reference)
    from ..subtitle_rules.language_rules import language_scope, qwen_language_name
    model_path = resolve_qwen_asr_local_source()
    if not model_path:
        raise ScriptMatchError(tr('需要先在模型工坊安装 {model}（日语、英语文稿用它听写并生成字词时间）',
                                  model=QWEN_ASR_MODEL))
    chunks = build_qwen_asr_chunks(audio, [{'start': r['start'], 'end': r['end']} for r in regions], 16000)
    if not chunks:
        raise ScriptMatchError(tr('素材里没有可用的音频'))
    if progress:
        progress(tr('{model} 正在听写（只用来对时间，不改你的文稿）…', model=QWEN_ASR_MODEL))
    with language_scope(language):
        heard = _transcribe_qwen_worker(audio, chunks, model_path, context='', evidence_root='')
        aligner_name = qwen_aligner_label()
        if progress:
            progress(tr('{model} 正在生成字词时间…', model=aligner_name))
        aligned = transcribe_qwen_aligner_reference(
            audio, [dict(start=row['start'], end=row['end'], text=row['text'], speaker='S00') for row in heard],
            language=qwen_language_name(language), raise_errors=True)
    tokens: list[Token] = []
    rows: dict[str, dict] = {}
    refs: dict[str, str] = {}
    for piece in aligned:
        start, end = round(float(piece['start']) * 1000), round(float(piece['end']) * 1000)
        text = str(piece.get('text') or '')
        if end <= start or not text.strip():
            continue
        key = str(piece.get('alignment_key') or piece.get('alignment_job') or '')
        ref = refs.setdefault(key, f'qwen-aligned:{len(refs) + 1}')
        measured = piece.get('start_basis') == 'model' and piece.get('end_basis') == 'model'
        tokens.append(Token(start, end, text, ref, 'S00', not measured))
        row = rows.setdefault(ref, {'text': '', 'words': [], 'final_timing_owner': aligner_name,
                                    'source': 'script_match', 'text_source': QWEN_ASR_MODEL})
        if measured:
            row['words'].append({'text': text, 'start_ms': start, 'end_ms': end})
        row['text'] += text if not row['text'] or language in ('zh', 'ja', '') else ' ' + text
    for row in rows.values():
        if row['words']:
            row['start_ms'], row['end_ms'] = row['words'][0]['start_ms'], row['words'][-1]['end_ms']
    rows = {ref: row for ref, row in rows.items() if row['words']}
    return tokens, rows


def heard_tokens(media_path: str, progress=None, language: str = 'zh'
                 ) -> tuple[list[Token], dict[str, dict], list[tuple[int, int]]]:
    """The heard characters / words on the media clock, the evidence rows they
    came from, and the speech regions of a plain energy VAD (no model).
    Chinese: FireRed; Japanese / English: Qwen3-ASR + Qwen3-ForcedAligner."""
    from ..recognition.asr import _transcribe_firered_worker
    from ..recognition.cache import decode_audio_to_array
    from ..runtime_paths import resolve_model_dir
    if progress:
        progress(tr('读取音频…'))
    audio = decode_audio_to_array(media_path)
    seconds = len(audio) / 16000.0
    if seconds <= 0.05:
        raise ScriptMatchError(tr('素材里没有可用的音频'))
    regions, speech = _speech_regions(audio)
    if uses_qwen(language):
        tokens, rows = _qwen_heard_tokens(audio, regions, language, progress)
        return tokens, rows, speech
    if progress:
        progress(tr('{model} 正在生成字级时间（只听字和时间，不改你的文稿）…', model=TIMESTAMP_MODEL))
    normalized = _transcribe_firered_worker(audio, seconds, str(resolve_model_dir('FireRedASR2-AED')),
                                             recheck_silence=True)
    tokens: list[Token] = []
    rows: dict[str, dict] = {}
    for index, segment in enumerate(normalized.get('segments', ()), 1):
        ref = f'firered:{index}'
        words = []
        for token in segment.get('tokens', ()):
            start, end = round(float(token['start']) * 1000), round(float(token['end']) * 1000)
            if end <= start or not str(token.get('text', '')).strip():
                continue
            words.append({'text': str(token['text']), 'start_ms': start, 'end_ms': end})
            tokens.append(Token(start, end, str(token['text']), ref, 'S00'))
        if words:
            rows[ref] = {'text': str(segment.get('text', '')), 'words': words,
                         'start_ms': words[0]['start_ms'], 'end_ms': words[-1]['end_ms'],
                         'final_timing_owner': TIMESTAMP_MODEL, 'source': 'script_match'}
    return tokens, rows, speech


def build_project(media_path: str, match: ScriptMatch, rows: dict[str, dict], language: str = 'zh'):
    from ..recognition.recognition_result import recognition_project_path
    from ..projects.studio_project import project_from_runtime_cues, save_project
    language = str(language or 'zh')
    cues = [SimpleNamespace(cue_id=f'script-{line.index + 1}', start=line.start_ms / 1000, end=line.end_ms / 1000,
                            text=line.text, speaker='S00') for line in match.lines]
    review = [f'script-{line.index + 1}' for line in match.lines if line.needs_review]
    source = f'{QWEN_ASR_MODEL} + {qwen_aligner_label()}' if uses_qwen(language) else TIMESTAMP_MODEL
    project = project_from_runtime_cues(media_path, cues, asr_evidence=rows, generation_metadata={
        'script_match': {'version': 1, 'timestamp_source': source, 'lines': len(match.lines),
                         'coverage': round(match.coverage, 4), 'review_cue_ids': review,
                         'note': '用户文稿按字级时间对齐；未调用其他识别模型或 AI。'},
        'language': {'code': language, 'requested': language, 'evidence': {'source': 'script_match'}},
    })
    by_id = {line_id: line for line_id, line in zip((c.cue_id for c in cues), match.lines)}
    for cue in project.cues:
        line = by_id.get(cue.id)
        if line is not None:
            cue.evidence_refs = [ref for ref in line.refs if ref in rows]
    if review:
        project.studio_state.setdefault('cue_statuses', {}).update({cue_id: 'issue' for cue_id in review})
    path = recognition_project_path(media_path, 'script-' + uuid.uuid4().hex[:16])
    path.parent.mkdir(parents=True, exist_ok=True)
    return save_project(project, path)


def failure_text(exc: BaseException) -> tuple[str, str]:
    """One line for the dialog and the full error for 「复制错误详情」."""
    import traceback
    detail = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
    text = str(exc).strip() or type(exc).__name__
    if isinstance(exc, ScriptMatchError):
        return text, detail
    from ..recognition.asr import windows_commit_limit_error
    if windows_commit_limit_error(text):
        return tr('电脑的可用内存不够加载模型（Windows 虚拟内存/页面文件太小）。请先关闭浏览器、游戏等占内存的程序再试；'
                  '仍失败时，在“系统属性 → 高级 → 性能设置 → 高级 → 虚拟内存”里改为“系统管理的大小”，重启电脑后再试。'), detail
    head, _, rest = text.partition('\n')
    worker = re.match(r'(\S+) worker failed \(exit (-?\d+)\):', head)
    if worker:
        lines = [line.strip() for line in rest.splitlines()
                 if line.strip() and line.strip() not in ('stdout:', 'stderr:') and not line.startswith('[2BYTEASR_')]
        reason = lines[-1][:300] if lines else tr('退出码 {code}', code=worker.group(2))
        return tr('{model} 运行失败：{reason}', model=worker.group(1), reason=reason), detail
    return head[:300], detail


class ScriptMatchJob(QThread):
    progressed = Signal(str)
    succeeded = Signal(str, object)
    failed = Signal(str, str)   # one-line reason, full error

    def __init__(self, media_path: str, lines: list[str], parent=None, *, language: str = 'zh'):
        super().__init__(parent)
        self.media_path, self.lines = str(media_path), list(lines)
        self.language = str(language or 'zh')

    def run(self):
        try:
            tokens, rows, speech = heard_tokens(self.media_path, self.progressed.emit, self.language)
            self.progressed.emit(tr('按字级时间对齐文稿…'))
            match = match_script(self.lines, tokens, speech_regions_ms=speech, language=self.language)
            path = build_project(self.media_path, match, rows, self.language)
            self.succeeded.emit(str(path), match)
        except Exception as exc:
            try:
                reason, detail = failure_text(exc)
            except Exception:  # never lose the failure itself
                reason = detail = str(exc) or type(exc).__name__
            self.failed.emit(str(reason), str(detail))


def _activate_library_for_recognition(window, library_id: str) -> None:
    """Ensure the library just written to is enabled on Home so recognition
    picks up the new terms immediately."""
    lib_id = str(library_id or '').strip()
    if not lib_id:
        return
    legacy = getattr(window, 'legacy', None)
    if legacy is not None and isinstance(getattr(legacy, 'RUNTIME_SETTINGS', None), dict):
        glossary_cfg = legacy.RUNTIME_SETTINGS.setdefault('glossary', {})
        enabled = [str(i).strip() for i in (glossary_cfg.get('enabled_glossary_ids') or ()) if str(i).strip()]
        if lib_id not in enabled:
            enabled.insert(0, lib_id)
            glossary_cfg['enabled_glossary_ids'] = enabled
    terms_toggle = getattr(window, 'terms', None)
    if terms_toggle is not None and hasattr(terms_toggle, 'setChecked'):
        try:
            terms_toggle.setChecked(True)
        except Exception:
            pass
    if callable(getattr(window, '_refresh_glossary_chips', None)):
        try:
            window._refresh_glossary_chips()
        except Exception:
            pass


def open_home_script_match(window) -> None:
    """The 匹配文稿 wizard with ``整稿替换`` | ``参考纠错`` mode toggle and
    pre-recognition glossary capture."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtWidgets import (
        QApplication,
        QButtonGroup,
        QComboBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QMenu,
        QProgressBar,
        QPushButton,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
    from ..design.presentation import button_role
    from ..design.themed_icons import cached_icon_pixmap
    from ..design.theme_manager import theme_definition, theme_key
    from ..studio.studio_script_match import read_script_file
    from .home_script_match_ui import (
        DropZone,
        ModeSegmentBar,
        ScriptEditor,
        TermCapturePanel,
        WizardDialog,
        build_stepper,
        bunny_tip,
        show_step_states,
    )

    media = [str(path) for path in getattr(window, 'media_paths', ()) if str(path).strip()]
    legacy = getattr(window, 'legacy', None)
    enabled_ids = []
    if callable(getattr(window, '_enabled_glossary_ids', None)):
        try:
            enabled_ids = list(window._enabled_glossary_ids())
        except Exception:
            enabled_ids = []

    state = {'mode': 'replace', 'media': media[0] if media else '', 'job': None, 'ready': {}, 'error': None}

    dialog = WizardDialog(
        window,
        object_name='homeScriptMatchDialog',
        title=tr('匹配文稿'),
        busy=lambda: state['job'] is not None,
        minimum=(620, 580),
        size=(780, 700),
    )
    layout = dialog.body

    mode_row = QHBoxLayout()
    mode_row.setContentsMargins(0, 0, 0, 0)
    mode_bar = ModeSegmentBar(dialog, default_mode='replace')
    mode_row.addWidget(mode_bar)
    mode_row.addStretch(1)
    layout.addLayout(mode_row)

    # ①──②──③
    media_detail = QLabel()
    media_detail.setObjectName('scriptStepDetail')
    stepper, badges, names, lines = build_stepper(('选素材', '贴文稿', '开始匹配'), {1: media_detail})
    layout.addLayout(stepper)

    pages = QStackedWidget()
    pages.setObjectName('scriptWizardPages')
    layout.addWidget(pages, 1)
    accent = theme_definition(theme_key()).accent

    # ① 选素材
    media_page = QWidget()
    media_page.setObjectName('scriptWizardPage')
    first = QVBoxLayout(media_page)
    first.setContentsMargins(0, 6, 0, 0)
    first.setSpacing(14)
    first.addLayout(bunny_tip(tr('先告诉我要对哪个视频或音频，拖进来或者点按钮选都可以。'))[0])

    def set_media(path):
        state['media'] = path
        inputs_changed()
        go(1)

    zone = DropZone(set_media)
    zone_lines = QVBoxLayout(zone)
    zone_lines.setContentsMargins(24, 28, 24, 28)
    zone_lines.setSpacing(10)
    film = QLabel()
    film.setPixmap(cached_icon_pixmap('fa5s.film', accent, QSize(34, 34)))
    film.setAlignment(Qt.AlignmentFlag.AlignCenter)
    drop_title = QLabel(tr('把视频或音频拖到这里'))
    drop_title.setObjectName('scriptDropTitle')
    drop_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    choose = button_role(QPushButton(tr('选择素材…')), 'primary')
    media_label = QLabel()
    media_label.setObjectName('homeScriptMatchMedia')
    media_label.setWordWrap(True)
    media_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    zone_lines.addStretch(1)
    zone_lines.addWidget(film)
    zone_lines.addWidget(drop_title)
    zone_lines.addWidget(choose, 0, Qt.AlignmentFlag.AlignCenter)
    zone_lines.addWidget(media_label)
    zone_lines.addStretch(1)
    first.addWidget(zone, 1)
    pages.addWidget(media_page)

    # ② 贴文稿
    script_page = QWidget()
    script_page.setObjectName('scriptWizardPage')
    second = QVBoxLayout(script_page)
    second.setContentsMargins(0, 4, 0, 0)
    second.setSpacing(10)
    second_tip_row, second_tip = bunny_tip(
        tr('每行就是一条字幕，<b>换行的地方就是断句的地方</b>。<br>文字我不会改，只负责把时间对准。')
    )
    second.addLayout(second_tip_row)
    editor = ScriptEditor('homeScriptMatchInput')
    script, load, paste = editor.input, editor.load, editor.paste

    extract_btn = QPushButton(tr('自动拆词'))
    extract_btn.setObjectName('scriptEditorTool')
    extract_btn.setAutoDefault(False)
    extract_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    extract_btn.setToolTip(tr('从文稿中自动解析专名与「错词→正词」到下方清单'))
    extract_btn.hide()
    editor.tools.insertWidget(editor.tools.indexOf(editor.pick_term), extract_btn)

    second.addWidget(editor, 1)

    # 文稿语言: four chips and 更多 for the other recognition languages.
    language_box = QComboBox(script_page)
    language_box.setObjectName('homeScriptMatchLanguage')
    language_box.hide()
    for code, caption in (('', tr('自动判断')), ('zh', tr('中文')), ('ja', tr('日语')), ('en', tr('英语')),
                          ('ko', tr('韩语')), ('es', tr('西班牙语')), ('de', tr('德语')), ('fr', tr('法语')),
                          ('pt', tr('葡萄牙语')), ('it', tr('意大利语')), ('ru', tr('俄语'))):
        language_box.addItem(caption, code)
    language_row = QHBoxLayout()
    language_row.setSpacing(8)
    language_caption = QLabel(tr('文稿语言'))
    language_caption.setObjectName('scriptLanguageCaption')
    language_row.addWidget(language_caption)
    chips = QButtonGroup(dialog)
    chips.setExclusive(True)
    chip_for = {}
    for index in range(4):
        chip = QPushButton(language_box.itemText(index))
        chip.setObjectName('scriptLanguageChip')
        chip.setCheckable(True)
        chip.setAutoDefault(False)
        chip.clicked.connect(lambda _checked=False, i=index: language_box.setCurrentIndex(i))
        chips.addButton(chip)
        chip_for[index] = chip
        language_row.addWidget(chip)
    more = QPushButton(tr('更多') + ' ▾')
    more.setObjectName('scriptLanguageChip')
    more.setCheckable(True)
    more.setAutoDefault(False)
    more_menu = QMenu(more)
    for index in range(4, language_box.count()):
        more_menu.addAction(language_box.itemText(index), lambda i=index: language_box.setCurrentIndex(i))
    more.setMenu(more_menu)
    chips.addButton(more)
    language_row.addWidget(more)
    language_row.addStretch(1)
    second.addLayout(language_row)

    runs = QLabel()
    runs.setObjectName('homeScriptMatchRuns')
    runs.setWordWrap(True)
    second.addWidget(runs)

    term_panel = TermCapturePanel(legacy=legacy, preferred_ids=enabled_ids, parent=script_page)
    second.addWidget(term_panel)
    pages.addWidget(script_page)

    status = QLabel('')
    status.setObjectName('homeScriptMatchStatus')
    status.setWordWrap(True)
    layout.addWidget(status)
    bar = QProgressBar()
    bar.setRange(0, 0)
    bar.setTextVisible(False)
    bar.setFixedHeight(6)
    bar.hide()
    layout.addWidget(bar)

    actions = QHBoxLayout()
    actions.setSpacing(10)
    back = button_role(QPushButton(tr('上一步')), 'ghost')
    workshop = button_role(QPushButton(tr('打开模型工坊')), 'secondary')
    copy_error = button_role(QPushButton(tr('复制错误详情')), 'secondary')
    copy_error.setObjectName('homeScriptMatchCopyError')
    copy_error.hide()
    cancel = button_role(QPushButton(tr('取消')), 'secondary')
    forward = button_role(QPushButton(tr('下一步')), 'primary')
    start = button_role(QPushButton(tr('开始匹配')), 'primary')
    start_ref = button_role(QPushButton(tr('开始识别')), 'primary')
    start_ref.setToolTip(tr('带上刚加入词库的专名开始识别，不覆盖即兴口播'))
    for button in (back, workshop, copy_error, cancel, forward, start, start_ref, choose):
        button.setAutoDefault(False)
    actions.addWidget(back)
    actions.addWidget(workshop)
    actions.addWidget(copy_error)
    actions.addStretch(1)
    actions.addWidget(cancel)
    actions.addWidget(forward)
    actions.addWidget(start)
    actions.addWidget(start_ref)
    layout.addLayout(actions)

    def go(index):
        pages.setCurrentIndex(index)
        refresh()
        if index == 1:
            script.setFocus()

    def show_steps():
        page_idx = pages.currentIndex()
        running = state['job'] is not None
        is_ref = state['mode'] == 'reference'
        step_states = (('done', 'current', 'todo') if page_idx == 1 and not running else
                       ('done', 'done', 'current') if running else ('current', 'todo', 'todo'))
        show_step_states(badges, names, lines, step_states)
        back.setVisible(page_idx == 1)
        forward.setVisible(page_idx == 0)
        start.setVisible(page_idx == 1 and not is_ref)
        start_ref.setVisible(page_idx == 1 and is_ref)

    def sync_language_chips(*_args):
        index = language_box.currentIndex()
        if index in chip_for:
            chip_for[index].setChecked(True)
            more.setText(tr('更多') + ' ▾')
        else:
            more.setChecked(True)
            more.setText(language_box.itemText(index) + ' ▾')

    def current_language():
        return script_language(parse_script(script.toPlainText()), str(language_box.currentData() or ''))

    def sync_mode_copy():
        is_ref = state['mode'] == 'reference'
        editor.set_mode(state['mode'])
        extract_btn.setVisible(is_ref)
        names[2].setText(tr('开始识别') if is_ref else tr('开始匹配'))
        if is_ref:
            second_tip.setText(
                tr('贴入大纲、角色设定或资料，先划词或点「自动拆词」<b>加入词库</b>；<br>'
                   '开始识别时立刻生效，绝不强行覆盖即兴口播。')
            )
        else:
            second_tip.setText(
                tr('每行就是一条字幕，<b>换行的地方就是断句的地方</b>。<br>文字我不会改，只负责把时间对准。')
            )

    def refresh():
        is_ref = state['mode'] == 'reference'
        name = Path(state['media']).name if state['media'] else ''
        media_label.setText(tr('素材：{name}', name=name) if name else tr('素材：还没选择'))
        if len(media) > 1 and state['media'] == media[0]:
            media_label.setText(media_label.text() + tr('（本批共 {count} 个，只匹配第一个）', count=len(media)))
        media_detail.setText(name)
        media_detail.setToolTip(state['media'])
        media_detail.setVisible(bool(name))
        drop_title.setText(tr('换一个视频或音频') if name else tr('把视频或音频拖到这里'))
        language = current_language()
        if is_ref:
            runs.setText(tr('把专名加入词库后立即启用；开始识别时保留全部即兴口播，进工作台还可继续参考纠错。'))
            workshop.setVisible(False)
            if state['job'] is None:
                status.setText('')
            status.setVisible(bool(status.text()))
            copy_error.hide()
            forward.setEnabled(bool(state['media']))
            start_ref.setEnabled(bool(state['media'] and state['job'] is None))
            show_steps()
            return

        if uses_qwen(language):
            runs.setText(tr('只运行：{asr} 听写 + {aligner} 字词时间（本机）。不会运行 MOSS、AI 校对与 AI 断句，也不上传。'
                            '适用于{language}。', asr=QWEN_ASR_MODEL, aligner=qwen_aligner_label(),
                            language=tr({'ja': '日语', 'ko': '韩语', 'es': '西班牙语', 'de': '德语', 'fr': '法语',
                                         'pt': '葡萄牙语', 'it': '意大利语', 'ru': '俄语'}.get(language, '英语'))))
        else:
            runs.setText(tr('只运行：{model} 字级时间（本机显卡）。不会运行 MOSS、Qwen3-ASR 复核、AI 校对与 AI 断句，也不上传。'
                            '适用于中文（含中英混合）。', model=TIMESTAMP_MODEL))
        route = 'qwen' if uses_qwen(language) else 'zh'
        if route not in state['ready']:  # the model scan reads the disk: once per route
            state['ready'][route] = timestamp_model_ready(language)
        ready, reason = state['ready'][route]
        workshop.setVisible(not ready)
        error = state['error']
        if state['job'] is None:
            status.setText(tr('匹配没有完成：{error}', error=error[0]) if error else ('' if ready else reason))
        status.setVisible(bool(status.text()))
        copy_error.setVisible(bool(error) and state['job'] is None)
        forward.setEnabled(bool(state['media']))
        start.setEnabled(bool(ready and state['media'] and state['job'] is None))
        show_steps()

    def set_mode(mode: str):
        normalized = 'reference' if mode == 'reference' else 'replace'
        state['mode'] = normalized
        mode_bar.set_mode(normalized)
        sync_mode_copy()
        refresh()

    def inputs_changed():
        state['error'] = None
        refresh()

    def choose_media():
        from .main_ui_helpers import SUPPORTED_MEDIA_SUFFIXES
        pattern = ' '.join('*' + suffix for suffix in sorted(SUPPORTED_MEDIA_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(dialog, tr('选择素材'), '', tr('音视频 ({pattern})', pattern=pattern))
        if path:
            set_media(path)

    def load_file():
        path, _ = QFileDialog.getOpenFileName(dialog, tr('选择文稿'), '', tr('文本文件 (*.txt);;所有文件 (*)'))
        if path:
            try:
                script.setPlainText(read_script_file(path))
            except (OSError, ValueError) as exc:
                status.setText(str(exc))
                status.show()

    def extract_from_reference():
        raw = script.toPlainText().strip()
        if not raw:
            status.setText(tr('请先贴入参考文稿或资料'))
            status.show()
            return
        added = term_panel.add_specified_text(raw)
        if not added and not term_panel.candidates():
            status.setText(tr('未自动识别出固定词条，可直接划选文字点「指定词条」'))
            status.show()
        else:
            status.setText('')
            status.hide()

    def on_terms_committed(result: dict):
        lib_id = str(result.get('library_id') or '').strip()
        if lib_id and int(result.get('added') or 0) > 0:
            _activate_library_for_recognition(window, lib_id)

    def finished(path, match):
        bar.hide()
        state['job'] = None
        status.setText(tr('共 {count} 句；文稿 {coverage}% 的字对上了字级时间；{review} 句标为待检查。正在打开工作台…',
                          count=len(match.lines), coverage=round(match.coverage * 100), review=match.review_count))
        status.show()
        dialog.accept()
        window.open_studio_project(path, mode='edit', source='script_match')

    inputs = (script, load, paste, editor.pick_term, extract_btn, choose, cancel, back, more, zone,
              mode_bar.replace_btn, mode_bar.reference_btn, *chip_for.values())

    def failed(reason, detail=''):
        bar.hide()
        state['job'] = None
        state['error'] = (reason, detail or reason)
        copy_error.setText(tr('复制错误详情'))
        for widget in inputs:
            widget.setEnabled(True)
        refresh()

    def copy_failure():
        if state['error']:
            QApplication.clipboard().setText(state['error'][1])
            copy_error.setText(tr('已复制'))

    def begin():
        lines_ = parse_script(script.toPlainText())
        if not lines_:
            status.setText(tr('文稿是空的：每行一条字幕'))
            status.show()
            return
        state['error'] = None
        copy_error.hide()
        job = ScriptMatchJob(state['media'], lines_, dialog, language=current_language())
        state['job'] = job
        job.progressed.connect(lambda text: (status.setText(text), status.show()))
        job.succeeded.connect(finished)
        job.failed.connect(failed)
        for widget in (*inputs, start):
            widget.setEnabled(False)
        bar.show()
        show_steps()
        job.start()

    def begin_reference():
        if not state['media']:
            status.setText(tr('请先选择音视频素材'))
            status.show()
            return
        # Auto-commit any checked pending terms so recognition receives them right away.
        if any(c.checked for c in term_panel.candidates()) and legacy is not None and term_panel.selected_library_id():
            res = term_panel.commit()
            if res.get('library_id'):
                _activate_library_for_recognition(window, str(res['library_id']))
        window._pending_script_reference = {
            'media': state['media'],
            'text': script.toPlainText(),
            'language': current_language(),
            'library_id': term_panel.selected_library_id(),
        }
        if hasattr(window, 'media_paths') and state['media'] not in (getattr(window, 'media_paths', ()) or ()):
            try:
                window.media_paths = [state['media']]
            except Exception:
                pass
        dialog.accept()
        if callable(getattr(window, '_start_run', None)):
            window._start_run()

    mode_bar.mode_changed.connect(set_mode)
    editor.term_picked.connect(term_panel.add_selected_word)
    extract_btn.clicked.connect(extract_from_reference)
    term_panel.committed.connect(on_terms_committed)
    choose.clicked.connect(choose_media)
    load.clicked.connect(load_file)
    back.clicked.connect(lambda: go(0))
    forward.clicked.connect(lambda: go(1))
    workshop.clicked.connect(lambda: (dialog.reject(), window._open_model_workshop()))
    copy_error.clicked.connect(copy_failure)
    cancel.clicked.connect(dialog.reject)
    start.clicked.connect(begin)
    start_ref.clicked.connect(begin_reference)
    language_box.currentIndexChanged.connect(lambda _index: (sync_language_chips(), inputs_changed()))
    script.textChanged.connect(inputs_changed)

    dialog.finish()
    sync_language_chips()
    sync_mode_copy()
    pages.setCurrentIndex(1 if state['media'] else 0)
    refresh()

    window._home_script_match_dialog = dialog
    dialog._begin = begin  # automated checks drive the real handlers
    dialog._begin_reference = begin_reference
    dialog._script = script
    dialog._state = state
    dialog._language = language_box
    dialog._status = status
    dialog._start = start
    dialog._start_ref = start_ref
    dialog._copy_error = copy_error
    dialog._mode_bar = mode_bar
    dialog._set_mode = set_mode
    dialog._term_panel = term_panel
    dialog._editor = editor
    try:
        dialog.exec()
    finally:
        window._home_script_match_dialog = None
        job = state['job']
        if job is not None:
            job.wait()


__all__ = ['ScriptMatchJob', 'build_project', 'failure_text', 'heard_tokens', 'open_home_script_match',
           'script_language', 'timestamp_model_ready', 'uses_qwen']
